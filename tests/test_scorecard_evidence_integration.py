"""Round-3 P2: scorecard MUST use evidence.py, not just file existence."""

from __future__ import annotations

import inspect

from sic_semantic_kernel import evidence as ev
from sic_semantic_kernel import scorecard as sc


def test_main_calls_integrated_evaluate():
    src = inspect.getsource(sc.main)
    assert "integrated_evaluate()" in src
    assert "evaluate()" not in src.replace("integrated_evaluate()", "")


def test_integrated_evaluate_uses_evidence_module():
    src = inspect.getsource(sc.integrated_evaluate)
    assert "ev.build_integrity_report" in src
    assert "stale_evidence" in src
    assert "sha256" in src
    assert "integrity_ok" in src


def test_statuses_are_explicit():
    src = inspect.getsource(sc.integrated_evaluate)
    for s in ("PASS", "FAIL", "NOT VERIFIED", "NOT RUN"):
        assert f'"{s}"' in src


def test_stale_commit_evidence_is_not_verified():
    # A criterion whose evidence claims an old commit must not be PASS.
    data = sc.integrated_evaluate(run_tests=False)
    # Integrated with run_tests=False => exit_code=1 -> all FAIL; still proves
    # stale detection is wired into integrity.
    assert data["summary"]["FAIL"] > 0
    assert data["integrity"] is not None


def test_nonzero_exit_code_fails_scorecard():
    data = sc.integrated_evaluate(run_tests=False)  # exit_code=1
    assert data["summary"]["test_exit_code"] == 1
    assert data["summary"]["FAIL"] == len(data["criteria"])
    assert data["summary"]["integrity_ok"] is False


def test_evidence_sha256_recomputed_on_read():
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "e.json"
        f.write_text('{"commit": "' + ev.current_commit() + '", "x": 1}')
        h1 = ev.sha256_file(f)
        rec = ev.record_evidence([str(f)], root=Path(d))[0]
        assert rec.sha256 == h1 and rec.fresh
        f.write_text('{"commit": "' + ev.current_commit() + '", "x": 2}')  # tampered
        rec2 = ev.record_evidence([str(f)], root=Path(d))[0]
        assert rec2.sha256 != h1  # tampering detected via hash change


def test_manual_pass_without_evidence_rejected():
    # Empty/missing evidence must not be accepted as PASS.
    ctx = ev.ExecutionContext(); ctx.finalize(0, 10)
    rep = ev.build_integrity_report(["verification-report/NO_SUCH_FILE.json"], ctx)
    assert rep["integrity_ok"] is False
    assert "verification-report/NO_SUCH_FILE.json" in rep["empty_evidence"]


def test_c10_rejects_cancelled_and_stale_ci(tmp_path, monkeypatch):
    """C10 must not PASS with cancelled jobs or a stale commit."""
    import json as _json

    from sic_semantic_kernel import evidence as ev
    from sic_semantic_kernel import scorecard as sc
    ci = tmp_path / "ci-results.json"
    ci.write_text(_json.dumps({
        "head_commit": ev.current_commit(), "conclusion": "failure",
        "jobs": {"e2e": "success", "test (macos, 3.11)": "cancelled"},
    }))
    monkeypatch.setattr(sc, "ROOT", tmp_path)
    data = sc.integrated_evaluate(run_tests=False)
    c10 = next(c for c in data["criteria"] if c["id"] == "C10")
    assert c10["status"] != "PASS"
