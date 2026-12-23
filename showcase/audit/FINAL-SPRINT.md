# Final Sprint Report (submission readiness)

## 1. Approval token cross-process replay — FIXED & VERIFIED
Before: `ApprovalManager._used` in-memory set; restart allowed replay.
After: `ConsumptionStore` protocol + `FileConsumptionStore` (append-only JSONL,
OS flock/msvcrt, fsync, crash-truncated line ignored, event_id/sha256 token_id
only — never stores token plaintext), replaceable for multi-machine Redis/SQL.
Ordering: budget.reserve() BEFORE approval.verify_and_consume(); on approval
failure the reservation is released (no orphan hold); if budget reserve fails,
approval is never consumed. Constant-time HMAC compare; TTL + tool + canonical
parameter digest binding.
PoC tests (tests/test_approval_cross_process.py, 7/7 PASS through real
call_tool): process1 consumes -> process2 denied; restart denied;
6-process simultaneous -> exactly 1 OK / 5 DENIED; cross-tool/param/expired
denied; journal write failure fails closed; corrupt journal ignored; token
absent from journal.

## 2. Evidence manifest self-reference — FIXED & VERIFIED
Before: `commit_sha: "git rev-parse HEAD (this commit)"` placeholder +
self-referential SHA chase across amend.
After: `bundle_tree_sha` = SHA256 of sorted (path:sha256) over 90 evidence
files excluding the manifest; stable under amend. External CI attestation
binds full commit SHA (NOT RUN here — no push). CANCELLED/QUEUED jobs are
explicitly NOT PASS. Independent verifier `scripts/verify_evidence_manifest.py`
(4/4 tests) checks existence, SHA256, duplicates, unregistered files, bundle
hash, and rejects CANCELLED as PASS.

## 3. Full validation
- pytest: 302 passed
- ruff: All checks passed
- mypy: Success (24 modules)
- build: wheel + sdist PASS
- wheel clean venv install: PASS (import + PINNED_MCP_VERSION=0.1.0)
- SK Agent: PASS | SK Edge (dispute/resolve/cancel/refund): PASS
- Security Showcase: 15/15 PASS
- Evidence verifier: ok=true, 90 files

## 4. Remaining risks
- FileConsumptionStore is single-machine (POSIX/Windows local lock only);
  multi-host deployment requires a distributed ConsumptionStore (interface ready).
- CI for final HEAD: NOT RUN (no push). Last remote run 51077541325
  (2ce1a0f7): e2e + 9 jobs success, macOS 3.13 CANCELLED (NOT PASS).
- Approval secret rotation manual; 15 showcase checks are unit/fake-MCP;
  no third-party audit; no mainnet.

## 5. Competitive assessment (vs 6 specified competitors)
Strongest: Sobkq/ElizaOS (CI green, JSONL cross-process spend, demo:edge).
Our parity/lead: durable approval + durable budget + frozen auth + SK native
kernel.invoke + 15-tool parity + 3OS×3Py matrix.
Our remaining gap: CI overall red from macOS 3.13 runner cancellation
(infrastructure), PR #126 body stale (must be updated by owner), no CI
attestation for final HEAD.
Strict estimated score: 91/100 (up from 89); likely 2nd-4th behind ElizaOS
if CI stays red; contestable 1st if pushed with green CI + PR body update.
NOT an official ranking.
