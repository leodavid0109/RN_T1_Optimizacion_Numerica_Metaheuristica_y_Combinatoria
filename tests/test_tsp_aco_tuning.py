import pytest
from dataclasses import asdict

from src.tsp import AntSystem, City, TSPProblem
from experiments.tune_tsp_aco_protocol import review_run

from experiments.tune_tsp_aco_protocol import configurations, rank_configurations


def tuning():
    return {'grid': {'n_ants': [10, 30], 'alpha': [1.0], 'beta': [2.0, 5.0], 'rho': [0.2, 0.5]},
            'fixed': {'q': 1.0, 'tau0': 1.0},
            'selection': 'median_final_cost_then_mean_then_lexicographic_parameters'}


def records(parameters, costs, seeds=(100, 101, 102)):
    return [{'parameters': parameters, 'seed': seed, 'best_cost_eur': cost, 'runtime_seconds': 1.0}
            for seed, cost in zip(seeds, costs)]


def test_grid_contains_exactly_eight_distinct_configurations():
    values = configurations(tuning())
    assert len(values) == 8
    assert values[0] == dict(n_ants=10, alpha=1.0, beta=2.0, rho=0.2, q=1.0, tau0=1.0)
    assert values[-1]['n_ants'] == 30 and values[-1]['beta'] == 5 and values[-1]['rho'] == 0.5


def test_selection_prioritizes_median_then_mean_not_best_single_run():
    a, b = configurations(tuning())[:2]
    ranked = rank_configurations(records(a, [1, 20, 30])+records(b, [10, 10, 11]), [a, b], [100, 101, 102], 3000)
    assert ranked[0]['rho'] == b['rho']
    ranked = rank_configurations(records(a, [1, 10, 30])+records(b, [9, 10, 11]), [a, b], [100, 101, 102], 3000)
    assert ranked[0]['rho'] == b['rho']


def test_exact_ties_use_predefined_parameter_order_not_runtime():
    a, b = configurations(tuning())[:2]
    ranked = rank_configurations(records(b, [10, 10, 10])+records(a, [10, 10, 10]), [b, a], [100, 101, 102], 3000)
    assert ranked[0]['rho'] == a['rho']


def test_incomplete_or_repeated_seeds_cannot_select_parameters():
    a = configurations(tuning())[0]
    with pytest.raises(ValueError, match='Faltan semillas'):
        rank_configurations(records(a, [10, 10], (100, 100)), [a], [100, 101], 3000)


def test_review_rejects_altered_budget_and_cost():
    city_list = [City(str(i), str(i), str(i), 40, -3, 'synthetic://test', '2026-12-08', 'verificada', 'test') for i in range(3)]
    costs = [[0, 1, 2], [3, 0, 4], [5, 6, 0]]
    zero = [[0]*3 for _ in range(3)]
    problem = TSPProblem(city_list, zero, zero, costs, zero, 0)
    params = dict(n_ants=2, alpha=1.0, beta=2.0, rho=0.2, q=1.0, tau0=1.0)
    result = AntSystem().run(problem, seed=100, budget=4, **params)
    row = dict(contract_sha256='contract', parameters=params, seed=100,
        objective_evaluations=4, budget_requested=4, stop_reason=result.stop_reason,
        route_indices=list(result.best_route), breakdown=asdict(result.best_breakdown),
        best_cost_eur=result.best_cost_eur, convergence=[asdict(p) for p in result.history], runtime_seconds=1)
    review_run(row, problem, params, 100, 4, 'contract')
    row['objective_evaluations'] = 3
    with pytest.raises(ValueError, match='presupuesto'):
        review_run(row, problem, params, 100, 4, 'contract')
    row['objective_evaluations'] = 4
    row['best_cost_eur'] += 1
    with pytest.raises(ValueError, match='costo no reproduce'):
        review_run(row, problem, params, 100, 4, 'contract')


def test_selection_hash_rejects_changed_artifact(tmp_path):
    from experiments.freeze_tsp_aco_tuning import verify_selection
    artifact = tmp_path / 'selection.json'
    artifact.write_text('{}', encoding='utf-8')
    cfg = {'aco_tuning': {'selection_artifact': str(artifact), 'selection_artifact_sha256': 'not-the-hash'}}
    with pytest.raises(ValueError, match='selección ACO congelada cambió'):
        verify_selection(cfg)


def test_final_runner_checks_frozen_selection_before_any_run(monkeypatch):
    import sys
    from experiments import run_tsp_economic_aco, freeze_tsp_aco_tuning
    cfg = {'schema_version': 2, 'aco_tuning': {'selected_parameters': {'n_ants': 10}}}
    monkeypatch.setattr(run_tsp_economic_aco, 'load_protocol', lambda _: cfg)
    monkeypatch.setattr(sys, 'argv', ['aco', '--protocol', 'unused.yaml'])
    def reject(_):
        raise ValueError('evidencia modificada')
    monkeypatch.setattr(freeze_tsp_aco_tuning, 'verify_selection', reject)
    monkeypatch.setattr(run_tsp_economic_aco, 'run_repetitions', lambda **kw: pytest.fail('no ejecutar finales'))
    with pytest.raises(ValueError, match='evidencia modificada'):
        run_tsp_economic_aco.main()
