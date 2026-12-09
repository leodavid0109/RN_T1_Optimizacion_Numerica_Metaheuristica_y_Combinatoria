"""Audita la cobertura y todos los archivos de la colección PTV, sin red."""
import argparse
import json
from pathlib import Path
import sqlite3

from experiments.verify_tsp_ptv_batch import verify
from src.tsp.etl.ptv_collection import atomic_json, load_json


def verify_collection(root, before=None, emit=lambda event: None):
    plan = load_json(root / "manifest.json")
    reports = []
    for batch in range(1, plan["batch_count"] + 1):
        report = verify(root, batch, before)
        reports.append(report)
        emit({"batch": batch, "verified_routes": report["verified_routes"],
              "with_vat_price": report["with_vat_price"],
              "passed": report["all_storage_checks_passed"] and report["all_vat_prices_available"]})
    db = sqlite3.connect((root / "collection.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
    try:
        expected = {(a,b) for a in plan["city_order"] for b in plan["city_order"] if a != b}
        actual = [(r["origin_id"],r["destination_id"]) for r in plan["routes"]]
        result = {"city_count": len(plan["city_order"]), "expected_directed_routes": len(expected),
            "manifest_routes": len(actual), "exact_pair_coverage": set(actual) == expected and len(actual) == len(expected),
            "verified_routes": sum(r["verified_routes"] for r in reports),
            "with_vat_price": sum(r["with_vat_price"] for r in reports),
            "all_batches_passed": all(r["all_storage_checks_passed"] and r["all_vat_prices_available"] for r in reports),
            "restricted_routes": sum(len(r["restricted_routes"]) for r in reports),
            "approximated_toll_routes": sum(len(r["approximated_toll_routes"]) for r in reports),
            "unknown_vat_price_routes": sum(len(r["unknown_vat_price_routes"]) for r in reports),
            "previous_responses_unchanged": all(r["previous_responses_unchanged"] for r in reports) if before else None,
            "route_states": db.execute("SELECT status,count(*) FROM routes GROUP BY status").fetchall(),
            "attempt_states": db.execute("SELECT status,http_status,count(*) FROM attempts GROUP BY status,http_status").fetchall(),
            "duplicate_successful_queries": db.execute("SELECT request_id,count(*) FROM attempts WHERE http_status BETWEEN 200 AND 299 GROUP BY request_id HAVING count(*)>1").fetchall(),
            "missing_successful_queries": db.execute("SELECT r.request_id FROM routes r LEFT JOIN attempts a ON r.request_id=a.request_id AND a.http_status BETWEEN 200 AND 299 GROUP BY r.request_id HAVING count(a.id)=0").fetchall(),
            "sqlite_integrity": db.execute("PRAGMA quick_check").fetchone()[0],
            "http_attempts_total": db.execute("SELECT count(*) FROM attempts").fetchone()[0],
            "batches": [{k:v for k,v in r.items() if k != "restricted_routes"} for r in reports]}
        result["passed"] = (result["exact_pair_coverage"] and result["all_batches_passed"]
            and not result["duplicate_successful_queries"] and not result["missing_successful_queries"]
            and result["sqlite_integrity"] == "ok" and result["manifest_routes"] == result["verified_routes"] == result["with_vat_price"])
        atomic_json(root / "collection_verification.json", result)
        return result
    finally:
        db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/raw/ptv_routes/spain_20261209"))
    parser.add_argument("--before", type=Path)
    args = parser.parse_args(argv)
    result = verify_collection(args.output, args.before, emit=lambda event: print(json.dumps(event), flush=True))
    print(json.dumps({k:v for k,v in result.items() if k != "batches"}, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
