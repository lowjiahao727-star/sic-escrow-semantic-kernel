# Security evidence (5 core claims, one command each)

Each claim has executable tests and a CI workflow that must be green (strict scorecard included).

| # | Core security claim | Single verification command (from repo root) | Covered code |
|---|---|---|---|
| 1 | **Role matrix fails closed** — observer never writes; worker cannot call `sic_accept`/`sic_post_task`; unknown tools denied; key only forwarded for write-capable roles. | `python3 -m pytest tests/test_roles.py -q` | `src/sic_semantic_kernel/roles.py`, `src/sic_guardrails/roles.py` |
| 2 | **Budget ledger caps spend and never releases UNCERTAIN** — per-tx/cumulative/daily caps enforced; failed, malformed, dry-run, oversized or missing-receipt calls stay `uncertain` / consumed across restarts. | `python3 -m pytest tests/test_persistent_budget.py tests/test_sic_guardrails.py -q` | `src/sic_semantic_kernel/budget.py`, `persistent_budget.py` |
| 3 | **Approval tokens are one-time and scope-bound** — bound to tool + exact params + expiry (+ optional chain/escrow/signer scope); replay or parameter tampering raises `ApprovalError`. | `python3 -m pytest tests/test_approval.py tests/test_f8_f9_f10_audit.py -q` | `src/sic_semantic_kernel/approval.py` |
| 4 | **Live network gate + read-only default** — Base mainnet RPC refused unless `SIC_MAINNET=true`; writes refused unless `allow_writes=True`; `.mcp.json` and ElizaOS adapters fail closed on startup and on call. | `python3 -m pytest tests/test_safety.py tests/test_adapters.py tests/test_docs_claims.py -q` | `src/sic_semantic_kernel/security.py`, `adapters/` |
| 5 | **Settlement receipts are verified on chain** — `status=0x1`, `to==escrow`, tx hash match, matching event log and post-settlement status; tampered/wrong-escrow/wrong-status receipts are rejected. | `python3 -m pytest tests/test_f3_attribution.py tests/test_sic_guardrails.py -q` | `src/sic_semantic_kernel/tools.py`, `src/sic_guardrails` |

## CI run

Strict CI (Ubuntu/macOS/Windows × Python 3.11–3.13 + e2e + strict scorecard C10) runs on every push to `master`: https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel/actions/workflows/ci.yml

Latest verified full-matrix green run: see PR #126 for the exact run URL on the HEAD commit.

## Evidence integrity

`python3 scripts/verify_evidence_manifest.py` recomputes SHA256 for every tracked evidence file against `verification-report/ultimate-audit/evidence-manifest.json`. Older historical audit reports are archived on the [`evidence-archive`](https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel/tree/evidence-archive) branch, not in the reviewer-facing tree.

## 0.2.0 audit hardening — 6 boundary bugs → PoC → fix

Source review of the framework-agnostic layer found six boundary bugs. Each has an attack PoC in `tests/test_audit_regressions.py`:

| # | Bug (before 0.2.0) | Attack PoC (test) | Fix |
|---|---|---|---|
| 1 | Adapters called `guard_tool_call` (which reserved budget) but never committed/released → 1001 non-executed calls locked the budget | `test_adapters_budget_leak_1001_calls` (langchain / crewai / elizaos) | adapters route through `run_guarded(...)`; descriptor-only result is explicitly `not_broadcast` → reservation released |
| 2 | No end-to-end lifecycle: an unknown outcome could leak the reservation or be released | `test_run_guarded_unknown_marks_uncertain_never_released`, `test_run_guarded_commits_only_on_verified_receipt` | `run_guarded`: commit only on a 0x1 receipt that passes `verify_settlement`; release only on explicit `NOT_BROADCAST`/dry-run/no-tx; anything else → `mark_uncertain` (never released) |
| 3 | `mainnet_authorized=False` was accepted but never enforced; `SIC_MAINNET=1` bypassed it | `test_mainnet_authorized_false_rejected` | `assert_rpc_allowed(rpc_url, mainnet_authorized=...)`: an explicit `False` always refuses a non-local RPC; `GuardPolicy.rpc_url` wires it into `guard_tool_call`; adapters pass the policy flag |
| 4 | `verify_settlement` matched the task id as a substring anywhere in topics → a forged topic0 passed | `test_verify_settlement_rejects_forged_topic` | strict escrow-log match: `topic0 == keccak256(event signature)`, indexed `taskId` (topic1) exact |
| 5 | `verify_settlement` ignored the event signature and the amount | `test_verify_settlement_rejects_wrong_event_signature_and_amount` | `event`/`events` signature required for event matching; `amount_base` (+ `worker_share_bps` for resolve) checked against event data words |
| 6 | MCP proxy opened a new `npx -y sic-escrow-mcp` upstream session for every tools/list and tools/call | `test_proxy_reuses_upstream_session` | `sic_guardrails_mcp/upstream.py`: one persistent `ClientSession` in a dedicated task, requests serialized through a queue; spawned once |

End-to-end: `test_proxy_allow_writes_real_anvil_accepted` drives the guarded proxy with `--allow-writes` on local Anvil (post → claim → submit → accept) and asserts the on-chain task status is `Accepted`.

Run them: `python3 -m pytest tests/test_audit_regressions.py -q`

