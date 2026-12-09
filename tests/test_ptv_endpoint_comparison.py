import csv
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.error import HTTPError, URLError
import json

import pytest

from experiments import tsp_ptv_endpoint_comparison as endpoint
from experiments.tsp_toll_pilot_ptv import digest, write_json
from src.tsp.etl.ptv import PtvClient


GEOMETRY = {"type": "LineString", "coordinates": [[-8.4, 43.3], [-8.5, 43.1], [-8.6, 42.9]]}


class RouteResponse:
    status = 200
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self):
        return json.dumps({"distance": 1100, "travelTime": 105, "violated": False,
                           "polyline": json.dumps(GEOMETRY),
                           "toll": {"costs": {"prices": [{"price": 13.51, "currency": "EUR"}]}},
                           "events": [], "warnings": []}).encode()


@pytest.fixture
def reference(tmp_path):
    path = tmp_path / "old"
    path.mkdir()
    write_json(path / "plan.json", {"case_id": "a_coruna_pontevedra", "origin_id": "a_coruna",
               "destination_id": "pontevedra", "ors_route_id": "ors-test",
               "ors_geometry_sha256": digest(GEOMETRY["coordinates"]), "ors_distance_m": 1000, "ors_duration_s": 100})
    write_json(path / "run.json", {"departure_time": "2026-12-09T10:00:00+01:00"})
    write_json(path / "ors_original.geojson", {"type": "Feature", "geometry": GEOMETRY})
    write_json(path / "inspection.json", {"geometry": GEOMETRY, "distance_m": 1200, "duration_s": 110,
               "provider_total_excl_vat_eur": 18.43, "economic_status": "UNVERIFIED_PROVIDER_ESTIMATE"})
    components = tmp_path / "components.csv"
    with components.open("w", encoding="utf-8", newline="") as stream:
        fields = ["origin_id", "destination_id", "route_id", "toll_eur_base", "toll_status"]
        writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader()
        writer.writerow(dict(zip(fields, ["a_coruna", "pontevedra", "ors-test", "16.35", "OFFICIAL_TARIFF_COMPOSITION_INFERENCE"])))
    return path, components


def test_endpoint_request_has_exactly_two_waypoints_and_no_track():
    requests = []
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return b'{}'
    def opener(request, **kwargs):
        requests.append(request)
        return Response()
    client = PtvClient(max_http_requests=1, api_key="SECRET", opener=opener)
    client.get_route_between(GEOMETRY["coordinates"][0], GEOMETRY["coordinates"][-1], "2026-12-09T10:00:00+01:00", execute=True)
    assert len(requests) == 1 and requests[0].data is None
    query = parse_qs(urlsplit(requests[0].full_url).query)
    assert query["waypoints"] == ["43.3,-8.4", "42.9,-8.6"]
    assert "routeId" not in query and "positions" not in query
    assert query["profile"] == ["EUR_CAR"] and query["options[routingMode]"] == ["FAST"]


def test_offline_comparison_never_calls_network(reference, tmp_path):
    ref, components = reference
    client = PtvClient(max_http_requests=1, opener=lambda *a, **k: pytest.fail("no debe consultar"))
    output = tmp_path / "offline"
    state = endpoint.run(output, ref, client=client, components=components)
    assert state["http_requests_made"] == 0
    assert endpoint.read_json(output / "plan.json")["input_positions_sent"] == 2


def test_one_live_call_saves_all_three_routes_and_does_not_replace_reference(reference, tmp_path):
    ref, components = reference
    before = {p.name: p.read_bytes() for p in ref.iterdir()}
    calls = []
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self):
            return json.dumps({"distance": 1100, "travelTime": 105, "violated": False,
                   "polyline": json.dumps(GEOMETRY), "toll": {"costs": {"prices": [{"price": 13.51, "currency": "EUR"}]}},
                   "events": [], "warnings": []}).encode()
    def opener(request, **kwargs):
        calls.append(request)
        return Response()
    client = PtvClient(max_http_requests=1, api_key="SECRET", opener=opener)
    output = tmp_path / "live"
    state = endpoint.run(output, ref, execute=True, client=client, components=components)
    result = endpoint.read_json(output / "comparison.json")
    assert state["http_requests_made"] == 1 and len(calls) == 1
    assert result["endpoint_minus_track_toll_gross_eur"] == "-5.95"
    assert result["endpoint_minus_standard_reference_gross_eur"] == "0.00"
    assert len(result["records"]) == 3 and not result["economic_matrix_updated"]
    assert (output / "comparison.png").exists() and (output / "comparison.html").exists()
    assert len(endpoint.read_json(output / "comparison.geojson")["features"]) == 3
    assert before == {p.name: p.read_bytes() for p in ref.iterdir()}
    response_before = (output / "response.json").read_bytes()
    cached = endpoint.run(output, ref, execute=True, components=components,
                          client=PtvClient(max_http_requests=1, opener=lambda *a, **k: pytest.fail("no debe consultar")))
    assert cached["response_reused"] and cached["http_requests_made"] == 0
    assert cached["http_requests_total"] == 1 and len(cached["attempts"]) == 1
    assert response_before == (output / "response.json").read_bytes()


