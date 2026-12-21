"""P1: every one of the 15 MCP tools has a typed wrapper matching real schema."""

from __future__ import annotations

import inspect

import pytest

from sic_semantic_kernel.mcp_schema import EXPECTED_TOOLS
from sic_semantic_kernel.tools import (
    ALL_WRAPPER_METHODS,
    SicTools,
    ToolResult,
    _address,
    _amount_kwargs,
    _bps,
    _deadline_kwargs,
    _task_id,
    parse_json_tool,
)


def test_all_15_tools_have_wrappers():
    assert len(ALL_WRAPPER_METHODS) == 15
    for name in ALL_WRAPPER_METHODS:
        assert hasattr(SicTools, name), f"missing wrapper: {name}"


def test_wrappers_map_to_real_tool_names():
    # method name -> tool name (snake_case -> sic_*) is covered by call sites;
    # assert the 15 real names from the live schema are all reachable.
    call_bodies = "\n".join(inspect.getsource(getattr(SicTools, m)) for m in ALL_WRAPPER_METHODS)
    for tool_name in EXPECTED_TOOLS:
        assert f'"{tool_name}"' in call_bodies, f"no wrapper calls {tool_name}"


def test_amount_mutually_exclusive():
    assert _amount_kwargs(amount="1000000", amount_usdc=None) == {"amount": "1000000"}
    assert _amount_kwargs(amount=None, amount_usdc="1") == {"amountUsdc": "1"}
    with pytest.raises(ValueError, match="exactly one"):
        _amount_kwargs(amount="1", amount_usdc="1")
    with pytest.raises(ValueError):
        _amount_kwargs(amount=None, amount_usdc=None)


def test_deadline_mutually_exclusive():
    assert _deadline_kwargs(deadline="123", in_seconds=None) == {"deadline": "123"}
    assert _deadline_kwargs(deadline=None, in_seconds="86400") == {"inSeconds": "86400"}
    with pytest.raises(ValueError, match="exactly one"):
        _deadline_kwargs(deadline="1", in_seconds="2")


def test_task_id_validation():
    assert _task_id(1) == "1"
    assert _task_id("42") == "42"
    for bad in ("0", "-1", "abc", "1.5", ""):
        with pytest.raises(ValueError):
            _task_id(bad)


def test_address_validation():
    assert _address("0x" + "a" * 40) == "0x" + "a" * 40
    with pytest.raises(ValueError):
        _address("0x123")


def test_bps_type_distinction():
    # resolve: integer; preview: string. Same input, different wire types.
    assert _bps(5000, "workerShareBps", as_string=False) == 5000
    assert _bps(5000, "workerBps", as_string=True) == "5000"
    for bad in (10001, -1, "abc"):
        with pytest.raises(ValueError):
            _bps(bad, "bps", as_string=False)


def test_toolresult_consistent_shape():
    r = ToolResult(tool="sic_config", raw='{"ok": true}', data={"ok": True})
    assert r.ok and r.require("ok") is True
    assert str(r) == '{"ok": true}'
    e = ToolResult(tool="sic_accept", raw="", error="boom")
    assert not e.ok


def test_parse_json_accepts_toolresult():
    r = ToolResult(tool="sic_read_task", raw='{"taskId": "1"}', data={"taskId": "1"})
    assert parse_json_tool(r) == {"taskId": "1"}


def test_wrapper_validation_happens_before_chain_call():
    """Invalid params must raise before any MCP dispatch (no client needed)."""
    tools = SicTools(client=None)  # type: ignore[arg-type]
    import asyncio
    with pytest.raises(ValueError, match="exactly one"):
        asyncio.run(tools.quote(amount="1", amount_usdc="1"))
    with pytest.raises(ValueError, match="taskId"):
        asyncio.run(tools.read_task("bad"))
    with pytest.raises(ValueError, match="spec"):
        asyncio.run(tools.post_task(amount_usdc="1", in_seconds="60", spec=""))
