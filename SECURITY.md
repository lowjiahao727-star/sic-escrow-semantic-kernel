# Security threat model (AI-assisted integration; not an independent audit)

> This document describes **our integration's** security model. SIC itself is
> AI-reviewed only, not independently audited. Nothing here is a third-party
> security audit or a claim of absolute safety.

## Trust boundaries

| Boundary | Trust assumption | Status |
| --- | --- | --- |
| Agent → Semantic Kernel plugin | Agent is untrusted; all tool calls go through role/key checks | VERIFIED (12 kernel tests, 15 attack scenarios) |
| Plugin → sic-escrow-mcp subprocess | MCP server is external code; pin to `@0.1.0`; schema drift fails closed | VERIFIED (live tools/list, 6 pin tests) |
| MCP server → Base RPC | RPC host may be hostile; URL parsed, chainId probed, secrets redacted | VERIFIED (network matrix, secret tests) |
| On-chain state | Source of truth; receipt tri-state; never assume success | VERIFIED (9 tri-state + 5 recovery tests) |
| SIC contract | External, unaudited, capped; we never modify/deploy it | VERIFIED behavior on local Anvil only |
| Base mainnet | Not contacted by this repo's tests | VERIFIED (no mainnet tx in any demo) |

## Attacker capabilities considered

- A malicious task spec / worker result trying to escalate permissions:
  treated as untrusted data (`injection.py`), never policy input. VERIFIED by tests.
- Role tampering (unknown role, worker→poster ops, observer writes):
  denied before MCP dispatch. VERIFIED (S1/S2/S7/S8, role matrix).
- Direct raw-MCP access bypass:
  raw plugin is private; `_mcp_checked()` returns a guarded proxy. VERIFIED (S3).
  Residual: Python-private `_mcp` is reachable by deliberate introspection — not
  hidden, documented; all public/Agent APIs guarded.
- Replay / duplicate post, claim, submit, accept:
  state-machine guards + terminal-state checks. VERIFIED (S9/S10, C1/C2/C3).
- Forged task id / malformed tool arguments / malformed MCP return:
  pre-dispatch validation, fail closed. VERIFIED (S11/S12/S14).
- Malicious RPC URL with embedded secrets:
  parsed + redacted + local/testnet detection. VERIFIED (S13, 8 secret tests).
- Tampered transaction receipt / evidence SHA256:
  strict bool/int audit; evidence recomputes SHA256 + commit binding. VERIFIED
  (S15, 7 evidence integration tests).
- Concurrent claim/accept races:
  two Workers/Posters via real MCP; exactly one winner; no double payment.
  VERIFIED (C1/C2/C5 on real Anvil).

## Agent roles

Observer (read-only, no key), Poster (post/accept/refund/cancel/assign/finalize/
dispute), Worker (claim/submit/dispute), Arbiter (resolve only). Full 15-tool
matrix is in README and machine-checked against `roles.py`.

## API key lifecycle

Only fake/dev keys appear in tests. A key is forwarded to the MCP subprocess
only for write-capable roles with `allow_writes=True`, per instance, never
printed, never in repr/exception/logs/JSON. No real key is required from users.

## Replay protection

Application-level replay protection: approval tokens are HMAC-signed with a
per-issuance random nonce, TTL, tool name and canonical parameter digest, and
consumed exactly once via a durable cross-process `FileConsumptionStore`
(`approval.py`). On-chain task state is a second line of defence. UNCERTAIN /
NEEDS_RECONCILIATION transactions are never auto-retried, and resolving an
uncertain reservation keeps its exposure counted (`consumed_uncertain_base`).

### Approval journal integrity (F1)

The consumption journal is hash-chained: every line stores `prev` and `h`
over `(prev, token_id, ts)` (HMAC-SHA256 keyed with the approval secret when
the client creates the store, plain SHA256 otherwise), and the chain head is
anchored in `<journal>.head`. Truncation, reordering, edited lines, a forged
chain without the secret and a deleted anchor fail closed
(`ApprovalError: journal failure`). A corrupt line fails closed; it is not
ignored. `ApprovalManager.store` returns a consume()-only read-only handle and
`_secret` / `_store` / `store` cannot be assigned.

Limits: arbitrary code in the same process (`object.__setattr__`, ctypes,
memory access) is out of scope. An attacker who can rewrite BOTH the journal
and its anchor AND knows the approval secret can reset local state; a local
file store cannot defend against that. Use a distributed `ConsumptionStore`
with its own authentication for multi-host or hostile-disk deployments.

