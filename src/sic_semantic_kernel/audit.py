"""Independent settlement audit (P3-9).

Verifies a settled SIC task using integer base units and the protocol's real
fee rule: fee = amount * feeBpsSnapshot / 10000 (floor), workerNet = amount - fee.
Produces a machine-readable dict and a human-readable Markdown report.

This module is pure: it never contacts a chain and never signs. Feed it data
read from chain (task view, balances, receipts) and it reconciles independently.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

_TX_HASH_RE = re.compile(r"^0x[0-9a-fA-F]{64}\Z")


@dataclass(frozen=True)
class SettlementFacts:
    task_id: int
    poster: str
    worker: str
    amount_base: int
    # None => fee snapshot was NOT obtained from chain; audit MUST fail.
    fee_bps_snapshot: int | None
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
    # tx hashes (post/claim/submit/accept) and their receipt statuses
    tx_hashes: tuple[str, ...] = ()
    receipt_statuses: tuple[bool, ...] = ()
    expected_steps: int = 4  # post -> claim -> submit -> accept
    treasury: str = ""  # optional; validated when supplied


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


_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}\Z")


def _valid_addr(value: str) -> bool:
    return isinstance(value, str) and bool(_ADDR_RE.match(value))


def audit_settlement(facts: SettlementFacts) -> AuditResult:
    """Independently reconcile a settlement. No chain access, no side effects.

    Fails closed if the fee snapshot is missing, if any amount is a float, if
    a tx hash is malformed, or if receipt count/status does not match the
    expected lifecycle steps.
    """
    # Missing on-chain fee snapshot must fail (no silent default of 50 bps).
    if facts.fee_bps_snapshot is None:
        raise ValueError("fee_bps_snapshot is missing; cannot audit without on-chain value")
    fee_bps = facts.fee_bps_snapshot
    if not isinstance(fee_bps, int) or isinstance(fee_bps, bool):
        raise TypeError("fee_bps_snapshot must be an integer")
    if not (0 <= fee_bps <= 99):
        raise ValueError(f"fee bps out of protocol range (0..99): {fee_bps}")
    # expected_steps must be a positive integer, not a bool.
    if not isinstance(facts.expected_steps, int) or isinstance(facts.expected_steps, bool):
        raise TypeError("expected_steps must be an integer")
    if facts.expected_steps <= 0:
        raise ValueError("expected_steps must be positive")
    # task_id must be a positive int, not a bool.
    if not isinstance(facts.task_id, int) or isinstance(facts.task_id, bool):
        raise TypeError("task_id must be an integer, not bool")
    # Each receipt status must be a real bool (not 0/1 or "true").
    for i, rs in enumerate(facts.receipt_statuses):
        if not isinstance(rs, bool):
            raise TypeError(f"receipt_statuses[{i}] must be bool, got {type(rs).__name__}")
    # All chain amounts must be non-negative integers (no floating-point money).
    for name in ("amount_base", "poster_before", "poster_after", "worker_before",
                 "worker_after", "treasury_before", "treasury_after",
                 "escrow_before", "escrow_after"):
        v = getattr(facts, name)
        if not isinstance(v, int) or isinstance(v, bool):
            raise TypeError(f"{name} must be an integer base-unit amount, got {type(v).__name__}")
        if v < 0:
            raise ValueError(f"{name} must not be negative")
    expected_fee = facts.amount_base * fee_bps // 10_000
    expected_worker_net = facts.amount_base - expected_fee

    actual_fee = facts.treasury_after - facts.treasury_before
    actual_worker_net = facts.worker_after - facts.worker_before
    poster_spent = facts.poster_before - facts.poster_after

    checks = {
        "task_id_valid": facts.task_id > 0,
        "addresses_valid": (
            _valid_addr(facts.poster) and _valid_addr(facts.worker)
            and (not facts.treasury or _valid_addr(facts.treasury))
        ),
        "parties_distinct": (
            not _low(facts.poster, facts.worker)
            and (not facts.treasury or not _low(facts.treasury, facts.poster))
            and (not facts.treasury or not _low(facts.treasury, facts.worker))
        ),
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
        "tx_hash_count_exact": len(facts.tx_hashes) == facts.expected_steps,
        "tx_hashes_well_formed": all(_TX_HASH_RE.match(h) for h in facts.tx_hashes),
        "tx_hashes_unique": len({h.lower() for h in facts.tx_hashes}) == len(facts.tx_hashes),
        "receipt_count_exact": len(facts.receipt_statuses) == facts.expected_steps,
        "all_receipts_success": bool(facts.receipt_statuses) and all(facts.receipt_statuses),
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
