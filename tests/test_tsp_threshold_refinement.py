from fractions import Fraction as Q

import pytest

from experiments.run_tsp_threshold_refinement import neighborhood_plan


def fixture():
    cfg={'seeds':list(range(30)),'aco_tuning':{'selected_parameters':{'n_ants':30,'alpha':1.,'beta':2.,'rho':.2,'q':1.,'tau0':1.}},
        'sensitivity':{'seeds':list(range(30)),'refinement_step_reference_multiplier':.01,'objective_budget_each':20000}}
    study={'reference_eur_per_hour':{'exact_fraction':'8'},'transitions':[
        {'at_eur_per_hour':{'exact_fraction':'1'}},{'at_eur_per_hour':{'exact_fraction':'17'}}]}
    return cfg,study


def test_plan_uses_exact_protocol_step_and_both_sides_without_rounding():
    cfg,study=fixture()
    p=neighborhood_plan(cfg,study)
    assert p['step_exact_fraction']=='2/25'
    assert [Q(c['value_exact_fraction']) for c in p['cases']]==[Q(23,25),Q(27,25),Q(423,25),Q(427,25)]
    assert [c['side'] for c in p['cases']]==['below','above','below','above']


def test_plan_has_120_unique_jobs_with_complete_seeds_and_fixed_parameters():
    cfg,study=fixture()
    p=neighborhood_plan(cfg,study)
    assert p['planned_runs']==120 and p['planned_search_evaluations']==2400000
    assert len({t['job_id'] for t in p['tasks']})==120
    for case in p['cases']:
        rows=[t for t in p['tasks'] if t['scenario']==case['scenario']]
        assert sorted(t['seed'] for t in rows)==list(range(30))
        assert all(t['budget_requested']==20000 and t['parameters']==cfg['aco_tuning']['selected_parameters'] for t in rows)


def test_negative_probe_is_clipped_at_zero():
    cfg,study=fixture()
    study['transitions'][0]['at_eur_per_hour']['exact_fraction']='1/100'
    cases=neighborhood_plan(cfg,study)['cases']
    assert cases[0]['value_exact_fraction']=='0' and cases[0]['clipped_at_zero']


def test_duplicate_probe_values_cannot_repeat_seed_queries():
    cfg,study=fixture()
    study['transitions'][1]['at_eur_per_hour']['exact_fraction']='1'
    with pytest.raises(ValueError,match='repite un valor'):
        neighborhood_plan(cfg,study)


def test_different_seed_set_is_rejected():
    cfg,study=fixture()
    cfg['sensitivity']['seeds']=[100,101]
    with pytest.raises(ValueError,match='semillas'):
        neighborhood_plan(cfg,study)


def test_candidate_union_preserves_old_data_and_deduplicates_only_rotations():
    from copy import deepcopy
    from src.tsp import City,TSPProblem
    from experiments.review_tsp_threshold_refinement import augment_candidates
    cities=[City(str(i),str(i),str(i),40,-3,'synthetic://test','2026-12-09','verificada','test') for i in range(3)]
    zero=[[0]*3 for _ in range(3)]
    p=TSPProblem(cities,zero,zero,[[0,1,2],[3,0,4],[5,6,0]],zero,0)
    old,_=augment_candidates([],[{'job_id':'base','route_indices':[0,1,2]}],p)
    snapshot=deepcopy(old)
    expanded,new_ids=augment_candidates(old,[{'job_id':'rotation','route_indices':[1,2,0]},
        {'job_id':'reverse','route_indices':[0,2,1]}],p)
    assert old==snapshot
    assert len(expanded)==2 and len(new_ids)==1
    assert len(next(c for c in expanded if c['candidate_id']==old[0]['candidate_id'])['found_in'])==2


def test_duplicate_new_job_is_rejected_even_with_different_routes():
    from src.tsp import City,TSPProblem
    from experiments.review_tsp_threshold_refinement import augment_candidates
    cities=[City(str(i),str(i),str(i),40,-3,'synthetic://test','2026-12-09','verificada','test') for i in range(3)]
    zero=[[0]*3 for _ in range(3)]
    p=TSPProblem(cities,zero,zero,[[0,1,2],[3,0,4],[5,6,0]],zero,0)
    with pytest.raises(ValueError,match='dos veces'):
        augment_candidates([],[{'job_id':'same','route_indices':[0,1,2]},
            {'job_id':'same','route_indices':[0,2,1]}],p)


def test_new_route_can_remove_old_threshold_without_moving_old_pair_crossing():
    from experiments.analyze_tsp_hour_value_candidates import lower_envelope
    from experiments.review_tsp_threshold_refinement import compare_envelopes
    old=[{'candidate_id':'A','fixed':Q(0),'hours':Q(10)}, {'candidate_id':'B','fixed':Q(20),'hours':Q(5)}]
    new=old+[{'candidate_id':'C','fixed':Q(5),'hours':Q(7)}]
    plan={'cases':[{'old_threshold_index':0,'value_exact_fraction':'39/10'},
                   {'old_threshold_index':0,'value_exact_fraction':'41/10'}]}
    result=compare_envelopes(old,new,lower_envelope(old),lower_envelope(new),Q(8),Q(20),plan)
    assert not result['optimal_cost_function_unchanged']
    assert not result['old_threshold_checks'][0]['old_tie_still_optimal']
    assert result['old_threshold_checks'][0]['old_threshold_eur_per_hour']['exact_fraction']=='4'
    assert result['old_threshold_checks'][0]['improvement_at_old_threshold_eur']['value']==7
    assert result['reference']['improvement_eur']['value']==0
    assert result['maximum_improvement_in_protocol_range']['improvement_eur']['value']==7


