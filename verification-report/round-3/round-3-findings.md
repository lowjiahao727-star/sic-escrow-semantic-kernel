# Round-3 independent findings (AI-assisted; evidence-based)

1. agents.py repr leaked the full rpc_url (with api_key/token) — CONFIRMED on
   baseline HEAD, FIXED in working tree via redact_url (test added).
2. client._mcp_checked() returned the raw MCP plugin, allowing direct raw
   tool dispatch bypass — CONFIRMED, FIXED with a guarded proxy that re-checks
   role/key on every call (12 kernel-auth tests, 2 new bypass tests).
3. Receipt None was treated as FAILED — CONFIRMED, FIXED to tri-state
   (CONFIRMED/FAILED/NEEDS_RECONCILIATION); timeout/error/malformed also map
   to NEEDS_RECONCILIATION (9 tests).
4. Audit accepted bool task_id and non-bool receipts — CONFIRMED, FIXED with
   strict type checks (29 audit tests).
5. scorecard.py did not call evidence.py — CONFIRMED, FIXED: integrated_evaluate
   runs the suite, validates commit binding + SHA256, and assigns explicit
   PASS/FAIL/NOT VERIFIED/NOT RUN (7 integration tests).
6. Independent Kernel review: no raw tool registered on the agent Kernel;
   filter covers kernel.invoke / direct invoke / agent auto-tools; no role
   confusion in concurrent calls; tool name cannot be redirected via args.
Residual: the Python-private `client._mcp` field is reachable by intentional
introspection; all public/Agent APIs are guarded (documented, not hidden).
