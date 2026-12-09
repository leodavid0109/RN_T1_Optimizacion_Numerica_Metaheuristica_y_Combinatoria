"""Amplía el conjunto de candidatas y contrasta estabilidad de los umbrales."""
from __future__ import annotations

import argparse
from copy import deepcopy
from fractions import Fraction as Q
from html import escape
import json
import math
from pathlib import Path
import shutil
from statistics import mean, median, stdev

import numpy as np

from experiments.analyze_tsp_hour_value_candidates import (
    feasible_intervals, lower_envelope, minimizers, number, pair_crossings,
    reconstruct_candidates, test_evidence, verify_math, verify_study,
)
from experiments.compare_tsp_final_results import canonical_tour
from experiments.freeze_tsp_aco_tuning import verify_selection
from experiments.run_tsp_final_comparison import validate_result
from experiments.run_tsp_threshold_refinement import DEFAULT_OUTPUT, neighborhood_plan
from src.tsp.economic_dataset import load_economic_problem
from src.tsp.etl.ptv_collection import atomic_json, digest, load_json
from src.tsp.protocol import load_protocol
from src.tsp.ptv_economic_bundle import file_hash, verify_freeze, write_rows

DEFAULT_TESTS=Path('results/tsp_ptv_correcciones/threshold_refinement_tests_r1.xml')


def augment_candidates(old,records,problem):
    pool={c['candidate_id']:deepcopy(c) for c in old}
    if len(pool)!=len(old):
        raise ValueError('Candidatas originales duplicadas')
    original=set(pool)
    seen_jobs=set()
    for row in records:
        if row['job_id'] in seen_jobs:
            raise ValueError('Una corrida nueva se incorporó dos veces')
        seen_jobs.add(row['job_id'])
        route=canonical_tour(problem.validate_route(row['route_indices']))
        cid=digest(route)
        if cid not in pool:
            b=problem.evaluate_route(route,hour_value_eur_per_hour=0)
            pool[cid]={'candidate_id':cid,'route_indices':list(route),
                'tour_city_ids':[problem.cities[i].city_id for i in route],
                'fixed_cost_eur':b.fuel_cost_eur+b.toll_cost_eur,'fuel_eur':b.fuel_cost_eur,
                'toll_eur':b.toll_cost_eur,'duration_hours':b.total_time_hours,'distance_km':b.total_distance_km,
                'found_in':[]}
        provenance='threshold_refinement_r1:'+row['job_id']
        if provenance in pool[cid]['found_in']:
            raise ValueError('Una corrida nueva se incorporó dos veces')
        pool[cid]['found_in'].append(provenance)
    return list(pool.values()),sorted(set(pool)-original)


def envelope_signature(envelope,*,with_ids):
    return [(s['lower'],s['upper'],s['fixed'],s['hours'],tuple(s['candidate_ids']) if with_ids else ()) for s in envelope]


