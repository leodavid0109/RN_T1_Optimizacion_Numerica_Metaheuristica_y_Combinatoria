"""Controles de fidelidad de las rutas intermedias, sin datos ni API de PTV."""
from dataclasses import asdict

import numpy as np
import pytest

from experiments.animate_tsp_ptv_final import (
    at_evaluation, contract_path, cumulative_distance, partial_path, replay_run, validate_trace,
)
from src.tsp import NearestNeighbor
from src.tsp.cities import City
from src.tsp.problem import TSPProblem


def small_problem():
    cities = [City(city_id=str(i), name=str(i), province=str(i), latitude=40+i*.1,
                   longitude=-4+i*.1, source_url='synthetic', consulted_on='2026-12-11',
                   coordinate_status='verificada', representative_point_definition='synthetic')
              for i in range(5)]
    distance = np.array([[0, 3, 2, 6, 5], [7, 0, 4, 2, 8], [2, 5, 0, 3, 4],
                         [8, 2, 7, 0, 1], [4, 3, 1, 5, 0]], dtype=float)
    return TSPProblem(cities, distance, distance/80, np.zeros((5, 5)), distance*.1, 8)


def expected_run(problem):
    result = NearestNeighbor().run(problem, seed=0, budget=100)
    return {'algorithm':'nn', 'seed':0, 'budget_requested':100, 'parameters':{},
            'route_indices':list(result.best_route), 'objective_evaluations':result.objective_evaluations,
            'stop_reason':result.stop_reason, 'convergence':[asdict(p) for p in result.history]}


def test_no_frame_can_show_a_future_improvement():
    trace = [{'evaluations':2, 'route_indices':[0, 1]}, {'evaluations':9, 'route_indices':[1, 0]}]
    assert at_evaluation(trace, 1) is None
    assert at_evaluation(trace, 2) is trace[0]
    assert at_evaluation(trace, 8) is trace[0]
    assert at_evaluation(trace, 9) is trace[1]
    assert at_evaluation(trace, 20000) is trace[1]


def test_windows_contract_paths_are_readable_on_other_platforms():
    assert contract_path('src\\tsp\\aco.py').as_posix() == 'src/tsp/aco.py'
    assert contract_path('src/tsp/aco.py').as_posix() == 'src/tsp/aco.py'


def test_replay_recovers_routes_with_the_original_cost_history():
    problem = small_problem()
    expected = expected_run(problem)
    trace = replay_run(expected, problem)
    assert len(trace) == len(expected['convergence'])
    assert trace[-1]['route_indices'] == expected['route_indices']
    assert all(len(set(p['route_indices'])) == 5 for p in trace)


@pytest.mark.parametrize('field,value', [('evaluations', 999), ('best_cost_eur', -1)])
def test_different_saved_history_is_rejected(field, value):
    problem = small_problem(); expected = expected_run(problem)
    trace = replay_run(expected, problem)
    expected['convergence'][0][field] = value
    with pytest.raises(ValueError, match='historial reproducido'):
        validate_trace(trace, expected, problem)


def test_equal_cost_with_an_invalid_intermediate_route_is_rejected():
    problem = small_problem(); expected = expected_run(problem)
    trace = replay_run(expected, problem)
    trace[0]['route_indices'] = [0]*5
    with pytest.raises(ValueError):
        validate_trace(trace, expected, problem)


def test_traveler_stays_on_the_recorded_geometry_and_reaches_the_endpoint():
    xy = np.array([[-4., 40.], [-3.9, 40.], [-3.8, 40.]])
    distance = cumulative_distance(xy)
    part, point = partial_path(xy, distance, distance[-1]/4)
    assert point[0] == pytest.approx(-3.95)
    assert point[1] == pytest.approx(40)
    assert np.array_equal(part[-1], point)
    part, point = partial_path(xy, distance, distance[-1]+1)
    assert np.array_equal(part, xy) and np.array_equal(point, xy[-1])
