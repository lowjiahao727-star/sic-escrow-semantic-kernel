# sic-guardrails-mcp

One-command guarded MCP stdio launcher for [SIC](https://github.com/siccfo/sic-escrow) escrow.
Wraps the official `npx -y sic-escrow-mcp@0.1.0` with [sic_guardrails](https://pypi.org/project/sic-guardrails/0.1.0/):
role matrix, persistent budget ledger, one-time approval tokens, and receipt verification.

## Install

```bash
npx -y sic-guardrails-mcp --role worker
```

Requires Python 3.11+ with `pip install sic-escrow-semantic-kernel==0.1.5` (provides
`sic_guardrails_mcp` and all 5 framework adapters; registry npmjs.org).

## MCP client config (Claude Desktop / Cursor / OpenClaw)

```json
{
  "mcpServers": {
    "sic-guarded-poster": {
      "command": "npx",
      "args": ["-y", "sic-guardrails-mcp", "--role", "poster"],
      "env": { "SIC_MCP_ALLOW_WRITES": "false", "SIC_MAINNET": "true" }
    },
    "sic-guarded-worker": {
      "command": "npx",
      "args": ["-y", "sic-guardrails-mcp", "--role", "worker"],
      "env": { "SIC_MCP_ALLOW_WRITES": "false", "SIC_MAINNET": "true" }
    }
  }
}
```

Default is read-only (`--allow-writes` and `SIC_PRIVATE_KEY` required for writes).
Every tool call passes `sic_guardrails.guard_tool_call(role, tool, args)` before
forwarding to the official MCP server.

Also importable from Python: `pip install sic-escrow-semantic-kernel==0.1.5` →
`from sic_guardrails import guard_tool_call, verify_settlement`.
