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
from .security import assert_tool_allowed, redact


def to_text(result: Any, secrets: tuple[str, ...] = ()) -> str:
    """Flatten MCP TextContent results; redact only our own known keys."""
    parts: list[str] = []
    for item in result if isinstance(result, (list, tuple)) else [result]:
        text = getattr(item, "text", None)
        parts.append(str(text) if text is not None else str(item))
    return redact("\n".join(parts), secrets=secrets)


def parse_json_tool(text: str | ToolResult) -> dict:
    """Parse a SIC tool's JSON payload, tolerating surrounding prose.

    Accepts a ToolResult (uses .data/.raw) for backwards compatibility.
    """
    if isinstance(text, ToolResult):
        if text.data:
            return text.data
        text = text.raw
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise RuntimeError(f"tool did not return JSON: {text[:200]}")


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


async def call_tool(client: SicMcpClient, tool: str, **kwargs: Any) -> ToolResult:
    """Authorized, guarded dispatch to a real MCP tool."""
    from .injection import require_approval
    from .roles import assert_role_key_binding
    assert_tool_allowed(tool, allow_writes=client.allow_writes)
    assert_role_key_binding(
        client.role, tool,
        allow_writes=client.allow_writes,
        has_key=bool(client.private_key),
    )
    # P0.3: sensitive writes require an explicit out-of-band approval token
    # when one is configured. Untrusted task text can never supply it.
    budget = getattr(client, "budget", None)
    if client.approval_required:
        require_approval(
            tool,
            approval_token=kwargs.pop("approval_token", None),
            expected_token=client.approval_token,
        )
    # PHASE 4: optional application-layer budget reservation for writes.
    from .security import WRITE_TOOLS
    reservation = None
    if tool in WRITE_TOOLS and budget is not None:
        amount = kwargs.get("amountUsdc") or kwargs.get("amount") or "0"
        try:
            amount_base = int(float(str(amount)) * 1_000_000)
        except (TypeError, ValueError):
            amount_base = 0
        if amount_base <= 0:
            raise ValueError("cannot reserve budget: missing/invalid amount")
        reservation = budget.reserve(
            getattr(client, "role", "unknown"), tool, amount_base,
            approved=bool(kwargs.get("approval_token")),
        )
    secrets = (client.private_key,) if client.private_key else ()
    try:
        # Dispatch by the tool function loaded on the MCP plugin (after auth).
        raw = to_text(await client._mcp_checked().call_tool(tool, **kwargs), secrets=secrets)
    except Exception as exc:
        return ToolResult(tool=tool, raw="", error=f"{type(exc).__name__}: {str(exc)[:200]}")
    if reservation is not None and budget is not None:
        budget.commit(reservation)
    data: dict = {}
    try:
        data = parse_json_tool(raw)
    except RuntimeError:
        pass  # some tools return plain text; raw still available
    return ToolResult(tool=tool, raw=raw, data=data)


# ---- validation helpers (fail before any MCP call) ----
_TASK_ID = re.compile(r"^[1-9]\d*\Z")
_ADDR = re.compile(r"^0x[a-fA-F0-9]{40}\Z")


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
