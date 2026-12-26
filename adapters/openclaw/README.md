# OpenClaw / guarded MCP stdio config

`adapters/openclaw/.mcp.json` starts **two guarded MCP stdio servers** via
`npx -y sic-guardrails-mcp --role poster|worker`, each with its own signer
and fail-closed gates (`SIC_MCP_ALLOW_WRITES=false`, `SIC_MAINNET=true`).
Unlike the raw `sic-escrow-mcp` config, every tool call here is checked by
`sic_guardrails.guard_tool_call` before forwarding to the official MCP server.
