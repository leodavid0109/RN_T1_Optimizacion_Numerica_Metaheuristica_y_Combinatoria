"""Envolvente inferior exacta de candidatas TSP; sin nuevas optimizaciones.

Los coeficientes se reconstruyen con unidades de origen y fracciones racionales.
Se contrastan casco de rectas e intervalos factibles por desigualdades de pares.
"""
from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction as Q
from html import escape
from itertools import combinations
import json
import math
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import numpy as np

from experiments.compare_tsp_final_results import canonical_tour, verify_report
from src.config import load_config
from src.tsp.economic_dataset import load_economic_problem
from src.tsp.etl.ptv_collection import atomic_json, digest, load_json
from src.tsp.protocol import load_protocol
from src.tsp.ptv_economic_bundle import file_hash, read_rows, write_rows

DEFAULT_COLLECTION = Path('results/tsp_ptv_correcciones/final_smi2026_r1')
DEFAULT_OUTPUT = Path('results/tsp_ptv_correcciones/hour_value_candidates_smi2026_r1')
DEFAULT_TESTS = Path('results/tsp_ptv_correcciones/hour_value_candidate_tests_r1.xml')


def lower_envelope(lines):
    """Intervalos de longitud positiva para v>=0; agrupa empates persistentes."""
    slopes = {}
    for line in lines:
        f, t, cid = line['fixed'], line['hours'], line['candidate_id']
        if t not in slopes or f < slopes[t]['fixed']:
            slopes[t] = {'fixed': f, 'hours': t, 'candidate_ids': [cid]}
        elif f == slopes[t]['fixed']:
            slopes[t]['candidate_ids'].append(cid)
    hull, starts = [], []
    for t in sorted(slopes, reverse=True):
        line = slopes[t]
        line['candidate_ids'].sort()
        while hull:
            cross = (line['fixed']-hull[-1]['fixed'])/(hull[-1]['hours']-line['hours'])
            if starts[-1] is None or cross > starts[-1]:
                break
            hull.pop()
            starts.pop()
        starts.append(None if not hull else cross)
        hull.append(line)
    result = []
    for i, line in enumerate(hull):
        lower = Q(0) if starts[i] is None else max(Q(0), starts[i])
        upper = starts[i+1] if i+1 < len(starts) else None
        if upper is None or upper > lower:
            result.append({**line, 'lower': lower, 'upper': upper})
    return result


def feasible_intervals(lines):
    """Segundo método: intersección de todas las desigualdades C_i(v)<=C_j(v)."""
    result = {}
    for line in lines:
        lower, upper, empty = Q(0), None, False
        for other in lines:
            coefficient = line['hours']-other['hours']
            rhs = other['fixed']-line['fixed']
            if coefficient == 0:
                if rhs < 0:
                    empty = True
                    break
            elif coefficient > 0:
                bound = rhs/coefficient
                upper = bound if upper is None else min(upper, bound)
            else:
                lower = max(lower, rhs/coefficient)
            if upper is not None and lower > upper:
                empty = True
                break
        result[line['candidate_id']] = None if empty else (lower, upper)
    return result


def contains(interval, value):
    return interval is not None and value >= interval[0] and (interval[1] is None or value <= interval[1])


def minimizers(lines, value):
    costs = {line['candidate_id']: line['fixed']+value*line['hours'] for line in lines}
    best = min(costs.values())
    return sorted(cid for cid, cost in costs.items() if cost == best), best


