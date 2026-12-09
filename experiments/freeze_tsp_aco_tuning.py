"""Revisa el ajuste completo y guarda su selección antes de las corridas finales."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from html import escape
import json
import math
from pathlib import Path
import re

import numpy as np

from experiments.tune_tsp_aco_protocol import (
    DEFAULT_OUTPUT, PARAMETER_ORDER, configurations, rank_configurations, review_run,
)
from src.tsp.economic_dataset import load_economic_problem
from src.tsp.etl.ptv_collection import atomic_json, digest, load_json
from src.tsp.protocol import load_protocol
from src.tsp.ptv_economic_bundle import file_hash, verify_freeze


def review(output, cfg):
    if (output / 'run.lock').exists():
        raise ValueError('El ajuste sigue en ejecución; no congelar una selección parcial')
    contract, saved = load_json(output / 'contract.json'), load_json(output / 'summary.json')
    tuning = cfg['aco_tuning']
    options, seeds, budget = configurations(tuning), tuning['seeds'], tuning['objective_budget_each']
    if (contract['dataset_freeze_sha256'] != cfg['dataset_freeze_sha256']
            or contract['dataset'] != cfg['dataset']
            or contract['hour_reference_sha256'] != cfg['hour_reference_sha256']
            or contract['hour_value_eur_per_hour'] != tuning['hour_value']
            or contract['tuning_seeds'] != seeds or contract['budget_each'] != budget
            or contract['configurations'] != options or contract['excluded_final_seeds'] != cfg['seeds']):
        raise ValueError('El contrato del ajuste difiere del protocolo actual')
    for path, expected in contract['code_sha256'].items():
        if file_hash(path) != expected or file_hash(output / 'code_snapshot' / path) != expected:
            raise ValueError('Código actual o copia de reproducción incompatible con el ajuste')
    problem = load_economic_problem(cfg['dataset'], tuning['hour_value'])
    matrix = problem.cost_matrix_eur
    if digest(matrix.tolist()) != contract['matrix_sha256']:
        raise ValueError('El ajuste utilizó otra matriz efectiva')
    records = [load_json(p) for p in sorted((output / 'runs').glob('*.json'))]
    for row in records:
        if row['parameters'] not in options or row['seed'] not in seeds:
            raise ValueError('Corrida ajena al ajuste')
        review_run(row, problem, row['parameters'], row['seed'], budget, digest(contract))
        tour = row['route_indices']
        total = sum(matrix[a, b] for a, b in zip(tour, tour[1:] + tour[:1]))
        if not math.isclose(total, row['best_cost_eur'], rel_tol=0, abs_tol=1e-8):
            raise ValueError('La suma independiente de 47 arcos no reproduce el costo')
    ranked = rank_configurations(records, options, seeds, budget)
    winner = {k: ranked[0][k] for k in (*PARAMETER_ORDER, 'q', 'tau0')}
    if (saved['status'] != 'COMPLETE_REVIEWED' or saved['ranking'] != ranked
            or saved['selected_parameters'] != winner or saved['contract_sha256'] != digest(contract)
            or saved['run_count'] != len(records)
            or saved['objective_evaluations_total'] != budget * len(records)):
        raise ValueError('La selección guardada no reproduce la revisión')
    verify_freeze(Path(cfg['dataset']))
    return records, ranked, winner, contract


def plot_review(output, records, ranked, budget):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(14, 5), constrained_layout=True)
    labels, costs = [], []
    x = np.arange(1, budget+1, 25)
    x = np.unique(np.append(x, budget))
    for rank, item in enumerate(ranked):
        params = {k: item[k] for k in (*PARAMETER_ORDER, 'q', 'tau0')}
        group = [r for r in records if r['parameters'] == params]
        label = f"ants={item['n_ants']}, beta={item['beta']:g}, rho={item['rho']:g}"
        labels.append(label)
        costs.append([r['best_cost_eur'] for r in group])
        curves = []
        for row in group:
            history = row['convergence']
            positions = np.searchsorted([p['evaluations'] for p in history], x, side='right')-1
            curves.append(np.array([p['best_cost_eur'] for p in history])[positions])
        q1, med, q3 = np.quantile(curves, [0.25, 0.5, 0.75], axis=0)
        line, = axes[1].step(x, med, where='post', label=label, linewidth=2 if rank == 0 else 1)
        if rank == 0:
            axes[1].fill_between(x, q1, q3, step='post', alpha=0.15, color=line.get_color())
    axes[0].boxplot(costs, orientation='horizontal', tick_labels=labels, showmeans=True)
    axes[0].invert_yaxis()
    axes[0].set(xlabel='Costo final (EUR)', title='Cinco semillas por configuración; orden por criterio de selección')
    axes[1].set(xlabel='Evaluaciones completas de tour', ylabel='Mejor costo conocido (EUR)',
                title='Mediana de convergencia; banda IQR de la configuración elegida')
    axes[1].legend(fontsize=7)
    fig.savefig(output / 'tuning_review.png', dpi=150)
    plt.close(fig)


def publish(protocol_path, output):
    cfg = load_protocol(protocol_path)
    records, ranked, winner, contract = review(output, cfg)
    if cfg['aco_tuning']['selected_parameters'] is not None:
        raise ValueError('Ya hay parámetros elegidos; conservar la selección anterior y revisar antes de sustituirla')
    plot_review(output, records, ranked, contract['budget_each'])
    review_data = {'status': 'INDEPENDENT_REVIEW_PASSED', 'run_count': len(records),
        'evaluations_total': len(records)*contract['budget_each'], 'unique_tuning_seeds': contract['tuning_seeds'],
        'tour_arc_sums_verified': True, 'component_breakdowns_verified': True, 'all_budgets_exact': True,
        'source_and_matrix_hashes_verified': True, 'selected_only_with_tuning_seeds': True,
        'median_margin_vs_runner_up_eur': ranked[1]['median_final_cost_eur']-ranked[0]['median_final_cost_eur'],
        'selected_parameters': winner, 'final_experiments_run': False}
    incident = load_json(output / 'execution_incidents.json') if (output / 'execution_incidents.json').exists() else None
    if incident:
        for name, expected in incident['recovered_run_sha256'].items():
            if file_hash(output / 'runs' / name) != expected:
                raise ValueError('Una corrida recuperada fue reemplazada')
        review_data['recovered_runs_unchanged'] = True
        review_data['discarded_partial_computation_evaluations_unknown'] = incident['unpersisted_partial_run_evaluations_unknown']
    atomic_json(output / 'review.json', review_data)
    headers = ['Puesto', 'Hormigas', 'α', 'β', 'ρ', 'Mediana €', 'Media €', 'Desv. muestral €', 'Mínimo €', 'Máximo €']
    rows = ''.join('<tr>'+''.join(f'<td>{escape(str(v))}</td>' for v in [i, r['n_ants'], r['alpha'], r['beta'], r['rho'],
        *(f'{r[k]:.4f}' for k in ('median_final_cost_eur', 'mean_final_cost_eur', 'sample_std_eur', 'min_final_cost_eur', 'max_final_cost_eur'))])+'</tr>'
        for i, r in enumerate(ranked, 1))
    (output / 'review.html').write_text(f'''<!doctype html><html lang="es"><meta charset="utf-8"><title>Ajuste ACO</title>
<style>body{{font:16px/1.5 system-ui;max-width:1200px;margin:35px auto;padding:0 20px;color:#203343}}table{{border-collapse:collapse}}th,td{{padding:9px;border-bottom:1px solid #ccc;text-align:right}}tbody tr:first-child{{background:#e3f1e8}}img{{width:100%}}</style>
<h1>Ajuste ACO a la referencia SMI 2026</h1>
<p>v = {contract['hour_value_eur_per_hour']:.12f} EUR/h; ocho configuraciones, semillas 100–104,
3.000 evaluaciones por corrida: 40 corridas y 120.000 evaluaciones completas de tour.</p>
<p>Elegidos: <code>{escape(json.dumps(winner))}</code>. Criterio fijado antes de ejecutar: menor mediana;
desempate por media y después por (n_ants, alpha, beta, rho). Q=tau0=1 en toda la malla.</p>
<table><thead><tr>{''.join('<th>'+h+'</th>' for h in headers)}</tr></thead><tbody>{rows}</tbody></table>
<p>Diferencia de medianas frente a la segunda configuración: {review_data['median_margin_vs_runner_up_eur']:.4f} EUR.
Las cinco semillas sirven para ajustar; no demuestran superioridad estadística o un óptimo global.</p>
<img src="tuning_review.png" alt="Distribución de costos finales y convergencia por evaluaciones">
<p>Verificados tours cerrados de 47 arcos, desglose, suma independiente de costos, presupuesto exacto,
semillas separadas y hashes. Se conservan todos los resultados, el protocolo anterior, versiones, estado Git
y copia del código. Las semillas finales 0–29 no se utilizaron. Los peajes conservan los supuestos aceptados.</p>
<p>{'Hubo una interrupción después de 20 corridas guardadas, recuperadas sin cambios. Las 120.000 evaluaciones corresponden a las 40 corridas completas; puede haber trabajo parcial descartado de la corrida interrumpida cuyo contador no quedó persistido.' if incident else 'Sin incidentes de ejecución registrados.'}</p>
<p><a href="ranking.csv">Clasificación</a> · <a href="summary.json">Resultados completos</a> ·
<a href="review.json">Auditoría</a> · <a href="protocol_before.yaml">Protocolo antes del ajuste</a> ·
<a href="provenance.json">Procedencia de la ejecución</a></p></html>''', encoding='utf-8')
    protected = [output / name for name in ('contract.json', 'summary.json', 'ranking.csv', 'provenance.json',
                 'protocol_before.yaml', 'effective_protocol_before.json', 'review.json')]
    protected += sorted((output / 'runs').glob('*.json'))
    protected += sorted((output / 'code_snapshot').rglob('*.py'))
    if incident:
        protected.append(output / 'execution_incidents.json')
    artifact = output / 'selection.json'
    if artifact.exists():
        raise ValueError('Ya existe una selección congelada; no reemplazar')
    selection = {'schema_version': 1, 'status': 'SELECTED_BEFORE_FINAL_RUNS', 'selected_parameters': winner,
        'dataset_freeze_sha256': cfg['dataset_freeze_sha256'], 'hour_reference_sha256': cfg['hour_reference_sha256'],
        'hour_value_eur_per_hour': contract['hour_value_eur_per_hour'], 'contract_sha256': digest(contract),
        'selection_rule': contract['selection'], 'tuning_seeds': contract['tuning_seeds'],
        'budget_each': contract['budget_each'], 'expected_final_seeds': contract['excluded_final_seeds'],
        'final_experiments_run': False, 'selected_at_utc': datetime.now(timezone.utc).isoformat(),
        'evidence_sha256': {str(p.relative_to(output)): file_hash(p) for p in protected}}
    atomic_json(artifact, selection)
    text = protocol_path.read_text(encoding='utf-8')
    replacement = ('  selected_parameters: '+json.dumps(winner)+'\n'
                   '  selection_artifact: '+artifact.as_posix()+'\n'
                   '  selection_artifact_sha256: '+file_hash(artifact))
    updated, count = re.subn(r'^  selected_parameters: null[^\n]*', lambda _: replacement, text, flags=re.M)
    if count != 1:
        raise ValueError('No se encontró la selección vacía esperada; no modificar el protocolo')
    updated = re.sub(r'^status: .*$', 'status: aco_tuned_ready_for_final_runs', updated, count=1, flags=re.M)
    temp = protocol_path.with_suffix('.yaml.tmp')
    temp.write_text(updated, encoding='utf-8')
    temp.replace(protocol_path)
    atomic_json(output / 'protocol_update_receipt.json', {'protocol_path': str(protocol_path),
        'protocol_after_sha256': file_hash(protocol_path), 'selection_sha256': file_hash(artifact),
        'selected_parameters': winner, 'final_experiments_run': False})
    return review_data


def verify_selection(cfg):
    tuning = cfg['aco_tuning']
    artifact = Path(tuning['selection_artifact'])
    if file_hash(artifact) != tuning['selection_artifact_sha256']:
        raise ValueError('La selección ACO congelada cambió')
    data = load_json(artifact)
    if (data['status'] != 'SELECTED_BEFORE_FINAL_RUNS' or data['selected_parameters'] != tuning['selected_parameters']
            or data['dataset_freeze_sha256'] != cfg['dataset_freeze_sha256']
            or data['hour_reference_sha256'] != cfg['hour_reference_sha256']
            or data['tuning_seeds'] != tuning['seeds'] or data['expected_final_seeds'] != cfg['seeds']
            or data['budget_each'] != tuning['objective_budget_each']):
        raise ValueError('El protocolo no corresponde al ajuste ACO congelado')
    for path, expected in data['evidence_sha256'].items():
        if file_hash(artifact.parent / path) != expected:
            raise ValueError('Evidencia del ajuste ACO modificada: '+path)
    contract = load_json(artifact.parent / 'contract.json')
    if (digest(contract) != data['contract_sha256'] or configurations(tuning) != contract['configurations']
            or tuning['hour_value'] != data['hour_value_eur_per_hour']):
        raise ValueError('La malla o la referencia del ajuste cambió')
    for path, expected in contract['code_sha256'].items():
        if file_hash(path) != expected:
            raise ValueError('El código usado en el ajuste ACO cambió: '+path)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--protocol', type=Path, default=Path('configs/tsp_protocol.yaml'))
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    print(json.dumps(publish(args.protocol, args.output), ensure_ascii=False))


if __name__ == '__main__':
    main()
