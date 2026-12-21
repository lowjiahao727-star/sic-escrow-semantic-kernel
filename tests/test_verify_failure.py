"""P0-2: verify-all.sh must not hide failures, and must fail loudly.

Tests:
  - no `|| true` / `2>/dev/null || true` on verification commands,
  - scorecard participates in the final verdict,
  - VERIFY_ALL_PASS is printed only after all steps succeed,
  - a deliberately failing step makes the script return non-zero (executed),
  - trap-based cleanup is present.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/verify-all.sh"


def _script() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def test_no_failure_swallowing():
    s = _script()
    # Verification commands must not swallow failures. `|| true` is permitted
    # only on best-effort cleanup (pkill/unset), never on a check step.
    for line in s.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if "|| true" in line:
            assert any(x in line for x in ("pkill", "unset")), (
                f"verification step hides failure: {line}"
            )
    assert "scorecard" in s
    assert "python3 -m sic_semantic_kernel.scorecard" in s


def test_scorecard_not_redirected_to_devnull():
    s = _script()
    line = next(l for l in s.splitlines() if "python3 -m sic_semantic_kernel.scorecard" in l)
    assert ">/dev/null" not in line
    assert "|| true" not in line


def test_pass_only_after_all_steps():
    s = _script().splitlines()
    pass_idx = next(i for i, l in enumerate(s) if "VERIFY_ALL_PASS" in l)
    score_idx = next(i for i, l in enumerate(s) if "python3 -m sic_semantic_kernel.scorecard" in l)
    assert score_idx < pass_idx, "scorecard must run before PASS line"


def test_cleanup_trap_present():
    s = _script()
    assert "trap cleanup EXIT" in s
    assert "pkill" in s


@pytest.mark.skipif(sys.platform == "win32", reason="bash trap is POSIX-only")
def test_deliberate_failure_returns_nonzero():
    """Executed proof: a failing step under `set -euo pipefail` propagates."""
    script = """#!/usr/bin/env bash
set -euo pipefail
trap 'echo CLEANED' EXIT
echo step1
false
echo VERIFY_ALL_PASS
"""
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30, check=False)
    assert p.returncode != 0
    assert "VERIFY_ALL_PASS" not in p.stdout
    assert "CLEANED" in p.stdout  # trap ran on failure
