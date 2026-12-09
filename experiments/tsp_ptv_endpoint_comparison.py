"""Compara una ruta PTV por extremos con ORS y el piloto PTV por trazado.

Una única solicitud HTTP con --execute. Por defecto solo prepara sin red.
"""
from __future__ import annotations

import argparse
import csv
from decimal import Decimal, ROUND_HALF_UP
import getpass
from hashlib import sha256
from html import escape
import json
from pathlib import Path

import numpy as np

from experiments.tsp_toll_pilot_ptv import digest, read_json, write_json, _feature
from src.tsp.etl.ptv import PtvClient, PtvError, inspect_tolls, utc_now

DEFAULT_REFERENCE = Path("data/raw/ptv_toll_pilot/ap9_prueba_1")
DEFAULT_COMPONENTS = Path("data/datasets/spain_tsp_economic_20261013/toll_components.csv")


def file_digest(path):
    return sha256(path.read_bytes()).hexdigest()


def prepare(reference: Path, client: PtvClient) -> tuple[dict, dict]:
    source = read_json(reference / "plan.json")
    run = read_json(reference / "run.json")
    original = read_json(reference / "ors_original.geojson")["geometry"]
    if digest(original["coordinates"]) != source["ors_geometry_sha256"]:
        raise ValueError("el original ORS no coincide con su hash")
    coordinates = original["coordinates"]
    request = client.get_route_between(coordinates[0][:2], coordinates[-1][:2], run["departure_time"])
    return {"schema_version": 1, "case_id": source["case_id"], "mode": "ENDPOINTS_ONLY",
            "reference_dir": str(reference), "ors_geometry_sha256": source["ors_geometry_sha256"],
            "reference_inspection_sha256": file_digest(reference / "inspection.json"),
            "origin_id": source["origin_id"], "destination_id": source["destination_id"],
            "origin_lon_lat": coordinates[0][:2], "destination_lon_lat": coordinates[-1][:2],
            "departure_time": run["departure_time"], "request": request, "max_http_requests": 1,
            "input_positions_sent": 2}, original


def lines(geometry):
    return [geometry["coordinates"]] if geometry["type"] == "LineString" else geometry["coordinates"]


def geometry_comparison(original, candidate):
    """Distancias punto-línea aproximadas bidireccionales; no prueban equivalencia vial."""
    originals, candidates = lines(original), lines(candidate)
    latitude = np.mean([p[1] for line in originals for p in line])
    scale = np.array([111195 * np.cos(np.deg2rad(latitude)), 111195])
    def deviations(source, target):
        segments = np.concatenate([np.stack([np.asarray(line)[:-1, :2], np.asarray(line)[1:, :2]], axis=1)
                                   for line in target]) * scale
        start, end = segments[:, 0], segments[:, 1]
        vector = end - start
        denominator = np.maximum((vector * vector).sum(axis=1), 1e-12)
        distances = []
        for point in np.concatenate([np.asarray(line)[:, :2] for line in source]) * scale:
            fraction = np.clip(((point - start) * vector).sum(axis=1) / denominator, 0, 1)
            distances.append(float(np.sqrt(((start + fraction[:, None] * vector - point) ** 2).sum(axis=1)).min()))
        return {"median_m": float(np.median(distances)), "p95_m": float(np.percentile(distances, 95)),
                "max_m": max(distances)}
    return {"method": "local_equirectangular_vertex_to_segment_distances",
            "ors_to_candidate": deviations(originals, candidates),
            "candidate_to_ors": deviations(candidates, originals), "road_equivalence_verified": False}


