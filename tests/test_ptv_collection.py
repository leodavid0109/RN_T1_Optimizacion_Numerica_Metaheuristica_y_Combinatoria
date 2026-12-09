import gzip
import json
import sqlite3
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from src.tsp.etl.ptv import PtvClient, PtvError, inspect_tolls
from src.tsp.etl import ptv_collection as collection


GEOMETRY = {"type": "LineString", "coordinates": [[-8.4, 43.3], [-8.6, 42.9]]}
DATE = "2026-12-09T10:00:00+01:00"


def raw_response(net=17.27, country="ES"):
    return {"distance": 139154, "travelTime": 5099, "violated": False,
            "polyline": json.dumps(GEOMETRY), "warnings": [], "events": [],
            "toll": {"costs": {"prices": [{"price": net, "currency": "EUR"}], "containsApproximatedSections": False},
                     "sections": [{"countryCode": country, "costs": [{"price": net, "currency": "EUR"}]}],
                     "systems": [{"name": "AUDASA", "tariffVersion": "2026-01 rate"}]}}


class Response:
    status = 200
    def __init__(self, raw=None): self.raw = raw if raw is not None else raw_response()
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self): return json.dumps(self.raw).encode()


@pytest.fixture
def cfg(tmp_path):
    cities = tmp_path / "cities.csv"
    cities.write_text("city_id,name\na,A\nb,B\nc,C\n", encoding="utf-8")
    routes = tmp_path / "ors"
    routes.mkdir()
    with gzip.open(routes / "routes.jsonl.gz", "wt", encoding="utf-8") as stream:
        positions = {"a": [-8.4, 43.3], "b": [-8.6, 42.9], "c": [-7.5, 42.0]}
        for a in positions:
            for b in positions:
                if a != b:
                    geometry = {"type": "LineString", "coordinates": [positions[a], positions[b]]}
                    stream.write(json.dumps({"origin_id": a, "destination_id": b, "route_id": f"ors-{a}-{b}",
                                             "geometry": geometry, "geometry_sha256": collection.digest(geometry["coordinates"])}) + "\n")
    return {"schema_version": 1, "profile": "EUR_CAR", "endpoint_source": "ORS_ROUTE_ENDPOINTS",
            "cities": str(cities), "ors_routes": str(routes), "departure_time": DATE,
            "batch_size": 2, "max_requests_per_run": 1,
            "minimum_interval_seconds": 1, "timeout_seconds": 30,
            "vat_rate_es": "0.21", "vat_source": "https://official.example/tariffs.pdf", "import_pilots": []}


def factory(calls, responses=None):
    iterator = iter(responses) if responses is not None else None
    def opener(request, **kwargs):
        calls.append(request.full_url)
        value = next(iterator) if iterator is not None else Response()
        if isinstance(value, BaseException): raise value
        return value
    return lambda: PtvClient(max_http_requests=1, api_key="SECRET", opener=opener)


def run(cfg, root, **kwargs):
    return collection.run_collection(cfg, root, sleep=lambda seconds: None, **kwargs)


def test_offline_plan_complete_directed_and_stable(cfg, tmp_path):
    root = tmp_path / "collection"
    result = run(cfg, root, prompt_key=lambda: pytest.fail("sin clave ni red"))
    assert result["route_count"] == 6 and result["city_count"] == 3
    assert len(result["batches"]) == 3 and result["requests_this_run"] == 0
    before = (root / "manifest.json").read_bytes()
    assert run(cfg, root)["received"] == 0
    assert (root / "manifest.json").read_bytes() == before
    plan = collection.load_json(root / "manifest.json")
    assert [(r["origin_id"], r["destination_id"]) for r in plan["routes"]] == [("a", "b"), ("a", "c"), ("b", "a"), ("b", "c"), ("c", "a"), ("c", "b")]