def compare_envelopes(old_lines,new_lines,old_envelope,new_envelope,reference,high,plan):
    old_ids={r['candidate_id'] for r in old_lines}
    if not old_ids.issubset(r['candidate_id'] for r in new_lines):
        raise ValueError('El conjunto ampliado perdió candidatas anteriores')
    old_by={r['candidate_id']:r for r in old_lines}
    for row in new_lines:
        if row['candidate_id'] in old_by and any(row[k]!=old_by[row['candidate_id']][k] for k in ('fixed','hours')):
            raise ValueError('Los coeficientes de una candidata anterior cambiaron')
    points={Q(0),high,reference}
    points.update(s['lower'] for s in old_envelope+new_envelope if s['lower']<=high)
    ordered=sorted(points)
    samples=set(points)|{(a+b)/2 for a,b in zip(ordered,ordered[1:])}
    gains=[]
    for v in sorted(samples):
        before_ids,before=minimizers(old_lines,v)
        after_ids,after=minimizers(new_lines,v)
        if after>before:
            raise ValueError('Ampliar el conjunto empeoró su mínimo')
        gains.append({'hour_eur_per_hour':number(v),'old_best_eur':number(before),'expanded_best_eur':number(after),
            'improvement_eur':number(before-after),'old_ids':before_ids,'expanded_ids':after_ids})
    # La diferencia de dos envolventes es lineal entre sus quiebres: su máximo
    # en el rango cerrado está en alguno de esos extremos.
    maximum=max(gains,key=lambda g:Q(g['improvement_eur']['exact_fraction']))
    old_ref_ids,old_ref=minimizers(old_lines,reference)
    new_ref_ids,new_ref=minimizers(new_lines,reference)
    thresholds=[]
    for i,(left,right) in enumerate(zip(old_envelope,old_envelope[1:])):
        v=right['lower']
        winners,cost=minimizers(new_lines,v)
        old_winners,old_cost=minimizers(old_lines,v)
        probes=[c for c in plan['cases'] if c['old_threshold_index']==i]
        low=min(Q(c['value_exact_fraction']) for c in probes)
        top=max(Q(c['value_exact_fraction']) for c in probes)
        thresholds.append({'old_threshold_eur_per_hour':number(v),'old_optimal_ids':old_winners,
            'expanded_winners_at_old_threshold':winners,'old_tie_still_optimal':set(old_winners).issubset(winners),
            'improvement_at_old_threshold_eur':number(old_cost-cost),
            'old_probe_bracket':{'lower':number(low),'upper':number(top)},
            'expanded_switches_in_old_bracket':[number(s['lower']) for s in new_envelope[1:] if low<=s['lower']<=top]})
    all_boundaries={Q(0),*(s['lower'] for s in old_envelope+new_envelope)}
    boundary_winners_unchanged=all(minimizers(old_lines,v)[0]==minimizers(new_lines,v)[0] for v in all_boundaries)
    return {'optimal_cost_function_unchanged':envelope_signature(old_envelope,with_ids=False)==envelope_signature(new_envelope,with_ids=False),
        'optimal_route_sets_unchanged':boundary_winners_unchanged and envelope_signature(old_envelope,with_ids=True)==envelope_signature(new_envelope,with_ids=True),
        'reference':{'old_ids':old_ref_ids,'expanded_ids':new_ref_ids,'old_cost_eur':number(old_ref),
                     'expanded_cost_eur':number(new_ref),'improvement_eur':number(old_ref-new_ref),
                     'winner_set_unchanged':old_ref_ids==new_ref_ids},
        'old_threshold_checks':thresholds,'old_vs_expanded_checks':gains,
        'nonworsening_checked_at_all_combined_breakpoints_and_interiors':True,
        'nonworsening_numeric_check_range':{'lower':number(Q(0)),'upper':number(high)},
        'maximum_improvement_in_protocol_range':maximum}


