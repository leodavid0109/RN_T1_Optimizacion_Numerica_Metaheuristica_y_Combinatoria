"""Corridas finales reanudables ACO/GA: mismo protocolo, componentes y presupuesto.

Las corridas son procesos independientes. Se registra tiempo CPU además del
tiempo transcurrido, que está afectado por la ejecución concurrente.
"""
from __future__ import annotations

import os
for _variable in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
    os.environ[_variable] = '1'

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import shutil
from time import perf_counter, process_time

from experiments.freeze_tsp_aco_tuning import verify_selection
from experiments.tune_tsp_aco_protocol import provenance
from src.tsp import AntSystem, GeneticAlgorithm, NearestNeighbor, NearestNeighborTwoOpt
from src.tsp.economic_dataset import load_economic_problem
from src.tsp.etl.ptv_collection import atomic_json, digest, load_json
from src.tsp.protocol import load_protocol
from src.tsp.ptv_economic_bundle import file_hash, verify_freeze

DEFAULT_OUTPUT = Path('results/tsp_ptv_correcciones/final_smi2026_r1')
ALGORITHMS = {'aco': AntSystem, 'ga': GeneticAlgorithm, 'nn': NearestNeighbor, 'nn_2opt': NearestNeighborTwoOpt}
_PROBLEMS = {}


def tasks_for_protocol(cfg):
    tasks = []
    # Intercalar métodos y escenarios; ninguna semilla final se usa para ajustar.
    for seed in cfg['seeds']:
        for scenario, hour in enumerate(cfg['hour_values']):
            for algorithm in cfg['algorithms']:
                parameters = cfg['aco_tuning']['selected_parameters'] if algorithm == 'aco' else cfg['ga']
                tasks.append(dict(job_id=f'{algorithm}_scenario_{scenario}_seed_{seed:02d}', role='final',
                    algorithm=algorithm, scenario=scenario, seed=seed, hour_value_eur_per_hour=hour,
                    parameters=parameters, budget_requested=cfg['objective_budget_each']))
    for scenario, hour in enumerate(cfg['hour_values']):
        for algorithm in cfg['baselines']:
            tasks.append(dict(job_id=f'{algorithm}_scenario_{scenario}_seed_00', role='baseline',
                algorithm=algorithm, scenario=scenario, seed=cfg['seeds'][0], hour_value_eur_per_hour=hour,
                parameters={}, budget_requested=cfg['objective_budget_each']))
    return tasks


def init_worker(cfg):
    global _PROBLEMS
    _PROBLEMS = {i: load_economic_problem(cfg['dataset'], hour) for i, hour in enumerate(cfg['hour_values'])}


def worker(task, contract_id, session_id, workers):
    problem = _PROBLEMS[task['scenario']]
    started, cpu_started = perf_counter(), process_time()
    result = ALGORITHMS[task['algorithm']]().run(problem, seed=task['seed'], budget=task['budget_requested'], **task['parameters'])
    cpu, elapsed = process_time()-cpu_started, perf_counter()-started
    route = result.best_route
    return {**task, 'contract_sha256': contract_id, 'execution_session': session_id, 'concurrent_workers': workers,
        'objective_evaluations': result.objective_evaluations, 'stop_reason': result.stop_reason,
        'best_cost_eur': result.best_cost_eur, 'route_indices': list(route),
        'tour_city_ids': [problem.cities[i].city_id for i in route],
        'closed_tour_city_ids': [problem.cities[i].city_id for i in route + (route[0],)],
        'breakdown': asdict(result.best_breakdown), 'runtime_seconds': elapsed, 'runtime_cpu_seconds': cpu,
        'worker_pid': os.getpid(), 'convergence': [asdict(p) for p in result.history]}


