"""Piloto PTV de un trazado ORS. Sin --execute solo prepara archivos locales."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone, timedelta
import getpass
from hashlib import sha256
import gzip
import json
from pathlib import Path

from src.config import load_config
from src.tsp.etl.ptv import (PtvClient, PtvError, track_payload, matched_route,
                             matching_quality, inspect_tolls, utc_now, validate_time)


def digest(value) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def prepare(cfg: dict) -> tuple[dict, dict, dict]:
    if cfg.get("schema_version") != 1 or cfg.get("provider") != "PTV" or cfg.get("profile") != "EUR_CAR":
        raise ValueError("se requiere esquema 1 de PTV con perfil EUR_CAR")
    pair = cfg["origin_id"], cfg["destination_id"]
    route = None
    for path in sorted(Path(cfg["ors_routes"]).glob("*.jsonl.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            for line in stream:
                candidate = json.loads(line)
                if (candidate["origin_id"], candidate["destination_id"]) == pair:
                    if route is not None:
                        raise ValueError("hay más de una geometría ORS para el caso")
                    route = candidate
    if route is None:
        raise ValueError("no se encontró la ruta ORS publicada")
    geometry = route["geometry"]
    if digest(geometry["coordinates"]) != route["geometry_sha256"]:
        raise ValueError("el hash de la geometría ORS no coincide con el publicado")
    payload = track_payload(geometry, cfg["max_track_positions"])
    plan = {"schema_version": 1, "provider": "PTV", "case_id": cfg["case_id"],
            "profile": cfg["profile"], "origin_id": pair[0], "destination_id": pair[1],
            "official_reference": cfg["official_reference"],
            "ors_route_id": route["route_id"], "ors_geometry_sha256": route["geometry_sha256"],
            "ors_distance_m": route["distance_m"], "ors_duration_s": route["duration_s"],
            "ors_acquired_at": route["acquired_at"], "positions": len(payload["positions"]),
            "mapmatch_request_sha256": digest(payload), "simplified": False,
            "request_count_minimum": 3, "route_count": 1, "tax_basis": "EXCLUDING_VAT"}
    return plan, geometry, payload


def _feature(geometry, provider):
    return {"type": "Feature", "properties": {"provider": provider, "equivalence": "PENDING_REVIEW"},
            "geometry": geometry}


def plot_comparison(original, routed, target: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7, 6))
    for geometry, name, style in [(original, "ORS original", "-"), (routed, "PTV para revisión", "--")]:
        lines = [geometry["coordinates"]] if geometry["type"] == "LineString" else geometry["coordinates"]
        for i, line in enumerate(lines):
            ax.plot([p[0] for p in line], [p[1] for p in line], style, linewidth=1.4,
                    label=name if i == 0 else None)
    ax.set(xlabel="Longitud", ylabel="Latitud", title="Piloto de peajes: geometrías para revisión")
    ax.set_aspect(1.3)
    ax.legend()
    ax.grid(alpha=0.2)
    fig.tight_layout()
    fig.savefig(target, dpi=150)
    plt.close(fig)


def accept_matching(output: Path, state: dict, plan: dict, original: dict, matched: dict, source: str):
    if matched.get("matchedTrack", {}).get("id") != state["track_id"]:
        raise PtvError("el ajuste guardado no corresponde al track de esta ejecución")
    route_id, geometry = matched_route(matched, plan["positions"])
    quality = matching_quality(matched)
    quality["response_source"] = source
    if state.get("last_error"):
        state.setdefault("matching_recoveries", []).append({"at": utc_now(),
            "previous_status": state["status"], "previous_error": state["last_error"]})
    state["route_id"] = route_id
    state["matching_quality"] = quality
    state["status"] = "ready_for_toll_query"
    state["last_error"] = None
    write_json(output / "matching_quality.json", quality)
    write_json(output / "ptv_matched.geojson", _feature(geometry, "PTV Map Matching"))
    write_json(output / "matching_comparison.geojson", {"type": "FeatureCollection", "features": [
        _feature(original, "ORS original"), _feature(geometry, "PTV Map Matching")]})
    plot_comparison(original, geometry, output / "matching_comparison.png")
    write_json(output / "run.json", state)


def restore_matching(output: Path, state: dict, plan: dict, original: dict):
    """Recupera un ajuste ya recibido sin gastar solicitudes ni recrear el track."""
    for name in reversed(state["responses"]):
        if name.startswith("response_") and name.endswith("_matching.json") and Path(name).name == name:
            cached = read_json(output / name)["raw_response"]
            if cached.get("status") == "SUCCEEDED":
                accept_matching(output, state, plan, original, cached, name)
                return
            break


def run_pilot(cfg: dict, output: Path, *, execute=False, resume=False, departure_time=None,
              max_requests=None, client: PtvClient | None = None) -> dict:
    plan, original, body = prepare(cfg)
    limit = cfg["max_http_requests"] if max_requests is None else max_requests
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5:
        raise ValueError("el límite debe estar entre 1 y 5 solicitudes por invocación")
    polling = cfg["maximum_polling_period_ms"]
    if isinstance(polling, bool) or not isinstance(polling, int) or not 0 <= polling <= 10000:
        raise ValueError("el periodo de consulta debe estar entre 0 y 10.000 ms")
    if cfg["timeout_seconds"] <= polling / 1000 + 1:
        raise ValueError("el timeout debe superar la espera de consulta")
    if resume:
        previous = read_json(output / "plan.json")
        if previous != plan or digest(read_json(output / "mapmatch_request.json")) != plan["mapmatch_request_sha256"]:
            raise ValueError("la preparación cambió: no se puede reanudar con otra geometría/configuración")
        if digest(read_json(output / "ors_original.geojson")["geometry"]["coordinates"]) != plan["ors_geometry_sha256"]:
            raise ValueError("el original guardado no coincide con ORS")
        state = read_json(output / "run.json")
    else:
        state = {"schema_version": 1, "case_id": cfg["case_id"], "status": "prepared",
                 "prepared_at": utc_now(), "departure_time": None, "track_id": None,
                 "creation_started": False, "track_created_at": None, "route_id": None,
                 "http_requests_total": 0, "invocations": [], "responses": []}
    chosen_time = departure_time or state.get("departure_time") or cfg.get("departure_time")
    if execute:
        validate_time(chosen_time)
        if state["departure_time"] and chosen_time != state["departure_time"]:
            raise ValueError("la fecha de viaje difiere de la ejecución guardada")
        if not state["track_id"] and limit < 3:
            raise ValueError("la primera ejecución requiere presupuesto de al menos 3 solicitudes para una ruta")
        client = client or PtvClient(max_http_requests=limit, timeout_seconds=cfg["timeout_seconds"])
        if client.http_requests_made or client.max_http_requests > limit:
            raise ValueError("el cliente debe ser nuevo y respetar el límite")
        client.require_key() # Antes de crear carpetas o intentar conexiones.
    if not resume:
        output.mkdir(parents=True, exist_ok=False)
        write_json(output / "plan.json", plan)
        write_json(output / "mapmatch_request.json", body)
        write_json(output / "ors_original.geojson", _feature(original, "ORS"))
        write_json(output / "run.json", state)
        (output / "validation.csv").write_text(
            "case_id,official_source,source_page,tariff_valid_from,tariff_valid_through,vehicle,payment_method,"
            "api_excl_vat_eur,official_comparable_excl_vat_eur,official_payable_total_eur,"
            "geometry_verified,all_tolls_covered,reviewer,status\n"
            f'{cfg["case_id"]},,,,,EUR_CAR,,,,,false,false,,PENDING\n', encoding="utf-8")
    if resume and state["track_id"] and state["route_id"] is None:
        restore_matching(output, state, plan, original)
    if not execute:
        return state
    if state["status"] == "received_pending_validation":
        return state # No repite ninguna llamada para una ejecución completada.
    state["departure_time"] = chosen_time
    state["last_error"] = None
    try:
        if state["track_id"] is None:
            if state["creation_started"]:
                raise PtvError("la creación anterior quedó sin identificador; revisar antes de reenviar")
            state["creation_started"] = True
            state["track_created_at"] = utc_now()
            write_json(output / "run.json", state)
            created = client.create_track(body, execute=True)
            save_response(output, state, "create", created)
            state["track_id"] = created.get("id")
            if not isinstance(state["track_id"], str) or not state["track_id"]:
                raise PtvError("la creación no devolvió identificador de track")
            write_json(output / "run.json", state)
        age = datetime.now(timezone.utc) - datetime.fromisoformat(state["track_created_at"])
        if age >= timedelta(hours=12):
            raise PtvError("el track supera la ventana de 12 horas; preparar un piloto nuevo")
        # Se reserva una solicitud para Routing; no hay esperas ni reintentos ocultos.
        while state["route_id"] is None and client.http_requests_made < limit - 1:
            matched = client.get_track(state["track_id"], polling_period_ms=polling, execute=True)
            save_response(output, state, "matching", matched)
            if matched.get("status") == "RUNNING":
                continue
            accept_matching(output, state, plan, original, matched, state["responses"][-1])
        if state["route_id"] is None:
            state["status"] = "pending_matching_resume_required"
            return state
        routed = client.get_tolls(state["route_id"], chosen_time, execute=True)
        save_response(output, state, "routing", routed)
        inspection = inspect_tolls(routed)
        inspection.update(ors_geometry_sha256=plan["ors_geometry_sha256"],
                          distance_difference_m=inspection["distance_m"] - plan["ors_distance_m"],
                          ors_time_preserved_s=plan["ors_duration_s"], matching_quality=state.get("matching_quality"))
        write_json(output / "inspection.json", inspection)
        write_json(output / "ptv_routed.geojson", _feature(inspection["geometry"], "PTV Routing"))
        write_json(output / "comparison.geojson", {"type": "FeatureCollection", "features": [
            _feature(original, "ORS original"), _feature(inspection["geometry"], "PTV Routing") ]})
        plot_comparison(original, inspection["geometry"], output / "comparison.png")
        state["status"] = "received_pending_validation"
    except PtvError as exc:
        state["status"] = "stopped_error"
        state["last_error"] = str(exc)
    finally:
        state["http_requests_total"] += client.http_requests_made
        state["invocations"].append({"at": utc_now(), "max_http_requests": limit,
                                     "http_requests_made": client.http_requests_made, "requests": client.log})
        write_json(output / "run.json", state)
    return state


def save_response(output: Path, state: dict, stage: str, payload: dict):
    name = f'response_{len(state["responses"]) + 1:04d}_{stage}.json'
    write_json(output / name, {"received_at": utc_now(), "stage": stage, "raw_response": payload})
    state["responses"].append(name)
    write_json(output / "run.json", state)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/tsp_toll_pilot_ptv.yaml")
    parser.add_argument("--output", type=Path, default=Path("data/raw/ptv_toll_pilot/preparation"))
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--resume", action="store_true", help="continúa el track guardado sin crear otro")
    parser.add_argument("--prompt-key", action="store_true", help="pide la clave oculta para este proceso")
    parser.add_argument("--departure-time", help="fecha ISO 8601 de viaje con zona explícita")
    parser.add_argument("--max-requests", type=int, help="tope HTTP por invocación, máximo 5")
    args = parser.parse_args(argv)
    if args.prompt_key and not args.execute:
        parser.error("--prompt-key solo se usa con --execute")
    try:
        cfg = load_config(args.config)
        client = None
        if args.prompt_key:
            client = PtvClient(max_http_requests=args.max_requests or cfg["max_http_requests"],
                               timeout_seconds=cfg["timeout_seconds"], api_key=getpass.getpass("PTV_API_KEY (oculta): "))
        result = run_pilot(cfg, args.output, execute=args.execute, resume=args.resume,
                           departure_time=args.departure_time, max_requests=args.max_requests, client=client)
    except (ValueError, OSError, KeyError, PtvError) as exc:
        parser.exit(2, f"Piloto PTV: {exc}\n")
    print(json.dumps({"status": result["status"], "case": result["case_id"],
                      "http_requests_total": result["http_requests_total"],
                      "error": result.get("last_error"), "output": str(args.output)}, ensure_ascii=False))
    if result["status"] == "pending_matching_resume_required":
        print("El ajuste sigue pendiente. Continúe con --execute --resume y el mismo --output.")
        return 3
    return 1 if result["status"] == "stopped_error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
