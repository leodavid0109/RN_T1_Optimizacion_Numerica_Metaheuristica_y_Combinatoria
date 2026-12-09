"""Auditoría y comparación de las corridas finales, sin ejecutar optimizadores."""
from __future__ import annotations

import argparse
from html import escape
import json
import math
from pathlib import Path
import shutil
from statistics import mean, median, stdev

import numpy as np
from scipy.stats import mannwhitneyu

from experiments.freeze_tsp_aco_tuning import verify_selection
from experiments.run_tsp_final_comparison import DEFAULT_OUTPUT, validate_result
from src.tsp.economic_dataset import load_economic_problem
from src.tsp.etl.ptv_collection import atomic_json, digest, load_json
from src.tsp.protocol import load_protocol
from src.tsp.ptv_economic_bundle import file_hash, verify_freeze, write_rows


def holm_adjust(pvalues):
    if any(not math.isfinite(p) or not 0 <= p <= 1 for p in pvalues):
        raise ValueError('p-valores inválidos')
    result = [0.0] * len(pvalues)
    previous = 0.0
    for rank, index in enumerate(sorted(range(len(pvalues)), key=lambda i: pvalues[i])):
        previous = max(previous, min(1.0, (len(pvalues)-rank)*pvalues[index]))
        result[index] = previous
    return result


def probability_lower(a, b):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if not len(a) or not len(b) or not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError('Muestras vacías o inválidas')
    a, b = np.round(a, 8), np.round(b, 8)
    return float(((a[:, None] < b).sum() + 0.5*(a[:, None] == b).sum()) / (len(a)*len(b)))


def compare_samples(a, b):
    # Una rotación del mismo ciclo puede diferir ~1e-13 por el orden de suma.
    # Normalizar solo los rangos evita romper empates matemáticos por ese ruido.
    a, b = np.round(a, 8).tolist(), np.round(b, 8).tolist()
    probability = probability_lower(a, b)
    if len(set(a) | set(b)) == 1:
        return {'mann_whitney_u_aco': len(a)*len(b)/2, 'p_two_sided': 1.0,
                'probability_aco_lower_cost_half_ties': probability,
                'test_method': 'all observations tied: U midpoint and p=1 convention'}
    test = mannwhitneyu(a, b, alternative='two-sided', method='asymptotic', use_continuity=True)
    return {'mann_whitney_u_aco': float(test.statistic), 'p_two_sided': float(test.pvalue),
            'probability_aco_lower_cost_half_ties': probability,
            'test_method': 'two-sided asymptotic with tie and continuity corrections; unpaired'}


def canonical_tour(route):
    route = tuple(route)
    start = route.index(min(route))
    return route[start:] + route[:start]


def audit_inputs(root, protocol_path):
    if (root / 'run.lock').exists():
        raise ValueError('Las corridas siguen activas; no comparar resultados parciales')
    contract, audit = load_json(root / 'contract.json'), load_json(root / 'audit.json')
    cfg = load_protocol(protocol_path)
    verify_selection(cfg)
    if file_hash(protocol_path) != contract['protocol_sha256'] or cfg != contract['effective_protocol']:
        raise ValueError('El protocolo actual difiere de la ejecución')
    if audit['status'] != 'FINAL_RUNS_COMPLETE_VERIFIED' or audit['contract_sha256'] != digest(contract):
        raise ValueError('La colección no tiene una auditoría final válida')
    for name, expected in contract['code_sha256'].items():
        if file_hash(name) != expected or file_hash(root / 'code_snapshot' / name) != expected:
            raise ValueError('Código actual o copia de ejecución cambiado: '+name)
    problems = {i: load_economic_problem(cfg['dataset'], v) for i, v in enumerate(cfg['hour_values'])}
    rows = []
    for task in contract['tasks']:
        path = root / 'runs' / (task['job_id']+'.json')
        if file_hash(path) != audit['run_sha256'][task['job_id']]:
            raise ValueError('Una corrida cambió desde su auditoría')
        row = load_json(path)
        validate_result(row, task, problems[task['scenario']], digest(contract))
        rows.append(row)
    if {p.stem for p in (root / 'runs').glob('*.json')} != {r['job_id'] for r in rows}:
        raise ValueError('Hay corridas duplicadas o ajenas al contrato')
    main = [r for r in rows if r['role'] == 'final']
    for scenario in range(3):
        for algorithm in cfg['algorithms']:
            group = [r for r in main if r['scenario'] == scenario and r['algorithm'] == algorithm]
            if len(group) != 30 or sorted(r['seed'] for r in group) != cfg['seeds']:
                raise ValueError('Semillas finales incompletas o repetidas')
    if len(main) != 180 or sum(r['objective_evaluations'] for r in main) != 3600000:
        raise ValueError('Número de corridas o presupuesto total incorrecto')
    verify_freeze(Path(cfg['dataset']))
    return cfg, problems, rows, audit