def test_batches_resume_without_repeat_and_export_geometry_gross_price(cfg, tmp_path):
    calls, intervals = [], []
    root = tmp_path / "collection"
    first = collection.run_collection(cfg, root, execute=True, client_factory=factory(calls), sleep=intervals.append)
    second = collection.run_collection(cfg, root, execute=True, max_requests=100, client_factory=factory(calls), sleep=intervals.append)
    assert first["received"] == 1 and second["received"] == 2
    assert second["requests_this_run"] == 1 and second["status"] == "batch_received"
    for expected in [4, 6]:
        result = collection.run_collection(cfg, root, execute=True, max_requests=100, client_factory=factory(calls), sleep=intervals.append)
        assert result["received"] == expected and result["requests_this_run"] == 2
    assert intervals == [1, 1] and len(set(calls)) == len(calls) == 6
    complete = run(cfg, root, execute=True, prompt_key=lambda: pytest.fail("colección completa no debe pedir clave"))
    assert complete["status"] == "all_responses_received" and complete["requests_this_run"] == 0
    feature = collection.load_json(root / "routes/a__b/route.geojson")
    assert feature["geometry"] == GEOMETRY
    assert feature["properties"]["toll_incl_vat_eur"] == "20.90"
    assert feature["properties"]["toll_systems"][0]["tariffVersion"] == "2026-01 rate"
    assert not feature["properties"]["ready_for_economic_matrix"]
    assert "SECRET" not in (root / "collection.sqlite3").read_bytes().decode("latin1")


def test_connection_failure_stops_then_retries_without_repeating_success(cfg, tmp_path):
    root, calls = tmp_path / "collection", []
    failed = run(cfg, root, execute=True, max_requests=2,
                 client_factory=factory(calls, [Response(), URLError(ConnectionRefusedError(10061, "SECRET"))]))
    assert failed["status"] == "retry_connection" and failed["received"] == 1
    resumed = run(cfg, root, execute=True, max_requests=2, client_factory=factory(calls))
    assert resumed["requests_this_run"] == 1 and resumed["received"] == 2
    assert calls[0] != calls[1] == calls[2]


def test_transient_dns_retried_within_budget_and_successes_not_repeated(cfg, tmp_path):
    root, calls, pauses = tmp_path / "collection", [], []
    dns_error = URLError(socket.gaierror(11001, "test DNS failure"))
    result = collection.run_collection(cfg, root, execute=True, max_requests=3,
                client_factory=factory(calls, [dns_error, Response(), Response()]), sleep=pauses.append)
    assert result["status"] == "batch_received" and result["received"] == 2
    assert result["requests_this_run"] == 3 and calls[0] == calls[1] != calls[2]
    assert pauses == [2, 1, 1]
    with sqlite3.connect(root / "collection.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM attempts WHERE http_status=200").fetchone()[0] == 2
    # Una nueva invocación de un lote completo no consulta ni pide clave.
    done = run(cfg, root, execute=True, batch=1, prompt_key=lambda: pytest.fail("lote recibido"))
    assert done["requests_this_run"] == 0


@pytest.mark.parametrize("budget,expected_attempts", [(100, 3), (2, 2), (1, 1)])
def test_persistent_dns_stops_with_bounded_retries(cfg, tmp_path, budget, expected_attempts):
    calls = []
    result = run(cfg, tmp_path / "collection", execute=True, max_requests=budget,
                 client_factory=factory(calls, [URLError(socket.gaierror(11001, "test DNS"))] * 3))
    assert result["status"] == "retry_connection" and result["received"] == 0
    assert result["requests_this_run"] == len(calls) == expected_attempts


def test_http_quota_failure_stops_and_requires_explicit_retry(cfg, tmp_path):
    root, calls = tmp_path / "collection", []
    error = HTTPError("https://api.myptv.com", 429, "quota", {}, None)
    stopped = run(cfg, root, execute=True, max_requests=2, client_factory=factory(calls, [error]))
    assert stopped["status"] == "blocked_http" and len(calls) == 1
    again = run(cfg, root, execute=True, prompt_key=lambda: pytest.fail("no debe pedir clave"))
    assert again["status"] == "blocked_requires_review"
    recovered = run(cfg, root, execute=True, retry_http=True, client_factory=factory(calls))
    assert recovered["received"] == 1 and recovered["http_attempts_total"] == 2


def test_daily_counter_does_not_block_further_batches(cfg, tmp_path):
    root, calls = tmp_path / "collection", []
    day = lambda: "2026-12-08T20:00:00+00:00"
    run(cfg, root)
    request_id = collection.load_json(root / "manifest.json")["routes"][0]["request_id"]
    with sqlite3.connect(root / "collection.sqlite3") as db:
        db.executemany("INSERT INTO attempts(request_id,started_at,status) VALUES (?,?,'imported')",
                       [(request_id, day())] * 451)
    first = run(cfg, root, execute=True, max_requests=2, client_factory=factory(calls), now=day)
    assert first["received"] == 2 and first["local_attempts_today"] == 453
    same_day = run(cfg, root, execute=True, client_factory=factory(calls), now=day)
    assert same_day["requests_this_run"] == 1 and len(calls) == 3
    assert same_day["local_attempts_today"] == 454
    assert "daily_request_limit" not in same_day and "local_requests_remaining_today" not in same_day


