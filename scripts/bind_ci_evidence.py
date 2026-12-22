#!/usr/bin/env python3
"""Bind REAL GitHub Actions run evidence for the current commit (scorecard C10).

Runs in the dedicated `scorecard` CI job AFTER the test matrix and e2e job have
finished. It reads the live Actions API for this run and writes
`verification-report/ci-results.json`. It never invents results: if any sibling
job did not succeed, it records that, and the strict scorecard fails.

C10 needs a commit-bound real CI run; a job cannot certify its own run because
its conclusion does not exist until all jobs finish. That is why this runs in a
separate job that `needs: [test, e2e]`.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "verification-report" / "ci-results.json"


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    sha = os.environ.get("GITHUB_SHA", "")
    job = os.environ.get("GITHUB_JOB", "")
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    if not (token and repo and run_id and sha):
        print("bind_ci_evidence: missing GITHUB_TOKEN/REPOSITORY/RUN_ID/SHA", file=sys.stderr)
        return 2

    url = f"{api}/repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "sic-scorecard-ci-evidence",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        print(f"bind_ci_evidence: API read failed: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 3

    jobs: dict[str, str] = {}
    for j in data.get("jobs", []):
        name = j.get("name", "")
        # The current job is still running and cannot certify itself.
        if job and (name == job or name.startswith(job + " ")):
            continue
        jobs[name] = j.get("conclusion") or j.get("status") or "unknown"

    all_ok = bool(jobs) and all(v == "success" for v in jobs.values())
    payload = {
        "run_id": int(run_id),
        "head_commit": sha,
        "conclusion": "success" if all_ok else "failure",
        "jobs": jobs,
        "source": "GitHub Actions API (live, read during the same run)",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"bind_ci_evidence: wrote {OUT} conclusion={payload['conclusion']} jobs={len(jobs)}")
    # Exit 0 after writing: the strict scorecard step decides pass/fail so a
    # failing job still produces the C10 FAIL line rather than an early abort.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