def summaries_and_tests(cfg, rows):
    summaries, tests = [], []
    for scenario, v in enumerate(cfg['hour_values']):
        for algorithm in cfg['algorithms']:
            group = [r for r in rows if r['role'] == 'final' and r['scenario'] == scenario and r['algorithm'] == algorithm]
            costs = [r['best_cost_eur'] for r in group]
            baseline = next(r for r in rows if r['scenario'] == scenario and r['algorithm'] == 'nn_2opt')
            summaries.append({'scenario': scenario, 'hour_value_eur_per_hour': v, 'algorithm': algorithm,
                'n': len(group), 'evaluations_each': cfg['objective_budget_each'],
                'median_cost_eur': median(costs), 'mean_cost_eur': mean(costs), 'sample_std_eur': stdev(costs),
                'min_cost_eur': min(costs), 'max_cost_eur': max(costs),
                'median_cpu_seconds': median(r['runtime_cpu_seconds'] for r in group),
                'median_elapsed_seconds_parallel': median(r['runtime_seconds'] for r in group),
                'mean_cpu_seconds': mean(r['runtime_cpu_seconds'] for r in group),
                'median_over_nn2opt_ratio': median(costs)/baseline['best_cost_eur'],
                'nn2opt_cost_eur': baseline['best_cost_eur']})
        a, b = [[r['best_cost_eur'] for r in rows if r['role'] == 'final' and r['scenario'] == scenario and r['algorithm'] == method]
                for method in ('aco', 'ga')]
        tests.append({'scenario': scenario, 'hour_value_eur_per_hour': v, **compare_samples(a, b)})
    for row, adjusted in zip(tests, holm_adjust([t['p_two_sided'] for t in tests])):
        row['p_holm_three_scenarios'] = adjusted
        row['reject_equal_distribution_at_005'] = adjusted < cfg['statistics']['alpha']
    return summaries, tests


def candidate_pool(cfg, problems, rows):
    pool = {}
    for row in rows:
        route = canonical_tour(row['route_indices'])
        key = digest(route)
        if key not in pool:
            b = problems[0].evaluate_route(route, hour_value_eur_per_hour=0)
            pool[key] = {'candidate_id': key, 'route_indices': list(route),
                'tour_city_ids': [problems[0].cities[i].city_id for i in route],
                'fixed_cost_eur': b.fuel_cost_eur+b.toll_cost_eur, 'fuel_eur': b.fuel_cost_eur,
                'toll_eur': b.toll_cost_eur, 'duration_hours': b.total_time_hours, 'distance_km': b.total_distance_km,
                'found_in': []}
        pool[key]['found_in'].append(row['job_id'])
    best = []
    for scenario, v in enumerate(cfg['hour_values']):
        candidates = sorted(pool.values(), key=lambda c: (c['fixed_cost_eur']+v*c['duration_hours'], c['candidate_id']))
        winner = candidates[0]
        native = min((r for r in rows if r['scenario'] == scenario), key=lambda r: (r['best_cost_eur'], r['job_id']))
        best.append({'scenario': scenario, 'hour_value_eur_per_hour': v,
            'candidate_id': winner['candidate_id'], 'best_known_cost_eur': winner['fixed_cost_eur']+v*winner['duration_hours'],
            'candidate_found_in': winner['found_in'], 'native_best_job_id': native['job_id'],
            'native_best_cost_eur': native['best_cost_eur'],
            'route_city_ids': winner['tour_city_ids'], 'closed_route_city_ids': winner['tour_city_ids']+winner['tour_city_ids'][:1],
            'duration_hours': winner['duration_hours'], 'distance_km': winner['distance_km'],
            'fixed_cost_eur': winner['fixed_cost_eur'], 'fuel_eur': winner['fuel_eur'], 'toll_eur': winner['toll_eur'],
            'scope': 'best among all final and baseline candidates cross-evaluated; not a global optimum'})
    return list(pool.values()), best


