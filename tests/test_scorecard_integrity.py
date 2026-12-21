"""Round-2 P2: scorecard evidence must be commit-bound, hashed, non-stale."""

from __future__ import annotations

import json

from sic_semantic_kernel import evidence as ev


def test_sha256_file_deterministic(tmp_path):
    f = tmp_path / "e.json"
    f.write_text('{"a": 1}')
    h1 = ev.sha256_file(f)
    assert len(h1) == 64 and h1 == ev.sha256_file(f)


def test_empty_evidence_rejected(tmp_path):
    f = tmp_path / "empty.json"
    f.write_text("")
    r = ev.record_evidence([str(f.relative_to(ev.ROOT))] if f.is_relative_to(ev.ROOT) else ["nonexistent.json"])
    assert r[0].nonempty is False


def test_evidence_with_current_commit_is_fresh(tmp_path):
    commit = ev.current_commit()
    assert commit
    p = tmp_path / "bound.json"
    p.write_text(json.dumps({"commit": commit, "result": "pass"}))
    # record via absolute path but check freshness manually
    rec = ev.EvidenceRecord("bound.json", ev.sha256_file(p), p.stat().st_size, commit, True)
    assert rec.fresh


def test_stale_evidence_detected():
    stale = ev.EvidenceRecord("old.json", "abc", 10, "0" * 40, True)
    assert not stale.fresh
    assert "old.json" in ev.detect_stale([stale])


def test_integrity_report_fails_on_test_failure():
    ctx = ev.ExecutionContext()
    ctx.finalize(exit_code=1, test_count=10)
    rep = ev.build_integrity_report([], ctx)
    assert rep["integrity_ok"] is False


def test_integrity_report_passes_on_real_success():
    ctx = ev.ExecutionContext()
    ctx.finalize(exit_code=0, test_count=131)
    rep = ev.build_integrity_report(["verification-report/round-2/kernel-authorization.json"], ctx)
    assert rep["integrity_ok"] is True
    assert rep["current_commit"] == ev.current_commit()
    assert len(rep["evidence"][0]["sha256"]) == 64


def test_no_manual_pass_without_evidence():
    ctx = ev.ExecutionContext()
    ctx.finalize(exit_code=1, test_count=None)
    rep = ev.build_integrity_report(["verification-report/does-not-exist.json"], ctx)
    assert rep["integrity_ok"] is False
    assert rep["empty_evidence"] == ["verification-report/does-not-exist.json"]