def gross(value):
    if value is None:
        return None
    return str((Decimal(str(value)) * Decimal("1.21")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def compare(reference: Path, inspection: dict, components: Path = DEFAULT_COMPONENTS) -> dict:
    source = read_json(reference / "plan.json")
    original = read_json(reference / "ors_original.geojson")["geometry"]
    matched = read_json(reference / "inspection.json")
    with components.open(encoding="utf-8", newline="") as stream:
        rows = [r for r in csv.DictReader(stream) if (r["origin_id"], r["destination_id"]) ==
                (source["origin_id"], source["destination_id"])]
    if len(rows) != 1 or rows[0]["route_id"] != source["ors_route_id"]:
        raise ValueError("los componentes económicos no corresponden a la ruta ORS de referencia")
    row = rows[0]
    records = [
        {"method": "ORS publicado", "distance_m": source["ors_distance_m"], "duration_s": source["ors_duration_s"],
         "toll_excl_vat_eur": None, "toll_incl_vat_eur": row["toll_eur_base"],
         "toll_status": row["toll_status"]},
        {"method": "PTV por trazado ORS", "distance_m": matched["distance_m"], "duration_s": matched["duration_s"],
         "toll_excl_vat_eur": matched["provider_total_excl_vat_eur"],
         "toll_incl_vat_eur": gross(matched["provider_total_excl_vat_eur"]), "toll_status": matched["economic_status"]},
        {"method": "PTV solo extremos", "distance_m": inspection["distance_m"], "duration_s": inspection["duration_s"],
         "toll_excl_vat_eur": inspection["provider_total_excl_vat_eur"],
         "toll_incl_vat_eur": gross(inspection["provider_total_excl_vat_eur"]), "toll_status": inspection["economic_status"]}]
    old, new = records[1]["toll_incl_vat_eur"], records[2]["toll_incl_vat_eur"]
    reference_gross = Decimal("16.35") # Referencia derivada y documentada del trayecto estándar, no certificación de accesos.
    delta = None if new is None or old is None else str(Decimal(new) - Decimal(old))
    ref_delta = None if new is None else str(Decimal(new) - reference_gross)
    return {"status": "RECEIVED_PENDING_GEOMETRY_AND_TARIFF_VALIDATION", "records": records,
            "endpoint_minus_track_toll_gross_eur": delta,
            "endpoint_minus_standard_reference_gross_eur": ref_delta,
            "standard_journey_reference_gross_eur": str(reference_gross),
            "standard_reference_is_direct_official_full_journey_row": False,
            "endpoint_vs_ors_geometry": geometry_comparison(original, inspection["geometry"]),
            "endpoint_vs_matched_ptv_geometry": geometry_comparison(matched["geometry"], inspection["geometry"]),
            "toll_sections": inspection["toll_sections"], "toll_events": inspection["events"],
            "warnings": inspection["warnings"], "economic_matrix_updated": False}


def save_comparison(output: Path, reference: Path, inspection: dict, components: Path):
    result = compare(reference, inspection, components)
    write_json(output / "comparison.json", result)
    original = read_json(reference / "ors_original.geojson")["geometry"]
    old = read_json(reference / "inspection.json")["geometry"]
    geometries = [(original, "ORS original"), (old, "PTV por trazado"), (inspection["geometry"], "PTV solo extremos")]
    write_json(output / "comparison.geojson", {"type": "FeatureCollection", "features": [_feature(g, n) for g, n in geometries]})
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 7))
    for (geometry, label), style in zip(geometries, ["-", "--", ":"]):
        for i, line in enumerate(lines(geometry)):
            ax.plot([p[0] for p in line], [p[1] for p in line], style, label=label if i == 0 else None, linewidth=1.5)
    ax.set(xlabel="Longitud", ylabel="Latitud", title="A Coruña-Pontevedra: comparación de trazados")
    ax.set_aspect(1.3); ax.legend(); ax.grid(alpha=0.2); fig.tight_layout()
    fig.savefig(output / "comparison.png", dpi=150); plt.close(fig)
    table = "".join(f'<tr><td>{escape(r["method"])}</td><td>{r["distance_m"]/1000:.3f}</td>'
                    f'<td>{r["duration_s"]/60:.2f}</td><td>{r["toll_incl_vat_eur"]}</td><td>{escape(r["toll_status"])}</td></tr>'
                    for r in result["records"])
    (output / "comparison.html").write_text(f'''<!doctype html><html lang="es"><meta charset="utf-8">
<title>PTV por extremos frente a ORS</title><style>body{{font:16px/1.5 system-ui;max-width:1100px;margin:35px auto;padding:20px}}td,th{{padding:10px;border-bottom:1px solid #ddd;text-align:left}}img{{max-width:100%}}</style>
<h1>A Coruña-Pontevedra: ruta por extremos</h1><p>Perfil EUR_CAR, modo FAST, tráfico CONSTANT y misma fecha que el piloto por trazado.
Se enviaron solo dos puntos. Las respuestas y geometrías anteriores permanecen intactas.</p>
<table><tr><th>Método</th><th>km</th><th>min</th><th>Peaje con IVA (EUR)</th><th>Estado del precio</th></tr>{table}</table>
<p>Los importes PTV con IVA se obtienen aplicando el 21 % a la respuesta sin IVA del caso español.
El peaje ORS publicado es una inferencia de composición tarifaria, no un precio verificado por recorrido.</p>
<p>Diferencia de peaje PTV extremos menos PTV por trazado: {result['endpoint_minus_track_toll_gross_eur']} EUR.
Diferencia frente a la referencia estándar de 16,35 EUR: {result['endpoint_minus_standard_reference_gross_eur']} EUR.</p>
<img src="comparison.png" alt="ORS, PTV por trazado y PTV por extremos">
<p>Una ruta diferente puede tener un peaje diferente. Las distancias geométricas son aproximaciones entre puntos y segmentos;
no certifican calzada, accesos, sentido ni equivalencia tarifaria. Revisar secciones y eventos de la respuesta.
Ninguna matriz económica se actualiza.</p></html>''', encoding="utf-8")
    return result


