"""ACO reanudable a ambos lados de umbrales previos; no ajusta parámetros."""
from __future__ import annotations

import os
for _key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[_key]='1'

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from fractions import Fraction as Q
import json
from pathlib import Path
import shutil
from time import perf_counter

from experiments.analyze_tsp_hour_value_candidates import DEFAULT_OUTPUT as OLD_STUDY, verify_study
from experiments.freeze_tsp_aco_tuning import verify_selection
from experiments.run_tsp_final_comparison import DEFAULT_OUTPUT as OLD_FINAL, init_worker, worker, validate_result
from experiments.tune_tsp_aco_protocol import provenance
from src.tsp.economic_dataset import load_economic_problem
from src.tsp.etl.ptv_collection import atomic_json, digest, load_json
from src.tsp.protocol import load_protocol
from src.tsp.ptv_economic_bundle import file_hash, verify_freeze

DEFAULT_OUTPUT=Path('results/tsp_ptv_correcciones/threshold_refinement_smi2026_r1')


def neighborhood_plan(cfg,study):
    reference=Q(study['reference_eur_per_hour']['exact_fraction'])
    delta=reference*Q(str(cfg['sensitivity']['refinement_step_reference_multiplier']))
    if delta<=0:
        raise ValueError('El paso de refinamiento debe ser positivo')
    cases=[]
    for i,transition in enumerate(study['transitions']):
        threshold=Q(transition['at_eur_per_hour']['exact_fraction'])
        for side,sign in (('below',-1),('above',1)):
            value=max(Q(0),threshold+sign*delta)
            if any(c['value_exact_fraction']==str(value) for c in cases):
                raise ValueError('El plan repite un valor horario; agruparlo antes de ejecutar')
            cases.append({'label':f'threshold_{i}_{side}','scenario':len(cases), 'old_threshold_index':i,
                'old_threshold_exact_fraction':str(threshold),'side':side,
                'value_exact_fraction':str(value),'hour_value_eur_per_hour':float(value),
                'offset_exact_fraction':str(delta),'clipped_at_zero':threshold+sign*delta<0})
    seeds=cfg['sensitivity']['seeds']
    if seeds!=cfg['seeds'] or seeds!=list(range(30)):
        raise ValueError('El estudio requiere las semillas 0–29 del protocolo')
    tasks=[]
    for seed in seeds:
        for case in cases:
            tasks.append({'job_id':f"aco_{case['label']}_seed_{seed:02d}",'role':'final','algorithm':'aco',
                'phase':'threshold_neighborhood','scenario':case['scenario'],'probe_label':case['label'],
                'hour_value_eur_per_hour':case['hour_value_eur_per_hour'],'seed':seed,
                'parameters':cfg['aco_tuning']['selected_parameters'],
                'budget_requested':cfg['sensitivity']['objective_budget_each']})
    return {'reference_exact_fraction':str(reference),'step_exact_fraction':str(delta),
        'step_eur_per_hour':float(delta),'cases':cases,'tasks':tasks,
        'planned_runs':len(tasks),'planned_search_evaluations':len(tasks)*cfg['sensitivity']['objective_budget_each'],
        'rationale':'Two-sided probes at the protocol refinement step; old exact ties are evaluated analytically, not forced by a stochastic optimizer.'}


