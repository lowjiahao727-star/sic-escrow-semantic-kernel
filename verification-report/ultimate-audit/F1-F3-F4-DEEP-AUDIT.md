# F1 / F3 / F4 Deep Security Audit (2026-12-23)

Baseline: `b91f9de66a59220d9cda531e2b871fd37d8532db` (remote HEAD at audit start).
Scope: deep re-audit of F1 (approval store immutability), F3 (settlement TOCTOU)
and F4 (scorecard integrity bypass), plus regression of the old 5 High fixes and
F1-F7. No push, no official repo/PR/Issue edits, no Release, no mainnet.

Method: source review + before/after PoC run against a git worktree of the
baseline (`/tmp/f134-baseline`) and the fixed tree; new executable regression
tests. Evidence: `f1-f3-f4-poc-before-after.json`.

## F1 — ApprovalManager / FileConsumptionStore immutability

### Root cause (baseline)

- `ApprovalManager.store` returned the live `FileConsumptionStore` object.
  `store.consume = lambda _tid: True` bypassed one-time consumption entirely
  (baseline PoC: `REPLAY ACCEPTED`).
- `FileConsumptionStore` stored a plain append-only token_id list with no
  integrity protection. Truncating the journal file made a new manager accept
  an already-consumed token (baseline PoC: `REPLAY ACCEPTED`).
- `store.path` was a writable public attribute; `_seen` was mutable in-memory
  state that was not derived from verified data.

### Fix (approval.py, client.py)

1. `FileConsumptionStore` uses `__slots__`; every journal line is hash-chained
   (`prev` + `h` over `(prev, token_id, ts)`). `h` is HMAC-SHA256 keyed with
   the approval secret when the client creates the store (`client.py`
   `__post_init__` / `connect()`), plain SHA256 when constructed directly.
2. The chain head is anchored in `<journal>.head` (atomic temp + `os.replace`).
   Truncation, reordering, edited lines, forged chains without the secret and a
   deleted anchor fail closed (`OSError` → `ApprovalError: journal failure`).
3. Any corrupt line fails closed (previously ignored). A torn final line is
   still truncated under the lock before verification (crash recovery).
4. `ApprovalManager.store` returns a `_StoreHandle` exposing only `consume()`;
   `_secret`, `_store`, `store` and `ttl_seconds` cannot be assigned.
5. The journal is rejected if it is a symlink.

### Attack tests (`tests/test_f1_approval_deep.py`, 12 tests)

A. attribute mutation: `mgr.store=`, `mgr._secret=`, `mgr._store=`,
   `mgr.ttl_seconds=` → AttributeError; no `__dict__`.
B. underlying object: handle has no `_seen`/`path`; `handle.consume=` raises;
   journal truncate / delete / anchor delete / anchor tamper / edited line /
   forged chain without secret → all fail closed.
C. lifecycle: after a successful consume, every accessible mutation is
   rejected and a fresh manager still rejects the token (`already consumed`).
D. multi-instance/concurrency: two managers on one journal → one winner;
   8 threads → exactly one `True`; 3 restarts → all `already consumed`.

### Boundary

- FIXED: naive in-process mutation, journal truncation/deletion/editing,
  anchor removal, forged chain without the secret, symlink journal.
- CANNOT GUARANTEE: arbitrary code in the same process (`object.__setattr__`,
  ctypes, memory access) can still reach `mgr._store` / `_secret`; a writer
  who controls BOTH journal and anchor AND knows the approval secret can reset
  local state. Multi-host requires a distributed `ConsumptionStore` with its
  own authentication. Documented in `SECURITY.md` and `approval.py`.

## F3 — Settlement budget TOCTOU

### Root cause (baseline)

- Settlement tools read `sic_read_task` amount, reserved it, called the
  settlement tool and only re-read the amount afterwards. A matching amount
  committed the budget even when the tx had no receipt or the task state was
  wrong (baseline PoC: receipt None → `spent=1000000`; post status
  `Submitted` → `spent=1000000`).
- The settlement reservation happened AFTER the approval token was consumed,
  so a token could be spent on an operation that could not even reserve budget.

### Fix (tools.py, client.py)

