"""Application-layer budget control (PHASE 4).

Integer base-unit accounting with per-agent + global limits, daily cap,
atomic reservation under concurrency, explicit approval threshold, and an
append-only audit trail. The upstream MCP spend limit and the on-chain caps
remain independent final lines of defence.

Not a substitute for the escrow contract; an additional safety boundary.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class TxLifecycle(Enum):
    """Explicit transaction lifecycle; never infer from raw error strings."""
    NOT_BROADCAST = "NOT_BROADCAST"
    BROADCAST_CONFIRMED = "BROADCAST_CONFIRMED"
    BROADCAST_UNKNOWN = "BROADCAST_UNKNOWN"
    CONFIRMED_SUCCESS = "CONFIRMED_SUCCESS"
    CONFIRMED_FAILURE = "CONFIRMED_FAILURE"


class BudgetError(RuntimeError):
    """Raised when a budget rule rejects an operation."""


@dataclass
class BudgetDecision:
    ts: float
    agent_id: str
    operation: str
    amount_base: int
    allowed: bool
    reason: str = ""
    reservation_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BudgetState:
    """In-memory ledger. Persist via to_dict() for cross-restart auditing."""
    spent_base: int = 0
    spent_today_base: int = 0
    consumed_uncertain_base: int = 0  # resolved uncertain exposure never freed
    day: str = ""
    reservations: dict[str, int] = field(default_factory=dict)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    uncertain: dict[str, dict[str, Any]] = field(default_factory=dict)


class BudgetLedger:
    """Thread-safe, integer-only budget ledger."""

    def __init__(self, *, max_per_tx_base: int, max_cumulative_base: int,
                 max_daily_base: int | None = None,
                 approval_threshold_base: int | None = None,
                 max_ops_per_minute: int | None = None) -> None:
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0
               for v in (max_per_tx_base, max_cumulative_base)):
            raise ValueError("budget limits must be non-negative integers")
        if max_daily_base is not None and (isinstance(max_daily_base, bool)
                                           or not isinstance(max_daily_base, int) or max_daily_base < 0):
            raise ValueError("daily limit must be a non-negative integer")
        self.max_per_tx = max_per_tx_base
        self.max_cumulative = max_cumulative_base
        self.max_daily = max_daily_base
        self.approval_threshold = approval_threshold_base
        self.max_ops_per_minute = max_ops_per_minute
        self._op_counts: dict[str, list[float]] = {}
        self._state = BudgetState()
        self._lock = threading.Lock()

    @staticmethod
    def _day() -> str:
        return time.strftime("%Y-%m-%d", time.gmtime())

    def _roll_day(self) -> None:
        """F9: attribute spend to the UTC day it is committed.

        Roll the daily counter forward at the start of every mutation (and
        snapshot). A clock moving BACKWARDS never resets the counter; it keeps
        counting against the last seen day (fail safe).
        """
        day = self._day()
        if day > self._state.day:
            self._state.day = day
            self._state.spent_today_base = 0

    def _record(self, agent_id: str, operation: str, amount: int, allowed: bool,
                reason: str, reservation_id: str = "") -> BudgetDecision:
        d = BudgetDecision(time.time(), agent_id, operation, amount, allowed, reason, reservation_id)
        self._state.decisions.append(d.to_dict())
        return d

    def reserve(self, agent_id: str, operation: str, amount_base: int, *,
                approved: bool = False) -> str:
        """Atomically check limits and reserve an amount. Returns reservation id.

        Commit() or release() must follow. Raises BudgetError on any violation.
        """
        if isinstance(amount_base, bool) or not isinstance(amount_base, int) or amount_base <= 0:
            raise BudgetError("amount must be a positive integer in base units")
        with self._lock:
            self._roll_day()
            # UNCERTAIN exposure MUST count against effective risk budget;
            # moving a reservation to uncertain must never free spend capacity.
            reserved = (sum(self._state.reservations.values())
                        + sum(u["amount_base"] for u in self._state.uncertain.values()))
            if amount_base > self.max_per_tx:
                self._record(agent_id, operation, amount_base, False, "per_tx_exceeded")
                raise BudgetError("amount exceeds per-transaction limit")
            if (self._state.spent_base + self._state.consumed_uncertain_base + reserved + amount_base
                    > self.max_cumulative):
                self._record(agent_id, operation, amount_base, False, "cumulative_exceeded")
                raise BudgetError("cumulative budget exceeded")
            if self.max_daily is not None and self._state.spent_today_base + reserved + amount_base > self.max_daily:
                self._record(agent_id, operation, amount_base, False, "daily_exceeded")
                raise BudgetError("daily budget exceeded")
            if self.approval_threshold is not None and amount_base >= self.approval_threshold and not approved:
                self._record(agent_id, operation, amount_base, False, "approval_required")
                raise BudgetError("explicit approval required for high-value operation")
            # F15: uuid suffix prevents id collisions across processes when two
            # reservations are created in the same clock tick after a commit.
            rid = f"{int(time.time()*1e6)}-{uuid.uuid4().hex[:16]}"
            self._state.reservations[rid] = amount_base
            self._record(agent_id, operation, amount_base, True, "reserved", rid)
            return rid

    def commit(self, reservation_id: str) -> None:
        with self._lock:
            self._roll_day()
            amount = self._state.reservations.pop(reservation_id, None)
            if amount is None:
                raise BudgetError("unknown or already-committed reservation")
            self._state.spent_base += amount
            self._state.spent_today_base += amount

    def release(self, reservation_id: str) -> None:
        with self._lock:
            self._roll_day()
            if self._state.reservations.pop(reservation_id, None) is None:
                raise BudgetError("unknown or already-released reservation")

    def mark_uncertain(self, reservation_id: str, tool: str, reason: str,
                       lifecycle: TxLifecycle = TxLifecycle.BROADCAST_UNKNOWN) -> None:
        """Broadcast outcome unknown: keep the reservation, never release.

        Uncertain reservations remain held and are reported in snapshot() so
        reconciliation can decide; they must NOT be treated as spend or freed.
        """
        if lifecycle not in (TxLifecycle.BROADCAST_UNKNOWN, TxLifecycle.BROADCAST_CONFIRMED):
            raise BudgetError(f"invalid uncertain lifecycle: {lifecycle}")
        with self._lock:
            self._roll_day()
            amt = self._state.reservations.pop(reservation_id, None)
            if amt is None:
                raise BudgetError("unknown or already-resolved reservation")
            self._state.uncertain[reservation_id] = {
                "tool": tool, "reason": reason[:200], "ts": time.time(),
                "amount_base": amt, "lifecycle": lifecycle.value,
            }
            self._state.decisions.append(BudgetDecision(
                time.time(), "system", tool, amt, False, f"UNCERTAIN:{reason[:120]}",
                reservation_id).to_dict())

    def record_operation(self, agent: str, tool: str) -> None:
        """REAL rate-limited audit for non-spend writes.

        When max_ops_per_minute is configured, exceeding the window raises
        BudgetError (fail closed). Always emits an auditable decision.
        """
        with self._lock:
            now = time.time()
            if self.max_ops_per_minute is not None:
                window = self._op_counts.setdefault(agent, [])
                window[:] = [t for t in window if now - t < 60]
                if len(window) >= self.max_ops_per_minute:
                    self._state.decisions.append(BudgetDecision(
                        now, agent, tool, 0, False, "rate_limit_exceeded").to_dict())
                    raise BudgetError("operation rate limit exceeded")
                window.append(now)
            self._state.decisions.append(BudgetDecision(
                now, agent, tool, 0, True, "non_spend_operation").to_dict())

    def resolve_uncertain(self, reservation_id: str, *, commit: bool) -> None:
        """Explicitly resolve an uncertain reservation after reconciliation."""
        with self._lock:
            self._roll_day()
            info = self._state.uncertain.pop(reservation_id, None)
            if info is None:
                raise BudgetError("unknown uncertain reservation")
            if commit:
                self._state.spent_base += info["amount_base"]
                self._state.spent_today_base += info["amount_base"]
            else:
                # Confirmed-not-broadcast still consumed a risk slot; never
                # release capacity back to the cumulative budget (prevents
                # double-spend if reconciliation was wrong).
                self._state.consumed_uncertain_base += info["amount_base"]
            self._state.decisions.append(BudgetDecision(
                time.time(), "system", info["tool"], info["amount_base"], True,
                "resolved_commit" if commit else "resolved_release", reservation_id).to_dict())

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._roll_day()
            return {
                "spent_base": self._state.spent_base,
                "consumed_uncertain_base": self._state.consumed_uncertain_base,
                "effective_spent_base": self._state.spent_base + self._state.consumed_uncertain_base,
                "spent_today_base": self._state.spent_today_base,
                "day": self._state.day,
                "reserved_base": sum(self._state.reservations.values()),
                "uncertain_exposure_base": sum(u["amount_base"] for u in self._state.uncertain.values()),
                "uncertain": dict(self._state.uncertain),
                "limits": {"per_tx": self.max_per_tx, "cumulative": self.max_cumulative,
                           "daily": self.max_daily, "approval_threshold": self.approval_threshold,
                           "max_ops_per_minute": self.max_ops_per_minute},
                "decisions": list(self._state.decisions),
            }

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.snapshot(), indent=2), encoding="utf-8")
