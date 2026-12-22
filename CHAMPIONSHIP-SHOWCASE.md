# Championship Showcase — Semantic Kernel × SIC (30-second reviewer brief)

**What this is:** a Microsoft Semantic Kernel integration that loads the
published `sic-escrow-mcp@0.1.0` stdio server and exposes all 15 SIC tools as
protected SK functions. Two independent Agents (poster / worker, plus arbiter
for disputes) hire, pay and resolve tasks on a **local Anvil** with mock USDC.
MIT licensed. No mainnet transaction, no real key, no real money.

## Why a judge should keep reading (30 seconds)

| Dimension | Evidence in this repo |
|---|---|
| Framework-native | `examples/sk_agent_demo.py`: 4 real `kernel.invoke()` calls; `examples/sk_edge_demo.py`: 8 real `kernel.invoke()` calls (dispute→resolve, cancel, refund). Not a Python wrapper pretending to be an Agent. |
| Real chain | `verification-report/ultimate/sk-agent-execution.json` / `sk-edge-execution.json`: real Anvil tx hashes, receipts `0x1`, integer USDC deltas (worker +0.995 / treasury +0.005 / escrow 0). |
| Security | Single frozen authorization config; one-time HMAC approval tokens with durable cross-process consumption; persistent JSONL budget ledger counting UNCERTAIN exposure; exact Decimal USDC; NoRedirect RPC; secret redaction. |
| Reproducibility | One command: `./scripts/showcase.sh` auto-clones/pins upstream `siccfo/sic-escrow@834b12de`, starts Anvil, runs 11 stages. 322 tests, Ruff/Mypy clean, wheel+sdist build, independent evidence verifier. |
| Honesty | AI-assisted, self-generated evidence, no third-party audit; CI run `51077541325` has macOS 3.13 CANCELLED (not PASS); 15 security showcase checks are unit/fake-MCP, not on-chain attacks. |

## One-command reproduction (clean machine)

```bash
git clone https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel.git
cd sic-escrow-semantic-kernel
python3 -m pip install -e ".[dev]"
curl -L https://foundry.paradigm.xyz | bash && source ~/.bashrc && foundryup
./scripts/showcase.sh
```

Expected tail (real recorded output):

```
[SK] sic_post_task tx=0x4bcd80f8... kernel_invoked=True audit=2
[SK] sic_claim     tx=0x79301006... kernel_invoked=True audit=2
[SK] sic_submit    tx=0x01fe9f3e... kernel_invoked=True audit=2
[SK] sic_accept    tx=0xe4f41f44... kernel_invoked=True audit=2
SK_AGENT: PASS
[SK-EDGE] sic_dispute ... [SK-EDGE] sic_resolve ... [SK-EDGE] sic_cancel ... [SK-EDGE] sic_refund ...
SK_EDGE: PASS
CONCURRENCY: 5/5 PASS | RECOVERY: 6/6 PASS | SECURITY_SHOWCASE: 15/15 PASS
scorecard: 9/10 PASS
SHOWCASE_PASS — all stages executed locally; no mainnet transaction was sent.
```

## Architecture (one paragraph)

`SicMcpClient` owns a private MCP stdio subprocess with `load_tools=True` only
on that private plugin; the Agent Kernel receives **only protected functions**
registered by `ProtectedKernelTools`. Every call passes through a single
authorization gate (`client.frozen_config()` + `tools.call_tool`): role/key
binding, one-time approval, budget reservation, chain re-probe, and redacted
dispatch. Budget and approval state are append-only JSONL journals with
cross-process locks and crash recovery. See `verification-report/ultimate-audit/tool-budget-policy.md`.

## Security guarantees (exact, no overclaim)

- Observer receives no write tools and no signing key.
- Public field mutations after connect cannot change authorization.
- Approval tokens are HMAC-signed, TTL/tool/parameter-bound, one-time, durable, and never reach MCP kwargs.
- UNCERTAIN transaction outcomes keep budget exposure counted; no blind retry.
- Base mainnet refused unless `SIC_MAINNET` opt-in; no mainnet tx in this repo.
- **Not implemented / accepted risk:** cross-host distributed approval store (interface ready), cross-process tx-recovery journal, third-party audit.

## Judge verification commands

```bash
python3 -m pytest tests/ -q                       # 322 passed
python3 -m ruff check src/ tests/ examples/       # clean
python3 -m mypy src/sic_semantic_kernel --ignore-missing-imports  # clean
python3 scripts/verify_evidence_manifest.py       # ok: true (78 immutable + 15 runtime)
python3 examples/sk_agent_demo.py                  # SK_AGENT: PASS
python3 examples/sk_edge_demo.py                   # SK_EDGE: PASS
```

CI truth: run `51145471054` (HEAD `7ff629b4`) failed at the strict scorecard
step because C10 CI evidence is NOT VERIFIED before a run finishes (all
completed test jobs passed 322 unit tests, ruff, mypy, live schema parity).
The workflow now has a dedicated `scorecard` job that binds live GitHub
Actions evidence and runs the strict C10 gate; check the latest run on master.