def audit_execution(root,protocol_path):
    if (root/'run.lock').exists():
        raise ValueError('Las nuevas corridas siguen activas')
    contract,audit=load_json(root/'contract.json'),load_json(root/'audit.json')
    cfg=load_protocol(protocol_path)
    if cfg!=contract['effective_protocol'] or audit['contract_sha256']!=digest(contract) or audit['status']!='THRESHOLD_RUNS_COMPLETE_VERIFIED':
        raise ValueError('El contrato o la auditoría de refinamiento no coincide')
    verify_selection(cfg)
    verify_study(Path(contract['old_final']),protocol_path,Path(contract['old_study']))
    expected_plan=neighborhood_plan(cfg,load_json(Path(contract['old_study'])/'envelope.json'))
    if expected_plan!=contract['plan']:
        raise ValueError('El plan de cuatro valores cambió')
    for name,expected in {**contract['sources_sha256'],**contract['code_sha256']}.items():
        if file_hash(name)!=expected:
            raise ValueError('Fuente o código modificado: '+name)
    problems={c['scenario']:load_economic_problem(cfg['dataset'],c['hour_value_eur_per_hour']) for c in expected_plan['cases']}
    records=[]
    for task in expected_plan['tasks']:
        path=root/'runs'/(task['job_id']+'.json')
        if file_hash(path)!=audit['run_sha256'][task['job_id']]:
            raise ValueError('Corrida modificada después de su auditoría')
        row=load_json(path)
        validate_result(row,task,problems[task['scenario']],digest(contract))
        records.append(row)
    if len(records)!=120 or sum(r['objective_evaluations'] for r in records)!=2400000:
        raise ValueError('Conteo de corridas o presupuesto incorrecto')
    if {p.stem for p in (root/'runs').glob('*.json')}!={r['job_id'] for r in records}:
        raise ValueError('Corridas duplicadas o ajenas al plan')
    for case in expected_plan['cases']:
        if sorted(r['seed'] for r in records if r['scenario']==case['scenario'])!=list(range(30)):
            raise ValueError('Faltan semillas o hay repeticiones')
    verify_freeze(Path(cfg['dataset']))
    return cfg,contract,audit,records


def serialize_intervals(envelope,reference,old_ids):
    return [{'label':f'E{i}','candidate_ids':s['candidate_ids'],
        'lower_eur_per_hour':number(s['lower']),'upper_eur_per_hour':number(s['upper']),
        'lower_reference_multiple':number(s['lower']/reference),
        'upper_reference_multiple':number(None if s['upper'] is None else s['upper']/reference),
        'fixed_cost_eur':number(s['fixed']),'duration_hours':number(s['hours']),
        'includes_new_candidate':any(cid not in old_ids for cid in s['candidate_ids'])}
        for i,s in enumerate(envelope,1)]


