# Competitiveness benchmark (First-Place Sprint)

Method: only facts actually verified are filled. We inspected the PUBLIC repo
structure of #111 proposals via the GitHub API (file lists, license, CI). We did
NOT run competitors' code, so any runtime/security capability on their side is
marked NOT VERIFIED. We do not claim an official ranking.

| Capability | Semantic Kernel (us) | LlamaIndex (lazarus) | smolagents (ilhamrafli2) | PydanticAI | Claude Code |
| --- | --- | --- | --- | --- | --- |
| Public repo + MIT | VERIFIED | VERIFIED | VERIFIED | VERIFIED | VERIFIED |
| tests/ directory | VERIFIED | VERIFIED | VERIFIED | VERIFIED | NOT VERIFIED (absent) |
| CI workflow | VERIFIED | VERIFIED | VERIFIED | NOT VERIFIED (absent) | VERIFIED |
| examples/ directory | VERIFIED | VERIFIED | VERIFIED | VERIFIED | NOT VERIFIED (absent) |
| demo/ directory | VERIFIED (examples/*demo.py) | VERIFIED | VERIFIED | NOT VERIFIED (absent) | VERIFIED |
| Two-agent lifecycle (our runtime) | VERIFIED: 4 SK-tool writes, 4 tx, Accepted | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED |
| MCP stdio integration | VERIFIED: live tools/list 15 tools pinned 0.1.0 | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED |
| Role authorization | VERIFIED: 4 roles, 12 kernel tests, 0 MCP calls on deny | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED |
| Mainnet-safe defaults | VERIFIED: opt-in + chainId probe + strict URL | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED |
| Receipt tri-state | VERIFIED: 9 tests (0x1/0x0/None/timeout/error/malformed) | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED |
| Evidence integrity | VERIFIED: commit+SHA256+stale, scorecard 10/10 | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED |
| One-command local demo | VERIFIED: `./scripts/showcase.sh` -> SHOWCASE_PASS | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED | NOT VERIFIED |

Notes:
- "VERIFIED" for competitors means only the structural fact (file/dir exists)
  from the public GitHub API, NOT that their feature works.
- Runtime/security rows for competitors are NOT VERIFIED because we did not
  execute their code (out of scope, and no fabricated data).
- Our own ranks from issue comments: rank 2/44 by an evidence-density proxy;
  this is NOT the maintainer's actual score.
- Sources: GitHub API contents endpoint for each repo, read 2026-12-22.
