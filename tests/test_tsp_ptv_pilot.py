from datetime import datetime, timedelta, timezone
import gzip
from hashlib import sha256
import json
from pathlib import Path
from urllib.error import HTTPError

import pytest

from experiments import tsp_toll_pilot_ptv as pilot
from src.tsp.etl.ptv import PtvClient, PtvError, decode_geometry, inspect_tolls, track_payload


DATE = "2026-12-09T10:00:00+01:00"
TRACK = "11111111-1111-4111-8111-111111111111"
ROUTE = "22222222-2222-4222-8222-222222222222"
GEOMETRY = {"type": "LineString", "coordinates": [[-8.4, 43.3], [-8.5, 43.1], [-8.6, 42.9]]}


class Response:
    status = 200

    def __init__(self, data):
        self.data = data

    def read(self):
        return json.dumps(self.data).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def matching():
    return {"status": "SUCCEEDED", "matchedTrack": {"id": TRACK, "distance": 1000,
        "geometry": json.dumps({"type": "MultiLineString", "coordinates": [GEOMETRY["coordinates"]]}),
        "paths": [{"routeId": ROUTE, "startTrackPositionIndex": 0, "endTrackPositionIndex": 2}],
        "trackPositions": [{"matchType": "MATCH_SUCCESSFUL"} for _ in range(3)]}}


def routing(toll=True):
    data = {"distance": 1000, "travelTime": 120, "violated": False,
            "polyline": json.dumps(GEOMETRY), "events": [], "warnings": []}
    if toll:
        data["toll"] = {"costs": {"prices": [{"price": 10, "currency": "EUR"}],
                                  "containsApproximatedSections": False},
                        "sections": [{"costs": [{"price": 10}, {"price": 8}]}], "systems": []}
    return data