def existing_mode(output: Path, plan: dict) -> tuple[str, dict | None]:
    """Permite retomar preparación o fallo de conexión; una respuesta siempre se reutiliza."""
    if not output.exists():
        return "new", None
    if not output.is_dir() or not (output / "plan.json").is_file() or not (output / "run.json").is_file():
        raise ValueError("el destino existe pero no es una ejecución reconocida de este piloto")
    if read_json(output / "plan.json") != plan:
        raise ValueError("la carpeta corresponde a otra referencia o condiciones; use otro destino")
    original = read_json(output / "ors_original.geojson")["geometry"]
    if digest(original["coordinates"]) != plan["ors_geometry_sha256"]:
        raise ValueError("la geometría guardada cambió; no se sobrescribirá")
    state = read_json(output / "run.json")
    if (output / "response.json").is_file():
        return "cached", state
    if state.get("status") == "prepared" and state.get("http_requests_made", 0) == 0:
        return "prepared", state
    requests = state.get("requests", [])
    last = requests[-1] if requests else {}
    if (state.get("status") == "stopped_error" and last.get("connection_failed") is True
            and "http_status" not in last):
        return "connection_retry", state
    raise ValueError("el intento anterior no falló por conexión y no tiene respuesta reutilizable; "
                     "revise run.json antes de hacer otra consulta")


def attempt_history(previous: dict | None) -> list[dict]:
    if not previous:
        return []
    if "attempts" in previous:
        return list(previous["attempts"])
    # Compatibilidad con las ejecuciones creadas antes de registrar historial.
    if previous.get("http_requests_made", 0):
        return [{k: previous[k] for k in ["prepared_at", "status", "http_requests_made", "requests", "error"] if k in previous}]
    return []


