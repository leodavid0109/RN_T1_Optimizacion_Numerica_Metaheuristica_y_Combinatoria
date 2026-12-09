"""Revisión de accesos: conserva la fuente y reutiliza solo solicitudes idénticas."""
from copy import deepcopy
import json
import math
from pathlib import Path
import sqlite3

from src.config import load_config
from src.tsp.etl.ptv import PtvClient
from src.tsp.etl.ptv_collection import digest, load_json, prepare, normalized_route


def prepare_access_revision(cfg):
    source = load_json(Path(cfg["source_collection"]) / "manifest.json")
    base = prepare({**cfg, "endpoint_source": "ORS_ROUTE_ENDPOINTS"})
    if base != source:
        raise ValueError("la revisión exige la misma colección ORS, perfil, fecha, IVA y lotes que la fuente")
    evidence = load_config(cfg["access_points_file"])
    if evidence.get("schema_version") != 1 or not evidence.get("points"):
        raise ValueError("se requiere esquema 1 de puntos de acceso documentados")
    overrides = evidence["points"]
    if not set(overrides) <= set(source["city_order"]):
        raise ValueError("un punto de acceso no corresponde a las ciudades de la fuente")
    client = PtvClient(max_http_requests=1)
    revised = []
    for previous in source["routes"]:
        route = deepcopy(previous)
        for city_field, coordinate_field in [("origin_id", "origin_lon_lat"), ("destination_id", "destination_lon_lat")]:
            if route[city_field] in overrides:
                point = overrides[route[city_field]]
                if not point.get("official_source") or not point.get("osm_url"):
                    raise ValueError("cada acceso requiere fuente oficial y evidencia cartográfica")
                route[coordinate_field] = point["lon_lat"]
        request = client.get_route_between(route["origin_lon_lat"], route["destination_lon_lat"], source["departure_time"])
        route.update(request=request, request_id=digest(request), source_request_id=previous["request_id"],
                     source_ordinal=previous["ordinal"], access_changed=digest(request) != previous["request_id"])
        revised.append(route)
    pilot_pairs = [tuple(pair) for pair in evidence["pilot_pairs"]]
    if not pilot_pairs or len(set(pilot_pairs)) != len(pilot_pairs):
        raise ValueError("el piloto requiere pares distintos")
    by_pair = {(r["origin_id"], r["destination_id"]): r for r in revised}
    if any(pair not in by_pair or not by_pair[pair]["access_changed"] for pair in pilot_pairs):
        raise ValueError("el piloto debe contener únicamente arcos modificados existentes")
    for city in overrides:
        if not any(a == city for a,b in pilot_pairs) or not any(b == city for a,b in pilot_pairs):
            raise ValueError("cada ciudad modificada requiere prueba de entrada y salida")
    pilot = [by_pair[pair] for pair in pilot_pairs]
    pilot_ids = {r["request_id"] for r in pilot}
    ordered = pilot + [r for r in revised if r["access_changed"] and r["request_id"] not in pilot_ids] + [r for r in revised if not r["access_changed"]]
    if len({r["request_id"] for r in ordered}) != len(ordered):
        raise ValueError("la revisión genera solicitudes duplicadas")
    if len(pilot) > cfg["batch_size"]:
        raise ValueError("el piloto debe caber en el primer lote")
    for ordinal, route in enumerate(ordered):
        route.update(ordinal=ordinal, batch=ordinal // cfg["batch_size"] + 1)
    plan = deepcopy(base)
    plan.update(endpoint_source="PTV_ACCESS_REVISION", routes=ordered,
                access_revision={"source_collection": str(cfg["source_collection"]),
                    "source_manifest_sha256": digest(source), "access_evidence_sha256": digest(evidence),
                    "access_points": deepcopy(overrides), "candidate_status": evidence.get("status"),
                    "changed_routes": sum(r["access_changed"] for r in ordered),
                    "reusable_routes": sum(not r["access_changed"] for r in ordered),
                    "pilot_request_ids": [r["request_id"] for r in pilot], "max_endpoint_gap_m": 50})
    return plan


def reuse_source_collection(db, plan):
    revision = plan["access_revision"]
    source = Path(revision["source_collection"])
    if digest(load_json(source / "manifest.json")) != revision["source_manifest_sha256"]:
        raise ValueError("el manifiesto de la fuente cambió")
    old = sqlite3.connect((source / "collection.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
    old.row_factory = sqlite3.Row
    count = 0
    try:
        stored = old.execute("SELECT value FROM metadata WHERE key='manifest_sha256'").fetchone()
        if not stored or stored[0] != revision["source_manifest_sha256"]:
            raise ValueError("el diario de la fuente no coincide con su manifiesto")
        with db:
            for route in plan["routes"]:
                if route["access_changed"]:
                    continue
                if route["request_id"] != route["source_request_id"] or digest(route["request"]) != route["request_id"]:
                    raise ValueError("solo se permite reutilizar solicitudes idénticas")
                row = old.execute("SELECT * FROM routes WHERE request_id=?", (route["request_id"],)).fetchone()
                if not row or row["response_json"] is None or digest(json.loads(row["response_json"])) != row["response_sha256"]:
                    raise ValueError("respuesta fuente ausente o con hash inválido")
                current = db.execute("SELECT response_sha256 FROM routes WHERE request_id=?", (route["request_id"],)).fetchone()
                if current[0]:
                    if current[0] != row["response_sha256"]:
                        raise ValueError("respuesta reutilizada distinta; no se sobrescribe")
                    continue
                db.execute("UPDATE routes SET status='received',response_json=?,response_sha256=?,received_at=?,imported_from=? WHERE request_id=?",
                           (row["response_json"], row["response_sha256"], row["received_at"], str(source), route["request_id"]))
                for attempt in old.execute("SELECT * FROM attempts WHERE request_id=? ORDER BY id", (route["request_id"],)):
                    db.execute("INSERT INTO attempts(request_id,started_at,finished_at,status,http_status,log_json,error) VALUES (?,?,?,'imported',?,?,?)",
                        (route["request_id"], attempt["started_at"], attempt["finished_at"], attempt["http_status"], attempt["log_json"], attempt["error"]))
                count += 1
        return count
    finally:
        old.close()


def _gap(a, b):
    x,y,u,v = map(math.radians, [a[0],a[1],b[0],b[1]])
    h = math.sin((v-y)/2)**2 + math.cos(y)*math.cos(v)*math.sin((u-x)/2)**2
    return 12742000 * math.asin(math.sqrt(min(1, max(0,h))))


def access_pilot_status(db, plan):
    revision = plan["access_revision"]
    by_id = {r["request_id"]:r for r in plan["routes"]}
    missing, failed, checked = [], [], []
    for request_id in revision["pilot_request_ids"]:
        row = db.execute("SELECT response_json,received_at FROM routes WHERE request_id=?", (request_id,)).fetchone()
        if row[0] is None:
            missing.append(request_id); continue
        route = by_id[request_id]
        try:
            normalized = normalized_route(json.loads(row[0]), route, plan, row[1])
            geometry = normalized["geometry"]
            lines = [geometry["coordinates"]] if geometry["type"] == "LineString" else geometry["coordinates"]
            gap = max(_gap(route["origin_lon_lat"], lines[0][0]), _gap(route["destination_lon_lat"], lines[-1][-1]))
            passed = not normalized["violated"] and normalized["toll_incl_vat_eur"] is not None and gap <= revision["max_endpoint_gap_m"]
            checked.append({"request_id": request_id, "origin_id": route["origin_id"], "destination_id": route["destination_id"],
                            "passed": passed, "violated": normalized["violated"], "max_endpoint_gap_m": gap,
                            "toll_incl_vat_eur": normalized["toll_incl_vat_eur"]})
            if not passed: failed.append(request_id)
        except (ValueError, KeyError, TypeError, RuntimeError):
            failed.append(request_id)
    return {"status": "failed" if failed else "pending" if missing else "passed",
            "missing": missing, "failed": failed, "checked": checked}
