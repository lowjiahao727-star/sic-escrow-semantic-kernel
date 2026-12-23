"""Cross-process, crash-safe budget ledger (JSONL append-only + file lock).

Design:
- One append-only JSONL file, one complete line per state transition.
- Cross-process exclusive lock (fcntl.flock on POSIX, msvcrt on Windows) held
  for read-modify-write of the in-memory projection + append.
- `os.write` on an O_APPEND fd with O_CREAT, followed by fsync -> atomic line
  append (no truncation/tearing on crash).
- On startup, replay the entire journal to reconstruct state. A partial final
  line (crash mid-write) is ignored (never treated as a valid reservation).
- Every event carries a unique event id; replay is idempotent.

F8 (journal integrity): every line is hash-chained (`prev`, `h`). With a
`key` the chain is HMAC-SHA256; without one it is SHA256 (tamper-EVIDENT only
for a naive editor; an attacker who can write the file can recompute a plain
SHA256 chain). The chain head is anchored in `<journal>.head` so truncation or
rollback of the journal fails closed. A consistent rollback of BOTH files is
not detectable locally (same limit as the approval journal); an attacker who
can write the journal and the anchor is outside this protection.
- Corrupt/malformed lines fail closed (except a torn final line, which is
  truncated under the lock before the next append).
- `commit`/`mark_uncertain`/`resolve_uncertain` use the amount held in the
  reservation/uncertain entry, never a client-supplied journal amount.

F9 (daily budget): a spend is attributed to the UTC day on which it is
committed (commit / resolve_uncertain(commit=True)). The day is derived from
each event's timestamp, so replay and process restarts keep `spent_today_base`
for the correct day. A clock moving backwards never resets the daily counter
(it only keeps counting).
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .budget import BudgetError, BudgetLedger, BudgetState, TxLifecycle

_GENESIS = "0" * 64
_VALID_KINDS = frozenset({"reserve", "commit", "release", "mark_uncertain",
                          "resolve_uncertain", "operation"})


@contextlib.contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name == "nt":
            import msvcrt  # type: ignore[import-not-found]
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)  # type: ignore[attr-defined]
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)  # type: ignore[attr-defined]
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt  # type: ignore[import-not-found]
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined]
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)  # type: ignore[attr-defined]
    finally:
        os.close(fd)


class PersistentBudgetLedger(BudgetLedger):
    """BudgetLedger with crash-safe cross-process persistence."""

    MIN_KEY_BYTES = 32

    def __init__(self, *, journal_path: str | Path, key: str | None = None,
                 allow_unkeyed: bool = False,
                 allow_legacy_migration: bool = False,
                 **limits: Any) -> None:
        super().__init__(**limits)
        # F17: production mode REQUIRES an HMAC key. SHA-only mode is an
        # explicit test-only opt-in (allow_unkeyed=True) and is never entered
        # silently.
        if key is None:
            if not allow_unkeyed:
                raise BudgetError(
                    "budget HMAC key required (production mode); pass key=<32+ byte "
                    "secret> or allow_unkeyed=True for test-only SHA mode"
                )
        elif len(key.encode()) < self.MIN_KEY_BYTES:
            raise BudgetError(
                f"budget HMAC key must be at least {self.MIN_KEY_BYTES} bytes"
            )
        self._allow_legacy_migration = allow_legacy_migration
        # "hmac-sha256" (production) or "sha256-test" (explicit test-only).
        self.integrity_mode = "hmac-sha256" if key else "sha256-test"
        self.journal = Path(journal_path)
        self.journal.parent.mkdir(parents=True, exist_ok=True)
        self._lock_file = Path(str(self.journal) + ".lock")
        self._head_path = Path(str(self.journal) + ".head")
        self._key = hashlib.sha256(key.encode()).digest() if key else None
        self._head = _GENESIS
        self._count = 0
        self._seen_events: set[str] = set()
        self._reject_symlinks()
        self._replay()

    def _reject_symlinks(self) -> None:
        """F16: refuse symlinked journal/head/lock (TOCTOU hardening)."""
        for p in (self.journal, self._head_path, self._lock_file):
            if p.is_symlink():
                raise BudgetError("budget journal path must not be a symlink (fail closed)")

    # ---- journal integrity (F8) ----
    def _chain_hash(self, prev: str, ev: dict[str, Any]) -> str:
        payload = {k: v for k, v in ev.items() if k not in ("prev", "h")}
        msg = f"{prev}|{json.dumps(payload, sort_keys=True, default=str)}".encode()
        if self._key is not None:
            return hmac.new(self._key, msg, hashlib.sha256).hexdigest()
        return hashlib.sha256(msg).hexdigest()

    def _load_lines(self) -> list[bytes]:
        if not self.journal.exists():
            return []
        raw = self.journal.read_bytes()
        if raw and not raw.endswith(b"\n"):
            # Torn final line from a crash: drop it (never a valid event).
            raw = raw.rsplit(b"\n", 1)[0] + (b"\n" if b"\n" in raw else b"")
        return [ln for ln in raw.split(b"\n") if ln.strip()]

    def _truncate_torn_tail(self) -> None:
        if not self.journal.exists():
            return
        raw = self.journal.read_bytes()
        if raw and not raw.endswith(b"\n"):
            idx = raw.rfind(b"\n")
            keep = idx + 1 if idx >= 0 else 0
            fd = os.open(str(self.journal), os.O_RDWR)
            try:
                os.ftruncate(fd, keep)
                os.fsync(fd)
            finally:
                os.close(fd)

    def _key_id(self) -> str:
        """Short identifier of the active HMAC key (binds the head to the key)."""
        if self._key is None:
            return "sha256-test"
        return hashlib.sha256(self._key).hexdigest()[:16]

    def _read_head(self) -> dict | None:
        if not self._head_path.exists():
            return None
        try:
            d = json.loads(self._head_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise BudgetError("budget journal head corrupt (fail closed)") from None
        h = d.get("h") if isinstance(d, dict) else None
        if not isinstance(h, str):
            raise BudgetError("budget journal head corrupt (fail closed)")
        return d

    def _write_head(self, head: str, count: int) -> None:
        tmp = Path(str(self._head_path) + ".tmp")
        data = (json.dumps({"h": head, "n": count, "kid": self._key_id()},
                           sort_keys=True) + "\n").encode()
        fd = os.open(str(tmp), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        try:
            written = os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        if written != len(data):
            raise OSError("incomplete budget journal head write")
        os.replace(tmp, self._head_path)
        if os.name != "nt":
            try:
                dfd = os.open(str(self._head_path.parent), os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            except OSError:
                pass

    def _verify_lines(self, lines: list[bytes]) -> tuple[list[dict], str]:
        events: list[dict] = []
        head = _GENESIS
        for raw in lines:
            try:
                ev = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise BudgetError("budget journal corrupt (fail closed)") from None
            if not isinstance(ev, dict):
                raise BudgetError("budget journal corrupt (fail closed)")
            if ev.get("prev") != head or not isinstance(ev.get("h"), str):
                raise BudgetError("budget journal chain invalid (fail closed)")
            if not hmac.compare_digest(self._chain_hash(head, ev), ev["h"]):
                raise BudgetError("budget journal hash mismatch (fail closed)")
            head = ev["h"]
            events.append(ev)
        return events, head

    def _is_legacy(self, lines: list[bytes]) -> bool:
        """A pre-F8 journal has no `h` field on its first line."""
        if not lines:
            return False
        try:
            ev = json.loads(lines[0].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return False  # let _verify_lines fail closed
        return isinstance(ev, dict) and "h" not in ev

    def _upgrade_legacy(self, lines: list[bytes]) -> None:
        """Rewrite a pre-F8 journal into the hash-chained format (one time)."""
        events: list[dict] = []
        for raw in lines:
            try:
                ev = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise BudgetError("budget journal corrupt (fail closed)") from None
            if not isinstance(ev, dict):
                raise BudgetError("budget journal corrupt (fail closed)")
            events.append(ev)
        head = _GENESIS
        out: list[str] = []
        for ev in events:
            ev = dict(ev)
            ev["prev"] = head
            ev["h"] = self._chain_hash(head, ev)
            head = ev["h"]
            out.append(json.dumps(ev, sort_keys=True, default=str))
        tmp = Path(str(self.journal) + ".tmp")
        data = ("\n".join(out) + "\n").encode("utf-8")
        fd = os.open(str(tmp), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        try:
            written = os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        if written != len(data):
            raise OSError("incomplete budget journal migration")
        os.replace(tmp, self.journal)
        self._head = head
        self._count = len(events)
        self._write_head(head, len(events))

    def _replay(self) -> None:
        """Rebuild state from a verified (possibly legacy) journal."""
        with _file_lock(self._lock_file):
            self._rebuild()

    def _rebuild(self) -> None:
        self._reject_symlinks()
        lines = self._load_lines()
        if self._is_legacy(lines):
            if not self._allow_legacy_migration:
                # F12: a forged legacy-format journal (no chain fields) must
                # NOT be trusted; migrating it would silently overwrite the
                # .head anchor with an attacker-chosen state.
                raise BudgetError(
                    "legacy budget journal without a hash chain (fail closed); "
                    "pass allow_legacy_migration=True once to migrate explicitly"
                )
            self._upgrade_legacy(lines)
            lines = self._load_lines()
        events, head = self._verify_lines(lines)
        anchor = self._read_head()
        if anchor is None:
            if events:
                raise BudgetError("budget journal anchor missing (fail closed)")
        elif anchor.get("h") != head:
            raise BudgetError("budget journal truncated or tampered (fail closed)")
        elif anchor.get("kid") != self._key_id():
            # F19: an old key must not keep writing after a rekey (even when the
            # journal was empty at rotation time and the chain starts at GENESIS).
            raise BudgetError("budget journal key id mismatch (fail closed)")
        state = BudgetState()
        for ev in events:
            self._apply_event(ev, state)
        self._state = state
        self._head = head
        self._count = len(events)
        self._seen_events = {e["event_id"] for e in events
                             if isinstance(e.get("event_id"), str)}

    def _replay_incremental(self) -> None:
        """Re-read the journal and rebuild state (all events, verified)."""
        self._rebuild()

    def _append(self, event: dict[str, Any]) -> None:
        self._reject_symlinks()
        event = {"event_id": uuid.uuid4().hex, "ts": time.time(), **event}
        event["prev"] = self._head
        event["h"] = self._chain_hash(self._head, event)
        line = (json.dumps(event, sort_keys=True, default=str) + "\n").encode("utf-8")
        fd = os.open(str(self.journal), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
        try:
            # Single write of a short line (< PIPE_BUF) is atomic on POSIX.
            written = os.write(fd, line)
            os.fsync(fd)
            if written != len(line):
                raise OSError("incomplete budget journal write")
        finally:
            os.close(fd)
        self._head = event["h"]
        self._count += 1
        self._seen_events.add(event["event_id"])
        self._write_head(self._head, self._count)

    def _apply_event(self, ev: dict[str, Any], state: BudgetState) -> None:
        kind = ev.get("kind")
        if kind not in _VALID_KINDS:
            raise BudgetError("budget journal has an unknown event kind (fail closed)")
        rid = str(ev.get("reservation_id") or "")
        try:
            amt = int(ev.get("amount_base", 0))
        except (TypeError, ValueError):
            raise BudgetError("budget journal has an invalid amount (fail closed)") from None
        # F9: attribute the event to its UTC day (derived from the event ts).
        try:
            ts = float(ev.get("ts", 0))
        except (TypeError, ValueError):
            raise BudgetError("budget journal has an invalid ts (fail closed)") from None
        self._roll_day_to(state, time.strftime("%Y-%m-%d", time.gmtime(ts)))
        if kind == "reserve":
            if amt <= 0 or not rid:
                raise BudgetError("budget journal has an invalid reserve (fail closed)")
            state.reservations[rid] = amt
            state.decisions.append(ev.get("decision", {}))
        elif kind == "commit":
            held = state.reservations.pop(rid, None)
            if held is not None:
                if amt not in (0, held):
                    raise BudgetError("budget journal commit amount mismatch (fail closed)")
                state.spent_base += held
                state.spent_today_base += held
            state.decisions.append(ev.get("decision", {}))
        elif kind == "release":
            state.reservations.pop(rid, None)
            state.decisions.append(ev.get("decision", {}))
        elif kind == "mark_uncertain":
            held = state.reservations.pop(rid, None)
            if held is not None:
                state.uncertain[rid] = {"tool": ev.get("tool", ""),
                                        "reason": ev.get("reason", ""),
                                        "ts": ev.get("ts", 0),
                                        "amount_base": held,
                                        "lifecycle": ev.get("lifecycle", "BROADCAST_UNKNOWN")}
            state.decisions.append(ev.get("decision", {}))
        elif kind == "resolve_uncertain":
            info = state.uncertain.pop(rid, None)
            if info is not None:
                if ev.get("commit"):
                    state.spent_base += info["amount_base"]
                    state.spent_today_base += info["amount_base"]
                else:
                    state.consumed_uncertain_base += info["amount_base"]
            state.decisions.append(ev.get("decision", {}))
        elif kind == "operation":
            state.decisions.append(ev.get("decision", {}))

    @staticmethod
    def _roll_day_to(state: BudgetState, day: str) -> None:
        """Roll the daily counter forward only (a backwards clock never resets)."""
        if day > state.day:
            state.day = day
            state.spent_today_base = 0

    @staticmethod
    def _atomic_write(path: Path, data: bytes) -> None:
        """Write data via tmp + fsync + replace (+ dir fsync); reject short writes."""
        tmp = Path(str(path) + ".tmp")
        fd = os.open(str(tmp), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        try:
            written = os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        if written != len(data):
            raise OSError(f"incomplete write to {path.name}")
        os.replace(tmp, path)
        if os.name != "nt":
            try:
                dfd = os.open(str(path.parent), os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            except OSError:
                pass

    def _write_backup(self) -> None:
        """Atomically copy journal + head to .bak before a rekey rewrite."""
        for src in (self.journal, self._head_path):
            if not src.exists():
                continue
            self._atomic_write(Path(str(src) + ".bak"), src.read_bytes())

    @classmethod
    def restore_from_backup(cls, *, journal_path: str | Path, key: str | None = None,
                            allow_unkeyed: bool = False,
                            allow_legacy_migration: bool = False,
                            **limits: Any) -> PersistentBudgetLedger:
        """Restore journal + head from .bak after an interrupted rekey, then open.

        Recovery does not verify the (possibly half-rotated) live files first;
        it copies the verified pre-rekey backup back and opens normally.
        """
        j = Path(journal_path)
        if j.is_symlink() or Path(str(j) + ".head").is_symlink():
            raise BudgetError("budget journal path must not be a symlink (fail closed)")
        for dst in (j, Path(str(j) + ".head")):
            bak = Path(str(dst) + ".bak")
            if bak.exists():
                cls._atomic_write(dst, bak.read_bytes())
        return cls(journal_path=j, key=key, allow_unkeyed=allow_unkeyed,
                   allow_legacy_migration=allow_legacy_migration, **limits)

    def rekey(self, new_key: str) -> None:
        """Rotate the HMAC key: verify the old chain, re-chain, write new head.

        Fail closed if the old journal does not verify with the current key.
        The journal content is unchanged; only prev/h are recomputed.
        """
        if len(new_key.encode()) < self.MIN_KEY_BYTES:
            raise BudgetError(f"budget HMAC key must be at least {self.MIN_KEY_BYTES} bytes")
        self._reject_symlinks()
        with _file_lock(self._lock_file):
            lines = self._load_lines()
            events, head = self._verify_lines(lines)
            anchor = self._read_head()
            if anchor is None:
                if events:
                    raise BudgetError("budget journal anchor missing (fail closed)")
            elif anchor.get("h") != head or anchor.get("kid") != self._key_id():
                raise BudgetError("budget journal truncated or tampered (fail closed)")
            # F18: keep a verified copy of the old state so a crash between
            # the journal replace and the head write is recoverable.
            self._write_backup()
            old_key = self._key
            self._key = hashlib.sha256(new_key.encode()).digest()
            try:
                new_head = _GENESIS
                out: list[str] = []
                for ev in events:
                    ev = dict(ev)
                    ev.pop("h", None)
                    ev.pop("prev", None)
                    ev["prev"] = new_head
                    ev["h"] = self._chain_hash(new_head, ev)
                    new_head = ev["h"]
                    out.append(json.dumps(ev, sort_keys=True, default=str))
                tmp = Path(str(self.journal) + ".tmp")
                data = ("\n".join(out) + "\n").encode("utf-8") if out else b""
                fd = os.open(str(tmp), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
                try:
                    written = os.write(fd, data)
                    os.fsync(fd)
                finally:
                    os.close(fd)
                if written != len(data):
                    raise OSError("incomplete budget journal rekey")
                os.replace(tmp, self.journal)
                self._head = new_head
                self._count = len(events)
                self._write_head(new_head, len(events))
            except Exception:
                self._key = old_key
                raise
            self.integrity_mode = "hmac-sha256"

    # ---- override every mutating method with lock + journal append ----
    def reserve(self, agent_id: str, operation: str, amount_base: int, *, approved: bool = False) -> str:
        with _file_lock(self._lock_file):
            self._truncate_torn_tail()
            self._replay_incremental()
            rid = super().reserve(agent_id, operation, amount_base, approved=approved)
            d = self._state.decisions[-1]
            self._append({"kind": "reserve", "reservation_id": rid, "amount_base": amount_base,
                          "tool": operation, "decision": d})
            return rid

    def commit(self, reservation_id: str) -> None:
        with _file_lock(self._lock_file):
            self._truncate_torn_tail()
            self._replay_incremental()
            amt = self._state.reservations.get(reservation_id)
            if amt is None:
                raise BudgetError("unknown or already-committed reservation")
            super().commit(reservation_id)
            self._append({"kind": "commit", "reservation_id": reservation_id, "amount_base": amt})

    def release(self, reservation_id: str) -> None:
        with _file_lock(self._lock_file):
            self._truncate_torn_tail()
            self._replay_incremental()
            amt = self._state.reservations.get(reservation_id)
            if amt is None:
                raise BudgetError("unknown or already-released reservation")
            super().release(reservation_id)
            self._append({"kind": "release", "reservation_id": reservation_id, "amount_base": amt})

    def mark_uncertain(self, reservation_id: str, tool: str, reason: str,
                       lifecycle: TxLifecycle = TxLifecycle.BROADCAST_UNKNOWN) -> None:
        with _file_lock(self._lock_file):
            self._truncate_torn_tail()
            self._replay_incremental()
            amt = self._state.reservations.get(reservation_id)
            if amt is None:
                raise BudgetError("unknown or already-resolved reservation")
            super().mark_uncertain(reservation_id, tool, reason, lifecycle=lifecycle)
            self._append({"kind": "mark_uncertain", "reservation_id": reservation_id,
                          "amount_base": amt, "tool": tool, "reason": reason,
                          "lifecycle": lifecycle.value, "decision": self._state.decisions[-1]})

    def resolve_uncertain(self, reservation_id: str, *, commit: bool) -> None:
        with _file_lock(self._lock_file):
            self._truncate_torn_tail()
            self._replay_incremental()
            if reservation_id not in self._state.uncertain:
                raise BudgetError("unknown uncertain reservation")
            super().resolve_uncertain(reservation_id, commit=commit)
            self._append({"kind": "resolve_uncertain", "reservation_id": reservation_id,
                          "commit": commit, "decision": self._state.decisions[-1]})

    def record_operation(self, agent: str, tool: str) -> None:
        with _file_lock(self._lock_file):
            self._truncate_torn_tail()
            self._replay_incremental()
            super().record_operation(agent, tool)
            self._append({"kind": "operation", "tool": tool,
                          "decision": self._state.decisions[-1]})