**F1-A ROLLBACK (confirmed, NOT prevented locally):** restoring an OLD
journal + `.head` snapshot (both files) makes an already-consumed token valid
again. This is a real rollback vulnerability of any local file store: a hash
chain + anchor detect truncation/edit/one-sided changes, but a consistent
rollback of both files is indistinguishable from a fresh state. Verified PoC:
`verification-report/ultimate-audit/f1-f3-f4-poc-before-after.json`
(scenario "rollback"). Rollback resistance REQUIRES external monotonic state:
pass an `AnchorStore` (`read()` / `advance(head)`; e.g. remote DB row with
CAS, on-chain value, KMS) to `FileConsumptionStore(path, key=..., anchor=...)`
— then restoring old local files fails closed because the anchor holds a
newer head. Without an external anchor, do NOT claim rollback protection.

**AnchorStore is only a Protocol (interface).** No persistent or multi-process
implementation ships in this repo; tests use an in-memory stub. Therefore
rollback protection is **NOT PROVIDED out of the box** and must be supplied by
the operator with an external monotonic store (e.g. a remote DB row with a
compare-and-swap, an on-chain value, or a KMS-backed counter). If the attacker
can roll back the anchor together with the journal and `.head`, the token is
accepted again (verified PoC). An anchor `advance()` failure or a crash before
the anchor update leaves local files ahead of the anchor: the next consume
fails closed and requires manual reconciliation. The anchor's monotonicity is
the implementation's responsibility — `FileConsumptionStore` only compares
`read()` with the local head.

Other F1-B notes: the lock covers verify+consume; a crash between the journal
append (fsync) and the `.head` update leaves journal-ahead-of-head and fails
closed (manual reconciliation required); `.head` rename is followed by a
directory fsync; POSIX opens use O_NOFOLLOW to reduce symlink TOCTOU; rotating
the approval secret changes the journal HMAC key and makes the old journal
fail closed (start a new journal or migrate).

## Settlement budget verification (F3)

Settlement tools (accept / finalize / refund / cancel / resolve) read the task
amount via `sic_read_task` and reserve it BEFORE the approval token is
consumed. The budget is committed only when ALL of the following hold: the
response carries a well-formed tx hash; the on-chain receipt status is 0x1
(RPC `eth_getTransactionReceipt`, not MCP-reported); the MCP-reported amount
equals the pre-read amount; the post-settlement task amount is unchanged; and
the task is in the expected post-settlement status (`Accepted` / `Refunded` /
`Cancelled` / `Resolved`). Anything else stays UNCERTAIN and is never released.

Attribution (F3-B/C): the receipt must also prove it belongs to THIS task and
THIS operation: RPC chain id == frozen `cfg.chain_id`; receipt `to` == frozen
escrow address; `receipt.transactionHash` == the tx returned by MCP; exactly
ONE log from the escrow contract whose topic0 is the expected event signature
(`TaskAccepted`, `TaskFinalized`, `TaskRefunded`, `TaskCancelled`,
`DisputeResolved`), whose indexed taskId equals the call's taskId, and whose
data amounts add up to the escrowed amount (workerNet+fee, amount, or
workerNet+posterRefund+fee; workerShareBps for resolve). Duplicate or
conflicting events for the task are rejected. The pre-settlement status must be
the operation's valid pre-state (Submitted / Open|Assigned / Open / Disputed),
which also rejects replay of an old tx; the post-settlement `amount` must be 0
(the contract clears it on every settlement path) and the post status must
match the operation (resolve: 0 bps -> Refunded, 10000 bps -> Accepted, else
Resolved). A successful receipt that is not for this task/contract/event/
amount is rejected as UNCERTAIN.

LIMIT (by design, not claimed fixed): the MCP interface is not atomic. There
is no "settle exactly X" call and no compare-and-settle, so a read-to-settle
race cannot be eliminated on the client. The checks above are post-hoc
reconciliation with positive on-chain evidence; budget exposure is never
released without it.

## Persistent budget journal integrity (F8)

`PersistentBudgetLedger` (src/sic_semantic_kernel/persistent_budget.py) is an
append-only JSONL journal with a cross-process file lock. Audit result:
before this round it had **no** integrity protection — deleting a reserve
line, editing a commit amount, inserting a forged event, reordering or a
corrupt middle line silently changed the recovered budget state (all confirmed
by PoC).

