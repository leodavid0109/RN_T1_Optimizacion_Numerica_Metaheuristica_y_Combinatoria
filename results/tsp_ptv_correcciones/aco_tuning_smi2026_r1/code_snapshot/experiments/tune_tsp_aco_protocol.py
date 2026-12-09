"""Ajuste ACO reanudable: semillas separadas, presupuesto común y selección predefinida.

No ejecuta corridas finales. Cada resultado se guarda antes de iniciar el siguiente.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from importlib.metadata import version
from itertools import product
import json
import math
from pathlib import Path
import platform
import shutil
from statistics import mean, median, stdev
import subprocess
from time import perf_counter

import numpy as np

from src.tsp import AntSystem
from src.tsp.economic_dataset import load_economic_problem
from src.tsp.etl.ptv_collection import atomic_json, digest, load_json
from src.tsp.protocol import load_protocol
from src.tsp.ptv_economic_bundle import file_hash, verify_freeze, write_rows

DEFAULT_OUTPUT = Path('results/tsp_ptv_correcciones/aco_tuning_smi2026_r1')
PARAMETER_ORDER = ('n_ants', 'alpha', 'beta', 'rho')
SELECTION = 'median_final_cost_then_mean_then_lexicographic_parameters'


def now():
    return datetime.now(timezone.utc).isoformat()


def configurations(tuning):
    if tuning['selection'] != SELECTION:
        raise ValueError('Criterio de selección no implementado')
    grid = tuning['grid']
    if set(grid) != set(PARAMETER_ORDER):
        raise ValueError('La malla debe definir n_ants, alpha, beta y rho')
    options = [{**dict(zip(PARAMETER_ORDER, values)), **tuning['fixed']}
               for values in product(*(grid[k] for k in PARAMETER_ORDER))]
    if not options or len({digest(p) for p in options}) != len(options):
        raise ValueError('Configuraciones vacías o repetidas')
    return sorted(options, key=lambda p: tuple(p[k] for k in PARAMETER_ORDER))


def review_run(row, problem, parameters, seed, budget, contract_id):
    if (row['contract_sha256'] != contract_id or row['parameters'] != parameters
            or row['seed'] != seed or row['objective_evaluations'] != budget
            or row['budget_requested'] != budget or row['stop_reason'] != 'presupuesto_agotado'):
        raise ValueError('El resultado no corresponde al caso o presupuesto del ajuste')
    route = tuple(row['route_indices'])
    breakdown = problem.evaluate_route(route)
    for key, expected in asdict(breakdown).items():
        if key == 'selected_alternative_ids':
            continue
        actual = row['breakdown'][key]
        if key == 'closed_route':
            if tuple(actual) != expected:
                raise ValueError('El tour no se cierra correctamente')
        elif not math.isclose(actual, expected, rel_tol=0, abs_tol=1e-8):
            raise ValueError(f'Desglose inconsistente: {key}')
    if not math.isclose(row['best_cost_eur'], breakdown.total_cost_eur, rel_tol=0, abs_tol=1e-8):
        raise ValueError('El costo no reproduce la ruta guardada')
    history = row['convergence']
    counts = [h['evaluations'] for h in history]
    costs = [h['best_cost_eur'] for h in history]
    if (not history or counts[0] != 1 or counts != sorted(set(counts)) or counts[-1] > budget
            or any(not math.isfinite(c) or c < 0 for c in costs)
            or any(b > a for a, b in zip(costs, costs[1:]))
            or costs[-1] != row['best_cost_eur']):
        raise ValueError('Convergencia inválida')
    if not math.isfinite(row['runtime_seconds']) or row['runtime_seconds'] < 0:
        raise ValueError('Duración inválida')


def rank_configurations(records, options, seeds, budget):
    summaries = []
    for parameters in options:
        group = [r for r in records if r['parameters'] == parameters]
        if len(group) != len(seeds) or {r['seed'] for r in group} != set(seeds):
            raise ValueError('Faltan semillas o hay duplicados; no seleccionar parámetros')
        costs = [r['best_cost_eur'] for r in group]
        if any(not math.isfinite(c) or c < 0 for c in costs):
            raise ValueError('Costo no finito o negativo')
        summaries.append({**parameters, 'runs': len(group), 'evaluations_each': budget,
            'median_final_cost_eur': median(costs), 'mean_final_cost_eur': mean(costs),
            'sample_std_eur': stdev(costs) if len(costs) > 1 else 0.0,
            'min_final_cost_eur': min(costs), 'max_final_cost_eur': max(costs),
            'median_runtime_seconds': median(r['runtime_seconds'] for r in group),
            'total_runtime_seconds': sum(r['runtime_seconds'] for r in group)})
    if len(records) != len(options) * len(seeds):
        raise ValueError('Hay resultados ajenos a la malla')
    return sorted(summaries, key=lambda r: (r['median_final_cost_eur'], r['mean_final_cost_eur'],
                                           *(r[k] for k in PARAMETER_ORDER)))


def provenance(code_files):
    def git(*args):
        result = subprocess.run(['git', *args], capture_output=True, text=True, encoding='utf-8', errors='replace')
        return result.stdout.strip() if result.returncode == 0 else None
    packages = {}
    for name in ('numpy', 'PyYAML', 'pandas', 'scipy', 'matplotlib'):
        try:
            packages[name] = version(name)
        except Exception:
            packages[name] = None
    return {'created_at_utc': now(), 'python': platform.python_version(), 'platform': platform.platform(),
            'packages': packages, 'git_commit': git('rev-parse', 'HEAD'),
            'git_branch': git('branch', '--show-current'),
            'git_status_porcelain': git('status', '--porcelain', '--untracked-files=normal'),
            'code_sha256': {str(p): file_hash(p) for p in code_files}, 'credentials_included': False}


def execute(protocol_path, output, *, resume=False, execute_jobs=True):
    cfg = load_protocol(protocol_path)
    tuning = cfg['aco_tuning']
    options, seeds = configurations(tuning), tuning['seeds']
    if not seeds or len(set(seeds)) != len(seeds) or set(seeds) & set(cfg['seeds']):
        raise ValueError('Semillas de ajuste vacías, repetidas o compartidas con las finales')
    budget, hour = tuning['objective_budget_each'], tuning['hour_value']
    problem = load_economic_problem(cfg['dataset'], hour)
    code_files = sorted(set([Path(__file__).relative_to(Path.cwd()) if Path(__file__).is_absolute() else Path(__file__),
                             Path('src/config.py'), *Path('src/tsp').rglob('*.py')]))
    contract = {'schema_version': 1, 'dataset': cfg['dataset'], 'dataset_freeze_sha256': cfg['dataset_freeze_sha256'],
        'hour_reference_sha256': cfg['hour_reference_sha256'], 'hour_value_eur_per_hour': hour,
        'matrix_sha256': digest(problem.cost_matrix_eur.tolist()), 'tuning_seeds': seeds,
        'excluded_final_seeds': cfg['seeds'], 'budget_each': budget, 'configurations': options,
        'selection': tuning['selection'], 'code_sha256': {str(p): file_hash(p) for p in code_files}}
    contract_id = digest(contract)
    if output.exists():
        if not resume or load_json(output / 'contract.json') != contract:
            raise ValueError('El destino existe; reanudar solo con el mismo contrato y código')
    else:
        output.mkdir(parents=True)
        atomic_json(output / 'contract.json', contract)
        shutil.copyfile(protocol_path, output / 'protocol_before.yaml')
        atomic_json(output / 'effective_protocol_before.json', cfg)
        atomic_json(output / 'provenance.json', provenance(code_files))
        for path in code_files:
            target = output / 'code_snapshot' / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    lock = output / 'run.lock'
    with lock.open('x', encoding='utf-8') as stream:
        stream.write(now())
    records = []
    total = len(options) * len(seeds)
    try:
        jobs = output / 'runs'
        jobs.mkdir(exist_ok=True)
        for parameters in options:
            for seed in seeds:
                job_id = digest(parameters)[:16] + f'_seed_{seed}'
                target = jobs / (job_id + '.json')
                reused = target.exists()
                if reused:
                    row = load_json(target)
                else:
                    if not execute_jobs:
                        raise ValueError('El ajuste está incompleto; falta ' + job_id)
                    started = perf_counter()
                    result = AntSystem().run(problem, seed=seed, budget=budget, **parameters)
                    row = {'job_id': job_id, 'contract_sha256': contract_id, 'parameters': parameters, 'seed': seed,
                        'budget_requested': budget, 'objective_evaluations': result.objective_evaluations,
                        'hour_value_eur_per_hour': hour, 'best_cost_eur': result.best_cost_eur,
                        'route_indices': list(result.best_route),
                        'route_city_ids': [problem.cities[i].city_id for i in result.best_route],
                        'breakdown': asdict(result.best_breakdown), 'runtime_seconds': perf_counter()-started,
                        'stop_reason': result.stop_reason,
                        'convergence': [asdict(p) for p in result.history]}
                    review_run(row, problem, parameters, seed, budget, contract_id)
                    atomic_json(target, row)
                review_run(row, problem, parameters, seed, budget, contract_id)
                records.append(row)
                atomic_json(output / 'progress.json', {'status': 'running', 'completed': len(records), 'expected': total,
                    'objective_evaluations_saved': sum(r['objective_evaluations'] for r in records), 'updated_at_utc': now()})
                print(json.dumps({'completed': len(records), 'expected': total, 'seed': seed, 'parameters': parameters,
                    'cost_eur': row['best_cost_eur'], 'runtime_seconds': row['runtime_seconds'], 'reused': reused}), flush=True)
        expected_ids = {r['job_id'] + '.json' for r in records}
        if {p.name for p in jobs.glob('*.json')} != expected_ids:
            raise ValueError('El directorio contiene corridas ajenas al ajuste')
        ranked = rank_configurations(records, options, seeds, budget)
        winner = {k: ranked[0][k] for k in (*PARAMETER_ORDER, 'q', 'tau0')}
        verify_freeze(Path(cfg['dataset']))
        if any(file_hash(p) != h for p, h in contract['code_sha256'].items()):
            raise ValueError('El código cambió durante el ajuste')
        summary = {'schema_version': 1, 'status': 'COMPLETE_REVIEWED', 'contract_sha256': contract_id,
            'hour_value_eur_per_hour': hour, 'configuration_count': len(options), 'seeds': seeds,
            'run_count': len(records), 'objective_evaluations_total': sum(r['objective_evaluations'] for r in records),
            'selected_parameters': winner, 'ranking': ranked, 'selection_rule': tuning['selection'],
            'all_tours_valid_closed': True, 'all_budgets_exact': True, 'final_seed_overlap': False,
            'dataset_unchanged': True, 'final_experiments_run': False,
            'scope': problem.scope, 'summed_run_seconds': sum(r['runtime_seconds'] for r in records)}
        atomic_json(output / 'summary.json', summary)
        write_rows(output / 'ranking.csv', ranked)
        atomic_json(output / 'progress.json', {'status': 'COMPLETE_REVIEWED', 'completed': total, 'expected': total,
            'objective_evaluations_saved': summary['objective_evaluations_total'], 'updated_at_utc': now()})
        return summary
    finally:
        lock.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--protocol', type=Path, default=Path('configs/tsp_protocol.yaml'))
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args(argv)
    result = execute(args.protocol, args.output, resume=args.resume or args.verify_only, execute_jobs=not args.verify_only)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
