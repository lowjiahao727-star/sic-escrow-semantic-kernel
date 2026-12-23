# Acceptance status (honest)

- CONFIRMED+FIXED: C1 error-format drift, NoRedirect absent, 0.0.0.0 loopback,
  URL redaction gaps, silent mainnet default address, C4 mislabel.
- VERIFIED locally: 247 tests, ruff clean, redirect 7/7, loopback matrix,
  structured C1/C2/C3 parsing, secret redaction tests.
- REGRESSION observed: CI run 50979847169 e2e FAILED at C1 (documented, root caused, fixed).
- NOT VERIFIED: DNS rebinding strong guarantee (accepted risk: chain re-probe only),
  chain reorg, mainnet round trip, third-party audit, competitor runtime.
- NOT RUN: mainnet (no funds), third-party audit.
