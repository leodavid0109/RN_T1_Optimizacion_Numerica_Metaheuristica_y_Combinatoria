"""Animate the genetic algorithm (GA) improving the best tour over the Spain map.

Offline only. Reuses the Model A experimental matrices (v = 25 EUR/h) and the local
published ORS route geometries as a faint road-network backdrop, exactly like the ACO
visualization (experiments/run_tsp_model_a_visual.py). The animation shows the GA's
best-so-far tour at each objective evaluation.

Usage (from the repository root):
    python -m experiments.animate_tsp_ga
    python -m experiments.animate_tsp_ga --budget 100 --seed 20261013
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from time import perf_counter

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from matplotlib.animation import FuncAnimation, PillowWriter

import src.tsp.ga as ga_module
from experiments.run_tsp_economic_aco import load_model_a_problem
from experiments.run_tsp_model_a_visual import _load_route_geometries, _normalize_to_anchor, _sample_best_states
from src.tsp import GeneticAlgorithm


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE = ROOT / "data/datasets/spain_tsp_economic_20261013"
DEFAULT_DATASET = ROOT / "data/datasets/spain_tsp_2026"
DEFAULT_OUTPUT = ROOT / "figures/tsp_ga"

GA_PARAMS = dict(population_size=100, crossover_rate=0.9, mutation_rate=0.2,
                 tournament_size=3, elite_size=2, crossover="ox", mutation="inversion")


class _RecordingEvaluator(ga_module.RunEvaluator):
    """Capture the exact best-so-far tours without changing GeneticAlgorithm itself."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.best_route_states: list[dict] = []

    def evaluate(self, route):
        previous = self.best_breakdown.total_cost_eur if self.best_breakdown else None
        breakdown = super().evaluate(route)
        if previous is None or breakdown.total_cost_eur < previous:
            self.best_route_states.append({
                "evaluations": self.objective_evaluations,
                "best_cost_eur": breakdown.total_cost_eur,
                "route": self.best_route,
            })
        return breakdown


def _run_ga(problem, seed: int, budget: int):
    original = ga_module.RunEvaluator
    recorder = None

    class Factory(_RecordingEvaluator):
        def __init__(self, *args, **kwargs):
            nonlocal recorder
            super().__init__(*args, **kwargs)
            recorder = self

    ga_module.RunEvaluator = Factory
    try:
        started = perf_counter()
        result = GeneticAlgorithm().run(problem, seed=seed, budget=budget, **GA_PARAMS)
        elapsed = perf_counter() - started
    finally:
        ga_module.RunEvaluator = original
    if recorder is None:
        raise RuntimeError("no se capturó el evaluador del GA")
    return result, recorder.best_route_states, elapsed


