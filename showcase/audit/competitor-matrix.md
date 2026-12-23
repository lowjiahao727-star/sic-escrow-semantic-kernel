# Competitor matrix (honest, evidence-limited)

Criteria (weight): Security enforcement 20, framework-native Agent 15,
real Anvil lifecycle 15, transaction recovery 15, roles+budget 10,
adversarial tests 10, reproducibility/CI 10, install/docs 5.

## Our project (independently verified this audit)
| Criterion | Status | Evidence |
| --- | --- | --- |
| Security enforcement | PARTIAL VERIFIED | 15 attack unit checks (layer=fake-MCP/unit, NOT real attack), role/frozen/key fixes, redaction tests |
| Framework-native Agent | VERIFIED (deterministic) | sk_agent_demo.py: 4 real kernel.invoke calls, 4 tx, audit events; real-model mode NOT RUN |
| Real Anvil lifecycle | VERIFIED | lifecycle_demo.py 7/7 (assign/submit/accept/cancel/dispute/resolve), real-mcp-e2e 9/9 |
| Transaction recovery | VERIFIED (partial) | recovery 6/6 real injection; cross-process journal NOT IMPLEMENTED (accepted risk) |
| Roles + budget | VERIFIED | 4-role matrix, budget.py 7 tests, kernel authorization 13 tests |
| Adversarial tests | PARTIAL VERIFIED | 15 showcase checks are unit/fake-MCP (honest layer), real Anvil concurrency 5/5 |
| Reproducibility/CI | PARTIAL | wheel/sdist build PASS; CI run 51014460038 overall FAILURE (2 macOS cancelled); C10 now rejects cancelled |
| Install/docs | PARTIAL | README/REPRODUCE/SECURITY exist; stale counts being synced |

## Competitors (PydanticAI/ElizaOS/Google ADK/smolagents/Mastra/LlamaIndex/OpenAI Agents SDK/n8n/CrewAI)
- Their runtime/security capabilities: NOT VERIFIED (we did not execute their code this audit).
- Structurally verified earlier: several have CI/tests/examples/demo directories and
  mature ecosystems, production docs and community adoption.
- We do NOT claim a numeric rank. Proxy weights (chars+tx_hashes*200) in older
  reports are explicitly NOT an official score.

## Real gaps vs strongest competitors
- Single framework (Semantic Kernel) vs multi-framework/multi-LLM support.
- AI-assisted, self-generated evidence vs third-party audits/established ecosystems.
- Cross-process recovery journal and real-model Agent mode not implemented.
- macOS CI runner cancellations reduce reproducibility confidence.

## Real advantages (with evidence)
- Four-role least privilege + application budget layer (few competitors document this).
- True wire-level MCP capture (23 JSON-RPC frames) + real Anvil evidence.
- 15 adversarial unit checks + real concurrency/recovery fault injection.