def analyze(root,protocol_path,output,tests_report):
    if output.exists():
        raise ValueError('La revisión ya existe; conservarla o elegir otro destino')
    cfg,contract,audit,records=audit_execution(root,protocol_path)
    old_study=Path(contract['old_study'])
    old_report=load_json(old_study/'envelope.json')
    original=load_json(old_study/'candidate_routes_source.json')['candidates']
    problem=load_economic_problem(cfg['dataset'],cfg['primary_hour_value_eur_per_hour'])
    expanded,new_ids=augment_candidates(original,records,problem)
    old_lines,_=reconstruct_candidates(cfg,original)
    new_lines,coefficient_audit=reconstruct_candidates(cfg,expanded)
    old_envelope=lower_envelope(old_lines)
    new_envelope=lower_envelope(new_lines)
    feasible=feasible_intervals(new_lines)
    reference=Q(old_report['reference_eur_per_hour']['exact_fraction'])
    high=Q(old_report['protocol_range_eur_per_hour']['upper']['exact_fraction'])
    step=reference*Q(str(cfg['sensitivity']['coarse_step_reference_multiplier']))
    grid=[i*step for i in range(int(high/step)+1)]
    probes=[Q(c['value_exact_fraction']) for c in contract['plan']['cases']]
    boundaries,probe_count=verify_math(new_lines,new_envelope,feasible,reference,grid+probes)
    comparison=compare_envelopes(old_lines,new_lines,old_envelope,new_envelope,reference,high,contract['plan'])
    summaries=[]
    for case in contract['plan']['cases']:
        v=Q(case['value_exact_fraction'])
        group=[r for r in records if r['scenario']==case['scenario']]
        costs=[r['best_cost_eur'] for r in group]
        old_winners,old_cost=minimizers(old_lines,v)
        best_winners,best_cost=minimizers(new_lines,v)
        summaries.append({'case':case['label'],'hour_eur_per_hour':float(v),'n':len(group),'evaluations_each':20000,
            'median_search_cost_eur':median(costs),'mean_search_cost_eur':mean(costs),
            'sample_std_eur':stdev(costs),'min_search_cost_eur':min(costs),'max_search_cost_eur':max(costs),
            'old_pool_min_eur':float(old_cost),'expanded_pool_min_eur':float(best_cost),
            'improvement_in_best_known_eur':float(old_cost-best_cost),
            'runs_better_than_old_pool_at_native_probe':sum(c<float(old_cost)-1e-8 for c in costs),
            'median_cpu_seconds':median(r['runtime_cpu_seconds'] for r in group),
            'median_elapsed_seconds_parallel':median(r['runtime_seconds'] for r in group)})
    pairs=pair_crossings(new_lines,feasible,{s['lower'] for s in new_envelope[1:]})
    original_ids={c['candidate_id'] for c in original}
    active_ids={cid for cid,domain in feasible.items() if domain is not None}
    boundary_json=[{**{k:number(b[k]) for k in ('value','cost','left_probe','right_probe')},
                   **{k:b[k] for k in ('winners','left_winners','right_winners')}} for b in boundaries]
    result={'schema_version':1,'status':'THRESHOLD_REFINEMENT_ANALYZED','search_runs':120,
        'search_evaluations':2400000,'old_candidate_count':len(original),'expanded_candidate_count':len(expanded),
        'new_unique_routes':len(new_ids),'new_candidate_ids':new_ids,
        'new_candidates_on_envelope':sorted(active_ids-original_ids),
        'reference_eur_per_hour':number(reference),'protocol_high_eur_per_hour':number(high),
        'probe_summaries':summaries,'old_intervals':old_report['intervals'],
        'expanded_intervals':serialize_intervals(new_envelope,reference,original_ids),
        'boundary_ties':boundary_json,'stability':comparison,
        'pair_crossings_reviewed':len(pairs),'exact_probe_values_verified':probe_count,
        'unit_tests':test_evidence(tests_report),'seeds':cfg['sensitivity']['seeds'],
        'aco_parameters':cfg['aco_tuning']['selected_parameters'],
        'selected_before_final_runs_parameters_unchanged':True,
        'exploratory_posthoc_same_seeds_not_independent_holdout':True,
        'scope':'best among old and new found candidates; no global optimum certificate',
        'timing_flags':[r['job_id'] for r in records if r['runtime_seconds']>10*max(r['runtime_cpu_seconds'],1)],
        'old_study_unchanged':True,'old_final_results_unchanged':True,'new_api_requests':0,
        'coefficient_audit':coefficient_audit}
    output.mkdir(parents=True)
    atomic_json(output/'stability.json',result)
    atomic_json(output/'expanded_candidates.json',{'candidates':expanded,'new_candidate_ids':new_ids})
    atomic_json(output/'new_coefficients.json',{'lines':[{**{k:r[k] for k in ('candidate_id','route_indices','tour_city_ids','found_in')},
        'fixed_exact_fraction':str(r['fixed']),'hours_exact_fraction':str(r['hours'])} for r in new_lines]})
    write_rows(output/'probe_summary.csv',summaries)
    write_rows(output/'expanded_pair_crossings.csv',pairs)
    shutil.copyfile(tests_report,output/'unit_tests.xml')
    shutil.copyfile('tests/test_tsp_threshold_refinement.py',output/'test_code_snapshot.py')
    shutil.copyfile('tests/test_tsp_hour_value_envelope.py',output/'envelope_test_code_snapshot.py')
    shutil.copyfile(Path(__file__),output/'analysis_code_snapshot.py')
    plots(output,result,records,old_lines,new_lines,old_envelope,new_envelope,reference,high)
    render_html(output,result,expanded)
    audit_execution(root,protocol_path)
    protected=[p for p in sorted(output.iterdir()) if p.is_file()]
    atomic_json(output/'review_freeze.json',{'sha256':{p.name:file_hash(p) for p in protected},
        'run_sha256':audit['run_sha256'],'contract_sha256':audit['contract_sha256'],
        'analysis_code_sha256':file_hash(Path(__file__))})
    return result


