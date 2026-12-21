"""P0-3: real MCP schema verification tests.

Unit tests use a synthetic tools/list payload. The live test actually connects
to the pinned sic-escrow-mcp@0.1.0 npm package and verifies its real schema.
"""

from __future__ import annotations

import json

import pytest

from sic_semantic_kernel.mcp_schema import (
    EXPECTED_TOOLS,
    PINNED_MCP_PACKAGE_VERSION,
    compare_tool_schemas,
    write_report,
)


def _schema(required: list[str], props: dict) -> dict:
    return {"type": "object", "properties": props, "required": required}


def _real_tools_from_contract() -> dict:
    """Build a synthetic tools/list that exactly matches the pinned contract."""
    out = {}
    for name, fields in EXPECTED_TOOLS.items():
        props = {fn: {"type": t} for fn, (t, _req) in fields.items()}
        required = [fn for fn, (_t, req) in fields.items() if req]
        out[name] = {"description": "", "inputSchema": _schema(required, props)}
    return out


def test_pinned_version_is_explicit():
    assert PINNED_MCP_PACKAGE_VERSION == "0.1.0"


def test_exact_contract_passes():
    r = compare_tool_schemas(_real_tools_from_contract())
    assert r.ok, r.to_dict()
    assert r.actual_count == r.expected_count == 15
    assert not r.missing_tools and not r.extra_tools


def test_missing_tool_fails():
    tools = _real_tools_from_contract()
    del tools["sic_accept"]
    r = compare_tool_schemas(tools)
    assert not r.ok and "sic_accept" in r.missing_tools


def test_extra_tool_fails():
    tools = _real_tools_from_contract()
    tools["sic_evil"] = {"description": "", "inputSchema": _schema([], {})}
    r = compare_tool_schemas(tools)
    assert not r.ok and "sic_evil" in r.extra_tools


def test_wrong_param_type_fails():
    tools = _real_tools_from_contract()
    # resolve workerShareBps must be a number; make it a string.
    tools["sic_resolve"]["inputSchema"]["properties"]["workerShareBps"]["type"] = "string"
    r = compare_tool_schemas(tools)
    assert not r.ok
    resolve = next(t for t in r.tools_checked if t.name == "sic_resolve")
    assert not resolve.ok


def test_wrong_required_fails():
    tools = _real_tools_from_contract()
    tools["sic_submit"]["inputSchema"]["required"] = ["taskId"]  # result missing
    r = compare_tool_schemas(tools)
    submit = next(t for t in r.tools_checked if t.name == "sic_submit")
    assert not submit.ok


def test_preview_resolve_uses_workerBps_not_workerShareBps():
    # Guard against the documented easy mistake: preview uses workerBps (string).
    fields = EXPECTED_TOOLS["sic_preview_resolve"]
    assert "workerBps" in fields and "workerShareBps" not in fields
    assert fields["workerBps"] == ("string", True)


def test_write_report_is_machine_readable(tmp_path):
    r = compare_tool_schemas(_real_tools_from_contract())
    p = write_report(r, tmp_path)
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["ok"] is True
    assert data["pinned_package_version"] == "0.1.0"
    assert len(data["tools_checked"]) == 15


@pytest.mark.asyncio
async def test_live_pinned_mcp_schema():
    """Real end-to-end: start pinned npm MCP and verify tools/list schema."""
    from sic_semantic_kernel.mcp_schema import verify_live_schema
    report = await verify_live_schema(
        "https://mainnet.base.org",
        "0x6a156bb17046cb941b79ac7691b242163f98a472",
        "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
    )
    assert report.ok, json.dumps(report.to_dict(), indent=2)[:2000]
    assert report.actual_count == 15
    assert not report.missing_tools and not report.extra_tools
