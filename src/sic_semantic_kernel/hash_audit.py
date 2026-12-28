"""Hash-chained audit log with independent verification (P1).

Each entry carries prev_hash and its own sha256 over canonical JSON. Detects
modification, deletion, reordering, insertion, replay and export errors.
Secrets/mnemonics are redacted before persistence.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

GENESIS = "0" * 64
_SECRET_RE = re.compile(
    r"(0x[0-9a-fA-F]{64}|\b(?:private[_-]?key|mnemonic|seed[_-]?phrase|password|token)\b\s*[:=]\s*\S+)",
    re.IGNORECASE,
)


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return _SECRET_RE.sub("[REDACTED]", value)
    if isinstance(value, dict):
        return {k: _redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


def _hash(prev: str, body: dict[str, Any]) -> str:
    payload = json.dumps({"prev_hash": prev, "body": body}, sort_keys=True,
                         separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


class HashChainedAuditLog:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, event: dict[str, Any]) -> dict[str, Any]:
        entries = self._load_raw()
        prev = entries[-1]["hash"] if entries else GENESIS
        body = _redact(dict(event))
        if "timestamp" not in body:
            body["timestamp"] = time.time()
        entry = {"seq": len(entries), "prev_hash": prev, "body": body}
        entry["hash"] = _hash(prev, body)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
            f.flush()
        return entry

    def _load_raw(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                raise AuditIntegrityError("malformed audit log line")
        return out

    def verify(self, *, from_seq: int = 0) -> dict[str, Any]:
        issues: list[str] = []
        entries = self._load_raw()
        if not entries:
            return {"ok": True, "count": 0, "issues": [], "head": GENESIS}
        prev = GENESIS
        for i, e in enumerate(entries):
            if e.get("seq") != i:
                issues.append(f"sequence break at {i}")
            if e.get("prev_hash") != prev:
                issues.append(f"chain break at {i}")
            body = e.get("body")
            if not isinstance(body, dict) or e.get("hash") != _hash(prev, body):
                issues.append(f"hash mismatch at {i}")
            if _SECRET_RE.search(json.dumps(body, ensure_ascii=False)):
                issues.append(f"potential secret in entry {i}")
            prev = e.get("hash", GENESIS)
        return {"ok": not issues, "count": len(entries), "issues": issues, "head": prev,
                "from_seq": from_seq, "entries": entries[from_seq:] if from_seq else None}

    def export(self, dest: str | Path) -> Path:
        rep = self.verify()
        if not rep["ok"]:
            raise AuditIntegrityError("refusing to export tampered audit log")
        p = Path(dest)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(json.dumps(e, sort_keys=True, ensure_ascii=False)
                               for e in self._load_raw()) + ("\n" if self._load_raw() else ""),
                     encoding="utf-8")
        return p


class AuditIntegrityError(RuntimeError):
    pass


def _audit_cli() -> None:
    """Independent verifier: python3 -m sic_semantic_kernel.hash_audit <log> [--export <dest>]"""
    import argparse
    import sys

    ap = argparse.ArgumentParser(description="Verify hash-chained audit log")
    ap.add_argument("log")
    ap.add_argument("--export", default=None)
    args = ap.parse_args()
    audit = HashChainedAuditLog(args.log)
    rep = audit.verify()
    rep.pop("entries", None)
    if args.export and rep["ok"]:
        rep["exported_to"] = str(audit.export(args.export))
    print(json.dumps(rep, indent=2))
    sys.exit(0 if rep["ok"] else 1)


if __name__ == "__main__":
    _audit_cli()
