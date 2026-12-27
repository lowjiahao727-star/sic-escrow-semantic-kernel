# Clean-clone acceptance proof — 2026-12-27

This is an independent clean-clone run of the public repository, separate from the developer working tree.

## Reproduction

```bash
git clone https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel.git
cd sic-escrow-semantic-kernel
./verify.sh
```

- Repository HEAD: `96625d79ba89cc2cf749b8e91ad283aa8b6727bc`
- Python: `3.12.15`
- Node: `v24.22.1`
- Foundry: `forge/anvil 1.11.0`
- `SIC_MAINNET`: unset
- Chain: local Anvil `31337`
- Mainnet transactions: none

## Observed results

The run produced these machine-visible markers:

```text
470 passed, 10 warnings in 208.75s
SK_WRITES_PASS: post/claim/submit/accept all issued through Semantic Kernel MCP tools
SETTLE_PASS
AUDIT_PASS
SK_AGENT: PASS
SK_EDGE: PASS
REAL_MCP_E2E: PASS
CONCURRENCY: 5/5 PASS
RECOVERY: 6/6 PASS
SHOWCASE_PASS — all stages executed locally; no mainnet transaction was sent.
VERIFY_ALL_PASS — all checks executed on local Anvil; no mainnet transaction was sent.
CANONICAL_VERIFY_PASS — local Anvil lifecycle, safety checks, regression suite, and evidence integrity passed.
```

Settlement reconciliation in the same run:

- Poster: `-1.000000 USDC`
- Worker: `+0.995000 USDC`
- Fee recipient: `+0.005000 USDC`
- Escrow: `0.000000 USDC`
- All receipts: successful

The framework-native path exercised `kernel.invoke` for `sic_post_task`, `sic_claim`, `sic_submit`, and `sic_accept`. The edge run also covered dispute/resolve, cancel, refund, finalize, self-claim rejection, early-accept rejection, and invalid-state rejection.

## CI binding

The local run intentionally reports `9/10 PASS` because C10 is a remote-CI criterion and cannot be proven by a local clone. C10 is independently attested by the green [CI run 52095671054](https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel/actions/runs/52095671054) on the evidence source commit above. No local scorecard output is relabeled as 10/10.

## Transcript fingerprint

The complete raw transcript from this run was retained locally while preparing this packet:

- Bytes: `12889`
- SHA-256: `ef7184f0b101899a9f9a42138540dde25ddaf145482dfeaef9c57a757ab538b1`

The public repository remains the authoritative reproduction source; the fingerprint lets a reviewer distinguish this exact run from later reruns.

## Run history and limits

- One preliminary wrapper attempt exited before verification because this environment does not provide `/usr/bin/time`; it did not produce a test result. The successful run used only shell built-ins and the repository command.
- The long foreground invocation was interrupted by the harness while still running; the background rerun completed and produced all markers listed above.
- CI run `52095671054` first hit a macOS verification-artifact upload timeout; its rerun completed green. This is retained as CI history rather than hidden as a code failure.

This proves the public local-Anvil path, Semantic Kernel-native invocation, MCP stdio integration, settlement reconciliation, safety/negative cases, concurrency, recovery, and evidence integrity. It does not claim a Base mainnet transaction or an independent security audit, neither of which is required for the issue's mandatory acceptance path.
