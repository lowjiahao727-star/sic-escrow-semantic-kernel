# Audit PoC scripts

Run with `python3 <script>` from the repo root (they add `src/` to sys.path).

- `poc_f8.py` — persistent budget journal tampering (F8).
- `poc_f9.py` — daily budget across UTC midnight / restart (F9).
- `poc_f10_approval_scope.py` — approval token across chain/escrow/signer (F10).
- `poc_f12_f15.py` — second reverse audit: legacy-journal anchor bypass (F12),
  case-sensitive redaction (F13), reservation id collision (F15).
