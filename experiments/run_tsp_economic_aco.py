"""Run paired 30-seed ACO repetitions on the complete experimental Model A.

The baseline experiment lives in ``run_tsp_baseline_repetitions``. This module
only reads the already built economic bundle; it does not use network access.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from statistics import mean, stdev
from time import perf_counter

import numpy as np

from experiments.run_tsp_baseline_repetitions import DEFAULT_SEEDS, DEFAULT_DATASET
from src.tsp import AntSystem, City, TSPProblem
from src.tsp.protocol import load_protocol
from src.tsp.economic_dataset import load_economic_problem


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data/datasets/spain_tsp_economic_20261013"
DEFAULT_OUTPUT_JSON = ROOT / "data/processed/tsp/model_a_experimental_aco_30_runs.json"
HOURS = (10.0, 25.0, 50.0)


def load_model_a_problem(bundle_dir: Path, dataset_dir: Path, hour_value: float):
    if (bundle_dir / 'freeze.json').is_file():
        if bundle_dir.resolve() != dataset_dir.resolve():
            raise ValueError('El paquete PTV debe usar su propio catálogo de accesos, sin mezclar el histórico ORS')
        problem = load_economic_problem(bundle_dir, hour_value)
        return problem, problem.cities
    with (dataset_dir / "cities.csv").open(encoding="utf-8", newline="") as stream:
        cities = tuple(City(**{**row, "latitude": float(row["latitude"]),
                               "longitude": float(row["longitude"])})
                       for row in csv.DictReader(stream))
    order = tuple(city.city_id for city in cities)
    if len(order) != 47 or len(set(order)) != 47:
        raise ValueError("el catálogo del TSP debe contener 47 ciudades únicas")
    index = {city: i for i, city in enumerate(order)}
    distance = np.zeros((47, 47), dtype=float)
    duration = np.zeros((47, 47), dtype=float)
    fuel = np.zeros((47, 47), dtype=float)
    toll = np.zeros((47, 47), dtype=float)
    with (bundle_dir / "toll_components.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    expected = 47 * 46
    if len(rows) != expected or len({(row["origin_id"], row["destination_id"]) for row in rows}) != expected:
        raise ValueError("toll_components.csv no contiene los 2.162 arcos únicos")
    for row in rows:
        i, j = index[row["origin_id"]], index[row["destination_id"]]
        distance[i, j] = float(row["distance_km"])
        duration[i, j] = float(row["duration_hours"])
        fuel[i, j] = float(row["fuel_eur"])
        toll[i, j] = float(row["toll_eur_base"])
    for matrix, label in ((distance, "distance"), (duration, "duration"),
                          (fuel, "fuel"), (toll, "toll")):
        if not np.all(np.isfinite(matrix)) or np.any(matrix < 0):
            raise ValueError(f"componente {label} inválido")
    problem = TSPProblem(cities, distance, duration, toll, fuel, hour_value)
    with (bundle_dir / f"model_a_v{int(hour_value)}_eur.csv").open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        matrix_rows = list(csv.DictReader(stream))
    expected_matrix = np.array([[float(row[city]) for city in order] for row in matrix_rows])
    if not np.allclose(problem.cost_matrix_eur, expected_matrix, rtol=1e-12, atol=1e-10):
        raise ValueError("TSPProblem no reproduce el costo publicado del Modelo A")
    return problem, cities


def run_repetitions(
    *, bundle_dir: Path = DEFAULT_OUTPUT, dataset_dir: Path = DEFAULT_DATASET,
    hour_values: tuple[float, ...] = HOURS, seeds: tuple[int, ...] = DEFAULT_SEEDS,
    budget: int = 100, aco_params: dict | None = None,
) -> dict:
    if len(seeds) != 30 or len(set(seeds)) != 30:
        raise ValueError("el protocolo requiere 30 semillas independientes")
    records = []
    summaries = []
    for value in hour_values:
        problem, cities = load_model_a_problem(bundle_dir, dataset_dir, value)
        results = []
        for seed in seeds:
            started = perf_counter()
            parameters = aco_params or {"n_ants": 10, "alpha": 1.0, "beta": 2.0,
                                        "rho": 0.5, "q": 1.0, "tau0": 1.0}
            result = AntSystem().run(problem, seed=seed, budget=budget, **parameters)
            runtime = perf_counter() - started
            if len(result.best_route) != 47 or len(set(result.best_route)) != 47:
                raise ValueError("ACO produjo una permutación inválida")
            closed = result.best_route + (result.best_route[0],)
            if len(closed) != 48 or result.objective_evaluations != budget:
                raise ValueError("ACO no respetó el cierre o presupuesto")
            row = {
                "scenario": problem.model_name if (bundle_dir / 'freeze.json').is_file() else "MODEL_A_EXPERIMENTAL_PROXY_BASE",
                "hour_value_eur_per_hour": value, "seed": seed,
                "budget_requested": budget, "objective_evaluations": result.objective_evaluations,
                "best_cost_eur": result.best_cost_eur,
                "distance_km": result.best_breakdown.total_distance_km,
                "duration_hours": result.best_breakdown.total_time_hours,
                "fuel_eur": result.best_breakdown.fuel_cost_eur,
                "toll_eur": result.best_breakdown.toll_cost_eur,
                "runtime_seconds": runtime,
                "tour_city_ids": [cities[i].city_id for i in result.best_route],
                "closed_tour_city_ids": [cities[i].city_id for i in closed],
                "tolls_are_estimated": True,
                "convergence": [{"evaluations": point.evaluations,
                                 "best_cost_eur": point.best_cost_eur}
                                for point in result.history],
            }
            records.append(row)
            results.append(row)
        costs = [row["best_cost_eur"] for row in results]
        summaries.append({
            "scenario": problem.model_name if (bundle_dir / 'freeze.json').is_file() else "MODEL_A_EXPERIMENTAL_PROXY_BASE",
            "hour_value_eur_per_hour": value, "runs": len(results),
            "objective_budget_each": budget,
            "best_cost_min_eur": min(costs), "best_cost_mean_eur": mean(costs),
            "best_cost_sample_std_eur": stdev(costs), "best_cost_max_eur": max(costs),
            "runtime_mean_seconds": mean(row["runtime_seconds"] for row in results),
        })
    return {
        "schema_version": 1, "dataset": str(bundle_dir),
        "scenario": problem.scope if (bundle_dir / 'freeze.json').is_file() else "MODEL A experimental base proxy; not a verified tariff matrix",
        "objective": "fixed_cost_eur + v * duration_hours",
        "algorithm": "AntSystem", "seeds": list(seeds), "budget_each": budget,
        "algorithm_parameters": aco_params or {"n_ants": 10, "alpha": 1.0, "beta": 2.0,
                                               "rho": 0.5, "q": 1.0, "tau0": 1.0},
        "summaries": summaries, "runs": records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--budget", type=int)
    parser.add_argument("--protocol", type=Path, help="contrato común; requiere parámetros ACO ya seleccionados")
    args = parser.parse_args()
    cfg = load_protocol(args.protocol) if args.protocol else None
    parameters = None
    if cfg:
        if args.bundle is not None or args.budget is not None or args.dataset is not None:
            parser.error("--protocol fija dataset y presupuesto; no combinar con --bundle/--dataset/--budget")
        parameters = cfg["aco_tuning"]["selected_parameters"]
        if parameters is None:
            parser.error("faltan parámetros ACO seleccionados con las semillas de ajuste")
        if cfg.get('schema_version') == 2:
            from experiments.freeze_tsp_aco_tuning import verify_selection
            verify_selection(cfg)
    output = args.output or (Path(cfg.get('output_paths', {}).get('aco', 'results/tsp_correcciones/aco.json')) if cfg else DEFAULT_OUTPUT_JSON)
    if cfg and output.exists():
        parser.error("el destino ya existe; use una salida nueva para conservar resultados")
    result = run_repetitions(bundle_dir=Path(cfg["dataset"]) if cfg else args.bundle or DEFAULT_OUTPUT,
                             dataset_dir=Path(cfg["dataset"]) if cfg else args.dataset or DEFAULT_DATASET,
                             budget=cfg["objective_budget_each"] if cfg else (100 if args.budget is None else args.budget),
                             seeds=tuple(cfg["seeds"]) if cfg else DEFAULT_SEEDS,
                             hour_values=tuple(cfg["hour_values"]) if cfg else HOURS, aco_params=parameters)
    if cfg:
        result["common_protocol"] = cfg
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summaries"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