1. Order: settlement amount read + reserve now happens BEFORE approval
   consumption (matches the documented reserve → approve ordering).
2. `_verify_settlement_after_result` commits the budget ONLY with positive
   evidence: well-formed `tx` hash; on-chain receipt status `0x1` via
   `client._receipt_prober` (default `onchain.receipt_status`, RPC — not
   MCP-reported); MCP-reported amount == pre-read amount; post-settlement task
   amount unchanged; post-settlement status == expected (`Accepted` for
   accept/finalize, `Refunded`, `Cancelled`, `Resolved`).
3. Anything else stays UNCERTAIN (`mark_uncertain`, never released).
4. `SicMcpClient._receipt_prober` is injectable for tests (default real RPC).

### Scenario analysis (audit request A–H)

| Scenario | Behaviour |
|---|---|
| A. amount changes after pre-read | post amount != pre-read → UNCERTAIN |
| B. task state changes after pre-read | post status != expected → UNCERTAIN |
| C. concurrent accept/refund/cancel | contract rejects losers → UNCERTAIN, never released |
| D. broadcast ok, RPC timeout | receipt None → UNCERTAIN |
| E. tx executed, second read fails | reconciliation failed → UNCERTAIN |
| F. new state but can't prove which tx | tx hash is bound to the response and receipt is checked; mismatch → UNCERTAIN |
| G. MCP success, tx unconfirmed | receipt None → UNCERTAIN |
| H. repeated settlement | second call reverts → UNCERTAIN; no double commit (tested) |

### Attack tests (`tests/test_f3_settlement_toctou.py`, 10 tests)

receipt None / receipt False / missing tx / reported amount mismatch / post
status mismatch / post amount changed / post read failure → UNCERTAIN, spent 0;
all evidence present → commit; approval token not consumed when settlement
amount unknown; repeated settlement does not double-commit.

### Boundary

- MITIGATED: budget is never committed without positive on-chain evidence;
  uncertain exposure is never released; approval ordering fixed.
- CANNOT GUARANTEE (needs upstream): true atomicity. The MCP interface has no
  compare-and-settle call, so a read → settle race cannot be eliminated
  client-side. The checks are post-hoc reconciliation. Documented in
  `SECURITY.md` and `tool-budget-policy.md`.

## F4 — Scorecard integrity bypass

### Root cause (baseline)

`--allow-not-verified` used
`local_ok = FAIL==0 and test_exit_code==0 and current_commit==commit`, which
ignored `integrity_ok`. Baseline PoC: fake data with `integrity_ok=False`,
`allow_not_verified=True` → exit code 0. Evidence tampering could therefore
still produce a green local scorecard.

### Fix (evidence.py, scorecard.py)

1. `evidence.manifest_integrity()` verifies the evidence manifest: every
   immutable entry exists and matches its recorded sha256, `bundle_tree_sha`
   matches, no unregistered JSON/MD/TXT evidence files exist (runtime_generated
   exempt).
2. `build_integrity_report` adds `manifest_ok`, `integrity_ok_local` and
   `missing_ci_evidence`. `integrity_ok_local` = tests passed, no stale
   evidence, no missing evidence except external CI evidence, manifest OK.
3. `scorecard.main` strict mode: FAIL=0, NOT VERIFIED=0, NOT RUN=0,
   PASS=total, integrity_ok.
   `--allow-not-verified`: FAIL=0, NOT RUN=0, test_exit_code=0,
   integrity_ok_local, commit match, NOT VERIFIED ⊆ {C10}, PASS+NV=total.
   Integrity failures, tampering, commit mismatch, failing tests, FAIL and
   NOT RUN exit non-zero in BOTH modes.

### Attack tests (`tests/test_f4_scorecard_integrity.py`, 9 tests)

integrity failure in both modes; commit mismatch; missing CI evidence (only
explicit local mode passes); test failure; FAIL criteria; NOT RUN; non-C10
NOT VERIFIED; manifest hash mismatch; unregistered evidence file.

### Boundary

- FIXED: integrity bypass in local mode, tampered evidence hash, unregistered
  evidence file, commit mismatch.
