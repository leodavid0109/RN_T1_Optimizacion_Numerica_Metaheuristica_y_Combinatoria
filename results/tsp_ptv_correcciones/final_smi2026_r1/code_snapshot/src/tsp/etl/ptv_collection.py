"""Colección local de rutas PTV: plan congelado, diario SQLite y exportación sin red."""
from __future__ import annotations

from contextlib import contextmanager
from collections import deque
import csv
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sqlite3
import time
from uuid import uuid4

from src.tsp.etl.ptv import PtvClient, PtvError, inspect_tolls, utc_now, validate_time

NORMALIZATION_VERSION = 2
PT_VAT_SOURCE = "https://info.portaldasfinancas.gov.pt/pt/informacao_fiscal/codigos_tributarios/civa_rep/ra/Pages/iva18ra_202503.aspx"


def country_vat(raw, inspection, plan):
    """IVA sobre netos por país; PT solo si sus eventos están en el continente."""
    net = inspection["provider_total_excl_vat_eur"]
    sections = inspection["toll_sections"]
    if net is None or not sections:
        return []
    codes = {section.get("countryCode") for section in sections}
    if not codes <= {"ES", "PT"}:
        return []
    if "PT" in codes:
        events = [event for event in inspection["events"] if event.get("countryCode") == "PT" and "toll" in event]
        if not events or not all(isinstance(e.get("latitude"), (int, float)) and isinstance(e.get("longitude"), (int, float))
                                 and 36 <= e["latitude"] <= 43 and -10 <= e["longitude"] <= -6 for e in events):
            return []
    if len(codes) == 1:
        amounts = {next(iter(codes)): Decimal(str(net))}
    else:
        countries = (raw.get("toll") or {}).get("costs", {}).get("countries", [])
        amounts = {}
        for country in countries:
            code, price = country.get("countryCode"), country.get("price", {})
            value = price.get("price")
            if (code not in codes or code in amounts or price.get("currency") != "EUR"
                    or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0):
                return []
            amounts[code] = Decimal(str(value))
        if set(amounts) != codes or sum(amounts.values()) != Decimal(str(net)):
            return []
    result = []
    for code, amount in sorted(amounts.items()):
        rate = Decimal(plan["vat_rate_es"]) if code == "ES" else Decimal("0.23")
        gross = (amount * (1 + rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        result.append({"country_code": code, "net_eur": str(amount), "vat_rate": str(rate),
                       "gross_eur": str(gross), "source": plan["vat_source"] if code == "ES" else PT_VAT_SOURCE})
    return result


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def atomic_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def positive_int(value, name, maximum=None):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1 or (maximum is not None and value > maximum):
        raise ValueError(f"{name}: entero entre 1 y {maximum or 'el límite configurado'}")
    return value


def prepare(cfg):
    if cfg.get("endpoint_source") == "PTV_ACCESS_REVISION":
        from src.tsp.etl.ptv_access_revision import prepare_access_revision
        return prepare_access_revision(cfg)
    if cfg.get("schema_version") != 1 or cfg.get("profile") != "EUR_CAR" or cfg.get("endpoint_source") != "ORS_ROUTE_ENDPOINTS":
        raise ValueError("se requiere esquema 1, EUR_CAR y extremos ORS_ROUTE_ENDPOINTS")
    validate_time(cfg["departure_time"])
    size = positive_int(cfg["batch_size"], "batch_size", 100)
    positive_int(cfg["max_requests_per_run"], "max_requests_per_run", 100)
    for field, minimum in [("minimum_interval_seconds", 1), ("timeout_seconds", 1)]:
        value = cfg[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not minimum <= value <= 60:
            raise ValueError(f"{field}: entre {minimum} y 60 segundos")
    if Decimal(str(cfg["vat_rate_es"])) != Decimal("0.21") or not cfg.get("vat_source"):
        raise ValueError("esta colección requiere IVA español explícito del 21 % y su fuente")
    city_file = Path(cfg["cities"])
    with city_file.open(encoding="utf-8-sig", newline="") as stream:
        cities = list(csv.DictReader(stream))
    ids = [c["city_id"] for c in cities]
    if len(ids) < 2 or len(set(ids)) != len(ids) or any(not re.fullmatch(r"[a-z0-9_]+", v) for v in ids):
        raise ValueError("identificadores de ciudades inválidos o duplicados")
    expected = {(a, b) for a in ids for b in ids if a != b}
    routes = {}
    client = PtvClient(max_http_requests=1)
    for path in sorted(Path(cfg["ors_routes"]).glob("*.jsonl.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            for line in stream:
                route = json.loads(line)
                pair = route["origin_id"], route["destination_id"]
                if pair not in expected or pair in routes:
                    raise ValueError("arco ORS inesperado o duplicado")
                geometry = route["geometry"]
                if geometry["type"] != "LineString" or digest(geometry["coordinates"]) != route["geometry_sha256"]:
                    raise ValueError("geometría ORS inválida o con hash distinto")
                coordinates = geometry["coordinates"]
                request = client.get_route_between(coordinates[0][:2], coordinates[-1][:2], cfg["departure_time"])
                routes[pair] = {"origin_id": pair[0], "destination_id": pair[1],
                                "origin_lon_lat": coordinates[0][:2], "destination_lon_lat": coordinates[-1][:2],
                                "ors_route_id": route["route_id"], "ors_geometry_sha256": route["geometry_sha256"],
                                "request": request, "request_id": digest(request)}
    if set(routes) != expected:
        raise ValueError("faltan arcos ORS para las ciudades; no se prepara una colección parcial implícita")
    ordered = []
    # El orden del CSV se conserva. La primera ruta real ya adquirida queda en su lote natural.
    for a in ids:
        for b in ids:
            if a != b:
                ordered.append({**routes[a, b], "ordinal": len(ordered), "batch": len(ordered) // size + 1})
    if len({r["request_id"] for r in ordered}) != len(ordered):
        raise ValueError("dos arcos producen la misma solicitud; revise los extremos")
    return {"schema_version": 1, "provider": "PTV", "mode": "ENDPOINTS_ONLY", "profile": "EUR_CAR",
            "endpoint_source": cfg["endpoint_source"], "departure_time": cfg["departure_time"],
            "cities_sha256": sha256(city_file.read_bytes()).hexdigest(), "city_order": ids,
            "batch_size": size, "batch_count": (len(ordered) + size - 1) // size,
            "route_count": len(ordered), "vat_rate_es": str(cfg["vat_rate_es"]),
            "vat_source": cfg["vat_source"], "routes": ordered}


@contextmanager
def collection_lock(root):
    """Bloqueo del SO: se libera incluso si el proceso termina inesperadamente."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".collection.lock").open("a+b") as stream:
        stream.seek(0, 2)
        if stream.tell() == 0:
            stream.write(b"0"); stream.flush()
        stream.seek(0)
        try:
            import os
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("hay otra extracción usando esta colección; espere a que termine") from None
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def open_collection(root, plan):
    manifest = root / "manifest.json"
    database = root / "collection.sqlite3"
    if manifest.exists():
        if load_json(manifest) != plan:
            raise ValueError("la colección usa otras ciudades, extremos, fecha, lotes o IVA; no se sobrescribe")
        if not database.exists():
            raise ValueError("falta collection.sqlite3; restaure el respaldo antes de continuar")
    elif any(p.name != ".collection.lock" for p in root.iterdir()):
        raise ValueError("el destino contiene archivos sin un manifiesto reconocido")
    db = sqlite3.connect(database)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS routes (
            request_id TEXT PRIMARY KEY, ordinal INTEGER UNIQUE NOT NULL, batch INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', response_json TEXT, response_sha256 TEXT,
            received_at TEXT, normalized_json TEXT, error TEXT, imported_from TEXT);
        CREATE TABLE IF NOT EXISTS attempts (
            id INTEGER PRIMARY KEY, request_id TEXT NOT NULL REFERENCES routes(request_id),
            started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL,
            http_status INTEGER, log_json TEXT, error TEXT);
        CREATE TABLE IF NOT EXISTS invocations (
            id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT,
            batch INTEGER, max_requests INTEGER, requests_made INTEGER NOT NULL DEFAULT 0, status TEXT);
    """)
    fingerprint = digest(plan)
    saved = db.execute("SELECT value FROM metadata WHERE key='manifest_sha256'").fetchone()
    if saved and saved[0] != fingerprint:
        db.close()
        raise ValueError("el diario SQLite no coincide con el manifiesto")
    if not saved:
        with db:
            db.execute("INSERT INTO metadata VALUES ('manifest_sha256', ?)", (fingerprint,))
            db.executemany("INSERT INTO routes(request_id,ordinal,batch) VALUES (?,?,?)",
                           [(r["request_id"], r["ordinal"], r["batch"]) for r in plan["routes"]])
        atomic_json(manifest, plan)
    return db


def normalized_route(raw, route, plan, received_at):
    # Capturar una respuesta no certifica su factibilidad. Se conservan los
    # accesos restringidos para auditoría, sin convertirlos en rutas aceptadas.
    inspection = inspect_tolls(raw, allow_violations=True)
    net = inspection["provider_total_excl_vat_eur"]
    sections = inspection["toll_sections"]
    spanish = bool(sections) and all(s.get("countryCode") == "ES" for s in sections)
    breakdown = country_vat(raw, inspection, plan)
    vat_status = "REQUIRES_COUNTRY_OR_TAX_REVIEW"
    gross = None
    if breakdown:
        gross = str(sum(Decimal(country["gross_eur"]) for country in breakdown))
        vat_status = "ES_21_PERCENT_APPLIED" if spanish else "COUNTRY_VAT_RATES_APPLIED"
    elif net == 0 and not sections and not any("toll" in event for event in inspection["events"]):
        gross, vat_status = "0.00", "PROVIDER_ZERO_UNVERIFIED_COVERAGE"
    return {"normalization_version": NORMALIZATION_VERSION,
            "request_id": route["request_id"], "origin_id": route["origin_id"], "destination_id": route["destination_id"],
            "batch": route["batch"], "provider": "PTV", "profile": plan["profile"],
            "departure_time": plan["departure_time"], "received_at": received_at,
            "distance_m": inspection["distance_m"], "duration_s": inspection["duration_s"],
            "toll_excl_vat_eur": None if net is None else str(net), "toll_incl_vat_eur": gross,
            "currency": "EUR", "vat_rate": breakdown[0]["vat_rate"] if len(breakdown) == 1 else None,
            "vat_status": vat_status, "vat_source": breakdown[0]["source"] if len(breakdown) == 1 else None,
            "vat_breakdown": breakdown, "vat_rounding": "ROUND_HALF_UP_PER_COUNTRY",
            "economic_status": inspection["economic_status"], "official_total_eur": None,
            "geometry_sha256": digest(inspection["geometry"]), "geometry": inspection["geometry"],
            "toll_systems": inspection["toll_systems"], "toll_sections": sections,
            "toll_events": [event for event in inspection["events"] if "toll" in event],
            "violated": inspection["violated"], "violation_events": inspection["violation_events"],
            "route_feasibility": "REQUIRES_RESTRICTION_REVIEW" if inspection["violated"] else "NO_PROVIDER_VIOLATIONS",
            "warnings": inspection["warnings"],
            "contains_approximated_sections": inspection["contains_approximated_sections"],
            "ors_route_equivalent": False, "ready_for_economic_matrix": False}


def import_pilots(db, plan, pilots):
    requests = {r["request_id"]: r for r in plan["routes"]}
    imported = 0
    for path in map(Path, pilots):
        if not path.exists():
            continue # La configuración puede usarse en un checkout sin las respuestas locales.
        source_plan = load_json(path / "plan.json")
        if source_plan.get("mode") != "ENDPOINTS_ONLY":
            raise ValueError("solo se importan pilotos por extremos, nunca por trazado")
        request_id = digest(source_plan["request"])
        if request_id not in requests:
            raise ValueError("el piloto importado no corresponde exactamente a las condiciones del manifiesto")
        route = requests[request_id]
        if (source_plan["origin_id"], source_plan["destination_id"]) != (route["origin_id"], route["destination_id"]):
            raise ValueError("los identificadores del piloto no corresponden al arco")
        envelope = load_json(path / "response.json")
        raw = envelope["raw_response"]
        existing = db.execute("SELECT response_sha256 FROM routes WHERE request_id=?", (request_id,)).fetchone()
        if existing[0]:
            if existing[0] != digest(raw):
                raise ValueError("el piloto difiere de una respuesta ya guardada; se conservan ambas sin reemplazar")
            continue
        # La respuesta cruda se guarda antes de validar o exportar derivados.
        with db:
            db.execute("UPDATE routes SET response_json=?,response_sha256=?,received_at=?,status='received',imported_from=? WHERE request_id=?",
                       (canonical(raw), digest(raw), envelope["received_at"], str(path), request_id))
            previous = load_json(path / "run.json")
            history = previous.get("attempts")
            if history is None:
                history = [previous] if previous.get("http_requests_made") else []
            for attempt in history:
                for entry in attempt.get("requests", []):
                    db.execute("INSERT INTO attempts(request_id,started_at,finished_at,status,http_status,log_json) VALUES (?,?,?,?,?,?)",
                               (request_id, entry["requested_at"], entry.get("finished_at"), "imported",
                                entry.get("http_status"), canonical(entry)))
        imported += 1
    return imported


def refresh_and_export(db, root, plan):
    """Reconstruye derivados desde la copia durable; nunca realiza solicitudes."""
    index = []
    for route in plan["routes"]:
        row = db.execute("SELECT * FROM routes WHERE request_id=?", (route["request_id"],)).fetchone()
        record = {k: route[k] for k in ["request_id", "origin_id", "destination_id", "batch"]}
        record.update(status=row["status"], provider="PTV", currency="EUR", distance_m=None, duration_s=None,
                      toll_excl_vat_eur=None, toll_incl_vat_eur=None, vat_status=None,
                      economic_status=None, violated=None, geometry_file=None, error=row["error"])
        if row["response_json"] is not None:
            raw = json.loads(row["response_json"])
            if digest(raw) != row["response_sha256"]:
                raise ValueError("la respuesta guardada no coincide con su hash; no se consulta de nuevo")
            target = root / "routes" / f'{route["origin_id"]}__{route["destination_id"]}'
            target.mkdir(parents=True, exist_ok=True)
            cached = json.loads(row["normalized_json"]) if row["normalized_json"] else None
            if cached and cached.get("normalization_version") == NORMALIZATION_VERSION and all((target / name).is_file() for name in ["response.json", "route.json", "route.geojson"]):
                record.update({k: cached[k] for k in ["distance_m", "duration_s", "toll_excl_vat_eur", "toll_incl_vat_eur", "vat_status", "economic_status", "violated"]})
                record.update(status="received", geometry_file=(target / "route.geojson").relative_to(root).as_posix(), error=None)
                index.append(record)
                continue
            atomic_json(target / "response.json", {"received_at": row["received_at"], "raw_response": raw,
                                                   "response_sha256": row["response_sha256"]})
            try:
                normalized = normalized_route(raw, route, plan, row["received_at"])
            except (PtvError, ValueError, KeyError, TypeError) as exc:
                with db:
                    db.execute("UPDATE routes SET status='received_review_required',error=? WHERE request_id=?", (str(exc), route["request_id"]))
                record.update(status="received_review_required", error=str(exc))
            else:
                geometry = normalized.pop("geometry")
                atomic_json(target / "route.geojson", {"type": "Feature", "properties": normalized, "geometry": geometry})
                atomic_json(target / "route.json", normalized)
                with db:
                    db.execute("UPDATE routes SET status='received',normalized_json=?,error=NULL WHERE request_id=?",
                               (canonical(normalized), route["request_id"]))
                record.update({k: normalized[k] for k in ["distance_m", "duration_s", "toll_excl_vat_eur", "toll_incl_vat_eur", "vat_status", "economic_status", "violated"]})
                record.update(status="received", geometry_file=(target / "route.geojson").relative_to(root).as_posix(), error=None)
        index.append(record)
    temporary = root / "routes.csv.tmp"
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(index[0]))
        writer.writeheader(); writer.writerows(index)
    temporary.replace(root / "routes.csv")
    summaries = []
    for batch in range(1, plan["batch_count"] + 1):
        rows = [r for r in index if r["batch"] == batch]
        summaries.append({"batch": batch, "routes": len(rows),
                          "received": sum(r["status"].startswith("received") for r in rows),
                          "with_geometry": sum(r["geometry_file"] is not None for r in rows),
                          "with_vat_price": sum(r["toll_incl_vat_eur"] is not None for r in rows),
                          "with_violations": sum(r["violated"] is True for r in rows),
                          "pending": sum(r["status"] in {"pending", "retry_connection"} for r in rows),
                          "blocked": sum(r["status"] in {"inflight", "blocked_http", "blocked_response"} for r in rows)})
    result = {"city_count": len(plan["city_order"]), "route_count": len(index),
              "received": sum(r["status"].startswith("received") for r in index),
              "with_geometry": sum(r["geometry_file"] is not None for r in index),
              "with_vat_price": sum(r["toll_incl_vat_eur"] is not None for r in index),
              "with_violations": sum(r["violated"] is True for r in index),
              "http_attempts_total": db.execute("SELECT count(*) FROM attempts").fetchone()[0],
              "batches": summaries, "economic_matrix_updated": False}
    atomic_json(root / "progress.json", result)
    return result


def run_collection(cfg, root, *, execute=False, max_requests=None, batch=None, retry_http=False,
                   api_key=None, prompt_key=None, client_factory=None, sleep=time.sleep, now=utc_now,
                   access_pilot_only=False):
    plan = prepare(cfg)
    if access_pilot_only and not plan.get("access_revision"):
        raise ValueError("--access-pilot-only requiere una revisión de accesos")
    limit = positive_int(max_requests if max_requests is not None else cfg["max_requests_per_run"], "max_requests", 100)
    dns_limit = cfg.get("dns_retries_per_route", 2)
    dns_delay = cfg.get("dns_retry_delay_seconds", 2)
    if isinstance(dns_limit, bool) or not isinstance(dns_limit, int) or not 0 <= dns_limit <= 3:
        raise ValueError("dns_retries_per_route: entero entre 0 y 3")
    if isinstance(dns_delay, bool) or not isinstance(dns_delay, (int, float)) or not math.isfinite(dns_delay) or not 1 <= dns_delay <= 30:
        raise ValueError("dns_retry_delay_seconds: entre 1 y 30 segundos")
    if batch is not None:
        positive_int(batch, "batch", plan["batch_count"])
    if retry_http and not execute:
        raise ValueError("--retry-http requiere --execute")
    with collection_lock(root):
        db = open_collection(root, plan)
        try:
            def finish(value):
                today = now()[:10]
                used = db.execute("SELECT count(*) FROM attempts WHERE substr(started_at,1,10)=?", (today,)).fetchone()[0]
                value.update(local_attempts_day_utc=today, local_attempts_today=used)
                atomic_json(root / "progress.json", value)
                return value

            imported = import_pilots(db, plan, cfg.get("import_pilots", []))
            reused = 0
            revision = plan.get("access_revision")
            if revision:
                from src.tsp.etl.ptv_access_revision import reuse_source_collection, access_pilot_status
                reused = reuse_source_collection(db, plan)
            progress = refresh_and_export(db, root, plan)
            outstanding = [b for b in progress["batches"] if b["received"] != b["routes"]]
            selected = batch if batch is not None else (outstanding[0]["batch"] if outstanding else None)
            result = {**progress, "selected_batch": selected, "requests_this_run": 0, "imported_this_run": imported,
                      "status": "prepared" if outstanding else "all_responses_received"}
            if revision:
                result.update(source_responses_reused_this_run=reused, changed_routes=revision["changed_routes"],
                              access_pilot=access_pilot_status(db, plan))
            if not execute or selected is None:
                return finish(result)
            if access_pilot_only and result["access_pilot"]["status"] == "passed":
                return finish({**result, "status": "access_pilot_passed"})
            rows = db.execute("SELECT * FROM routes WHERE batch=? AND response_json IS NULL ORDER BY ordinal", (selected,)).fetchall()
            pilot_phase = False
            if revision:
                pilot = result["access_pilot"]
                if pilot["status"] == "failed":
                    return finish({**result, "status": "access_pilot_failed"})
                if pilot["status"] == "pending":
                    if selected != 1:
                        return finish({**result, "status": "access_pilot_required"})
                    rows = [row for row in rows if row["request_id"] in pilot["missing"]]
                    pilot_phase = True
            if retry_http:
                with db:
                    db.execute("UPDATE routes SET status='pending',error=NULL WHERE batch=? AND status='blocked_http'", (selected,))
                rows = db.execute("SELECT * FROM routes WHERE batch=? AND response_json IS NULL ORDER BY ordinal", (selected,)).fetchall()
            if any(r["status"] not in {"pending", "retry_connection"} for r in rows):
                return finish({**result, "status": "blocked_requires_review",
                               "message": "revise los intentos; --retry-http permite reintentar HTTP tras corregir la causa; inflight requiere revisión manual"})
            if not rows:
                return finish({**result, "status": "batch_already_received"})
            if prompt_key is not None:
                api_key = prompt_key()
            factory = client_factory or (lambda: PtvClient(max_http_requests=1, timeout_seconds=cfg["timeout_seconds"], api_key=api_key))
            first_client = factory()
            first_client.require_key() # Nunca se reserva un intento sin una clave local.
            invocation = uuid4().hex
            with db:
                db.execute("INSERT INTO invocations(id,started_at,batch,max_requests,status) VALUES (?,?,?,?,?)",
                           (invocation, now(), selected, limit, "running"))
            status = "batch_limit_reached"
            count = 0
            pending = deque(rows)
            dns_retries = {}
            while pending and count < limit:
                row = pending.popleft()
                if count:
                    sleep(cfg["minimum_interval_seconds"])
                client = first_client if count == 0 else factory()
                if client.max_http_requests != 1 or client.http_requests_made:
                    raise ValueError("cada ruta requiere un cliente nuevo limitado a una solicitud")
                client.require_key()
                route = plan["routes"][row["ordinal"]]
                started = now()
                with db:
                    cursor = db.execute("INSERT INTO attempts(request_id,started_at,status) VALUES (?,?,'inflight')", (row["request_id"], started))
                    attempt = cursor.lastrowid
                    db.execute("UPDATE routes SET status='inflight',error=NULL WHERE request_id=?", (row["request_id"],))
                count += 1
                error = None
                try:
                    raw = client.get_route_between(route["origin_lon_lat"], route["destination_lon_lat"], plan["departure_time"], execute=True)
                except PtvError as exc:
                    error = str(exc)
                    entry = client.log[-1] if client.log else {}
                    route_status = "retry_connection" if entry.get("connection_failed") and "http_status" not in entry else "blocked_http" if "http_status" in entry else "blocked_response"
                else:
                    route_status = "received"
                    with db:
                        db.execute("UPDATE routes SET response_json=?,response_sha256=?,received_at=? WHERE request_id=?",
                                   (canonical(raw), digest(raw), now(), row["request_id"]))
                    try:
                        normalized_route(raw, route, plan, now())
                    except (PtvError, ValueError, KeyError, TypeError) as exc:
                        route_status, error = "received_review_required", str(exc)
                entry = client.log[-1] if client.log else {}
                with db:
                    db.execute("UPDATE attempts SET finished_at=?,status=?,http_status=?,log_json=?,error=? WHERE id=?",
                               (now(), route_status, entry.get("http_status"), canonical(entry), error, attempt))
                    db.execute("UPDATE routes SET status=?,error=? WHERE request_id=?", (route_status, error, row["request_id"]))
                    db.execute("UPDATE invocations SET requests_made=? WHERE id=?", (count, invocation))
                if error:
                    # Un gaierror sin HTTP ocurre antes de recibir respuesta. No
                    # se reintentan automáticamente timeouts ni errores HTTP.
                    retries = dns_retries.get(row["request_id"], 0)
                    if (route_status == "retry_connection" and entry.get("connection_error_type") == "gaierror"
                            and retries < dns_limit and count < limit):
                        dns_retries[row["request_id"]] = retries + 1
                        pending.appendleft(row)
                        sleep(dns_delay)
                        continue
                    status = route_status; break
            progress = refresh_and_export(db, root, plan)
            if status == "batch_limit_reached" and all(b["received"] == b["routes"] for b in progress["batches"] if b["batch"] == selected):
                status = "batch_received"
            extra = {}
            if revision:
                pilot = access_pilot_status(db, plan)
                extra.update(access_pilot=pilot, changed_routes=revision["changed_routes"], source_responses_reused_this_run=reused)
                if pilot_phase and status in {"batch_limit_reached", "batch_received"}:
                    status = "access_pilot_passed" if pilot["status"] == "passed" else "access_pilot_failed" if pilot["status"] == "failed" else "access_pilot_incomplete"
            with db:
                db.execute("UPDATE invocations SET finished_at=?,status=? WHERE id=?", (now(), status, invocation))
            return finish({**progress, "selected_batch": selected, "requests_this_run": count,
                           "imported_this_run": imported, "status": status, **extra})
        finally:
            db.close()
