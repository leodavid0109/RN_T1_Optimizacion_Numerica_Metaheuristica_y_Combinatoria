"""Completa lotes PTV pendientes antes de verificarlos; preparación sin red por defecto."""
import argparse
import json
from pathlib import Path

from src.config import load_config
from src.tsp.etl.ptv import PtvError
from src.tsp.etl.ptv_collection import run_collection
from experiments.verify_tsp_ptv_batch import verify


def run_batches(cfg, output, batches, *, execute=False, max_requests=100, max_invocations=3,
                collector=run_collection, verifier=verify, emit=lambda event: None):
    results = []
    for batch in batches:
        states = []
        for _ in range(max_invocations if execute else 1):
            state = collector(cfg, output, execute=execute, batch=batch, max_requests=max_requests)
            states.append({k: v for k, v in state.items() if k != "batches"})
            emit({"batch": batch, **states[-1]})
            if state["status"] != "batch_limit_reached" or state["requests_this_run"] == 0:
                break
        record = {"batch": batch, "invocations": states, "verification": None}
        results.append(record)
        if not execute:
            continue
        if state["status"] not in {"batch_received", "batch_already_received", "all_responses_received"}:
            return {"status": "stopped_pending_or_error", "batches": results}
        report = verifier(output, batch)
        emit({k: v for k, v in report.items() if k not in {"restricted_routes", "errors"}})
        record["verification"] = report
        if not report["all_storage_checks_passed"] or not report["all_vat_prices_available"]:
            return {"status": "stopped_review_required", "batches": results}
    return {"status": "completed" if execute else "prepared", "batches": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("configs/tsp_ptv_routes.yaml"))
    parser.add_argument("--output", type=Path, default=Path("data/raw/ptv_routes/spain_20261209"))
    parser.add_argument("--batches", type=int, nargs="+", default=[2, 3, 4])
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--max-requests", type=int, choices=range(1, 101), default=100)
    parser.add_argument("--max-invocations", type=int, choices=range(1, 4), default=3)
    args = parser.parse_args(argv)
    try:
        result = run_batches(load_config(args.config), args.output, args.batches, execute=args.execute,
                             max_requests=args.max_requests, max_invocations=args.max_invocations,
                             emit=lambda event: print(json.dumps(event, ensure_ascii=False), flush=True))
    except (ValueError, OSError, KeyError, PtvError) as exc:
        parser.exit(2, f"Lotes PTV: {exc}\n")
    print(json.dumps({"status": result["status"]}, ensure_ascii=False))
    return 0 if result["status"] in {"prepared", "completed"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
