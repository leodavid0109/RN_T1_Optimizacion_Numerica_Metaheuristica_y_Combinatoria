"""Carga offline de componentes económicos y construcción de C(v) en memoria.

El paquete PTV congela combustible+peaje y duración por separado, con hashes
y correspondencia con el desglose por arco. Su referencia horaria pertenece
al protocolo, no a los datos. Los importes PTV son supuestos aceptados.

Se conserva la carga del histórico ORS de octubre y la comprobación contra
sus matrices publicadas v=10,25,50. Esos peajes históricos mezclan proxies,
ceros asumidos e inferencias; no se transfieren a la nueva instancia PTV.
"""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

from .cities import load_city_catalog
from .problem import TSPProblem
from .ptv_economic_bundle import load_component_matrices, verify_freeze

DEFAULT_DATASET = "data/datasets/spain_tsp_economic_20261013"
PUBLISHED_HOUR_VALUES = (10, 25, 50)
SCOPE_WITH_TOLLS = "MODELO A EXPERIMENTAL: peajes proxy/supuestos, no es un tarifario verificado"
SCOPE_WITHOUT_TOLLS = "BASELINE SIN PEAJES: v*T + combustible; no es el costo económico total"


def load_economic_problem(
    dataset_dir: str | Path = DEFAULT_DATASET,
    hour_value: float = 25.0,
    include_tolls: bool = True,
    verify: bool = True,
) -> TSPProblem:
    """Construye el problema dirigido de 47 ciudades con los componentes del paquete económico."""
    root = Path(dataset_dir)
    if (root / 'freeze.json').is_file():
        # La nueva instancia usa componentes sellados para cualquier v, sin CSV de costo por v.
        if verify:
            verify_freeze(root, include_geometries=False)
        cities = load_city_catalog(root / 'cities.csv')
        _, matrices, _ = load_component_matrices(root)
        problem = TSPProblem(cities, matrices['distance_km'], matrices['duration_hours'],
                             matrices['toll_eur_base'] if include_tolls else np.zeros((len(cities), len(cities))),
                             matrices['fuel_eur'], hour_value)
        problem.model_name = 'model_a_ptv_accepted_assumptions' if include_tolls else 'baseline_ptv_sin_peajes'
        problem.scope = ('MODELO A PTV: importes aceptados como supuesto; certificación oficial pendiente'
                         if include_tolls else SCOPE_WITHOUT_TOLLS)
        return problem
    cities = load_city_catalog(root / "cities.csv")
    n = len(cities)
    index = {city.city_id: i for i, city in enumerate(cities)}
    distance, hours, fuel, toll = (np.zeros((n, n)) for _ in range(4))
    seen = np.zeros((n, n), dtype=bool)
    with (root / "toll_components.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            i, j = index[row["origin_id"]], index[row["destination_id"]]
            if i == j or seen[i, j]:
                raise ValueError(f"arco repetido o inválido: {row['origin_id']} -> {row['destination_id']}")
            seen[i, j] = True
            distance[i, j] = float(row["distance_km"])
            hours[i, j] = float(row["duration_hours"])
            fuel[i, j] = float(row["fuel_eur"])
            toll[i, j] = float(row["toll_eur_base"])
    off_diagonal = ~np.eye(n, dtype=bool)
    if not seen[off_diagonal].all():
        raise ValueError("toll_components.csv no cubre todos los arcos dirigidos")

    problem = TSPProblem(cities, distance, hours, toll if include_tolls else np.zeros((n, n)), fuel, hour_value)
    problem.model_name = "model_a_economico_experimental" if include_tolls else "baseline_sin_peajes"
    problem.scope = SCOPE_WITH_TOLLS if include_tolls else SCOPE_WITHOUT_TOLLS
    if verify and include_tolls:
        _verify_against_published(problem, root, hour_value)
    return problem


def load_published_matrix(path: str | Path, city_ids: list[str]) -> np.ndarray:
    """Lee una matriz publicada (``city_id`` + 47 columnas) validando el orden de las ciudades."""
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if [row["city_id"] for row in rows] != city_ids:
        raise ValueError(f"el orden de ciudades de {Path(path).name} no coincide con cities.csv")
    return np.array([[float(row[city]) for city in city_ids] for row in rows])


def _verify_against_published(problem: TSPProblem, root: Path, hour_value: float) -> None:
    if not float(hour_value).is_integer() or int(hour_value) not in PUBLISHED_HOUR_VALUES:
        return  # valor sin matriz publicada: no hay contra qué comparar
    path = root / f"model_a_v{int(hour_value)}_eur.csv"
    if not path.exists():
        return
    published = load_published_matrix(path, [city.city_id for city in problem.cities])
    if not np.allclose(problem.cost_matrix_for_hour(hour_value), published, rtol=0.0, atol=1e-6):
        raise ValueError(f"los componentes no reproducen {path.name}: revise el paquete de datos")