Fix: every line is hash-chained (`prev`, `h`). With a `key` the chain is
HMAC-SHA256 (the client passes its signing key / approval secret when it
auto-creates the ledger); without a key it is SHA256 (tamper-evident against
naive edits only — an attacker who can write the file can recompute a plain
SHA256 chain). The chain head is anchored in `<journal>.head`, so truncation,
a missing anchor, an edited/reordered/forged line or a corrupt line all fail
closed (`BudgetError`). A torn final line (crash mid-write) is still dropped.
`commit`/`mark_uncertain`/`resolve_uncertain` always use the amount held in
the reservation/uncertain entry, never a journal-supplied amount. Pre-F8
journals (no `h`) are migrated once under the lock.

Limit: a consistent rollback of BOTH the journal and its `.head` file is not
detectable locally (same limit as the approval journal); an attacker who can
write both files is outside this protection. Use an external anchor for
rollback resistance.

### F12: legacy journal migration is opt-in (fail closed by default)

The F8 migration path accepted any journal without chain fields and rewrote
the `.head` anchor from it — a forged legacy-format journal reset the budget
even when the anchor file was intact (confirmed by PoC). Migration now requires
`PersistentBudgetLedger(..., allow_legacy_migration=True)` explicitly; the
default is to fail closed with a clear error. Note: HMAC is NOT enforced —
without a `key` the chain is plain SHA256, so an attacker with write access can
recompute it; pass a key (the client does when it auto-creates the ledger) for
real tamper resistance.

### F19: the head is bound to the active key id

`.head` now stores a short key id (`kid`) of the HMAC key in addition to the
chain head. Loading with a different key fails closed even when the journal
was empty at rotation time (where the chain starts at GENESIS and an old-key
process could otherwise keep appending). `rekey()` updates the key id.

### F17: production mode requires an HMAC key

`PersistentBudgetLedger` now **requires** a `key` (>= 32 bytes) by default.
Without one it raises `BudgetError` — SHA-only mode is an explicit test-only
opt-in (`allow_unkeyed=True`, `integrity_mode="sha256-test"`). The client
derives a 64-hex key from its private key or approval secret, so any
client-managed ledger is HMAC-protected; a client with a `budget_journal` but
no secret fails closed at construction.

Key rotation: `ledger.rekey(new_key)` verifies the old chain under the current
key, writes `.bak` copies of journal + head, re-chains the same events under
the new key, and replaces the journal + `.head`. A wrong/old key fails closed
(`hash mismatch`). A crash between the journal replace and the head write
leaves both keys failing closed; recover with
`PersistentBudgetLedger.restore_from_backup(journal_path=..., key=<old key>)`
(the `.bak` files hold the verified pre-rekey state). Concurrent rekeys are
serialized by the file lock: exactly one wins, the rest fail closed. Keep the
key in a secret manager or a 0600 file outside the repo; never log it.

### F16: symlink rejection

`PersistentBudgetLedger` now rejects symlinked journal/head/lock paths
(fail closed), matching the approval journal. Hard links are not detected
(the content hash still binds the bytes).

### F15: reservation id collisions

Reservation ids were `time_us-<count>`; two reservations created in the same
clock tick after a commit could share an id and overwrite each other in the
reservation map (synthetic fixed-clock PoC). Ids now carry a random uuid suffix.

## Daily budget attribution (F9)

Rule: a spend is attributed to the **UTC day on which it is committed**
(`commit` or `resolve_uncertain(commit=True)`), derived from each journal
event's timestamp. `reserve()` only holds capacity; it does not consume the
daily budget. Every mutation and `snapshot()` rolls the day forward first, and
replay restores `spent_today_base` for the correct day, so a process restart
or a commit just after midnight no longer wipes the daily counter. A clock
moving backwards never resets the counter (it keeps counting against the last
seen day).

Before this round: a reservation created before midnight and committed after
midnight was counted against the previous day and then wiped by the next
`reserve()`; a restart always wiped `spent_today_base` because `day` was never
persisted; a backwards clock jump reset the counter. All three were confirmed
by PoC and are fixed.

## Approval environment binding (F10)

`ApprovalManager` signs `(exp, tool, digest(tool+params), nonce)`. Before this
round it did NOT bind chain id, escrow or signer: a token issued for one
environment (e.g. local Anvil) was accepted by another environment (e.g. Base
mainnet, different escrow/signer) whenever the same approval secret was
configured (confirmed by PoC). `SicMcpClient.connect()` now passes
`scope=approval_scope(chain_id, escrow, signer)`; the scope is part of the
signed payload, so a token is valid only for that chain/escrow/signer.
`ApprovalManager` used directly without a scope keeps the old behaviour
(backward compatible). Because `eth-account` is not a dependency, the signer
address cannot always be derived; the scope then falls back to a SHA256 key
fingerprint (`keyfp:...`) so the token is still bound to the exact signing key.
The scope binds chain id + escrow + signer (key); it does not bind the RPC
endpoint or the MCP server (same chain/escrow/signer = same semantic action).

