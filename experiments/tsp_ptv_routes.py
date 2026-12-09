"""Prepara y recoge rutas PTV por extremos, sin repetir respuestas ya guardadas."""
import argparse
import getpass
import json
from pathlib import Path

from src.config import load_config
from src.tsp.etl.ptv import PtvError
from src.tsp.etl.ptv_collection import run_collection


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/tsp_ptv_routes.yaml"))
    parser.add_argument("--output", type=Path, default=Path("data/raw/ptv_routes/spain_20261209"))
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--prompt-key", action="store_true")
    parser.add_argument("--max-requests", type=int, help="máximo 100 por invocación; por defecto 5")
    parser.add_argument("--batch", type=int, help="lote explícito; por defecto el primero sin terminar")
    parser.add_argument("--retry-http", action="store_true", help="habilita otro intento de errores HTTP del lote elegido")
    parser.add_argument("--access-pilot-only", action="store_true", help="solo las rutas piloto de la revisión de accesos; nunca amplía a otros arcos")
    args = parser.parse_args(argv)
    if args.prompt_key and not args.execute:
        parser.error("--prompt-key requiere --execute")
    try:
        result = run_collection(load_config(args.config), args.output, execute=args.execute,
                                max_requests=args.max_requests, batch=args.batch, retry_http=args.retry_http,
                                access_pilot_only=args.access_pilot_only,
                                prompt_key=(lambda: getpass.getpass("PTV_API_KEY (oculta): ")) if args.prompt_key else None)
    except (ValueError, OSError, KeyError, PtvError) as exc:
        parser.exit(2, f"Colección PTV: {exc}\n")
    print(json.dumps({k: v for k, v in result.items() if k != "batches"}, ensure_ascii=False))
    return 1 if result["status"] in {"retry_connection", "blocked_http", "blocked_response", "blocked_requires_review", "received_review_required", "access_pilot_failed", "access_pilot_required", "access_pilot_incomplete"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