def verify_math(lines, envelope, feasible, reference, grid):
    hull_intervals = {cid: (s['lower'], s['upper']) for s in envelope for cid in s['candidate_ids']}
    independent = {cid: interval for cid, interval in feasible.items()
                   if interval is not None and (interval[1] is None or interval[1] > interval[0])}
    if hull_intervals != independent:
        raise ValueError('El casco y las desigualdades independientes difieren')
    points = sorted({Q(0), *(s['lower'] for s in envelope),
                     *(v[0] for v in feasible.values() if v is not None and v[0] == v[1])})
    boundaries = []
    samples = set(grid) | {reference, Q(0)}
    for i, value in enumerate(points):
        winners, cost = minimizers(lines, value)
        if winners != sorted(cid for cid, interval in feasible.items() if contains(interval, value)):
            raise ValueError('Empate de frontera incompatible con las desigualdades')
        positive_distances = [abs(value-other) for other in points if other != value]
        epsilon = min(positive_distances or [max(Q(1), abs(value))])/1000000
        left = None if value == 0 else max(Q(0), value-epsilon)
        right = value+epsilon
        samples.add(right)
        if left is not None:
            samples.add(left)
        boundaries.append({'value': value, 'winners': winners, 'cost': cost,
            'left_probe': left, 'left_winners': None if left is None else minimizers(lines,left)[0],
            'right_probe': right, 'right_winners': minimizers(lines,right)[0]})
    for segment in envelope:
        samples.add((segment['lower']+segment['upper'])/2 if segment['upper'] is not None
                    else segment['lower']+max(Q(1), segment['lower']))
    for value in samples:
        expected = set()
        for segment in envelope:
            if contains((segment['lower'],segment['upper']),value):
                expected.update(segment['candidate_ids'])
        expected.update(cid for cid, interval in feasible.items()
                        if interval is not None and interval[0] == interval[1] == value)
        if sorted(expected) != minimizers(lines,value)[0]:
            raise ValueError('La enumeración exhaustiva de candidatas no reproduce la envolvente')
    for a,b in zip(envelope,envelope[1:]):
        if a['upper'] != b['lower'] or not a['hours'] > b['hours']:
            raise ValueError('Hay huecos de cobertura o duraciones no decrecientes')
    return boundaries, len(samples)


def pair_crossings(lines, feasible, switches):
    rows = []
    for a,b in combinations(lines,2):
        if a['hours'] == b['hours']:
            cross = None
            status = 'COINCIDENT_LINES' if a['fixed']==b['fixed'] else 'PARALLEL_DIFFERENT_COST'
            optimal = a['fixed']==b['fixed'] and feasible[a['candidate_id']] is not None
        else:
            cross = (b['fixed']-a['fixed'])/(a['hours']-b['hours'])
            optimal = cross >= 0 and contains(feasible[a['candidate_id']],cross)
            if optimal != (cross >= 0 and contains(feasible[b['candidate_id']],cross)):
                raise ValueError('Clasificación asimétrica del cruce')
            status = ('NEGATIVE_CROSSING_EXCLUDED' if cross<0 else
                      'ACTIVE_ROUTE_SWITCH' if optimal and cross in switches else
                      'OPTIMAL_POINT_TIE' if optimal else 'CROSSING_ABOVE_ENVELOPE')
        rows.append({'candidate_a':a['candidate_id'],'candidate_b':b['candidate_id'],
            'crossing_eur_per_hour':None if cross is None else float(cross),
            'crossing_exact_fraction':None if cross is None else str(cross),
            'status':status, 'pair_is_optimal_at_crossing':optimal})
    return rows


def reconstruct_candidates(cfg, saved):
    root = Path(cfg['dataset'])
    economics = load_config(root/'fuel_assumptions.yaml')
    rate = Q(str(economics['vehicle']['consumption_l_per_100km']['reference']))*Q(str(economics['fuel_price']['eur_per_liter']))/100000
    components = {(r['origin_id'],r['destination_id']):r for r in read_rows(root/'toll_components.csv')}
    problem = load_economic_problem(root,cfg['primary_hour_value_eur_per_hour'])
    lines, audits = [], []
    seen = set()
    for candidate in saved:
        route = problem.validate_route(candidate['route_indices'])
        if tuple(route) != canonical_tour(route) or digest(route) != candidate['candidate_id'] or candidate['candidate_id'] in seen:
            raise ValueError('Identidad de candidata repetida o no canónica')
        seen.add(candidate['candidate_id'])
        cities = [problem.cities[i].city_id for i in route]
        if cities != candidate['tour_city_ids']:
            raise ValueError('Ciudades de candidata incompatibles con sus índices')
        arcs = [components[a,b] for a,b in zip(cities,cities[1:]+cities[:1])]
        metres = sum((Q(a['distance_m']) for a in arcs),Q(0))
        seconds = sum((Q(a['duration_s']) for a in arcs),Q(0))
        toll = sum((Q(a['toll_eur_base']) for a in arcs),Q(0))
        fuel, hours = metres*rate, seconds/3600
        fixed = fuel+toll
        evaluated = problem.evaluate_route(route)
        differences = {'fixed_eur':float(fixed)-candidate['fixed_cost_eur'],
            'hours':float(hours)-candidate['duration_hours'],
            'fuel_eur':float(fuel)-candidate['fuel_eur'], 'toll_eur':float(toll)-candidate['toll_eur'],
            'distance_km':float(metres/1000)-candidate['distance_km'],
            'cost_at_reference_eur':float(fixed)+cfg['primary_hour_value_eur_per_hour']*float(hours)-evaluated.total_cost_eur}
        if any(abs(v)>1e-8 for v in differences.values()):
            raise ValueError('Los coeficientes reconstruidos no reproducen los componentes congelados')
        lines.append({'candidate_id':candidate['candidate_id'],'fixed':fixed,'hours':hours,
            'fuel':fuel,'toll':toll,'metres':metres,'seconds':seconds,
            'route_indices':list(route),'tour_city_ids':cities,'found_in':candidate['found_in']})
        audits.append({'candidate_id':candidate['candidate_id'],'closed_arc_count':len(arcs),
                      'all_components_reconciled':True,'differences_vs_saved':differences})
    return lines,audits


