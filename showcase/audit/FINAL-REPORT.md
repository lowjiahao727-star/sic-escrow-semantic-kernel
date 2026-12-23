# Ultimate Competitive Upgrade — Final Honest Report

HEAD: 74887d4470a9da044253b21d88616fb692efeb62 | CI run: 51050250509 | AI-assisted, NOT third-party audited.

## 1. Audit
3 independent subagents + own verification: 28 confirmed findings recorded in
audit-summary.json / audit-findings-part{1,2,3}.json.

## 2. Confirmed bugs fixed (with regression tests)
- HIGH kernel_guard authorization drift -> reads frozen config (test added)
- HIGH prompt-injection helpers never enforced -> require_approval wired into write boundary
- HIGH key-resolution inconsistency -> single resolve_key()
- HIGH .gitignored secrets -> .env/*.key ignored, .env.example preserved (2 tests)
- HIGH C10 static CI config as evidence -> requires commit-bound real CI run; cancelled/failure rejected
- HIGH budget control NOT IMPLEMENTED -> budget.py (single/cumulative/daily/reserve/approval, 7 tests)
- HIGH recovery state no cross-process persistence -> ACCEPTED RISK (documented, not claimed fixed)
- MEDIUM address/hash $ -> \Z; RPC read 1MiB cap; wire dropped metadata; evidence validator rejects cancelled
- C1/C2 MCP error-format drift -> structured classification + on-chain state (from prior round)

## 3. New capabilities verified
- lifecycle_demo.py: 7/7 real Anvil (postAndAssign/submit/accept/cancel/dispute/resolve) + balances
- sk_agent_demo.py: 4 real kernel.invoke calls + audit events + tx; real-model mode NOT RUN
- budget.py: 7 tests (per-tx/cumulative/daily/approval/concurrent/integer/audit)
- package build: wheel + sdist PASS; clean install path documented

## 4. Test results
262 passed; Ruff clean; Mypy clean (22 modules); scorecard 9/10 PASS (C10 NOT VERIFIED by design).

## 5. CI (run 51050250509)
e2e: SUCCESS (11-stage showcase). test jobs: Ubuntu 3.11/3.12/3.13 SUCCESS,
Windows 3.11/3.12/3.13 SUCCESS, macOS 3.12/3.13 SUCCESS, macOS 3.11 QUEUED (NOT VERIFIED).
Overall run conclusion pending on GitHub due to queued job — NOT claimed green.

## 6. Remaining NOT VERIFIED / ACCEPTED RISK
- Cross-process recovery journal (not implemented)
- Real-model Agent mode (NOT RUN)
- DNS rebinding strong guarantee (chain re-probe is defense-in-depth only)
- 15 security-showcase scenarios are unit/fake-MCP checks, NOT real on-chain attacks (honest layer)
- macOS 3.11 CI job queued; mainnet/fund/private-key paths never exercised
- competitors runtime not independently executed; no rank claimed

## 7. Verdict
No known unresolved CRITICAL issue. Security architecture hardened, real Anvil
lifecycle and SK Agent execution verified. Submission readiness: technically
credible with documented limitations; final result determined by judges.


## Final security hardening (HEAD 686d31b6c543f9081a5cd094c3820e688b0152a0)
- PHASE 1: unified frozen authorization source (`client.frozen_config()`),
  used by kernel_guard, protected kernel functions, tools.call_tool and dispatch.
  Audit events record the frozen role. Not connected / incomplete config fail closed.
- PHASE 2: budget reservation lifecycle (reserve/commit/release/mark_uncertain),
  broadcast-loss uncertainty never releases; unknown/duplicate commit/release rejected.
- PHASE 3: exact Decimal USDC 6-decimal parsing; rejects NaN/Inf/negative/zero/
  scientific notation/>6 decimals/whitespace; integer base units only.
- PHASE 4: 15-tool classification documented in tool-budget-policy.md.
- PHASE 5: 10 real dispatch-boundary tests in tests/test_final_hardening.py.
- Test results: 273 passed; Ruff clean; Mypy clean (22 modules); wheel+sdist PASS.
- CI run 51050250509: macOS 3.11 CANCELLED (NOT PASS); post-fix CI pending.
- NOT VERIFIED: cross-process recovery/budget persistence, real-model Agent,
  DNS rebinding strong guarantee, mainnet, third-party audit.

## Final CI (run 51074049809, HEAD 1400a80249a8c0e4c602a37059451348c1d16d38)
e2e SUCCESS. Ubuntu/Windows x 3.11-3.13 SUCCESS, macOS 3.11/3.12 SUCCESS, macOS 3.13 CANCELLED (NOT PASS, GitHub runner). Overall run marked failure solely by the cancelled job; not claimed green.