- LIMIT: the manifest is a repo file; a writer who edits both evidence and
  manifest consistently can still fabricate "consistent" evidence. The
  independent verifier (`scripts/verify_evidence_manifest.py`) and CI binding
  remain the cross-checks; no third-party audit.

## Verification (actual runs, local HEAD 9bd0177)

| Command | Result |
|---|---|
| `python3 -m pytest tests/ -q` | **432 passed** |
| `python3 -m ruff check src/ tests/ examples/` | All checks passed |
| `python3 -m mypy src/sic_semantic_kernel --ignore-missing-imports` | Success (24 modules) |
| `./scripts/showcase.sh` | **11/11 PASS** (real Anvil E2E, scorecard 9/10 with C10 NOT VERIFIED locally) |
| `python3 scripts/verify_evidence_manifest.py` | ok: true |
| `python3 -m build` | wheel + sdist built (rebuilt this round) |
| clean venv wheel install + smoke | `SMOKE_IMPORT_OK`, `SMOKE_APPROVAL_OK` |
| old 5 High PoCs (OLD1-OLD5) | all PASS |
| F1/F3/F4 new attack tests | 12 + 10 + 9 = 31 tests PASS |
| strict scorecard (local) | exit 1 (C10 NOT VERIFIED) — honest |
| `--allow-not-verified` (local) | exit 0 (local integrity ok) |

Git: baseline `b91f9de`; fix commit `9bd0177`; working tree clean; tag
`baseline-championship-c32e0198` unchanged; not pushed (1 commit ahead).

Note: the local scorecard still reports 9/10 with C10 NOT VERIFIED because no
GitHub Actions run exists for this local commit. That is expected and honest.


## Round 2 deep audit (2026-12-23, on top of fc2659c)

### F1-A rollback of journal + head (CONFIRMED, NOT fixed locally)
PoC: `/tmp/f1a_rollback.py` on HEAD fc2659c:
- scenario 1 (snapshot before consume, restore, replay): `ACCEPTED -> ROLLBACK VULNERABILITY`
- scenario 2 (snapshot after token A, consume B, restore, replay B): `ACCEPTED`
Root cause: a local hash chain + anchor cannot distinguish a consistent
rollback of both files from a fresh state. Fix: documented in SECURITY.md;
added optional external monotonic `AnchorStore` (`read()` / `advance(head)`)
to `FileConsumptionStore`; with an anchor, restored local files fail closed
(`test_f1a_external_anchor_prevents_rollback`). Without an anchor, rollback is
NOT prevented and MUST NOT be claimed.

### F1-B additional checks
- crash window (journal appended, `.head` not updated) → fails closed
  (`test_f1b_crash_window_journal_ahead_of_head_fails_closed`)
- reordered records → fail closed; copy journal+head to new path → state
  preserved (still consumed); symlink journal rejected; rotated secret →
  old journal fails closed.
- `.head` rename followed by directory fsync; POSIX opens use O_NOFOLLOW.

### F3 attribution (FIXED)
Real Anvil exposed that after settlement the contract clears `task.amount`
(0) and MCP reports `amount: "0"`; the previous "amount unchanged" check was
wrong for real settlements. Corrected: pre-read amount + event amounts +
post `amount == 0` + status.
Attribution now requires: chain id, receipt `to` == frozen escrow, log from
escrow with expected topic0, indexed taskId, data amounts summing to the
escrowed amount (workerShareBps for resolve), valid pre-state, post amount 0
and expected status. 13 attribution tests + real Anvil accept commit verified
(spent 5M post + 5M accept, uncertain 0).

### F4 manifest hardening
`manifest_integrity()` and `scripts/verify_evidence_manifest.py` now reject
path traversal (`../`), absolute paths, symlinked evidence, duplicate and
case-duplicate entries; runtime_generated entries are compared case-insensitively.
4 new tests. Trust boundary (evidence + manifest edited together) documented.

### Commit review of fc2659c
It only refreshed runtime artifacts (scorecard.json, scorecard-integrity.json,
summary.md). Decision: `scorecard.json` and `scorecard-integrity.json` and
`verification-report/ultimate/.anvil_state.json` are untracked and gitignored
(regenerated by tests/showcase, not evidence entries, no test dependency);
`summary.md` stays tracked because criterion C04 uses it as evidence.
Tests no longer write scorecard artifacts into the repository (monkeypatch
ROOT to tmp_path).


