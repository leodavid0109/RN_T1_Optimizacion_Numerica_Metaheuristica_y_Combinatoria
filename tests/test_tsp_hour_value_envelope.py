from copy import deepcopy
from fractions import Fraction as Q

import pytest

from experiments.analyze_tsp_hour_value_candidates import (
    feasible_intervals, lower_envelope, minimizers, pair_crossings, verify_math,
)


def line(name,fixed,hours):
    return {'candidate_id':name,'fixed':Q(str(fixed)),'hours':Q(str(hours))}


def test_three_regimes_and_nonoptimal_pair_crossing():
    lines=[line('A',0,10),line('B',20,5),line('C',100,1)]
    envelope=lower_envelope(lines)
    assert [(s['candidate_ids'],s['lower'],s['upper']) for s in envelope]==[
        (['A'],Q(0),Q(4)),(['B'],Q(4),Q(20)),(['C'],Q(20),None)]
    feasible=feasible_intervals(lines)
    verify_math(lines,envelope,feasible,Q(8),[Q(v) for v in range(30)])
    pairs=pair_crossings(lines,feasible,{Q(4),Q(20)})
    ac=next(p for p in pairs if p['candidate_a']=='A' and p['candidate_b']=='C')
    assert ac['crossing_exact_fraction']=='100/9'
    assert ac['status']=='CROSSING_ABOVE_ENVELOPE'


def test_reference_exact_tie_and_sides_change_winner():
    lines=[line('slow',0,3),line('fast',10,1)]
    envelope=lower_envelope(lines)
    assert minimizers(lines,Q(5))[0]==['fast','slow']
    assert minimizers(lines,Q(5)-Q(1,1000000000))[0]==['slow']
    assert minimizers(lines,Q(5)+Q(1,1000000000))[0]==['fast']
    verify_math(lines,envelope,feasible_intervals(lines),Q(5),[])


def test_equal_slopes_and_coincident_routes_are_preserved_as_ties():
    lines=[line('A',5,3),line('same_cost_other_tour',5,3),line('dominated',6,3)]
    envelope=lower_envelope(lines)
    assert envelope[0]['candidate_ids']==['A','same_cost_other_tour']
    assert feasible_intervals(lines)['dominated'] is None
    pairs=pair_crossings(lines,feasible_intervals(lines),set())
    assert sum(r['status']=='COINCIDENT_LINES' for r in pairs)==1
    assert sum(r['status']=='PARALLEL_DIFFERENT_COST' for r in pairs)==2
    verify_math(lines,envelope,feasible_intervals(lines),Q(8),[])


def test_point_only_winner_in_three_way_tie_is_not_lost():
    lines=[line('A',0,3),line('middle',1,2),line('C',2,1)]
    envelope=lower_envelope(lines)
    feasible=feasible_intervals(lines)
    assert [s['candidate_ids'] for s in envelope]==[['A'],['C']]
    assert feasible['middle']==(Q(1),Q(1))
    boundaries,_=verify_math(lines,envelope,feasible,Q(1),[])
    assert next(b for b in boundaries if b['value']==1)['winners']==['A','C','middle']


def test_zero_boundary_tie_and_negative_crossings_do_not_create_positive_regime():
    lines=[line('slow',0,10),line('fast',0,5),line('worse',1,6)]
    envelope=lower_envelope(lines)
    assert len(envelope)==1 and envelope[0]['candidate_ids']==['fast']
    assert feasible_intervals(lines)['slow']==(Q(0),Q(0))
    assert feasible_intervals(lines)['worse'] is None
    assert minimizers(lines,Q(0))[0]==['fast','slow']
    verify_math(lines,envelope,feasible_intervals(lines),Q(2),[])


def test_very_narrow_interval_is_found_without_grid_search():
    epsilon=Q(1,10**12)
    lines=[line('A',0,3),line('B',1,2),line('C',Q(2)+epsilon,1)]
    envelope=lower_envelope(lines)
    assert envelope[1]['candidate_ids']==['B']
    assert envelope[1]['upper']-envelope[1]['lower']==epsilon
    verify_math(lines,envelope,feasible_intervals(lines),Q(8),[])


def test_crossing_at_same_hour_but_above_optimum_is_not_an_active_switch():
    lines=[line('A',0,10),line('B',20,5),line('high_A',100,10),line('high_B',120,5)]
    pairs=pair_crossings(lines,feasible_intervals(lines),{Q(4)})
    above=next(p for p in pairs if p['candidate_a']=='high_A' and p['candidate_b']=='high_B')
    assert above['crossing_exact_fraction']=='4'
    assert above['status']=='CROSSING_ABOVE_ENVELOPE'
    assert not above['pair_is_optimal_at_crossing']


def test_algorithms_do_not_mutate_original_coefficients_and_agree_on_many_lines():
    lines=[line(str(i),i*i+1,100-i) for i in range(25)]
    before=deepcopy(lines)
    hull=lower_envelope(lines)
    feasible=feasible_intervals(lines)
    _,count=verify_math(lines,hull,feasible,Q(8),[Q(i,10) for i in range(1000)])
    assert lines==before
    assert count>=1000


def test_integer_seconds_prevent_spurious_switch_between_equal_durations():
    time_a=(Q(1)+Q(2)+Q(3))/3600
    time_b=Q(6)/3600
    lines=[line('A',Q(1,10)+Q(2,10),time_a),line('B',Q(3,10),time_b)]
    hull=lower_envelope(lines)
    assert len(hull)==1 and hull[0]['candidate_ids']==['A','B']
    verify_math(lines,hull,feasible_intervals(lines),Q(8),[])


def test_independent_verifier_rejects_a_wrong_boundary():
    lines=[line('A',0,3),line('B',10,1)]
    hull=lower_envelope(lines)
    hull[0]['upper']=Q(4)
    with pytest.raises(ValueError,match='difieren'):
        verify_math(lines,hull,feasible_intervals(lines),Q(8),[])
