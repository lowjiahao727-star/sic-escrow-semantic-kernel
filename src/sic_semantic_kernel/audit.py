"""Independent settlement audit (P3-9).

Verifies a settled SIC task using integer base units and the protocol's real
fee rule: fee = amount * feeBpsSnapshot / 10000 (floor), workerNet = amount - fee.
Produces a machine-readable dict and a human-readable Markdown report.

This module is pure: it never contacts a chain and never signs. Feed it data
read from chain (task view, balances, receipts) and it reconciles independently.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SettlementFacts:
    task_id: int
    poster: str
    worker: str
    amount_base: int
    fee_bps_snapshot: int
    status_name: str
    # balances in base units before -> after
    poster_before: int
    poster_after: int
    worker_before: int
    worker_after: int
    treasury_before: int
    treasury_after: int
    escrow_before: int
    escrow_after: int
    # optional tx hashes / receipt statuses
    tx_hashes: tuple[str, ...] = ()


@dataclass
class AuditResult:
    passed: bool
    checks: dict[str, bool]
    expected_fee: int
    expected_worker_net: int
    actual_fee: int
    actual_worker_net: int
    failures: list[str]


def _low(a: str, b: str) -> bool:
    return a.lower() == b.lower()


def audit_settlement(facts: SettlementFacts) -> AuditResult:
    """Independently reconcile a settlement. No chain access, no side effects."""
    if not (0 <= facts.fee_bps_snapshot <= 99):
        raise ValueError(f"fee bps out of protocol range (0..99): {facts.fee_bps_snapshot}")
    expected_fee = facts.amount_base * facts.fee_bps_snapshot // 10_000
    expected_worker_net = facts.amount_base - expected_fee

    actual_fee = facts.treasury_after - facts.treasury_before
    actual_worker_net = facts.worker_after - facts.worker_before
    poster_spent = facts.poster_before - facts.poster_after

    checks = {
        "task_id_valid": facts.task_id > 0,
        "parties_distinct": not _low(facts.poster, facts.worker),
        "status_accepted": facts.status_name == "Accepted",
        "fee_matches_protocol": actual_fee == expected_fee,
        "worker_net_matches": actual_worker_net == expected_worker_net,
        "poster_spent_exact": poster_spent == facts.amount_base,
        "escrow_drained": facts.escrow_before == facts.amount_base and facts.escrow_after == 0,
        # The escrowed amount was already deducted from the poster at post time,
        # so do not add escrow_before again (that would double-count). Verify:
        # payout == poster spend, and nothing remains locked.
        "value_conserved": (
            actual_worker_net + actual_fee == poster_spent
            and facts.escrow_after == 0
        ),
    }
    failures = [k for k, v in checks.items() if not v]
    return AuditResult(
        passed=not failures,
        checks=checks,
        expected_fee=expected_fee,
        expected_worker_net=expected_worker_net,
        actual_fee=actual_fee,
        actual_worker_net=actual_worker_net,
        failures=failures,
    )


def audit_to_dict(facts: SettlementFacts, result: AuditResult) -> dict[str, Any]:
    return {
        "facts": asdict(facts),
        "result": asdict(result),
    }


def audit_to_markdown(facts: SettlementFacts, result: AuditResult) -> str:
    def usd(base: int) -> str:
        return f"{base / 1_000_000:.6f}"
    lines = [
        "# Settlement audit",
        "",
        f"- Task: **{facts.task_id}** — status `{facts.status_name}`",
        f"- Poster: `{facts.poster}`",
        f"- Worker: `{facts.worker}`",
        f"- Amount: {usd(facts.amount_base)} USDC ({facts.amount_base} base units)",
        f"- Fee snapshot: {facts.fee_bps_snapshot} bps",
        "",
        "| Check | Result |",
        "| --- | --- |",
    ]
    for k, v in result.checks.items():
        lines.append(f"| {k} | {'PASS' if v else 'FAIL'} |")
    lines += [
        "",
        f"- Expected fee: {usd(result.expected_fee)} USDC; actual: {usd(result.actual_fee)} USDC",
        f"- Expected worker net: {usd(result.expected_worker_net)} USDC; actual: {usd(result.actual_worker_net)} USDC",
        f"- Overall: **{'PASS' if result.passed else 'FAIL'}**",
        "",
    ]
    if facts.tx_hashes:
        lines.append("Transaction hashes:")
        lines += [f"- `{h}`" for h in facts.tx_hashes]
    return "\n".join(lines)


def write_evidence(facts: SettlementFacts, result: AuditResult, out_dir: str | Path) -> None:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "balance-reconciliation.json").write_text(
        json.dumps(audit_to_dict(facts, result), indent=2), encoding="utf-8"
    )
    (d / "settlement-audit.md").write_text(
        audit_to_markdown(facts, result), encoding="utf-8"
    )