## Release-readiness independent review (HEAD c204421 -> fixes)

### F1 AnchorStore
- `AnchorStore` is a Protocol only; no persistent/multi-process implementation
  ships. Tests use an in-memory stub. Rollback protection is NOT PROVIDED out
  of the box.
- PoC results: journal+head rollback -> accepted (documented); journal+head+
  anchor rolled back together -> accepted (NOT protected); anchor old-version
  restore / delete / tamper -> fail closed; anchor advance failure -> consume
  raises and later consumes fail closed; crash before anchor advance -> next
  consume fails closed.
- `FileConsumptionStore` compares `anchor.read()` to the local head only; the
  anchor implementation must guarantee monotonicity.

### F3 attribution hardening (this round)
- Added `receipt.transactionHash == tx` check.
- Requires exactly ONE matching event for the task (duplicate/conflicting
  events rejected).
- `resolve` terminal status derived from bps: 0 -> Refunded, 10000 -> Accepted,
  else Resolved (matches contract `resolveDispute`).
- All 5 event topics verified against `cast keccak` and the real Anvil receipt
  (`TaskAccepted` topic 0x47d03e85...).

### F4 manifest
- Added `scripts/build_evidence_manifest.py` (same file-set rule as the
  verifier; `--check` mode). NFC-normalized duplicate detection in both
  generator-side check and verifier. Hard links not detected; TOCTOU and
  evidence+manifest rewrite are documented trust boundaries.


## Deep security audit round (HEAD ad988a4)

Scope: approval, budget (in-memory + persistent), tools/MCP dispatch, chain
verification, mainnet/key handling. Confirmed findings fixed in this round:

- F8 (CONFIRMED, fixed): persistent budget journal had no integrity protection
  (delete reserve / edit commit amount / insert forged event / reorder /
  corrupt line all lowered the recovered state). Fix: hash chain + optional
  HMAC + `.head` anchor, fail closed, commit amount from reservation, legacy
  migration. Rollback of journal+head together remains a documented limit.
- F9 (CONFIRMED, fixed): daily budget lost cross-midnight commits and was wiped
  on every restart (day never persisted); backwards clock reset it. Rule: spend
  is attributed to the UTC day of commit/resolve, day derived from event ts.
- F10 (CONFIRMED, fixed): approval token was not bound to chain id / escrow /
  signer; same secret across environments allowed cross-environment reuse.
  Fix: signed scope in payload, set by client.connect().
- F11 (CONFIRMED, fixed): MCP exception path redacted only env keys, not the
  client's private key. Fix: pass cfg.secrets to redact().
- NOT REPRODUCED: multi-process budget over-spend (8 procs -> exactly cap),
  approval double-consume across processes (8 procs -> exactly 1), observer
  write bypass, unknown-tool bypass, public-field mutation bypass,
  approval_token forwarding, budget clearing via public field.
- NOT APPLICABLE: same-process arbitrary code (object.__setattr__, ctypes),
  InMemoryConsumptionStore (test-only; client requires a durable journal).


## Second reverse audit round (HEAD 551af445)

Attempted to break the F8-F11 fixes. Confirmed residual findings (fixed in
this round):

- F12 (CONFIRMED, fixed): legacy budget-journal migration accepted a forged
  legacy-format journal and rewrote the .head anchor (anchor bypass). Migration
  is now explicit opt-in; default fails closed.
- F13 (CONFIRMED, fixed): redaction was case-sensitive; uppercase/mixed-case
  private key leaked through redact() and the call_tool error path.
- F14 (CONFIRMED, fixed): Bearer tokens were not redacted.
- F15 (CONFIRMED under a frozen clock, fixed): reservation id collision
  (time_us-count) could merge two live reservations and under-count reserved.
- F10 residual (CONFIRMED, fixed): eth-account is not a dependency, so the
  approval scope had an empty signer; scope now falls back to a key fingerprint.

