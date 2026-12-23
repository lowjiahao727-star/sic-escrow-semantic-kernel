"""One-time, operation-bound, expiring approval tokens with durable consumption.

Static shared secrets allow replay across operations, tools and parameters.
`ApprovalManager` signs (expiry, tool, canonical parameter digest) with an
HMAC key held by the operator. Consumption is delegated to a pluggable
`ConsumptionStore` (default: cross-process file store with flock + fsync).
Only the SHA256 digest of a token is stored, never the token itself.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from typing import Protocol


class ApprovalError(RuntimeError):
    """Raised when an approval token is missing, invalid, reused or expired."""


class ConsumptionStore(Protocol):
    """Replaceable interface for multi-machine deployments (Redis/SQL/etc).

    `consume(token_id)` MUST be atomic: return True only on the first
    successful consumption; raise on storage failure (fail closed).
    """
    def consume(self, token_id: str) -> bool: ...


def _digest(tool: str, params: dict) -> str:
    clean = {k: v for k, v in params.items() if k != "approval_token"}
    canonical = json.dumps({"tool": tool, "params": clean}, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def token_id(token: str) -> str:
    """Opaque digest of a token for storage (never store the token itself)."""
    return hashlib.sha256(token.encode()).hexdigest()


class FileConsumptionStore:
    """Cross-process, crash-safe, append-only consumption journal.

    - Exclusive OS file lock (flock on POSIX, msvcrt on Windows) for the
      check-and-append critical section.
    - Single short O_APPEND write + fsync per consumed token_id.
    - Replay ignores torn/corrupt lines; duplicate token_id is refused.
    - Local machine scope only: does NOT provide multi-host consistency.
      Inject a distributed ConsumptionStore for multi-machine deployments.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_path = Path(str(self.path) + ".lock")
        self._seen: set[str] = set()
        self._replay()

    def _lock_fd(self) -> int:
        return os.open(str(self._lock_path), os.O_CREAT | os.O_RDWR, 0o600)

    def _acquire(self, fd: int) -> None:
        if os.name == "nt":
            import msvcrt  # type: ignore[import-not-found]
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)  # type: ignore[attr-defined]
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)  # type: ignore[attr-defined]

    def _release(self, fd: int) -> None:
        if os.name == "nt":
            import msvcrt  # type: ignore[import-not-found]
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined]
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)  # type: ignore[attr-defined]

    def _load_lines(self) -> list[bytes]:
        if not self.path.exists():
            return []
        raw = self.path.read_bytes()
        if raw and not raw.endswith(b"\n"):
            # Truncated final line from a crash: drop it (never a valid consume).
            raw = raw.rsplit(b"\n", 1)[0] + (b"\n" if b"\n" in raw else b"")
        return [ln for ln in raw.split(b"\n") if ln.strip()]

    def _truncate_torn_tail(self) -> None:
        """Remove an incomplete final line under the lock before appending."""
        if not self.path.exists():
            return
        raw = self.path.read_bytes()
        if raw and not raw.endswith(b"\n"):
            idx = raw.rfind(b"\n")
            keep = idx + 1 if idx >= 0 else 0
            with self.path.open("r+b") as f:
                f.truncate(keep)
                f.flush()
                os.fsync(f.fileno())

    def _replay(self) -> None:
        for line in self._load_lines():
            try:
                ev = json.loads(line.decode("utf-8"))
                tid = ev.get("token_id")
                if isinstance(tid, str) and len(tid) == 64:
                    self._seen.add(tid)
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue  # corrupt line ignored; valid lines remain authoritative

    def consume(self, token_id: str) -> bool:
        """Atomically consume token_id once. Raises OSError on storage failure."""
        fd = self._lock_fd()
        try:
            self._acquire(fd)
            try:
                # Pick up consumptions from other processes before checking.
                self._truncate_torn_tail()
                self._replay()
                if token_id in self._seen:
                    return False
                line = (json.dumps({"token_id": token_id, "ts": time.time()},
                                   sort_keys=True) + "\n").encode("utf-8")
                wfd = os.open(str(self.path), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
                try:
                    written = os.write(wfd, line)
                    os.fsync(wfd)
                finally:
                    os.close(wfd)
                if written != len(line):  # partial write -> fail closed
                    raise OSError("incomplete approval journal write")
                # Trim any torn tail that may have existed before our append.
                self._truncate_torn_tail()
                self._seen.add(token_id)
                return True
            finally:
                self._release(fd)
        finally:
            os.close(fd)


class InMemoryConsumptionStore:
    """Ephemeral fallback for tests only; not durable across processes."""
    def __init__(self) -> None: self._used: set[str] = set()
    def consume(self, token_id: str) -> bool:
        if token_id in self._used: return False
        self._used.add(token_id)
        return True


class ApprovalManager:
    """Immutable approval verifier; secret and consumption store cannot be swapped.

    F1 fix: previous public `store` and writable `_secret` allowed an in-process
    attacker to replace consumption backends or forge tokens with a new secret
    without touching `_frozen` or `_mcp`. All auth state is now read-only.
    """
    __slots__ = ("_secret", "_store", "_ttl_seconds")

    def __init__(self, secret: str, *, ttl_seconds: float = 60.0,
                 store: ConsumptionStore | None = None) -> None:
        if not secret or len(secret) < 8:
            raise ValueError("approval secret must be at least 8 chars")
        object.__setattr__(self, "_secret", secret.encode())
        object.__setattr__(self, "_ttl_seconds", ttl_seconds)
        object.__setattr__(self, "_store", store or InMemoryConsumptionStore())

    @property
    def ttl_seconds(self) -> float:
        return self._ttl_seconds  # type: ignore[attr-defined]

    @property
    def store(self) -> ConsumptionStore:
        return self._store  # type: ignore[attr-defined]

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("ApprovalManager is immutable")

    def _sign(self, payload: str, secret: bytes | None = None) -> str:
        return hmac.new(secret if secret is not None else self._secret,  # type: ignore[attr-defined]
                        payload.encode(), hashlib.sha256).hexdigest()

    def issue(self, tool: str, params: dict, *, ttl_seconds: float | None = None) -> str:
        """Issue a one-time token bound to tool + exact parameters + expiry."""
        exp = int(time.time() + (ttl_seconds if ttl_seconds is not None else self.ttl_seconds))
        nonce = secrets.token_hex(8)  # unique per issuance, even within same second
        payload = f"{exp}.{tool}.{_digest(tool, params)}.{nonce}"
        return f"{exp}.{nonce}.{self._sign(payload)}"

    def verify_and_consume(self, tool: str, params: dict, token: str | None,
                           *, expected_secret: str | None = None) -> None:
        """Verify signature/binding/expiry then atomically consume once.

        Storage errors fail closed (never grant approval on journal failure).
        """
        if not token or "." not in token:
            raise ApprovalError("missing approval token")
        parts = token.split(".")
        if len(parts) != 3:
            raise ApprovalError("malformed approval token")
        exp_s, nonce, sig = parts
        try:
            exp = int(exp_s)
        except ValueError:
            raise ApprovalError("malformed approval token") from None
        if exp < time.time():
            raise ApprovalError("approval token expired")
        payload = f"{exp}.{tool}.{_digest(tool, params)}.{nonce}"
        key = expected_secret.encode() if expected_secret is not None else None
        expected = self._sign(payload, secret=key)
        if not hmac.compare_digest(sig, expected):
            raise ApprovalError("approval token does not match tool/parameters")
        try:
            ok = self.store.consume(token_id(token))
        except Exception as exc:
            raise ApprovalError(f"approval journal failure (fail closed): {type(exc).__name__}") from None
        if not ok:
            raise ApprovalError("approval token already consumed")
