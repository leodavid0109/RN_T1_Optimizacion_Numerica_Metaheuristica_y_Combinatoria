"""Piloto HERE Routing v8: planes sin secretos y transporte explícito limitado.

Se conservan todas las opciones de tarifa, sin sumar modalidades alternativas
ni convertir ausencia de datos en un peaje cero.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import math
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ENDPOINT = "https://router.hereapi.com/v8/routes"


class HereError(RuntimeError):
    """Error sin URL autenticada ni cuerpo remoto."""


@dataclass(frozen=True)
class HerePlan:
    case_id: str
    parameters: dict[str, str]
    request_sha256: str


def plan_route(case_id: str, origin: tuple[float, float], destination: tuple[float, float],
               departure_time: str | None = None) -> HerePlan:
    """Coordenadas en orden latitud, longitud; nunca incorpora credenciales."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", case_id):
        raise ValueError("identificador de caso inválido")
    if departure_time is not None:
        parsed = datetime.fromisoformat(departure_time.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("la fecha de viaje debe incluir zona horaria")
    for lat, lon in (origin, destination):
        if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("coordenadas inválidas")
    parameters = {
        "origin": ",".join(map(str, origin)), "destination": ",".join(map(str, destination)),
        "transportMode": "car", "routingMode": "fast", "alternatives": "0",
        "return": "summary,polyline,tolls", "currency": "EUR",
        "departureTime": departure_time or "", "traffic[mode]": "disabled",
    }
    canonical = json.dumps(parameters, sort_keys=True, separators=(",", ":"))
    return HerePlan(case_id, parameters, sha256(canonical.encode()).hexdigest())


class HereTollClient:
    def __init__(self, *, max_http_requests: int = 1, timeout_seconds: float = 30,
                 api_key: str | None = None, opener=urlopen):
        if (isinstance(max_http_requests, bool) or not isinstance(max_http_requests, int)
                or not 1 <= max_http_requests <= 5):
            raise ValueError("el piloto admite de 1 a 5 solicitudes HTTP")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds debe ser positivo y finito")
        self.max_http_requests = max_http_requests
        self.timeout_seconds = timeout_seconds
        self._api_key = api_key if api_key is not None else os.environ.get("HERE_API_KEY")
        self.opener = opener
        self.http_requests_made = 0

    def execute(self, plan: HerePlan, *, execute: bool = False) -> HerePlan | dict:
        if not execute:
            return plan
        if not plan.parameters.get("departureTime"):
            raise HereError("falta una fecha de viaje con zona horaria; no se realizó ninguna solicitud")
        if not self._api_key:
            raise HereError("falta HERE_API_KEY; no se realizó ninguna solicitud")
        if self.http_requests_made >= self.max_http_requests:
            raise HereError("presupuesto HTTP agotado")
        # El endpoint es fijo. Solo el transporte conoce la URL autenticada.
        request = Request(ENDPOINT + "?" + urlencode({**plan.parameters, "apiKey": self._api_key}),
                          headers={"Accept": "application/json"}, method="GET")
        self.http_requests_made += 1
        try:
            with self.opener(request, timeout=self.timeout_seconds) as response:
                status, body = response.status, response.read()
        except HTTPError as exc:
            raise HereError(f"HERE respondió HTTP {exc.code}; piloto detenido") from None
        except (URLError, TimeoutError, OSError):
            raise HereError("falló la conexión con HERE; piloto detenido sin reintentos") from None
        if not 200 <= status < 300:
            raise HereError(f"HERE respondió HTTP {status}; piloto detenido")
        try:
            payload = json.loads(body)
        except (ValueError, UnicodeError):
            raise HereError("HERE devolvió una respuesta no JSON") from None
        if not isinstance(payload, dict):
            raise HereError("HERE devolvió un JSON con estructura inesperada")
        # Algunos proveedores reflejan parámetros en los mensajes de error.
        def redact(value):
            if isinstance(value, str):
                return value.replace(self._api_key, "[REDACTED]")
            if isinstance(value, list):
                return [redact(v) for v in value]
            if isinstance(value, dict):
                return {redact(k): redact(v) for k, v in value.items()}
            return value
        return redact(payload)


def inspect_response(payload: dict) -> dict:
    """Inventario para revisión; no calcula un total económico automático.

    Los fare.id pueden repetirse entre secciones: se conservan sus ubicaciones
    y se marcan para deduplicar durante la revisión del recorrido completo.
    """
    routes = payload.get("routes")
    if not isinstance(routes, list) or len(routes) != 1 or not isinstance(routes[0], dict):
        raise HereError("se esperaba exactamente una ruta HERE")
    route = routes[0]
    sections = route.get("sections")
    if not isinstance(sections, list) or not sections:
        raise HereError("la respuesta no contiene secciones de ruta")
    notices, fares = [], []
    for scope in (payload, route, *sections):
        if not isinstance(scope, dict):
            raise HereError("sección de ruta inválida")
        raw_notices = scope.get("notices", [])
        if not isinstance(raw_notices, list):
            raise HereError("lista de avisos inválida")
        notices.extend(n.get("code", "unknown") for n in raw_notices if isinstance(n, dict))
    distance, duration = 0.0, 0.0
    geometry_complete = True
    for i, section in enumerate(sections):
        summary = section.get("summary", {})
        if not isinstance(summary, dict):
            raise HereError("resumen de ruta inválido")
        values = (summary.get("length"), summary.get("duration"))
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in values):
            raise HereError("distancia o duración ausente/inválida")
        distance += values[0]; duration += values[1]
        geometry_complete &= isinstance(section.get("polyline"), str) and bool(section["polyline"])
        tolls = section.get("tolls", [])
        if not isinstance(tolls, list):
            raise HereError("lista de peajes inválida")
        for j, toll in enumerate(tolls):
            if not isinstance(toll, dict) or not isinstance(toll.get("fares", []), list):
                raise HereError("opciones de peaje inválidas")
            for fare in toll.get("fares", []):
                if not isinstance(fare, dict) or not isinstance(fare.get("price", {}), dict):
                    raise HereError("tarifa inválida")
                price = fare.get("price", {})
                value = price.get("value")
                valid = (price.get("type") == "value" and price.get("currency") == "EUR"
                         and not isinstance(value, bool) and isinstance(value, (int, float))
                         and math.isfinite(value) and value >= 0)
                fares.append({"section": i, "toll_index": j, "fare_id": fare.get("id", ""),
                              "toll_system": toll.get("tollSystem", ""),
                              "toll_systems": toll.get("tollSystems", []),
                              "payment_methods": fare.get("paymentMethods", []),
                              "amount_eur": value if valid else None,
                              "reason": fare.get("reason", ""), "price_valid": valid})
    return {"provider_route_id": route.get("id"), "distance_m": distance, "duration_s": duration,
            "geometry_complete": geometry_complete, "notice_codes": notices, "fares": fares,
            "economic_status": "UNVERIFIED_PROVIDER_ESTIMATE" if fares else "UNKNOWN_NOT_ZERO",
            "total_toll_eur": None, "ors_route_equivalent": False}
