"""F8 PoC: PersistentBudgetLedger journal has no integrity protection.

Each scenario creates a fresh journal, performs reserve/commit, then tampers
with the JSONL file (local write access required) and reloads.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/root/workspace/moneyfinder/sic-escrow-semantic-kernel/src")

from sic_semantic_kernel.budget import TxLifecycle  # noqa: E402
from sic_semantic_kernel.persistent_budget import PersistentBudgetLedger  # noqa: E402

BASE = Path(tempfile.mkdtemp(prefix="f8poc-"))
LIMITS = dict(max_per_tx_base=10_000_000, max_cumulative_base=10_000_000,
              max_daily_base=10_000_000)


def new(name):
    return BASE / f"{name}.jsonl"


def open_ledger(j):
    return PersistentBudgetLedger(journal_path=j, **LIMITS)


def lines(j):
    return j.read_text().splitlines()


def write(j, ls):
    j.write_text("\n".join(ls) + "\n")


def snap(j):
    s = open_ledger(j).snapshot()
    return {k: s[k] for k in ("spent_base", "spent_today_base",
                              "reserved_base", "uncertain_exposure_base",
                              "consumed_uncertain_base", "effective_spent_base")}


def show(label, j, before=None):
    s = snap(j)
    print(f"  {label}: {s}")
    return s


print("== 1. baseline: reserve 5_000_000 (100 USDC) + commit ==")
j = new("base")
b = open_ledger(j)
rid = b.reserve("a", "sic_post_task", 5_000_000)
b.commit(rid)
base = show("after commit", j)

print("== 2. delete the reserve line ==")
j2 = new("del_reserve")
b = open_ledger(j2)
rid = b.reserve("a", "sic_post_task", 5_000_000)
b.commit(rid)
ls = lines(j2)
write(j2, [l for l in ls if '"kind": "reserve"' not in l])
show("after deleting reserve line", j2)

print("== 3. modify reserve amount (100 -> 1 USDC) ==")
j3 = new("mod_reserve")
b = open_ledger(j3)
rid = b.reserve("a", "sic_post_task", 5_000_000)
b.commit(rid)
ls = lines(j3)
out = []
for l in ls:
    ev = json.loads(l)
    if ev.get("kind") == "reserve":
        ev["amount_base"] = 500_000
    out.append(json.dumps(ev, sort_keys=True))
write(j3, out)
show("after modifying reserve amount", j3)

print("== 4. modify commit amount (100 -> 1 USDC) ==")
j4 = new("mod_commit")
b = open_ledger(j4)
rid = b.reserve("a", "sic_post_task", 5_000_000)
b.commit(rid)
ls = lines(j4)
out = []
for l in ls:
    ev = json.loads(l)
    if ev.get("kind") == "commit":
        ev["amount_base"] = 500_000
    out.append(json.dumps(ev, sort_keys=True))
write(j4, out)
show("after modifying commit amount", j4)

print("== 5. delete mark_uncertain ==")
j5 = new("del_unc")
b = open_ledger(j5)
rid = b.reserve("a", "sic_post_task", 5_000_000)
b.mark_uncertain(rid, "sic_post_task", "rpc lost", lifecycle=TxLifecycle.BROADCAST_UNKNOWN)
show("with uncertain", j5)
ls = lines(j5)
write(j5, [l for l in ls if '"kind": "mark_uncertain"' not in l])
show("after deleting mark_uncertain", j5)

print("== 6. flip resolve_uncertain commit=true -> false ==")
j6 = new("flip_resolve")
b = open_ledger(j6)
rid = b.reserve("a", "sic_post_task", 5_000_000)
b.mark_uncertain(rid, "sic_post_task", "lost", lifecycle=TxLifecycle.BROADCAST_UNKNOWN)
b.resolve_uncertain(rid, commit=True)
show("with commit=true", j6)
ls = lines(j6)
out = []
for l in ls:
    ev = json.loads(l)
    if ev.get("kind") == "resolve_uncertain":
        ev["commit"] = False
    out.append(json.dumps(ev, sort_keys=True))
write(j6, out)
show("after flipping commit to false", j6)

print("== 7. insert forged commit event ==")
j7 = new("forge")
b = open_ledger(j7)
rid = b.reserve("a", "sic_post_task", 5_000_000)
ls = lines(j7)
fake = {"event_id": "forged" + "0" * 58, "ts": 1.0, "kind": "commit",
        "reservation_id": rid, "amount_base": 1}
write(j7, ls + [json.dumps(fake, sort_keys=True)])
show("after inserting forged commit (amount=500000)", j7)

print("== 8. reorder reserve/commit ==")
j8 = new("reorder")
b = open_ledger(j8)
rid = b.reserve("a", "sic_post_task", 5_000_000)
b.commit(rid)
ls = lines(j8)
write(j8, [ls[1], ls[0]])
show("after swapping commit before reserve", j8)

print("== 9. duplicate commit line ==")
j9 = new("dup")
b = open_ledger(j9)
rid = b.reserve("a", "sic_post_task", 5_000_000)
b.commit(rid)
ls = lines(j9)
dup = json.loads(ls[1]); dup["event_id"] = "dup" + "0" * 61
write(j9, ls + [json.dumps(dup, sort_keys=True)])
show("after duplicating commit", j9)

print("== 10. corrupt a middle line (torn-like, no JSON) ==")
j10 = new("corrupt")
b = open_ledger(j10)
rid = b.reserve("a", "sic_post_task", 5_000_000)
b.commit(rid)
ls = lines(j10)
write(j10, ["{not json", ls[1]])
show("after corrupting reserve line", j10)

print("== 11. append a torn final line (crash mid-write) ==")
j11 = new("torn")
b = open_ledger(j11)
rid = b.reserve("a", "sic_post_task", 5_000_000)
b.commit(rid)
with j11.open("ab") as f:
    f.write(b'{"kind":"commit","reservation_id":"x"')
show("after torn tail", j11)
