"""Audita archivos y respuestas de un lote PTV sin hacer llamadas a la API."""
import argparse
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import sqlite3

from src.tsp.etl.ptv import decode_geometry
from src.tsp.etl.ptv_collection import atomic_json, digest, load_json


def verify(root, batch, before=None):
    plan = load_json(root / "manifest.json")
    routes = [r for r in plan["routes"] if r["batch"] == batch]
    if not routes:
        raise ValueError("el lote no existe")
    db = sqlite3.connect((root / "collection.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    errors, features, restricted, unknown_prices, approximated = [], [], [], [], []
    vat_statuses = Counter()
    successful_repeats = []
    try:
        if db.execute("SELECT value FROM metadata WHERE key='manifest_sha256'").fetchone()[0] != digest(plan):
            raise ValueError("manifiesto y diario no coinciden")
        for route in routes:
            label = f'{route["origin_id"]}__{route["destination_id"]}'
            try:
                row = db.execute("SELECT * FROM routes WHERE request_id=?", (route["request_id"],)).fetchone()
                if row is None or row["status"] != "received":
                    raise ValueError("ruta pendiente o sin exportación válida")
                raw = json.loads(row["response_json"])
                target = root / "routes" / label
                envelope = load_json(target / "response.json")
                data = load_json(target / "route.json")
                feature = load_json(target / "route.geojson")
                checks = {
                    "response_hash": digest(raw) == row["response_sha256"] == envelope["response_sha256"] == digest(envelope["raw_response"]),
                    "request_hash": digest(route["request"]) == route["request_id"] == data["request_id"],
                    "attributes": feature["type"] == "Feature" and feature["properties"] == data,
                    "geometry": feature["geometry"] == decode_geometry(raw["polyline"]) and digest(feature["geometry"]) == data["geometry_sha256"],
                    "distance_duration": data["distance_m"] == raw["distance"] and data["duration_s"] == raw["travelTime"],
                    "endpoints_ids": (data["origin_id"], data["destination_id"]) == (route["origin_id"], route["destination_id"]),
                    "restrictions": data["violated"] is raw["violated"],
                    "provider_estimate": data["official_total_eur"] is None and not data["ready_for_economic_matrix"],
                }
                for name, passed in checks.items():
                    if not passed:
                        raise ValueError(f"falló comprobación {name}")
                prices = (raw.get("toll") or {}).get("costs", {}).get("prices", [])
                net = prices[0]["price"] if len(prices) == 1 and prices[0]["currency"] == "EUR" else None
                if data["toll_excl_vat_eur"] != (str(net) if net is not None else None):
                    raise ValueError("el neto no coincide con la respuesta")
                if data["vat_status"] == "ES_21_PERCENT_APPLIED":
                    if not raw["toll"]["sections"] or any(s.get("countryCode") != "ES" for s in raw["toll"]["sections"]):
                        raise ValueError("IVA español aplicado sin secciones españolas")
                    expected = (Decimal(str(net)) * Decimal("1.21")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    if Decimal(data["toll_incl_vat_eur"]) != expected:
                        raise ValueError("IVA distinto del cálculo sobre el neto")
                elif data["vat_status"] == "COUNTRY_VAT_RATES_APPLIED":
                    codes = {section["countryCode"] for section in raw["toll"]["sections"]}
                    countries = raw["toll"]["costs"].get("countries", [])
                    amounts = {c["countryCode"]: Decimal(str(c["price"]["price"])) for c in countries if c["price"]["currency"] == "EUR"}
                    if len(codes) == 1:
                        amounts = {next(iter(codes)): Decimal(str(net))}
                    if set(amounts) != codes or not codes <= {"ES", "PT"} or sum(amounts.values()) != Decimal(str(net)):
                        raise ValueError("desglose fiscal distinto del neto por país")
                    pt_events = [e for e in raw.get("events", []) if e.get("countryCode") == "PT" and "toll" in e]
                    if "PT" in codes and (not pt_events or not all(36 <= e["latitude"] <= 43 and -10 <= e["longitude"] <= -6 for e in pt_events)):
                        raise ValueError("IVA portugués sin confirmar región continental")
                    expected_parts = {c: (amount * (Decimal("1.21") if c == "ES" else Decimal("1.23"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                                      for c, amount in amounts.items()}
                    saved_parts = {c["country_code"]: Decimal(c["gross_eur"]) for c in data["vat_breakdown"]}
                    if saved_parts != expected_parts or Decimal(data["toll_incl_vat_eur"]) != sum(expected_parts.values()):
                        raise ValueError("IVA distinto del cálculo por país")
                elif data["vat_status"] == "PROVIDER_ZERO_UNVERIFIED_COVERAGE":
                    if Decimal(str(net)) != 0 or data["toll_incl_vat_eur"] != "0.00":
                        raise ValueError("cero no sustentado por la respuesta")
                elif data["toll_incl_vat_eur"] is not None:
                    raise ValueError("precio con IVA sin regla fiscal reconocida")
                if data["toll_incl_vat_eur"] is None:
                    unknown_prices.append(label)
                vat_statuses[data["vat_status"]] += 1
                if data["violated"]:
                    restricted.append({"route": label, "events": data["violation_events"]})
                if data["contains_approximated_sections"]:
                    approximated.append(label)
                successes = db.execute("SELECT count(*) FROM attempts WHERE request_id=? AND http_status BETWEEN 200 AND 299", (route["request_id"],)).fetchone()[0]
                if successes > 1:
                    successful_repeats.append(label)
                features.append({"type": "Feature", "geometry": feature["geometry"], "properties": {
                    k: data[k] for k in ["request_id", "origin_id", "destination_id", "distance_m", "duration_s",
                                         "toll_excl_vat_eur", "toll_incl_vat_eur", "vat_status", "violated"]}})
            except (ValueError, KeyError, TypeError, OSError) as exc:
                errors.append({"route": label, "error": str(exc)})
        unchanged = None
        new_attempts = None
        if before:
            unchanged = True
            snapshot = load_json(before)
            for request_id, old_hash in snapshot["all_received"].items():
                current = db.execute("SELECT response_sha256 FROM routes WHERE request_id=?", (request_id,)).fetchone()
                unchanged = unchanged and current is not None and current[0] == old_hash
            new_attempts = db.execute("SELECT count(*) FROM attempts").fetchone()[0] - snapshot["attempts_before"]
        report = {"batch": batch, "expected_routes": len(routes), "verified_routes": len(features),
                  "with_vat_price": len(features) - len(unknown_prices), "vat_status_counts": dict(vat_statuses),
                  "restricted_routes": restricted, "approximated_toll_routes": approximated,
                  "unknown_vat_price_routes": unknown_prices, "previous_responses_unchanged": unchanged,
                  "duplicate_successful_queries": successful_repeats, "new_http_attempts_since_snapshot": new_attempts,
                  "errors": errors, "all_storage_checks_passed": not errors and not successful_repeats and unchanged is not False,
                  "all_vat_prices_available": len(features) == len(routes) and not unknown_prices,
                  "official_tariffs_certified": False, "economic_matrix_updated": False}
        atomic_json(root / f"batch_{batch:03d}_verification.json", report)
        atomic_json(root / f"batch_{batch:03d}_routes.geojson", {"type": "FeatureCollection", "features": features})
        return report
    finally:
        db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/raw/ptv_routes/spain_20261209"))
    parser.add_argument("--batch", type=int, default=1)
    parser.add_argument("--before", type=Path)
    args = parser.parse_args(argv)
    result = verify(args.output, args.batch, args.before)
    print(json.dumps({k: v for k, v in result.items() if k not in {"restricted_routes", "errors"}}, ensure_ascii=False))
    return 0 if result["all_storage_checks_passed"] and result["all_vat_prices_available"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
