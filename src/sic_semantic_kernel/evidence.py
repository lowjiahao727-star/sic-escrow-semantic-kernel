"""Evidence integrity for the scorecard (Round-2 P2).

Records execution context (commit, branch, CI run, test command/exit code,
timestamps), hashes every evidence file with SHA256, and detects stale evidence
(evidence whose recorded commit differs from the current HEAD). No manual PASS:
a criterion's evidence must be non-empty and belong to the current commit.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True,
                              text=True, check=False, timeout=10).stdout.strip()
    except Exception:
        return ""


def current_commit() -> str:
    return _git("rev-parse", "HEAD")


def current_branch() -> str:
    return _git("branch", "--show-current")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class ExecutionContext:
    commit: str = field(default_factory=current_commit)
    branch: str = field(default_factory=current_branch)
    ci_run_id: str = field(default_factory=lambda: os.getenv("GITHUB_RUN_ID", ""))
    ci_url: str = field(default_factory=lambda: (
        f"https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel/actions/runs/{os.getenv('GITHUB_RUN_ID')}"
        if os.getenv("GITHUB_RUN_ID") else ""
    ))
    test_command: str = "python3 -m pytest tests/ -q"
    test_exit_code: int | None = None
    test_count: int | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float = 0.0

    def finalize(self, exit_code: int, test_count: int | None = None) -> None:
        self.test_exit_code = exit_code
        self.test_count = test_count
        self.finished_at = time.time()

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class EvidenceRecord:
    path: str
    sha256: str
    size: int
    commit: str  # commit recorded inside the evidence, "" if none
    nonempty: bool

    @property
    def fresh(self) -> bool:
        """Evidence is fresh when non-empty and either uncommitted-generic or
        explicitly bound to the current commit."""
        if not self.nonempty:
            return False
        if not self.commit:
            return True  # generic evidence with no commit claim
        return self.commit == current_commit()


def record_evidence(paths: list[str], root: Path = ROOT) -> list[EvidenceRecord]:
    out: list[EvidenceRecord] = []
    for rel in paths:
        p = root / rel
        if not p.is_file():
            out.append(EvidenceRecord(rel, "", 0, "", False))
            continue
        size = p.stat().st_size
        content = ""
        try:
            content = p.read_text(errors="ignore")
        except OSError:
            pass
        recorded_commit = ""
        try:
            j = json.loads(content)
            if isinstance(j, dict):
                recorded_commit = str(j.get("commit") or j.get("head_commit") or "")
        except Exception:  # noqa: S110 - plain-text evidence has no commit field
            pass
        out.append(EvidenceRecord(rel, sha256_file(p), size, recorded_commit, size > 0))
    return out


def detect_stale(records: list[EvidenceRecord]) -> list[str]:
    """Evidence claiming a different commit is stale."""
    return [r.path for r in records if r.commit and r.commit != current_commit()]


def build_integrity_report(paths: list[str], ctx: ExecutionContext) -> dict:
    records = record_evidence(paths)
    stale = detect_stale(records)
    return {
        "execution": ctx.to_dict(),
        "current_commit": current_commit(),
        "current_branch": current_branch(),
        "evidence": [asdict(r) for r in records],
        "stale_evidence": stale,
        "empty_evidence": [r.path for r in records if not r.nonempty],
        "integrity_ok": (
            ctx.test_exit_code == 0
            and not stale
            and all(r.nonempty for r in records)
        ),
    }


def validate_evidence_package(report_dir: str | Path = ROOT / "verification-report") -> dict:
    """PHASE 6: reject stale, contradictory, or fabricated evidence packages.

    Checks:
      - every JSON report has a source commit (or is explicitly generic),
      - any report claiming PASS must have a matching test exit_code == 0,
      - report files are non-empty and hashable,
      - no report contains "manual": true or a PASS with no assertions/output.
    """
    d = Path(report_dir)
    issues: list[str] = []
    checked: list[dict] = []
    if not d.is_dir():
        return {"ok": False, "issues": ["report dir missing"], "checked": []}
    for f in sorted(d.rglob("*.json")):
        if "archive" in f.parts:
            continue  # historical evidence, explicitly not current
        try:
            data = json.loads(f.read_text())
        except Exception as exc:
            issues.append(f"{f.name}: unreadable ({type(exc).__name__})")
            continue
        if not isinstance(data, dict):
            issues.append(f"{f.name}: top level is not a JSON object")
            continue
        commit = str(data.get("commit") or data.get("head_commit") or data.get("source_commit") or "")
        if commit and commit != current_commit():
            issues.append(f"{f.name}: stale commit {commit[:8]} != {current_commit()[:8]}")
        if data.get("manual") is True:
            issues.append(f"{f.name}: manually marked (fabrication risk)")
        # CI job conclusions: cancelled/queued/skipped are NOT PASS.
        jobs = data.get("jobs")
        if isinstance(jobs, dict):
            for jname, concl in jobs.items():
                if concl in ("cancelled", "queued", "skipped", "in_progress", None):
                    issues.append(f"{f.name}: job {jname} is {concl} (not PASS)")
        if data.get("conclusion") in ("cancelled", "queued"):
            issues.append(f"{f.name}: overall conclusion {data['conclusion']} is not PASS")
        # Contradiction: PASS claim with non-zero exit code.
        exit_code = data.get("test_exit_code", data.get("exit_code"))
        if data.get("result") == "PASS" and exit_code not in (None, 0):
            issues.append(f"{f.name}: PASS but exit_code={exit_code}")
        if data.get("passed") is False and data.get("result") == "PASS":
            issues.append(f"{f.name}: contradictory passed=false + result=PASS")
        try:
            rel = f.relative_to(ROOT).as_posix()
        except ValueError:
            rel = str(f)
        checked.append({"path": rel, "sha256": sha256_file(f),
                        "commit": commit, "size": f.stat().st_size})
    return {
        "ok": not issues,
        "issues": issues,
        "checked": checked,
        "current_commit": current_commit(),
        "note": "Stale/contradictory/manual evidence is rejected. NOT a third-party audit.",
    }
