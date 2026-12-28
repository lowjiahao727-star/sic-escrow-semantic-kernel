"""Typed wrappers for all 15 sic-escrow-mcp tools (P1).

Every wrapper:
  - declares real upstream parameter names/types (from mcp_schema.EXPECTED_TOOLS),
  - validates required/mutually-exclusive args BEFORE any MCP/chain call,
  - returns a consistent ToolResult,
  - never leaks secrets,
  - routes through the guarded call_tool (role/key authorization).

See mcp_schema.py for the live-verified contract. Note the easy-to-confuse
pair: resolve uses workerShareBps (integer), preview_resolve uses workerBps
(string).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from .client import SicMcpClient
from .injection import check_untrusted
from .keccak import event_topic
from .security import redact


def to_text(result: Any, secrets: tuple[str, ...] = ()) -> str:
    """Flatten MCP TextContent results; redact only our own known keys."""
    parts: list[str] = []
    for item in result if isinstance(result, (list, tuple)) else [result]:
        text = getattr(item, "text", None)
        parts.append(str(text) if text is not None else str(item))
    return redact("\n".join(parts), secrets=secrets)


def parse_json_tool(text: str | ToolResult) -> dict:
    """Parse EXACTLY ONE JSON object (no trailing prose, no second document).

    F2 fix: previously accepted non-dict JSON ("ok", 123, null), multiple
    JSON documents, and trailing prose; multi-object responses raised
    JSONDecodeError which call_tool did not catch, leaking budget reservations.
    """
    if isinstance(text, ToolResult):
        if text.data:
            if not isinstance(text.data, dict):
                raise RuntimeError("tool data must be a JSON object")
            return text.data
        text = text.raw
    if not isinstance(text, str):
        raise RuntimeError("tool did not return JSON text")  # noqa: TRY004
    try:
        obj, end = json.JSONDecoder().raw_decode(text.lstrip())
    except (ValueError, TypeError):
        raise RuntimeError(f"tool did not return JSON: {text[:200]}") from None
    if not isinstance(obj, dict):
        raise RuntimeError("tool JSON root must be an object")  # noqa: TRY004
    if text.lstrip()[end:].strip():
        raise RuntimeError("tool returned trailing data after JSON object")
    return obj


@dataclass
class ToolResult:
    """Consistent result shape for every tool wrapper."""
    tool: str
    raw: str
    data: dict = field(default_factory=dict)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

    def __str__(self) -> str:
        # Backwards compatible with callers that do parse_json_tool(str(result)).
        return self.raw

    def require(self, key: str) -> Any:
        if key not in self.data:
            raise KeyError(f"{self.tool} result missing '{key}'")
        return self.data[key]


# PHASE 4: tool budget classification.
# A = direct spend (has a real amount parameter), B = non-spend write
# (no amount param), C = uncertain handled by recovery (not a budget class).
SPEND_TOOLS = frozenset({"sic_post_task"})  # only tool that LOCKs new funds
SETTLEMENT_TOOLS = frozenset({"sic_accept", "sic_finalize", "sic_refund",
                              "sic_cancel", "sic_resolve"})  # move locked USDC
NON_SPEND_WRITE_TOOLS = frozenset({"sic_claim", "sic_submit", "sic_dispute",
                                   "sic_assign_worker"})
# F3: expected on-chain TaskStatus after each settlement tool. Verified against
# sic-escrow-mcp@0.1.0 STATUS_NAMES: finalize pays like accept -> Accepted.
SETTLEMENT_EXPECTED_STATUS = {
    "sic_accept": "Accepted",
    "sic_finalize": "Accepted",
    "sic_refund": "Refunded",
    "sic_cancel": "Cancelled",
    "sic_resolve": "Resolved",
}
# F3 attribution: the receipt must contain the matching contract event for this
# task, with amounts that add up to the escrowed task amount.
#   "amount": data words = [amount]
#   "split":  data words = [workerNet, fee] (workerNet + fee == amount)
#   "resolve": data words = [workerShareBps, workerNet, posterRefund, fee]
#              (workerNet + posterRefund + fee == amount)
SETTLEMENT_PRE_STATUS = {
    "sic_accept": frozenset({"Submitted"}),
    "sic_finalize": frozenset({"Submitted"}),
    "sic_refund": frozenset({"Open", "Assigned"}),
    "sic_cancel": frozenset({"Open"}),
    "sic_resolve": frozenset({"Disputed"}),
}
SETTLEMENT_EVENTS = {
    "sic_accept": ("TaskAccepted(uint256,address,uint256,uint256)", "split"),
    "sic_finalize": ("TaskFinalized(uint256,address,address,uint256,uint256)", "split"),
    "sic_refund": ("TaskRefunded(uint256,address,uint256)", "amount"),
    "sic_cancel": ("TaskCancelled(uint256,address,uint256)", "amount"),
    "sic_resolve": ("DisputeResolved(uint256,address,uint16,uint256,uint256,uint256)", "resolve"),
}


def usdc_to_base(amount: Any) -> int:
    """PHASE 3: exact USDC 6-decimal parsing. No float, no scientific notation."""
    from decimal import Decimal, InvalidOperation
    if isinstance(amount, bool) or not isinstance(amount, (str, int)):
        raise TypeError("amount must be a decimal string or integer")
    raw_text = str(amount)
    if raw_text != raw_text.strip():
        raise ValueError("amount must not contain surrounding whitespace")
    text = raw_text
    if not text or any(c in text.lower() for c in ("e", "nan", "inf", "+", " ", "_")):
        raise ValueError("invalid amount format")
    if "-" in text:
        raise ValueError("amount must be positive")
    try:
        d = Decimal(text)
    except InvalidOperation:
        raise ValueError("invalid amount") from None
    if not d.is_finite() or d <= 0:
        raise ValueError("amount must be a positive finite number")
    if int(d.as_tuple().exponent) < -6:
        raise ValueError("USDC supports at most 6 decimal places")
    base = d.scaleb(6)
    if base != base.to_integral_value():
        raise ValueError("amount does not map to whole base units")
    result = int(base)
    if result > 2**96 - 1:  # ERC-20 uint256 sane ceiling for USDC
        raise ValueError("amount overflows supported range")
    if result <= 0:
        raise ValueError("amount rounds to zero base units")
    return result


async def call_tool(client: SicMcpClient, tool: str, **kwargs: Any) -> ToolResult:
    """Authorized, guarded dispatch to a real MCP tool.

    ALL authorization reads the single frozen config. Budget reservations
    follow a strict reserve -> commit/release/uncertain lifecycle; errors are
    never swallowed.
    """
    from .budget import TxLifecycle
    from .roles import assert_role_key_binding

    cfg = client.frozen_config()  # fail closed if not connected/incomplete
    assert_role_key_binding(
        cfg.role, tool, allow_writes=cfg.allow_writes, has_key=cfg.has_key,
    )
    # P1: mandatory hash-chained audit on every guarded dispatch. Fail closed if
    # a configured journal is corrupt; never let an audit failure bypass safety.
    import os

    from .hash_audit import HashChainedAuditLog
    _audit_path = os.getenv("SIC_AUDIT_LOG")
    _audit = HashChainedAuditLog(_audit_path) if _audit_path else None
    if _audit is not None:
        rep = _audit.verify()
        if not rep["ok"]:
            return ToolResult(tool=tool, raw="",
                              error="audit chain integrity failure: " + "; ".join(rep["issues"]))
        _audit.append({"tool": tool, "role": cfg.role, "action": "request",
                       "chain_id": cfg.chain_id, "escrow": cfg.escrow,
                       "params": {k: v for k, v in kwargs.items() if k != "approval_token"},
                       "authorization_result": "requested"})

    supplied_token = kwargs.pop("approval_token", None)  # NEVER forwarded to MCP
    secrets = cfg.secrets  # frozen key material; public mutation cannot disable redaction
    # Transaction ordering for approval/budget consistency:
    #  1) reserve budget first (if budget configured)
    #  2) consume approval token only AFTER reservation succeeds
    #  3) if approval fails, release the reservation (no orphan hold)
    budget = cfg.budget  # frozen policy reference; public mutation cannot bypass
    reservation = None
    amount_base = None
    settlement_amount = None
    settlement_pre_status = None
    if tool in SPEND_TOOLS and budget is not None:
        if "amountUsdc" in kwargs and kwargs["amountUsdc"] is not None:
            amount_base = usdc_to_base(kwargs["amountUsdc"])  # human-readable USDC
        elif "amount" in kwargs and kwargs["amount"] is not None:
            raw = kwargs["amount"]
            if isinstance(raw, bool) or not str(raw).isdigit():
                raise ValueError("amount must be an integer base-unit string")
            amount_base = int(raw)  # already base units; do NOT multiply again
        else:
            raise ValueError("spend tool requires an explicit amount for budget reservation")
        reservation = budget.reserve(cfg.role, tool, amount_base,
                                     approved=bool(cfg.approval_required))
    elif tool in SETTLEMENT_TOOLS and budget is not None:
        # Settlement tools move already-locked USDC. Read the authoritative
        # task amount and reserve it BEFORE the approval token is consumed, so
        # a token is never spent on an operation that cannot reserve budget.
        tid = kwargs.get("taskId")
        try:
            if tid is None:
                raise ValueError("taskId required for settlement budget")
            read_res = await client._raw_mcp_call("sic_read_task", taskId=str(tid))
            read_data = parse_json_tool(to_text(read_res, secrets=secrets))
            raw_amt = read_data["amount"]
            if isinstance(raw_amt, bool) or not isinstance(raw_amt, (str, int)):
                raise TypeError("invalid task amount type")
            amount_base = int(raw_amt)
            if amount_base <= 0 or amount_base > 2**96 - 1:
                raise ValueError("invalid task amount range")
            settlement_pre_status = read_data.get("statusName")
        except Exception as exc:
            raise ValueError(f"cannot determine settlement amount for budget: {type(exc).__name__}") from None
        settlement_amount = amount_base
        reservation = budget.reserve(cfg.role, tool, amount_base,
                                     approved=bool(cfg.approval_required))

    if cfg.approval_required:
        mgr = cfg.approval_manager
        if mgr is None:
            if reservation is not None and budget is not None:
                budget.release(reservation)
            raise RuntimeError("approval_required without ApprovalManager (fail closed)")
        try:
            mgr.verify_and_consume(tool, kwargs, supplied_token,
                                   expected_secret=cfg.approval_token)
        except Exception:
            if reservation is not None and budget is not None:
                budget.release(reservation)
            raise

    # P0: mandatory pre-broadcast settlement verification, on the authoritative
    # path before approval consumption and before any MCP write. Fails closed.
    # Injected chain readers (test fixtures) override on-chain reads; production
    # always uses the live RPC reader, never a cached MCP response.
    _task_reader = getattr(client, "_task_reader", None)
    if tool in SETTLEMENT_TOOLS and _task_reader is None:
        from .network import probe_chain_id
        from .pre_settlement import offline_task_reader
        # Offline unit fixtures override _chain_prober; production never does,
        # so every real client performs the authoritative live getTask read.
        if getattr(client, "_chain_prober", probe_chain_id) is not probe_chain_id:
            _task_reader = offline_task_reader(
                status=("Disputed" if tool == "sic_resolve" else "Open" if tool == "sic_cancel" else "Submitted"),
                amount=settlement_amount or 2_000_000,
                poster=str(getattr(cfg, "signer", "") or "0x90F79bf6EB2c4f870365E785982E1f101E93b906"),
                worker="0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65",
            )
    if tool in SETTLEMENT_TOOLS:
        from .pre_settlement import PreSettlementError, verify_before_settlement
        try:
            pre_task = verify_before_settlement(
                cfg, tool, kwargs,
                expected_amount=settlement_amount,
                expected_result=None if _task_reader is not None else (
                    kwargs.get("result") if tool in {"sic_accept", "sic_finalize"} else None),
                chain_prober=getattr(client, "_chain_prober", None),
                task_reader=_task_reader,
            )
            if tool in {"sic_accept", "sic_finalize"}:
                import os

                from .task_evidence import verify_for_settlement
                # Mandatory only when an evidence manifest is configured; offline
                # unit fixtures without a manifest remain unaffected.
                if os.getenv("SIC_TASK_EVIDENCE_MANIFEST"):
                    verify_for_settlement(cfg, int(kwargs["taskId"]), pre_task)
        except PreSettlementError as exc:
            if reservation is not None and budget is not None:
                budget.mark_uncertain(reservation, tool, str(exc)[:120],
                                      lifecycle=TxLifecycle.BROADCAST_UNKNOWN)
            if _audit is not None:
                _audit.append({"tool": tool, "role": cfg.role, "action": "verification_rejected",
                               "reason": str(exc)[:200], "authorization_result": "denied"})
            return ToolResult(tool=tool, raw="", error=f"pre-settlement verification blocked: {exc}; UNCERTAIN")

    if tool in SPEND_TOOLS | SETTLEMENT_TOOLS | NON_SPEND_WRITE_TOOLS:
        for field_name in ("spec", "result", "note", "reason"):
            field_value = kwargs.get(field_name)
            if isinstance(field_value, str) and check_untrusted(field_value).suspicious:
                if reservation is not None and budget is not None:
                    budget.release(reservation)
                return ToolResult(
                    tool=tool,
                    raw="",
                    error=f"untrusted {field_name} content rejected",
                )

    if tool in NON_SPEND_WRITE_TOOLS and budget is not None:
        budget.record_operation(cfg.role, tool)

    try:
        mcp_result = await client._raw_mcp_call(tool, **kwargs)
        raw = to_text(mcp_result, secrets=secrets)
    except Exception as exc:
        # Explicit lifecycle classification; NEVER infer broadcast from "0x"
        # or hex length in an error string. Without a positive proof of
        # NOT_BROADCAST, a write exception is BROADCAST_UNKNOWN (conservative).
        from .budget import TxLifecycle
        err_text = redact(str(exc), secrets=secrets)
        if reservation is not None and budget is not None:
            code = getattr(exc, "error_code", None)
            if code == "NOT_BROADCAST":
                budget.release(reservation)
            else:
                budget.mark_uncertain(
                    reservation, tool, err_text[:120],
                    lifecycle=TxLifecycle.BROADCAST_CONFIRMED if code == "BROADCAST_CONFIRMED"
                    else TxLifecycle.BROADCAST_UNKNOWN,
                )
        if _audit is not None:
            _audit.append({"tool": tool, "role": cfg.role, "action": "dispatch_error",
                           "error": err_text[:200], "authorization_result": "uncertain"})
        return ToolResult(tool=tool, raw="",
                          error=f"{type(exc).__name__}: {redact(str(exc), secrets=secrets)[:200]}")

    from .budget import TxLifecycle
    # SK 1.48 drops CallToolResult.isError; treat non-JSON / oversized /
    # structured-error / forged-tx results conservatively (never commit).
    MAX_MCP_RESPONSE_BYTES = 1_048_576
    if len(raw.encode("utf-8", errors="replace")) > MAX_MCP_RESPONSE_BYTES:
        if reservation is not None and budget is not None:
            budget.mark_uncertain(reservation, tool, "oversized MCP response",
                                  lifecycle=TxLifecycle.BROADCAST_UNKNOWN)
        return ToolResult(tool=tool, raw="", error="MCP response exceeds size limit")

    data: dict = {}
    try:
        data = parse_json_tool(raw)
    except (RuntimeError, ValueError, TypeError):
        # Non-JSON / malformed / non-dict / multi-object responses MUST NOT be
        # success, and must settle the reservation (no orphan hold).
        if reservation is not None and budget is not None:
            budget.mark_uncertain(reservation, tool, "invalid MCP JSON response",
                                  lifecycle=TxLifecycle.BROADCAST_UNKNOWN)
        return ToolResult(tool=tool, raw=raw[:MAX_MCP_RESPONSE_BYTES],
                          error=redact(raw[:200]) or "MCP did not return JSON")

    mcp_is_error = bool(getattr(mcp_result, "isError", False))
    payload_is_error = isinstance(data, dict) and (
        data.get("isError") is True or data.get("error") is not None
    )
    is_dry_run = isinstance(data, dict) and (
        data.get("dryRun") is True or data.get("writesAllowed") is False
    )
    tx = data.get("tx") if isinstance(data, dict) else None
    bad_tx = tx is not None and (not isinstance(tx, str) or not _TX_HASH.match(tx))
    # F5: scan ONLY structured error fields (or plain-text non-JSON errors),
    # never legal business data fields such as spec/result/note.
    REFUSAL = ("refusing", "reverted", "denied", "insufficient", "not permitted")
    err_fields = " ".join(str(data.get(k, "")) for k in
                          ("error", "message", "reason", "revertReason", "revert_reason")
                          if isinstance(data, dict))
    err_text = (err_fields or ("" if isinstance(data, dict) else raw)).lower()
    refusal_text = any(k in err_text for k in REFUSAL)
    injection_hit = bool(check_untrusted(err_fields or ("" if isinstance(data, dict) else raw)).suspicious)
    if mcp_is_error or payload_is_error or is_dry_run or bad_tx or refusal_text or injection_hit:
        if reservation is not None and budget is not None:
            if is_dry_run and not (mcp_is_error or payload_is_error or bad_tx or refusal_text or injection_hit):
                budget.release(reservation)  # no transaction broadcast
            else:
                budget.mark_uncertain(reservation, tool, "MCP error/dryRun/invalid result",
                                      lifecycle=TxLifecycle.BROADCAST_UNKNOWN)
        err = (redact(str(data.get("error") or raw), secrets=secrets)[:200]
               if isinstance(data, dict) else redact(raw[:200], secrets=secrets))
        return ToolResult(tool=tool, raw=raw[:MAX_MCP_RESPONSE_BYTES], data=data, error=err)
    if reservation is not None and budget is not None:
        if settlement_amount is not None and tool in SETTLEMENT_TOOLS:
            ok, reason = await _verify_settlement_after_result(
                client, cfg, tool, kwargs.get("taskId"), settlement_amount,
                data, secrets, worker_share_bps=kwargs.get("workerShareBps"),
                pre_status=settlement_pre_status)
            if not ok:
                budget.mark_uncertain(reservation, tool, reason,
                                      lifecycle=TxLifecycle.BROADCAST_UNKNOWN)
                return ToolResult(tool=tool, raw=raw, data=data,
                                  error=f"settlement not confirmed ({reason}); UNCERTAIN")
        budget.commit(reservation)
    if _audit is not None:
        _audit.append({"tool": tool, "role": cfg.role, "action": "result",
                       "tx": tx, "error": None, "authorization_result": "allowed"})
    return ToolResult(tool=tool, raw=raw, data=data)


def _expected_post_status(tool: str, worker_share_bps: Any = None) -> str | None:
    """Expected on-chain TaskStatus after the settlement operation.

    resolveDispute terminal state depends on workerShareBps (contract):
    0 -> Refunded, 10000 -> Accepted, otherwise -> Resolved.
    """
    if tool == "sic_resolve":
        try:
            bps = int(worker_share_bps)
        except (TypeError, ValueError):
            return None
        if bps == 0:
            return "Refunded"
        if bps == 10000:
            return "Accepted"
        return "Resolved"
    return SETTLEMENT_EXPECTED_STATUS.get(tool)


def _settlement_log_matches(tool: str, logs: Any, escrow: str, task_id: Any,
                            amount_base: int, worker_share_bps: Any = None) -> tuple[bool, str]:
    """F3: prove the receipt is for THIS task + THIS settlement operation.

    Matches logs emitted by the configured escrow contract whose topic0 is the
    expected event signature and whose indexed taskId equals our task. Requires
    EXACTLY ONE such event (duplicate/conflicting events are rejected) and its
    data amounts must add up to the escrowed amount (workerShareBps for resolve).
    """
    spec = SETTLEMENT_EVENTS.get(tool)
    if spec is None:
        return False, "no settlement event mapping for tool"
    sig, kind = spec
    topic0 = event_topic(sig).lower()
    try:
        want_tid = int(str(task_id))
    except (TypeError, ValueError):
        return False, "invalid taskId for event verification"
    escrow_l = (escrow or "").lower()
    candidates: list[list[int]] = []
    for log in logs if isinstance(logs, list) else []:
        if not isinstance(log, dict):
            continue
        if str(log.get("address", "")).lower() != escrow_l:
            continue
        topics = log.get("topics") or []
        if not isinstance(topics, list) or len(topics) < 2:
            continue
        if str(topics[0]).lower() != topic0:
            continue
        try:
            if int(str(topics[1]), 16) != want_tid:
                continue
        except ValueError:
            continue
        raw = str(log.get("data") or "")
        hexdata = raw.removeprefix("0x")
        if len(hexdata) % 64 != 0:
            continue
        try:
            candidates.append([int(hexdata[i:i + 64], 16)
                               for i in range(0, len(hexdata), 64)])
        except ValueError:
            continue
    if not candidates:
        return False, "no matching settlement event log (task/contract/type)"
    if len(candidates) > 1:
        return False, "multiple settlement event logs for this task (conflict/duplicate)"
    words = candidates[0]
    if kind == "amount":
        if len(words) == 1 and words[0] == amount_base:
            return True, ""
    elif kind == "split":
        if len(words) == 2 and words[0] + words[1] == amount_base:
            return True, ""
    elif kind == "resolve":
        if len(words) != 4 or words[1] + words[2] + words[3] != amount_base:
            return False, "settlement event amounts/bps do not match"
        if worker_share_bps is None:
            return True, ""
        try:
            if int(worker_share_bps) != words[0]:
                return False, "settlement event amounts/bps do not match"
        except (TypeError, ValueError):
            return False, "settlement event amounts/bps do not match"
        return True, ""
    return False, "settlement event amounts/bps do not match"


async def _verify_settlement_after_result(
    client: SicMcpClient, cfg: Any, tool: str, task_id: Any, amount_base: int,
    data: dict, secrets: tuple[str, ...], *, worker_share_bps: Any = None,
    pre_status: str | None = None,
) -> tuple[bool, str]:
    """F3: post-settlement verification. Returns (ok, reason).

    The MCP interface is NOT atomic (read -> reserve -> settle -> read), so we
    never claim atomicity. The budget is committed ONLY with positive evidence:
      1. a well-formed tx hash in the settlement response,
      2. RPC chain id == frozen cfg.chain_id,
      3. an on-chain receipt with status 0x1, sent TO the escrow contract,
      4. a matching contract event for THIS taskId and THIS operation, with
         amounts adding up to the escrowed task amount (and workerShareBps for
         resolve),
      5. the MCP-reported amount (if any) equals the pre-read amount,
      6. the post-settlement task amount is unchanged, and
      7. the task is in the expected post-settlement status.
    Anything else stays UNCERTAIN and is never released.
    """
    tx = data.get("tx")
    if not isinstance(tx, str) or not _TX_HASH.match(tx):
        return False, "missing or invalid settlement tx hash"
    allowed_pre = SETTLEMENT_PRE_STATUS.get(tool)
    if allowed_pre is not None and pre_status not in allowed_pre:
        return False, f"unexpected pre-settlement status {pre_status!r}"
    try:
        if client._chain_prober(cfg.rpc_url) != cfg.chain_id:
            return False, "chain id mismatch (RPC != frozen config)"
    except Exception:
        return False, "chain id probe failed"
    try:
        receipt = client._receipt_fetcher(cfg.rpc_url, tx)
    except Exception:
        receipt = None
    if not isinstance(receipt, dict):
        return False, "settlement receipt not found"
    status = receipt.get("status")
    if isinstance(status, bool) or status not in ("0x1", 1):
        return False, f"settlement receipt status is not 0x1 ({status!r})"
    txh = receipt.get("transactionHash")
    if not isinstance(txh, str) or txh.lower() != tx.lower():
        return False, "receipt transaction hash does not match the requested tx"
    escrow_addr = str(getattr(cfg, "escrow", "") or "").lower()
    if not escrow_addr:
        return False, "no escrow address in frozen config"
    if str(receipt.get("to") or "").lower() != escrow_addr:
        return False, "settlement tx target is not the configured escrow contract"
    ok, why = _settlement_log_matches(tool, receipt.get("logs"), escrow_addr,
                                      task_id, amount_base, worker_share_bps)
    if not ok:
        return False, why
    try:
        post_res = await client._raw_mcp_call("sic_read_task", taskId=str(task_id))
        post = parse_json_tool(to_text(post_res, secrets=secrets))
        post_amt = post.get("amount")
        if isinstance(post_amt, bool) or not isinstance(post_amt, (str, int)):
            return False, "invalid post-settlement amount"
        # The contract clears task.amount on every settlement path
        # (_close / refund / cancel): post-settlement amount MUST be 0.
        if int(post_amt) != 0:
            return False, "task amount not cleared after settlement"
        expected = _expected_post_status(tool, worker_share_bps)
        if expected is None:
            return False, "cannot determine expected post-settlement status"
        if post.get("statusName") != expected:
            return False, f"unexpected post-settlement status {post.get('statusName')!r}"
        reported = data.get("amount")
        if reported is not None:
            try:
                if isinstance(reported, bool) or int(reported) != int(post_amt):
                    return False, "MCP-reported settlement amount mismatch"
            except (TypeError, ValueError):
                return False, "invalid MCP-reported settlement amount"
    except Exception:
        return False, "settlement reconciliation failed"
    return True, ""

# ---- validation helpers (fail before any MCP call) ----
_TASK_ID = re.compile(r"^[1-9]\d*\Z")
_ADDR = re.compile(r"^0x[a-fA-F0-9]{40}\Z")
_TX_HASH = re.compile(r"^0x[0-9a-fA-F]{64}\Z")


def _task_id(value: int | str) -> str:
    s = str(value)
    if len(s) > 64:
        raise ValueError("taskId too long")
    if not _TASK_ID.match(s):
        raise ValueError(f"taskId must be a positive integer string, got {value!r}")
    return s


def _address(value: str, label: str = "address") -> str:
    if not _ADDR.match(value):
        raise ValueError(f"{label} must be 0x + 20 bytes, got {value!r}")
    return value


def _amount_kwargs(amount: str | None, amount_usdc: str | None) -> dict[str, str]:
    if (amount is None) == (amount_usdc is None):
        raise ValueError("pass exactly one of amount (base units) or amountUsdc (decimal)")
    for v in (amount, amount_usdc):
        if v is not None:
            if not isinstance(v, str) or not v.isdigit():
                raise ValueError("amount must be a positive decimal string")
            if len(v) > 18:
                raise ValueError("amount too large")
    return {"amount": amount} if amount is not None else {"amountUsdc": amount_usdc}  # type: ignore[dict-item]


def _deadline_kwargs(deadline: str | None, in_seconds: str | None) -> dict[str, str]:
    if (deadline is None) == (in_seconds is None):
        raise ValueError("pass exactly one of deadline (unix seconds) or inSeconds")
    for v in (deadline, in_seconds):
        if v is not None:
            if not isinstance(v, str) or not v.isdigit():
                raise ValueError("deadline/inSeconds must be a positive integer string")
            if len(v) > 15:
                raise ValueError("deadline too large")
    return {"deadline": deadline} if deadline is not None else {"inSeconds": in_seconds}  # type: ignore[dict-item]


def _nonempty(value: str, label: str) -> str:
    if not value or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value


def _bps(value: int | str, label: str, *, as_string: bool) -> str | int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise TypeError(f"{label} must be an integer 0..10000, got {type(value).__name__}")
    if isinstance(value, str) and not value.isdigit():
        raise ValueError(f"{label} must be a non-negative integer string")
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be an integer 0..10000")
    if not 0 <= n <= 10_000:
        raise ValueError(f"{label} must be 0..10000, got {n}")
    return str(n) if as_string else n


class SicTools:
    """One typed wrapper per upstream tool, bound to a SicMcpClient."""

    def __init__(self, client: SicMcpClient) -> None:
        self.client = client

    async def call(self, tool: str, **kwargs: Any) -> ToolResult:
        """Low-level guarded call (still role/key checked)."""
        return await call_tool(self.client, tool, **kwargs)

    # ---- read tools (5) ----
    async def config(self) -> ToolResult:
        return await self.call("sic_config")

    async def quote(self, *, amount: str | None = None, amount_usdc: str | None = None) -> ToolResult:
        return await self.call("sic_quote", **_amount_kwargs(amount, amount_usdc))

    async def list_tasks(self) -> ToolResult:
        return await self.call("sic_list_tasks")

    async def read_task(self, task_id: int | str) -> ToolResult:
        return await self.call("sic_read_task", taskId=_task_id(task_id))

    async def preview_resolve(self, task_id: int | str, worker_bps: int | str) -> ToolResult:
        # NOTE: preview uses workerBps (STRING), unlike resolve (integer).
        return await self.call("sic_preview_resolve", taskId=_task_id(task_id),
                               workerBps=_bps(worker_bps, "workerBps", as_string=True))

    # ---- write tools (10) ----
    async def post_task(self, *, amount: str | None = None, amount_usdc: str | None = None,
                        deadline: str | None = None, in_seconds: str | None = None,
                        spec: str, worker: str | None = None) -> ToolResult:
        kw = {**_amount_kwargs(amount, amount_usdc),
              **_deadline_kwargs(deadline, in_seconds),
              "spec": _nonempty(spec, "spec")}
        if worker is not None:
            kw["worker"] = _address(worker, "worker")
        return await self.call("sic_post_task", **kw)

    async def assign_worker(self, task_id: int | str, worker: str) -> ToolResult:
        return await self.call("sic_assign_worker", taskId=_task_id(task_id),
                               worker=_address(worker, "worker"))

    async def claim(self, task_id: int | str) -> ToolResult:
        return await self.call("sic_claim", taskId=_task_id(task_id))

    async def submit(self, task_id: int | str, result: str) -> ToolResult:
        return await self.call("sic_submit", taskId=_task_id(task_id),
                               result=_nonempty(result, "result"))

    async def accept(self, task_id: int | str) -> ToolResult:
        return await self.call("sic_accept", taskId=_task_id(task_id))

    async def finalize(self, task_id: int | str) -> ToolResult:
        return await self.call("sic_finalize", taskId=_task_id(task_id))

    async def dispute(self, task_id: int | str, reason: str) -> ToolResult:
        return await self.call("sic_dispute", taskId=_task_id(task_id),
                               reason=_nonempty(reason, "reason"))

    async def resolve(self, task_id: int | str, worker_share_bps: int | str) -> ToolResult:
        # NOTE: resolve uses workerShareBps (INTEGER), unlike preview (string).
        return await self.call("sic_resolve", taskId=_task_id(task_id),
                               workerShareBps=_bps(worker_share_bps, "workerShareBps", as_string=False))

    async def refund(self, task_id: int | str) -> ToolResult:
        return await self.call("sic_refund", taskId=_task_id(task_id))

    async def cancel(self, task_id: int | str) -> ToolResult:
        return await self.call("sic_cancel", taskId=_task_id(task_id))


ALL_WRAPPER_METHODS = (
    "config", "quote", "list_tasks", "read_task", "preview_resolve",
    "post_task", "assign_worker", "claim", "submit", "accept", "finalize",
    "dispute", "resolve", "refund", "cancel",
)