def _make_animation(cities, geometries, states, budget: int, output: Path, anchor_index: int) -> None:
    if not states:
        raise ValueError("el GA no registró estados de ruta para animar")
    output.parent.mkdir(parents=True, exist_ok=True)

    backdrop = []
    for coordinates in geometries.values():
        step = max(1, len(coordinates) // 14)
        sampled = coordinates[::step]
        if sampled[-1] != coordinates[-1]:
            sampled.append(coordinates[-1])
        backdrop.append(sampled)

    figure, axes = plt.subplots(figsize=(8.4, 7.4), dpi=75)
    axes.add_collection(LineCollection(backdrop, colors="#d7dce2", linewidths=0.34, alpha=0.62, zorder=1))
    longitudes = [city.longitude for city in cities]
    latitudes = [city.latitude for city in cities]
    axes.scatter(longitudes, latitudes, s=13, c="#263746", edgecolors="white", linewidths=0.4, zorder=4)
    axes.set_xlim(min(longitudes) - 1.1, max(longitudes) + 1.1)
    axes.set_ylim(min(latitudes) - 0.8, max(latitudes) + 0.8)
    axes.set_aspect(np.cos(np.deg2rad(np.mean(latitudes))))
    axes.set_xlabel("Longitud (°)")
    axes.set_ylabel("Latitud (°)")
    axes.grid(True, linewidth=0.35, color="#e7eaee", zorder=0)
    axes.set_title(
        f"GA — evolución del mejor recorrido — salida desde {cities[anchor_index].name}\n"
        "Modelo A experimental, valor del tiempo = 25 EUR/h",
        loc="left", weight="bold",
    )
    axes.text(
        0.01, 0.015,
        "Geometrías ORS en gris · ciclo rotado visualmente al mismo origen · peajes experimentales",
        transform=axes.transAxes, fontsize=7, color="#46515c",
    )
    axes.legend(handles=[
        Line2D([0], [0], color="#d7dce2", lw=1.5, label="Red de rutas ORS adquiridas"),
        Line2D([0], [0], color="#7a4fb5", lw=2.2, label="GA: mejor tour actual"),
        Line2D([0], [0], marker="o", color="none", markerfacecolor="#263746", markeredgecolor="white",
               markersize=6, label="Capital provincial"),
    ], loc="lower right", frameon=False, fontsize=8)

    collection = LineCollection([], colors="#7a4fb5", linewidths=2.2, alpha=0.9, zorder=3)
    axes.add_collection(collection)
    progress = axes.text(0.01, 0.97, "", transform=axes.transAxes, va="top", fontsize=10, weight="bold")
    start_marker = axes.scatter([], [], marker="*", s=90, c="#f2b134", edgecolors="#263746", zorder=5)

    displayed_evaluations = sorted(set(
        int(round(value)) for value in np.linspace(1, budget, min(32, budget))
    ))
    sampled_states = _sample_best_states(states, displayed_evaluations)

    def draw(frame: int):
        evaluation = displayed_evaluations[frame]
        route = _normalize_to_anchor(tuple(sampled_states[frame]["route"]), anchor_index)
        route_ids = [cities[index].city_id for index in route]
        closed_ids = route_ids + [route_ids[0]]
        segments = [geometries[(origin, destination)]
                    for origin, destination in zip(closed_ids[:-1], closed_ids[1:])]
        collection.set_segments(segments)
        start = cities[anchor_index]
        start_marker.set_offsets([[start.longitude, start.latitude]])
        progress.set_text(
            f"Evaluación {evaluation}/{budget} | "
            f"GA mejor costo {sampled_states[frame]['best_cost_eur']:,.0f} EUR"
        )
        return (collection, start_marker, progress)

    animation = FuncAnimation(figure, draw, frames=len(displayed_evaluations), interval=1000 / 6,
                              blit=False, repeat=False)
    animation.save(output, writer=PillowWriter(fps=6), dpi=75)
    plt.close(figure)


def run(*, hour_value: float = 25.0, seed: int = 20261013, budget: int = 100,
        bundle_dir: Path = DEFAULT_BUNDLE, dataset_dir: Path = DEFAULT_DATASET,
        output_dir: Path = DEFAULT_OUTPUT) -> dict:
    if hour_value != 25.0:
        raise ValueError("esta visualización está configurada para la matriz recomendada v=25 EUR/h")
    problem, cities = load_model_a_problem(bundle_dir, dataset_dir, hour_value)
    if len(cities) != 47:
        raise ValueError("se requieren exactamente 47 ciudades")
    geometries = _load_route_geometries(dataset_dir / "routes" / "ors_enriched")
    print("Escenario: Modelo A experimental v=25 EUR/h; no equivale a peajes verificados.")
    print(f"Ciudades: {len(cities)} | Arcos dirigidos/geométricos: {len(geometries)} | Semilla: {seed} | Presupuesto: {budget}")

    result, states, elapsed = _run_ga(problem, seed, budget)
    if len(result.best_route) != problem.size or set(result.best_route) != set(range(problem.size)):
        raise ValueError("el recorrido del GA no es una permutación de las ciudades")
    if result.objective_evaluations > budget:
        raise ValueError("el GA excedió el presupuesto de evaluaciones")

    breakdown = result.best_breakdown
    print(f"\nGA (algoritmo genético)")
    print(f"  Mejor costo Modelo A experimental: {result.best_cost_eur:,.2f} EUR")
    print(f"  Distancia: {breakdown.total_distance_km:,.1f} km | Tiempo: {breakdown.total_time_hours:,.2f} h")
    print(f"  Evaluaciones completas: {result.objective_evaluations} | Tiempo: {elapsed:.3f} s")
    print(f"  Mejoras registradas durante la corrida: {len(states)}")

    anchor_index = next(index for index, city in enumerate(cities) if city.city_id == "madrid")
    output_dir.mkdir(parents=True, exist_ok=True)
    gif_path = output_dir / f"model_a_v25_ga_evolution_seed{seed}_budget{budget}.gif"
    _make_animation(cities, geometries, states, budget, gif_path, anchor_index)
    print(f"\nArchivo generado:\n  {gif_path}")
    return {"best_cost_eur": result.best_cost_eur, "evaluations": result.objective_evaluations,
            "improvements": len(states), "gif": str(gif_path.relative_to(ROOT))}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20261013)
    parser.add_argument("--budget", type=int, default=100)
    parser.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    run(seed=args.seed, budget=args.budget, bundle_dir=args.bundle,
        dataset_dir=args.dataset, output_dir=args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
