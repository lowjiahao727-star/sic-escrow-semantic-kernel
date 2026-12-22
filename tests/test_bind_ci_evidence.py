"""CI evidence binding for scorecard C10 (must use live GitHub Actions data)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location(
        "bind_ci_evidence", ROOT / "scripts" / "bind_ci_evidence.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _env(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("GITHUB_SHA", "abc")
    monkeypatch.setenv("GITHUB_JOB", "scorecard")


class _Resp:
    def __init__(self, jobs):
        self._body = json.dumps({"jobs": jobs}).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._body


def test_bind_ci_evidence_uses_live_jobs_and_excludes_self(monkeypatch, tmp_path):
    mod = _load()
    _env(monkeypatch)
    monkeypatch.setattr(mod, "OUT", tmp_path / "ci-results.json")
    jobs = [
        {"name": "scorecard", "conclusion": None, "status": "in_progress"},
        {"name": "test (ubuntu-latest, 3.12)", "conclusion": "success", "status": "completed"},
        {"name": "e2e", "conclusion": "success", "status": "completed"},
    ]
    monkeypatch.setattr(mod.urllib.request, "urlopen", lambda req, timeout=30: _Resp(jobs))
    assert mod.main() == 0
    data = json.loads((tmp_path / "ci-results.json").read_text())
    assert data["conclusion"] == "success"
    assert data["head_commit"] == "abc"
    assert data["run_id"] == 123
    assert "scorecard" not in data["jobs"]
    assert data["jobs"]["e2e"] == "success"


def test_bind_ci_evidence_marks_failure_if_any_job_failed(monkeypatch, tmp_path):
    mod = _load()
    _env(monkeypatch)
    monkeypatch.setattr(mod, "OUT", tmp_path / "ci-results.json")
    jobs = [
        {"name": "scorecard", "conclusion": None, "status": "in_progress"},
        {"name": "test (ubuntu-latest, 3.12)", "conclusion": "failure", "status": "completed"},
        {"name": "e2e", "conclusion": "success", "status": "completed"},
    ]
    monkeypatch.setattr(mod.urllib.request, "urlopen", lambda req, timeout=30: _Resp(jobs))
    assert mod.main() == 0
    data = json.loads((tmp_path / "ci-results.json").read_text())
    assert data["conclusion"] == "failure"
    assert data["jobs"]["test (ubuntu-latest, 3.12)"] == "failure"
