"""Real MCP schema verification against the live sic-escrow-mcp server (P0-3).

Unlike schema.py (which compares against an internal list), this module starts
the ACTUAL npm package at a PINNED version, calls MCP `tools/list`, and compares
the real tool names and input schemas against the pinned contract. This is what
CI runs so an upstream schema change cannot pass silently.

The npm package version is pinned because `npx -y sic-escrow-mcp` would float
to whatever is latest at run time. Note: the server self-reports protocol
version "0.3.0" in mcp.ts while the npm package is "0.1.0"; we pin the PACKAGE.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from semantic_kernel.connectors.mcp import MCPStdioPlugin

from .version import MCP_NPX_ARGS
from .version import PINNED_MCP_VERSION as PINNED_MCP_PACKAGE_VERSION

# Pinned contract derived from the official sdk/src/mcp.ts at SIC commit
# 834b12def092c0008672f57defca35391e0a1e04. Each field: name -> (type, required).
EXPECTED_TOOLS: dict[str, dict[str, tuple[str, bool]]] = {
    "sic_config": {},
    "sic_quote": {"amount": ("string", False), "amountUsdc": ("string", False)},
    "sic_list_tasks": {},
    "sic_read_task": {"taskId": ("string", True)},
    "sic_post_task": {
        "amount": ("string", False), "amountUsdc": ("string", False),
        "deadline": ("string", False), "inSeconds": ("string", False),
        "spec": ("string", True), "worker": ("string", False),
    },
    "sic_assign_worker": {"taskId": ("string", True), "worker": ("string", True)},
    "sic_submit": {"taskId": ("string", True), "result": ("string", True)},
    "sic_accept": {"taskId": ("string", True)},
    "sic_dispute": {"taskId": ("string", True), "reason": ("string", True)},
    # workerShareBps is z.number().int() upstream, which zod serialises as
    # JSON-schema type "integer" (verified against the live MCP tools/list).
    "sic_resolve": {"taskId": ("string", True), "workerShareBps": ("integer", True)},
    "sic_refund": {"taskId": ("string", True)},
    "sic_cancel": {"taskId": ("string", True)},
    "sic_finalize": {"taskId": ("string", True)},
    "sic_preview_resolve": {"taskId": ("string", True), "workerBps": ("string", True)},
    "sic_claim": {"taskId": ("string", True)},
}


class McpSchemaMismatch(RuntimeError):
    """Raised when the real MCP tool set diverges from the pinned contract."""


@dataclass
class FieldCheck:
    name: str
    expected_type: str
    expected_required: bool
    actual_type: str | None = None
    actual_required: bool | None = None
    ok: bool = False


@dataclass
class ToolCheck:
    name: str
    ok: bool
    missing_fields: list[str] = field(default_factory=list)
    extra_fields: list[str] = field(default_factory=list)
    field_checks: list[FieldCheck] = field(default_factory=list)


@dataclass
class SchemaValidationReport:
    pinned_package_version: str
    ok: bool
    expected_count: int
    actual_count: int
    tools_checked: list[ToolCheck]
    missing_tools: list[str] = field(default_factory=list)
    extra_tools: list[str] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _fields_from_schema(schema: dict | None) -> dict[str, tuple[str, bool]]:
    """Extract {field_name: (json_type, required)} from a zod-derived JSON schema."""
    if not isinstance(schema, dict):
        return {}
    props = schema.get("properties", {}) if isinstance(schema.get("properties"), dict) else {}
    required = schema.get("required", []) if isinstance(schema.get("required"), list) else []
    out: dict[str, tuple[str, bool]] = {}
    for name, spec in props.items():
        if not isinstance(spec, dict):
            out[name] = ("unknown", name in required)
            continue
        t = spec.get("type")
        if t is None and isinstance(spec.get("anyOf"), list):
            types = [x.get("type") for x in spec["anyOf"] if isinstance(x, dict)]
            t = types[0] if types else "unknown"
        out[name] = (str(t or "unknown"), name in required)
    return out


async def _collect_real_tools(plugin: MCPStdioPlugin) -> dict[str, dict]:
    """Call the real MCP tools/list through the connected session."""
    assert plugin.session is not None, "MCP session not connected"
    result = await plugin.session.list_tools()
    out: dict[str, dict] = {}
    for tool in result.tools:
        out[tool.name] = {
            "description": tool.description or "",
            "inputSchema": tool.inputSchema if isinstance(tool.inputSchema, dict) else {},
        }
    return out


def compare_tool_schemas(real_tools: dict[str, dict]) -> SchemaValidationReport:
    """Compare real tools/list output against the pinned EXPECTED_TOOLS contract."""
    expected_names = set(EXPECTED_TOOLS)
    actual_names = set(real_tools)
    missing = sorted(expected_names - actual_names)
    extra = sorted(actual_names - expected_names)
    checks: list[ToolCheck] = []
    for name in sorted(expected_names & actual_names):
        expected_fields = EXPECTED_TOOLS[name]
        actual_fields = _fields_from_schema(real_tools[name].get("inputSchema"))
        missing_fields = sorted(set(expected_fields) - set(actual_fields))
        extra_fields = sorted(set(actual_fields) - set(expected_fields))
        field_checks: list[FieldCheck] = []
        for fname, (etype, ereq) in expected_fields.items():
            atype, areq = actual_fields.get(fname, (None, None))
            ok = atype == etype and areq == ereq
            field_checks.append(FieldCheck(fname, etype, ereq, atype, areq, ok))
        tool_ok = not missing_fields and not extra_fields and all(f.ok for f in field_checks)
        checks.append(ToolCheck(name, tool_ok, missing_fields, extra_fields, field_checks))
    ok = not missing and not extra and all(c.ok for c in checks)
    return SchemaValidationReport(
        pinned_package_version=PINNED_MCP_PACKAGE_VERSION,
        ok=ok,
        expected_count=len(expected_names),
        actual_count=len(actual_names),
        tools_checked=checks,
        missing_tools=missing,
        extra_tools=extra,
    )


async def verify_live_schema(rpc_url: str, escrow: str, usdc: str) -> SchemaValidationReport:
    """Start the pinned real MCP server and verify its schema end to end."""
    env = {
        "SIC_RPC_URL": rpc_url,
        "SIC_ESCROW_ADDRESS": escrow,
        "SIC_USDC_ADDRESS": usdc,
        "SIC_MCP_ALLOW_WRITES": "false",
    }
    plugin = MCPStdioPlugin(
        name="SIC-Schema-Check",
        command="npx",
        args=list(MCP_NPX_ARGS),
        env=env,
    )
    try:
        await plugin.connect()
        real_tools = await _collect_real_tools(plugin)
        return compare_tool_schemas(real_tools)
    except Exception as exc:
        return SchemaValidationReport(
            pinned_package_version=PINNED_MCP_PACKAGE_VERSION,
            ok=False, expected_count=len(EXPECTED_TOOLS), actual_count=0,
            tools_checked=[], error=f"{type(exc).__name__}: {str(exc)[:200]}",
        )
    finally:
        try:
            await plugin.close()
        except Exception:  # noqa: S110 - best-effort cleanup
            pass


def write_report(report: SchemaValidationReport, out_dir: str | Path) -> Path:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    p = d / "schema-validation.json"
    p.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return p