def test_new_equal_cost_tour_changes_tie_set_but_not_cost_function():
    from experiments.analyze_tsp_hour_value_candidates import lower_envelope
    from experiments.review_tsp_threshold_refinement import compare_envelopes
    old=[{'candidate_id':'A','fixed':Q(3),'hours':Q(2)}]
    new=old+[{'candidate_id':'B','fixed':Q(3),'hours':Q(2)}]
    result=compare_envelopes(old,new,lower_envelope(old),lower_envelope(new),Q(8),Q(20),{'cases':[]})
    assert result['optimal_cost_function_unchanged']
    assert not result['optimal_route_sets_unchanged']
    assert result['reference']['improvement_eur']['value']==0


def test_old_coefficients_cannot_be_changed_to_claim_improvement():
    from experiments.analyze_tsp_hour_value_candidates import lower_envelope
    from experiments.review_tsp_threshold_refinement import compare_envelopes
    old=[{'candidate_id':'A','fixed':Q(3),'hours':Q(2)}]
    wrong=[{'candidate_id':'A','fixed':Q(2),'hours':Q(2)}]
    with pytest.raises(ValueError,match='coeficientes'):
        compare_envelopes(old,wrong,lower_envelope(old),lower_envelope(wrong),Q(8),Q(20),{'cases':[]})


def test_stability_report_preserves_an_unchanged_envelope_and_exports_evidence(tmp_path,monkeypatch):
    from src.tsp import City,TSPProblem
    from src.tsp.etl.ptv_collection import atomic_json
    from experiments import review_tsp_threshold_refinement as module
    from experiments.analyze_tsp_hour_value_candidates import lower_envelope
    cities=[City(str(i),str(i),str(i),40,-3,'synthetic://test','2026-12-09','verificada','unit test') for i in range(3)]
    zero=[[0]*3 for _ in range(3)]
    problem=TSPProblem(cities,zero,zero,[[0,1,2],[3,0,4],[5,6,0]],zero,0)
    old,_=module.augment_candidates([],[{'job_id':'base-A','route_indices':[0,1,2]},
        {'job_id':'base-B','route_indices':[0,2,1]}],problem)
    def reconstruct(_,saved):
        return [{**r,'fixed':Q(str(r['fixed_cost_eur'])),'hours':Q(str(r['duration_hours']))} for r in saved],[]
    lines,_=reconstruct(None,old)
    old_env=lower_envelope(lines)
    cfg,study=fixture()
    plan=neighborhood_plan(cfg,study)
    cfg['dataset']='synthetic';cfg['primary_hour_value_eur_per_hour']=8.
    cfg['sensitivity']['coarse_step_reference_multiplier']=.1
    old_root=tmp_path/'old-study';old_root.mkdir()
    atomic_json(old_root/'candidate_routes_source.json',{'candidates':old})
    atomic_json(old_root/'envelope.json',{'reference_eur_per_hour':{'exact_fraction':'8'},
        'protocol_range_eur_per_hour':{'upper':{'exact_fraction':'64'}},
        'intervals':module.serialize_intervals(old_env,Q(8),{r['candidate_id'] for r in old})})
    root=tmp_path/'execution';root.mkdir()
    records=[{**t,'route_indices':[0,1,2],'best_cost_eur':9.,'runtime_seconds':1.,'runtime_cpu_seconds':1.}
             for t in plan['tasks']]
    contract={'old_study':str(old_root),'plan':plan}
    audit={'run_sha256':{},'contract_sha256':'synthetic'}
    monkeypatch.setattr(module,'audit_execution',lambda *_:(cfg,contract,audit,records))
    monkeypatch.setattr(module,'load_economic_problem',lambda *_:problem)
    monkeypatch.setattr(module,'reconstruct_candidates',reconstruct)
    monkeypatch.setattr(module,'plots',lambda *_:None)
    junit=tmp_path/'tests.xml'
    junit.write_text('<testsuite><testcase name="synthetic" classname="unit"/></testsuite>',encoding='utf-8')
    output=root/'stability'
    result=module.analyze(root,tmp_path/'protocol.yaml',output,junit)
    assert result['stability']['optimal_cost_function_unchanged']
    assert result['new_unique_routes']==0
    assert result['expanded_candidate_count']==2
    assert all(r['n']==30 for r in result['probe_summaries'])
    assert (output/'review_freeze.json').is_file()
    assert module.verify_review(root,tmp_path/'protocol.yaml',output)['new_optimizer_runs']==0


def test_new_point_only_tie_is_detected_even_when_positive_intervals_do_not_change():
    from experiments.analyze_tsp_hour_value_candidates import lower_envelope
    from experiments.review_tsp_threshold_refinement import compare_envelopes
    old=[{'candidate_id':'A','fixed':Q(0),'hours':Q(3)}, {'candidate_id':'C','fixed':Q(2),'hours':Q(1)}]
    new=old+[{'candidate_id':'middle','fixed':Q(1),'hours':Q(2)}]
    plan={'cases':[{'old_threshold_index':0,'value_exact_fraction':'9/10'},
                   {'old_threshold_index':0,'value_exact_fraction':'11/10'}]}
    result=compare_envelopes(old,new,lower_envelope(old),lower_envelope(new),Q(8),Q(20),plan)
    assert result['optimal_cost_function_unchanged']
    assert not result['optimal_route_sets_unchanged']
    assert result['old_threshold_checks'][0]['old_tie_still_optimal']