def plots(output, cfg, rows):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    colors = {'aco': '#2878b5', 'ga': '#dc7624'}
    fig, axes = plt.subplots(2, 3, figsize=(14, 8), constrained_layout=True)
    grid = np.unique(np.append(np.geomspace(1, cfg['objective_budget_each'], 350).astype(int), cfg['objective_budget_each']))
    for scenario, value in enumerate(cfg['hour_values']):
        groups = {name: [r for r in rows if r['scenario'] == scenario and r['algorithm'] == name] for name in ('aco', 'ga')}
        for name, group in groups.items():
            curves = []
            for row in group:
                h = row['convergence']
                positions = np.searchsorted([p['evaluations'] for p in h], grid, side='right')-1
                curves.append(np.asarray([p['best_cost_eur'] for p in h])[positions])
            q1, med, q3 = np.quantile(curves, [.25, .5, .75], axis=0)
            axes[0, scenario].step(grid, med, where='post', color=colors[name], label=name.upper())
            axes[0, scenario].fill_between(grid, q1, q3, step='post', alpha=.15, color=colors[name])
        baseline = next(r for r in rows if r['scenario'] == scenario and r['algorithm'] == 'nn_2opt')
        axes[0, scenario].axhline(baseline['best_cost_eur'], color='#555555', ls='--', label='NN + 2-opt')
        axes[0, scenario].set(xscale='log', xlabel='Evaluaciones completas de tour', ylabel='Mejor costo (EUR)',
                              title=f"v = {value:.4f} EUR/h ({cfg['comparison_hour_multipliers'][scenario]:g}× ref.)")
        axes[0, scenario].legend(fontsize=8)
        axes[1, scenario].boxplot([[r['best_cost_eur'] for r in groups[name]] for name in ('aco', 'ga')],
                                  tick_labels=['ACO', 'GA'], showmeans=True)
        axes[1, scenario].axhline(baseline['best_cost_eur'], color='#555555', ls='--')
        axes[1, scenario].set(ylabel='Costo final (EUR)', title='30 semillas; puntos extremos conservados')
    fig.suptitle('Comparación final: convergencia mediana e IQR y distribución de costos')
    fig.savefig(output / 'performance.png', dpi=150)
    plt.close(fig)
    fig, axes = plt.subplots(1, 3, figsize=(12, 4), constrained_layout=True)
    for scenario, value in enumerate(cfg['hour_values']):
        group = [[r['runtime_cpu_seconds'] for r in rows if r['role']=='final' and r['scenario']==scenario and r['algorithm']==name]
                 for name in ('aco', 'ga')]
        axes[scenario].boxplot(group, tick_labels=['ACO', 'GA'], showmeans=True)
        axes[scenario].set(yscale='log', ylabel='Segundos CPU por corrida', title=f'v = {value:.4f} EUR/h')
    fig.suptitle('Tiempo CPU; el tiempo transcurrido se midió bajo concurrencia y se conserva aparte')
    fig.savefig(output / 'runtime_cpu.png', dpi=150)
    plt.close(fig)


