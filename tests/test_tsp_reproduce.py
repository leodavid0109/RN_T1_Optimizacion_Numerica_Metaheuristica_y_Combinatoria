from copy import deepcopy
from pathlib import Path

import pytest

from experiments import tsp_reproduce as run
from src.config import load_config


def configuration(tmp_path):
    cfg=load_config('configs/tsp_reproduce_demo.yaml')
    cfg.update(hour_values=[0,8],seeds=[0],budget=30,output=str(tmp_path/'run'))
    cfg['ga']['population_size']=10
    return cfg


def fake_view(row,problem,geometries,provenance,target,settings):
    target.mkdir(parents=True)
    picture=target/'route.png';picture.write_bytes(b'fixture-image')
    run.save(target/'view.json',{'closed_tour_names':row['closed_tour_city_ids'],
                               'figure_sha256':{'route.png':run.file_hash(picture)}})


def test_same_configuration_reproduces_routes_costs_and_convergence(tmp_path,monkeypatch):
    monkeypatch.setattr(run,'render_record',fake_view)
    cfg=configuration(tmp_path)
    first=run.execute(cfg)
    records=[run.read(p) for p in sorted((Path(cfg['output'])/'runs').glob('*.json'))]
    cfg['output']=str(tmp_path/'other')
    second=run.execute(cfg)
    other=[run.read(p) for p in sorted((Path(cfg['output'])/'runs').glob('*.json'))]
    assert first['jobs']==second['jobs']==4
    for a,b in zip(records,other):
        for key in ('job','route_indices','best_cost_eur','breakdown','evaluations','convergence'):
            assert a[key]==b[key]


def test_resume_never_repeats_a_saved_search_or_changes_its_bytes(tmp_path,monkeypatch):
    monkeypatch.setattr(run,'render_record',fake_view)
    cfg=configuration(tmp_path);run.execute(cfg)
    before={p.name:p.read_bytes() for p in (Path(cfg['output'])/'runs').glob('*.json')}
    def forbidden(*a,**k):raise AssertionError('La búsqueda no debe repetirse')
    monkeypatch.setattr(run.AntSystem,'run',forbidden);monkeypatch.setattr(run.GeneticAlgorithm,'run',forbidden)
    summary=run.execute(cfg,resume=True)
    assert summary['searches_this_invocation']==summary['rendered_views']==0
    assert summary['reused_searches']==4
    assert before=={p.name:p.read_bytes() for p in (Path(cfg['output'])/'runs').glob('*.json')}


def test_render_only_can_create_new_views_without_repeating_searches(tmp_path,monkeypatch):
    monkeypatch.setattr(run,'render_record',fake_view)
    cfg=configuration(tmp_path);run.execute(cfg)
    root=Path(cfg['output']);old={str(p):p.read_bytes() for p in (root/'views').rglob('*') if p.is_file()}
    cfg['render']['frames']+=1
    monkeypatch.setattr(run.AntSystem,'run',lambda *a,**k:pytest.fail('ACO repetido'))
    monkeypatch.setattr(run.GeneticAlgorithm,'run',lambda *a,**k:pytest.fail('GA repetido'))
    summary=run.execute(cfg,render_only=True)
    assert summary['searches_this_invocation']==0 and summary['rendered_views']==4
    assert all(Path(name).read_bytes()==data for name,data in old.items())


def test_parameter_or_hour_changes_require_a_new_experiment(tmp_path,monkeypatch):
    monkeypatch.setattr(run,'render_record',fake_view)
    cfg=configuration(tmp_path);run.execute(cfg)
    cfg['aco']['beta']=3
    with pytest.raises(ValueError,match='mismo contrato'):run.execute(cfg,resume=True)
    cfg['aco']['beta']=2;cfg['hour_values']=[1]
    with pytest.raises(ValueError,match='mismo contrato'):run.execute(cfg,resume=True)


def test_tampered_run_is_rejected_before_reusing_it(tmp_path,monkeypatch):
    monkeypatch.setattr(run,'render_record',fake_view)
    cfg=configuration(tmp_path);run.execute(cfg)
    path=next((Path(cfg['output'])/'runs').glob('*.json'))
    row=run.read(path);row['best_cost_eur']+=1;run.save(path,row)
    with pytest.raises(ValueError,match='modificada'):run.execute(cfg,resume=True)


def test_hour_component_changes_linearly_on_a_fixed_tour(tmp_path):
    cfg=configuration(tmp_path);factory,_,_=run.load_data(cfg)
    problem=factory(0);tour=tuple(range(problem.size))
    zero=problem.evaluate_route(tour,0);eight=problem.evaluate_route(tour,8)
    assert eight.total_cost_eur-zero.total_cost_eur==pytest.approx(8*zero.total_time_hours)
    assert eight.fuel_cost_eur==zero.fuel_cost_eur and eight.toll_cost_eur==zero.toll_cost_eur


@pytest.mark.parametrize('change',[{'seeds':[0,0]},{'hour_values':[0,0]},{'hour_values':[-1]},
                                  {'algorithms':['aco','aco']},{'budget':True}])
def test_invalid_or_duplicate_jobs_are_rejected(tmp_path,change):
    cfg=configuration(tmp_path);cfg.update(change)
    with pytest.raises(ValueError):run.validate_config(cfg)


def test_missing_ptv_data_never_falls_back_to_synthetic_or_downloads(tmp_path):
    cfg=configuration(tmp_path);cfg['dataset']={'kind':'ptv_local','path':str(tmp_path/'missing')}
    with pytest.raises(ValueError,match='No se descarga'):run.load_data(cfg)


def test_a_missing_geometry_is_not_replaced_with_a_straight_connection():
    with pytest.raises(ValueError,match='Faltan geometrías'):
        run.route_geometries([('a','b')],{}, {'kind':'synthetic'})


def test_synthetic_fixture_must_not_be_labeled_as_ptv(tmp_path):
    cfg=configuration(tmp_path);cfg['tariff_reference']='configs/tsp_ptv_tariff_reference_2025.yaml'
    with pytest.raises(ValueError,match='sintético'):run.validate_config(cfg)