def test_repeated_connection_errors_can_retry_same_folder_and_preserve_history(reference, tmp_path):
    ref, components = reference
    output = tmp_path / "retry"
    def disconnected(*args, **kwargs):
        raise URLError(ConnectionRefusedError(10061, "connection refused SECRET"))
    def attempt(opener):
        return endpoint.run(output, ref, execute=True, components=components,
                            client=PtvClient(max_http_requests=1, api_key="SECRET", opener=opener))
    first = attempt(disconnected)
    assert first["status"] == "stopped_error" and first["http_requests_made"] == 1
    frozen = {name: (output / name).read_bytes() for name in ["plan.json", "ors_original.geojson"]}
    second = attempt(disconnected)
    assert second["http_requests_total"] == 2 and len(second["attempts"]) == 2
    assert not (output / "response.json").exists()
    final = attempt(lambda *a, **k: RouteResponse())
    assert final["http_requests_made"] == 1 and final["http_requests_total"] == 3
    assert [a["status"] for a in final["attempts"]] == ["stopped_error", "stopped_error", final["status"]]
    assert all(a["http_requests_made"] == 1 for a in final["attempts"])
    assert "SECRET" not in (output / "run.json").read_text()
    assert frozen == {name: (output / name).read_bytes() for name in frozen}


def test_http_error_cannot_be_retried_as_connection_failure(reference, tmp_path, monkeypatch):
    ref, components = reference
    output = tmp_path / "http-error"
    def unauthorized(request, **kwargs):
        raise HTTPError(request.full_url, 401, "Unauthorized", {}, None)
    state = endpoint.run(output, ref, execute=True, components=components,
                         client=PtvClient(max_http_requests=1, api_key="SECRET", opener=unauthorized))
    assert state["requests"][0]["http_status"] == 401
    before = (output / "run.json").read_bytes()
    monkeypatch.setattr(endpoint.getpass, "getpass", lambda *a: pytest.fail("no debe pedir clave"))
    with pytest.raises(SystemExit) as exc:
        endpoint.main(["--execute", "--prompt-key", "--reference-dir", str(ref), "--output", str(output)])
    assert exc.value.code == 2
    assert before == (output / "run.json").read_bytes()


def test_prepared_folder_can_execute_and_cached_cli_does_not_prompt(reference, tmp_path, monkeypatch):
    ref, components = reference
    output = tmp_path / "prepared"
    endpoint.run(output, ref, components=components)
    state = endpoint.run(output, ref, execute=True, components=components,
                         client=PtvClient(max_http_requests=1, api_key="SECRET", opener=lambda *a, **k: RouteResponse()))
    assert state["http_requests_total"] == 1
    monkeypatch.setattr(endpoint.getpass, "getpass", lambda *a: pytest.fail("no debe pedir clave"))
    original_run = endpoint.run
    def run_with_components(*args, **kwargs):
        return original_run(*args, **kwargs, components=components)
    monkeypatch.setattr(endpoint, "run", run_with_components)
    assert endpoint.main(["--execute", "--prompt-key", "--reference-dir", str(ref), "--output", str(output)]) == 0
    assert endpoint.read_json(output / "run.json")["http_requests_made"] == 0


def test_legacy_connection_failure_is_recognized_but_changed_plan_is_preserved(reference, tmp_path, monkeypatch):
    ref, components = reference
    output = tmp_path / "legacy"
    endpoint.run(output, ref, components=components)
    write_json(output / "run.json", {"status": "stopped_error", "http_requests_made": 1,
               "requests": [{"number": 1, "connection_failed": True}], "error": "connection failed"})
    resumed = endpoint.run(output, ref, execute=True, components=components,
                           client=PtvClient(max_http_requests=1, api_key="SECRET", opener=lambda *a, **k: RouteResponse()))
    assert resumed["http_requests_total"] == 2 and len(resumed["attempts"]) == 2
    plan = endpoint.read_json(output / "plan.json")
    plan["departure_time"] = "different"
    write_json(output / "plan.json", plan)
    before = {p.name: p.read_bytes() for p in output.iterdir()}
    monkeypatch.setattr(endpoint.getpass, "getpass", lambda *a: pytest.fail("no debe pedir clave"))
    with pytest.raises(SystemExit) as exc:
        endpoint.main(["--execute", "--prompt-key", "--reference-dir", str(ref), "--output", str(output)])
    assert exc.value.code == 2
    assert before == {p.name: p.read_bytes() for p in output.iterdir()}


def test_geometry_metrics_detect_a_different_trace():
    shifted = {"type": "LineString", "coordinates": [[-8.3, 43.3], [-8.4, 43.1], [-8.5, 42.9]]}
    same = endpoint.geometry_comparison(GEOMETRY, GEOMETRY)
    different = endpoint.geometry_comparison(GEOMETRY, shifted)
    assert same["ors_to_candidate"]["max_m"] < 1e-6
    assert different["ors_to_candidate"]["max_m"] > 1000
    assert not different["road_equivalence_verified"]
