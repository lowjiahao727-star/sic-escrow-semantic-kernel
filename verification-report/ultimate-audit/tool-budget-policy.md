# 15 MCP tool budget and authorization policy

Frozen authorization source: `client.frozen_config()` (FrozenSecurityConfig),
captured at connect; public field mutations never change authorization.

## A. Direct spend tools (reserve -> commit/release/uncertain)
- `sic_post_task` — amountUsdc / amount -> exact Decimal base units -> budget.reserve()

## B. Settlement tools (move already-locked USDC)
- `sic_accept`, `sic_finalize`, `sic_refund`, `sic_cancel`, `sic_resolve`
- Read the authoritative task amount via `sic_read_task` and reserve it
  BEFORE the approval token is consumed (strict integer/range validation;
  fail closed if the amount cannot be determined).
- The budget is committed ONLY with positive evidence: valid tx hash; RPC
  chain id == frozen config; receipt `to` == frozen escrow; receipt status
  0x1; a contract log for the expected event (`TaskAccepted` /
  `TaskFinalized` / `TaskRefunded` / `TaskCancelled` / `DisputeResolved`)
  with the call's indexed taskId and data amounts summing to the escrowed
  amount (workerShareBps for resolve); valid pre-state; post-settlement
  `amount == 0`; expected post status. Anything else stays UNCERTAIN and is
  never released.
- LIMIT (not atomic): the MCP interface has no compare-and-settle, so a
  read -> settle race cannot be eliminated client-side. This is post-hoc
  reconciliation, not atomicity.

## C. Non-spend writes (frozen role auth + operation audit, no amount required)
- `sic_claim`, `sic_submit`, `sic_dispute`, `sic_assign_worker` -> budget.record_operation()

## D. Read-only tools (frozen role auth, no budget)
- `sic_config`, `sic_quote`, `sic_list_tasks`, `sic_read_task`, `sic_preview_resolve`

## Uncertain transaction handling
Explicit `TxLifecycle` enum (`budget.py`) replaces string/hex inference:
`NOT_BROADCAST`, `BROADCAST_CONFIRMED`, `BROADCAST_UNKNOWN`,
`CONFIRMED_SUCCESS`, `CONFIRMED_FAILURE`. Any MCP write exception without a
positive `error_code=NOT_BROADCAST` proof is classified `BROADCAST_UNKNOWN`
and kept in `budget.uncertain` (counted against effective risk budget, never
released). `resolve_uncertain(commit=False)` moves the amount to
`consumed_uncertain_base` so it is never freed back into the cumulative limit.
Cross-process persistence of BUDGET and APPROVAL state is IMPLEMENTED
(`PersistentBudgetLedger` / `FileConsumptionStore`: append-only JSONL + flock +
fsync + crash recovery). Cross-process persistence of transaction-recovery
state is NOT IMPLEMENTED (accepted risk).

## Approval journal integrity (F1)
`FileConsumptionStore` hash-chains every line (`prev`, `h` over
`(prev, token_id, ts)`; HMAC-SHA256 keyed with the approval secret when the
client creates the store) and anchors the head in `<journal>.head`.
Truncation, reordering, edited lines, forged chains without the secret and a
deleted anchor fail closed. `ApprovalManager.store` is a consume()-only
read-only handle. Limits: same-process arbitrary code is out of scope; a writer
who controls journal + anchor + secret can reset local state (use a
distributed store with authentication for multi-host). Rollback (restoring an
old journal+head pair) is NOT prevented by the local store; configure an
external monotonic `AnchorStore` for rollback resistance.

## Scorecard strictness (F4)
`scorecard` strict mode requires FAIL=0, NOT VERIFIED=0, NOT RUN=0,
PASS=total and integrity_ok. `--allow-not-verified` (local showcase only)
tolerates ONLY missing external CI evidence (C10); manifest hash mismatches,
stale evidence, commit mismatch, failing tests, FAIL and NOT RUN still exit
non-zero in both modes.
