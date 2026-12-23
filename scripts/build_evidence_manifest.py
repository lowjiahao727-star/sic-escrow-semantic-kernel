#!/usr/bin/env python3
"""Build/refresh verification-report/ultimate-audit/evidence-manifest.json.

File-set rule (kept in sync with scripts/verify_evidence_manifest.py):
  - every .json / .md / .txt file under verification-report/
  - excluding: archive/ directories, .anvil_state* files, the manifest itself,
    and every path listed in the manifest's `runtime_generated` list
  - paths are POSIX relative to the repo root; sha256 + byte size recorded
`bundle_tree_sha` is the SHA256 of the canonical sorted "path:sha256" lines.
Existing `ci`, `commands`, `runtime_generated`, `binding` fields are preserved.

Usage:
  python3 scripts/build_evidence_manifest.py            # rewrite manifest
  python3 scripts/build_evidence_manifest.py --check    # exit 1 if it would change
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
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_bundle_tree(entries: dict[str, str]) -> str:
    canonical = "\n".join(f"{k}:{v}" for k, v in sorted(entries.items()))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _key(rel: str) -> str:
    return unicodedata.normalize("NFC", os.path.normcase(rel))


def collect(root: Path, manifest_path: Path, runtime: set[str]) -> list[dict]:
    entries: list[dict] = []
    seen: set[str] = set()
    # Sort by the POSIX relative path string so the order is identical on
    # POSIX and Windows (WindowsPath sorting is case-insensitive).
    for p in sorted((root / "verification-report").rglob("*"),
                    key=lambda q: q.relative_to(root).as_posix()):
        if not p.is_file() or p.suffix not in (".json", ".md", ".txt"):
            continue
        if "archive" in p.parts or p.name.startswith(".anvil_state"):
            continue
        if p.resolve() == manifest_path.resolve():
            continue
        rel = p.relative_to(root).as_posix()
        k = _key(rel)
        if k in runtime or k in seen:
            continue
        seen.add(k)
        entries.append({
            "path": rel,
            "sha256": sha256_file(p),
            "bytes": p.stat().st_size,
            "category": "immutable_evidence",
        })
    return entries


def build(manifest_path: Path = MANIFEST, root: Path = ROOT) -> dict:
    m = json.loads(manifest_path.read_text(encoding="utf-8"))
    runtime = {_key(x) for x in (m.get("runtime_generated", []) or [])}
    entries = collect(root, manifest_path, runtime)
    m["evidence"] = entries
    m["bundle_tree_sha"] = compute_bundle_tree({e["path"]: e["sha256"] for e in entries})
    return m


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(MANIFEST))
    ap.add_argument("--check", action="store_true",
                    help="do not write; exit 1 if the manifest is out of date")
    a = ap.parse_args()
    mp = Path(a.manifest)
    new = build(mp)
    old_text = mp.read_text(encoding="utf-8")
    new_text = json.dumps(new, indent=2) + "\n"
    if a.check:
        if old_text != new_text:
            print("evidence manifest is OUT OF DATE (run build_evidence_manifest.py)")
            return 1
        print("evidence manifest is up to date")
        return 0
    mp.write_text(new_text, encoding="utf-8")
    print(f"wrote {mp} ({len(new['evidence'])} entries, bundle {new['bundle_tree_sha'][:16]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