def compare(root, protocol_path, output):
    if output.exists():
        raise ValueError('El reporte ya existe; conservarlo y elegir una salida nueva')
    cfg, problems, rows, audit = audit_inputs(root, protocol_path)
    output.mkdir(parents=True)
    shutil.copyfile(root / 'audit.json', output / 'execution_audit_snapshot.json')
    shutil.copyfile(Path(__file__), output / 'comparison_code_snapshot.py')
    summaries, tests = summaries_and_tests(cfg, rows)
    candidates, best = candidate_pool(cfg, problems, rows)
    normalizations = []
    for algorithm in cfg['algorithms']:
        group = [s for s in summaries if s['algorithm'] == algorithm]
        normalizations.append({'algorithm': algorithm, 'mean_median_cost_over_nn2opt': mean(s['median_over_nn2opt_ratio'] for s in group),
            'median_elapsed_tie_breaker': median(r['runtime_seconds'] for r in rows if r['role']=='final' and r['algorithm']==algorithm)})
    normalizations.sort(key=lambda r: (r['mean_median_cost_over_nn2opt'], r['median_elapsed_tie_breaker'], r['algorithm']))
    selected = normalizations[0]['algorithm']
    timing_flags = [{'job_id':r['job_id'], 'runtime_seconds':r['runtime_seconds'],
        'runtime_cpu_seconds':r['runtime_cpu_seconds'],
        'diagnostic':'elapsed time exceeds 10 times CPU time; compatible with long wait or suspension, cause unconfirmed'}
        for r in rows if r['runtime_seconds'] > 10*max(r['runtime_cpu_seconds'],1)]
    result = {'schema_version': 1, 'status': 'COMPLETE_AUDITED_COMPARISON', 'protocol_id': cfg['protocol_id'],
        'contract_sha256': audit['contract_sha256'], 'final_run_count': audit['final_run_count'],
        'objective_evaluations_final_total': audit['final_evaluations_total'],
        'summaries': summaries, 'statistical_tests': tests,
        'tests_are_unpaired': True, 'same_seed_labels_do_not_pair_different_random_generators': True,
        'numeric_tie_policy': 'Rank tests and probability use costs rounded to 8 decimal places EUR; raw costs, budgets and summaries unchanged',
        'runtime_primary': 'process_cpu_seconds; elapsed times observed under concurrency',
        'long_elapsed_to_cpu_cases': timing_flags, 'timing_flagged_runs_kept_in_cost_statistics': True,
        'baseline_results': [{k: r[k] for k in ('job_id', 'scenario', 'algorithm', 'hour_value_eur_per_hour', 'best_cost_eur', 'objective_evaluations', 'budget_requested', 'stop_reason', 'runtime_cpu_seconds')} for r in rows if r['role']=='baseline'],
        'reference_native_comparison': {
            method: min(r['best_cost_eur'] for r in rows if r['scenario']==1 and r['algorithm']==method)
            for method in ('aco','ga','nn_2opt')},
        'candidate_count_rotation_only': len(candidates), 'best_among_all_candidates': best,
        'sensitivity_algorithm_selection': normalizations, 'selected_algorithm_for_later_sensitivity': selected,
        'sensitivity_runs_executed': False, 'dataset_freeze_sha256': cfg['dataset_freeze_sha256'],
        'tariffs_remain_accepted_assumptions': True,
        'comparison_code_sha256': file_hash(Path(__file__))}
    atomic_json(output / 'comparison.json', result)
    write_rows(output / 'summary.csv', summaries)
    write_rows(output / 'statistical_tests.csv', tests)
    atomic_json(output / 'candidate_routes.json', {'candidates': candidates, 'best': best})
    flat = []
    for row in rows:
        b = row['breakdown']
        flat.append({'metodo': row['algorithm'].upper() if row['role']=='final' else row['algorithm'], 'role': row['role'], 'valor_hora': row['hour_value_eur_per_hour'],
            'seed': row['seed'], 'costo_eur': row['best_cost_eur'], 'evaluaciones': row['objective_evaluations'],
            'distancia_km': b['total_distance_km'], 'tiempo_h': b['total_time_hours'],
            'costo_tiempo_eur': b['seller_time_cost_eur'], 'peajes_eur': b['toll_cost_eur'],
            'combustible_eur': b['fuel_cost_eur'], 'segundos': row['runtime_seconds'], 'segundos_cpu': row['runtime_cpu_seconds'],
            'ruta': '>'.join(row['closed_tour_city_ids']), 'job_id': row['job_id']})
    write_rows(output / 'runs.csv', flat)
    plots(output, cfg, rows)
    render_html(output, cfg, result)
    # Exportaciones compatibles; nunca sobrescribir resultados de otras ejecuciones.
    aco_path, ga_path = Path(cfg['output_paths']['aco']), Path(cfg['output_paths']['ga_results'])
    if aco_path.exists() or ga_path.exists():
        raise ValueError('Ya existen exportaciones ACO/GA; no reemplazarlas')
    aco_path.parent.mkdir(parents=True, exist_ok=True)
    aco_runs = [{**r, 'distance_km': r['breakdown']['total_distance_km'],
        'duration_hours': r['breakdown']['total_time_hours'], 'fuel_eur': r['breakdown']['fuel_cost_eur'],
        'toll_eur': r['breakdown']['toll_cost_eur']} for r in rows if r['algorithm']=='aco']
    atomic_json(aco_path, {'schema_version': 2, 'algorithm': 'AntSystem', 'common_protocol': cfg,
        'dataset': cfg['dataset'], 'algorithm_parameters': cfg['aco_tuning']['selected_parameters'],
        'seeds': cfg['seeds'], 'budget_each': cfg['objective_budget_each'],
        'scenario': problems[0].scope, 'objective': 'fixed_cost_eur + v * duration_hours',
        'final_contract': str(root / 'contract.json'), 'runs': aco_runs,
        'summaries': [s for s in summaries if s['algorithm']=='aco']})
    ga_path.mkdir(parents=True)
    write_rows(ga_path / 'corridas.csv', [r for r in flat if r['metodo']=='GA' or r['role']=='baseline'])
    ga_summary = [{'valor_hora': s['hour_value_eur_per_hour'], 'metodo': 'GA', 'n': s['n'],
        'media': s['mean_cost_eur'], 'desviacion': s['sample_std_eur'], 'mediana': s['median_cost_eur'],
        'mejor': s['min_cost_eur'], 'peor': s['max_cost_eur']} for s in summaries if s['algorithm']=='ga']
    for row in rows:
        if row['role'] == 'baseline':
            ga_summary.append({'valor_hora': row['hour_value_eur_per_hour'], 'metodo': row['algorithm'], 'n': 1,
                'media': row['best_cost_eur'], 'desviacion': '', 'mediana': row['best_cost_eur'],
                'mejor': row['best_cost_eur'], 'peor': row['best_cost_eur']})
    write_rows(ga_path / 'resumen.csv', ga_summary)
    atomic_json(ga_path / 'runs.json', {'runs': [r for r in rows if r['algorithm']=='ga']})
    atomic_json(ga_path / 'protocolo.json', cfg)
    ga_best = {}
    for scenario, hour in enumerate(cfg['hour_values']):
        best_ga = min((r for r in rows if r['algorithm']=='ga' and r['scenario']==scenario), key=lambda r:r['best_cost_eur'])
        ga_best[str(hour)] = {'costo_eur':best_ga['best_cost_eur'], 'job_id':best_ga['job_id'],
            'ruta':[problems[scenario].cities[i].name for i in best_ga['route_indices']],
            'route_city_ids':best_ga['tour_city_ids'], 'closed_route_city_ids':best_ga['closed_tour_city_ids']}
    atomic_json(ga_path / 'mejores_rutas.json', ga_best)
    (ga_path / 'alcance.txt').write_text(problems[0].scope+'\nTiempos transcurridos bajo concurrencia; comparar también tiempo CPU.\n', encoding='utf-8')
    exported = {str(aco_path): file_hash(aco_path), **{str(p):file_hash(p) for p in ga_path.iterdir() if p.is_file()}}
    if cfg['output_paths'].get('ga_figures'):
        figure_path = Path(cfg['output_paths']['ga_figures'])
        if figure_path.exists():
            raise ValueError('El destino de figuras ya existe; no reemplazarlo')
        figure_path.mkdir(parents=True)
        for name in ('performance.png','runtime_cpu.png'):
            shutil.copyfile(output/name,figure_path/name)
            exported[str(figure_path/name)] = file_hash(figure_path/name)
    atomic_json(output / 'exports.json', {'sha256': exported})
    protected = [p for p in output.iterdir() if p.is_file()]
    atomic_json(output / 'comparison_freeze.json', {'sha256': {p.name:file_hash(p) for p in protected},
        'execution_audit_sha256': file_hash(root / 'audit.json'), 'source_run_sha256': audit['run_sha256'],
        'analysis_code_sha256': result['comparison_code_sha256']})
    return result


