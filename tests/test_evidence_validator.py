"""PHASE 6: evidence validator rejects stale/contradictory/manual reports."""
from __future__ import annotations

import json

from sic_semantic_kernel import evidence as ev


def test_validator_rejects_stale_commit(tmp_path):
    (tmp_path / "e.json").write_text(json.dumps({"commit": "0" * 40, "result": "PASS"}))
    r = ev.validate_evidence_package(tmp_path)
    assert not r["ok"] and any("stale" in i for i in r["issues"])


def test_validator_rejects_manual_pass(tmp_path):
    (tmp_path / "e.json").write_text(json.dumps({"manual": True, "result": "PASS"}))
    r = ev.validate_evidence_package(tmp_path)
    assert not r["ok"] and any("manually" in i for i in r["issues"])


def test_validator_rejects_contradictory_exit_code(tmp_path):
    (tmp_path / "e.json").write_text(json.dumps({"result": "PASS", "test_exit_code": 1}))
    r = ev.validate_evidence_package(tmp_path)
    assert not r["ok"] and any("exit_code" in i for i in r["issues"])


def test_validator_accepts_consistent_report(tmp_path):
    (tmp_path / "e.json").write_text(json.dumps({
        "commit": ev.current_commit(), "result": "PASS", "test_exit_code": 0}))
    r = ev.validate_evidence_package(tmp_path)
    assert r["ok"], r["issues"]
    assert r["checked"][0]["sha256"]


def test_validator_rejects_cancelled_and_queued_jobs(tmp_path):
    (tmp_path / "ci.json").write_text(json.dumps({
        "commit": ev.current_commit(), "conclusion": "success",
        "jobs": {"e2e": "success", "test-macos": "cancelled"}}))
    r = ev.validate_evidence_package(tmp_path)
    assert not r["ok"] and any("cancelled" in i for i in r["issues"])


def test_validator_rejects_queued_overall(tmp_path):
    (tmp_path / "ci.json").write_text(json.dumps({"conclusion": "queued", "jobs": {}}))
    r = ev.validate_evidence_package(tmp_path)
    assert not r["ok"] and any("queued" in i for i in r["issues"])
