# Claude Desktop / Cursor thin adapter

Two `sic-escrow-mcp` servers with distinct signers (`sic-poster`, `sic-worker`).
Both startup gates are **fail-closed**: `SIC_MCP_ALLOW_WRITES=false`,
`SIC_MAINNET=true` (live RPC refused unless set). Flip `SIC_MCP_ALLOW_WRITES=true`
only when you intend to sign; keep keys in a dedicated low-balance wallet.
For pre-dispatch guardrails call `sic_guardrails.guard_tool_call(role, tool, args)`.