def render_html(output, cfg, result):
    def table(headers, rows):
        return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+escape(str(h))+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table></div>'
    main = table(['EUR/h', 'Método', 'n', 'Mediana €', 'Media €', 'Desv. €', 'Mín. €', 'Máx. €', 'CPU mediana s', 'NN+2-opt €'],
        [[f"{s['hour_value_eur_per_hour']:.4f}",s['algorithm'].upper(),s['n'],*(f'{s[k]:.4f}' for k in ('median_cost_eur','mean_cost_eur','sample_std_eur','min_cost_eur','max_cost_eur','median_cpu_seconds','nn2opt_cost_eur'))] for s in result['summaries']])
    tests = table(['EUR/h','p bilateral','p ajustado Holm','P(ACO menor costo) + ½ empates'],
        [[f"{s['hour_value_eur_per_hour']:.4f}",f"{s['p_two_sided']:.6g}",f"{s['p_holm_three_scenarios']:.6g}",f"{s['probability_aco_lower_cost_half_ties']:.4f}"] for s in result['statistical_tests']])
    baselines = table(['EUR/h','Referencia','Costo €','Evaluaciones reales','Máximo'],
        [[f"{r['hour_value_eur_per_hour']:.4f}",r['algorithm'],f"{r['best_cost_eur']:.4f}",r['objective_evaluations'],r['budget_requested']] for r in result['baseline_results']])
    reference = result['best_among_all_candidates'][1]
    route = ' → '.join(reference['closed_route_city_ids'])
    (output / 'comparison.html').write_text(f'''<!doctype html><html lang="es"><meta charset="utf-8"><title>Comparación final ACO y GA</title>
<style>body{{font:16px/1.5 system-ui;max-width:1250px;margin:35px auto;padding:0 20px;color:#203343}}table{{border-collapse:collapse;font-size:14px;width:100%}}td,th{{padding:9px;border-bottom:1px solid #ccc;text-align:right}}img{{width:100%}}.scroll{{overflow:auto}}code{{overflow-wrap:anywhere}}</style>
<h1>Comparación final ACO y GA</h1>
<p>180 corridas completas: 30 semillas (0–29) × tres valores de hora × dos algoritmos.
20.000 evaluaciones cada una, total 3.600.000; seis referencias adicionales con consumo real informado.
ACO usa la selección previa; GA conserva sus parámetros versionados. Datos y peajes aceptados sin cambios.</p>
<h2>Costos finales y tiempo CPU</h2>{main}<img src="performance.png" alt="Convergencia e IQR y costos finales para cada valor de la hora">
<h2>Pruebas y efecto</h2>{tests}<p>Mann–Whitney bilateral no pareado, aproximación asintótica con corrección de empates y continuidad.
Holm sobre los tres escenarios. Los números de semilla comunes no emparejan trayectorias de generadores distintos.
Para rangos y empates se usan ocho decimales de EUR, evitando diferencias ~1e-13 por rotaciones y orden de suma;
los costos originales y sus resúmenes se conservan sin ese redondeo.
La probabilidad se estima sobre los 900 pares de costos de cada escenario. Menor costo es mejor; 0,5 indica equilibrio.</p>
<h2>Referencias deterministas</h2>{baselines}<p>NN recorre todos los inicios y no rellena el presupuesto.
NN+2-opt respeta el máximo disponible; los seis resultados no se incluyen como 30 réplicas ni en las pruebas ACO–GA.</p>
<p>En la referencia salarial, los mejores costos nativos son ACO {result['reference_native_comparison']['aco']:.4f} EUR,
GA {result['reference_native_comparison']['ga']:.4f} EUR y NN+2-opt {result['reference_native_comparison']['nn_2opt']:.4f} EUR.
La selección posterior entre ACO y GA no implica que el elegido domine las referencias.
La ruta recomendada debe considerar también esas candidatas; el menor costo encontrado se revalúa sobre todo el conjunto.</p>
<h2>Tiempos</h2><img src="runtime_cpu.png" alt="Distribuciones de tiempo CPU">
<p>Se usaron procesos concurrentes y un hilo numérico por proceso. Los tiempos transcurridos no son una comparación
aislada de latencia; se conservan por corrida y se compara el tiempo CPU. Las semillas, matrices y conteos no dependen de la concurrencia.
Se detectaron {len(result['long_elapsed_to_cpu_cases'])} corridas con tiempo transcurrido mayor que diez veces el CPU,
compatible con pausas prolongadas cuya causa no se confirmó. Se mantuvieron esos resultados y sus tiempos originales;
no se excluyeron semillas ni se alteró el análisis de costos.</p>
<h2>Candidatas para el valor de la hora</h2><p>Algoritmo elegido por el criterio normalizado del protocolo para el estudio posterior:
<strong>{result['selected_algorithm_for_later_sensitivity'].upper()}</strong>. No se ejecutó el barrido de sensibilidad.</p>
<p>Entre {result['candidate_count_rotation_only']} tours distintos encontrados, revaluados bajo cada escenario,
el menor costo conocido a la referencia de {reference['hour_value_eur_per_hour']:.8f} EUR/h es
{reference['best_known_cost_eur']:.4f} EUR. Duración {reference['duration_hours']:.4f} h,
combustible {reference['fuel_eur']:.4f} EUR y peajes {reference['toll_eur']:.4f} EUR.</p>
<details><summary>Tour candidato cerrado en la referencia</summary><p>{escape(route)}</p></details>
<p>Estos son resultados de búsqueda sobre una ruta PTV por par, no un certificado de óptimo global ni una comparación
de alternativas rápidas/libres entre los mismos extremos. La revisión oficial de tarifas sigue pendiente por acuerdo.</p>
<p><a href="comparison.json">Comparación completa</a> · <a href="runs.csv">Corridas y desglose</a> ·
<a href="statistical_tests.csv">Pruebas estadísticas</a> · <a href="candidate_routes.json">Rutas candidatas</a> ·
<a href="../audit.json">Auditoría de ejecución</a></p></html>''', encoding='utf-8')


