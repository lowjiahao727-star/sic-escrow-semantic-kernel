# sic-guardrails-mcp

**MCP-native, one-command guardrails for SIC escrow.** It wraps the official
[`sic-escrow-mcp`](https://github.com/siccfo/sic-escrow) server with role
isolation, persistent budgets, one-time approvals and settlement verification.

## One command

```bash
npx -y sic-guardrails-mcp@0.2.3 --role worker
```

Requirements: Node 20+ and Python 3.11+. The launcher automatically installs
the pinned Python backend (`sic-escrow-semantic-kernel==0.2.2`) on first use;
normal users do **not** need to run `pip install` manually. Set
`SIC_GUARDRAILS_AUTO_INSTALL=0` to make missing dependencies fail closed, or set
`SIC_GUARDRAILS_PYTHON` to select a Python executable.

## MCP client configuration

```json
{
  "mcpServers": {
    "sic-guarded-worker": {
      "command": "npx",
      "args": ["-y", "sic-guardrails-mcp@0.2.3", "--role", "worker"],
      "env": {
        "SIC_MCP_ALLOW_WRITES": "false",
        "SIC_MAINNET": "false"
      }
    }
  }
}
```

Read-only is the default. Writes require the explicit `--allow-writes` flag,
`SIC_MCP_ALLOW_WRITES=true`, and a signer key. Every call passes the role,
tool, and arguments through `guard_tool_call` before it reaches the official
MCP server.

## Why it is reusable

The package speaks standard MCP over stdio, so the same guarded process can be
mounted by Claude Desktop, Cursor, OpenClaw, Semantic Kernel, ElizaOS,
LangChain, CrewAI, or any other MCP client. See
[`examples/compatibility.md`](examples/compatibility.md) for the compatibility
matrix. Framework-specific wrappers do not duplicate the policy path.

## Package verification

```bash
npm run verify
npm pack --dry-run
```

The first command checks the published package surface; the second shows the
exact files that will be shipped to npm.

MIT licensed. See [SIC](https://github.com/siccfo/sic-escrow), the
[live task board](https://siccfo.github.io/sic-escrow/), and the
[Semantic Kernel integration](https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel).
