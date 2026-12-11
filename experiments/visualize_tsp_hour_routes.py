"""Mapas y GIF del valor horario desde candidatos sellados; sin API ni búsqueda.

Las salidas PTV quedan locales en results/publication_checks por defecto.
Ejecutar desde la raíz: python -m experiments.visualize_tsp_hour_routes
"""
from __future__ import annotations

import argparse
import csv
from fractions import Fraction as Q
import gzip
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
import numpy as np
from PIL import Image

from src.tsp.ptv_economic_bundle import verify_freeze, load_component_matrices

DATA = Path('data/datasets/spain_tsp_economic_ptv_20261209_r1')
STUDY = Path('results/tsp_ptv_correcciones/threshold_refinement_smi2026_r1/stability')
OUTPUT = Path('results/publication_checks/hour_value_maps_20261210')
COLORS = ['#2467a3', '#c75b0a', '#168064']


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def fmt(value, digits=2):
    return f'{float(value):,.{digits}f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def hms(hours):
    seconds = int(hours * 3600)
    return f'{seconds//3600} h {(seconds%3600)//60:02d} min {seconds%60:02d} s'


def load_model(dataset, study):
    verify_freeze(dataset)
    order, matrices, components = load_component_matrices(dataset)
    evidence = read(study / 'stability.json')
    lines = read(study / 'new_coefficients.json')['lines']
    candidates = {r['candidate_id']: r for r in read(study / 'expanded_candidates.json')['candidates']}
    if len(lines) != 216 or evidence['expanded_candidate_count'] != 216:
        raise ValueError('Se requiere el estudio ampliado de 216 candidatas')
    index = {cid: i for i, cid in enumerate(order)}
    for line in lines:
        route = candidates[line['candidate_id']]['tour_city_ids']
        if len(route) != 47 or set(route) != set(order):
            raise ValueError('Candidata incompleta')
        arcs = list(zip(route, route[1:] + route[:1]))
        for field, matrix in [('fixed_exact_fraction', 'fixed_cost_eur'), ('hours_exact_fraction', 'duration_hours')]:
            value = sum(matrices[matrix][index[a], index[b]] for a, b in arcs)
            if not math.isclose(value, float(Q(line[field])), rel_tol=0, abs_tol=1e-8):
                raise ValueError('Los coeficientes no reproducen las matrices locales')
    selected = []
    for number, interval in enumerate(evidence['expanded_intervals'], 1):
        if len(interval['candidate_ids']) != 1:
            raise ValueError('Este diseño requiere tres intervalos con un circuito cada uno')
        cid = interval['candidate_ids'][0]
        route = list(candidates[cid]['tour_city_ids'])
        pivot = route.index('madrid')
        route = route[pivot:] + route[:pivot]
        selected.append(dict(label=f'R{number}', candidate_id=cid, route=route,
                             pairs=set(zip(route, route[1:] + route[:1])),
                             fixed=Q(interval['fixed_cost_eur']['exact_fraction']),
                             hours=Q(interval['duration_hours']['exact_fraction'])))
    if len(selected) != 3:
        raise ValueError('Se requieren tres rutas activas')
    needed = set.union(*(r['pairs'] for r in selected))
    expected = {(r['origin_id'], r['destination_id']): r for r in components}
    geometries = {}
    with gzip.open(dataset / 'route_geometries.geojsonl.gz', 'rt', encoding='utf-8') as stream:
        for line in stream:
            feature = json.loads(line)
            props = feature['properties']
            pair = props['origin_id'], props['destination_id']
            if pair not in needed:
                continue
            geometry = feature['geometry']
            digest = hashlib.sha256(json.dumps(geometry, sort_keys=True, separators=(',', ':'),
                                               ensure_ascii=False, allow_nan=False).encode()).hexdigest()
            if pair in geometries or digest != expected[pair]['geometry_sha256']:
                raise ValueError('Geometría duplicada o distinta de la congelada')
            if geometry['type'] != 'LineString':
                raise ValueError('Se esperaba geometría LineString')
            geometries[pair] = np.asarray(geometry['coordinates'], dtype=float)[:, :2]
    if set(geometries) != needed:
        raise ValueError('Faltan geometrías guardadas')
    with (dataset / 'cities.csv').open(encoding='utf-8-sig', newline='') as stream:
        cities = {r['city_id']: r for r in csv.DictReader(stream)}
    all_points = np.concatenate(list(geometries.values()))
    factor = math.cos(math.radians(float(np.mean(all_points[:, 1]))))
    for pair, xy in geometries.items():
        geometries[pair] = xy * np.array([factor, 1.0])
    xy = np.concatenate(list(geometries.values()))
    bounds = (xy[:, 0].min()-.18, xy[:, 0].max()+.18, xy[:, 1].min()-.18, xy[:, 1].max()+.18)
    return dict(routes=selected, lines=lines, cities=cities, geometries=geometries,
                common=set.intersection(*(r['pairs'] for r in selected)), factor=factor, bounds=bounds,
                thresholds=[Q(x['upper_eur_per_hour']['exact_fraction']) for x in evidence['expanded_intervals'][:2]],
                source_sha256={str(p): sha(p) for p in [dataset/'freeze.json', study/'stability.json',
                                  study/'new_coefficients.json', study/'expanded_candidates.json']})


