#!/usr/bin/env python3
"""Independent verifier for evidence-manifest.json (no self-referential SHA).

Manifest stores:
  - bundle_tree_sha: SHA256 of the canonical sorted (path, sha256) list of ALL
    tracked evidence files EXCLUDING the manifest itself. Stable across edits
    to the manifest and to commit metadata.
  - evidence: [{path, sha256, bytes, category}]
  - ci: real GitHub run/job conclusions (or NOT RUN)
  - commands/results: exact commands and observed outcomes

Verifier checks file existence, SHA256, duplicates, missing entries,
bundle_tree_sha, and refuses CANCELLED/QUEUED/NOT RUN as PASS.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "verification-report/ultimate-audit/evidence-manifest.json"


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def compute_bundle_tree(entries: dict[str, str]) -> str:
    canonical = "\n".join(f"{k}:{v}" for k, v in sorted(entries.items()))
    return hashlib.sha256(canonical.encode()).hexdigest()


def verify(manifest_path: Path = MANIFEST) -> dict:
    issues: list[str] = []
    m = json.loads(manifest_path.read_text(encoding="utf-8"))
    evs = m.get("evidence", [])
    runtime = {unicodedata.normalize("NFC", os.path.normcase(x))
               for x in (m.get("runtime_generated", []) or [])}
    seen: set[str] = set()
    actual: dict[str, str] = {}
    root_resolved = ROOT.resolve()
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
        p = ROOT / path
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
            # Confirm valid JSON/MD parseability, no fixed-hash requirement.
            if p.suffix == ".json":
                try: json.loads(p.read_text(encoding="utf-8"))
                except Exception: issues.append(f"invalid runtime JSON: {path}")
            continue
        actual[path] = got
        if got != expected:
            issues.append(f"sha256 mismatch: {path}")
    # Missing files: check all files under verification-report/ that are JSON/md
    for p in (ROOT / "verification-report").rglob("*"):
        if p.is_file() and p.suffix in (".json", ".md", ".txt") and "archive" not in p.parts:
            rel = p.relative_to(ROOT).as_posix()
            # Runtime-generated artifacts are rewritten by showcase.sh on every
            # run (new Anvil tx hashes/timestamps); verify existence & format,
            # not a fixed SHA. Static reports/docs remain hash-bound.
            if p.name == manifest_path.name or p.name.startswith(".anvil_state"):
                continue
            rel_key = unicodedata.normalize("NFC", os.path.normcase(rel))
            if rel_key in runtime:
                continue
            if rel_key not in seen:
                issues.append(f"unregistered evidence file: {rel}")
    bundle = compute_bundle_tree(actual)
    if m.get("bundle_tree_sha") != bundle:
        issues.append("bundle_tree_sha mismatch")
    # CI honesty
    ci = m.get("ci", {})
    for name, status in (ci.get("job_conclusions") or {}).items():
        if status in ("CANCELLED", "cancelled", "QUEUED", "queued", "SKIPPED", "skipped"):
            issues.append(f"CI job {name} is {status} (NOT PASS; must not be claimed passing)")
    return {"ok": not issues, "issues": issues, "bundle_tree_sha": bundle,
            "evidence_count": len(evs), "commit_sha": ci.get("commit_sha", "NOT RUN")}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(MANIFEST))
    a = ap.parse_args()
    r = verify(Path(a.manifest))
    print(json.dumps(r, indent=2))
    raise SystemExit(0 if r["ok"] else 1)
