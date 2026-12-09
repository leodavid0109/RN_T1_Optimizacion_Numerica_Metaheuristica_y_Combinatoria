from copy import deepcopy
from dataclasses import asdict

import pytest

from experiments.run_tsp_final_comparison import tasks_for_protocol, validate_result
from src.tsp import AntSystem, City, TSPProblem


def test_tasks_cover_exactly_180_final_runs_without_tuning_seeds():
    cfg = dict(seeds=list(range(30)), hour_values=[1., 2., 4.], algorithms=['aco', 'ga'], baselines=['nn', 'nn_2opt'],
        objective_budget_each=20000, aco_tuning={'selected_parameters': {'n_ants': 30}}, ga={'population_size': 100})
    tasks = tasks_for_protocol(cfg)
    final = [t for t in tasks if t['role'] == 'final']
    assert len(final) == 180 and len({t['job_id'] for t in tasks}) == len(tasks) == 186
    for algorithm in cfg['algorithms']:
        for scenario in range(3):
            assert sorted(t['seed'] for t in final if t['algorithm'] == algorithm and t['scenario'] == scenario) == list(range(30))
    assert all(t['budget_requested'] == 20000 for t in final)


def test_result_audit_checks_budget_cities_and_closed_route():
    cities = [City(str(i), str(i), str(i), 40, -3, 'synthetic://test', '2026-12-09', 'verificada', 'test') for i in range(3)]
    zero = [[0]*3 for _ in range(3)]
    problem = TSPProblem(cities, zero, zero, [[0, 1, 2], [3, 0, 4], [5, 6, 0]], zero, 0)
    params = {'n_ants': 2}
    task = dict(job_id='test', role='final', algorithm='aco', scenario=0, seed=0, parameters=params,
                budget_requested=4, hour_value_eur_per_hour=0)
    result = AntSystem().run(problem, seed=0, budget=4, **params)
    route = [cities[i].city_id for i in result.best_route]
    row = {**task, 'contract_sha256': 'contract', 'objective_evaluations': 4, 'stop_reason': result.stop_reason,
        'route_indices': list(result.best_route), 'tour_city_ids': route, 'closed_tour_city_ids': route+route[:1],
        'best_cost_eur': result.best_cost_eur, 'breakdown': asdict(result.best_breakdown),
        'convergence': [asdict(p) for p in result.history], 'runtime_seconds': 1, 'runtime_cpu_seconds': 0.5}
    validate_result(row, task, problem, 'contract')
    bad = deepcopy(row)
    bad['objective_evaluations'] = 3
    with pytest.raises(ValueError, match='presupuesto'):
        validate_result(bad, task, problem, 'contract')
    bad = deepcopy(row)
    bad['closed_tour_city_ids'] = route
    with pytest.raises(ValueError, match='Identificadores'):
        validate_result(bad, task, problem, 'contract')


def test_holm_controls_three_comparisons_in_original_order():
    from experiments.compare_tsp_final_results import holm_adjust
    assert holm_adjust([.01, .04, .03]) == pytest.approx([.03, .06, .06])


def test_probability_direction_and_ties_are_not_reversed():
    from experiments.compare_tsp_final_results import compare_samples, probability_lower
    assert probability_lower([1, 2], [3, 4]) == 1
    assert probability_lower([3, 4], [1, 2]) == 0
    assert probability_lower([2, 2], [2, 2]) == .5
    assert probability_lower([2.0], [2.0+1e-12]) == .5
    assert probability_lower([2.0], [2.0+1e-6]) == 1
    assert compare_samples([2, 2], [2, 2])['p_two_sided'] == 1


def test_cycle_equivalence_allows_rotation_but_not_reversal():
    from experiments.compare_tsp_final_results import canonical_tour
    assert canonical_tour([2, 0, 1]) == canonical_tour([0, 1, 2])
    assert canonical_tour([0, 1, 2]) != canonical_tour([0, 2, 1])


def test_comparison_exports_all_runs_and_does_not_treat_baselines_as_replicates(tmp_path, monkeypatch):
    import csv
    from experiments import compare_tsp_final_results as module
    from src.tsp.etl.ptv_collection import atomic_json, load_json
    cities = [City(str(i), str(i), str(i), 40, -3, 'synthetic://test', '2026-12-09', 'verificada', 'test') for i in range(3)]
    zero = [[0]*3 for _ in range(3)]
    problems = {i:TSPProblem(cities, [[0, 1, 1], [1, 0, 1], [1, 1, 0]], zero,
        [[0, 1, 5], [5, 0, 1], [1, 5, 0]], zero, float(i+1)) for i in range(3)}
    for problem in problems.values():
        problem.scope = 'SYNTHETIC UNIT TEST; NOT SPAIN RESULTS'
    cfg = dict(protocol_id='synthetic', seeds=list(range(30)), hour_values=[1.,2.,3.],
        comparison_hour_multipliers=[.5,1.,2.], algorithms=['aco','ga'], objective_budget_each=20000,
        statistics={'alpha':.05}, dataset='synthetic', dataset_freeze_sha256='synthetic',
        aco_tuning={'selected_parameters':{'n_ants':30}},
        output_paths={'aco':str(tmp_path/'aco.json'),'ga_results':str(tmp_path/'ga')})
    rows = []
    for scenario, problem in problems.items():
        for algorithm in ('aco','ga','nn','nn_2opt'):
            baseline = algorithm.startswith('nn')
            for seed in ([0] if baseline else range(30)):
                route = (0,2,1) if algorithm=='ga' else (0,1,2)
                b = problem.evaluate_route(route)
                ids = [str(i) for i in route]
                rows.append(dict(job_id=f'{algorithm}-{scenario}-{seed}', role='baseline' if baseline else 'final',
                    algorithm=algorithm, scenario=scenario, seed=seed, hour_value_eur_per_hour=float(scenario+1),
                    best_cost_eur=b.total_cost_eur, route_indices=list(route), breakdown=asdict(b),
                    tour_city_ids=ids, closed_tour_city_ids=ids+ids[:1], runtime_seconds=2., runtime_cpu_seconds=1.,
                    objective_evaluations=47 if baseline else 20000, budget_requested=20000, stop_reason='synthetic'))
    root = tmp_path/'execution'
    root.mkdir()
    audit = dict(contract_sha256='synthetic', final_run_count=180, final_evaluations_total=3600000, run_sha256={})
    atomic_json(root/'audit.json', audit)
    monkeypatch.setattr(module,'audit_inputs',lambda *_:(cfg,problems,rows,audit))
    monkeypatch.setattr(module,'plots',lambda *_:None)
    result = module.compare(root,tmp_path/'protocol.yaml',root/'comparison')
    assert all(s['n']==30 for s in result['summaries'])
    assert len(result['baseline_results'])==6
    assert result['selected_algorithm_for_later_sensitivity']=='aco'
    assert len(load_json(tmp_path/'aco.json')['runs'])==90
    with (tmp_path/'ga'/'corridas.csv').open(newline='',encoding='utf-8') as stream:
        assert len(list(csv.DictReader(stream)))==96
    checked = module.verify_report(root,tmp_path/'protocol.yaml',root/'comparison')
    assert checked['statistics_reproduced'] and checked['new_optimizer_runs']==0