## 0.2.1 residual fixes — 4 more boundary bugs → PoC → fix

| # | Bug (before 0.2.1) | Attack PoC (test) | Fix |
|---|---|---|---|
| 7 | Adapters only returned a `not_broadcast` descriptor instead of really calling `sic-escrow-mcp` | `test_adapter_real_anvil_flow_commits_budget` (local Anvil post → claim → submit → accept; `spent_base` == 1 USDC exactly, not never-broadcast) | `sic_guardrails/mcp_call.py`: real MCP stdio call, JSON text parsed to dict, `run_guarded(..., expected=...)` commits on a verified receipt; adapters pass `escrow/usdc/private_key` |
| 8 | MCP proxy trusted inherited `SIC_MCP_ALLOW_WRITES` and had no budget settlement | `test_proxy_forces_child_allow_writes_from_cli`, `test_proxy_allow_writes_real_anvil_accepted` (real broadcast, `dryRun=false`) | child env forces `SIC_MCP_ALLOW_WRITES` from `--allow-writes`; `call_tool` uses `run_guarded` with optional `SIC_MCP_MAX_TASK_USDC` budget; JSON parsed to dict; `res.isError` → raise → uncertain; isError preserved to the client |
| 9 | `verify_settlement` allowed arbitrary topic0 when no `event` was passed | `test_verify_settlement_requires_event_signature_when_task_given` | task_id/amount without explicit `event` → `VerificationResult(False, "settlement event signature required")`; no event at all → default 5-event whitelist (`SETTLEMENT_EVENT_SIGNATURES`) |
| 10 | `guard_tool_call` accepted `amount` + `amountUsdc` together; `usdc_to_base` accepted `1e3`; mainnet gate skipped when policy had no rpc_url | `test_guard_tool_call_rejects_amount_and_amountusdc_together`, `test_usdc_to_base_rejects_scientific_notation`, `test_mainnet_authorized_false_via_env_rpc` | both amounts → `ValueError`; strict `^\d+(\.\d{1,6})?$`; `rpc_url = p.rpc_url or SIC_RPC_URL` env fallback with `mainnet_authorized=False` refusing non-local RPC |

Run them: `python3 -m pytest tests/test_audit_regressions.py -q`

## 0.2.2 residual fixes — 8 boundary bugs → PoC → fix

| # | Bug (before 0.2.2) | Attack PoC (test) | Fix |
|---|---|---|---|
| 11 | Proxy passed a coroutine to sync `run_guarded` with no `expected` → every real tx recorded as `uncertain`, `spent_base=0` | `test_proxy_budget_spent_exact_and_uncertain_zero`, `test_proxy_real_anvil_budget_spent_exact` | `run_guarded_async` awaits `forward_fn()`; proxy uses `await run_guarded_async(..., expected=expected_for(...))` with `receipt_fetcher` + `rpc_url`; local Anvil 5 USDC post → `spent_base=5_000_000`, `uncertain=0` |
| 12 | Proxy used per-tx limit as cumulative limit and in-memory ledger (reset on restart) | `test_proxy_persistent_budget_survives_restart` | `SIC_MCP_MAX_TASK_USDC` = per-tx, `SIC_GUARDRAILS_MAX_TOTAL_USDC` = cumulative; `PersistentBudgetLedger` with `SIC_GUARDRAILS_JOURNAL` / `SIC_GUARDRAILS_JOURNAL_KEY` |
| 13 | `guard_tool_call` accepted int `amount`, numeric `amountUsdc`, floats; upstream requires strict decimal strings | `test_amount_and_amountusdc_type_rules` | `_validated_amount_base` aligns with upstream `parseAmount` (`^[1-9]\d*$` for `amount`, decimal string ≤6 dp for `amountUsdc`) |
| 14 | Adapter spawned a fresh `npx` child per call | `test_proxy_reuses_upstream_session` (same pattern) | `mcp_call.py` pool keyed by `(rpc_url, role, allow_writes)`; one persistent `ClientSession` per key, queue-serialized, `close_mcp_pool()` at exit |
| 15 | `guard_tool_call` public API leaked reservations; `GuardPolicy.approval_token` ignored | `test_guard_policy_approval_token_respected` | docstring marks low-level primitive and promotes `run_guarded`; `supplied_token = params.pop("approval_token", None) or p.approval_token` |
| 16 | Full `os.environ` inherited by child; `SIC_PRIVATE_KEY` leaked to observer role | `test_mcp_call_env_whitelist_and_role_key_isolation`, `test_proxy_observer_no_key_and_no_host_env` | strict env whitelist in `mcp_call.py` and `__main__.py`; key only for `allow_writes=True` and `role in KEY_BEARING_ROLES` |
| 17 | `verify_settlement({})` defaulted to settlement-only events → `TaskPosted`/`TaskClaimed` wrongly marked uncertain | `test_run_guarded_without_expected_commits_post_and_claim` | `_classify_forward_result` derives `event` from `WRITE_TOOL_EVENTS[tool]` when the caller omits it |
| 18 | Adapter `ok: False` returned raw `str(exc)` → private key / RPC key leak | `test_adapter_error_redacts_private_key` | `redact(str(exc), secrets=(key,) if key else ())` in all 3 adapters |

Run them: `python3 -m pytest tests/test_audit_regressions.py -q`
