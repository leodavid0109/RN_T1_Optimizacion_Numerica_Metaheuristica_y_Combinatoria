import json
import traceback
from pathlib import Path
from urllib.error import HTTPError

import pytest

from experiments import tsp_toll_pilot
from src.config import load_config
from src.tsp.etl.here import HereError, HereTollClient, inspect_response, plan_route
from src.tsp.protocol import load_protocol


DATE = "2026-12-09T10:00:00+01:00"
LOCAL_PTV_BUNDLE_MISSING = not Path('data/datasets/spain_tsp_economic_ptv_20261209_r1/freeze.json').is_file()


def payload(*, notices=(), tolls=None):
    return {"routes": [{"id": "here-route", "sections": [{
        "summary": {"length": 1000, "duration": 100}, "polyline": "encoded-geometry",
        "notices": [{"code": code} for code in notices], "tolls": [] if tolls is None else tolls}]}]}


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


def test_offline_and_missing_inputs_never_call_network():
    def fail(*args, **kwargs):
        pytest.fail("no debe hacer HTTP")
    client = HereTollClient(api_key="", opener=fail)
    plan = plan_route("test", (40, -3), (41, 2), DATE)
    assert client.execute(plan) is plan
    with pytest.raises(HereError, match="HERE_API_KEY"):
        client.execute(plan, execute=True)
    with pytest.raises(HereError, match="fecha"):
        client.execute(plan_route("test", (40, -3), (41, 2)), execute=True)
    assert client.http_requests_made == 0
    with pytest.raises(ValueError, match="zona"):
        plan_route("test", (40, -3), (41, 2), "2026-12-09T10:00:00")


def test_transport_caps_requests_and_removes_reflected_credentials():
    calls = []
    def opener(request, **kwargs):
        calls.append(request)
        return Response({**payload(), "message": "echo SECRET"})
    client = HereTollClient(api_key="SECRET", opener=opener)
    plan = plan_route("test", (40, -3), (41, 2), DATE)
    result = client.execute(plan, execute=True)
    assert "SECRET" not in json.dumps(result)
    assert "SECRET" not in json.dumps(plan.parameters)
    with pytest.raises(HereError, match="agotado"):
        client.execute(plan, execute=True)
    assert len(calls) == 1


def test_http_error_never_exposes_authenticated_url():
    def opener(request, **kwargs):
        raise HTTPError(request.full_url, 401, "contains SECRET", {}, None)
    client = HereTollClient(api_key="SECRET", opener=opener)
    with pytest.raises(HereError) as exc:
        client.execute(plan_route("test", (40, -3), (41, 2), DATE), execute=True)
    assert "SECRET" not in "".join(traceback.format_exception(exc.value))
    assert client.http_requests_made == 1


def test_empty_tolls_are_unknown_and_fare_options_are_not_added():
    inspection = inspect_response(payload())
    assert inspection["economic_status"] == "UNKNOWN_NOT_ZERO"
    assert inspection["total_toll_eur"] is None
    fares = [{"id": "cash", "price": {"type": "value", "currency": "EUR", "value": 10},
              "paymentMethods": ["cash"]},
             {"id": "card", "price": {"type": "value", "currency": "EUR", "value": 8},
              "paymentMethods": ["bankCard"]}]
    data = payload(tolls=[{"tollSystem": "test", "fares": fares}])
    data["routes"][0]["sections"].append(data["routes"][0]["sections"][0])
    inspection = inspect_response(data)
    assert len(inspection["fares"]) == 4 # Se conserva evidencia del fare repetido entre secciones.
    assert inspection["total_toll_eur"] is None
    assert inspection["distance_m"] == 2000
    assert not inspection["ors_route_equivalent"]


@pytest.fixture(scope="module")
def prepared():
    cfg = load_config("configs/tsp_toll_pilot.yaml")
    return cfg, tsp_toll_pilot.prepare_cases(cfg, DATE)


def test_five_pilot_cases_have_published_ors_lineage(prepared):
    cfg, cases = prepared
    assert len(cases) == 5
    assert all(c["ors_reference"]["geometry_sha256"] for c in cases)
    assert "a_coruna_pontevedra" in {c["id"] for c in cases}
    assert all("apiKey" not in c["request"]["parameters"] for c in cases)
    with pytest.raises(ValueError, match="desconocidos"):
        tsp_toll_pilot.prepare_cases(cfg, DATE, ["vigo"])


