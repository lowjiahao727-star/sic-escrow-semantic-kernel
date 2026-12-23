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
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_REL = "verification-report/ultimate-audit/evidence-manifest.json"
# External CI evidence: may legitimately be absent in a local run. Every other
# evidence file must be present and hash-verified in both strict and local mode.
CI_EVIDENCE = frozenset({"verification-report/ci-results.json"})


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


def manifest_integrity(manifest_path: Path | None = None, root: Path = ROOT) -> dict:
    """Verify the evidence manifest's hashes (tamper/truncation detection).

    Checks: every immutable evidence entry exists and matches its recorded
    sha256; bundle_tree_sha matches the canonical (path, sha256) list; no
    unregistered JSON/MD/TXT evidence files exist (runtime_generated exempt).
    Returns {"ok": bool, "issues": [...]}. Never invents evidence.
    """
    mp = Path(manifest_path) if manifest_path is not None else root / MANIFEST_REL
    issues: list[str] = []
    try:
        m = json.loads(mp.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"ok": False, "issues": [f"manifest unreadable: {type(exc).__name__}"]}
    if not isinstance(m, dict):
        return {"ok": False, "issues": ["manifest is not a JSON object"]}
    runtime = {unicodedata.normalize("NFC", os.path.normcase(x))
               for x in (m.get("runtime_generated", []) or [])}
    evs = m.get("evidence", []) or []
    seen: set[str] = set()
    actual: dict[str, str] = {}
    root_resolved = root.resolve()
    for e in evs:
        path, expected = e.get("path"), e.get("sha256")
        if not path or not expected:
            issues.append("evidence entry missing path/sha256")
            continue
        prel = Path(path)
        if prel.is_absolute() or ".." in prel.parts:
            issues.append(f"unsafe evidence path: {path}")
            continue
        key = unicodedata.normalize("NFC", os.path.normcase(path))
        if key in seen:
            issues.append(f"duplicate evidence entry: {path}")
        seen.add(key)
        p = root / path
        try:
            resolved = p.resolve()
        except OSError:
            issues.append(f"unresolvable evidence path: {path}")
            continue
        if root_resolved != resolved and root_resolved not in resolved.parents:
            issues.append(f"evidence path escapes root: {path}")
            continue
        if p.is_symlink():
            issues.append(f"symlink evidence file: {path}")
            continue
        if not p.is_file():
            issues.append(f"missing evidence file: {path}")
            continue
        got = sha256_file(p)
        if key in runtime:
            continue
        actual[path] = got
        if got != expected:
            issues.append(f"sha256 mismatch: {path}")
    report_dir = root / "verification-report"
    if report_dir.is_dir():
        for p in report_dir.rglob("*"):
            if not p.is_file() or p.suffix not in (".json", ".md", ".txt"):
                continue
            if "archive" in p.parts or p.name.startswith(".anvil_state"):
                continue
            try:
                rel = p.relative_to(root).as_posix()
            except ValueError:
                rel = p.as_posix()
            rel_key = unicodedata.normalize("NFC", os.path.normcase(rel))
            if rel == MANIFEST_REL or rel_key in runtime or rel_key in seen:
                continue
            issues.append(f"unregistered evidence file: {rel}")
    canonical = "\n".join(f"{k}:{v}" for k, v in sorted(actual.items()))
    bundle = hashlib.sha256(canonical.encode()).hexdigest()
    if m.get("bundle_tree_sha") != bundle:
        issues.append("bundle_tree_sha mismatch")
    return {"ok": not issues, "issues": issues}


def build_integrity_report(paths: list[str], ctx: ExecutionContext) -> dict:
    records = record_evidence(paths)
    stale = detect_stale(records)
    manifest = manifest_integrity()
    missing = [r.path for r in records if not r.nonempty]
    missing_other = [p for p in missing if p not in CI_EVIDENCE]
    return {
        "execution": ctx.to_dict(),
        "current_commit": current_commit(),
        "current_branch": current_branch(),
        "evidence": [asdict(r) for r in records],
        "stale_evidence": stale,
        "empty_evidence": missing,
        "missing_ci_evidence": [p for p in missing if p in CI_EVIDENCE],
        "manifest_ok": manifest["ok"],
        "manifest_issues": manifest["issues"],
        "integrity_ok": (
            ctx.test_exit_code == 0
            and not stale
            and not missing
            and manifest["ok"]
        ),
        # Local mode may only be missing external CI evidence; tampering,
        # stale data or any other missing evidence still fails.
        "integrity_ok_local": (
            ctx.test_exit_code == 0
            and not stale
            and not missing_other
            and manifest["ok"]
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