def test_interrupted_request_is_not_blindly_sent_again(cfg, tmp_path):
    root, calls = tmp_path / "collection", []
    with pytest.raises(KeyboardInterrupt):
        run(cfg, root, execute=True, client_factory=factory(calls, [KeyboardInterrupt()]))
    result = run(cfg, root, execute=True, prompt_key=lambda: pytest.fail("interrupción requiere revisar"))
    assert result["status"] == "blocked_requires_review" and len(calls) == 1


def test_response_survives_export_error_and_is_recovered_without_network(cfg, tmp_path, monkeypatch):
    root, calls = tmp_path / "collection", []
    original = collection.refresh_and_export
    count = 0
    def fail_second(*args):
        nonlocal count
        count += 1
        if count == 2: raise OSError("export interrupted")
        return original(*args)
    monkeypatch.setattr(collection, "refresh_and_export", fail_second)
    with pytest.raises(OSError): run(cfg, root, execute=True, client_factory=factory(calls))
    monkeypatch.setattr(collection, "refresh_and_export", original)
    recovered = run(cfg, root)
    assert recovered["received"] == 1 and len(calls) == 1
    assert (root / "routes/a__b/route.geojson").is_file()
    (root / "routes/a__b/route.geojson").unlink()
    run(cfg, root)
    assert (root / "routes/a__b/route.geojson").is_file() and len(calls) == 1


def test_invalid_response_preserved_and_not_queried_again(cfg, tmp_path):
    root, calls = tmp_path / "collection", []
    raw = raw_response(); raw.pop("polyline")
    first = run(cfg, root, execute=True, max_requests=2, client_factory=factory(calls, [Response(raw)]))
    assert first["received"] == 1 and first["with_geometry"] == 0
    assert first["status"] == "received_review_required"
    run(cfg, root)
    assert len(calls) == 1
    assert collection.load_json(root / "routes/a__b/response.json")["raw_response"] == raw


def test_restricted_route_exported_for_review_without_relaxing_pilot_validation(cfg, tmp_path):
    root, calls = tmp_path / "collection", []
    raw = raw_response()
    raw["violated"] = True
    raw["events"] = [{"countryCode": "ES", "violation": {"type": "PROHIBITED", "accessType": "ENTER"}}]
    with pytest.raises(PtvError, match="violaciones"):
        inspect_tolls(raw)
    result = run(cfg, root, execute=True, client_factory=factory(calls, [Response(raw)]))
    assert result["received"] == result["with_geometry"] == result["with_violations"] == 1
    data = collection.load_json(root / "routes/a__b/route.json")
    assert data["violated"] and data["route_feasibility"] == "REQUIRES_RESTRICTION_REVIEW"
    assert data["violation_events"] == raw["events"] and not data["ready_for_economic_matrix"]
    assert data["toll_incl_vat_eur"] == "20.90"
    run(cfg, root)
    assert len(calls) == 1


def test_zero_toll_with_restriction_events_still_has_explicit_zero_price(cfg):
    plan = collection.prepare(cfg)
    raw = raw_response(net=0)
    raw["toll"]["sections"] = []
    raw["violated"] = True
    raw["events"] = [{"violation": {"type": "PROHIBITED"}}]
    data = collection.normalized_route(raw, plan["routes"][0], plan, DATE)
    assert data["violated"] and data["toll_incl_vat_eur"] == "0.00"
    assert data["vat_status"] == "PROVIDER_ZERO_UNVERIFIED_COVERAGE"
    assert not data["ready_for_economic_matrix"]


def test_pilot_import_is_exact_idempotent_and_counted(cfg, tmp_path):
    root, calls = tmp_path / "collection", []
    plan = collection.prepare(cfg)
    source = tmp_path / "pilot"; source.mkdir()
    route = plan["routes"][0]
    collection.atomic_json(source / "plan.json", {**route, "mode": "ENDPOINTS_ONLY"})
    collection.atomic_json(source / "response.json", {"received_at": "2026-12-08T20:11:09+00:00", "raw_response": raw_response()})
    collection.atomic_json(source / "run.json", {"http_requests_made": 1, "requests": [{"requested_at": "2026-12-08T20:11:08+00:00", "http_status": 200}]})
    cfg["import_pilots"] = [str(source)]
    imported = run(cfg, root)
    assert imported["received"] == imported["http_attempts_total"] == imported["imported_this_run"] == 1
    assert run(cfg, root)["imported_this_run"] == 0
    run(cfg, root, execute=True, client_factory=factory(calls))
    assert len(calls) == 1
    assert parse_qs(urlsplit(calls[0]).query)["waypoints"] == plan["routes"][1]["request"]["parameters"]["waypoints"]


