# Three hostile judge simulations

## Judge A — Security expert
All 5 previously CONFIRMED High flaws fixed and re-verified by independent PoC on fe3443e1:
approval replay/nonce, SK isError loss, uncertain double-spend, settlement budget bypass, torn-tail revival.
Remaining ACCEPTED RISK: single-machine flock (multi-host needs distributed store),
cross-process tx-recovery journal not implemented, same-process Python object tampering.

## Judge B — Open-source maintainer
Stale test counts (302/303 vs 320) FIXED; REPRODUCE.md rebound to current HEAD/run truth.
Remaining: no published Release wheel (owner-gated), CI macOS cancellation (owner-gated/ infra).

## Judge C — Bounty reviewer
PR #126 body stale ("16 tests / Python 3.10-3.12") — OWNER-GATED, local draft `PR-126-DRAFT.md` ready.
Pushed HEAD CI red — OWNER-GATED, highest judging impact.
Optional mainnet round trip forbidden by owner; acceptable per Issue #111.

Verdict: all locally fixable rejection reasons closed; three owner-gated items remain.

## F1–F7 hostile-review remediation (post-db4bf225)

Independent hostile review found 6 CONFIRMED PoC issues (F1–F7) on fe3443e1
(source identical to db4bf225). All fixed with executable regression tests:
- F1 [HIGH] ApprovalManager immutable __slots__ + read-only store/secret;
  verification uses authoritative frozen config secret (`test_f1_approval_manager_immutable_and_authoritative_secret`).
- F2 [MEDIUM] `parse_json_tool` strict single JSON object (no non-dict, no
  multi-document/trailing prose); all parse failures settle reservation as UNCERTAIN
  (`tests/test_f2_f7_regressions.py`).
- F3 [MEDIUM] settlement budget independent of approval branch + strict amount
  type/range + post-settlement reconciliation (TOCTOU → UNCERTAIN, never commit)
  (`test_f3_settlement_toctou_marks_uncertain`).
- F4 [MEDIUM] scorecard exits non-zero on NOT VERIFIED/NOT RUN/integrity failure
  (`test_f4_scorecard_rejects_not_verified_and_bad_integrity`).
- F5 [LOW] refusal/injection keyword scan restricted to structured error fields
  (legal business text no longer rejected) (`test_f5_legal_spec_with_refusal_word_not_rejected`).
- F6 [LOW] `audit_settlement` empty receipts no longer reports all_receipts_success
  (`test_f6_empty_receipts_not_all_success`).
- F7 [INFO] SECURITY.md and tool-budget-policy.md synced to TxLifecycle,
  durable budget/approval, nonce-bound approval tokens.

Regression: 407 passed; Ruff/Mypy clean; old 5 High PoCs re-verified.

## CI evidence update (post-push)

- Pushed HEAD `30757ac7` run `51270351554`: **GREEN** — 9 matrix jobs
  (ubuntu-latest, macos-15-intel, windows-latest × Python 3.11-3.13), the
  real-Anvil e2e job, and the strict `scorecard` job all success.
- The strict `scorecard` job binds live Actions evidence
  (`scripts/bind_ci_evidence.py`) and runs `scorecard` with C10 PASS
  (`scorecard: 10/10 PASS` in the job log).
- `macos-15-intel` replaces `macos-latest` (arm64 hosted capacity cancellations:
  "The job was not acquired by Runner of type hosted even after multiple attempts").
- Windows fixes found by CI: POSIX-only `fcntl` mypy ignores; `.as_posix()`
  evidence paths; `.gitattributes '* -text'` for byte-identical SHA256.
