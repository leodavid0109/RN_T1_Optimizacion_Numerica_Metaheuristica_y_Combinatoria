"""Construye o verifica componentes PTV congelados, sin ejecutar experimentos ni usar red."""
import argparse
import json
from pathlib import Path

from src.tsp.etl.ptv_collection import atomic_json
from src.tsp.ptv_economic_bundle import DEFAULT_COLLECTION, DEFAULT_OUTPUT, build_bundle, verify_bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collection', type=Path, default=DEFAULT_COLLECTION)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    result = verify_bundle(args.output) if args.verify_only else build_bundle(args.collection, args.output)
    reports = Path('data/processed/tolls')
    reports.mkdir(parents=True, exist_ok=True)
    atomic_json(reports / (args.output.name + '_verification.json'), result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
