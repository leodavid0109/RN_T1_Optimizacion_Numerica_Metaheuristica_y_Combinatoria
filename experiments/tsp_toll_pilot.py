"""Prepara cinco casos offline; --execute habilita un piloto HERE limitado.

Uso: python -m experiments.tsp_toll_pilot --help
No modifica matrices económicas ni resultados experimentales publicados.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import csv
import gzip
import json
from pathlib import Path

from src.config import load_config
from src.tsp.cities import load_city_catalog
from src.tsp.etl.here import ENDPOINT, HereError, HereTollClient, inspect_response, plan_route


def prepare_cases(cfg: dict, departure_time: str | None = None, case_ids: list[str] | None = None) -> list[dict]:
    if cfg.get("schema_version") != 1 or cfg.get("provider") != "HERE" or cfg.get("transport_mode") != "car":
        raise ValueError("se requiere el esquema 1 del piloto HERE para turismo")
    cities = {c.city_id: c for c in load_city_catalog(cfg["city_catalog"])}
    cases = cfg["cases"]
    ids = [case["id"] for case in cases]
    if not cases or len(cases) > 5 or len(set(ids)) != len(ids):
        raise ValueError("el piloto requiere de 1 a 5 casos con identificadores únicos")
    if case_ids and (len(set(case_ids)) != len(case_ids) or set(case_ids) - set(ids)):
        raise ValueError("casos desconocidos o repetidos")
    selected = [case for case in cases if not case_ids or case["id"] in case_ids]
    pairs = {(case["origin_id"], case["destination_id"]) for case in selected}
    references = {}
    for path in sorted(Path(cfg["ors_routes"]).glob("*.jsonl.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            for line in stream:
                route = json.loads(line)
                pair = (route["origin_id"], route["destination_id"])
                if pair in pairs:
                    if pair in references:
                        raise ValueError("referencia ORS duplicada para un caso")
                    references[pair] = {key: route[key] for key in
                                        ("route_id", "geometry_sha256", "distance_m", "duration_s", "acquired_at")}
    records = []
    for case in selected:
        a, b = cities[case["origin_id"]], cities[case["destination_id"]]
        if a.city_id == b.city_id or (a.city_id, b.city_id) not in references:
            raise ValueError("el caso debe corresponder a un arco ORS publicado")
        plan = plan_route(case["id"], (a.latitude, a.longitude), (b.latitude, b.longitude),
                          departure_time or cfg.get("departure_time"))
        records.append({**case, "origin_name": a.name, "destination_name": b.name,
                        "request": asdict(plan), "ors_reference": references[(a.city_id, b.city_id)]})
    return records


def run_pilot(cfg: dict, output: Path, *, execute: bool = False, departure_time: str | None = None,
              case_ids: list[str] | None = None, max_requests: int | None = None,
              client: HereTollClient | None = None) -> dict:
    records = prepare_cases(cfg, departure_time, case_ids)
    limit = cfg["max_http_requests"] if max_requests is None else max_requests
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 5:
        raise ValueError("el límite HTTP debe estar entre 1 y 5")
    if execute and len(records) > limit:
        raise ValueError("seleccione tantos casos como permita el límite HTTP; no se ejecutó ninguno")
    if execute and not all(r["request"]["parameters"]["departureTime"] for r in records):
        raise ValueError("--execute requiere --departure-time con zona horaria")
    # Destino exclusivo: no se reemplaza ni se reejecuta silenciosamente un piloto anterior.
    output.mkdir(parents=True, exist_ok=False)
    manifest = {"schema_version": 1, "provider": "HERE", "endpoint": ENDPOINT,
                "mode": "execute" if execute else "offline", "max_http_requests": limit,
                "prepared_at": datetime.now(timezone.utc).isoformat(), "cases": records,
                "http_requests_made": 0, "status": "prepared", "outcomes": []}
    write_json(output / "plan.json", manifest)
    fields = ["case_id", "origin_id", "destination_id", "official_reference", "travel_date",
              "payment_method", "api_total_eur_reviewed", "official_total_eur", "currency",
              "entry_exit_evidence", "all_toll_events_covered", "tariff_valid_from", "tariff_valid_through",
              "official_source_document", "source_page", "reviewer", "status", "notes"]
    with (output / "validation.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for record in records:
            writer.writerow({"case_id": record["id"], "origin_id": record["origin_id"],
                             "destination_id": record["destination_id"], "official_reference": record["official_reference"],
                             "travel_date": record["request"]["parameters"]["departureTime"],
                             "payment_method": cfg["payment_method_for_review"], "currency": "EUR",
                             "all_toll_events_covered": "false", "status": "PENDING"})
    if execute:
        client = client or HereTollClient(max_http_requests=limit, timeout_seconds=cfg["timeout_seconds"])
        if client.max_http_requests > limit or client.http_requests_made:
            raise ValueError("el cliente debe ser nuevo y respetar el límite del piloto")
        for record in records:
            data = record["request"]
            from src.tsp.etl.here import HerePlan
            plan = HerePlan(**data)
            try:
                payload = client.execute(plan, execute=True)
                write_json(output / f'{record["id"]}_raw.json', {
                    "queried_at": datetime.now(timezone.utc).isoformat(),
                    "request_sha256": plan.request_sha256, "request_parameters": plan.parameters,
                    "economic_status": "UNVERIFIED_PROVIDER_ESTIMATE", "raw_response": payload})
                inspection = inspect_response(payload)
                write_json(output / f'{record["id"]}_inspection.json', inspection)
                manifest["outcomes"].append({"case_id": record["id"], "status": "RECEIVED_PENDING_REVIEW"})
                # Una respuesta parcial/no disponible detiene el piloto antes de consumir más cupo.
                if (not inspection["geometry_complete"] or any(
                    code in {"tollsDataUnavailable", "tollsDataTemporarilyUnavailable", "currencyUnsupported"}
                    for code in inspection["notice_codes"]
                )):
                    manifest["status"] = "stopped_incomplete_response"
                    break
            except HereError as exc:
                manifest["outcomes"].append({"case_id": record["id"], "status": "ERROR", "error": str(exc)})
                manifest["status"] = "stopped_error"
                break
        else:
            manifest["status"] = "received_pending_validation"
        manifest["http_requests_made"] = client.http_requests_made
    write_json(output / "run.json", manifest)
    return manifest


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/tsp_toll_pilot.yaml")
    parser.add_argument("--output", type=Path, default=Path("data/raw/here_toll_pilot/preparation"))
    parser.add_argument("--execute", action="store_true", help="realiza solicitudes; por defecto solo prepara")
    parser.add_argument("--departure-time", help="fecha de viaje ISO 8601 con zona explícita")
    parser.add_argument("--case", action="append", dest="cases", help="selecciona un caso del YAML; repetible")
    parser.add_argument("--max-requests", type=int, help="máximo de solicitudes HTTP, entre 1 y 5")
    args = parser.parse_args(argv)
    try:
        result = run_pilot(load_config(args.config), args.output, execute=args.execute,
                           departure_time=args.departure_time, case_ids=args.cases, max_requests=args.max_requests)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(2, f"No se pudo preparar/ejecutar el piloto: {exc}\n")
    print(json.dumps({"status": result["status"], "cases": len(result["cases"]),
                      "http_requests_made": result["http_requests_made"], "output": str(args.output)}, ensure_ascii=False))
    return 1 if result["status"].startswith("stopped") else 0


if __name__ == "__main__":
    raise SystemExit(main())
