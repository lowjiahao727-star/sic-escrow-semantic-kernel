# Round-2 security review (AI-assisted, evidence-based)

## Kernel authorization bypass — FOUND and FIXED
- Finding: `MCPStdioPlugin(kernel=self.kernel)` registered 15 raw MCP tools on
  the very Kernel handed to agents. `kernel.invoke()` called those raw functions,
  which execute `session.call_tool()` directly and skip `SicTools.call()`'s
  role/key authorization. Confirmed by source trace (see kernel-authorization.json).
- Fix: the MCP client no longer receives the agent Kernel; `register_with_kernel()`
  builds a ProtectedKernelTools registration with 15 protected wrappers plus a
  FUNCTION_INVOCATION filter that re-authorizes every call.
- Verified: 10 real `kernel.invoke()` tests — Observer/Worker/Poster writes denied
  with zero MCP dispatch; Arbiter resolve allowed; audit events secret-free.

## MCP version pinning
- One constant `version.py::PINNED_MCP_VERSION = 0.1.0`; runtime npx args and
  schema test share it. No unpinned fallback. 6 tests passed.

## Role isolation
- Observer (read-only, no key), Poster, Worker, Arbiter (resolve only).
- Role/key binding enforced before dispatch; unknown role/tool denied.
- README matrix machine-checked against code (3 tests).

## Audit hardening
- Exact hash/receipt counts, unique hashes, non-negative integer base units,
  address validity, distinct parties, chain-read fee snapshot (no default).
- 25 audit tests incl. malicious data; real Anvil audit 14/14 PASS.

## Secret protection
- URL userinfo + sensitive query redacted; client repr hides URL/key; exceptions
  redacted; per-agent key isolation; public tx hashes preserved. 7+5 tests.

## Network protection
- eth_chainId probe (no URL guessing); local 31337/1337, Sepolia 84532,
  Mainnet 8453 with double opt-in; strict http(s) URL. 9+8+10 tests.

## Reliability
- Outcome classification, status-by-hash, explicit NEEDS_RECONCILIATION,
  no blind retry, duplicate-write guards. 17 tests.

## Residual risks
- SIC is unaudited/AI-reviewed only; this integration is AI-assisted, not
  independently audited. Mainnet paths intentionally never exercised.
- No mainnet transaction was sent; only public Anvil dev keys used.