def number(value):
    return None if value is None else {'value':float(value),'exact_fraction':str(value)}


def test_evidence(path):
    root = ET.parse(path).getroot()
    cases = root.findall('.//testcase')
    failures = sum(c.find('failure') is not None or c.find('error') is not None for c in cases)
    skipped = sum(c.find('skipped') is not None for c in cases)
    if not cases or failures or skipped:
        raise ValueError('La evidencia de pruebas está vacía o tiene fallos/omisiones')
    return {'test_count':len(cases),'failures':failures,'skipped':skipped,
            'cases':[{'name':c.attrib['name'],'class':c.attrib.get('classname'),'passed':True} for c in cases],
            'junit_sha256':file_hash(path)}


def analyze(collection, protocol_path, output, tests_report):
    if output.exists():
        raise ValueError('El estudio ya existe: verificarlo o elegir un destino nuevo')
    verify_report(collection,protocol_path,collection/'comparison')
    cfg = load_protocol(protocol_path)
    source = collection/'comparison'/'candidate_routes.json'
    saved = load_json(source)['candidates']
    if len(saved)!=149:
        raise ValueError('Este estudio debe conservar las 149 candidatas de la comparación final')
    source_files = [source, collection/'comparison'/'comparison_freeze.json', protocol_path,
                    Path(cfg['dataset'])/'freeze.json',Path(cfg['hour_reference_config'])]
    before = {str(p):file_hash(p) for p in source_files}
    lines, coefficient_audit = reconstruct_candidates(cfg,saved)
    reference_cfg = cfg['hour_reference']
    reference = Q(str(reference_cfg['annual_gross_eur']))/(Q(str(reference_cfg['assumed_weekly_hours']))*Q(str(reference_cfg['assumed_weeks_per_year'])))
    sensitivity = cfg['sensitivity']
    low = reference*Q(str(sensitivity['hour_min_reference_multiplier']))
    high = reference*Q(str(sensitivity['hour_max_reference_multiplier']))
    step = reference*Q(str(sensitivity['coarse_step_reference_multiplier']))
    grid = [low+i*step for i in range(int((high-low)/step)+1)]
    envelope, feasible = lower_envelope(lines), feasible_intervals(lines)
    boundaries, checked_points = verify_math(lines,envelope,feasible,reference,grid)
    switch_values = {s['lower'] for s in envelope if s['lower']>0}
    pairs = pair_crossings(lines,feasible,switch_values)
    by_id = {line['candidate_id']:line for line in lines}
    intervals = []
    for i, segment in enumerate(envelope,1):
        intervals.append({'label':f'R{i}','candidate_ids':segment['candidate_ids'],
            'lower_eur_per_hour':number(segment['lower']),'upper_eur_per_hour':number(segment['upper']),
            'lower_reference_multiple':number(segment['lower']/reference),
            'upper_reference_multiple':number(None if segment['upper'] is None else segment['upper']/reference),
            'fixed_cost_eur':number(segment['fixed']),'duration_hours':number(segment['hours']),
            'contains_reference':contains((segment['lower'],segment['upper']),reference),
            'winner_is_unique_on_open_interval':len(segment['candidate_ids'])==1,
            'note':'Endpoints may tie; see boundary_ties. Last interval has no upper bound.'})
    transitions = []
    for left,right in zip(envelope,envelope[1:]):
        a,b = by_id[left['candidate_ids'][0]],by_id[right['candidate_ids'][0]]
        edge_a = set(zip(a['tour_city_ids'],a['tour_city_ids'][1:]+a['tour_city_ids'][:1]))
        edge_b = set(zip(b['tour_city_ids'],b['tour_city_ids'][1:]+b['tour_city_ids'][:1]))
        transitions.append({'at_eur_per_hour':number(right['lower']),
            'at_reference_multiple':number(right['lower']/reference),
            'from_candidate_ids':left['candidate_ids'],'to_candidate_ids':right['candidate_ids'],
            'extra_fixed_cost_eur':number(right['fixed']-left['fixed']),
            'hours_saved':number(left['hours']-right['hours']),
            'seconds_saved':number((left['hours']-right['hours'])*3600),
            'exact_crossing_residual_eur':str((left['fixed']+right['lower']*left['hours'])-(right['fixed']+right['lower']*right['hours'])),
            'removed_directed_arcs':sorted(edge_a-edge_b),'added_directed_arcs':sorted(edge_b-edge_a)})
    evidence = test_evidence(tests_report)
    reference_winners, reference_cost = minimizers(lines,reference)
    serialized_lines = [{**{k:line[k] for k in ('candidate_id','route_indices','tour_city_ids','found_in')},
        **{k:number(line[k]) for k in ('fixed','hours','fuel','toll','metres','seconds')},
        'optimal_domain':None if feasible[line['candidate_id']] is None else {
            'lower':number(feasible[line['candidate_id']][0]),'upper':number(feasible[line['candidate_id']][1])}}
        for line in lines]
    serialized_boundaries = [{**{k:number(b[k]) for k in ('value','cost','left_probe','right_probe')},
        **{k:b[k] for k in ('winners','left_winners','right_winners')}} for b in boundaries]
    result = {'schema_version':1,'status':'CANDIDATE_ENVELOPE_VERIFIED','candidate_count':len(lines),
        'pair_count':len(pairs),'pair_classification':dict(Counter(p['status'] for p in pairs)),
        'domain':'all v >= 0 for this fixed candidate set', 'reference_eur_per_hour':number(reference),
        'protocol_range_eur_per_hour':{'lower':number(low),'upper':number(high)},
        'intervals':intervals,'transitions':transitions,'boundary_ties':serialized_boundaries,
        'reference_winner_ids':reference_winners,'reference_cost_eur':number(reference_cost),
        'candidates':serialized_lines,'coefficient_policy':'Exact rational totals from saved metres, seconds, gross tolls and preserved fuel parameters; agreement with frozen matrices and saved candidates within 1e-8. Original files unchanged.',
        'scope':'best among 149 found candidates, not globally optimal; no new optimizer runs',
        'optimizer_runs':0,'new_api_requests':0,'protocol_optimizer_sweep_executed':False,
        'source_sha256_before':before,'unit_tests':evidence}
    validation = {'status':'ALL_CHECKS_PASSED','closed_routes_reconstructed':len(lines),
        'convex_hull_equals_pairwise_inequality_domains':True,
        'all_intervals_cover_nonnegative_values_without_gaps':True,
        'exact_boundary_ties_checked_against_all_candidates':True,
        'boundary_sides_and_interior_probes_verified':True,
        'protocol_grid_values_enumerated_without_optimization':len(grid),
        'exact_probe_values_verified':checked_points,
        'reference_winners_reproduced':True,'pair_crossings_classified':len(pairs),
        'new_optimizer_runs':0, 'coefficient_audit':coefficient_audit}
    output.mkdir(parents=True)
    atomic_json(output/'envelope.json',result)
    atomic_json(output/'validation.json',validation)
    write_rows(output/'pair_crossings.csv',pairs)
    shutil.copyfile(source,output/'candidate_routes_source.json')
    shutil.copyfile(tests_report,output/'unit_tests.xml')
    shutil.copyfile(Path('tests/test_tsp_hour_value_envelope.py'),output/'test_code_snapshot.py')
    shutil.copyfile(Path(__file__),output/'analysis_code_snapshot.py')
    plots(output,result,lines,envelope,reference,high)
    render_html(output,result)
    after = {str(p):file_hash(p) for p in source_files}
    verify_report(collection,protocol_path,collection/'comparison')
    if before!=after:
        raise ValueError('Una fuente cambió durante el análisis')
    result['source_sha256_after']=after
    atomic_json(output/'envelope.json',result)
    atomic_json(output/'study_freeze.json',{'sha256':{p.name:file_hash(p) for p in sorted(output.iterdir()) if p.is_file()},
        'analysis_code_sha256':file_hash(Path(__file__)), 'test_code_sha256':file_hash(Path('tests/test_tsp_hour_value_envelope.py'))})
    return result