@pytest.mark.parametrize("change", [{"departure_time": "2026-12-10T10:00:00+01:00"}, {"batch_size": 1}])
def test_changed_conditions_do_not_overwrite_or_prompt(cfg, tmp_path, change):
    root = tmp_path / "collection"
    run(cfg, root)
    before = (root / "manifest.json").read_bytes()
    cfg.update(change)
    with pytest.raises(ValueError, match="otras ciudades"):
        run(cfg, root, execute=True, prompt_key=lambda: pytest.fail("no debe pedir clave"))
    assert (root / "manifest.json").read_bytes() == before


def test_vat_does_not_apply_es_rate_to_foreign_or_missing_prices(cfg):
    plan = collection.prepare(cfg); route = plan["routes"][0]
    foreign = collection.normalized_route(raw_response(country="FR"), route, plan, DATE)
    assert foreign["toll_excl_vat_eur"] == "17.27" and foreign["toll_incl_vat_eur"] is None
    missing = raw_response(); missing.pop("toll")
    assert collection.normalized_route(missing, route, plan, DATE)["toll_incl_vat_eur"] is None
    zero = raw_response(net=0); zero["toll"]["sections"] = []
    normalized = collection.normalized_route(zero, route, plan, DATE)
    assert normalized["toll_incl_vat_eur"] == "0.00" and normalized["vat_status"] == "PROVIDER_ZERO_UNVERIFIED_COVERAGE"


def mixed_country_response():
    raw = raw_response(net=39.9)
    raw["toll"]["sections"] = [{"countryCode": "ES"}, {"countryCode": "PT"}]
    raw["toll"]["costs"]["countries"] = [
        {"countryCode": "ES", "price": {"currency": "EUR", "price": 24.37}},
        {"countryCode": "PT", "price": {"currency": "EUR", "price": 15.53}}]
    raw["events"] = [{"countryCode": "PT", "latitude": 40.128, "longitude": -8.484, "toll": {"accessType": "ENTER"}}]
    return raw


def test_mixed_es_pt_vat_from_country_totals_and_audit(cfg, tmp_path):
    from experiments.verify_tsp_ptv_batch import verify
    root, calls = tmp_path / "collection", []
    result = run(cfg, root, execute=True, max_requests=2,
                 client_factory=factory(calls, [Response(mixed_country_response()), Response()]))
    assert result["received"] == 2 and result["with_vat_price"] == 2
    data = collection.load_json(root / "routes/a__b/route.json")
    assert data["toll_incl_vat_eur"] == "48.59" and data["vat_rate"] is None
    assert [(c["country_code"], c["vat_rate"], c["gross_eur"]) for c in data["vat_breakdown"]] == [("ES", "0.21", "29.49"), ("PT", "0.23", "19.10")]
    audit = verify(root, 1)
    assert audit["all_storage_checks_passed"] and audit["all_vat_prices_available"]
    assert audit["previous_responses_unchanged"] is None
    run(cfg, root)
    assert len(calls) == 2


@pytest.mark.parametrize("change", ["missing_countries", "wrong_total", "unknown_country", "pt_islands"])
def test_country_vat_does_not_guess_missing_or_inconsistent_breakdown(cfg, change):
    plan, raw = collection.prepare(cfg), mixed_country_response()
    if change == "missing_countries": raw["toll"]["costs"].pop("countries")
    if change == "wrong_total": raw["toll"]["costs"]["countries"][1]["price"]["price"] = 10
    if change == "unknown_country": raw["toll"]["sections"][1]["countryCode"] = "FR"
    if change == "pt_islands": raw["events"][0]["longitude"] = -28
    data = collection.normalized_route(raw, plan["routes"][0], plan, DATE)
    assert data["toll_incl_vat_eur"] is None and not data["vat_breakdown"]