def validate_result(row, task, problem, contract_id):
    if row['contract_sha256'] != contract_id or any(row[k] != value for k, value in task.items()):
        raise ValueError('Resultado ajeno al contrato, semilla, escenario o parámetros')
    evaluations, budget = row['objective_evaluations'], task['budget_requested']
    if (type(evaluations) is not int or not 1 <= evaluations <= budget
            or (task['role'] == 'final' and (evaluations != budget or row['stop_reason'] != 'presupuesto_agotado'))):
        raise ValueError('No se respetó el presupuesto de evaluaciones')
    route = problem.validate_route(row['route_indices'])
    checked = asdict(problem.evaluate_route(route))
    for key, value in checked.items():
        actual = row['breakdown'][key]
        if isinstance(value, tuple):
            if tuple(actual) != value:
                raise ValueError('Cierre o alternativas inconsistentes')
        elif not math.isclose(actual, value, rel_tol=0, abs_tol=1e-8):
            raise ValueError('Desglose de costos inconsistente: '+key)
    matrix = problem.cost_matrix_eur
    independently_summed = sum(matrix[a, b] for a, b in zip(route, route[1:] + route[:1]))
    if not math.isclose(independently_summed, row['best_cost_eur'], rel_tol=0, abs_tol=1e-8):
        raise ValueError('La suma de arcos no reproduce el costo final')
    cities = [problem.cities[i].city_id for i in route]
    if row['tour_city_ids'] != cities or row['closed_tour_city_ids'] != cities + cities[:1]:
        raise ValueError('Identificadores de ciudades incompatibles con los índices')
    history = row['convergence']
    counts = [p['evaluations'] for p in history]
    values = [p['best_cost_eur'] for p in history]
    if (not history or counts[0] != 1 or counts != sorted(set(counts)) or counts[-1] > evaluations
            or any(not math.isfinite(v) or v < 0 for v in values)
            or any(b > a for a, b in zip(values, values[1:])) or values[-1] != row['best_cost_eur']):
        raise ValueError('Historial de convergencia inválido')
    if any(not math.isfinite(row[k]) or row[k] < 0 for k in ('runtime_seconds', 'runtime_cpu_seconds')):
        raise ValueError('Medición de tiempo inválida')


def make_contract(cfg, protocol_path, code_files):
    return {'schema_version': 1, 'effective_protocol': cfg, 'protocol_sha256': file_hash(protocol_path),
        'dataset_freeze_sha256': cfg['dataset_freeze_sha256'],
        'aco_selection_sha256': cfg['aco_tuning']['selection_artifact_sha256'],
        'tasks': tasks_for_protocol(cfg), 'code_sha256': {str(p): file_hash(p) for p in code_files}}


