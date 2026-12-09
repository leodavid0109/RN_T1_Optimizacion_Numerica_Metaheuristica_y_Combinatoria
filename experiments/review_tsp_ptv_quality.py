"""Inventario de validación PTV a partir de respuestas locales, sin red."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import gzip
import json
import math
from pathlib import Path
import sqlite3

from src.tsp.etl.ptv_collection import atomic_json, load_json, digest
from src.tsp.etl.ptv import utc_now, decode_geometry


def metres(a, b):
    lon1, lat1, lon2, lat2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    value = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 12742000 * math.asin(math.sqrt(min(1, max(0, value))))


def review(root, ors_routes):
    plan = load_json(root / "manifest.json")
    db = sqlite3.connect((root / "collection.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    queue = {name: [] for name in ["restricted_access", "zero_price", "portuguese_tolls", "geometry_flags", "highest_prices"]}
    vat, countries, systems, nodes = Counter(), Counter(), Counter(), Counter()
    endpoint_positions = defaultdict(set)
    section_groups = {}
    originals = {}
    for shard in sorted(ors_routes.glob("*.jsonl.gz")):
        with gzip.open(shard, "rt", encoding="utf-8") as stream:
            for line in stream:
                record = json.loads(line)
                tollways = record.get("extras", {}).get("tollways", {})
                summary = tollways.get("summary", [])
                flagged = sum(float(v["distance"]) for v in summary if int(v["value"]) != 0)
                originals[record["origin_id"], record["destination_id"]] = flagged
    geometry_flags, max_gap = 0, 0.0
    positive = []
    restricted_only_two_nodes = True
    try:
        for row in db.execute("SELECT ordinal,normalized_json,response_json FROM routes ORDER BY ordinal"):
            route = plan["routes"][row["ordinal"]]
            if not row["normalized_json"]:
                raise ValueError("la colección tiene rutas sin normalizar")
            data, raw = json.loads(row["normalized_json"]), json.loads(row["response_json"])
            pair = route["origin_id"], route["destination_id"]
            item = {"origin_id": pair[0], "destination_id": pair[1], "request_id": route["request_id"],
                    "batch": route["batch"], "distance_km": data["distance_m"]/1000,
                    "toll_incl_vat_eur": data["toll_incl_vat_eur"]}
            vat[data["vat_status"]] += 1
            codes = sorted({s.get("countryCode", "UNKNOWN") for s in data["toll_sections"]})
            countries["+".join(codes) or "NO_TOLL_SECTIONS"] += 1
            for s in data["toll_systems"]:
                systems[s.get("name"), s.get("tariffVersion"), s.get("tariffVersionValidFrom")] += 1
            for section in data["toll_sections"]:
                system = data["toll_systems"][section["tollSystemIndex"]]
                identity = {"country_code": section.get("countryCode"), "section": section.get("displayName"),
                            "system": system.get("name"), "operator": system.get("operatorName"),
                            "tariff_version": system.get("tariffVersion"),
                            "tariff_valid_from": system.get("tariffVersionValidFrom"),
                            "profile": plan["profile"], "costs": section["costs"]}
                key = digest(identity)
                group = section_groups.setdefault(key, {"case_id": key, **identity, "route_count": 0,
                    "sample_routes": [], "official_source": None, "validation_status": "PENDING_OFFICIAL_TARIFF"})
                group["route_count"] += 1
                if len(group["sample_routes"]) < 3:
                    group["sample_routes"].append({"origin_id": pair[0], "destination_id": pair[1]})
            if data["violated"]:
                implicated = set()
                for event in data["violation_events"]:
                    position = event.get("distanceFromStart", float("inf"))
                    if event["violation"].get("accessType") == "ENTER" and position <= 250:
                        implicated.add(pair[0])
                    if event["violation"].get("accessType") == "EXIT" and abs(data["distance_m"]-position) <= 250:
                        implicated.add(pair[1])
                nodes.update(implicated)
                restricted_only_two_nodes &= bool(implicated) and implicated <= {"burgos", "granada"}
                queue["restricted_access"].append({**item, "near_endpoint_nodes": sorted(implicated),
                                                   "events": data["violation_events"], "validation_status": "PENDING_ACCESS_REVIEW"})
            if Decimal(data["toll_incl_vat_eur"]) == 0:
                flagged = originals.get(pair)
                queue["zero_price"].append({**item, "ors_toll_marked_m": flagged,
                    "priority": "HIGH" if flagged is not None and flagged > 0 else "NORMAL",
                    "ors_trace_is_not_ptv_trace": True, "validation_status": "PENDING_COVERAGE_CHECK"})
            else:
                positive.append({**item, "toll_systems": data["toll_systems"]})
            if "PT" in codes:
                queue["portuguese_tolls"].append({**item, "vat_breakdown": data["vat_breakdown"],
                                                "validation_status": "PENDING_OPERATOR_TARIFF_CHECK"})
            geometry = json.loads(raw["polyline"]) if isinstance(raw["polyline"], str) else raw["polyline"]
            # Normalizar el formato con la misma función de lectura, sin red.
            geometry = decode_geometry(geometry)
            lines = [geometry["coordinates"]] if geometry["type"] == "LineString" else geometry["coordinates"]
            start_gap = metres(route["origin_lon_lat"], lines[0][0])
            end_gap = metres(route["destination_lon_lat"], lines[-1][-1])
            internal_gap = max([metres(a[-1], b[0]) for a, b in zip(lines, lines[1:])] or [0])
            max_gap = max(max_gap, start_gap, end_gap)
            if max(start_gap, end_gap, internal_gap) > 50:
                geometry_flags += 1
                queue["geometry_flags"].append({**item, "origin_gap_m": start_gap, "destination_gap_m": end_gap,
                    "largest_multiline_gap_m": internal_gap, "threshold_m": 50,
                    "validation_status": "PENDING_GEOMETRY_REVIEW_NOT_PROVEN_INVALID"})
            endpoint_positions[pair[0]].add(tuple(route["origin_lon_lat"]))
            endpoint_positions[pair[1]].add(tuple(route["destination_lon_lat"]))
    finally:
        db.close()
    queue["zero_price"].sort(key=lambda r: (r["priority"] != "HIGH", -(r["ors_toll_marked_m"] or 0), r["origin_id"], r["destination_id"]))
    queue["highest_prices"] = sorted(positive, key=lambda r: Decimal(r["toll_incl_vat_eur"]), reverse=True)[:20]
    queue["tariff_sections"] = sorted(section_groups.values(), key=lambda r: (-r["route_count"], r["case_id"]))
    endpoint_groups = []
    for node, positions in endpoint_positions.items():
        points = list(positions)
        spread = max((metres(a, b) for i, a in enumerate(points) for b in points[i+1:]), default=0)
        endpoint_groups.append({"city_id": node, "unique_request_positions": len(points), "largest_pair_distance_m": spread})
    endpoint_groups.sort(key=lambda r: r["largest_pair_distance_m"], reverse=True)
    result = {"reviewed_at": utc_now(), "route_count": plan["route_count"], "vat_status_counts": dict(vat),
              "positive_prices": len(positive), "zero_prices": len(queue["zero_price"]),
              "zero_prices_with_ors_toll_markers": sum(r["priority"] == "HIGH" for r in queue["zero_price"]),
              "ors_zero_comparison_is_only_a_sampling_hint": True,
              "restricted_routes": len(queue["restricted_access"]), "restricted_endpoint_counts": dict(nodes),
              "all_restrictions_near_burgos_or_granada": restricted_only_two_nodes if queue["restricted_access"] else None,
              "portuguese_toll_routes": len(queue["portuguese_tolls"]), "toll_country_groups": dict(countries),
              "distinct_tariff_section_cases": len(section_groups),
              "geometry_flags_over50m": geometry_flags, "max_requested_to_returned_endpoint_gap_m": max_gap,
              "request_endpoint_spread_by_city": endpoint_groups,
              "tariff_versions": [{"system": s, "version": v, "valid_from": d, "routes": c}
                                  for (s,v,d),c in sorted(systems.items())],
              "economic_matrix_updated": False, "new_api_requests": 0,
              "limitations": ["PTV prices and zeros are not officially certified route fares.",
                              "Restrictions and geometric thresholds require review, not automatic acceptance or rejection.",
                              "ORS markers refer to another trace and cannot correct a PTV price automatically."]}
    atomic_json(root / "quality_review.json", result)
    atomic_json(root / "validation_queue.json", queue)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/raw/ptv_routes/spain_20261209"))
    parser.add_argument("--ors-routes", type=Path, default=Path("data/datasets/spain_tsp_2026/routes/ors_enriched"))
    args = parser.parse_args(argv)
    result = review(args.output, args.ors_routes)
    print(json.dumps({k:v for k,v in result.items() if k not in {"request_endpoint_spread_by_city", "tariff_versions", "limitations"}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
