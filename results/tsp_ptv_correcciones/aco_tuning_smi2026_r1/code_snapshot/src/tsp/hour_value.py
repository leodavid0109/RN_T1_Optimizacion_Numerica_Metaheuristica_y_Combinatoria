"""Conversión explícita de salario anual a referencia horaria del modelo."""
import math
from src.config import load_config


def load_hour_reference(path):
    cfg = load_config(path)
    annual = float(cfg['annual_gross_eur'])
    hours = float(cfg['assumed_weekly_hours']) * float(cfg['assumed_weeks_per_year'])
    if (cfg.get('schema_version') != 1 or not math.isfinite(annual) or annual <= 0
            or not math.isfinite(hours) or hours <= 0):
        raise ValueError('Salario anual u horas de referencia inválidos')
    if not math.isclose(annual, float(cfg['monthly_gross_eur']) * int(cfg['payments_per_year']), rel_tol=0, abs_tol=1e-9):
        raise ValueError('Salario mensual y anual incompatibles')
    return {**cfg, 'assumed_annual_hours': hours, 'eur_per_hour': annual / hours}
