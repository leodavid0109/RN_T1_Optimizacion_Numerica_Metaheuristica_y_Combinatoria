"""Paquete PTV local de componentes congelados; no conoce el valor de la hora."""
from __future__ import annotations

import csv
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import shutil
import sqlite3
from uuid import uuid4

import numpy as np

from src.config import load_config
from .etl.economics import load_fuel_economics
from .etl.ptv_collection import atomic_json, canonical, digest, load_json, normalized_route

DEFAULT_COLLECTION = Path('data/raw/ptv_routes/spain_access_revision_20261209_r1')
DEFAULT_OUTPUT = Path('data/datasets/spain_tsp_economic_ptv_20261209_r1')
HISTORICAL = (Path('data/datasets/spain_tsp_2026'), Path('data/datasets/spain_tsp_economic_20261013'))
MATRICES = {'distance_km.csv': 'distance_km', 'duration_hours.csv': 'duration_hours',
            'fuel_cost_eur.csv': 'fuel_eur', 'toll_cost_eur.csv': 'toll_eur_base',
            'fixed_cost_eur.csv': 'fixed_cost_eur'}


def file_hash(path):
    h = sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def tree_hashes(root):
    return {str(p.relative_to(root)): file_hash(p) for p in sorted(root.rglob('*')) if p.is_file()}


def check_source_seal(root):
    seal = load_json(root / 'acquisition_snapshot.json')
    for name, expected in seal['sha256'].items():
        if file_hash(root / name) != expected:
            raise ValueError(f'La fuente cambió desde su adquisición: {name}')
    return {**seal['sha256'], 'acquisition_snapshot.json': file_hash(root / 'acquisition_snapshot.json')}