def plots(output,result,records,old_lines,new_lines,old_envelope,new_envelope,reference,high):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    grid=np.unique(np.r_[np.linspace(0,float(high),800),[float(s['lower']) for s in old_envelope+new_envelope if s['lower']<=high]])
    old_cost=np.min([float(r['fixed'])+grid*float(r['hours']) for r in old_lines],axis=0)
    new_cost=np.min([float(r['fixed'])+grid*float(r['hours']) for r in new_lines],axis=0)
    fig,axes=plt.subplots(1,2,figsize=(13,5),constrained_layout=True)
    axes[0].plot(grid,old_cost-new_cost,color='#2878b5')
    axes[0].set(xlabel='Valor de la hora (EUR/h)',ylabel='Mejora del mínimo conocido (EUR)',title='Conjunto ampliado frente a las 149 candidatas')
    for envelope,label,style,color in ((old_envelope,'Anterior','--','#777777'),(new_envelope,'Ampliado','-','#2878b5')):
        for i,s in enumerate(envelope):
            a=float(s['lower']); b=float(high) if s['upper'] is None else min(float(high),float(s['upper']))
            if a<=float(high):
                axes[1].plot([a,b],[float(s['hours'])]*2,ls=style,color=color,lw=2,label=label if i==0 else None)
    for ax in axes:
        ax.axvline(float(reference),ls=':',color='#333333',label='Referencia salarial')
        ax.set_xlim(0,float(high))
    axes[1].set(xlabel='Valor de la hora (EUR/h)',ylabel='Horas de la ruta ganadora',title='Intervalos anteriores y ampliados')
    axes[1].legend()
    fig.savefig(output/'envelope_comparison.png',dpi=150)
    plt.close(fig)
    fig,axes=plt.subplots(1,4,figsize=(15,4),constrained_layout=True)
    for ax,s in zip(axes,result['probe_summaries']):
        values=[r['best_cost_eur'] for r in records if r['probe_label']==s['case']]
        ax.boxplot([values],tick_labels=['ACO, 30 semillas'],showmeans=True)
        ax.axhline(s['old_pool_min_eur'],ls='--',color='#777777',label='Mínimo anterior')
        ax.axhline(s['expanded_pool_min_eur'],ls=':',color='#2878b5',label='Mínimo ampliado')
        ax.set(title=f"v={s['hour_eur_per_hour']:.8f} EUR/h",ylabel='Costo del tour (EUR)')
        ax.legend(fontsize=8)
    fig.savefig(output/'probe_results.png',dpi=150)
    plt.close(fig)


