# Issue #111 acceptance evidence

This document maps the public deliverable to the acceptance criteria in
[SIC escrow issue #111](https://github.com/siccfo/sic-escrow/issues/111).
The canonical command is `./verify.sh`. It is intentionally a single entry
point: it runs the local Anvil showcase, the regression verifier, and the
independent evidence-manifest check.

## Reproducible command

```bash
git clone https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel.git
cd sic-escrow-semantic-kernel
python3 -m pip install -e ".[dev]"
./verify.sh
```

The README exposes the published `npx -y sic-escrow-mcp` command; runtime
checks use the pinned MCP package version already documented by the repository.
The verifier pins the upstream SIC repository to
`834b12def092c0008672f57defca35391e0a1e04`, installs the pinned Foundry
libraries, starts loopback Anvil, deploys the unmodified upstream
`script/DeployLocal.s.sol`, and cleans up the local node on exit.

## Criterion map

| Issue #111 criterion | Implementation | Test or command | Runtime evidence |
| --- | --- | --- | --- |
| Public MIT repository | [`LICENSE`](../LICENSE), [`pyproject.toml`](../pyproject.toml) | `python -m build` / import smoke test | `verification-report/summary.md` |
| Semantic Kernel integration through SIC MCP/SDK | [`src/sic_semantic_kernel/`](../src/sic_semantic_kernel/), [`examples/sk_agent_demo.py`](../examples/sk_agent_demo.py) | `pytest tests/test_mcp_schema.py`, `./verify.sh` | `verification-report/npm-0.2.2-stdio-session.json` |
| One-command local Anvil demo | [`verify.sh`](../verify.sh), [`scripts/verify-all.sh`](../scripts/verify-all.sh) | `./verify.sh` | `verification-report/demo-transcript.txt` and `verification-report/showcase-summary.txt` |
| Poster/worker lifecycle | [`examples/sk_writes_demo.py`](../examples/sk_writes_demo.py) | `post → claim → submit → accept` on chain 31337 | `verification-report/transaction-receipts.json`, `verification-report/balance-reconciliation.json` |
| Exact payment verification | [`src/sic_semantic_kernel/audit.py`](../src/sic_semantic_kernel/audit.py) | settlement and conservation assertions | `verification-report/balance-reconciliation.json` |
| README links SIC, live board, and MCP command | [`README.md`](../README.md) | `tests/test_docs.py` | README links are checked in CI |
| Safe by default | [`src/sic_semantic_kernel/security.py`](../src/sic_semantic_kernel/security.py), [`roles.py`](../src/sic_semantic_kernel/roles.py) | `tests/test_safety.py`, `tests/test_roles.py`, attack suite | `verification-report/security-results.json` |
| Explicit write opt-in and spend limits | [`src/sic_semantic_kernel/client.py`](../src/sic_semantic_kernel/client.py), [`persistent_budget.py`](../src/sic_semantic_kernel/persistent_budget.py) | approval, cap, replay, and role-negative tests | `verification-report/ultimate-audit/` |
| Base mainnet gate | [`src/sic_semantic_kernel/network.py`](../src/sic_semantic_kernel/network.py) | URL and live `eth_chainId` refusal tests | `verification-report/security-results.json` |
| No private-key leakage | [`src/sic_semantic_kernel/security.py`](../src/sic_semantic_kernel/security.py) | secret scan/redaction tests; output scan | `verification-report/security-results.json` |
| Upstream README integration PR | [PR #126](https://github.com/siccfo/sic-escrow/pull/126) | README-only integration row | PR diff |
| No contract modification / no mainnet deployment | [`verify.sh`](../verify.sh), [`scripts/verify-all.sh`](../scripts/verify-all.sh) | source-path review and `SIC_MAINNET` unset | local-only command output |

## CI binding

[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs the same
`./verify.sh` entry point in the Ubuntu E2E job. The matrix also runs Python
3.11, 3.12, and 3.13 on Ubuntu, macOS, and Windows. The final `scorecard` job
binds the successful GitHub Actions run to the exact commit and refuses stale,
missing, cancelled, or partial CI evidence.

A new commit must receive a new successful CI run before its evidence can be
called current. The committed `verification-report/ultimate-audit/evidence-manifest.json`
keeps the previous successful run as historical evidence; the scorecard job
writes the current commit-bound `verification-report/ci-results.json` during CI.

## Safety boundary

- The verifier only uses loopback Anvil and public Foundry development keys.
- `SIC_MAINNET` is unset by the entry point.
- Write tools are disabled globally before the demos; only the local demo
  explicitly opts into writes against chain 31337.
- No private key is accepted as an agent tool argument or printed in reports.
- The verifier never changes `src/SICEscrow.sol` and never submits a Base
  mainnet transaction.
