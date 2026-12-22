# 15 MCP tool budget and authorization policy

Frozen authorization source: `client.frozen_config()` (FrozenSecurityConfig),
captured at connect; public field mutations never change authorization.

## A. Direct spend tools (reserve -> commit/release/uncertain)
- `sic_post_task` — amountUsdc / amount -> exact Decimal base units -> budget.reserve()
- `sic_assign_worker` — amountUsdc / amount -> budget.reserve()
- `sic_resolve` — workerShareBps determines settlement; upstream amount checked via MCP schema; budget.reserve() when amount present

## B. Non-direct-spend writes (frozen role auth + operation audit, no amount required)
- `sic_claim`, `sic_submit`, `sic_accept`, `sic_refund`, `sic_cancel`,
  `sic_dispute`, `sic_finalize` -> budget.record_operation() (no fake amount)

## C. Read-only tools (frozen role auth, no budget)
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
