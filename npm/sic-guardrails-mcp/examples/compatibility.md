# MCP-native compatibility

`sic-guardrails-mcp` speaks standard MCP over stdio. One guarded process can be
mounted by different agent hosts; framework-specific wrappers are optional, not
required.

| Consumer | Integration path | Repository evidence |
| --- | --- | --- |
| Claude Desktop / Cursor / OpenClaw | `mcpServers` JSON configuration | `adapters/claude-cursor/`, `adapters/openclaw/` |
| Semantic Kernel | Python plugin invokes the same guarded MCP surface | `src/sic_semantic_kernel/` |
| ElizaOS / LangChain / CrewAI | Thin tools call `guard_tool_call` and the same MCP server | `adapters/elizaos/`, `adapters/langchain/`, `adapters/crewai/` |
| Any MCP client | Spawn `npx -y sic-guardrails-mcp@0.2.3` over stdio | This package |

The compatibility promise is protocol-level reuse: role isolation, read-only
defaults, spend limits, approvals and settlement verification stay in one
policy path instead of being reimplemented once per framework.
