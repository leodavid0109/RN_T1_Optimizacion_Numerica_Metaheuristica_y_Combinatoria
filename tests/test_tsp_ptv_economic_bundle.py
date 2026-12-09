from copy import deepcopy
import json

import numpy as np
import pytest

from src.config import load_config
from src.tsp.hour_value import load_hour_reference
from src.tsp.ptv_economic_bundle import (
    MATRICES, component, file_hash, load_component_matrices, tree_hashes, verify_freeze, write_rows,
)
from src.tsp.etl.ptv_collection import atomic_json


@pytest.fixture
def small_bundle(tmp_path):
    tmp_path = tmp_path / 'bundle'
    tmp_path.mkdir()
    order = ['a', 'b', 'c']
    write_rows(tmp_path / 'cities.csv', [{'city_id': c} for c in order])
    rows = []
    for i, a in enumerate(order):
        for j, b in enumerate(order):
            if a != b:
                rows.append(dict(origin_id=a, destination_id=b, distance_km=10+i+j,
                    duration_hours=0.2+i/10+j/20, fuel_eur=1+i/10,
                    toll_eur_base=2+j/10, fixed_cost_eur=3+(i+j)/10))
    write_rows(tmp_path / 'toll_components.csv', rows)
    by_pair = {(r['origin_id'], r['destination_id']): r for r in rows}
    for filename, key in MATRICES.items():
        write_rows(tmp_path / filename, [{'city_id': a, **{b: (0 if a == b else by_pair[a, b][key]) for b in order}} for a in order])
    atomic_json(tmp_path / 'freeze.json', {'sha256': tree_hashes(tmp_path)})
    return tmp_path


def test_any_hour_value_uses_same_frozen_components(small_bundle):
    before = tree_hashes(small_bundle)
    verify_freeze(small_bundle)
    _, matrices, _ = load_component_matrices(small_bundle)
    v = load_hour_reference('configs/tsp_hour_value.yaml')['eur_per_hour']
    base, hours = matrices['fixed_cost_eur'], matrices['duration_hours']
    assert np.allclose((base + 2*v*hours) - (base + v*hours), v*hours)
    assert before == tree_hashes(small_bundle)
    assert not base.flags.writeable and not hours.flags.writeable


def test_tampering_is_rejected_before_loading(small_bundle):
    with (small_bundle / 'duration_hours.csv').open('a') as stream:
        stream.write('\n')
    with pytest.raises(ValueError, match='congelado modificado'):
        verify_freeze(small_bundle)


def test_reordered_destination_columns_are_rejected(small_bundle):
    path = small_bundle / 'duration_hours.csv'
    text = path.read_text().replace('city_id,a,b,c', 'city_id,b,a,c')
    path.write_text(text)
    with pytest.raises(ValueError, match='Columnas fuera de orden'):
        load_component_matrices(small_bundle)


def test_missing_arc_is_not_interpreted_as_zero(small_bundle):
    path = small_bundle / 'toll_components.csv'
    lines = path.read_text().splitlines()
    path.write_text('\n'.join(lines[:-1]) + '\n')
    with pytest.raises(ValueError, match='incompletos'):
        load_component_matrices(small_bundle)


def test_source_units_and_saved_vat_price_are_preserved():
    normalized = dict(distance_m=12345, duration_s=1800, toll_incl_vat_eur='2.45',
        toll_excl_vat_eur='2.02', geometry_sha256='g', vat_status='ES_21_PERCENT_APPLIED',
        vat_breakdown=[], departure_time='2026-12-09T10:00:00+01:00')
    route = dict(origin_id='a', destination_id='b', request_id='r')
    before = deepcopy(normalized)
    result = component(route, normalized, 'response', 5.4, 1.849098398)
    assert result['duration_hours'] == 0.5
    assert result['distance_km'] == 12.345
    assert result['fuel_eur'] == pytest.approx(12.345 * 0.054 * 1.849098398)
    assert result['toll_eur_base'] == '2.45'  # no reconstruir o redondear otra vez el peaje
    assert result['fixed_cost_eur'] == pytest.approx(result['fuel_eur'] + 2.45)
    assert normalized == before


def test_hour_reference_is_annual_salary_with_fourteen_payments():
    reference = load_hour_reference('configs/tsp_hour_value.yaml')
    assert reference['annual_gross_eur'] == 1221*14 == 17094
    assert reference['eur_per_hour'] == pytest.approx(17094/2080)
    assert reference['eur_per_hour'] != 9.55


def test_invalid_hour_reference_is_rejected(tmp_path):
    reference = load_config('configs/tsp_hour_value.yaml')
    reference['annual_gross_eur'] = 1221*12
    path = tmp_path / 'wrong.json'
    path.write_text(json.dumps(reference), encoding='utf-8')
    with pytest.raises(ValueError, match='mensual y anual incompatibles'):
        load_hour_reference(path)


def test_protocol_hash_rejects_changed_hour_reference(tmp_path, small_bundle):
    from src.tsp.protocol import load_protocol
    cfg = load_config('configs/tsp_protocol.yaml')
    cfg['dataset'] = str(small_bundle)
    cfg['dataset_freeze_sha256'] = file_hash(small_bundle / 'freeze.json')
    reference = tmp_path / 'reference.yaml'
    reference.write_text('changed', encoding='utf-8')
    cfg['hour_reference_config'] = str(reference)
    target = tmp_path / 'protocol.json'
    target.write_text(json.dumps(cfg), encoding='utf-8')
    with pytest.raises(ValueError, match='referencia horaria cambió'):
        load_protocol(target)