def render_html(output,result,candidates):
    def yesno(value):
        return 'sí' if value else 'no'
    if result['stability']['optimal_route_sets_unchanged']:
        conclusion='El conjunto ampliado mantiene los intervalos y ganadores anteriores, incluidos los empates en las fronteras.'
    elif result['stability']['optimal_cost_function_unchanged']:
        conclusion='Se conserva la función de costo mínimo, pero cambian los conjuntos de ganadores por nuevas rutas empatadas.'
    else:
        conclusion='Las candidatas añadidas modifican la envolvente: los intervalos actualizados se muestran abajo.'
    rows=[]
    for s in result['expanded_intervals']:
        end='∞' if s['upper_eur_per_hour'] is None else f"{s['upper_eur_per_hour']['value']:.8f}"
        rows.append('<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in (s['label'],
            f"{s['lower_eur_per_hour']['value']:.8f} – {end}",', '.join(cid[:12] for cid in s['candidate_ids']),
            f"{s['fixed_cost_eur']['value']:.6f}",f"{s['duration_hours']['value']:.8f}",yesno(s['includes_new_candidate'])))+'</tr>')
    probes=''.join('<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in (s['case'],f"{s['hour_eur_per_hour']:.8f}",s['n'],
        f"{s['min_search_cost_eur']:.6f}",f"{s['old_pool_min_eur']:.6f}",f"{s['expanded_pool_min_eur']:.6f}",s['runs_better_than_old_pool_at_native_probe']))+'</tr>' for s in result['probe_summaries'])
    reference=result['stability']['reference']
    by_id={c['candidate_id']:c for c in candidates}
    details=''.join(f"<details><summary>{s['label']}: recorrido</summary><p>{escape(' → '.join(by_id[s['candidate_ids'][0]]['tour_city_ids']+by_id[s['candidate_ids'][0]]['tour_city_ids'][:1]))}</p><p>{escape(', '.join(by_id[s['candidate_ids'][0]]['found_in']))}</p></details>" for s in result['expanded_intervals'])
    checks=''.join(f"<li>Umbral anterior {c['old_threshold_eur_per_hour']['value']:.8f} EUR/h: el empate antiguo sigue siendo óptimo: {yesno(c['old_tie_still_optimal'])}; mejora en ese punto {c['improvement_at_old_threshold_eur']['value']:.6f} EUR.</li>" for c in result['stability']['old_threshold_checks'])
    (output/'review.html').write_text(f'''<!doctype html><html lang="es"><meta charset="utf-8"><title>Refinamiento ACO de umbrales</title>
<style>body{{font:16px/1.5 system-ui;max-width:1250px;margin:35px auto;padding:0 20px;color:#203343}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{padding:9px;border-bottom:1px solid #ccc;text-align:left}}img{{width:100%}}.scroll{{overflow:auto}}details{{margin:12px 0}}</style>
<h1>ACO cerca de los umbrales: revisión del conjunto ampliado</h1>
<p>120 corridas, cuatro valores, semillas 0–29 y 20.000 evaluaciones por corrida: 2.400.000 evaluaciones de búsqueda.
Paso ±0,01 veces la referencia (±0,08218269 EUR/h), fijado antes de ejecutar. Parámetros y componentes congelados.
Los empates centrales se comprueban algebraicamente; no se exige que el optimizador los reproduzca por azar.</p>
<h2>Nuevas rutas y sondas</h2><p>Se agregaron {result['new_unique_routes']} tours únicos: conjunto {result['old_candidate_count']} →
{result['expanded_candidate_count']}. Nuevas candidatas en la envolvente: {len(result['new_candidates_on_envelope'])}.</p>
<div class="scroll"><table><tr><th>Sonda</th><th>EUR/h</th><th>n</th><th>Mejor corrida nueva €</th><th>Mínimo anterior €</th><th>Mínimo ampliado €</th><th>Corridas nuevas mejores que el mínimo anterior</th></tr>{probes}</table></div>
<img src="probe_results.png" alt="Resultados de las cuatro sondas frente a los mínimos conocidos">
<h2>Estabilidad e intervalos</h2><p><strong>{conclusion}</strong></p>
<p>Función de mínimo costo sin cambios: {yesno(result['stability']['optimal_cost_function_unchanged'])}.
Conjuntos de ganadores sin cambios: {yesno(result['stability']['optimal_route_sets_unchanged'])}.</p><ul>{checks}</ul>
<p>El cruce entre dos rutas antiguas no se desplaza: sus coeficientes están congelados. Una ruta nueva puede
quitarles optimalidad y crear otros umbrales. Se revalúa todo el conjunto, sin comparar directamente costos de horas diferentes.</p>
<div class="scroll"><table><tr><th>Etiqueta ampliada</th><th>Intervalo EUR/h</th><th>Candidata</th><th>Fijo €</th><th>Horas</th><th>Nueva</th></tr>{''.join(rows)}</table></div>
<p>En fronteras compartidas hay empate. Las fracciones y todos los empates exactos se guardan en stability.json.
En la referencia de {result['reference_eur_per_hour']['value']:.12f} EUR/h: mínimo anterior {reference['old_cost_eur']['value']:.6f} EUR,
ampliado {reference['expanded_cost_eur']['value']:.6f} EUR; mejora {reference['improvement_eur']['value']:.6f} EUR.</p>
<img src="envelope_comparison.png" alt="Mejora del costo mínimo y comparación de intervalos">
<h2>Pruebas y alcance</h2><p>{result['unit_tests']['test_count']} pruebas automatizadas aprobadas.
Se verificaron las 120 semillas/casos y sus presupuestos, tours, cierre, costos y convergencia. El casco de rectas
y las desigualdades independientes coinciden; fronteras y ambos lados se contrastan contra todas las candidatas.
El conjunto ampliado conserva todas las rutas anteriores y nunca empeora su mínimo.</p>
<p>Es refinamiento exploratorio posterior a observar los umbrales, con las mismas semillas del protocolo;
no es una prueba estadística independiente ni un certificado de óptimo global. No se retocaron hiperparámetros.
Tiempos CPU y transcurridos se conservan; {len(result['timing_flags'])} corridas presentan esperas largas frente al CPU.
No hubo consultas API. Los resultados originales y el estudio anterior permanecen intactos.</p>
<p><a href="stability.json">Auditoría y estabilidad completas</a> · <a href="probe_summary.csv">Resumen por sonda</a> ·
<a href="expanded_candidates.json">Conjunto ampliado</a> · <a href="expanded_pair_crossings.csv">Cruces</a> ·
<a href="unit_tests.xml">Pruebas JUnit</a> · <a href="../audit.json">Auditoría de ejecución</a></p>
<h2>Recorridos ganadores</h2>{details}</html>''',encoding='utf-8')


