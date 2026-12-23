# Clean-environment reproduction (Championship Sprint)

> AI-assisted project. All values below come from real local executions on the
> stated commit. NOT an independent third-party audit. No mainnet transaction.

## Recorded environment

| Item | Value |
| --- | --- |
| Local HEAD (unpushed at time of writing) | `8cf361ce8b153897eac6a754f2ef6389dd58e4fb` (run `git rev-parse HEAD` after checkout) |
| Last pushed remote HEAD | `2ce1a0f7d17f5e0c96976c8093f9cae6e301e1c8` |
| Python | 3.11 / 3.12 / 3.13 (CI matrix); local 3.12 |
| semantic-kernel | `==1.48.0` (pinned) |
| Node.js | v24.22.1 (requirement: 20+) |
| Foundry (anvil/forge) | 1.11.0 |
| SIC upstream | commit `834b12def092c0008672f57defca35391e0a1e04` |
| sic-escrow-mcp | pinned `0.1.0` (shared by runtime + schema test) |

## One command from a clean machine

```bash
git clone https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel.git
cd sic-escrow-semantic-kernel
python3 -m pip install -e ".[dev]"
curl -L https://foundry.paradigm.xyz | bash && source ~/.bashrc && foundryup

# The demo auto-clones and pins siccfo/sic-escrow to 834b12de (SIC_REPO defaults
# to ../sic-escrow); npx fetches sic-escrow-mcp@0.1.0 at runtime. No manual
# checkout of upstream is needed.
./scripts/showcase.sh
```

`showcase.sh` exits non-zero on any failing stage; no mainnet transaction is
ever sent, and only public Anvil dev keys are used.

## Real local outputs (HEAD 8cf361ce)

| Command | Real output | Exit code |
| --- | --- | --- |
| `python3 -m pytest tests/ -q --tb=no` | `413 passed` | 0 |
| `python3 -m ruff check src/ tests/ examples/` | `All checks passed!` | 0 |
| `python3 -m mypy src/sic_semantic_kernel --ignore-missing-imports` | `Success: no issues found in 24 source files` | 0 |
| `python3 -m build` | `Successfully built ...whl and ...tar.gz` | 0 |
| clean venv `pip install wheel` | `WHEEL INSTALL OK 0.1.0` | 0 |
| `python3 examples/sk_agent_demo.py` | `SK_AGENT: PASS` (4 real `kernel.invoke`, real USDC deltas) | 0 |
| `python3 examples/sk_edge_demo.py` | `SK_EDGE: PASS` (8 real `kernel.invoke`: dispute/resolve/cancel/refund) | 0 |
| `python3 examples/security_showcase.py` | `SECURITY_SHOWCASE: 15/15 PASS` (unit/fake-MCP checks) | 0 |
| `python3 examples/concurrency_demo.py` | `CONCURRENCY: 5/5 PASS` | 0 |
| `python3 examples/recovery_fault_demo.py` | `RECOVERY: 6/6 PASS` | 0 |
| `python3 scripts/verify_evidence_manifest.py` | `ok: true` (91 evidence files, SHA256 verified) | 0 |

## CI status (honest)

- Run `51270351554` (HEAD `30757ac7`): **success** — 9 matrix jobs
  (`ubuntu-latest`, `macos-15-intel`, `windows-latest` x Python 3.11/3.12/3.13),
  the real-Anvil `e2e` job and the strict `scorecard` job all success.
- The strict `scorecard` job (`needs: [test, e2e]`) reads the live Actions API
  via `scripts/bind_ci_evidence.py`, writes `verification-report/ci-results.json`,
  and runs the strict scorecard (C10 PASS). Local scripts use
  `--allow-not-verified` (still fail on FAIL or failing tests).
- `macos-15-intel` is used because GitHub-hosted arm64 macOS runners were
  cancelled before acquisition (`The job was not acquired by Runner ... after
  multiple attempts`). Matrix stays 3 OS x 3 Python.
- Cancelled / queued / skipped jobs are never counted as PASS (see
  `scripts/verify_evidence_manifest.py` and `scorecard.py` C10).
