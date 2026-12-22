# Final Independent Review (HEAD (run `git rev-parse HEAD` / `git rev-parse HEAD^{tree}` for exact binding))

## 1. Finding count reconciliation
Summary previously said "2 Critical / 5 High / 4 Medium"; the table has
**1 Critical / 5 High / 5 Medium** (11 rows). Cause: manual counting error —
UNCERTAIN overspend counted as Critical while a Medium row was mis-tallied as
Critical. Table is authoritative; CHAMPIONSHIP-AUDIT.md corrected.

## 2. Static approval token — real attack PoCs (CONFIRMED HIGH, FIXED)
Before: static shared string accepted for any operation, repeatable, no expiry.
PoCs (tests/test_approval_attacks.py): replay, cross-tool, cross-param, expired,
static-secret-as-token — all 5 succeeded before fix.
Fix: `approval.py::ApprovalManager` HMAC-signed `(expiry, tool, canonical
parameter digest)`, one-time consumption via `_used` set, TTL enforcement.
After: 5/5 attacks rejected; legitimate first use succeeds, token never
forwarded to MCP. Single canonical ApprovalError class.

## 3. `_frozen` replacement threat model
`client._frozen` is a Python private attribute replaceable only by code with
direct in-process object reference (equivalent to arbitrary code execution).
Public API never writes it; all public field mutations are ignored. Normal
plugin/Agent/prompt-injection callers CANNOT reach it. Verdict: ACCEPTED RISK
(not a normal-caller vulnerability). See frozen-threat-model.md.

## 4 & 5. UNCERTAIN budget + cross-process persistence (CONFIRMED CRITICAL, FIXED)
- UNCERTAIN exposure now counts against effective risk budget in reserve().
- Explicit TxLifecycle enum replaces `"0x"+len` inference.
- `persistent_budget.py::PersistentBudgetLedger`: append-only JSONL, fsync per
  event, cross-process flock/msvcrt lock, incremental replay under lock,
  crash-truncated trailing line ignored, event_id dedup.
- Tests (tests/test_persistent_budget.py 4/4): reserve/commit restart,
  UNCERTAIN restart still blocks spend, truncated line ignored, 6-process
  concurrent reserve -> exactly 1 OK / 5 DENIED.

## 6. SK plugin real Anvil edge lifecycle (VERIFIED)
examples/sk_edge_demo.py: 8 real kernel.invoke calls across 3 SK Kernels
(poster/worker/arbiter), dispute->resolve 60/40, cancel, refund after deadline;
all receipts 0x1, balances integer, escrow 0. No fake MCP. Result
verification-report/ultimate/sk-edge-execution.json: PASS.

## 7. macOS 3.13 CI CANCELLED root cause
GitHub API for runs 51077541325 / 51074049809: job created & "started" at
same timestamp, completed 15 min later with steps=0 — GitHub macOS runner
queue timeout before any step ran (infrastructure, not code). Run 51050250509
had macOS 3.13 success in 3 min with same code. Workflow fix: added
`concurrency` group (cancel-in-progress) + `timeout-minutes: 20`. EFFECTIVENESS
NOT VERIFIED locally (requires push; not permitted). Honest status: CANCELLED
NOT PASS; not hidden via continue-on-error.

## 8. Full regression
291 passed; ruff clean; mypy clean (24 modules); wheel+sdist PASS;
SK edge PASS; approval attacks 5/5 PASS; persistent budget 4/4 PASS.

## 9. Evidence binding
Exact binding: `git rev-parse HEAD` and `git rev-parse HEAD^{tree}` at this commit. Remote CI run for this exact HEAD: NOT RUN (no push).
Last verified remote run 51077541325 corresponds to 2ce1a0f7 (e2e + 9 jobs
success, macOS 3.13 CANCELLED, overall failure).

## Remaining risks
- Cross-process approval token consumption (in-memory `_used` set; reset on
  restart) — NOT cross-process persistent.
- Static approval secret rotation manual.
- CI macOS queue cancellation (GitHub infrastructure).
- 15 showcase checks are unit/fake-MCP, not real chain attacks.
- No third-party audit; no mainnet.