def verify_report(root, protocol_path, output):
    freeze = load_json(output / 'comparison_freeze.json')
    for name, expected in freeze['sha256'].items():
        if file_hash(output / name) != expected:
            raise ValueError('Reporte o exportación modificada: '+name)
    if file_hash(output / 'comparison_code_snapshot.py') != freeze['analysis_code_sha256']:
        raise ValueError('La copia del código de análisis cambió')
    cfg, _, rows, audit = audit_inputs(root, protocol_path)
    if freeze['source_run_sha256'] != audit['run_sha256']:
        raise ValueError('Los resultados fuente ya no corresponden al reporte')
    summaries, tests = summaries_and_tests(cfg, rows)
    saved = load_json(output / 'comparison.json')
    if saved['summaries'] != summaries or saved['statistical_tests'] != tests:
        raise ValueError('Las estadísticas no se reproducen con los resultados originales')
    for name, expected in load_json(output / 'exports.json')['sha256'].items():
        if file_hash(name) != expected:
            raise ValueError('Exportación ACO/GA modificada: '+name)
    return {'status':'COMPARISON_AND_EXPORTS_VERIFIED', 'final_runs':180,
            'final_evaluations':3600000, 'statistics_reproduced':True, 'new_optimizer_runs':0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collection', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--protocol', type=Path, default=Path('configs/tsp_protocol.yaml'))
    parser.add_argument('--output', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    output = args.output or args.collection/'comparison'
    if args.verify_only:
        print(json.dumps(verify_report(args.collection, args.protocol, output), ensure_ascii=False))
        return
    result = compare(args.collection, args.protocol, output)
    print(json.dumps({k:result[k] for k in ('status','final_run_count','summaries','statistical_tests','selected_algorithm_for_later_sensitivity')},ensure_ascii=False))


if __name__ == '__main__':
    main()
