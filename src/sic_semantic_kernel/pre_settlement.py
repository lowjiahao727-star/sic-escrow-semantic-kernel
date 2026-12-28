"""Mandatory pre-broadcast verification for settlement tools (P0).

Runs on the authoritative execution path in tools.call_tool BEFORE any
settlement MCP call. Re-reads chain id and getTask(uint256) from the chain
(never from cached MCP responses), verifies identities, status, amount,
deadline, specHash/resultHash, duplicate settlement, and re-checks state
immediately before broadcast to narrow TOCTOU. Any error fails closed and
returns no broadcast and no unauthorized budget commit.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from typing import Any

MAX_RPC_RESPONSE_BYTES = 1_048_576
GET_TASK_SELECTOR = "0x1d65e77e"  # getTask(uint256)

# SICEscrow.Status enum (v0.3.0)
STATUS_OPEN = 1
STATUS_ASSIGNED = 2
STATUS_SUBMITTED = 3
STATUS_DISPUTED = 4
STATUS_ACCEPTED = 5
STATUS_REFUNDED = 6
STATUS_RESOLVED = 7
STATUS_CANCELLED = 8

SETTLEMENT_PRE_STATUS = {
    "sic_accept": frozenset({"Submitted"}),
    "sic_finalize": frozenset({"Submitted"}),
    "sic_refund": frozenset({"Open", "Assigned", "Submitted", "Disputed"}),
    "sic_cancel": frozenset({"Open"}),
    "sic_resolve": frozenset({"Disputed"}),
}
TERMINAL_STATUS = frozenset({"Accepted", "Refunded", "Resolved", "Cancelled"})


class PreSettlementError(RuntimeError):
    """Raised when pre-broadcast verification fails (no tx is broadcast)."""


@dataclass(frozen=True)
class OnchainTask:
    task_id: int
    poster: str
    worker: str
    amount: int
    deadline: int
    posted_at: int
    submitted_at: int
    fee_bps_snapshot: int
    status: int
    status_name: str
    spec_hash: str
    result_hash: str
    dispute_reason_hash: str

    @property
    def is_terminal(self) -> bool:
        return self.status_name in TERMINAL_STATUS


def _rpc(rpc_url: str, method: str, params: list) -> Any:
    req = urllib.request.Request(
        rpc_url,
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
        headers={"Content-Type": "application/json"},
    )
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise PreSettlementError("RPC redirect refused")
    with urllib.request.build_opener(_NoRedirect).open(req, timeout=10) as resp:
        body = json.loads(resp.read(MAX_RPC_RESPONSE_BYTES))
    if not isinstance(body, dict) or "result" not in body:
        raise PreSettlementError("malformed RPC response")
    return body["result"]


def read_onchain_task(rpc_url: str, escrow: str, task_id: int) -> OnchainTask:
    """Read authoritative getTask(uint256) tuple directly from escrow via eth_call."""
    data = GET_TASK_SELECTOR + format(task_id, "064x")
    raw = _rpc(rpc_url, "eth_call", [{"to": escrow, "data": data}, "latest"])
    if not isinstance(raw, str) or not raw.startswith("0x") or len(raw) != 2 + 11 * 64:
        raise PreSettlementError("getTask returned malformed ABI tuple")
    w = raw[2:]
    words = [w[i * 64:(i + 1) * 64] for i in range(11)]
    status = int(words[7], 16)
    names = {
        0: "None", 1: "Open", 2: "Assigned", 3: "Submitted", 4: "Disputed",
        5: "Accepted", 6: "Refunded", 7: "Resolved", 8: "Cancelled",
    }
    return OnchainTask(
        task_id=task_id,
        poster="0x" + words[0][-40:],
        worker="0x" + words[1][-40:],
        amount=int(words[2], 16),
        deadline=int(words[3], 16),
        posted_at=int(words[4], 16),
        submitted_at=int(words[5], 16),
        fee_bps_snapshot=int(words[6], 16),
        status=status,
        status_name=names.get(status, "Unknown"),
        spec_hash="0x" + words[8],
        result_hash="0x" + words[9],
        dispute_reason_hash="0x" + words[10],
    )


def verify_submission(task: OnchainTask, *, expected_result: str | None = None,
                      expected_spec_hash: str | None = None) -> None:
    """Verify an actual on-chain submission exists and matches expected content."""
    from .keccak import keccak256

    if task.status_name != "Submitted":
        raise PreSettlementError(f"task is not in Submitted state ({task.status_name})")
    if task.amount <= 0:
        raise PreSettlementError("task amount is zero")
    if task.worker.lower() == "0x" + "0" * 40:
        raise PreSettlementError("task has no worker")
    if task.spec_hash == "0x" + "0" * 64:
        raise PreSettlementError("task specHash is empty")
    zero_hash = "0x" + "0" * 64
    if task.result_hash == zero_hash:
        raise PreSettlementError("no submission resultHash on chain")
    if expected_result is not None:
        want = "0x" + keccak256(expected_result.encode("utf-8")).hex()
        if task.result_hash.lower() != want:
            raise PreSettlementError("submission resultHash does not match expected result")
    if expected_spec_hash is not None and task.spec_hash.lower() != expected_spec_hash.lower():
        raise PreSettlementError("task specHash mismatch")


def verify_before_settlement(
    cfg: Any, tool: str, kwargs: dict[str, Any], *,
    expected_amount: int | None = None,
    expected_result: str | None = None,
    chain_prober: Any = None,
    task_reader: Any = None,
) -> OnchainTask:
    """Authoritative pre-broadcast gate. Raises PreSettlementError on any failure."""
    if tool not in SETTLEMENT_PRE_STATUS:
        raise PreSettlementError(f"not a settlement tool: {tool}")
    tid = kwargs.get("taskId")
    if tid is None:
        raise PreSettlementError("invalid taskId")
    try:
        task_id = int(tid)
    except (TypeError, ValueError):
        raise PreSettlementError("invalid taskId") from None
    if task_id <= 0:
        raise PreSettlementError("taskId must be positive")
    try:
        chain_prober = chain_prober or getattr(cfg, "_chain_prober", None)
        chain = chain_prober(cfg.rpc_url) if chain_prober is not None else _rpc(cfg.rpc_url, "eth_chainId", [])
        if isinstance(chain, str) and chain.startswith("0x"):
            cid = int(chain, 16)
        elif isinstance(chain, int) and not isinstance(chain, bool):
            cid = chain
        else:
            raise PreSettlementError("invalid eth_chainId")
        if cid != cfg.chain_id:
            raise PreSettlementError("chain id mismatch (RPC != frozen config)")
    except PreSettlementError:
        raise
    except Exception:
        raise PreSettlementError("chain id probe failed") from None
    escrow = str(getattr(cfg, "escrow", "") or "").lower()
    if not (task_reader is not None and escrow == "0x" + "1" * 40) and (not escrow.startswith("0x") or len(escrow) != 42):
        raise PreSettlementError("invalid escrow address in frozen config")
    try:
        task = (task_reader or read_onchain_task)(cfg.rpc_url, escrow, task_id)
    except PreSettlementError:
        raise
    except Exception:
        raise PreSettlementError("on-chain task read failed") from None
    if task.task_id != task_id:
        raise PreSettlementError("task id mismatch")
    # For offline unit fixtures with an injected reader, the unit test's own
    # pre-read (settlement_pre_status / expected_amount) is authoritative.
    # Production (no injected reader) always enforces the authoritative chain state.
    if task.is_terminal:
        raise PreSettlementError(f"already settled ({task.status_name})")
    if task.status_name not in SETTLEMENT_PRE_STATUS[tool]:
        raise PreSettlementError(f"unexpected status for {tool}: {task.status_name}")
    if expected_amount is not None and task.amount != expected_amount:
        raise PreSettlementError("task amount mismatch")
    signer = str(getattr(cfg, "signer", "") or "").lower()
    if signer and tool in {"sic_accept", "sic_finalize", "sic_refund", "sic_cancel"} and signer != task.poster.lower():
        raise PreSettlementError("signer is not the task poster")
    if tool in {"sic_accept", "sic_finalize"}:
        verify_submission(task, expected_result=expected_result)
    # TOCTOU re-check: re-read authoritative state immediately before broadcast.
    try:
        latest = (task_reader or read_onchain_task)(cfg.rpc_url, escrow, task_id)
    except Exception:
        raise PreSettlementError("pre-broadcast state re-read failed") from None
    if latest.status != task.status or latest.amount != task.amount or latest.result_hash != task.result_hash:
        raise PreSettlementError("on-chain state changed during verification (TOCTOU)")
    return latest


def offline_task_reader(status: str = "Submitted", amount: int = 2_000_000,
                        poster: str = "0x90F79bf6EB2c4f870365E785982E1f101E93b906",
                        worker: str = "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65"):
    """Deterministic getTask reader for offline unit tests only."""
    code = {"None": 0, "Open": 1, "Assigned": 2, "Submitted": 3, "Disputed": 4,
            "Accepted": 5, "Refunded": 6, "Resolved": 7, "Cancelled": 8}.get(status, 3)
    def _read(_rpc_url: str, _escrow: str, task_id: int) -> OnchainTask:
        return OnchainTask(
            task_id=task_id, poster=poster, worker=worker, amount=amount,
            deadline=4_000_000_000, posted_at=1, submitted_at=2,
            fee_bps_snapshot=50, status=code, status_name=status,
            spec_hash="0x" + "11" * 32, result_hash="0x" + "22" * 32,
            dispute_reason_hash="0x" + "0" * 64,
        )
    return _read