def test_second_process_lock_and_limits(cfg, tmp_path):
    root = tmp_path / "collection"
    with collection.collection_lock(root):
        with pytest.raises(ValueError, match="otra extracción"):
            run(cfg, root)
    with pytest.raises(ValueError): run(cfg, root, max_requests=101)
    cfg["batch_size"] = 101
    with pytest.raises(ValueError): run(cfg, root)


def test_batch_audit_checks_saved_geometry_and_detects_wrong_vat(cfg, tmp_path):
    from experiments.verify_tsp_ptv_batch import verify
    root, calls = tmp_path / "collection", []
    run(cfg, root, execute=True, max_requests=2, client_factory=factory(calls))
    report = verify(root, 1)
    assert report["all_storage_checks_passed"] and report["verified_routes"] == report["with_vat_price"] == 2
    target = root / "routes/a__b"
    data = collection.load_json(target / "route.json")
    feature = collection.load_json(target / "route.geojson")
    data["toll_incl_vat_eur"] = "999.00"
    feature["properties"] = data
    collection.atomic_json(target / "route.json", data)
    collection.atomic_json(target / "route.geojson", feature)
    failed = verify(root, 1)
    assert not failed["all_storage_checks_passed"] and "IVA" in failed["errors"][0]["error"]
    assert len(calls) == 2 # La auditoría no consulta PTV ni repara datos silenciosamente.


def test_collection_audit_verifies_full_coverage_and_detects_duplicate_success(cfg, tmp_path):
    from experiments.verify_tsp_ptv_collection import verify_collection
    root, calls = tmp_path / "collection", []
    for batch in [1, 2, 3]:
        run(cfg, root, execute=True, batch=batch, max_requests=2, client_factory=factory(calls))
    report = verify_collection(root)
    assert report["passed"] and report["exact_pair_coverage"]
    assert report["verified_routes"] == report["with_vat_price"] == 6
    assert not report["duplicate_successful_queries"] and not report["missing_successful_queries"]
    with sqlite3.connect(root / "collection.sqlite3") as db:
        db.execute("INSERT INTO attempts(request_id,started_at,status,http_status) SELECT request_id,started_at,'received',200 FROM attempts LIMIT 1")
    duplicate = verify_collection(root)
    assert not duplicate["passed"] and len(duplicate["duplicate_successful_queries"]) == 1
    assert len(calls) == 6


def access_revision_fixture(cfg, tmp_path):
    import yaml
    source, calls = tmp_path / "source", []
    def opener(request, **kwargs):
        calls.append(request.full_url)
        points = [list(map(float, p.split(',')))[::-1] for p in parse_qs(urlsplit(request.full_url).query)["waypoints"]]
        raw = raw_response()
        raw["polyline"] = json.dumps({"type": "LineString", "coordinates": points})
        return Response(raw)
    client_factory = lambda: PtvClient(max_http_requests=1, api_key="SECRET", opener=opener)
    for batch in [1, 2, 3]:
        run(cfg, source, execute=True, batch=batch, max_requests=2, client_factory=client_factory)
    evidence = tmp_path / "access.yaml"
    evidence.write_text(yaml.safe_dump({"schema_version": 1, "status": "CANDIDATE_PENDING_PTV",
        "points": {"a": {"lon_lat": [-8.3, 43.3], "official_source": "https://city.example/access", "osm_url": "https://www.openstreetmap.org/way/1"}},
        "pilot_pairs": [["a", "c"], ["c", "a"]]}), encoding="utf-8")
    revision_cfg = {**cfg, "endpoint_source": "PTV_ACCESS_REVISION", "source_collection": str(source),
                    "access_points_file": str(evidence)}
    return source, revision_cfg, client_factory, calls


