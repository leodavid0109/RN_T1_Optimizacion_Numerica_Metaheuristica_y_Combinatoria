"""ACO/GA configurables, con rutas y figuras reproducibles, sin consultas API.

python -m experiments.tsp_reproduce --config configs/tsp_reproduce_demo.yaml
Los datos PTV se leen solo desde un paquete local legítimamente disponible.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import gzip
from hashlib import sha256
from html import escape
import json
import math
from pathlib import Path
import platform
from time import perf_counter

import numpy as np

from src.config import load_config
from src.tsp import AntSystem, GeneticAlgorithm, City, TSPProblem
from src.tsp.economic_dataset import load_economic_problem
from src.tsp.ptv_economic_bundle import file_hash, verify_freeze


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    temporary.replace(path)


def validate_config(cfg):
    if cfg.get('schema_version')!=1:raise ValueError('schema_version debe ser 1')
    if cfg.get('dataset',{}).get('kind') not in ('synthetic','ptv_local'):
        raise ValueError('dataset.kind debe ser synthetic o ptv_local')
    for name,allowed in [('algorithms',{'aco','ga'})]:
        values=cfg.get(name,[])
        if not values or len(set(values))!=len(values) or not set(values)<=allowed:
            raise ValueError('algorithms debe contener ACO/GA sin repetir')
    seeds=cfg.get('seeds',[])
    if not seeds or len(set(seeds))!=len(seeds) or any(type(s) is not int or s<0 for s in seeds):
        raise ValueError('seeds requiere enteros no negativos y únicos')
    hours=cfg.get('hour_values',[])
    if not hours or any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in hours) or len(set(hours))!=len(hours):
        raise ValueError('hour_values requiere valores finitos, no negativos y únicos')
    if type(cfg.get('budget')) is not int or cfg['budget']<1:raise ValueError('budget debe ser entero positivo')
    render=cfg.get('render',{})
    if (type(render.get('gif')) is not bool or type(render.get('frames')) is not int
            or not 2<=render['frames']<=1000 or type(render.get('fps')) is not int or not 1<=render['fps']<=60):
        raise ValueError('render requiere gif booleano, frames entre 2 y 1000 y fps entre 1 y 60')
    if cfg['dataset']['kind']=='synthetic' and cfg.get('tariff_reference'):
        raise ValueError('No atribuir la referencia PTV al ejemplo sintético')


def load_data(cfg):
    root=Path(cfg['dataset']['path'])
    if cfg['dataset']['kind']=='synthetic':
        payload=read(root)
        if payload.get('origin')!='project_generated_synthetic_no_provider_data':
            raise ValueError('El ejemplo público debe declararse sintético y sin datos de proveedor')
        cities=tuple(City(**c) for c in payload['cities'])
        matrices=payload['matrices']
        factory=lambda v:TSPProblem(cities,matrices['distance_km'],matrices['duration_hours'],
                                    matrices['toll_eur'],matrices['fuel_eur'],v)
        geometries={(r['origin_id'],r['destination_id']):r['coordinates'] for r in payload['geometries']}
        expected={(a.city_id,b.city_id) for a in cities for b in cities if a.city_id!=b.city_id}
        if len(payload['geometries'])!=len(geometries) or set(geometries)!=expected:
            raise ValueError('El fixture debe cubrir todos los arcos dirigidos sin duplicados')
        provenance={'kind':'synthetic','input_sha256':file_hash(root),'title':'DEMOSTRACIÓN SINTÉTICA: sin datos PTV ni carreteras reales'}
    else:
        if not (root/'freeze.json').is_file():
            raise ValueError('Falta el paquete PTV local. No se descarga automáticamente; use un paquete obtenido con derechos de uso o ejecute el ejemplo sintético.')
        actual=file_hash(root/'freeze.json')
        if actual!=cfg['dataset'].get('expected_freeze_sha256'):
            raise ValueError('El sello PTV no coincide con el esperado en la configuración')
        verify_freeze(root)
        factory=lambda v:load_economic_problem(root,v)
        geometries=None  # Se cargan solo los arcos de las rutas que se dibujen.
        provenance={'kind':'ptv_local','freeze_sha256':actual,'title':'PTV local: rutas guardadas; sin consultas API',
                    'geometry_file':str(root/'route_geometries.geojsonl.gz'),
                    'geometry_sha256':file_hash(root/'route_geometries.geojsonl.gz'),
                    'redistribution_authorized':False}
        if cfg.get('tariff_reference'):
            reference=load_config(cfg['tariff_reference'])
            provenance['spain_tariff_reference_year']=reference['spain']['reference_year']
            provenance['validation_status']=reference['status']
            provenance['title']+=f" | referencia España {reference['spain']['reference_year']}"
    return factory,geometries,provenance


def source_hashes():
    paths=[Path('experiments/tsp_reproduce.py'),Path('src/config.py'),*Path('src/tsp').rglob('*.py')]
    return {p.as_posix():file_hash(p) for p in sorted(set(paths))}


def make_contract(cfg,provenance):
    reference=None
    if cfg.get('tariff_reference'):
        path=Path(cfg['tariff_reference'])
        reference={'sha256':file_hash(path),'content':load_config(path)}
    return {'schema_version':1,'dataset':{k:v for k,v in provenance.items() if k!='geometry_file'},'tariff_reference':reference,
            'algorithms':cfg['algorithms'],'parameters':{a:cfg[a] for a in cfg['algorithms']},
            'seeds':cfg['seeds'],'hours':cfg['hour_values'],'budget':cfg['budget'],
            'code_sha256':source_hashes(),'runtime':{'python':platform.python_version(),'numpy':np.__version__}}


def job_plan(contract):
    return [{'algorithm':a,'parameters':contract['parameters'][a],'seed':s,'hour_value':float(v),'budget':contract['budget']}
            for a in contract['algorithms'] for v in contract['hours'] for s in contract['seeds']]


def validate_record(row,job,problem,contract_id):
    if row.get('record_sha256')!=digest({k:v for k,v in row.items() if k!='record_sha256'}):
        raise ValueError('La corrida guardada fue modificada')
    if row['contract_sha256']!=contract_id or row['job']!=job:raise ValueError('Corrida ajena al contrato')
    route=problem.validate_route(row['route_indices'])
    expected=asdict(problem.evaluate_route(route))
    for key,value in expected.items():
        if isinstance(value,tuple):
            if tuple(row['breakdown'][key])!=value:raise ValueError('Cierre de tour incorrecto')
        elif not math.isclose(row['breakdown'][key],value,rel_tol=0,abs_tol=1e-8):raise ValueError('Costo guardado inconsistente')
    ids=[problem.cities[i].city_id for i in route]
    if row['closed_tour_city_ids']!=ids+ids[:1]:raise ValueError('Orden de ciudades inconsistente')
    if row['evaluations']!=job['budget'] or row['stop_reason']!='presupuesto_agotado':
        raise ValueError('Presupuesto de búsqueda distinto al solicitado')
    if not math.isclose(row['best_cost_eur'],expected['total_cost_eur'],rel_tol=0,abs_tol=1e-8):raise ValueError('Costo final inconsistente')
    counts=[x['evaluations'] for x in row['convergence']];values=[x['best_cost_eur'] for x in row['convergence']]
    if (not counts or counts[0]!=1 or counts!=sorted(set(counts)) or counts[-1]>row['evaluations']
            or any(not math.isfinite(v) for v in values) or any(b>a for a,b in zip(values,values[1:]))
            or not math.isclose(values[-1],row['best_cost_eur'],abs_tol=1e-8)):
        raise ValueError('Convergencia inválida')


def route_geometries(pairs,geometries,provenance):
    wanted=set(pairs)
    if geometries is not None:
        selected={p:geometries[p] for p in wanted if p in geometries}
    else:
        selected={}
        path=Path(provenance['geometry_file'])
        if file_hash(path)!=provenance['geometry_sha256']:raise ValueError('Cambió la geometría congelada')
        with gzip.open(path,'rt',encoding='utf-8') as stream:
            for line in stream:
                feature=json.loads(line);prop=feature['properties'];key=(prop['origin_id'],prop['destination_id'])
                if key in wanted:
                    if key in selected or feature['geometry']['type']!='LineString':raise ValueError('Geometría repetida o tipo no admitido')
                    selected[key]=feature['geometry']['coordinates']
    if set(selected)!=wanted:raise ValueError('Faltan geometrías del tour; no se inventan conexiones')
    for coords in selected.values():
        if len(coords)<2 or any(len(p)<2 or any(not math.isfinite(x) for x in p[:2]) for p in coords):
            raise ValueError('Coordenadas inválidas')
    return selected


def render_record(row,problem,geometries,provenance,target,settings):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from PIL import Image
    order=list(row['route_indices'])
    madrid=next((i for i,c in enumerate(problem.cities) if c.city_id=='madrid'),None)
    anchor=madrid if madrid is not None else 0
    k=order.index(anchor);order=order[k:]+order[:k]
    closed=order+order[:1]
    pairs=[(problem.cities[a].city_id,problem.cities[b].city_id) for a,b in zip(closed,closed[1:])]
    selected=route_geometries(pairs,geometries,provenance)
    target.mkdir(parents=True,exist_ok=True)
    fig,ax=plt.subplots(figsize=(9,8),layout='constrained')
    lines=[selected[p] for p in pairs]
    for coords in lines:ax.plot([p[0] for p in coords],[p[1] for p in coords],color='#2878b5',lw=1.2)
    for number,index in enumerate(order,1):
        city=problem.cities[index]
        ax.scatter(city.longitude,city.latitude,color='#b34828' if number==1 else '#17365d',s=25,zorder=3)
        ax.annotate(str(number),(city.longitude,city.latitude),xytext=(4,3),textcoords='offset points',fontsize=7)
    ax.set_title(f"{provenance['title']}\n{row['job']['algorithm'].upper()} | v={row['job']['hour_value']:.8g} EUR/h | costo={row['best_cost_eur']:.4f} EUR",fontsize=10)
    ax.set(xlabel='Longitud' if provenance['kind']=='ptv_local' else 'X sintética',ylabel='Latitud' if provenance['kind']=='ptv_local' else 'Y sintética')
    ax.grid(alpha=.2)
    fig.savefig(target/'route.png',dpi=140)
    if settings['gif']:
        # Se interpola sobre cada geometría, sin unir extremos de arcos diferentes.
        segments=[];weights=[]
        for coords in lines:
            for a,b in zip(coords,coords[1:]):
                weight=math.hypot(b[0]-a[0],b[1]-a[1])
                if weight>0:segments.append((a,b));weights.append(weight)
        if not weights:raise ValueError('El tour no tiene longitud para animar')
        cumulative=np.cumsum(weights);total=float(cumulative[-1])
        marker,=ax.plot([],[],'o',color='#d22',markersize=7)
        frames=[]
        for value in np.linspace(0,total,settings['frames']):
            pos=min(int(np.searchsorted(cumulative,value,side='right')),len(segments)-1)
            before=0 if pos==0 else float(cumulative[pos-1]);ratio=min(1,max(0,(value-before)/weights[pos]))
            a,b=segments[pos];x=a[0]+ratio*(b[0]-a[0]);y=a[1]+ratio*(b[1]-a[1])
            marker.set_data([x],[y]);fig.canvas.draw()
            frames.append(Image.fromarray(np.asarray(fig.canvas.buffer_rgba()).copy()).convert('RGB'))
        frames[0].save(target/'route.gif',save_all=True,append_images=frames[1:],duration=round(1000/settings['fps']),loop=0)
    plt.close(fig)
    fig,ax=plt.subplots(figsize=(8,4),layout='constrained')
    history=row['convergence'];xs=[p['evaluations'] for p in history]+[row['evaluations']];ys=[p['best_cost_eur'] for p in history]+[row['best_cost_eur']]
    ax.step(xs,ys,where='post');ax.set(xlabel='Evaluaciones completas de tours',ylabel='Mejor costo (EUR)',title=f"{row['job']['algorithm'].upper()}: semilla {row['job']['seed']}")
    fig.savefig(target/'convergence.png',dpi=140);plt.close(fig)
    save(target/'view.json',{'closed_tour_city_ids':[problem.cities[i].city_id for i in closed],
         'closed_tour_names':[problem.cities[i].name for i in closed],'geometries_used':len(pairs),
         'geometry_source':provenance,'settings':settings,
         'animation_progress':'geometry_coordinate_length_not_elapsed_time',
         'figure_sha256':{p.name:file_hash(p) for p in target.iterdir() if p.suffix in ('.png','.gif')}})


def execute(cfg,*,resume=False,render_only=False):
    validate_config(cfg)
    factory,geometries,provenance=load_data(cfg)
    contract=make_contract(cfg,provenance);contract_id=digest(contract)
    root=Path(cfg['output'])
    if root.exists():
        if not (resume or render_only) or read(root/'contract.json')!=contract:
            raise ValueError('La salida existe: use --resume con el mismo contrato o elija otra --output al cambiar parámetros')
    else:
        if render_only:raise ValueError('No existen resultados para --render-only')
        root.mkdir(parents=True);save(root/'contract.json',contract)
    lock=root/'run.lock'
    with lock.open('x',encoding='utf-8') as stream:stream.write('single-writer\n')
    searches=0;reused=0;rendered=0;records=[]
    try:
        save(root/'effective_config.json',cfg)
        for job in job_plan(contract):
            job_id=job['algorithm']+'_'+digest(job)[:16]
            path=root/'runs'/(job_id+'.json')
            problem=factory(job['hour_value'])
            if path.is_file():
                row=read(path);reused+=1
            else:
                if render_only:raise ValueError('Falta una corrida: --render-only nunca ejecuta algoritmos')
                started=perf_counter()
                algorithm=AntSystem() if job['algorithm']=='aco' else GeneticAlgorithm()
                result=algorithm.run(problem,seed=job['seed'],budget=job['budget'],**job['parameters'])
                elapsed=perf_counter()-started
                route=tuple(result.best_route)
                row={'contract_sha256':contract_id,'job':job,'job_id':job_id,'route_indices':list(route),
                     'closed_tour_city_ids':[problem.cities[i].city_id for i in route+route[:1]],
                     'best_cost_eur':result.best_cost_eur,'breakdown':asdict(result.best_breakdown),
                     'evaluations':result.objective_evaluations,'stop_reason':result.stop_reason,
                     'convergence':[asdict(h) for h in result.history],'runtime_seconds':elapsed}
                row['record_sha256']=digest(row)
                validate_record(row,job,problem,contract_id);save(path,row);searches+=1
            validate_record(row,job,problem,contract_id)
            view=root/'views'/digest(cfg['render'])[:12]/job_id
            if (view/'view.json').is_file():
                metadata=read(view/'view.json')
                for name,value in metadata['figure_sha256'].items():
                    if file_hash(view/name)!=value:raise ValueError('Figura modificada; elija otra configuración de render')
            else:
                render_record(row,problem,geometries,provenance,view,cfg['render']);rendered+=1
            records.append((row,view))
            print(json.dumps({'job':job_id,'algorithm':job['algorithm'],'hour':job['hour_value'],'seed':job['seed'],'evaluations':row['evaluations'],'cost_eur':row['best_cost_eur']},ensure_ascii=True),flush=True)
        cards=[]
        for row,view in records:
            rel=view.relative_to(root).as_posix();meta=read(view/'view.json')
            cards.append(f"<h2>{escape(row['job_id'])}</h2><p>{escape(str(row['job']))}</p><p>Costo: {row['best_cost_eur']:.6f} EUR</p><p>{escape(' → '.join(meta['closed_tour_names']))}</p><img src='{rel}/route.png' alt='Recorrido de la corrida'><img src='{rel}/convergence.png' alt='Convergencia'>"+(f"<p><a href='{rel}/route.gif'>Animación del recorrido</a></p>" if cfg['render']['gif'] else ''))
        (root/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>Reproducción TSP</title><style>body{font:16px system-ui;max-width:1050px;margin:30px auto}img{max-width:100%}p{overflow-wrap:anywhere}</style><h1>'+escape(provenance['title'])+'</h1>'+''.join(cards),encoding='utf-8')
        summary={'status':'REPRODUCTION_COMPLETE','jobs':len(records),'searches_this_invocation':searches,
                 'reused_searches':reused,'rendered_views':rendered,'new_api_requests':0,
                 'contract_sha256':contract_id,'output':str(root),'dataset_kind':provenance['kind']}
        save(root/'summary.json',summary)
        return summary
    finally:lock.unlink()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=Path('configs/tsp_reproduce_demo.yaml'))
    parser.add_argument('--set',action='append',default=[])
    parser.add_argument('--output',type=Path)
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--render-only',action='store_true')
    args=parser.parse_args();cfg=load_config(args.config,args.set)
    if args.output:cfg['output']=str(args.output)
    try:print(json.dumps(execute(cfg,resume=args.resume,render_only=args.render_only)))
    except (ValueError,FileNotFoundError) as error:parser.exit(2,str(error)+'\n')


if __name__=='__main__':main()
