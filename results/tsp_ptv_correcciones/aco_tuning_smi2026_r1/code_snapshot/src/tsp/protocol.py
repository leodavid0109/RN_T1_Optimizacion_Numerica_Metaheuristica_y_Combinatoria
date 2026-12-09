"""Carga el contrato común de las corridas finales de ACO y GA."""
from pathlib import Path
import math

from src.config import load_config
from src.tsp.hour_value import load_hour_reference
from src.tsp.ptv_economic_bundle import file_hash, verify_freeze


def load_protocol(path: str | Path) -> dict:
    cfg = load_config(path)
    if cfg.get("schema_version") not in (1, 2) or cfg.get("seeds") != list(range(30)):
        raise ValueError("el protocolo común requiere esquema 1/2 y semillas 0 a 29")
    if cfg.get("objective_budget_each") != 20000:
        raise ValueError("el protocolo común requiere 20.000 evaluaciones")
    if cfg['schema_version'] == 1 and cfg.get('hour_values') != [10, 25, 50]:
        raise ValueError('el protocolo histórico requiere v=10,25,50')
    if cfg['schema_version'] == 2:
        root = Path(cfg['dataset'])
        if file_hash(root / 'freeze.json') != cfg['dataset_freeze_sha256']:
            raise ValueError('El sello del paquete no coincide con el protocolo común')
        verify_freeze(root, include_geometries=False)
        if cfg.get('fixed_matrix') != 'fixed_cost_eur.csv' or cfg.get('duration_matrix') != 'duration_hours.csv':
            raise ValueError('El contrato requiere costo fijo en EUR y duración en horas')
        reference_path = Path(cfg['hour_reference_config'])
        if file_hash(reference_path) != cfg['hour_reference_sha256']:
            raise ValueError('La referencia horaria cambió; versionar el protocolo')
        reference = load_hour_reference(reference_path)
        cfg['hour_reference'] = reference
        value = reference['eur_per_hour']
        multipliers = cfg['comparison_hour_multipliers']
        if (len(multipliers) != 3 or len(set(multipliers)) != 3 or 1.0 not in multipliers
                or any(not math.isfinite(float(m)) or m < 0 for m in multipliers)):
            raise ValueError('Se requieren tres escenarios distintos e incluir la referencia 1x')
        cfg['hour_values'] = [m * value for m in multipliers]
        cfg['aco_tuning']['hour_value'] = value * cfg['aco_tuning']['hour_value_multiplier']
        sensitivity = cfg['sensitivity']
        for key in ('hour_min', 'hour_max', 'coarse_step', 'refinement_step'):
            sensitivity[key] = value * sensitivity[key + '_reference_multiplier']
        if (sensitivity['hour_min'] < 0 or sensitivity['hour_max'] <= sensitivity['hour_min']
                or not 0 < sensitivity['refinement_step'] < sensitivity['coarse_step']
                or any(not math.isfinite(sensitivity[k]) for k in ('hour_min', 'hour_max', 'coarse_step', 'refinement_step'))):
            raise ValueError('Rango o pasos de sensibilidad inválidos')
        cfg['primary_hour_value_eur_per_hour'] = value
    if set(cfg["seeds"]) & set(cfg["aco_tuning"]["seeds"]):
        raise ValueError("las semillas de ajuste y finales deben ser distintas")
    if set(cfg.get("algorithms", [])) != {"aco", "ga"} or not cfg.get("include_tolls"):
        raise ValueError("la comparación común requiere ACO y GA con la misma matriz económica")
    if not (Path(cfg["dataset"]) / "toll_components.csv").is_file():
        raise ValueError("faltan los componentes del dataset común")
    return cfg
