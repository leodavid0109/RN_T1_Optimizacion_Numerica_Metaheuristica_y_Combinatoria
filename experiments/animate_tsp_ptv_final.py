"""GIF del circuito recomendado y de una reproducción verificada de los métodos.

Usa exclusivamente el paquete PTV local. Los historiales originales solo guardan
costos: se repiten cuatro corridas para recuperar las rutas intermedias y se exige
que coincidan con los resultados sellados. --resume reutiliza las trazas verificadas.
No consulta proveedores ni modifica algoritmos, matrices o corridas originales.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from dataclasses import asdict
import gzip
import hashlib
import json
import math
from pathlib import Path
from unittest.mock import patch

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation, PillowWriter
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
import numpy as np
from PIL import Image

from src.tsp import AntSystem, GeneticAlgorithm, NearestNeighbor, NearestNeighborTwoOpt
from src.tsp.economic_dataset import load_economic_problem
from src.tsp.evaluation import RunEvaluator
from src.tsp.ptv_economic_bundle import load_component_matrices, verify_freeze

DATA = Path('data/datasets/spain_tsp_economic_ptv_20261209_r1')
RUNS = Path('results/tsp_ptv_correcciones/final_smi2026_r1')
WINNERS = Path('docs/assets/tsp_ptv_20261209/winning_routes.json')
METHODS = {'aco': AntSystem, 'ga': GeneticAlgorithm,
           'nn': NearestNeighbor, 'nn_2opt': NearestNeighborTwoOpt}
LABELS = {'aco': 'ACO', 'ga': 'GA', 'nn': 'Vecino más cercano', 'nn_2opt': 'NN + 2-opt'}
COLORS = {'aco': '#bd3754', 'ga': '#7953ac', 'nn': '#267ab4', 'nn_2opt': '#168566'}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def contract_path(path):
    """Los contratos adquiridos en Windows conservan separadores inversos."""
    return Path(*str(path).replace('\\', '/').split('/'))


def fmt(value, decimals=2):
    return f'{float(value):,.{decimals}f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def at_evaluation(trace, evaluation):
    """Última mejora ya observada; nunca utiliza una ruta de una evaluación futura."""
    index = bisect_right([p['evaluations'] for p in trace], evaluation)-1
    return None if index < 0 else trace[index]


def validate_trace(trace, expected, problem):
    history = expected['convergence']
    if len(trace) != len(history):
        raise ValueError('El historial reproducido tiene otra cantidad de mejoras')
    for event, stored in zip(trace, history):
        if event['evaluations'] != stored['evaluations'] or not math.isclose(
                event['best_cost_eur'], stored['best_cost_eur'], rel_tol=0, abs_tol=1e-8):
            raise ValueError('El historial reproducido no coincide con la corrida original')
        cost = problem.evaluate_route(event['route_indices']).total_cost_eur
        if not math.isclose(cost, stored['best_cost_eur'], rel_tol=0, abs_tol=1e-8):
            raise ValueError('Una ruta intermedia no reproduce su costo guardado')
    if not trace or trace[-1]['route_indices'] != expected['route_indices']:
        raise ValueError('La ruta final reproducida no coincide con la original')


def replay_run(expected, problem):
    trace = []
    original_evaluate = RunEvaluator.evaluate

    def observe(evaluator, route):
        before = len(evaluator.history)
        result = original_evaluate(evaluator, route)
        if len(evaluator.history) > before:
            trace.append({'evaluations': evaluator.objective_evaluations,
                          'best_cost_eur': result.total_cost_eur,
                          'route_indices': list(evaluator.best_route)})
        return result

    with patch.object(RunEvaluator, 'evaluate', observe):
        result = METHODS[expected['algorithm']]().run(
            problem, seed=expected['seed'], budget=expected['budget_requested'], **expected['parameters'])
    if result.objective_evaluations != expected['objective_evaluations'] or result.stop_reason != expected['stop_reason']:
        raise ValueError('La reproducción no respeta las evaluaciones o la parada original')
    validate_trace(trace, expected, problem)
    return trace


def rotate(route, start):
    p = route.index(start)
    return route[p:]+route[:p]


def pairs(route):
    return list(zip(route, route[1:]+route[:1]))


def sample(xy, limit):
    if len(xy) <= limit:
        return xy
    return xy[np.unique(np.linspace(0, len(xy)-1, limit).astype(int))]


def load_geometries(dataset, needed, trip_pairs, components):
    hashes = {(r['origin_id'], r['destination_id']): r['geometry_sha256'] for r in components}
    drawn, full, background, seen = {}, {}, [], set()
    with gzip.open(dataset/'route_geometries.geojsonl.gz', 'rt', encoding='utf-8') as stream:
        for line in stream:
            feature = json.loads(line)
            p = feature['properties']
            key = p['origin_id'], p['destination_id']
            geometry = feature['geometry']
            digest = hashlib.sha256(json.dumps(geometry, sort_keys=True, separators=(',', ':'),
                                    ensure_ascii=False, allow_nan=False).encode()).hexdigest()
            if key in seen or digest != hashes[key] or geometry['type'] != 'LineString':
                raise ValueError('Geometría duplicada, modificada o no admitida')
            seen.add(key)
            xy = np.asarray(geometry['coordinates'], dtype=float)[:, :2]
            if len(xy) < 2 or not np.isfinite(xy).all():
                raise ValueError('Geometría sin coordenadas válidas')
            background.append(sample(xy, 32))
            if key in needed:
                drawn[key] = sample(xy, 220)
            if key in trip_pairs:
                full[key] = xy
    if seen != set(hashes) or set(drawn) != needed or set(full) != trip_pairs:
        raise ValueError('Faltan geometrías de la colección o de las rutas animadas')
    return drawn, full, background


def make_axes(ax, problem, background):
    points = np.array([[c.longitude, c.latitude] for c in problem.cities])
    ax.add_collection(LineCollection(background, colors='#d9dfe6', linewidths=.34, alpha=.32, zorder=1))
    ax.scatter(points[:, 0], points[:, 1], s=12, color='#546170', edgecolors='white', linewidths=.4, zorder=5)
    madrid = next(c for c in problem.cities if c.city_id == 'madrid')
    ax.scatter([madrid.longitude], [madrid.latitude], marker='*', s=120, c='#efb64a',
               edgecolors='#303d4c', linewidths=.7, zorder=8)
    ax.annotate('Madrid · salida y regreso', (madrid.longitude, madrid.latitude),
                xytext=(7, 7), textcoords='offset points', fontsize=8, weight='bold', zorder=9)
    ax.set(xlim=(points[:, 0].min()-.6, points[:, 0].max()+.6),
           ylim=(points[:, 1].min()-.45, points[:, 1].max()+.45),
           xlabel='Longitud (°)', ylabel='Latitud (°)')
    ax.set_aspect(1/math.cos(math.radians(float(points[:, 1].mean()))))
    ax.grid(color='#e7ebef', linewidth=.4)


def cumulative_distance(xy):
    """Distancia geodésica aproximada para interpolación visual, no para costos."""
    radians = np.radians(xy)
    delta = np.diff(radians, axis=0)
    a = np.sin(delta[:, 1]/2)**2 + np.cos(radians[:-1, 1])*np.cos(radians[1:, 1])*np.sin(delta[:, 0]/2)**2
    lengths = 6371.0088*2*np.arcsin(np.minimum(1, np.sqrt(a)))
    return np.r_[0, np.cumsum(lengths)]


def partial_path(xy, distance, position):
    position = min(max(float(position), 0), float(distance[-1]))
    if position >= distance[-1]:
        return xy, xy[-1]
    i = min(max(int(np.searchsorted(distance, position, side='right'))-1, 0), len(xy)-2)
    span = distance[i+1]-distance[i]
    ratio = (position-distance[i])/span if span else 0
    point = xy[i]+ratio*(xy[i+1]-xy[i])
    return np.vstack([xy[:i+1], point]), point


def trip_animation(problem, route, full, background, output, frames, fps):
    ids = [c.city_id for c in problem.cities]
    city_pairs = pairs([ids[i] for i in route])
    legs = [(full[p], cumulative_distance(full[p])) for p in city_pairs]
    ends = np.cumsum([d[-1] for _, d in legs])
    if np.any(np.diff(np.r_[0, ends]) <= 0):
        raise ValueError('Un tramo del viaje no tiene longitud geométrica positiva')
    breakdown = problem.evaluate_route(route)
    fig, ax = plt.subplots(figsize=(11.6, 8.7), dpi=105)
    fig.subplots_adjust(left=.09, right=.97, bottom=.15, top=.82)
    make_axes(ax, problem, background)
    traveled = LineCollection([], colors='#bc3654', linewidths=2.0, zorder=4)
    ax.add_collection(traveled)
    traveler = ax.scatter([], [], s=95, c='#efb64a', edgecolors='#243545', linewidths=1, zorder=10)
    progress = ax.text(.015, .975, '', transform=ax.transAxes, va='top', fontsize=10, weight='bold',
                       bbox=dict(facecolor='white', edgecolor='none', alpha=.88, pad=3))
    fig.suptitle('Viaje por el circuito recomendado R2 · 47 capitales y regreso a Madrid',
                 x=.09, y=.96, ha='left', fontsize=15, weight='bold')
    fig.text(.09, .90, f'PTV · v = {fmt(problem.hour_value_eur_per_hour, 4)} €/h · Costo: {fmt(breakdown.total_cost_eur)} €', fontsize=12)
    seconds = round(breakdown.total_time_hours*3600)
    duration = f'{seconds//3600} h {seconds%3600//60:02d} min {seconds%60:02d} s'
    fig.text(.09, .855, f'Distancia vial: {fmt(breakdown.total_distance_km, 3)} km  |  Conducción: {duration}', fontsize=10)
    ax.legend(handles=[Line2D([0], [0], color='#d0d7df', label='Red PTV guardada'),
                       Line2D([0], [0], color='#bc3654', lw=2, label='Trayecto recorrido'),
                       Line2D([0], [0], marker='o', color='none', markerfacecolor='#efb64a',
                              markeredgecolor='#243545', label='Viajero')], loc='lower right', fontsize=9, framealpha=.94)
    fig.text(.09, .075, 'Avance según longitud geométrica; no representa tiempo real, visitas ni descansos.', fontsize=9)
    fig.text(.09, .045, 'R2: mejor entre 216 candidatas. Geometrías y costos PTV conservados; sin nuevas consultas.', fontsize=9, color='#526170')

    def update(frame):
        frame = min(frame, frames-1)
        fraction = frame/(frames-1)
        position = fraction*ends[-1]
        j = min(int(np.searchsorted(ends, position, side='right')), len(legs)-1)
        local = position-(ends[j-1] if j else 0)
        part, point = partial_path(*legs[j], local)
        traveled.set_segments([xy for xy, _ in legs[:j]]+[part])
        traveler.set_offsets([point])
        a, b = city_pairs[j]
        names = {c.city_id:c.name for c in problem.cities}
        progress.set_text(f'Tramo {j+1}/47: {names[a]} → {names[b]}  |  Progreso visual: {fraction:.0%}')
        return traveled, traveler, progress

    animation = FuncAnimation(fig, update, frames=frames+fps*2, interval=1000/fps, blit=False)
    animation.save(output/'viaje_ruta_recomendada_smi.gif', writer=PillowWriter(fps=fps))
    update(frames-1)
    fig.savefig(output/'viaje_ruta_recomendada_smi.png', dpi=160)
    plt.close(fig)
    return {'closed_arcs':len(legs), 'distance_km':breakdown.total_distance_km,
            'duration_hours':breakdown.total_time_hours, 'generalized_cost_eur':breakdown.total_cost_eur,
            'fuel_eur':breakdown.fuel_cost_eur, 'toll_incl_vat_eur':breakdown.toll_cost_eur,
            'traveler_finishes_at_last_stored_coordinate':True}


def comparison_animation(problem, traces, records, drawn, background, output, frames, fps):
    budget = max(r['objective_evaluations'] for r in records.values())
    # Dense early steps show NN's 47 starts; later steps cover the full 20,000 budget.
    early = np.geomspace(1, 300, max(3, frames//3)).astype(int)
    late = np.linspace(301, budget, frames-len(early)).astype(int)
    evaluations = sorted(set(early.tolist()+late.tolist()+[47, budget]))
    fig = plt.figure(figsize=(13.6, 8.7), dpi=100)
    ax = fig.add_axes([.07, .17, .61, .61])
    make_axes(ax, problem, background)
    info = fig.add_axes([.73, .48, .25, .31]); info.axis('off')
    curve = fig.add_axes([.75, .18, .22, .21])
    layers, texts, curves = {}, {}, {}
    ids = [c.city_id for c in problem.cities]
    madrid = ids.index('madrid')
    for i, method in enumerate(METHODS):
        layers[method] = LineCollection([], colors=COLORS[method], linewidths=1.45,
                                        linestyles='--' if method=='ga' else '-', alpha=.87, zorder=2+i*.3)
        ax.add_collection(layers[method])
        texts[method] = info.text(0, .86-i*.20, '', color=COLORS[method], fontsize=11,
                                 weight='bold', linespacing=1.5)
        curves[method], = curve.step([], [], where='post', color=COLORS[method], lw=1.4)
    curve.set(xscale='log', xlim=(1, budget), xlabel='Evaluaciones (escala log)', ylabel='Mejor costo (€)')
    all_costs = [p['best_cost_eur'] for trace in traces.values() for p in trace]
    curve.set_ylim(min(all_costs)*.97, max(all_costs)*1.025)
    curve.tick_params(labelsize=8); curve.xaxis.label.set_size(9); curve.yaxis.label.set_size(9)
    curve.grid(alpha=.25)
    cursor = curve.axvline(1, color='#344252', lw=1)
    fig.suptitle('Evolución de rutas · ACO, GA y métodos de referencia', x=.07, y=.97,
                 ha='left', fontsize=17, weight='bold')
    fig.text(.07, .915, f'PTV · v = {fmt(problem.hour_value_eur_per_hour, 4)} €/h · ACO/GA: semilla {records["aco"]["seed"]}', fontsize=12)
    fig.text(.07, .865, '20.000 evaluaciones por método; NN termina tras 47. Todas las rutas se rotan a Madrid.', fontsize=10)
    title = ax.text(.01, 1.04, '', transform=ax.transAxes, fontsize=11, weight='bold')
    info.text(0, 1.02, 'Mejor circuito observado', fontsize=11, weight='bold')
    fig.text(.07, .085, 'Una corrida por método; no representa las medianas ni la conclusión de las 30 semillas.', fontsize=10)
    fig.text(.07, .048, 'Rutas intermedias recuperadas por reproducción y contrastadas con cada mejora original.', fontsize=10)
    fig.text(.07, .016, 'El eje de evaluaciones no es tiempo de CPU. Sin interpolar rutas ni consultar la API.', fontsize=9, color='#526170')

    def update(frame):
        e = evaluations[min(frame, len(evaluations)-1)]
        title.set_text(f'Evaluación {e:,}/{budget:,}'.replace(',', '.'))
        cursor.set_xdata([e, e])
        for method in METHODS:
            event = at_evaluation(traces[method], e)
            if event is None:
                layers[method].set_segments([])
                texts[method].set_text(LABELS[method]+': sin evaluar')
                continue
            route = rotate(event['route_indices'], madrid)
            layers[method].set_segments([drawn[p] for p in pairs([ids[i] for i in route])])
            visible = [p for p in traces[method] if p['evaluations'] <= e]
            curves[method].set_data([p['evaluations'] for p in visible]+[e],
                                    [p['best_cost_eur'] for p in visible]+[event['best_cost_eur']])
            ended = ' · final' if e >= records[method]['objective_evaluations'] else ''
            texts[method].set_text(f'{LABELS[method]}{ended}\n{fmt(event["best_cost_eur"])} €')
        return tuple(layers.values())

    animation = FuncAnimation(fig, update, frames=len(evaluations)+fps*2, interval=1000/fps, blit=False)
    animation.save(output/'comparacion_metodos_smi.gif', writer=PillowWriter(fps=fps))
    update(len(evaluations)-1)
    fig.savefig(output/'comparacion_metodos_smi.png', dpi=160)
    plt.close(fig)
    return {'evaluation_frames':evaluations, 'no_future_routes':True,
            'native_final_costs_eur':{m:r['best_cost_eur'] for m, r in records.items()},
            'objective_evaluations':{m:r['objective_evaluations'] for m, r in records.items()}}


def execute(dataset, runs, winners, output, seed, frames, fps, resume=False, prepare_only=False):
    if frames < 12 or not 1 <= fps <= 20:
        raise ValueError('Se requieren al menos 12 cuadros y una velocidad entre 1 y 20 fps')
    if output.exists() and not resume:
        raise ValueError('La salida existe; use --resume o seleccione otra carpeta')
    verify_freeze(dataset)
    contract = read(runs/'contract.json')
    for p, digest in contract['code_sha256'].items():
        if sha(contract_path(p)) != digest:
            raise ValueError('Cambió el código de las corridas originales: '+p)
    cfg = read(runs/'effective_protocol.json')
    reference = 17094/2080
    scenario = next(i for i, v in enumerate(cfg['hour_values']) if v == reference)
    problem = load_economic_problem(dataset, reference)
    order, _, components = load_component_matrices(dataset)
    if order != [c.city_id for c in problem.cities]:
        raise ValueError('Orden de ciudades distinto del paquete congelado')
    records, source_paths = {}, [dataset/'freeze.json', runs/'contract.json', runs/'audit.json', winners]
    audit = read(runs/'audit.json')
    for method in METHODS:
        selected_seed = seed if method in ['aco', 'ga'] else 0
        p = runs/'runs'/f'{method}_scenario_{scenario}_seed_{selected_seed:02d}.json'
        row = read(p)
        if sha(p) != audit['run_sha256'][row['job_id']] or row['hour_value_eur_per_hour'] != reference:
            raise ValueError('Una corrida original cambió o corresponde a otra hora')
        records[method] = row; source_paths.append(p)
    sources = {str(p):sha(p) for p in source_paths}
    output.mkdir(parents=True, exist_ok=True)
    cache = output/'verified_traces.json'
    replayed = 0
    if cache.exists():
        stored = read(cache)
        if stored['source_sha256'] != sources:
            raise ValueError('Las trazas pertenecen a otros datos o corridas')
        traces = stored['traces']
        for method in METHODS:
            validate_trace(traces[method], records[method], problem)
    else:
        traces = {}
        for method, record in records.items():
            print(json.dumps({'status':'replaying', 'algorithm':method, 'seed':record['seed']}, ensure_ascii=False), flush=True)
            traces[method] = replay_run(record, problem); replayed += 1
            print(json.dumps({'status':'replay_matches_original', 'algorithm':method,
                              'improvements':len(traces[method]), 'cost_eur':record['best_cost_eur']}), flush=True)
        save(cache, {'source_sha256':sources, 'traces':traces})
    if prepare_only:
        return {'status':'TRACES_VERIFIED', 'replayed_searches':replayed, 'api_requests':0}
    ids = [c.city_id for c in problem.cities]; index = {cid:i for i, cid in enumerate(ids)}
    recommended = next(r for r in read(winners) if r['label'] in ['R2', 'E2'])
    closed = recommended['closed_tour_city_ids']
    if len(closed) != 48 or closed[0] != closed[-1]:
        raise ValueError('La ruta recomendada no contiene un ciclo de 47 arcos')
    route = rotate([index[c] for c in closed[:-1]], index['madrid'])
    problem.validate_route(route)
    breakdown = problem.evaluate_route(route)
    for actual, expected in [(breakdown.total_time_hours, recommended['duration_hours']['value']),
                             (breakdown.fuel_cost_eur+breakdown.toll_cost_eur, recommended['fixed_cost_eur']['value'])]:
        if not math.isclose(actual, expected, rel_tol=0, abs_tol=1e-8):
            raise ValueError('La ruta recomendada no reproduce los coeficientes del estudio')
    trip_pairs = set(pairs([ids[i] for i in route]))
    needed = set(trip_pairs)
    for trace in traces.values():
        for event in trace:
            needed.update(pairs([ids[i] for i in event['route_indices']]))
    print(json.dumps({'status':'loading_saved_geometries', 'route_arcs_required':len(needed)}), flush=True)
    drawn, full, background = load_geometries(dataset, needed, trip_pairs, components)
    trip = trip_animation(problem, route, full, background, output, frames, fps)
    print(json.dumps({'status':'trip_rendered', **trip}), flush=True)
    comparison = comparison_animation(problem, traces, records, drawn, background, output, frames, fps)
    gifs = {}
    for p in output.glob('*.gif'):
        with Image.open(p) as im:
            for i in range(im.n_frames):
                im.seek(i); im.convert('RGB').load()
            gifs[p.name] = {'frames':im.n_frames, 'size':im.size, 'sha256':sha(p)}
    if any(sha(p) != digest for p, digest in sources.items()):
        raise ValueError('Una fuente original cambió durante la generación')
    validation = {'status':'PTV_ANIMATIONS_VERIFIED', 'api_requests':0, 'replayed_searches_this_invocation':replayed,
                  'seed':seed, 'hour_value_eur_per_hour':reference, 'source_sha256':sources,
                  'renderer_sha256':sha(__file__), 'trace_sha256':sha(cache),
                  'all_replay_improvements_match_saved_histories':True, 'source_files_unchanged':True,
                  'geometry_count':len(background), 'all_geometry_hashes_verified':True,
                  'trip':trip, 'comparison':comparison, 'gifs':gifs}
    save(output/'validation.json', validation)
    return validation


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset', type=Path, default=DATA)
    p.add_argument('--runs', type=Path, default=RUNS)
    p.add_argument('--winners', type=Path, default=WINNERS)
    p.add_argument('--output', type=Path, default=Path('results/reproducible/ptv_animaciones'))
    p.add_argument('--seed', type=int, default=0)
    p.add_argument('--frames', type=int, default=84)
    p.add_argument('--fps', type=int, default=7)
    p.add_argument('--resume', action='store_true')
    p.add_argument('--prepare-only', action='store_true')
    a = p.parse_args()
    result = execute(a.dataset, a.runs, a.winners, a.output, a.seed, a.frames, a.fps, a.resume, a.prepare_only)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