def source_rows(root, plan):
    """Recomprueba respuesta, netos, IVA, duración y geometría desde SQLite de solo lectura."""
    db = sqlite3.connect((root / 'collection.sqlite3').resolve().as_uri() + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    seen = set()
    try:
        for row in db.execute('SELECT * FROM routes ORDER BY ordinal'):
            route = plan['routes'][row['ordinal']]
            if row['status'] != 'received' or row['request_id'] != route['request_id']:
                raise ValueError('Ruta no recibida o identidad incompatible con el plan')
            pair = (route['origin_id'], route['destination_id'])
            if pair in seen or pair[0] == pair[1]:
                raise ValueError('Arco dirigido repetido o diagonal en la fuente')
            seen.add(pair)
            raw = json.loads(row['response_json'])
            if digest(raw) != row['response_sha256']:
                raise ValueError('Hash de respuesta incompatible')
            stored = json.loads(row['normalized_json'])
            checked = normalized_route(raw, route, plan, row['received_at'])
            for key in ('distance_m', 'duration_s', 'toll_excl_vat_eur', 'toll_incl_vat_eur',
                        'vat_status', 'vat_breakdown', 'geometry_sha256'):
                if checked[key] != stored[key]:
                    raise ValueError(f'Normalización inconsistente: {key}')
            if (checked['violated'] or checked['contains_approximated_sections']
                    or checked['toll_incl_vat_eur'] is None):
                raise ValueError('Restricción, tarifa aproximada o IVA desconocido en el paquete')
            yield route, checked, row['response_sha256']
        expected = {(a, b) for a in plan['city_order'] for b in plan['city_order'] if a != b}
        if seen != expected:
            raise ValueError('La fuente no cubre todos los pares dirigidos')
    finally:
        db.close()


def write_rows(path, rows):
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def read_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def component(route, normalized, response_hash, consumption, price):
    distance = normalized['distance_m'] / 1000
    hours = normalized['duration_s'] / 3600
    fuel = distance * consumption / 100 * price
    toll = float(normalized['toll_incl_vat_eur'])
    if any(not math.isfinite(v) or v < 0 for v in (distance, hours, fuel, toll)) or distance == 0 or hours == 0:
        raise ValueError('Componente no finito, negativo o ruta de duración/distancia nula')
    return dict(origin_id=route['origin_id'], destination_id=route['destination_id'],
        request_id=route['request_id'], response_sha256=response_hash,
        geometry_sha256=normalized['geometry_sha256'], distance_m=normalized['distance_m'],
        duration_s=normalized['duration_s'], distance_km=distance, duration_hours=hours,
        fuel_eur=fuel, toll_eur_base=normalized['toll_incl_vat_eur'], fixed_cost_eur=fuel+toll,
        provider_net_toll_eur=normalized['toll_excl_vat_eur'], vat_status=normalized['vat_status'],
        vat_breakdown_json=canonical(normalized['vat_breakdown']),
        toll_status='PTV_ACCEPTED_EXPERIMENTAL_ASSUMPTION',
        departure_time=normalized['departure_time'])


def verify_freeze(root, *, include_geometries=True):
    seal = load_json(root / 'freeze.json')
    for name, expected in seal['sha256'].items():
        if not include_geometries and name == 'route_geometries.geojsonl.gz':
            continue
        if file_hash(root / name) != expected:
            raise ValueError(f'Componente congelado modificado: {name}')
    actual = {str(p.relative_to(root)) for p in root.rglob('*') if p.is_file()}
    if actual != set(seal['sha256']) | {'freeze.json'}:
        raise ValueError('El paquete contiene archivos ausentes o ajenos al sello')
    return seal


def load_component_matrices(root):
    """Valida estructura, orden y correspondencia entre componentes y matrices."""
    root = Path(root)
    cities = read_rows(root / 'cities.csv')
    order = [r['city_id'] for r in cities]
    n = len(order)
    if len(set(order)) != n:
        raise ValueError('Ciudades repetidas')
    matrices = {}
    for filename, key in MATRICES.items():
        with (root / filename).open(encoding='utf-8', newline='') as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != ['city_id', *order]:
                raise ValueError(f'Columnas fuera de orden: {filename}')
            rows = list(reader)
        if [r['city_id'] for r in rows] != order:
            raise ValueError(f'Filas fuera de orden: {filename}')
        matrix = np.array([[float(r[c]) for c in order] for r in rows])
        if (matrix.shape != (n, n) or not np.isfinite(matrix).all() or (matrix < 0).any()
                or np.any(np.diag(matrix) != 0)):
            raise ValueError(f'Matriz inválida: {filename}')
        matrix.setflags(write=False)
        matrices[key] = matrix
    if not np.allclose(matrices['fixed_cost_eur'], matrices['fuel_eur'] + matrices['toll_eur_base'], rtol=0, atol=1e-10):
        raise ValueError('Costo fijo no reproduce combustible + peaje')
    components = read_rows(root / 'toll_components.csv')
    index, seen = {c: i for i, c in enumerate(order)}, set()
    for row in components:
        pair = row['origin_id'], row['destination_id']
        if pair in seen or pair[0] == pair[1] or any(c not in index for c in pair):
            raise ValueError('Componente repetido o par inválido')
        seen.add(pair)
        i, j = (index[c] for c in pair)
        for key in MATRICES.values():
            if not math.isclose(float(row[key]), matrices[key][i, j], rel_tol=0, abs_tol=1e-10):
                raise ValueError(f'Componente no reproduce matriz: {key}')
    if seen != {(a, b) for a in order for b in order if a != b}:
        raise ValueError('Componentes incompletos')
    return order, matrices, components


def build_bundle(collection=DEFAULT_COLLECTION, output=DEFAULT_OUTPUT,
                 economics_path=Path('configs/tsp_economics.yaml'),
                 acceptance_path=Path('configs/tsp_ptv_acceptance.yaml'),
                 catalog_path=Path('data/datasets/spain_tsp_2026/cities.csv')):
    collection, output = Path(collection), Path(output)
    if output.exists():
        raise ValueError('El paquete ya existe; verificarlo o elegir un destino nuevo, nunca sobrescribir')
    # Una carpeta hermana de destino mantiene el histórico fuera de cualquier movimiento.
    workspace = Path.cwd().resolve()
    if not output.resolve().is_relative_to(workspace):
        raise ValueError('El paquete debe quedar dentro del repositorio')
    acceptance = load_config(acceptance_path)
    if not acceptance.get('accepted_for_experimental_matrix') or Path(acceptance['collection']).resolve() != collection.resolve():
        raise ValueError('Falta aceptación explícita de esta colección')
    before = check_source_seal(collection)
    historical_before = {str(p): tree_hashes(p) for p in HISTORICAL}
    economics = load_fuel_economics(economics_path)
    consumption, price = economics.consumption(), economics.price_eur_per_liter
    if price is None:
        raise ValueError('El combustible no tiene precio declarado')
    plan = load_json(collection / 'manifest.json')
    order = plan['city_order']
    if len(order) != 47 or len(plan['routes']) != 2162:
        raise ValueError('La colección debe contener 47 nodos y 2.162 arcos')
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_name(output.name + '.building-' + uuid4().hex[:8])
    staging.mkdir()
    rows, points = [], {}
    with (staging / 'route_geometries.geojsonl.gz').open('wb') as binary:
        with gzip.GzipFile(filename='', mode='wb', fileobj=binary, mtime=0) as geometry_file:
            for route, normalized, response_hash in source_rows(collection, plan):
                row = component(route, normalized, response_hash, consumption, price)
                rows.append(row)
                for city, point in ((route['origin_id'], route['origin_lon_lat']), (route['destination_id'], route['destination_lon_lat'])):
                    if city in points and points[city] != point:
                        raise ValueError('Un nodo tiene varios accesos solicitados')
                    points[city] = point
                geometry_file.write((canonical({'type': 'Feature', 'geometry': normalized['geometry'],
                    'properties': {k: row[k] for k in ('origin_id', 'destination_id', 'request_id', 'response_sha256', 'geometry_sha256')}}) + '\n').encode('utf-8'))
    write_rows(staging / 'toll_components.csv', rows)
    by_pair = {(r['origin_id'], r['destination_id']): r for r in rows}
    for filename, key in MATRICES.items():
        write_rows(staging / filename, [{'city_id': a, **{b: (0 if a == b else by_pair[a, b][key]) for b in order}} for a in order])
    catalog = {r['city_id']: r for r in read_rows(catalog_path)}
    city_rows = []
    for city in order:
        row = dict(catalog[city])
        for key in ('latitude', 'longitude', 'source_url'):
            row['catalog_' + key] = row[key]
        row.update(latitude=points[city][1], longitude=points[city][0],
                   source_url='source_manifest.json#sha256=' + before['manifest.json'],
                   consulted_on=acceptance['decision_date_local'], coordinate_status='verificada',
                   representative_point_definition='Acceso vial solicitado de la colección PTV; coordenada de catálogo IGN conservada en columnas catalog_*')
        city_rows.append(row)
    write_rows(staging / 'cities.csv', city_rows)
    shutil.copyfile(collection / 'manifest.json', staging / 'source_manifest.json')
    shutil.copyfile(economics_path, staging / 'fuel_assumptions.yaml')
    shutil.copyfile(acceptance_path, staging / 'tariff_acceptance.yaml')
    if before != check_source_seal(collection) or historical_before != {str(p): tree_hashes(p) for p in HISTORICAL}:
        raise ValueError('La fuente o el histórico cambió durante la construcción')
    metadata = dict(schema_version=1, bundle_type='PTV_FROZEN_COMPONENTS', provider='PTV',
        city_count=47, route_count=2162, departure_time=plan['departure_time'],
        objective='C(v) = fixed_cost_eur + v * duration_hours',
        fixed_cost_definition='fuel_eur + saved_provider_toll_including_vat_eur',
        hour_value_is_experiment_parameter=True, precomputed_hour_value_matrices=False,
        consumption_l_per_100km=consumption, fuel_price_eur_per_l=price,
        fuel_price_reference_date=economics.price_reference_date,
        fuel_price_is_preserved_historical_assumption_for_ptv_date=True,
        toll_status='PTV_ACCEPTED_EXPERIMENTAL_ASSUMPTION', official_tariffs_certified=False,
        source_collection=str(collection), source_sha256=before,
        historical_sha256=historical_before, historical_unchanged=True,
        geometry_storage='route_geometries.geojsonl.gz', new_api_requests=0,
        matrices=MATRICES, cost_scope={'included': ['fuel', 'tolls', 'driving_time'],
            'excluded': ['service_time', 'rests', 'maintenance', 'insurance', 'depreciation']})
    atomic_json(staging / 'metadata.json', metadata)
    (staging / 'README.md').write_text('''# Paquete económico PTV: componentes congelados

47 ciudades, 2.162 rutas dirigidas; adquisición 09-12-2026 10:00 +01:00.
`fixed_cost_eur.csv` = combustible + peaje con IVA guardado.
`duration_hours.csv` contiene horas, no minutos ni segundos.
Cada experimento construye C(v) = fixed_cost_eur + v * duration_hours en memoria.
No hay matrices congeladas para un valor horario específico.

Distancia, tiempo, peaje y geometría corresponden a la misma respuesta PTV.
`toll_components.csv` conserva el desglose, netos, IVA, solicitud y hashes.
`cities.csv` usa accesos solicitados; mantiene las coordenadas IGN en catalog_*.
`route_geometries.geojsonl.gz` enlaza cada trazado con su solicitud y hash.
El recorrido TSP es dirigido y cerrado: invertir el sentido puede cambiar el costo.

Combustible: 5,4 L/100 km y 1,849098398 EUR/L; se conserva el precio histórico
de octubre como supuesto controlado, no como cotización de diciembre.
No se redondea el combustible a céntimos por arco antes de optimizar.
Los peajes se aceptaron por acuerdo como estimaciones del proveedor; los ceros
y la aplicación de AP-9 siguen pendientes de revisión oficial. Véase tariff_acceptance.yaml.
No hay alternativas sin peaje adquiridas: estudiar v cambia el orden del tour
entre los arcos disponibles, no genera nuevos itinerarios entre dos ciudades.

El histórico ORS se mantiene intacto. freeze.json sella los archivos de este paquete.
No modificar ni sobrescribir: construir una versión nueva si cambian los datos.
Datos locales del proveedor: revisar términos antes de redistribuir.
''', encoding='utf-8')
    load_component_matrices(staging)
    atomic_json(staging / 'freeze.json', {'schema_version': 1, 'status': 'FROZEN_COMPONENTS', 'sha256': tree_hashes(staging)})
    staging.rename(output)
    return verify_bundle(output)


def verify_bundle(root):
    root = Path(root)
    verify_freeze(root)
    metadata = load_json(root / 'metadata.json')
    order, matrices, rows = load_component_matrices(root)
    collection = Path(metadata['source_collection'])
    if check_source_seal(collection) != metadata['source_sha256']:
        raise ValueError('La colección fuente ya no coincide con el paquete')
    economics = load_fuel_economics(root / 'fuel_assumptions.yaml')
    expected_rows = {(r['origin_id'], r['destination_id']): r for r in rows}
    plan = load_json(collection / 'manifest.json')
    for route, normalized, response_hash in source_rows(collection, plan):
        expected = component(route, normalized, response_hash, economics.consumption(), economics.price_eur_per_liter)
        saved = expected_rows[route['origin_id'], route['destination_id']]
        if any(str(value) != saved[key] for key, value in expected.items()):
            raise ValueError('Un componente no reproduce la fuente PTV y los supuestos de combustible')
    geometries = set()
    with gzip.open(root / 'route_geometries.geojsonl.gz', 'rt', encoding='utf-8') as stream:
        for line in stream:
            feature = json.loads(line)
            properties = feature['properties']
            pair = properties['origin_id'], properties['destination_id']
            if pair in geometries or pair not in expected_rows:
                raise ValueError('Geometría duplicada o desconocida')
            if digest(feature['geometry']) != expected_rows[pair]['geometry_sha256']:
                raise ValueError('La geometría no reproduce su respuesta')
            if any(properties[k] != expected_rows[pair][k] for k in ('request_id', 'response_sha256', 'geometry_sha256')):
                raise ValueError('Procedencia de geometría incompatible')
            geometries.add(pair)
    if geometries != set(expected_rows):
        raise ValueError('Geometrías incompletas')
    historical_ok = all(tree_hashes(Path(p)) == hashes for p, hashes in metadata['historical_sha256'].items())
    if not historical_ok:
        raise ValueError('El histórico ORS cambió')
    if check_source_seal(collection) != metadata['source_sha256']:
        raise ValueError('La fuente PTV cambió durante la verificación')
    zero = np.eye(len(order), dtype=bool)
    return dict(status='VERIFIED_FROZEN_COMPONENTS', cities=len(order), routes=len(rows),
        geometries=len(geometries), all_vat_prices_available=True,
        off_diagonal_fixed_cost_positive=bool((matrices['fixed_cost_eur'][~zero] > 0).all()),
        directed_asymmetric=bool(not np.allclose(matrices['fixed_cost_eur'], matrices['fixed_cost_eur'].T)),
        component_identities_verified=True, source_responses_recomputed=True,
        original_ptv_unchanged=True, historical_ors_unchanged=historical_ok,
        freeze_sha256=file_hash(root / 'freeze.json'), new_api_requests=0, experiments_run=0)
