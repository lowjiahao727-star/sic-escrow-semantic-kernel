"""ElizaOS thin adapter: 15 SIC Actions guarded by sic_guardrails.

Every Action calls guard_tool_call(role, tool, args) BEFORE forwarding to
`npx -y sic-escrow-mcp@0.1.0`. No framework dependency inside sic_guardrails.
"""
from __future__ import annotations

import json
from typing import Any

from sic_guardrails import ALL_TOOLS, GuardError, GuardPolicy, guard_tool_call

ROLE = "poster"
POLICY = GuardPolicy(allow_writes=False, has_key=False)


def build_actions(policy: GuardPolicy = POLICY, role: str = ROLE):
    """Return one ElizaOS Action dict per SIC tool (15 total)."""
    actions = []
    for tool in sorted(ALL_TOOLS):
        def handler(args: dict[str, Any], _tool: str = tool) -> dict[str, Any]:
            try:
                guard_tool_call(role, _tool, args, policy=policy)
            except GuardError as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "forward": ["npx", "-y", "sic-escrow-mcp@0.1.0"],
                    "tool": _tool, "args": args}
        actions.append({"name": tool, "description": f"Guarded SIC tool {tool}",
                        "handler": handler})
    return actions


if __name__ == "__main__":
    acts = build_actions()
    print(json.dumps({"actions": len(acts), "sample": acts[0]["name"]}))
