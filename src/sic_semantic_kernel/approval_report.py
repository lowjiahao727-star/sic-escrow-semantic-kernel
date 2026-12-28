"""Human-in-the-loop approval display report (P1, module 9).

Produces a machine-readable, secret-free summary of exactly what a token
authorizes: operation, amount, recipient/worker, task ID, network/chain ID,
contract address, budget impact and risk flags. The report binds the same
tool+params digest as ApprovalManager, so what the human sees is what executes.
"""

from __future__ import annotations

import json
from typing import Any

from .approval import _digest
from .tools import usdc_to_base

RISK_FLAGS = {
    "sic_post_task": ["locks USDC", "irreversible after worker claim"],
    "sic_accept": ["settles escrowed USDC to worker", "terminal state"],
    "sic_finalize": ["settles escrowed USDC after review window", "terminal state"],
    "sic_refund": ["returns escrowed USDC to poster", "terminal state"],
    "sic_cancel": ["cancels open task", "terminal state"],
    "sic_resolve": ["arbiter dispute resolution", "terminal state"],
    "sic_assign_worker": ["binds worker to task"],
    "sic_dispute": ["opens dispute window"],
}


def build_approval_report(tool: str, params: dict[str, Any], *,
                          chain_id: int, escrow: str, usdc: str,
                          network: str = "unknown",
                          budget_snapshot: dict[str, Any] | None = None,
                          approver: str = "",
                          decision: str = "pending") -> dict[str, Any]:
    """Return a human-readable + machine-readable approval display object."""
    amount_base = None
    if "amountUsdc" in params and params["amountUsdc"] is not None:
        amount_base = usdc_to_base(str(params["amountUsdc"]))
    elif "amount" in params and params["amount"] is not None and str(params["amount"]).isdigit():
        amount_base = int(params["amount"])
    budget_impact = {"delta_base": -amount_base if amount_base else 0,
                     "delta_usdc": f"{-amount_base / 1e6:.6f}" if amount_base else "0.000000"}
    flags = list(RISK_FLAGS.get(tool, ["read-only" if tool.startswith("sic_") and "read" in tool or tool in
                                      {"sic_config", "sic_quote", "sic_list_tasks", "sic_preview_resolve"}
                                      else "state-changing SIC operation"]))
    if chain_id == 8453:
        flags.append("BASE MAINNET: real funds")
    return {
        "approval_digest": _digest(tool, params),
        "tool": tool,
        "params": {k: v for k, v in params.items() if k != "approval_token"},
        "task_id": params.get("taskId"),
        "amount_base": amount_base,
        "amount_usdc": f"{amount_base / 1e6:.6f}" if amount_base else None,
        "recipient": params.get("worker") or params.get("to"),
        "network": network,
        "chain_id": chain_id,
        "escrow_address": escrow,
        "usdc_address": usdc,
        "budget_impact": budget_impact,
        "budget_snapshot": budget_snapshot or {},
        "risk_flags": flags,
        "approver": approver,
        "decision": decision,
        "formatted": (
            f"Operation: {tool}\n"
            f"Task ID: {params.get('taskId', 'n/a')}\n"
            f"Amount: {budget_impact['delta_usdc']} USDC\n"
            f"Recipient: {params.get('worker') or params.get('to') or 'n/a'}\n"
            f"Network: {network} (chain {chain_id})\n"
            f"Escrow: {escrow}\n"
            f"Budget impact: {budget_impact['delta_usdc']} USDC\n"
            f"Risks: {', '.join(flags)}"
        ),
    }


def report_to_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