def verify_review(root,protocol_path,output):
    freeze=load_json(output/'review_freeze.json')
    for name,expected in freeze['sha256'].items():
        if file_hash(output/name)!=expected:
            raise ValueError('Artefacto modificado: '+name)
    if file_hash(Path(__file__))!=freeze['analysis_code_sha256']:
        raise ValueError('El código de revisión cambió')
    cfg,contract,audit,records=audit_execution(root,protocol_path)
    if audit['run_sha256']!=freeze['run_sha256'] or audit['contract_sha256']!=freeze['contract_sha256']:
        raise ValueError('Las corridas fuente difieren')
    saved=load_json(output/'stability.json')
    expanded=load_json(output/'expanded_candidates.json')['candidates']
    lines,_=reconstruct_candidates(cfg,expanded)
    envelope=lower_envelope(lines)
    intervals=serialize_intervals(envelope,Q(saved['reference_eur_per_hour']['exact_fraction']),
        {c['candidate_id'] for c in load_json(Path(contract['old_study'])/'candidate_routes_source.json')['candidates']})
    if intervals!=saved['expanded_intervals']:
        raise ValueError('Los intervalos ampliados no se reproducen')
    return {'status':'REFINEMENT_REVIEW_VERIFIED','search_runs':120,'evaluations':2400000,
        'expanded_candidates':len(lines),'winning_intervals':len(envelope),'new_optimizer_runs':0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collection',type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument('--protocol',type=Path,default=Path('configs/tsp_protocol.yaml'))
    parser.add_argument('--output',type=Path)
    parser.add_argument('--tests-report',type=Path,default=DEFAULT_TESTS)
    parser.add_argument('--verify-only',action='store_true')
    args=parser.parse_args()
    output=args.output or args.collection/'stability'
    if args.verify_only:
        result=verify_review(args.collection,args.protocol,output)
    else:
        result=analyze(args.collection,args.protocol,output,args.tests_report)
        result={k:result[k] for k in ('status','search_runs','search_evaluations','expanded_candidate_count',
            'new_unique_routes','new_candidates_on_envelope','expanded_intervals','stability')}
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    main()