def map_axes(ax, model, active, labels=True):
    geoms, common = model['geometries'], model['common']
    ax.add_collection(LineCollection([geoms[p] for p in sorted(common)], colors='#b0bac4',
                                    linewidths=1.2, zorder=1))
    for route in active:
        color = COLORS[int(route['label'][-1])-1]
        pairs = sorted(route['pairs'] - common)
        ax.add_collection(LineCollection([geoms[p] for p in pairs], colors=color,
                                        linewidths=2.0, alpha=.92, zorder=3))
        for pair in pairs:
            xy = geoms[pair]
            dist = np.r_[0, np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
            if dist[-1] <= .06:
                continue
            a, b = np.searchsorted(dist, [.47*dist[-1], .55*dist[-1]])
            ax.annotate('', xy=xy[min(b,len(xy)-1)], xytext=xy[a],
                        arrowprops=dict(arrowstyle='-|>', color=color, lw=1.0, mutation_scale=9), zorder=4)
    cities = model['cities']
    points = np.array([[float(c['longitude'])*model['factor'], float(c['latitude'])] for c in cities.values()])
    ax.scatter(points[:, 0], points[:, 1], s=10, c='#66717f', edgecolors='white', linewidths=.4, zorder=5)
    offsets = {'madrid':(5,-13),'a_coruna':(-3,8),'leon':(2,8),'burgos':(3,-12),
               'huesca':(4,6),'sevilla':(5,6),'huelva':(-28,-12),'lugo':(3,-12)}
    if labels:
        for cid, offset in offsets.items():
            c = cities[cid]
            ax.annotate(c['name'], (float(c['longitude'])*model['factor'], float(c['latitude'])),
                        xytext=offset, textcoords='offset points', fontsize=9, color='#273444', zorder=6)
    ax.set(xlim=model['bounds'][:2], ylim=model['bounds'][2:])
    ax.set_aspect('equal')
    ax.axis('off')


def interval_text(number):
    return ['0 ≤ v < 0,6093 €/h', '0,6093 < v < 16,9038 €/h', 'v > 16,9038 €/h'][number]


def static_comparison(model, output):
    fig, axes = plt.subplots(1, 3, figsize=(18, 9.4))
    fig.subplots_adjust(left=.02, right=.98, bottom=.13, top=.84, wspace=.08)
    fig.suptitle('La ruta recomendada cambia al variar el valor de la hora', fontsize=21, y=.975)
    fig.text(.5,.925,'Tres circuitos completos sobre las mismas geometrías PTV guardadas', ha='center', fontsize=13, color='#475569')
    for i, (ax, route) in enumerate(zip(axes, model['routes'])):
        map_axes(ax, model, [route])
        ax.set_title(f"{route['label']}  |  {interval_text(i)}\nFijo: {fmt(route['fixed'])} €  ·  Conducción: {hms(route['hours'])}",
                     fontsize=13, color=COLORS[i], pad=16)
    fig.text(.5,.075,'Gris: conexiones dirigidas comunes a los tres circuitos. Color: conexiones que varían entre circuitos.', ha='center', fontsize=12)
    fig.text(.5,.042,'En los umbrales exactos empatan las rutas vecinas. R2 es la recomendación a 8,2183 €/h.', ha='center', fontsize=12)
    fig.text(.5,.012,'Elaboración propia con PTV almacenado. Mejor entre 216 candidatas; sin nuevas consultas ni optimización.', ha='center', fontsize=10, color='#475569')
    fig.savefig(output/'comparacion_rutas_valor_hora.png', dpi=180, facecolor='white')
    plt.close(fig)


def frame(model, value, winners, event):
    fig = plt.figure(figsize=(13.5, 9.5), dpi=100, facecolor='white')
    ax = fig.add_axes([.02,.12,.64,.72])
    active = [r for r in model['routes'] if r['candidate_id'] in winners]
    map_axes(ax, model, active)
    label = ' / '.join(r['label'] for r in active)
    exact_boundary = value in model['thresholds']
    fig.text(.04,.955,f"Valor de la hora: {fmt(value,8 if exact_boundary else 4)} €/h", fontsize=23, weight='bold', color='#17365d')
    fig.text(.04,.907,('Empate de mínimo costo: ' if len(active)>1 else 'Ruta de menor costo: ')+label,
             fontsize=18, color='#273444')
    info = fig.add_axes([.68,.15,.30,.67]);info.axis('off')
    info.text(0,.97,event,fontsize=13,weight='bold',color='#17365d',wrap=True)
    info.text(0,.86,'Costos de los circuitos completos',fontsize=12,color='#334155')
    for i,r in enumerate(model['routes']):
        y=.76-i*.17
        is_winner=r['candidate_id'] in winners
        info.text(0,y,r['label']+('  ← mínimo' if is_winner else ''),fontsize=14,weight='bold',color=COLORS[i])
        info.text(0,y-.055,fmt(r['fixed']+value*r['hours'],4)+' €',fontsize=17,color='#17212e')
        info.text(0,y-.10,f"Fijo: {fmt(r['fixed'])} €  |  {fmt(r['hours'],4)} h",fontsize=10,color='#475569')
    info.text(0,.14,'Referencia: 8,21826923 €/h\nUmbral 1: 0,60931416 €/h\nUmbral 2: 16,90376645 €/h',fontsize=11,linespacing=1.7,color='#334155')
    fig.text(.04,.085,'Gris: conexiones comunes a R1, R2 y R3. Color: conexiones que varían.',fontsize=11,color='#334155')
    fig.text(.04,.047,'El valor horario cambia entre cuadros; cada cuadro representa un circuito completo.',fontsize=11,color='#334155')
    fig.text(.04,.018,'Mejor entre 216 candidatas · Geometrías PTV guardadas · Cálculos con coeficientes completos',fontsize=10,color='#475569')
    buffer = BytesIO();fig.savefig(buffer,format='png',dpi=100);plt.close(fig)
    buffer.seek(0)
    with Image.open(buffer) as im:
        return im.convert('RGB')


def execute(dataset, study, output):
    if output.exists():
        raise ValueError('La carpeta ya existe; seleccione otra salida para conservar los archivos')
    model = load_model(dataset, study)
    before = dict(model['source_sha256'])
    output.mkdir(parents=True)
    static_comparison(model,output)
    lo,hi=model['thresholds'];ref=Q(17094,2080)
    states=[(Q(0),'El tiempo no tiene valoración monetaria'),(lo-Q('.1'),'Antes del primer umbral'),
            (lo,'Primer umbral: empate R1 y R2'),(lo+Q('.1'),'Después del primer umbral'),
            (ref/2,'Escenario de 0,5 veces la referencia'),(ref,'Referencia salarial: ruta recomendada R2'),
            (Q(12),'R2 sigue siendo la alternativa de menor costo'),(ref*2,'Escenario de 2 veces la referencia'),
            (hi-Q('.1'),'Antes del segundo umbral'),(hi,'Segundo umbral: empate R2 y R3'),
            (hi+Q('.1'),'Después del segundo umbral'),(Q(20),'El ahorro de conducción favorece a R3'),
            (Q(25),'R3 conserva el menor costo entre las candidatas')]
    frames=[];durations=[];records=[]
    for i,(value,event) in enumerate(states):
        costs={r['candidate_id']: Q(r['fixed_exact_fraction'])+value*Q(r['hours_exact_fraction']) for r in model['lines']}
        best=min(costs.values());winners=sorted(cid for cid,cost in costs.items() if cost==best)
        if not set(winners)<=set(r['candidate_id'] for r in model['routes']):
            raise ValueError('Apareció una ganadora no representada en los tres mapas')
        im=frame(model,value,winners,event)
        frames.append(im);durations.append(2600 if len(winners)>1 or value==ref else 1300)
        if len(winners)>1 or value==ref:
            im.save(output/f'cuadro_{i:02d}.png')
        records.append(dict(frame=i,hour_exact_fraction=str(value),hour_eur_per_hour=float(value),
                            winners=winners,best_exact_fraction=str(best),best_cost_eur=float(best)))
    frames[0].save(output/'cambio_ruta_valor_hora.gif',save_all=True,append_images=frames[1:],
                   duration=durations,loop=0,optimize=False,disposal=2)
    for p,expected in before.items():
        if sha(Path(p))!=expected:
            raise ValueError('Una fuente cambió durante la visualización')
    with Image.open(output/'cambio_ruta_valor_hora.gif') as animation:
        if animation.n_frames!=len(states):raise ValueError('Faltan cuadros en el GIF')
    manifest=dict(schema_version=1,scope='best_among_216_found_candidates_not_global_optimum',
                  api_requests=0,optimizer_runs=0,source_sha256=before,renderer_sha256=sha(Path(__file__)),
                  geometry_count=len(model['geometries']),shared_directed_arcs=len(model['common']),
                  routes=[dict(label=r['label'],candidate_id=r['candidate_id'],closed_arc_count=len(r['pairs']),
                               fixed_exact_fraction=str(r['fixed']),hours_exact_fraction=str(r['hours'])) for r in model['routes']],
                  all_216_coefficients_match_local_matrices=True,all_selected_geometries_match_hashes=True,
                  all_frames_checked_against_216_candidates=True,frame_count=len(states),
                  duration_ms=sum(durations),frames=records,
                  outputs_sha256={p.name:sha(p) for p in output.iterdir() if p.suffix in ['.png','.gif']})
    (output/'validation.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print(json.dumps({k:manifest[k] for k in ['geometry_count','shared_directed_arcs','frame_count',
                     'api_requests','optimizer_runs','all_frames_checked_against_216_candidates']},ensure_ascii=False))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',type=Path,default=DATA)
    parser.add_argument('--study',type=Path,default=STUDY)
    parser.add_argument('--output',type=Path,default=OUTPUT)
    args=parser.parse_args()
    execute(args.dataset,args.study,args.output)


if __name__=='__main__':
    main()
