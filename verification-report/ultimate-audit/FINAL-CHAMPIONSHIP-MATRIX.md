# Final 11-dimension competitive matrix (evidence-based)

| Dimension | Ours | Strongest competitor | Evidence | Our gap |
|---|---|---|---|---|
| Security design | frozen config, 4 roles, NoRedirect, redaction, MCP result classification, 5 hostile-review fixes | ElizaOS `src/guards/*` | ours `client.py::frozen_config`, `tools.py`, `approval.py` | ElizaOS standard plugin contract; ours redaction masks known/keyword secrets |
| Budget control | PersistentBudgetLedger: per-tx/cumulative/daily/rate/approval, UNCERTAIN exposure, consumed_uncertain_base, settlement tools read authoritative task.amount | ElizaOS `spend.ts` JSONL+lock | ours `budget.py`, `persistent_budget.py`, `tools.py` | none — ours covers ElizaOS missing-amount bypass |
| Approval mechanism | HMAC+nonce+TTL+tool/param digest+durable one-time consume+fail-closed journal | ElizaOS/n8n/PydanticAI: no equivalent | ours `approval.py`, `test_approval_cross_process.py` | single-machine flock; multi-host needs distributed store |
| Concurrency | threading.Lock+flock/msvcrt+incremental replay under lock | ElizaOS 2-tracker concurrent test | ours `test_persistent_budget.py`, `test_approval_cross_process.py` | none evidenced |
| Exception recovery | TxLifecycle explicit states, UNCERTAIN never released, torn-tail truncate+fsync | ElizaOS crash-restart test | ours `budget.py`, `approval.py`, `recovery_fault_demo.py` 6/6 | tx-recovery journal in-memory across process restarts |
| Real Anvil E2E | sk_agent_demo 4 real kernel.invoke, sk_edge_demo 8 real kernel.invoke, lifecycle 7/7, CI e2e runs showcase.sh | n8n CI 50754607175; LangGraph CI 50785902855 | ours `verification-report/ultimate/sk-*-execution.json` | ElizaOS edge demo narrative+SVG |
| Agent integration | SK protected kernel functions, two independent Agents + arbiter, deterministic mode | ElizaOS Plugin/Service/Action; PydanticAI two Agent+MCPToolset | ours `kernel_guard.py`, `sk_agent_demo.py` | real-model mode NOT RUN |
| Install experience | pip install -e ".[dev]" + showcase.sh auto-clone/pin + wheel/sdist clean install | PydanticAI run_demo.sh; LlamaIndex Release wheel | ours `REPRODUCE.md`, `CHAMPIONSHIP-SHOWCASE.md` | PydanticAI/LlamaIndex downloadable wheel (owner-gated) |
| CI reliability | 3OS×3Python + lint/mypy/tests/schema/scorecard + real Anvil e2e job | 5 competitors latest CI all success | ours `.github/workflows/ci.yml`; run 51077541325 overall failure | **biggest gap**: visible red CI (macOS 3.13 CANCELLED steps=0); fix NOT VERIFIED without push |
| Documentation | README quick-start + CHAMPIONSHIP-SHOWCASE + SECURITY + REPRODUCE, synced to 422 tests | ElizaOS docs+SVG; LlamaIndex API docs | ours `README.md:1-40` | ElizaOS demo narrative more productized; PR #126 stale (owner-gated) |
| Maintainability | 24 modules, ruff/mypy clean, single dispatch gate, evidence verifier, baseline tag | ElizaOS modular guards/actions | ours `src/sic_semantic_kernel/` | no published Release |

## F1–F7 hostile-review remediation (post-db4bf225)

Independent hostile review found 6 CONFIRMED PoC issues (F1–F7) on fe3443e1
(source identical to db4bf225). All fixed with executable regression tests:
- F1 [HIGH] ApprovalManager immutable __slots__ + read-only store/secret;
  verification uses authoritative frozen config secret (`test_f1_approval_manager_immutable_and_authoritative_secret`).
- F2 [MEDIUM] `parse_json_tool` strict single JSON object (no non-dict, no
  multi-document/trailing prose); all parse failures settle reservation as UNCERTAIN
  (`tests/test_f2_f7_regressions.py`).
- F3 [MEDIUM] settlement budget independent of approval branch + strict amount
  type/range + post-settlement reconciliation (TOCTOU → UNCERTAIN, never commit)
  (`test_f3_settlement_toctou_marks_uncertain`).
- F4 [MEDIUM] scorecard exits non-zero on NOT VERIFIED/NOT RUN/integrity failure
  (`test_f4_scorecard_rejects_not_verified_and_bad_integrity`).
- F5 [LOW] refusal/injection keyword scan restricted to structured error fields
  (legal business text no longer rejected) (`test_f5_legal_spec_with_refusal_word_not_rejected`).
- F6 [LOW] `audit_settlement` empty receipts no longer reports all_receipts_success
  (`test_f6_empty_receipts_not_all_success`).
- F7 [INFO] SECURITY.md and tool-budget-policy.md synced to TxLifecycle,
  durable budget/approval, nonce-bound approval tokens.

Regression: 422 passed; Ruff/Mypy clean; old 5 High PoCs re-verified.

## CI evidence update (post-push)

- Pushed HEAD `30757ac7` run `51270351554`: **GREEN** — 9 matrix jobs
  (ubuntu-latest, macos-15-intel, windows-latest × Python 3.11-3.13), the
  real-Anvil e2e job, and the strict `scorecard` job all success.
- The strict `scorecard` job binds live Actions evidence
  (`scripts/bind_ci_evidence.py`) and runs `scorecard` with C10 PASS
  (`scorecard: 10/10 PASS` in the job log).
- `macos-15-intel` replaces `macos-latest` (arm64 hosted capacity cancellations:
  "The job was not acquired by Runner of type hosted even after multiple attempts").
- Windows fixes found by CI: POSIX-only `fcntl` mypy ignores; `.as_posix()`
  evidence paths; `.gitattributes '* -text'` for byte-identical SHA256.