## Error-path secret redaction (F11)

F13: redaction was case-sensitive; an uppercase/mixed-case hex form of the
private key (0xAB.., 0xAb.., AB..) leaked through `redact` and through the
`call_tool` error path (confirmed by PoC). Hex secrets are now matched
case-insensitively.
F14: `Bearer <token>` values were not redacted; added.
Limits: a secret split into fragments across output lines, or transformed by
Unicode confusables, cannot be matched by substring redaction. Mnemonics/seed
phrases are not used by this project and are not specially handled.

Tool errors from the MCP exception path were redacted with environment keys
only; a client-supplied `private_key` echoed in an exception was NOT masked
(confirmed by PoC). `call_tool` now redacts with `cfg.secrets` on the
exception, invalid-JSON and error-result paths, and the guarded dispatch
redacts with the frozen secrets too.

## Transaction recovery

CONFIRMED (0x1) / FAILED (0x0) / NEEDS_RECONCILIATION (no receipt, timeout,
error, malformed) / INVALID_HASH. Missing receipt is never a failure. Recovery
by tx hash via `recovery.status_by_hash()`. VERIFIED by fault injection.

## Known limitations / NOT VERIFIED

- The SIC contract, MCP server, and founding team are external and unaudited.
- This integration is AI-assisted with self-generated evidence; no independent
  third-party audit was performed.
- Mainnet paths are implemented but intentionally NOT exercised.
- CI run `51275303316` on pushed HEAD `b91f9de` is GREEN: 9 matrix jobs
  (`ubuntu-latest`, `macos-15-intel`, `windows-latest` x Python 3.11/3.12/3.13),
  the real-Anvil e2e job and the strict scorecard job all passed. The macOS
  matrix uses `macos-15-intel` because GitHub-hosted arm64 runners were
  cancelled before acquisition. Local Anvil E2E runs on Ubuntu only.
- Theoretical protection: a user with filesystem access can introspect Python
  private attributes; out of scope for the agent threat model. See the F1
  journal limits above (a writer who controls journal + anchor + secret can
  reset local state).
- F1-A rollback: restoring an old journal + `.head` pair re-enables a consumed
  token unless an external monotonic `AnchorStore` is configured (see above).
- F4 manifest trust boundary: `manifest_integrity()` rejects path traversal,
  absolute paths, symlinked evidence, duplicate/case/Unicode-duplicate entries,
  missing files, hash mismatches and unregistered files. A writer who edits
  evidence AND the manifest consistently can still fabricate a consistent
  pair; the manifest is committed to Git and CI-bound hashes remain the
  independent cross-check. `scripts/build_evidence_manifest.py` regenerates
  the manifest with the same file-set rule; `scripts/verify_evidence_manifest.py`
  is a separate implementation (no import of package code). Hard links are not
  detected (the content hash still binds the bytes); local verification is a
  point-in-time check (TOCTOU with a concurrent writer is out of scope).

## Final hardening

Authorization uses a single frozen config (`client.frozen_config()`); public field mutations after connect cannot change authorization. Budget reservations follow reserve/commit/release/uncertain with exact Decimal USDC parsing. See `verification-report/ultimate-audit/tool-budget-policy.md` for the 15-tool classification. Cross-process persistence is IMPLEMENTED for budget
(`PersistentBudgetLedger`: append-only JSONL + flock + fsync + crash recovery)
and approval token consumption (`FileConsumptionStore`: atomic one-time
consume, token digest only, fail-closed on journal failure). Local-file scope:
multi-machine deployment requires a distributed `ConsumptionStore` (interface
provided) — **ACCEPTED RISK / NOT VERIFIED across hosts**. Transaction recovery
state (tx hash journal) is still in-memory only — **NOT IMPLEMENTED** across
process restarts. Approval tokens are one-time, TTL-bound, tool+parameter-bound
with constant-time HMAC, and never forwarded to MCP.

F1/F3/F4 deep audit (this round): approval journal hash chain + anchor, corrupt
journal fails closed, consume()-only store handle; settlement verification by
on-chain receipt + amount + post-status; scorecard local mode now requires
integrity (manifest hashes, stale/commit checks) and only tolerates missing
external CI evidence. See `verification-report/ultimate-audit/F1-F3-F4-DEEP-AUDIT.md`.
