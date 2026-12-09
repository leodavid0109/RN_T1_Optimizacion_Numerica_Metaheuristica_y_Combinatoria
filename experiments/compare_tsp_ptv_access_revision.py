"""Compara una revisión de accesos con su fuente, sin solicitudes al proveedor."""
import argparse
from collections import Counter
import csv
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from statistics import mean, median

from src.tsp.etl.ptv_collection import atomic_json, load_json, digest


def file_hash(path):
    value = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            value.update(block)
    return value.hexdigest()


def summary(values):
    values = [float(v) for v in values]
    return {"count": len(values), "min": min(values), "median": median(values), "mean": mean(values),
            "max": max(values), "increased": sum(v > 0 for v in values),
            "decreased": sum(v < 0 for v in values), "unchanged": sum(v == 0 for v in values)}


def compare(source, revision):
    old_plan, plan = load_json(source / "manifest.json"), load_json(revision / "manifest.json")
    provenance = plan["access_revision"]
    if digest(old_plan) != provenance["source_manifest_sha256"]:
        raise ValueError("la fuente no coincide con el manifiesto de la revisión")
    old = sqlite3.connect((source / "collection.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
    new = sqlite3.connect((revision / "collection.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
    old.row_factory = new.row_factory = sqlite3.Row
    rows, failures = [], []
    try:
        old_routes = {(r["origin_id"], r["destination_id"]): r for r in old_plan["routes"]}
        expected = {(a,b) for a in plan["city_order"] for b in plan["city_order"] if a != b}
        actual = {(r["origin_id"],r["destination_id"]) for r in plan["routes"]}
        coverage = actual == expected == set(old_routes) and len(plan["routes"]) == len(expected)
        if not coverage:
            raise ValueError("las colecciones no tienen la misma cobertura dirigida completa")
        for route in plan["routes"]:
            pair = route["origin_id"],route["destination_id"]
            previous = old_routes[pair]
            a = old.execute("SELECT * FROM routes WHERE request_id=?", (previous["request_id"],)).fetchone()
            b = new.execute("SELECT * FROM routes WHERE request_id=?", (route["request_id"],)).fetchone()
            if not a or not b or not a["normalized_json"] or not b["normalized_json"]:
                raise ValueError("hay una respuesta ausente o sin normalizar")
            x,y = json.loads(a["normalized_json"]),json.loads(b["normalized_json"])
            changed = bool(route["access_changed"])
            raw_same = a["response_sha256"] == b["response_sha256"]
            geometry_same = x["geometry_sha256"] == y["geometry_sha256"]
            toll_delta = Decimal(y["toll_incl_vat_eur"]) - Decimal(x["toll_incl_vat_eur"])
            request_same = previous["request"] == route["request"]
            if previous["request_id"] != route["source_request_id"] or changed == request_same:
                failures.append({"origin": pair[0], "destination": pair[1], "error": "linaje o identidad de solicitud incorrectos"})
            if not changed and not (raw_same and geometry_same and toll_delta == 0 and x["distance_m"] == y["distance_m"] and x["duration_s"] == y["duration_s"]):
                failures.append({"origin": pair[0], "destination": pair[1], "error": "se alteró una ruta que debía reutilizarse"})
            rows.append({"origin_id": pair[0], "destination_id": pair[1], "access_changed": changed,
                "old_request_id": previous["request_id"], "new_request_id": route["request_id"],
                "response_reused_identically": raw_same, "geometry_identical": geometry_same,
                "old_distance_km": x["distance_m"]/1000, "new_distance_km": y["distance_m"]/1000,
                "distance_delta_km": (y["distance_m"]-x["distance_m"])/1000,
                "old_duration_min": x["duration_s"]/60, "new_duration_min": y["duration_s"]/60,
                "duration_delta_min": (y["duration_s"]-x["duration_s"])/60,
                "old_toll_incl_vat_eur": x["toll_incl_vat_eur"], "new_toll_incl_vat_eur": y["toll_incl_vat_eur"],
                "toll_delta_eur": str(toll_delta), "old_violated": x["violated"], "new_violated": y["violated"],
                "tariff_versions_identical": x["toll_systems"] == y["toll_systems"]})
        changed = [r for r in rows if r["access_changed"]]
        reused = [r for r in rows if not r["access_changed"]]
        new_calls = [list(row) for row in new.execute("SELECT status,http_status,count(*) FROM attempts WHERE status!='imported' GROUP BY status,http_status")]
        duplicates = [list(row) for row in new.execute("SELECT request_id,count(*) FROM attempts WHERE http_status BETWEEN 200 AND 299 GROUP BY request_id HAVING count(*)>1")]
        snapshot = load_json(source / "acquisition_snapshot.json")
        source_unchanged = file_hash(source / "collection.sqlite3") == snapshot["sha256"]["collection.sqlite3"]
        result = {"route_count": len(rows), "exact_directed_coverage": coverage, "changed_routes": len(changed),
            "reused_routes": len(reused), "reused_routes_identical": all(r["response_reused_identically"] for r in reused),
            "original_sqlite_unchanged": source_unchanged,
            "old_restricted_routes": sum(r["old_violated"] for r in rows),
            "new_restricted_routes": sum(r["new_violated"] for r in rows),
            "modified_geometry_count": sum(not r["geometry_identical"] for r in changed),
            "modified_tariff_version_count": sum(not r["tariff_versions_identical"] for r in changed),
            "distance_delta_km": summary([r["distance_delta_km"] for r in changed]),
            "duration_delta_min": summary([r["duration_delta_min"] for r in changed]),
            "toll_delta_eur": summary([r["toll_delta_eur"] for r in changed]),
            "nonimported_attempts": new_calls, "duplicate_successful_queries": duplicates,
            "largest_distance_changes": sorted(changed, key=lambda r: abs(r["distance_delta_km"]), reverse=True)[:10],
            "changed_toll_routes": [r for r in changed if Decimal(r["toll_delta_eur"]) != 0],
            "new_price_status_counts": dict(Counter(json.loads(r[0])["vat_status"] for r in new.execute("SELECT normalized_json FROM routes"))),
            "errors": failures, "comparison_passed": not failures and not duplicates and source_unchanged,
            "tariffs_officially_certified": False, "economic_matrix_updated": False}
        temporary = revision / "access_revision_comparison.csv.tmp"
        with temporary.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)
        temporary.replace(revision / "access_revision_comparison.csv")
        atomic_json(revision / "access_revision_comparison.json", result)
        return result
    finally:
        old.close(); new.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("data/raw/ptv_routes/spain_20261209"))
    parser.add_argument("--revision", type=Path, default=Path("data/raw/ptv_routes/spain_access_revision_20261209_r1"))
    args = parser.parse_args(argv)
    result = compare(args.source, args.revision)
    print(json.dumps({k:v for k,v in result.items() if k not in {"largest_distance_changes", "changed_toll_routes"}}, ensure_ascii=False))
    return 0 if result["comparison_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
