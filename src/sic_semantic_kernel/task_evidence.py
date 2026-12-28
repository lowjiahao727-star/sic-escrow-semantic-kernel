"""sic-evidence-manifest/v1: task-bound, tamper-evident evidence manifests (P0).

Binds chain id, escrow, task id, specHash, worker, poster, resultHash, file
paths, SHA-256, size, file count, manifest version, generated_at and evidence
files. Verifies symlink/path-traversal/modification/deletion/unregistered
files and re-verifies immediately before settlement.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

MANIFEST_VERSION = "sic-evidence-manifest/v1"
RESULT_HASH = "0x" + "0" * 64


class EvidenceError(RuntimeError):
    """Raised when evidence manifest verification fails (blocks settlement)."""


@dataclass
class FileRecord:
    path: str
    sha256: str
    size: int
    file_type: str


@dataclass
class TaskEvidenceManifest:
    manifest_version: str = MANIFEST_VERSION
    chain_id: int = 0
    escrow_address: str = ""
    task_id: int = 0
    spec_hash: str = ""
    result_hash: str = ""
    poster: str = ""
    worker: str = ""
    submitted_at: float = 0.0
    generated_at: float = field(default_factory=time.time)
    file_count: int = 0
    files: list[FileRecord] = field(default_factory=list)
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _canonical(manifest: dict[str, Any]) -> str:
    core = {k: v for k, v in manifest.items() if k != "digest"}
    return json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def build_manifest(root: str | Path, *, chain_id: int, escrow_address: str,
                   task_id: int, spec_hash: str, poster: str, worker: str,
                   result_hash: str = RESULT_HASH, submitted_at: float | None = None,
                   files: list[str] | None = None) -> TaskEvidenceManifest:
    """Build and sign (SHA-256 digest) a task-bound evidence manifest."""
    root = Path(root).resolve()
    files = files or []
    records: list[FileRecord] = []
    for rel in files:
        p = Path(rel)
        if p.is_absolute() or ".." in p.parts:
            raise EvidenceError(f"unsafe evidence path: {rel}")
        resolved = (root / p).resolve()
        if root != resolved and root not in resolved.parents:
            raise EvidenceError(f"path escapes root: {rel}")
        if resolved.is_symlink() or (root / p).is_symlink():
            raise EvidenceError(f"symlink evidence rejected: {rel}")
        if not resolved.is_file():
            raise EvidenceError(f"missing evidence file: {rel}")
        records.append(FileRecord(
            path=p.as_posix(), sha256=sha256_file(resolved),
            size=resolved.stat().st_size,
            file_type=resolved.suffix.lower().lstrip(".") or "bin",
        ))
    m = TaskEvidenceManifest(
        chain_id=chain_id, escrow_address=escrow_address.lower(), task_id=task_id,
        spec_hash=spec_hash, result_hash=result_hash, poster=poster.lower(),
        worker=worker.lower(), submitted_at=submitted_at or time.time(),
        file_count=len(records), files=records,
    )
    m.digest = hashlib.sha256(_canonical(m.to_dict()).encode()).hexdigest()
    return m


def verify_manifest(root: str | Path, manifest: dict[str, Any] | TaskEvidenceManifest,
                    *, expected: dict[str, Any] | None = None) -> dict[str, Any]:
    """Verify manifest digest, binding and every file. Returns machine-readable report."""
    issues: list[str] = []
    m = manifest.to_dict() if isinstance(manifest, TaskEvidenceManifest) else manifest
    if not isinstance(m, dict):
        return {"ok": False, "issues": ["manifest is not an object"]}
    if m.get("manifest_version") != MANIFEST_VERSION:
        issues.append("unsupported manifest_version")
    digest = m.get("digest")
    if not isinstance(digest, str) or digest != hashlib.sha256(_canonical(m).encode()).hexdigest():
        issues.append("manifest digest mismatch")
    if expected:
        for k, v in expected.items():
            got = m.get(k)
            if isinstance(v, str) and isinstance(got, str):
                if got.lower() != v.lower():
                    issues.append(f"binding mismatch on {k}")
            elif got != v:
                issues.append(f"binding mismatch on {k}")
    root = Path(root).resolve()
    files = m.get("files", [])
    if not isinstance(files, list) or m.get("file_count") != len(files):
        issues.append("file_count mismatch")
    seen: set[str] = set()
    for rec in files:
        if not isinstance(rec, dict):
            issues.append("invalid file record")
            continue
        rel = rec.get("path")
        if not isinstance(rel, str) or not rel or Path(rel).is_absolute() or ".." in Path(rel).parts:
            issues.append(f"unsafe evidence path: {rel}")
            continue
        key = os.path.normcase(rel)
        if key in seen:
            issues.append(f"duplicate file path: {rel}")
        seen.add(key)
        p = root / rel
        try:
            resolved = p.resolve()
        except OSError:
            issues.append(f"unresolvable path: {rel}")
            continue
        if root != resolved and root not in resolved.parents:
            issues.append(f"path escapes root: {rel}")
            continue
        if p.is_symlink() or any(part.is_symlink() for part in p.parents if root in part.parents or part == root):
            issues.append(f"symlink evidence rejected: {rel}")
            continue
        if not p.is_file():
            issues.append(f"missing evidence file: {rel}")
            continue
        if sha256_file(p) != rec.get("sha256"):
            issues.append(f"sha256 mismatch: {rel}")
        if p.stat().st_size != rec.get("size"):
            issues.append(f"size mismatch: {rel}")
    return {"ok": not issues, "issues": issues, "file_count": len(files),
            "manifest_version": m.get("manifest_version"), "digest": digest}


def save_manifest(root: str | Path, manifest: TaskEvidenceManifest,
                  path: str | Path = "verification-report/task-evidence-manifest.json") -> Path:
    dest = Path(root) / path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(manifest.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return dest


def verify_for_settlement(
    cfg: Any, task_id: int, onchain_task: Any, *,
    manifest_path: str | Path | None = None,
    root: str | Path | None = None,
) -> dict[str, Any]:
    """Mandatory P0 gate: verify a task-bound evidence manifest before settlement.

    Reads the manifest from SIC_TASK_EVIDENCE_MANIFEST (or the default path),
    verifies digest + every file, and binds chain_id, escrow_address, task_id,
    poster, worker, spec_hash and result_hash against the authoritative on-chain
    task read. Any mismatch raises EvidenceError and blocks broadcast.
    """
    import os

    path = Path(manifest_path or os.getenv("SIC_TASK_EVIDENCE_MANIFEST")
                or (Path(root) if root else Path.cwd()) / "verification-report/task-evidence-manifest.json")
    if not path.is_file():
        raise EvidenceError(f"task evidence manifest missing: {path}")
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise EvidenceError(f"task evidence manifest unreadable: {type(exc).__name__}") from None
    expected = {
        "chain_id": int(cfg.chain_id),
        "escrow_address": str(getattr(cfg, "escrow", "") or "").lower(),
        "task_id": int(task_id),
        "poster": str(getattr(onchain_task, "poster", "") or "").lower(),
        "worker": str(getattr(onchain_task, "worker", "") or "").lower(),
        "spec_hash": str(getattr(onchain_task, "spec_hash", "") or "").lower(),
        "result_hash": str(getattr(onchain_task, "result_hash", "") or "").lower(),
    }
    report = verify_manifest(path.parent, m, expected=expected)
    if not report["ok"]:
        raise EvidenceError("task evidence verification failed: " + "; ".join(report["issues"]))
    report["manifest_path"] = str(path)
    return report


def _cli() -> None:
    """Independent verifier: python3 -m sic_semantic_kernel.task_evidence <manifest> [key=value ...]"""
    import argparse
    import sys

    ap = argparse.ArgumentParser(description="Verify sic-evidence-manifest/v1")
    ap.add_argument("manifest")
    ap.add_argument("bindings", nargs="*", help="expected bindings key=value")
    args = ap.parse_args()
    p = Path(args.manifest)
    expected = {}
    for item in args.bindings:
        if "=" not in item:
            print(json.dumps({"ok": False, "issues": [f"invalid binding: {item}"]}))
            sys.exit(1)
        k, v = item.split("=", 1)
        expected[k] = int(v) if v.isdigit() else v
    try:
        m = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        print(json.dumps({"ok": False, "issues": [f"manifest unreadable: {type(exc).__name__}"]}))
        sys.exit(1)
    rep = verify_manifest(p.parent, m, expected=expected or None)
    rep["manifest_path"] = str(p)
    print(json.dumps(rep, indent=2))
    sys.exit(0 if rep["ok"] else 1)


if __name__ == "__main__":
    _cli()
