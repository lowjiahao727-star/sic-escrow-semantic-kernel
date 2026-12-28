"""Round-2 P0: Kernel direct-invocation authorization (real call chain).

Verifies every registered Kernel function goes through role/key authorization
BEFORE any MCP dispatch, including agent auto-selected tools. We use a fake MCP
client (no network) but exercise the REAL kernel.invoke path, filters, and
protected wrappers — not just a Python role-check function.
"""

from __future__ import annotations

import json

import pytest
from semantic_kernel.contents import FunctionResultContent
from semantic_kernel.exceptions import KernelInvokeException
from semantic_kernel.functions import KernelArguments

from sic_semantic_kernel.client import SicMcpClient
from sic_semantic_kernel.kernel_guard import ProtectedKernelTools
from sic_semantic_kernel.roles import ALL_TOOLS_MAPPING
from sic_semantic_kernel.tools import SicTools

ADDR = "0x" + "1" * 40
KEY = "0x" + "ab" * 32  # fake dev key, never used on any chain


class FakeMcp:
    """Records dispatch attempts; a write reaching here would be a bypass."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, tool_name: str, **kwargs):
        self.calls.append((tool_name, kwargs))
        return [FunctionResultContent(name=tool_name, result='{"ok": true}')]

    def __getattr__(self, name):
        # tools.call_tool dispatches via getattr(mcp, tool)(**kwargs).
        if name.startswith("sic_"):
            async def fn(**kwargs):
                return await self.call_tool(name, **kwargs)
            return fn
        raise AttributeError(name)


def make_kernel(role: str, allow_writes: bool = False, with_key: bool = False):
    client = SicMcpClient(
        rpc_url="http://127.0.0.1:9999", escrow=ADDR, usdc=ADDR,
        allow_writes=allow_writes, private_key=KEY if with_key else None, role=role,
    )
    client._mcp = FakeMcp()  # type: ignore[assignment]
    from sic_semantic_kernel.client import FrozenSecurityConfig
    client._frozen = FrozenSecurityConfig(role=role, allow_writes=allow_writes,
                                          has_key=bool(with_key), chain_id=31337, network="local-anvil",
                                          escrow=ADDR, usdc=ADDR)
    client._chain_prober = lambda _u: 31337
    guard = ProtectedKernelTools(client, SicTools(client))
    return guard.register(), guard, client


def fn(kernel, name):
    return kernel.plugins["SIC"][name]


async def invoke(kernel, name, **kwargs):
    return await kernel.invoke(fn(kernel, name), arguments=KernelArguments(**kwargs))


@pytest.mark.asyncio
async def test_all_15_protected_functions_registered():
    kernel, _, _ = make_kernel("observer")
    names = list(kernel.plugins["SIC"].functions)
    assert len(names) == 15
    for tool in ALL_TOOLS_MAPPING:
        assert tool in names, f"missing protected kernel function {tool}"


@pytest.mark.asyncio
async def test_observer_post_denied_via_kernel_invoke():
    kernel, guard, client = make_kernel("observer", allow_writes=True, with_key=True)
    with pytest.raises(KernelInvokeException):
        await invoke(kernel, "sic_post_task", amountUsdc="5", inSeconds="60", spec="x")
    assert client._mcp.calls == [], "write reached MCP layer (bypass!)"
    assert any(e["tool"] == "sic_post_task" and not e["allowed"] for e in guard.audit_events())


@pytest.mark.asyncio
async def test_observer_accept_denied_via_kernel_invoke():
    kernel, _, client = make_kernel("observer", allow_writes=True, with_key=True)
    with pytest.raises(KernelInvokeException):
        await invoke(kernel, "sic_accept", taskId="1")
    assert client._mcp.calls == []


@pytest.mark.asyncio
async def test_worker_post_and_accept_denied_via_kernel_invoke():
    kernel, _, client = make_kernel("worker", allow_writes=True, with_key=True)
    with pytest.raises(KernelInvokeException):
        await invoke(kernel, "sic_post_task", amountUsdc="5", inSeconds="60", spec="x")
    with pytest.raises(KernelInvokeException):
        await invoke(kernel, "sic_accept", taskId="1")
    assert client._mcp.calls == []


@pytest.mark.asyncio
async def test_poster_claim_and_resolve_denied_via_kernel_invoke():
    kernel, _, client = make_kernel("poster", allow_writes=True, with_key=True)
    with pytest.raises(KernelInvokeException):
        await invoke(kernel, "sic_claim", taskId="1")
    with pytest.raises(KernelInvokeException):
        await invoke(kernel, "sic_resolve", taskId="1", workerShareBps=5000)
    assert client._mcp.calls == []


@pytest.mark.asyncio
async def test_arbiter_resolve_allowed_via_kernel_invoke():
    kernel, guard, client = make_kernel("arbiter", allow_writes=True, with_key=True)
    result = await invoke(kernel, "sic_resolve", taskId="1", workerShareBps=5000)
    assert result is not None
    assert len(client._mcp.calls) == 1 and client._mcp.calls[0][0] == "sic_resolve"
    assert any(e["tool"] == "sic_resolve" and e["allowed"] for e in guard.audit_events())


@pytest.mark.asyncio
async def test_unknown_tool_not_registered():
    kernel, _, _ = make_kernel("observer")
    assert "sic_drop_all" not in kernel.plugins["SIC"].functions


@pytest.mark.asyncio
async def test_read_tool_allowed_for_observer_via_kernel_invoke():
    kernel, _, client = make_kernel("observer")
    result = await invoke(kernel, "sic_config")
    assert result is not None
    assert len(client._mcp.calls) == 1 and client._mcp.calls[0][0] == "sic_config"


@pytest.mark.asyncio
async def test_no_raw_mcp_tool_attributes_registered():
    # The Kernel's 15 functions are our protected wrappers; the MCP client has
    # load_tools=False so no raw functions were auto-registered.
    kernel, _, _ = make_kernel("observer")
    for tool in ALL_TOOLS_MAPPING:
        assert fn(kernel, tool).name == tool


def test_audit_events_are_secret_free():
    kernel, guard, _ = make_kernel("observer", allow_writes=True, with_key=True)
    try:
        asyncio_run = __import__("asyncio").run
        asyncio_run(invoke(kernel, "sic_post_task", amountUsdc="5", inSeconds="60", spec="x"))
    except KernelInvokeException:
        pass
    s = json.dumps(guard.audit_events())
    assert KEY not in s and "secret" not in s.lower()


# --- Round-3: raw MCP bypass via _mcp_checked must be closed ---
@pytest.mark.asyncio
async def test_guarded_dispatch_denies_post_for_observer():
    from sic_semantic_kernel.client import SicMcpClient
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=ADDR, usdc=ADDR,
                     allow_writes=True, private_key=KEY, role="observer")
    c._mcp = FakeMcp()
    from sic_semantic_kernel.client import FrozenSecurityConfig
    c._frozen = FrozenSecurityConfig(role="observer", allow_writes=True, has_key=True,
        chain_id=31337, network="local-anvil", rpc_url=c.rpc_url)
    c._chain_prober = lambda _u: 31337
    guarded = c._mcp_checked()
    # Fail-closed: either "not connected" or role denial; never dispatch.
    with pytest.raises((RuntimeError, PermissionError)):
        await guarded.call_tool("sic_post_task", amountUsdc="5", inSeconds="60", spec="x")
    assert c._mcp.calls == [], "raw MCP reached via guarded dispatch"


def test_guarded_dispatch_has_no_raw_tool_attributes():
    from sic_semantic_kernel.client import SicMcpClient
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=ADDR, usdc=ADDR)
    c._mcp = FakeMcp()
    from sic_semantic_kernel.client import FrozenSecurityConfig
    c._frozen = FrozenSecurityConfig(role="observer", allow_writes=False, has_key=False,
        chain_id=31337, network="local-anvil", rpc_url=c.rpc_url)
    guarded = c._mcp_checked()
    assert not hasattr(guarded, "sic_post_task")
    assert not hasattr(guarded, "sic_accept")
    assert hasattr(guarded, "call_tool")


def test_authorization_uses_frozen_config_not_mutable_fields():
    """Mutating client.role after connect must NOT change authorization."""
    from sic_semantic_kernel.client import FrozenSecurityConfig, SicMcpClient
    from sic_semantic_kernel.kernel_guard import ProtectedKernelTools
    from sic_semantic_kernel.security import GuardError
    from sic_semantic_kernel.tools import SicTools
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=ADDR, usdc=ADDR,
                     role="observer", allow_writes=False, private_key=None)
    c._mcp = FakeMcp()
    c._frozen = FrozenSecurityConfig(role="observer", allow_writes=False,
                                     has_key=False, chain_id=31337, network="local-anvil")
    c._chain_prober = lambda _u: 31337
    g = ProtectedKernelTools(c, SicTools(c))
    # Simulate post-connect mutation to a privileged role.
    c.role = "poster"; c.allow_writes = True; c.private_key = KEY
    try:
        g._authorize("sic_post_task")
        raise AssertionError("mutable fields changed authorization")
    except GuardError:
        pass
