"""F9 PoC: daily budget across UTC midnight and process restart."""
from __future__ import annotations

import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, "/root/workspace/moneyfinder/sic-escrow-semantic-kernel/src")

from sic_semantic_kernel.budget import BudgetError, TxLifecycle  # noqa: E402
from sic_semantic_kernel.persistent_budget import PersistentBudgetLedger  # noqa: E402

real_time, real_gmtime = time.time, time.gmtime
clock = {"t": 0.0}
time.time = lambda: clock["t"]  # type: ignore[assignment]
time.gmtime = lambda secs=None: real_gmtime(clock["t"] if secs is None else secs)  # type: ignore[assignment]


def at(y, mo, d, h, mi, s):
    clock["t"] = datetime(y, mo, d, h, mi, s, tzinfo=timezone.utc).timestamp()


BASE = Path(tempfile.mkdtemp(prefix="f9poc-"))
LIM = dict(max_per_tx_base=5_000_000, max_cumulative_base=100_000_000, max_daily_base=5_000_000)


def open_ledger(name):
    return PersistentBudgetLedger(journal_path=BASE / name, **LIM)


def snap(b):
    s = b.snapshot()
    return {k: s[k] for k in ("day", "spent_base", "spent_today_base", "reserved_base")}


print("== A. reserve before midnight, commit after midnight ==")
at(2026, 1, 1, 23, 59, 50)
b = open_ledger("a.jsonl")
rid = b.reserve("a", "sic_post_task", 5_000_000)
print("  D1 23:59:50 reserve:", snap(b))
at(2026, 1, 2, 0, 0, 10)
b.commit(rid)
print("  D2 00:00:10 commit:", snap(b))
try:
    rid2 = b.reserve("a", "sic_post_task", 1_000_000)
    print("  D2 00:00:10 reserve 1 USDC: ALLOWED", snap(b))
except BudgetError as e:
    print("  reserve rejected:", e)

print("== B. restart wipes spent_today (same day) ==")
at(2026, 1, 2, 1, 0, 0)
b2 = open_ledger("b.jsonl")
r = b2.reserve("a", "sic_post_task", 5_000_000)
b2.commit(r)
print("  before restart:", snap(b2))
b3 = open_ledger("b.jsonl")
print("  after restart :", snap(b3))
try:
    r2 = b3.reserve("a", "sic_post_task", 1_000_000)
    print("  reserve 1 USDC after restart: ALLOWED", snap(b3))
except BudgetError as e:
    print("  reserve rejected:", e)

print("== C. mark_uncertain before midnight, resolve(commit) after ==")
at(2026, 1, 3, 23, 59, 40)
b4 = open_ledger("c.jsonl")
r = b4.reserve("a", "sic_post_task", 5_000_000)
at(2026, 1, 4, 0, 0, 5)
b4.mark_uncertain(r, "sic_post_task", "lost", lifecycle=TxLifecycle.BROADCAST_UNKNOWN)
b4.resolve_uncertain(r, commit=True)
print("  after resolve(commit) on D2:", snap(b4))
try:
    b4.reserve("a", "sic_post_task", 1_000_000)
    print("  reserve 1 USDC: ALLOWED", snap(b4))
except BudgetError as e:
    print("  reserve rejected:", e)

print("== D. clock moved backwards (D2 -> D1) ==")
at(2026, 1, 5, 10, 0, 0)
b5 = open_ledger("d.jsonl")
r = b5.reserve("a", "sic_post_task", 5_000_000)
b5.commit(r)
print("  D=2026-01-05 spend:", snap(b5))
at(2026, 1, 4, 10, 0, 0)  # clock goes backwards
try:
    b5.reserve("a", "sic_post_task", 5_000_000)
    print("  clock back to 2026-01-04: reserve ALLOWED", snap(b5))
except BudgetError as e:
    print("  reserve rejected:", e)

print("== E. multiple reservations across midnight ==")
at(2026, 1, 6, 23, 59, 0)
b6 = open_ledger("e.jsonl")
r1 = b6.reserve("a", "sic_post_task", 3_000_000)
r2 = b6.reserve("a", "sic_post_task", 2_000_000)
at(2026, 1, 7, 0, 0, 30)
b6.commit(r1)
b6.commit(r2)
print("  after both commits on D2:", snap(b6))
try:
    b6.reserve("a", "sic_post_task", 5_000_000)
    print("  reserve 5 USDC: ALLOWED", snap(b6))
except BudgetError as e:
    print("  reserve rejected:", e)
