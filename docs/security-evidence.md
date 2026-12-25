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
