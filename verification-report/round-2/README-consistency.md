# README consistency (Round 2)

- Role matrix: machine-checked against `roles.py::ROLE_ALLOWLIST` by
  `tests/test_role_matrix_consistency.py` (3 passed). 15 tools, 4 roles.
- MCP tool list: 15 tools, live-verified against `sic-escrow-mcp@0.1.0`
  (`tests/test_mcp_schema.py`, 9 passed).
- Version pin: runtime + schema test share `version.py::PINNED_MCP_VERSION`
  (`tests/test_version_pinning.py`, 6 passed).
- Test count: 190 passed (see `scorecard-integrity.json`).
- Python versions: 3.11 / 3.12 / 3.13 (CI).
- Disclosure: SIC is unaudited/AI-reviewed only; this integration is AI-assisted
  and NOT independently audited. README states this explicitly (tested).
- Official links present: SIC GitHub, live task board, `npx -y sic-escrow-mcp`.

## Suggested PR #126 description update (NOT published)

Replace the old test count / Python versions with:

> Updated integration: 15-tool SIC MCP + Semantic Kernel, 190 passing tests,
> CI green on Python 3.11/3.12/3.13 plus local-Anvil E2E. Includes kernel-level
> role authorization, real MCP schema verification (pinned 0.1.0), independent
> settlement audit, and reproducible one-command verification. AI-assisted;
> not independently audited.

This section is a suggestion only; no comment was posted to the official PR.
