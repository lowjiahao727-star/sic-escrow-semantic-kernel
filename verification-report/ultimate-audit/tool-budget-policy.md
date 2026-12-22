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
If MCP call raises an exception whose text contains a 32-byte tx hash, the
reservation is moved to `budget.uncertain` (not released, not spent) and must be
explicitly resolved after reconciliation via `resolve_uncertain()`.
Provably pre-broadcast exceptions release the reservation.
Cross-process persistence of budget/recovery state: NOT IMPLEMENTED (accepted risk).