@pytest.fixture
def cfg(tmp_path):
    root = tmp_path / "ors"
    root.mkdir()
    record = {"origin_id": "a_coruna", "destination_id": "pontevedra", "route_id": "ors-test",
              "geometry": GEOMETRY, "geometry_sha256": pilot.digest(GEOMETRY["coordinates"]),
              "distance_m": 990, "duration_s": 100, "acquired_at": "2026-10-12T10:00:00+00:00"}
    with gzip.open(root / "routes-0001.jsonl.gz", "wt", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")
    return {"schema_version": 1, "provider": "PTV", "profile": "EUR_CAR", "ors_routes": str(root),
            "case_id": "a_coruna_pontevedra", "origin_id": "a_coruna", "destination_id": "pontevedra",
            "official_reference": "https://www.audasa.es/tarifas/", "max_http_requests": 5,
            "timeout_seconds": 30, "maximum_polling_period_ms": 0, "max_track_positions": 16200}


def client_for(replies, limit=5):
    replies = iter(replies)
    calls = []
    def opener(request, **kwargs):
        calls.append(request)
        return Response(next(replies))
    return PtvClient(api_key="SECRET", max_http_requests=limit, opener=opener), calls


def test_offline_preserves_every_original_point_and_never_requests(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(PtvClient, "_request", lambda *a, **k: pytest.fail("no debe hacer HTTP"))
    out = tmp_path / "pilot"
    state = pilot.run_pilot(cfg, out)
    body = pilot.read_json(out / "mapmatch_request.json")
    assert state["http_requests_total"] == 0
    assert body["positions"] == [{"latitude": lat, "longitude": lon} for lon, lat in GEOMETRY["coordinates"]]
    assert pilot.read_json(out / "ors_original.geojson")["geometry"] == GEOMETRY
    assert pilot.read_json(out / "plan.json")["simplified"] is False
    with pytest.raises(FileExistsError):
        pilot.run_pilot(cfg, out)


def test_one_route_three_calls_saves_separate_geometries_and_net_toll(cfg, tmp_path):
    client, calls = client_for([{"id": TRACK, "echo": "SECRET"}, matching(), routing()])
    out = tmp_path / "live"
    before = {p.name: sha256(p.read_bytes()).hexdigest() for p in Path(cfg['ors_routes']).iterdir()}
    state = pilot.run_pilot(cfg, out, execute=True, departure_time=DATE, client=client)
    assert state["status"] == "received_pending_validation"
    assert state["http_requests_total"] == 3 and len(calls) == 3
    assert calls[0].get_method() == "POST"
    assert all("SECRET" not in c.full_url for c in calls)
    assert all(c.get_header("Apikey") == "SECRET" for c in calls)
    assert "profile=EUR_CAR" in calls[-1].full_url and "routeId=" + ROUTE in calls[-1].full_url
    result = pilot.read_json(out / "inspection.json")
    assert result["provider_total_excl_vat_eur"] == 10 # No suma la alternativa de 8.
    assert result["official_total_eur"] is None and not result["ors_route_equivalent"]
    assert (out / "comparison.png").exists()
    assert (out / "ptv_matched.geojson").exists() and (out / "ptv_routed.geojson").exists()
    assert "SECRET" not in "".join(p.read_text(encoding="utf-8") for p in out.glob("*.json"))
    after = {p.name: sha256(p.read_bytes()).hexdigest() for p in Path(cfg['ors_routes']).iterdir()}
    assert before == after


def test_pending_resume_does_not_post_again(cfg, tmp_path):
    first, calls = client_for([{"id": TRACK}, {"status": "RUNNING"}], limit=3)
    out = tmp_path / "pending"
    state = pilot.run_pilot(cfg, out, execute=True, departure_time=DATE, max_requests=3, client=first)
    assert state["status"] == "pending_matching_resume_required" and len(calls) == 2
    second, calls2 = client_for([matching(), routing()], limit=3)
    state = pilot.run_pilot(cfg, out, execute=True, resume=True, max_requests=3, client=second)
    assert state["status"] == "received_pending_validation" and state["http_requests_total"] == 4
    assert all(c.get_method() == "GET" for c in calls2)


@pytest.mark.parametrize("problem", ["partial", "split", "failed_position", "missing_geometry"])
def test_partial_match_stops_before_toll_call(cfg, tmp_path, problem):
    data = matching()
    if problem == "partial": data["matchedTrack"]["paths"][0]["endTrackPositionIndex"] = 1
    if problem == "split": data["matchedTrack"]["paths"] *= 2
    if problem == "failed_position": data["matchedTrack"]["trackPositions"][1]["matchType"] = "MATCH_FAILED"
    if problem == "missing_geometry": data["matchedTrack"].pop("geometry")
    client, calls = client_for([{"id": TRACK}, data])
    state = pilot.run_pilot(cfg, tmp_path / "bad", execute=True, departure_time=DATE, client=client)
    assert state["status"] == "stopped_error" and len(calls) == 2


def test_no_toll_data_remains_unknown_instead_of_zero():
    result = inspect_tolls(routing(toll=False))
    assert result["economic_status"] == "UNKNOWN_NOT_ZERO"
    assert result["provider_total_excl_vat_eur"] is None


def test_key_and_date_are_checked_before_creating_files_or_http(cfg, tmp_path):
    client = PtvClient(api_key="", opener=lambda *a, **k: pytest.fail("HTTP inesperado"))
    with pytest.raises(PtvError, match="PTV_API_KEY"):
        pilot.run_pilot(cfg, tmp_path / "no-key", execute=True, departure_time=DATE, client=client)
    with pytest.raises(ValueError, match="departure-time"):
        pilot.run_pilot(cfg, tmp_path / "no-date", execute=True, client=client)
    assert not (tmp_path / "no-key").exists() and client.http_requests_made == 0


def test_http_error_stops_and_sanitizes_credentials(cfg, tmp_path):
    def opener(request, **kwargs):
        raise HTTPError(request.full_url, 401, "SECRET", {}, None)
    client = PtvClient(api_key="SECRET", opener=opener)
    state = pilot.run_pilot(cfg, tmp_path / "error", execute=True, departure_time=DATE, client=client)
    assert state["status"] == "stopped_error" and state["http_requests_total"] == 1
    assert "SECRET" not in json.dumps(state)
    assert "401" in state["last_error"]


def test_cannot_resume_creation_with_uncertain_outcome(cfg, tmp_path):
    client, _ = client_for([{}])
    out = tmp_path / "uncertain"
    pilot.run_pilot(cfg, out, execute=True, departure_time=DATE, client=client)
    second, calls = client_for([])
    state = pilot.run_pilot(cfg, out, execute=True, resume=True, client=second)
    assert state["status"] == "stopped_error" and not calls


def test_expired_track_and_modified_preparation_cannot_be_reused(cfg, tmp_path):
    out = tmp_path / "expired"
    pilot.run_pilot(cfg, out)
    state = pilot.read_json(out / "run.json")
    state.update(track_id=TRACK, track_created_at=(datetime.now(timezone.utc) - timedelta(hours=13)).isoformat())
    pilot.write_json(out / "run.json", state)
    client, calls = client_for([])
    result = pilot.run_pilot(cfg, out, execute=True, resume=True, departure_time=DATE, client=client)
    assert not calls and "12 horas" in result["last_error"]
    pilot.write_json(out / "mapmatch_request.json", {})
    with pytest.raises(ValueError, match="preparación cambió"):
        pilot.run_pilot(cfg, out, resume=True)


def test_position_limit_and_http_budget_are_strict():
    with pytest.raises(ValueError, match="16.200"):
        track_payload({"type": "LineString", "coordinates": [[0, 0]] * 16201})
    client, calls = client_for([{"id": TRACK}], limit=1)
    client.create_track(track_payload(GEOMETRY), execute=True)
    with pytest.raises(PtvError, match="agotado"):
        client.get_track(TRACK, execute=True)
    assert len(calls) == 1


def test_output_geometry_can_have_more_points_than_the_input_limit():
    line = {"type": "LineString", "coordinates": [[-8.4, 43.3]] * 16201}
    decoded = decode_geometry({"type": "GeometryCollection", "geometries": [line]})
    assert len(decoded["coordinates"][0]) == 16201


def test_not_considered_is_a_review_warning_on_a_continuous_path(cfg, tmp_path):
    data = matching()
    data["matchedTrack"]["trackPositions"][1]["matchType"] = "NOT_CONSIDERED"
    client, calls = client_for([{"id": TRACK}, data, routing()])
    out = tmp_path / "ignored"
    state = pilot.run_pilot(cfg, out, execute=True, departure_time=DATE, client=client)
    assert state["status"] == "received_pending_validation" and len(calls) == 3
    quality = pilot.read_json(out / "matching_quality.json")
    assert quality["not_considered_positions"] == 1 and quality["not_considered_indices"] == [1]
    assert quality["review_required"] and not quality["ors_route_equivalent"]


def test_cached_matching_can_be_recovered_offline_then_finish_with_one_get(cfg, tmp_path):
    out = tmp_path / "cached"
    pilot.run_pilot(cfg, out)
    state = pilot.read_json(out / "run.json")
    state.update(status="stopped_error", last_error="old strict filter", track_id=TRACK,
                 creation_started=True, track_created_at=datetime.now(timezone.utc).isoformat(),
                 departure_time=DATE, http_requests_total=2)
    data = matching()
    data["matchedTrack"]["trackPositions"][1]["matchType"] = "NOT_CONSIDERED"
    pilot.save_response(out, state, "matching", data)
    state = pilot.run_pilot(cfg, out, resume=True)
    assert state["status"] == "ready_for_toll_query" and state["http_requests_total"] == 2
    assert state["matching_recoveries"][0]["previous_error"] == "old strict filter"
    client, calls = client_for([routing()], limit=1)
    state = pilot.run_pilot(cfg, out, execute=True, resume=True, max_requests=1, client=client)
    assert state["status"] == "received_pending_validation" and state["http_requests_total"] == 3
    assert len(calls) == 1 and calls[0].get_method() == "GET"
    assert "/routing/v1/routes?" in calls[0].full_url


def test_ignored_endpoint_does_not_pass_as_complete_path(cfg, tmp_path):
    data = matching()
    data["matchedTrack"]["trackPositions"][0]["matchType"] = "NOT_CONSIDERED"
    client, calls = client_for([{"id": TRACK}, data])
    state = pilot.run_pilot(cfg, tmp_path / "endpoint", execute=True, departure_time=DATE, client=client)
    assert state["status"] == "stopped_error" and len(calls) == 2