def execute(protocol_path,old_final,old_study,output,workers,*,resume=False,verify_only=False):
    cfg=load_protocol(protocol_path)
    verify_selection(cfg)
    verify_study(old_final,protocol_path,old_study)
    study=load_json(old_study/'envelope.json')
    plan=neighborhood_plan(cfg,study)
    if len(plan['cases'])!=4 or plan['planned_runs']!=120 or plan['planned_search_evaluations']!=2400000:
        raise ValueError('El plan esperado es de cuatro valores y 120 corridas de 20.000 evaluaciones')
    previous=load_json(old_final/'contract.json')
    files=sorted({Path(p) for p in previous['code_sha256']} | {
        Path('experiments/run_tsp_threshold_refinement.py'),Path('experiments/analyze_tsp_hour_value_candidates.py'),
        Path('experiments/compare_tsp_final_results.py')})
    sources=[protocol_path,old_study/'study_freeze.json',old_study/'envelope.json',
        old_final/'comparison'/'comparison_freeze.json',old_final/'comparison'/'candidate_routes.json']
    contract={'schema_version':1,'phase':'posthoc_threshold_neighborhood', 'effective_protocol':cfg,
        'old_final':str(old_final),'old_study':str(old_study),'plan':plan,
        'sources_sha256':{str(p):file_hash(p) for p in sources},
        'code_sha256':{str(p):file_hash(p) for p in files},
        'exploratory_reuse_of_protocol_seeds_not_independent_holdout':True}
    contract_id=digest(contract)
    if output.exists():
        if not resume or load_json(output/'contract.json')!=contract:
            raise ValueError('El destino existe; reanudar solo con el mismo plan, datos y código')
    else:
        if verify_only:
            raise ValueError('No hay resultados para verificar')
        output.mkdir(parents=True)
        atomic_json(output/'contract.json',contract)
        atomic_json(output/'probe_plan.json',plan)
        atomic_json(output/'effective_protocol.json',cfg)
        atomic_json(output/'provenance.json',provenance(files))
        shutil.copyfile(protocol_path,output/'protocol.yaml')
        for path in files:
            target=output/'code_snapshot'/path
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,target)
    lock=output/'run.lock'
    with lock.open('x',encoding='utf-8') as stream:
        json.dump({'pid':os.getpid(),'started_at_utc':datetime.now(timezone.utc).isoformat()},stream)
    session=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    (output/'sessions').mkdir(exist_ok=True)
    atomic_json(output/'sessions'/(session+'.json'),{'workers':workers,'pid':os.getpid(),'verify_only':verify_only})
    started=perf_counter()
    try:
        (output/'runs').mkdir(exist_ok=True)
        runtime_cfg={**cfg,'hour_values':[c['hour_value_eur_per_hour'] for c in plan['cases']]}
        problems={c['scenario']:load_economic_problem(cfg['dataset'],c['hour_value_eur_per_hour']) for c in plan['cases']}
        records={}
        for task in plan['tasks']:
            path=output/'runs'/(task['job_id']+'.json')
            if path.exists():
                row=load_json(path)
                validate_result(row,task,problems[task['scenario']],contract_id)
                records[task['job_id']]=row
        pending=[t for t in plan['tasks'] if t['job_id'] not in records]
        print(json.dumps({'status':'prepared','saved':len(records),'pending':len(pending),'workers':workers,'cases':plan['cases']}),flush=True)
        def progress():
            atomic_json(output/'progress.json',{'status':'running','completed':len(records),'expected':120,
                'search_evaluations_saved':sum(r['objective_evaluations'] for r in records.values()),
                'updated_at_utc':datetime.now(timezone.utc).isoformat()})
        progress()
        if pending:
            if verify_only:
                raise ValueError('La colección está incompleta')
            with ProcessPoolExecutor(max_workers=workers,initializer=init_worker,initargs=(runtime_cfg,)) as executor:
                futures={executor.submit(worker,t,contract_id,session,workers):t for t in pending}
                for future in as_completed(futures):
                    task=futures[future]
                    row=future.result()
                    validate_result(row,task,problems[task['scenario']],contract_id)
                    atomic_json(output/'runs'/(task['job_id']+'.json'),row)
                    records[task['job_id']]=row
                    progress()
                    print(json.dumps({'completed':len(records),'expected':120,'job':task['job_id'],
                        'cost_eur':row['best_cost_eur'],'evaluations':row['objective_evaluations'],
                        'seconds':row['runtime_seconds'],'cpu_seconds':row['runtime_cpu_seconds']}),flush=True)
        if {p.stem for p in (output/'runs').glob('*.json')}!={t['job_id'] for t in plan['tasks']}:
            raise ValueError('Corridas duplicadas o ajenas al plan')
        for name,expected in {**contract['sources_sha256'],**contract['code_sha256']}.items():
            if file_hash(name)!=expected:
                raise ValueError('Fuente o código cambiado durante las corridas: '+name)
        verify_freeze(Path(cfg['dataset']))
        verify_selection(cfg)
        verify_study(old_final,protocol_path,old_study)
        audit={'status':'THRESHOLD_RUNS_COMPLETE_VERIFIED','contract_sha256':contract_id,
            'run_count':len(records),'search_evaluations':sum(r['objective_evaluations'] for r in records.values()),
            'seeds_per_probe':cfg['sensitivity']['seeds'],'budget_each':cfg['sensitivity']['objective_budget_each'],
            'probe_values_eur_per_hour':runtime_cfg['hour_values'],'all_tours_and_costs_valid':True,
            'all_budgets_exact':True,'no_duplicate_jobs':True,'old_sources_unchanged':True,
            'aco_parameters_unchanged':True,'this_session_seconds':perf_counter()-started,
            'run_sha256':{job:file_hash(output/'runs'/(job+'.json')) for job in sorted(records)}}
        atomic_json(output/'audit.json',audit)
        atomic_json(output/'progress.json',{k:v for k,v in audit.items() if k!='run_sha256'})
        return audit
    finally:
        lock.unlink()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--protocol',type=Path,default=Path('configs/tsp_protocol.yaml'))
    parser.add_argument('--old-final',type=Path,default=OLD_FINAL)
    parser.add_argument('--old-study',type=Path,default=OLD_STUDY)
    parser.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument('--workers',type=int,default=min(8,max(1,(os.process_cpu_count() or 2)-2)))
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--verify-only',action='store_true')
    args=parser.parse_args()
    if args.workers<1:
        parser.error('--workers debe ser positivo')
    result=execute(args.protocol,args.old_final,args.old_study,args.output,args.workers,
        resume=args.resume or args.verify_only,verify_only=args.verify_only)
    print(json.dumps({k:v for k,v in result.items() if k!='run_sha256'},ensure_ascii=False))


if __name__=='__main__':
    main()
