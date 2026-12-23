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
- Uncertain exposure is ALWAYS counted against effective risk budget.
"""
from __future__ import annotations

import contextlib
import json
import os
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .budget import BudgetError, BudgetLedger, TxLifecycle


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

    def __init__(self, *, journal_path: str | Path, **limits: Any) -> None:
        super().__init__(**limits)
        self.journal = Path(journal_path)
        self.journal.parent.mkdir(parents=True, exist_ok=True)
        self._lock_file = Path(str(self.journal) + ".lock")
        self._seen_events: set[str] = set()
        self._replay()

    def _replay_incremental(self) -> None:
        """Apply journal lines appended by other processes since last read."""
        if not self.journal.exists():
            return
        with self.journal.open("rb") as f:
            raw = f.read()
        if raw and not raw.endswith(b"\n"):
            raw = raw.rsplit(b"\n", 1)[0] + (b"\n" if b"\n" in raw else b"")
        for line in raw.decode("utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try: ev = json.loads(line)
            except json.JSONDecodeError: continue
            eid = ev.get("event_id")
            if eid and eid not in self._seen_events:
                self._seen_events.add(eid)
                self._apply_event(ev)

    def _truncate_torn_tail(self) -> None:
        if not self.journal.exists():
            return
        raw = self.journal.read_bytes()
        if raw and not raw.endswith(b"\n"):
            idx = raw.rfind(b"\n")
            keep = idx + 1 if idx >= 0 else 0
            with self.journal.open("r+b") as f:
                f.truncate(keep)
                f.flush()
                os.fsync(f.fileno())

    def _append(self, event: dict[str, Any]) -> None:
        event = {"event_id": uuid.uuid4().hex, "ts": time.time(), **event}
        line = (json.dumps(event, sort_keys=True, default=str) + "\n").encode("utf-8")
        fd = os.open(str(self.journal), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
        try:
            # Single write of a short line (< PIPE_BUF) is atomic on POSIX.
            written = os.write(fd, line)
            os.fsync(fd)
            if written != len(line):
                raise OSError("incomplete budget journal write")
            self._seen_events.add(event["event_id"])
        finally:
            os.close(fd)

    def _replay(self) -> None:
        """Rebuild state from a possibly crash-truncated journal."""
        if not self.journal.exists():
            return
        raw = self.journal.read_bytes()
        # If the last line lacks a trailing newline, a crash truncated it: drop it.
        if raw and not raw.endswith(b"\n"):
            raw = raw.rsplit(b"\n", 1)[0] + (b"\n" if b"\n" in raw else b"")
        seen: set[str] = set()
        with _file_lock(self._lock_file):
            for line in raw.decode("utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue  # torn/corrupt line -> ignore (fail safe)
                eid = ev.get("event_id")
                if eid in seen:
                    continue
                seen.add(eid)
                self._seen_events.add(eid)
                self._apply_event(ev)

    def _apply_event(self, ev: dict[str, Any]) -> None:
        kind = ev.get("kind")
        rid = str(ev.get("reservation_id"))
        amt = int(ev.get("amount_base", 0))
        state = self._state
        if kind == "reserve":
            state.reservations[rid] = amt
            state.decisions.append(ev.get("decision", {}))
        elif kind == "commit":
            if state.reservations.pop(rid, None) is not None:
                state.spent_base += amt
                state.spent_today_base += amt
            state.decisions.append(ev.get("decision", {}))
        elif kind == "release":
            state.reservations.pop(rid, None)
            state.decisions.append(ev.get("decision", {}))
        elif kind == "mark_uncertain":
            a = state.reservations.pop(rid, None)
            if a is not None:
                state.uncertain[rid] = {"tool": ev.get("tool", ""), "reason": ev.get("reason", ""),
                                        "ts": ev.get("ts", 0), "amount_base": a,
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
