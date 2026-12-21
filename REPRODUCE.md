# Clean-environment reproduction (First-Place Sprint)

> AI-assisted project. All values below were captured from a real execution on
> the recorded commit. This is NOT an independent third-party audit.

## Recorded environment

| Item | Value |
| --- | --- |
| Project commit | `d95294ab95531178b6768cc2f0279f497f0f0154` |
| Python | 3.12.15 (CI matrix: 3.11 / 3.12 / 3.13) |
| semantic-kernel | 1.48.0 |
| Node.js | v24.22.1 (requirement: 20+) |
| Foundry (anvil/forge) | 1.11.0 |
| SIC upstream | commit `834b12def092c0008672f57defca35391e0a1e04` |
| sic-escrow-mcp | pinned `0.1.0` (shared by runtime + schema test) |

## From a clean machine

```bash
git clone https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel.git
cd sic-escrow-semantic-kernel
git checkout d95294ab95531178b6768cc2f0279f497f0f0154

python3 -m pip install -e ".[dev]"      # semantic-kernel, pytest, ruff, mypy
curl -L https://foundry.paradigm.xyz | bash && source ~/.bashrc && foundryup
git clone https://github.com/siccfo/sic-escrow.git ../sic-escrow
cd ../sic-escrow && git checkout 834b12def092c0008672f57defca35391e0a1e04
cd ../sic-escrow-semantic-kernel

# Node 20+ must be on PATH; npx fetches sic-escrow-mcp@0.1.0 at runtime.
```

## Commands and real outputs (captured)

| Command | Real output | Exit code |
| --- | --- | --- |
| `python3 -m pytest tests/ -q --tb=no` | `213 passed in 16.91s` | 0 |
| `python3 -m ruff check src/ tests/` | `All checks passed!` | 0 |
| `python3 -m mypy src/sic_semantic_kernel --ignore-missing-imports` | `Success: no issues found in 19 source files` | 0 |
| `python3 examples/security_showcase.py` | `SECURITY_SHOWCASE: 5/5 PASS` | 0 |
| `python3 examples/sk_writes_demo.py --execute` | `SK_WRITES_PASS` (post→claim→submit→accept, 4 tx) | 0 |
| `python3 examples/audit_demo.py --execute` | `Overall: PASS`, `AUDIT_PASS`, `RECEIPTS_OK: True` | 0 |
| `python3 -m sic_semantic_kernel.scorecard` | `scorecard: 10/10 PASS` | 0 |
| `./scripts/showcase.sh` | `SHOWCASE_PASS — all stages executed locally; no mainnet transaction was sent.` | 0 |
| `bash scripts/verify-all.sh` | `VERIFY_ALL_PASS` | 0 |

The full captured showcase output is in `verification-report/showcase-summary.txt`;
the structured 5-attack evidence is in `verification-report/showcase.json`.

## One command

```bash
./scripts/showcase.sh
```

It runs: environment check → tests → lint/type → 5 security attacks → local
Anvil two-agent lifecycle → independent settlement audit → evidence-driven
scorecard. On any failure it exits non-zero (the script uses `set -euo pipefail`).
`SIC_MAINNET` is unset; no mainnet transaction is ever sent.

## Cleanup / failure notes

- Anvil processes are started by each demo and terminated in their `finally`
  blocks; `verify-all.sh` additionally kills any leftover Anvil on its port.
- The temporary SDK script used by `two_agent_demo.py` is removed in `finally`;
  no lasting change to the upstream SIC checkout.
- If `npx` cannot fetch the pinned MCP package, the demo fails loudly (no
  floating "latest" fallback).