def test_access_revision_reuses_exact_requests_and_gates_bulk_on_pilot(cfg, tmp_path):
    from experiments.verify_tsp_ptv_collection import verify_collection
    source, revised_cfg, client_factory, calls = access_revision_fixture(cfg, tmp_path)
    before = (source / "collection.sqlite3").read_bytes()
    root = tmp_path / "revision"
    prepared = run(revised_cfg, root)
    assert prepared["changed_routes"] == 4 and prepared["received"] == 2
    assert prepared["source_responses_reused_this_run"] == 2 and len(calls) == 6
    plan = collection.load_json(root / "manifest.json")
    assert [r["access_changed"] for r in plan["routes"]] == [True, True, True, True, False, False]
    blocked = run(revised_cfg, root, execute=True, batch=2, prompt_key=lambda: pytest.fail("primero piloto"))
    assert blocked["status"] == "access_pilot_required" and len(calls) == 6
    pilot = run(revised_cfg, root, execute=True, max_requests=100, client_factory=client_factory)
    assert pilot["status"] == "access_pilot_passed" and pilot["requests_this_run"] == 2
    assert pilot["received"] == 4 and len(calls) == 8
    repeated_pilot = run(revised_cfg, root, execute=True, access_pilot_only=True,
                         prompt_key=lambda: pytest.fail("piloto ya recibido"))
    assert repeated_pilot["status"] == "access_pilot_passed" and repeated_pilot["requests_this_run"] == 0
    assert len(calls) == 8
    # El piloto nunca continúa con las otras rutas en la misma ejecución.
    rest = run(revised_cfg, root, execute=True, batch=2, max_requests=100, client_factory=client_factory)
    assert rest["received"] == 6 and rest["requests_this_run"] == 2
    assert verify_collection(root)["passed"]
    assert run(revised_cfg, root)["source_responses_reused_this_run"] == 0
    assert before == (source / "collection.sqlite3").read_bytes() and len(calls) == 10


def test_failed_access_pilot_does_not_allow_more_calls(cfg, tmp_path):
    source, revised_cfg, client_factory, calls = access_revision_fixture(cfg, tmp_path)
    root = tmp_path / "revision"
    def bad_factory():
        def opener(request, **kwargs):
            calls.append(request.full_url)
            raw = raw_response()
            raw["violated"] = True
            return Response(raw)
        return PtvClient(max_http_requests=1, api_key="SECRET", opener=opener)
    failed = run(revised_cfg, root, execute=True, max_requests=100, client_factory=bad_factory)
    assert failed["status"] == "access_pilot_failed" and failed["requests_this_run"] == 2
    blocked = run(revised_cfg, root, execute=True, max_requests=100,
                  prompt_key=lambda: pytest.fail("piloto falló; no continuar"))
    assert blocked["status"] == "access_pilot_failed" and len(calls) == 8


def test_changed_access_candidate_preserves_existing_revision(cfg, tmp_path):
    import yaml
    source, revised_cfg, client_factory, calls = access_revision_fixture(cfg, tmp_path)
    root = tmp_path / "revision"
    run(revised_cfg, root)
    before = (root / "manifest.json").read_bytes()
    evidence = yaml.safe_load(open(revised_cfg["access_points_file"], encoding="utf-8"))
    evidence["points"]["a"]["lon_lat"] = [-8.2, 43.3]
    with open(revised_cfg["access_points_file"], "w", encoding="utf-8") as stream:
        yaml.safe_dump(evidence, stream)
    with pytest.raises(ValueError, match="otras ciudades"):
        run(revised_cfg, root, execute=True, client_factory=client_factory)
    assert before == (root / "manifest.json").read_bytes() and len(calls) == 6


def test_access_comparison_matches_pairs_after_reordering_and_detects_reused_changes(cfg, tmp_path):
    from experiments.compare_tsp_ptv_access_revision import compare, file_hash
    source, revised_cfg, client_factory, calls = access_revision_fixture(cfg, tmp_path)
    root = tmp_path / "revision"
    run(revised_cfg, root, execute=True, max_requests=100, client_factory=client_factory)
    run(revised_cfg, root, execute=True, batch=2, max_requests=100, client_factory=client_factory)
    collection.atomic_json(source / "acquisition_snapshot.json", {"sha256": {"collection.sqlite3": file_hash(source / "collection.sqlite3")}})
    report = compare(source, root)
    assert report["comparison_passed"] and report["changed_routes"] == 4 and report["reused_routes"] == 2
    assert report["modified_geometry_count"] == 4 and report["reused_routes_identical"]
    assert report["original_sqlite_unchanged"]
    reused = next(r for r in collection.load_json(root / "manifest.json")["routes"] if not r["access_changed"])
    with sqlite3.connect(root / "collection.sqlite3") as db:
        data = json.loads(db.execute("SELECT normalized_json FROM routes WHERE request_id=?", (reused["request_id"],)).fetchone()[0])
        data["toll_incl_vat_eur"] = "999.00"
        db.execute("UPDATE routes SET normalized_json=? WHERE request_id=?", (json.dumps(data), reused["request_id"]))
    altered = compare(source, root)
    assert not altered["comparison_passed"] and altered["errors"]
    assert len(calls) == 10
