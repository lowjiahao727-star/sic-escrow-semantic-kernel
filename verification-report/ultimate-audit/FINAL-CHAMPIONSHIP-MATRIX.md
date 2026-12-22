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
| Documentation | README quick-start + CHAMPIONSHIP-SHOWCASE + SECURITY + REPRODUCE, synced to 313 tests | ElizaOS docs+SVG; LlamaIndex API docs | ours `README.md:1-40` | ElizaOS demo narrative more productized; PR #126 stale (owner-gated) |
| Maintainability | 24 modules, ruff/mypy clean, single dispatch gate, evidence verifier, baseline tag | ElizaOS modular guards/actions | ours `src/sic_semantic_kernel/` | no published Release |