def execute(protocol_path, output, workers, *, resume=False, verify_only=False):
    cfg = load_protocol(protocol_path)
    verify_selection(cfg)
    tuning_contract = load_json(Path(cfg['aco_tuning']['selection_artifact']).parent / 'contract.json')
    files = sorted({Path(p) for p in tuning_contract['code_sha256']} | {
        Path('experiments/run_tsp_final_comparison.py'), Path('experiments/freeze_tsp_aco_tuning.py')})
    contract = make_contract(cfg, protocol_path, files)
    contract_id = digest(contract)
    tasks = contract['tasks']
    if len([t for t in tasks if t['role'] == 'final']) != 180:
        raise ValueError('Se requieren 180 corridas finales: dos algoritmos, tres escenarios, 30 semillas')
    if output.exists():
        if not resume or load_json(output / 'contract.json') != contract:
            raise ValueError('El destino existe: reanudar solo con el mismo protocolo, código y datos')
    else:
        if verify_only:
            raise ValueError('No hay resultados para verificar')
        output.mkdir(parents=True)
        atomic_json(output / 'contract.json', contract)
        atomic_json(output / 'provenance.json', provenance(files))
        atomic_json(output / 'effective_protocol.json', cfg)
        shutil.copyfile(protocol_path, output / 'protocol.yaml')
        for path in files:
            target = output / 'code_snapshot' / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    lock = output / 'run.lock'
    with lock.open('x', encoding='utf-8') as stream:
        json.dump({'pid': os.getpid(), 'created_at_utc': datetime.now(timezone.utc).isoformat()}, stream)
    started = perf_counter()
    session_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    sessions = output / 'sessions'
    sessions.mkdir(exist_ok=True)
    atomic_json(sessions / (session_id + '.json'), {'pid': os.getpid(), 'workers': workers, 'verify_only': verify_only,
        'thread_limits': {k: os.environ[k] for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS')},
        'started_at_utc': datetime.now(timezone.utc).isoformat()})
    records = {}
    try:
        jobs = output / 'runs'
        jobs.mkdir(exist_ok=True)
        problems = {i: load_economic_problem(cfg['dataset'], v) for i, v in enumerate(cfg['hour_values'])}
        for task in tasks:
            path = jobs / (task['job_id'] + '.json')
            if path.exists():
                row = load_json(path)
                validate_result(row, task, problems[task['scenario']], contract_id)
                records[task['job_id']] = row
        pending = [t for t in tasks if t['job_id'] not in records]
        print(json.dumps({'status': 'prepared', 'saved': len(records), 'pending': len(pending), 'workers': workers}), flush=True)
        def progress():
            atomic_json(output / 'progress.json', {'status': 'running', 'completed': len(records), 'expected': len(tasks),
                'final_completed': sum(r['role'] == 'final' for r in records.values()), 'final_expected': 180,
                'final_evaluations_saved': sum(r['objective_evaluations'] for r in records.values() if r['role'] == 'final'),
                'updated_at_utc': datetime.now(timezone.utc).isoformat()})
        progress()
        if pending:
            if verify_only:
                raise ValueError('Colección incompleta: faltan '+str(len(pending))+' corridas')
            with ProcessPoolExecutor(max_workers=workers, initializer=init_worker, initargs=(cfg,)) as executor:
                futures = {executor.submit(worker, task, contract_id, session_id, workers): task for task in pending}
                for future in as_completed(futures):
                    task = futures[future]
                    row = future.result()
                    validate_result(row, task, problems[task['scenario']], contract_id)
                    atomic_json(jobs / (task['job_id'] + '.json'), row)
                    records[task['job_id']] = row
                    progress()
                    print(json.dumps({'completed': len(records), 'expected': len(tasks), 'job': task['job_id'],
                        'cost_eur': row['best_cost_eur'], 'evaluations': row['objective_evaluations'],
                        'seconds': row['runtime_seconds'], 'cpu_seconds': row['runtime_cpu_seconds']}), flush=True)
        if {p.stem for p in jobs.glob('*.json')} != {t['job_id'] for t in tasks}:
            raise ValueError('Hay corridas duplicadas o ajenas al protocolo')
        verify_freeze(Path(cfg['dataset']))
        verify_selection(cfg)
        if file_hash(protocol_path) != contract['protocol_sha256'] or any(file_hash(p) != h for p, h in contract['code_sha256'].items()):
            raise ValueError('Protocolo o código modificado durante la ejecución')
        ordered = [records[t['job_id']] for t in tasks]
        audit = {'status': 'FINAL_RUNS_COMPLETE_VERIFIED', 'contract_sha256': contract_id,
            'run_count': len(ordered), 'final_run_count': 180, 'baseline_run_count': len(ordered)-180,
            'final_evaluations_total': sum(r['objective_evaluations'] for r in ordered if r['role'] == 'final'),
            'seeds_per_algorithm_per_scenario': cfg['seeds'], 'budget_each_final': cfg['objective_budget_each'],
            'hour_values': cfg['hour_values'], 'all_tours_and_breakdowns_valid': True,
            'all_final_budgets_exact': True, 'no_duplicate_jobs': True, 'dataset_unchanged': True,
            'aco_selection_unchanged': True, 'protocol_unchanged': True,
            'workers': workers, 'wall_times_are_parallel_observations': True,
            'runtime_comparison_primary': 'process_cpu_seconds',
            'this_session_seconds': perf_counter()-started,
            'run_sha256': {t['job_id']: file_hash(jobs / (t['job_id']+'.json')) for t in tasks}}
        atomic_json(output / 'audit.json', audit)
        atomic_json(output / 'progress.json', {k: v for k, v in audit.items() if k != 'run_sha256'})
        return audit
    finally:
        lock.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--protocol', type=Path, default=Path('configs/tsp_protocol.yaml'))
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--workers', type=int, default=min(8, max(1, (os.process_cpu_count() or 2)-2)))
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    if args.workers < 1:
        parser.error('--workers debe ser positivo')
    result = execute(args.protocol, args.output, args.workers, resume=args.resume or args.verify_only, verify_only=args.verify_only)
    print(json.dumps({k: v for k, v in result.items() if k != 'run_sha256'}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
