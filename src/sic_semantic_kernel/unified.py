"""Unified safety core adapters for additional frameworks (P1, module 16).

All frameworks delegate to the SAME guarded `SicTools.call_tool` / `run_guarded`
entry point; none implements its own budget, approval, transaction verification,
mainnet gate or error format.
"""

from __future__ import annotations

from typing import Any

from .agents import SicSemanticKernelPlugin
from .tools import call_tool


class UnifiedSicError(RuntimeError):
    """Single error format across all framework adapters."""

    def __init__(self, message: str, *, tool: str = "", code: str = "SIC_ERROR") -> None:
        super().__init__(message)
        self.tool = tool
        self.code = code

    def to_dict(self) -> dict[str, Any]:
        return {"ok": False, "error": str(self), "tool": self.tool, "code": self.code}


class UnifiedSicClient:
    """Framework-agnostic guarded client shared by LangGraph / OpenAI Agents /
    Vercel AI SDK / PydanticAI adapters. No parallel safety logic."""

    def __init__(self, plugin: SicSemanticKernelPlugin) -> None:
        self.plugin = plugin

    async def call(self, tool: str, **kwargs: Any) -> dict[str, Any]:
        try:
            r = await call_tool(self.plugin._client, tool, **kwargs)
        except Exception as exc:
            return UnifiedSicError(str(exc), tool=tool).to_dict()
        if r.error:
            return {"ok": False, "error": r.error, "tool": tool, "code": "GUARD_BLOCKED"}
        return {"ok": True, "tool": tool, "data": r.data or {}}


def as_langgraph_tools(client: UnifiedSicClient) -> list[dict[str, Any]]:
    """LangGraph-compatible tool specs bound to the unified safety core."""
    from .security import ALL_TOOLS
    return [{"name": t, "description": f"Guarded SIC tool {t}",
             "func": _make_sync(client, t)} for t in sorted(ALL_TOOLS)]


def as_openai_agents_tools(client: UnifiedSicClient) -> list[dict[str, Any]]:
    """OpenAI Agents SDK-compatible function descriptors (same core)."""
    return [{"type": "function", "function": {"name": t, "description": f"Guarded SIC tool {t}",
                                              "parameters": {"type": "object", "additionalProperties": True}}}
            for t in sorted(_tool_names())]


def as_vercel_ai_tools(client: UnifiedSicClient) -> dict[str, Any]:
    """Vercel AI SDK-compatible tool map (same core)."""
    return {t: {"description": f"Guarded SIC tool {t}", "parameters": {"type": "object"},
                "execute": _make_sync(client, t)} for t in sorted(_tool_names())}


def as_pydanticai_tools(client: UnifiedSicClient) -> list[Any]:
    """PydanticAI-compatible Tool instances (same core)."""
    from pydantic_ai import Tool
    return [Tool(_make_sync(client, t), name=t, description=f"Guarded SIC tool {t}")
            for t in sorted(_tool_names())]


def _tool_names():
    from .security import ALL_TOOLS
    return ALL_TOOLS


def _make_sync(client: UnifiedSicClient, tool: str):
    import asyncio
    def _run(**kwargs: Any) -> dict[str, Any]:
        try:
            return asyncio.run(client.call(tool, **kwargs))
        except RuntimeError:
            loop = asyncio.new_event_loop()
            try:
                return loop.run_until_complete(client.call(tool, **kwargs))
            finally:
                loop.close()
    return _run