def plots(output,result,lines,envelope,reference,high):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    grid = np.unique(np.r_[np.linspace(0,float(high),800),[float(s['lower']) for s in envelope]])
    fig,axes=plt.subplots(1,2,figsize=(14,5),constrained_layout=True)
    for line in lines:
        axes[0].plot(grid,float(line['fixed'])+grid*float(line['hours']),color='#aeb9c3',lw=.5,alpha=.25)
    for i,segment in enumerate(envelope,1):
        a=float(segment['lower'])
        b=float(high) if segment['upper'] is None else min(float(segment['upper']),float(high))
        if a>float(high):
            continue
        x=np.linspace(a,b,100)
        axes[0].plot(x,float(segment['fixed'])+x*float(segment['hours']),lw=2.5,label=f'R{i}')
        axes[1].plot(x,float(segment['hours'])*np.ones_like(x),lw=3,label=f'R{i}')
    for ax in axes:
        ax.axvline(float(reference),color='#333333',ls='--',lw=1,label='Referencia SMI')
        for segment in envelope[1:]:
            if segment['lower']<=high:
                ax.axvline(float(segment['lower']),color='#8b475b',ls=':',lw=1)
        ax.set(xlim=(0,float(high)),xlabel='Valor de la hora (EUR/h)')
    axes[0].set(ylabel='Costo del tour (EUR)',title='149 rectas y envolvente inferior')
    axes[1].set(ylabel='Duración del tour ganador (h)',title='Cambio de ruta y tiempo de conducción')
    axes[0].legend(fontsize=8)
    axes[1].legend(fontsize=8)
    fig.savefig(output/'envelope.png',dpi=150)
    plt.close(fig)