def test_pilot_stops_on_unavailable_tolls_and_saves_evidence(tmp_path, monkeypatch, prepared):
    cfg, cases = prepared
    monkeypatch.setattr(tsp_toll_pilot, "prepare_cases", lambda *args: cases)
    client = HereTollClient(max_http_requests=5, api_key="SECRET", opener=lambda *a, **k:
                            Response(payload(notices=["tollsDataUnavailable"])))
    result = tsp_toll_pilot.run_pilot(cfg, tmp_path / "pilot", execute=True, client=client)
    assert result["status"] == "stopped_incomplete_response"
    assert result["http_requests_made"] == 1
    assert len(list((tmp_path / "pilot").glob("*_raw.json"))) == 1
    assert "SECRET" not in "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "pilot").iterdir())
    assert (tmp_path / "pilot" / "validation.csv").is_file()
    with pytest.raises(FileExistsError):
        tsp_toll_pilot.run_pilot(cfg, tmp_path / "pilot")


def test_pilot_rejects_more_cases_than_budget_before_http(tmp_path, monkeypatch, prepared):
    cfg, cases = prepared
    monkeypatch.setattr(tsp_toll_pilot, "prepare_cases", lambda *args: cases)
    with pytest.raises(ValueError, match="límite"):
        tsp_toll_pilot.run_pilot(cfg, tmp_path / "pilot", execute=True, max_requests=1)
    assert not (tmp_path / "pilot").exists()


@pytest.mark.skipif(LOCAL_PTV_BUNDLE_MISSING, reason='Requiere el paquete PTV local; no se redistribuyen las respuestas del proveedor')
def test_common_protocol_matches_ga_and_separates_tuning_seeds():
    cfg = load_protocol("configs/tsp_protocol.yaml")
    ga = load_config("configs/tsp_ga.yaml")
    assert cfg["ga"] == ga["ga"]
    assert cfg["objective_budget_each"] == ga["presupuesto"]
    assert not set(cfg["seeds"]) & set(cfg["aco_tuning"]["seeds"])


@pytest.mark.skipif(LOCAL_PTV_BUNDLE_MISSING, reason='Requiere el paquete PTV local')
def test_ga_common_protocol_replaces_demo_budget_and_seeds(tmp_path, monkeypatch):
    import pandas as pd
    from experiments import tsp_ga_experiment
    captured = {}
    def experiment(cfg, results, figures):
        captured.update(cfg)
        results.mkdir()
        (results / "alcance.txt").write_text("prueba simulada", encoding="utf-8")
        return pd.DataFrame()
    monkeypatch.setattr(tsp_ga_experiment, "run_experiment", experiment)
    tsp_ga_experiment.main(["--protocol", "configs/tsp_protocol.yaml", "--no-figures",
                            "--results", str(tmp_path / "ga")])
    assert captured["presupuesto"] == 20000
    assert captured["seeds"] == list(range(30))
    protocol = load_protocol('configs/tsp_protocol.yaml')
    assert captured["valores_hora"] == protocol['hour_values']
    assert captured['dataset'] == protocol['dataset']
    assert (tmp_path / "ga" / "protocolo.json").is_file()


def test_aco_blocks_final_runs_before_tuning(monkeypatch):
    import sys
    from experiments import run_tsp_economic_aco
    monkeypatch.setattr(run_tsp_economic_aco, 'load_protocol',
                        lambda _: {'aco_tuning': {'selected_parameters': None}})
    monkeypatch.setattr(sys, "argv", ["aco", "--protocol", "configs/tsp_protocol.yaml"])
    monkeypatch.setattr(run_tsp_economic_aco, "run_repetitions", lambda **kw: pytest.fail("no debe correr"))
    with pytest.raises(SystemExit) as exc:
        run_tsp_economic_aco.main()
    assert exc.value.code == 2


def test_aco_accepts_shared_seed_labels_and_records_effective_parameters():
    from experiments.run_tsp_economic_aco import run_repetitions
    params = {"n_ants": 1, "alpha": 1.0, "beta": 5.0, "rho": 0.2, "q": 1.0, "tau0": 1.0}
    result = run_repetitions(hour_values=(25,), seeds=tuple(range(30)), budget=1, aco_params=params)
    assert result["algorithm_parameters"] == params
    assert result["seeds"] == list(range(30))
    assert all(r["objective_evaluations"] == 1 for r in result["runs"])


def test_malformed_toll_data_is_an_explicit_error():
    data = payload()
    data["routes"][0]["sections"][0]["tolls"] = None
    with pytest.raises(HereError, match="peajes"):
        inspect_response(data)
