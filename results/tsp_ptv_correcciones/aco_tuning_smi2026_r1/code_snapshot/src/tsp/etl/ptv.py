"""PTV Map Matching + Routing: transporte limitado y sin claves en resultados."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID

BASE_URL = "https://api.myptv.com"
LOCAL_KEY_FILE = Path(__file__).resolve().parents[3] / ".env.ptv"
MATCH_RESULTS = "PATHS,GEOMETRY,TRACK_POSITIONS,ROUTE_ID"
ROUTE_RESULTS = "POLYLINE,TOLL_COSTS,TOLL_SECTIONS,TOLL_SYSTEMS,TOLL_EVENTS,VIOLATION_EVENTS"


class PtvError(RuntimeError):
    """Error sanitizado que no contiene cabeceras ni cuerpo remoto."""


def local_api_key():
    """Lee únicamente PTV_API_KEY; no ejecuta ni expande el contenido del archivo."""
    try:
        content = LOCAL_KEY_FILE.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError):
        raise PtvError("no se pudo leer .env.ptv; revise su acceso y codificación UTF-8") from None
    key = None
    found = False
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, value = line.partition("=")
        if not separator or name.strip() != "PTV_API_KEY" or found:
            raise PtvError("formato inválido en .env.ptv: use una sola línea PTV_API_KEY=su_clave")
        found = True
        value = value.strip()
        if value.startswith(("'", '"')):
            if len(value) < 2 or value[-1] != value[0]:
                raise PtvError("comillas incompletas en .env.ptv")
            value = value[1:-1].strip()
        key = value or None
    return key


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_time(value: str | None) -> str:
    if not isinstance(value, str):
        raise ValueError("se requiere --departure-time con zona horaria explícita")
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.tzinfo is None or not 1970 <= date.year <= 2037:
        raise ValueError("fecha de viaje inválida: incluir zona y año entre 1970 y 2037")
    return value


def _identifier(value: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise PtvError("PTV devolvió un identificador de ruta/track inválido") from None


def track_payload(geometry: dict, max_positions: int = 16200) -> dict:
    if geometry.get("type") != "LineString":
        raise ValueError("la geometría ORS debe ser LineString")
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or not 2 <= len(coordinates) <= max_positions <= 16200:
        raise ValueError("el track debe tener entre 2 y 16.200 posiciones, sin simplificación automática")
    return {"positions": _positions(coordinates)}


def _positions(coordinates) -> list[dict]:
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise ValueError("una línea necesita al menos dos posiciones")
    positions = []
    for point in coordinates:
        if not isinstance(point, (tuple, list)) or len(point) < 2:
            raise ValueError("coordenada ORS inválida")
        lon, lat = point[:2]
        if (any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (lon, lat))
                or not -180 <= lon <= 180 or not -90 <= lat <= 90):
            raise ValueError("coordenada ORS fuera de rango")
        positions.append({"latitude": lat, "longitude": lon})
    return positions


class PtvClient:
    def __init__(self, *, max_http_requests: int = 5, timeout_seconds: float = 30,
                 api_key: str | None = None, opener=urlopen):
        if isinstance(max_http_requests, bool) or not isinstance(max_http_requests, int) or not 1 <= max_http_requests <= 5:
            raise ValueError("el piloto admite de 1 a 5 solicitudes HTTP por invocación")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds debe ser positivo y finito")
        self.max_http_requests = max_http_requests
        self.timeout_seconds = timeout_seconds
        self._api_key = api_key if api_key is not None else os.environ.get("PTV_API_KEY")
        self.opener = opener
        self.http_requests_made = 0
        self.log = []

    def require_key(self):
        # Carga diferida: preparar planes y reutilizar respuestas no lee la clave.
        if self._api_key is None:
            self._api_key = local_api_key()
        if not self._api_key or not self._api_key.strip():
            raise PtvError("falta PTV_API_KEY; complete .env.ptv, use la variable de entorno o --prompt-key")
        self._api_key = self._api_key.strip()

    def create_track(self, payload: dict, *, execute: bool = False):
        return self._request("POST", "/mapmatch/v1/tracks", {"calculationMode": "QUALITY"}, payload, execute)

    def get_track(self, track_id: str, *, polling_period_ms: int = 10000, execute: bool = False):
        if isinstance(polling_period_ms, bool) or not isinstance(polling_period_ms, int) or not 0 <= polling_period_ms <= 10000:
            raise ValueError("el piloto permite esperas de 0 a 10.000 ms por consulta")
        return self._request("GET", "/mapmatch/v1/tracks/" + _identifier(track_id),
                             {"results": MATCH_RESULTS, "maximumPollingPeriod": str(polling_period_ms)}, None, execute)

    def get_tolls(self, route_id: str, departure_time: str, *, execute: bool = False):
        params = {"routeId": _identifier(route_id), "profile": "EUR_CAR", "results": ROUTE_RESULTS,
                  "options[polylineFormat]": "GEO_JSON", "options[trafficMode]": "CONSTANT",
                  "options[startTime]": validate_time(departure_time), "options[currency]": "EUR"}
        return self._request("GET", "/routing/v1/routes", params, None, execute)

    def get_route_between(self, origin_lon_lat, destination_lon_lat, departure_time: str, *, execute: bool = False):
        """Calcula una ruta nueva desde dos extremos GeoJSON, sin track ni routeId."""
        positions = _positions([list(origin_lon_lat), list(destination_lon_lat)])
        params = {"waypoints": [f'{p["latitude"]},{p["longitude"]}' for p in positions],
                  "profile": "EUR_CAR", "results": ROUTE_RESULTS,
                  "options[routingMode]": "FAST", "options[polylineFormat]": "GEO_JSON",
                  "options[trafficMode]": "CONSTANT", "options[startTime]": validate_time(departure_time),
                  "options[currency]": "EUR"}
        return self._request("GET", "/routing/v1/routes", params, None, execute)

    def _request(self, method, path, parameters, body, execute):
        plan = {"method": method, "endpoint": BASE_URL + path, "parameters": parameters, "body": body}
        if not execute:
            return plan
        self.require_key()
        if self.http_requests_made >= self.max_http_requests:
            raise PtvError("presupuesto HTTP agotado")
        request = Request(BASE_URL + path + "?" + urlencode(parameters, doseq=True), method=method,
                          data=None if body is None else json.dumps(body, allow_nan=False).encode(),
                          headers={"apiKey": self._api_key, "Content-Type": "application/json", "Accept": "application/json"})
        self.http_requests_made += 1
        entry = {"number": self.http_requests_made, "method": method, "endpoint": BASE_URL + path,
                 "parameters": parameters, "requested_at": utc_now()}
        self.log.append(entry)
        try:
            with self.opener(request, timeout=self.timeout_seconds) as response:
                entry["http_status"] = response.status
                raw = response.read()
        except HTTPError as exc:
            entry["http_status"] = exc.code
            raise PtvError(f"PTV respondió HTTP {exc.code}; no se reintentó") from None
        except (URLError, TimeoutError, OSError) as exc:
            entry["connection_failed"] = True
            reason = getattr(exc, "reason", exc)
            entry["connection_error_type"] = type(reason).__name__
            error_number = getattr(reason, "errno", None)
            if isinstance(error_number, int):
                entry["connection_error_number"] = error_number
            raise PtvError("falló la conexión con PTV; no se reintentó") from None
        finally:
            entry["finished_at"] = utc_now()
        if not 200 <= entry["http_status"] < 300:
            raise PtvError(f'PTV respondió HTTP {entry["http_status"]}')
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeError):
            raise PtvError("PTV devolvió una respuesta no JSON") from None
        if not isinstance(payload, dict):
            raise PtvError("respuesta PTV inválida: se esperaba objeto JSON")
        def redact(value):
            if isinstance(value, str):
                return value.replace(self._api_key, "[REDACTED]")
            if isinstance(value, list):
                return [redact(v) for v in value]
            if isinstance(value, dict):
                return {redact(k): redact(v) for k, v in value.items()}
            return value
        return redact(payload)


def matched_route(payload: dict, count: int) -> tuple[str, dict]:
    """Requiere un path continuo entre extremos; permite puntos no considerados.

    NOT_CONSIDERED no es MATCH_FAILED ni demuestra un path discontinuo. Se
    conserva como advertencia de revisión, sin certificar equivalencia con ORS.
    """
    if payload.get("status") != "SUCCEEDED":
        raise PtvError("el ajuste no ha terminado correctamente")
    track = payload.get("matchedTrack", {})
    if not isinstance(track, dict):
        raise PtvError("respuesta de ajuste inválida")
    paths, positions = track.get("paths", []), track.get("trackPositions", [])
    if (not isinstance(paths, list) or not isinstance(positions, list)
            or len(paths) != 1 or not isinstance(paths[0], dict)
            or len(positions) != count or any(not isinstance(p, dict) for p in positions)
            or paths[0].get("startTrackPositionIndex") != 0
            or paths[0].get("endTrackPositionIndex") != count - 1
            or any(p.get("matchType") not in {"MATCH_SUCCESSFUL", "NOT_CONSIDERED"} for p in positions)
            or positions[0].get("matchType") != "MATCH_SUCCESSFUL"
            or positions[-1].get("matchType") != "MATCH_SUCCESSFUL"):
        raise PtvError("ajuste parcial o discontinuo: requiere revisión; no se consultaron peajes")
    return _identifier(paths[0].get("routeId")), decode_geometry(track.get("geometry"))


def matching_quality(payload: dict) -> dict:
    positions = payload["matchedTrack"]["trackPositions"]
    ignored = [i for i, p in enumerate(positions) if p.get("matchType") == "NOT_CONSIDERED"]
    return {"input_positions": len(positions), "successful_positions": len(positions) - len(ignored),
            "not_considered_positions": len(ignored), "not_considered_indices": ignored,
            "review_required": True, "ors_route_equivalent": False,
            "warning": "NOT_CONSIDERED_PRESENT" if ignored else None}


def decode_geometry(value) -> dict:
    try:
        geometry = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        raise PtvError("la geometría PTV no es GeoJSON válido") from None
    if not isinstance(geometry, dict):
        raise PtvError("falta geometría PTV")
    if geometry.get("type") == "Feature":
        geometry = geometry.get("geometry", {})
    if geometry.get("type") == "GeometryCollection":
        children = geometry.get("geometries", [])
        if not isinstance(children, list) or not children:
            raise PtvError("colección de geometrías vacía")
        lines = []
        for child in children:
            decoded = decode_geometry(child)
            lines.extend([decoded["coordinates"]] if decoded["type"] == "LineString" else decoded["coordinates"])
        geometry = {"type": "MultiLineString", "coordinates": lines}
    if geometry.get("type") == "LineString":
        lines = [geometry.get("coordinates")]
    elif geometry.get("type") == "MultiLineString":
        lines = geometry.get("coordinates")
    else:
        raise PtvError("se esperaba geometría LineString o MultiLineString")
    if not isinstance(lines, list) or not lines:
        raise PtvError("geometría PTV vacía")
    try:
        for line in lines:
            _positions(line) # El límite de 16.200 es del track de entrada, no de la respuesta.
    except (ValueError, TypeError):
        raise PtvError("coordenadas PTV inválidas") from None
    return geometry


def inspect_tolls(payload: dict, *, allow_violations: bool = False) -> dict:
    for field in ("distance", "travelTime"):
        value = payload.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise PtvError("falta distancia o duración válida en Routing")
    violated = payload.get("violated")
    if violated is not False and not (violated is True and allow_violations):
        raise PtvError("Routing informa violaciones o no declara factibilidad")
    geometry = decode_geometry(payload.get("polyline"))
    toll = payload.get("toll") or {}
    if not isinstance(toll, dict):
        raise PtvError("información de peajes inválida")
    costs = toll.get("costs") or {}
    if not isinstance(costs, dict):
        raise PtvError("información de costos inválida")
    prices = costs.get("prices", [])
    amount = None
    if (isinstance(prices, list) and len(prices) == 1 and isinstance(prices[0], dict)
            and prices[0].get("currency") == "EUR"):
        value = prices[0].get("price")
        if not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
            amount = value
    return {"distance_m": payload["distance"], "duration_s": payload["travelTime"],
            "geometry": geometry, "provider_total_excl_vat_eur": amount,
            "tax_basis": "EXCLUDING_VAT", "official_total_eur": None,
            "economic_status": "UNVERIFIED_PROVIDER_ESTIMATE" if amount is not None else "UNKNOWN_NOT_ZERO",
            "contains_approximated_sections": costs.get("containsApproximatedSections"),
            "toll_sections": toll.get("sections", []), "toll_systems": toll.get("systems", []),
            "events": payload.get("events", []), "warnings": payload.get("warnings", []),
            "violated": violated,
            "violation_events": [event for event in payload.get("events", []) if "violation" in event],
            "ors_route_equivalent": False}