def render_html(output,result):
    rows=[]
    by_id={c['candidate_id']:c for c in result['candidates']}
    details=[]
    for interval in result['intervals']:
        a=interval['lower_eur_per_hour']['value']
        b=interval['upper_eur_per_hour']
        end='∞' if b is None else f"{b['value']:.8f}"
        ids=interval['candidate_ids']
        rows.append('<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in [interval['label'],f'{a:.8f} – {end}',
            ', '.join(cid[:12] for cid in ids),f"{interval['fixed_cost_eur']['value']:.6f}",
            f"{interval['duration_hours']['value']:.8f}",'Sí' if interval['contains_reference'] else 'No'])+'</tr>')
        c=by_id[ids[0]]
        details.append(f"<details><summary>{interval['label']}: recorrido y procedencia</summary><p>{escape(' → '.join(c['tour_city_ids']+c['tour_city_ids'][:1]))}</p><p>{escape(', '.join(c['found_in']))}</p></details>")
    tests=''.join('<li>'+escape(c['name'])+': pasó</li>' for c in result['unit_tests']['cases'])
    transitions=''.join(f"<li>{t['at_eur_per_hour']['value']:.8f} EUR/h = {t['at_reference_multiple']['value']:.8f} × referencia: "
        f"costo fijo adicional {t['extra_fixed_cost_eur']['value']:.6f} EUR a cambio de ahorrar {t['seconds_saved']['value']:.3f} s.</li>" for t in result['transitions'])
    (output/'study.html').write_text(f'''<!doctype html><html lang="es"><meta charset="utf-8"><title>Sensibilidad del valor de la hora</title>
<style>body{{font:16px/1.5 system-ui;max-width:1200px;margin:35px auto;padding:0 20px;color:#203343}}table{{border-collapse:collapse;width:100%}}td,th{{padding:10px;border-bottom:1px solid #ccc;text-align:left}}img{{width:100%}}.scroll{{overflow:auto}}details{{margin:12px 0}}code{{overflow-wrap:anywhere}}</style>
<h1>Valor de la hora: mejor ruta entre 149 candidatas</h1>
<p>Para cada ruta r: C_r(v) = F_r + v·T_r, con F = combustible + peaje con IVA y T en horas.
Referencia: {result['reference_eur_per_hour']['value']:.12f} EUR/h. Se compararon los {result['pair_count']} pares,
sin nuevas corridas de ACO/GA ni consultas a proveedores. Los originales y el protocolo permanecen intactos.</p>
<h2>Intervalos y cruces activos</h2><div class="scroll"><table><tr><th>Ruta</th><th>Intervalo EUR/h</th><th>Candidata</th><th>Fijo EUR</th><th>Horas</th><th>Contiene referencia</th></tr>{''.join(rows)}</table></div>
<p>En el interior de cada intervalo gana la ruta indicada. En las fronteras compartidas hay empate;
los extremos se expresan redondeados solo para mostrar. Los valores exactos y todos los empates están en envelope.json.
El dominio analítico es v≥0; el gráfico destaca el rango del protocolo hasta ocho veces la referencia.</p>
<ul>{transitions}</ul><p>En la referencia, el menor costo conocido es {result['reference_cost_eur']['value']:.6f} EUR.</p>
<img src="envelope.png" alt="Envolvente de costos y duración de la ruta ganadora al variar el valor de la hora">
<h2>Comprobaciones documentadas</h2><p>Los coeficientes se reconstruyeron desde metros, segundos, peajes guardados
y parámetros de combustible usando fracciones racionales, reconciliadas con las matrices dentro de 1e-8.
Así se evitan cruces falsos por diferencias ~1e-13 del orden de suma.</p>
<p>Se contrastaron dos métodos: casco de rectas e intersección independiente de las desigualdades de cada ruta
frente a las otras 148. Se verificaron fronteras, ambos lados y puntos interiores contra las 149 candidatas,
además de los 81 valores del protocolo. Un cruce entre dos rectas no implica un cambio de ganador:
puede estar por encima de una tercera. El archivo de pares distingue esos casos.</p>
<p>Pruebas automatizadas: {result['unit_tests']['test_count']} aprobadas, sin fallos ni omisiones.</p><ul>{tests}</ul>
<p><a href="validation.json">Auditoría detallada</a> · <a href="unit_tests.xml">Evidencia JUnit</a> ·
<a href="pair_crossings.csv">Todos los cruces por parejas</a> · <a href="envelope.json">Intervalos, coeficientes y empates exactos</a></p>
<h2>Rutas y alcance</h2>{''.join(details)}
<p>La conclusión es condicional a las candidatas encontradas y al modelo con combustible y peajes aceptados.
No certifica el óptimo global del TSP ni descarta rutas mejores todavía no encontradas.
Los intervalos fuera del rango del protocolo son extrapolaciones algebraicas del mismo conjunto;
no hubo búsquedas nuevas ni se ejecutó el barrido de optimizadores previsto.</p></html>''',encoding='utf-8')


