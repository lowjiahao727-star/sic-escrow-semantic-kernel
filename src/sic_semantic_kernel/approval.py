"""One-time, operation-bound, expiring approval tokens with durable consumption.

Static shared secrets allow replay across operations, tools and parameters.
`ApprovalManager` signs (expiry, tool, canonical parameter digest, nonce) with
an HMAC key held by the operator. Consumption is delegated to a pluggable
`ConsumptionStore` (default: cross-process file store with flock + fsync).
Only the SHA256 digest of a token is stored, never the token itself.

Threat model and limits (do not overclaim):
- Python object encapsulation (`__slots__`, read-only store handle) prevents
  accidental or naive in-process mutation. It CANNOT stop arbitrary code in the
  same process (`object.__setattr__`, ctypes, reading memory, calling the
  store). Same-process code execution is out of scope, like every in-process
  guard.
- The file journal is hash-chained (HMAC-keyed when the approval secret is
  available) and anchored in `<journal>.head`. Truncation, reordering, line
  edits and a deleted anchor fail closed. An attacker who can write BOTH the
  journal and the anchor and knows the approval secret can still reset state:
  a local file store cannot defend against that. Use a distributed
  `ConsumptionStore` with its own authentication for multi-host or
  hostile-local-disk deployments.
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

_GENESIS = "0" * 64


class ApprovalError(RuntimeError):
    """Raised when an approval token is missing, invalid, reused or expired."""


class AnchorStore(Protocol):
    """Optional EXTERNAL monotonic anchor (rollback resistance, F1-A).

    Must live outside the attacker's write scope (remote DB row with CAS,
    on-chain value, KMS, ...). `read()` returns the last recorded head (or
    None when empty); `advance(head)` must be monotonic: it may only move
    forward and must reject stale values. With an anchor, restoring an old
    local journal/head pair is detected because the anchor still holds a
    newer head.
    """
    def read(self) -> str | None: ...
    def advance(self, head: str) -> None: ...


def _open_flags(base: int) -> int:
    """Add O_NOFOLLOW where supported (POSIX) to reduce symlink TOCTOU."""
    return base | getattr(os, "O_NOFOLLOW", 0)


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
    """Cross-process, crash-safe, tamper-evident append-only journal.

    - Exclusive OS file lock (flock on POSIX, msvcrt on Windows) around the
      read-verify-append critical section.
    - Every line carries a hash chain (`prev`, `h`) over
      (prev, token_id, ts); `h` is HMAC-SHA256 when a key is supplied, else
      SHA256. The chain head is anchored in `<journal>.head`.
    - Truncation / reordering / edited lines / a missing anchor fail closed.
    - A torn final line (crash mid-write) is truncated under the lock first;
      any other malformed line fails closed instead of being ignored.
    - Local machine scope only: does NOT provide multi-host consistency.
      Inject a distributed ConsumptionStore for multi-machine deployments.
    """

    __slots__ = ("_anchor", "_head_path", "_key", "_lock_path", "_path", "_seen")

    def __init__(self, path: str | Path, *, key: str | None = None,
                 anchor: AnchorStore | None = None) -> None:
        p = Path(path)
        if p.is_symlink():
            raise OSError("approval journal must not be a symlink")
        self._anchor = anchor
        self._path = p
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_path = Path(str(self._path) + ".lock")
        self._head_path = Path(str(self._path) + ".head")
        self._seen: set[str] = set()
        self._key = hashlib.sha256(key.encode()).digest() if key else None

    @property
    def path(self) -> Path:
        """Read-only path value (mutating the journal is detected on consume)."""
        return self._path

    def _lock_fd(self) -> int:
        return os.open(str(self._lock_path), _open_flags(os.O_CREAT | os.O_RDWR), 0o600)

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
        if not self._path.exists():
            return []
        raw = self._path.read_bytes()
        if raw and not raw.endswith(b"\n"):
            # Truncated final line from a crash: drop it (never a valid consume).
            raw = raw.rsplit(b"\n", 1)[0] + (b"\n" if b"\n" in raw else b"")
        return [ln for ln in raw.split(b"\n") if ln.strip()]

    def _truncate_torn_tail(self) -> None:
        """Remove an incomplete final line under the lock before appending."""
        if not self._path.exists():
            return
        raw = self._path.read_bytes()
        if raw and not raw.endswith(b"\n"):
            idx = raw.rfind(b"\n")
            keep = idx + 1 if idx >= 0 else 0
            fd = os.open(str(self._path), _open_flags(os.O_RDWR))
            try:
                os.ftruncate(fd, keep)
                os.fsync(fd)
            finally:
                os.close(fd)

    def _chain_hash(self, prev: str, tid: str, ts: float) -> str:
        msg = f"{prev}|{tid}|{ts}".encode()
        if self._key is not None:
            return hmac.new(self._key, msg, hashlib.sha256).hexdigest()
        return hashlib.sha256(msg).hexdigest()

    def _verify_and_load(self) -> tuple[list[dict], str]:
        """Verify the hash chain and return (events, head). Fail closed."""
        events: list[dict] = []
        prev = _GENESIS
        for raw in self._load_lines():
            try:
                ev = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise OSError("corrupt approval journal (fail closed)") from None
            if not isinstance(ev, dict):
                raise OSError("corrupt approval journal (fail closed)")
            tid, ts, ph, h = (ev.get("token_id"), ev.get("ts"),
                              ev.get("prev"), ev.get("h"))
            if not (isinstance(tid, str) and len(tid) == 64
                    and isinstance(ts, (int, float)) and not isinstance(ts, bool)
                    and ph == prev and isinstance(h, str)):
                raise OSError("approval journal chain invalid (fail closed)")
            if not hmac.compare_digest(self._chain_hash(prev, tid, ts), h):
                raise OSError("approval journal hash mismatch (fail closed)")
            prev = h
            events.append(ev)
        return events, prev

    def _read_head(self) -> str | None:
        if not self._head_path.exists():
            return None
        try:
            fd = os.open(str(self._head_path), _open_flags(os.O_RDONLY))
            try:
                raw = os.read(fd, 65536)
            finally:
                os.close(fd)
            d = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError):
            raise OSError("corrupt approval journal head (fail closed)") from None
        h = d.get("h") if isinstance(d, dict) else None
        if not isinstance(h, str):
            raise OSError("corrupt approval journal head (fail closed)")
        return h

    def _write_head(self, head: str, count: int) -> None:
        tmp = Path(str(self._head_path) + ".tmp")
        data = (json.dumps({"h": head, "n": count}, sort_keys=True) + "\n").encode()
        fd = os.open(str(tmp), _open_flags(os.O_CREAT | os.O_WRONLY | os.O_TRUNC), 0o600)
        try:
            written = os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        if written != len(data):
            raise OSError("incomplete approval journal head write")
        os.replace(tmp, self._head_path)
        # Make the rename durable (directory metadata).
        if os.name != "nt":
            try:
                dfd = os.open(str(self._head_path.parent), os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            except OSError:
                pass

    def _replay(self) -> None:
        """Rebuild the in-memory view from the verified journal (fail closed)."""
        events, _head = self._verify_and_load()
        self._seen = {e["token_id"] for e in events}

    def consume(self, token_id: str) -> bool:
        """Atomically consume token_id once. Raises OSError on storage failure."""
        if self._path.is_symlink() or self._head_path.is_symlink():
            raise OSError("approval journal must not be a symlink")
        fd = self._lock_fd()
        try:
            self._acquire(fd)
            try:
                # Pick up consumptions from other processes before checking.
                self._truncate_torn_tail()
                events, head = self._verify_and_load()
                anchor = self._read_head()
                if anchor is None:
                    if events:
                        # A non-empty journal without its anchor cannot be
                        # trusted: it may have been truncated/reset.
                        raise OSError("approval journal anchor missing (fail closed)")
                elif anchor != head:
                    raise OSError("approval journal truncated or tampered (fail closed)")
                if self._anchor is not None:
                    ext = self._anchor.read()
                    if ext is None:
                        if head != _GENESIS:
                            raise OSError("external anchor missing for non-empty journal")
                    elif ext != head:
                        # Local files were rolled back (or the anchor is ahead):
                        # the external monotonic state wins -> fail closed.
                        raise OSError("approval journal head does not match external anchor (rollback)")
                seen = {e["token_id"] for e in events}
                if token_id in seen:
                    self._seen = seen
                    return False
                ts = time.time()
                h = self._chain_hash(head, token_id, ts)
                line = (json.dumps(
                    {"token_id": token_id, "ts": ts, "prev": head, "h": h},
                    sort_keys=True) + "\n").encode("utf-8")
                wfd = os.open(str(self._path), _open_flags(os.O_CREAT | os.O_WRONLY | os.O_APPEND), 0o600)
                try:
                    written = os.write(wfd, line)
                    os.fsync(wfd)
                finally:
                    os.close(wfd)
                if written != len(line):  # partial write -> fail closed
                    raise OSError("incomplete approval journal write")
                self._write_head(h, len(events) + 1)
                if self._anchor is not None:
                    self._anchor.advance(h)
                self._seen = seen | {token_id}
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


class _StoreHandle:
    """Read-only handle that exposes only `consume()`.

    Prevents callers holding `ApprovalManager.store` from reading or mutating
    the store's internal journal path / in-memory state. Not a defense against
    arbitrary code in the same process (see module docstring).
    """
    __slots__ = ("_consume",)

    def __init__(self, store: ConsumptionStore) -> None:
        object.__setattr__(self, "_consume", store.consume)

    def consume(self, token_id: str) -> bool:
        return self._consume(token_id)  # type: ignore[attr-defined]

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("consumption store handle is read-only")


class ApprovalManager:
    """Immutable approval verifier; secret and consumption store cannot be swapped.

    F1 fix: previous public `store` and writable `_secret` allowed an in-process
    attacker to replace consumption backends or forge tokens with a new secret
    without touching `_frozen` or `_mcp`. Auth state is read-only and the store
    is exposed only through a consume()-only handle.
    """
    __slots__ = ("_scope", "_secret", "_store", "_ttl_seconds")

    def __init__(self, secret: str, *, ttl_seconds: float = 60.0,
                 store: ConsumptionStore | None = None,
                 scope: str | None = None) -> None:
        if not secret or len(secret) < 8:
            raise ValueError("approval secret must be at least 8 chars")
        object.__setattr__(self, "_secret", secret.encode())
        object.__setattr__(self, "_ttl_seconds", ttl_seconds)
        object.__setattr__(self, "_store", store or InMemoryConsumptionStore())
        # F10: environment binding. When set, the signed payload includes the
        # scope (chain id | escrow | signer), so a token issued for one
        # environment is NOT accepted by another one sharing the same secret.
        object.__setattr__(self, "_scope", scope)

    @property
    def ttl_seconds(self) -> float:
        return self._ttl_seconds  # type: ignore[attr-defined]

    @property
    def store(self) -> ConsumptionStore:
        return _StoreHandle(self._store)  # type: ignore[attr-defined]

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("ApprovalManager is immutable")

    def _sign(self, payload: str, secret: bytes | None = None) -> str:
        return hmac.new(secret if secret is not None else self._secret,  # type: ignore[attr-defined]
                        payload.encode(), hashlib.sha256).hexdigest()

    def _payload(self, exp: int, tool: str, params: dict, nonce: str) -> str:
        base = f"{exp}.{tool}.{_digest(tool, params)}.{nonce}"
        scope = self._scope  # type: ignore[attr-defined]
        return f"{base}|scope={scope}" if scope else base

    def issue(self, tool: str, params: dict, *, ttl_seconds: float | None = None) -> str:
        """Issue a one-time token bound to tool + exact parameters + expiry."""
        exp = int(time.time() + (ttl_seconds if ttl_seconds is not None else self.ttl_seconds))
        nonce = secrets.token_hex(8)  # unique per issuance, even within same second
        payload = self._payload(exp, tool, params, nonce)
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
        payload = self._payload(exp, tool, params, nonce)
        key = expected_secret.encode() if expected_secret is not None else None
        expected = self._sign(payload, secret=key)
        if not hmac.compare_digest(sig, expected):
            raise ApprovalError("approval token does not match tool/parameters")
        try:
            ok = self._store.consume(token_id(token))  # type: ignore[attr-defined]
        except Exception as exc:
            raise ApprovalError(f"approval journal failure (fail closed): {type(exc).__name__}") from None
        if not ok:
            raise ApprovalError("approval token already consumed")