def run(output: Path, reference: Path, *, execute=False, review_only=False, client=None, components=DEFAULT_COMPONENTS):
    client = client or PtvClient(max_http_requests=1)
    if client.max_http_requests != 1 or client.http_requests_made:
        raise ValueError("esta comparación requiere un cliente nuevo limitado a una solicitud")
    plan, original = prepare(reference, client)
    mode, previous = existing_mode(output, plan)
    history = attempt_history(previous)
    total = sum(attempt.get("http_requests_made", 0) for attempt in history)
    if review_only and mode != "cached":
        raise ValueError("no hay respuesta guardada para revisar; use --execute para consultar")
    if mode == "cached":
        inspection = inspect_tolls(read_json(output / "response.json")["raw_response"])
        write_json(output / "inspection.json", inspection)
        write_json(output / "ptv_endpoints.geojson", _feature(inspection["geometry"], "PTV solo extremos"))
        result = save_comparison(output, reference, inspection, components)
        state = {**previous, "status": result["status"], "http_requests_made": 0,
                 "http_requests_total": total, "response_reused": True, "requests": [],
                 "attempts": history, "last_review_at": utc_now(), "error": None,
                 "endpoint_minus_track_toll_gross_eur": result["endpoint_minus_track_toll_gross_eur"],
                 "endpoint_toll_excl_vat_eur": inspection["provider_total_excl_vat_eur"]}
        write_json(output / "run.json", state)
        return state
    if not execute and previous is not None:
        return {**previous, "retry_allowed": mode == "connection_retry"}
    if execute:
        client.require_key()
    if mode == "new":
        output.mkdir(parents=True, exist_ok=False)
        write_json(output / "plan.json", plan)
        write_json(output / "ors_original.geojson", _feature(original, "ORS original"))
    state = {"status": "prepared", "http_requests_made": 0, "http_requests_total": total,
             "prepared_at": utc_now(), "attempts": history, "response_reused": False}
    write_json(output / "run.json", state)
    if not execute:
        return state
    state["status"] = "request_started"
    write_json(output / "run.json", state)
    try:
        raw = client.get_route_between(plan["origin_lon_lat"], plan["destination_lon_lat"], plan["departure_time"], execute=True)
        write_json(output / "response.json", {"received_at": utc_now(), "raw_response": raw})
        inspection = inspect_tolls(raw)
        write_json(output / "inspection.json", inspection)
        write_json(output / "ptv_endpoints.geojson", _feature(inspection["geometry"], "PTV solo extremos"))
        result = save_comparison(output, reference, inspection, components)
        state.update(status=result["status"], endpoint_minus_track_toll_gross_eur=result["endpoint_minus_track_toll_gross_eur"],
                     endpoint_toll_excl_vat_eur=inspection["provider_total_excl_vat_eur"])
    except PtvError as exc:
        state.update(status="stopped_error", error=str(exc))
    finally:
        state.update(http_requests_made=client.http_requests_made, requests=client.log)
        history.append({k: state[k] for k in ["prepared_at", "status", "http_requests_made", "requests", "error"] if k in state})
        state.update(attempts=history, http_requests_total=total + client.http_requests_made)
        write_json(output / "run.json", state)
    return state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-dir", type=Path, default=DEFAULT_REFERENCE)
    parser.add_argument("--output", type=Path, default=Path("data/raw/ptv_toll_pilot/ap9_extremos_preparation"))
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--review-only", action="store_true", help="regenera comparación de una respuesta guardada sin HTTP")
    parser.add_argument("--prompt-key", action="store_true")
    args = parser.parse_args(argv)
    if args.execute and args.review_only or args.prompt_key and not args.execute:
        parser.error("--review-only no consulta red; --prompt-key requiere --execute")
    try:
        client = PtvClient(max_http_requests=1)
        plan, _ = prepare(args.reference_dir, client)
        mode, _ = existing_mode(args.output, plan)
        if args.review_only and mode != "cached":
            parser.error("no hay response.json para revisar")
        if args.prompt_key and mode != "cached":
            client = PtvClient(max_http_requests=1, api_key=getpass.getpass("PTV_API_KEY (oculta): "))
        result = run(args.output, args.reference_dir, execute=args.execute, review_only=args.review_only, client=client)
    except (ValueError, OSError, KeyError, PtvError) as exc:
        parser.exit(2, f"Comparación PTV: {exc}\n")
    print(json.dumps({k: v for k, v in result.items() if k in ["status", "http_requests_made", "http_requests_total", "response_reused", "error",
                     "endpoint_minus_track_toll_gross_eur", "endpoint_toll_excl_vat_eur"]}, ensure_ascii=False))
    return 1 if result["status"] == "stopped_error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
