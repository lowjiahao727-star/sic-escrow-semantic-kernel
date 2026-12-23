"""Second reverse audit PoCs (F12, F13, F15).

F12: a forged legacy-format budget journal (no hash chain) used to be migrated
     and to overwrite the .head anchor. After the fix it fails closed.
F13: redaction used to be case-sensitive; uppercase hex leaked.
F15: reservation ids collided under a frozen clock (time_us-count).
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, "src")

from sic_semantic_kernel.budget import BudgetError, BudgetLedger  # noqa: E402
from sic_semantic_kernel.persistent_budget import PersistentBudgetLedger  # noqa: E402
from sic_semantic_kernel.security import redact  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="f12poc-"))
LIM = dict(max_per_tx_base=10_000_000, max_cumulative_base=100_000_000)

# F12: legit journal, then attacker writes legacy content (no chain fields).
j = TMP / "budget.jsonl"
b = PersistentBudgetLedger(journal_path=j, **LIM)
r = b.reserve("a", "sic_post_task", 5_000_000)
b.commit(r)
legacy = [
    {"event_id": "x1", "ts": 1.0, "kind": "reserve",
     "reservation_id": "r1", "amount_base": 1, "decision": {}},
    {"event_id": "x2", "ts": 1.0, "kind": "commit",
     "reservation_id": "r1", "amount_base": 1, "decision": {}},
]
j.write_text("\n".join(json.dumps(e, sort_keys=True) for e in legacy) + "\n")
try:
    PersistentBudgetLedger(journal_path=j, **LIM)
    print("F12: ACCEPTED (vulnerable)")
except BudgetError as e:
    print("F12: blocked ->", str(e)[:80])

# F13: uppercase hex form of the key.
key = "0x" + "ab" * 32
out = redact("key=0x" + "AB" * 32, secrets=(key,))
print("F13: leaked =", "ab" * 16 in out.lower(), "|", out)

# F15: frozen clock -> two live reservations, commit one, reserve again.
real = time.time
time.time = lambda: 1700000000.123456
try:
    led = BudgetLedger(max_per_tx_base=100, max_cumulative_base=1000)
    r1 = led.reserve("a", "op", 100)
    r2 = led.reserve("a", "op", 100)
    led.commit(r1)
    r3 = led.reserve("a", "op", 100)
    print("F15: collision =", r2 == r3, "| reserved =", led.snapshot()["reserved_base"])
finally:
    time.time = real