Not reproduced: F8 symlink journal (accepted, no symlink check - hardening
gap), multi-process reserve over-spend, approval double consume, clock
forward/backward daily bypass beyond the documented wall-clock rule,
cross-state crash double-spend.


## Third reverse audit round (HEAD f3eff24)

- F16 (CONFIRMED, fixed): PersistentBudgetLedger accepted a symlinked journal;
  now journal/head/lock symlinks are rejected (fail closed).
- HMAC enforcement: NOT enforced by default. The client passes its signing key
  (or approval secret) when it auto-creates the budget ledger; a ledger created
  directly without `key` uses a plain SHA256 chain (`integrity_mode="sha256"`)
  that a writer can recompute. Use `key=...` in production.
- journal+head deletion/rollback remains a documented local-write limitation
  (same for the approval journal).
- Approval/budget crash windows, on-chain-success/local-commit-missing, token
  replay, multi-process concurrency: re-tested, conservative (no overspend).


## Championship release sprint (HEAD fc59be2 -> fixes)

- F17 (CONFIRMED, fixed): production mode now REQUIRES an HMAC key for the
  persistent budget ledger (>=32 bytes). SHA-only is an explicit test-only
  opt-in (`allow_unkeyed=True`, `integrity_mode="sha256-test"`). A client with
  a budget_journal but no secret fails closed. `rekey(new_key)` rotates the
  key by re-chaining the verified events and replacing journal + .head.
- External monotonic anchor: evaluated for the budget journal. A local file
  cannot serve as an unrollbackable anchor; an external service/DB/on-chain
  value is the only real option and is out of scope for this bounty (adds a
  deployment dependency). The `AnchorStore` protocol (approval journal) is the
  supported extension point; the threat model documents the rollback limit.
- Competitor scan (README + repo tree of 13 integrations, PRs #112-#139):
  most have one-command local Anvil demos and safety defaults; none advertise
  a persistent budget ledger + one-time approval tokens + receipt/event
  attribution + uncertain recovery + evidence manifest. CrewAI README mentions
  a USDC budget cap; ElizaOS has client-side max-task/total guards. No receipt
  or uncertain-recovery keywords found in the scanned READMEs.


## Zero-defect review round (HEAD f52b646)

- F18 (CONFIRMED, fixed): rekey() had a crash window between the journal
  replace and the .head write that left the ledger unusable by both keys.
  rekey now writes fsynced .bak copies first; restore_from_backup() recovers
  the pre-rekey state. Tests: crash injection + concurrent rekey (exactly one
  winner) added.
- Independent attack script: malformed / multi-JSON / non-dict / isError /
  oversized MCP responses all end UNCERTAIN (budget not released); disk write
  failure raises and leaves the journal unchanged.
- 15-tool matrix verified: 5 read, 10 write; spend=post_task; settlement=
  accept/finalize/refund/cancel/resolve; rate-limited non-spend writes=
  claim/submit/dispute/assign_worker; resolve is arbiter-only.


## Final release review round (HEAD 52ce169)

- F19 (CONFIRMED, fixed): after rekeying an EMPTY budget journal, a process
  holding the OLD key could still append (head had no key identity; chain
  starts at GENESIS). Reproduced with concurrent rekey + spenders (3/3 old-key
  spenders succeeded after rotation). Fix: .head now carries a key id (`kid`)
  checked on load and during rekey. Tests added (empty-journal rotation, kid
  tamper).
- F18 fault injection (12 scenarios): crash before/during backup, backup fsync
  failure, crash after journal replace, crash after head replace, partial
  restore, corrupted backup, stale/foreign backup, concurrent rekey, rekey vs
  reserve/commit. Results: pre-replace crashes leave the old state intact;
  post-replace crashes fail closed and recover via restore_from_backup;
  corrupted backup fails closed; a foreign/older valid backup can reintroduce
  an older state (documented local-write rollback limit).
- Competitor source scan (core source files of 13 repos): no `receipt`,
  `getTransactionReceipt` or `uncertain` keywords in any scanned source;
  `approval` only in openai-agents source; `budget` only in crewai;
  role/dryRun/allow_writes/SIC_MAINNET common.