def verify_study(collection,protocol_path,output):
    freeze=load_json(output/'study_freeze.json')
    for name,expected in freeze['sha256'].items():
        if file_hash(output/name)!=expected:
            raise ValueError('Artefacto del estudio modificado: '+name)
    if file_hash(Path(__file__))!=freeze['analysis_code_sha256']:
        raise ValueError('El código del estudio cambió')
    verify_report(collection,protocol_path,collection/'comparison')
    saved=load_json(output/'envelope.json')
    for name,expected in saved['source_sha256_after'].items():
        if file_hash(name)!=expected:
            raise ValueError('Fuente del estudio modificada: '+name)
    cfg=load_protocol(protocol_path)
    lines,_=reconstruct_candidates(cfg,load_json(output/'candidate_routes_source.json')['candidates'])
    envelope,feasible=lower_envelope(lines),feasible_intervals(lines)
    reference=Q(saved['reference_eur_per_hour']['exact_fraction'])
    boundaries,n=verify_math(lines,envelope,feasible,reference,[])
    if len(envelope)!=len(saved['intervals']):
        raise ValueError('La envolvente no se reproduce')
    for actual,old in zip(envelope,saved['intervals']):
        if (actual['candidate_ids']!=old['candidate_ids'] or str(actual['lower'])!=old['lower_eur_per_hour']['exact_fraction']
            or (None if actual['upper'] is None else str(actual['upper']))!=(None if old['upper_eur_per_hour'] is None else old['upper_eur_per_hour']['exact_fraction'])):
            raise ValueError('Intervalos o candidatas distintos')
    return {'status':'STUDY_VERIFIED','candidate_count':len(lines),'winning_intervals':len(envelope),
            'active_switches':len(envelope)-1,'new_optimizer_runs':0,'new_api_requests':0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collection',type=Path,default=DEFAULT_COLLECTION)
    parser.add_argument('--protocol',type=Path,default=Path('configs/tsp_protocol.yaml'))
    parser.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument('--tests-report',type=Path,default=DEFAULT_TESTS)
    parser.add_argument('--verify-only',action='store_true')
    args=parser.parse_args()
    if args.verify_only:
        result=verify_study(args.collection,args.protocol,args.output)
    else:
        result=analyze(args.collection,args.protocol,args.output,args.tests_report)
        result={k:result[k] for k in ('status','candidate_count','pair_count','pair_classification','reference_eur_per_hour','intervals','transitions','reference_cost_eur')}
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    main()
