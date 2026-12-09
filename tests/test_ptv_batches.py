from experiments.tsp_ptv_batches import run_batches


def test_incomplete_batch_completed_before_audit_and_http_error_stops(tmp_path):
    statuses = iter(["batch_already_received", "batch_limit_reached", "batch_received", "blocked_http"])
    calls, audited = [], []
    def collector(cfg, output, **kwargs):
        calls.append(kwargs)
        status = next(statuses)
        return {"status": status, "requests_this_run": 100 if status == "batch_limit_reached" else 1}
    def verifier(output, batch):
        audited.append(batch)
        return {"batch": batch, "all_storage_checks_passed": True, "all_vat_prices_available": True}
    result = run_batches({}, tmp_path, [2, 3, 4, 5], execute=True, collector=collector, verifier=verifier)
    assert [c["batch"] for c in calls] == [2, 3, 3, 4]
    assert all(c["max_requests"] == 100 for c in calls)
    assert audited == [2, 3] and result["status"] == "stopped_pending_or_error"


def test_partial_rounds_are_bounded_and_never_audited_as_complete(tmp_path):
    calls = []
    def collector(cfg, output, **kwargs):
        calls.append(kwargs)
        return {"status": "batch_limit_reached", "requests_this_run": 100}
    result = run_batches({}, tmp_path, [3, 4], execute=True, collector=collector,
                         verifier=lambda *args: (_ for _ in ()).throw(AssertionError("lote incompleto")))
    assert len(calls) == 3 and all(c["batch"] == 3 for c in calls)
    assert result["status"] == "stopped_pending_or_error"


def test_prepare_batches_never_executes_or_audits(tmp_path):
    calls = []
    def collector(cfg, output, **kwargs):
        calls.append(kwargs)
        return {"status": "prepared", "requests_this_run": 0}
    result = run_batches({}, tmp_path, [2, 3, 4], collector=collector,
                         verifier=lambda *args: (_ for _ in ()).throw(AssertionError("preparación")))
    assert len(calls) == 3 and all(not c["execute"] for c in calls)
    assert result["status"] == "prepared"
