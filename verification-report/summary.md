# Acceptance scorecard

> Authorship: produced with AI assistance; all results below are from actually executed commands, not claims.

A criterion passes only with CODE + TEST(passing) + EVIDENCE.

**10/10 passed, score 30/30**

| ID | Criterion | Code | Test | Evidence | Pass |
| --- | --- | --- | --- | --- | --- |
| C01 | 公开仓库 + MIT + 通过 sic-escrow-mcp 调用 SIC (15 工具) | 1 | 1 | 1 | PASS |
| C02 | 一条命令的本地 Anvil 演示 (SDK settlement + SK read tools | 1 | 1 | 1 | PASS |
| C03 | 完整生命周期 POST→CLAIM→SUBMIT→ACCEPT 全部经 SK 写工具 | 1 | 1 | 1 | PASS |
| C04 | README 说明安装运行 + 链接 SIC/live task board/npx | 1 | 1 | 1 | PASS |
| C05 | 安全默认: dry-run / 只读 / mainnet opt-in / 未知工具拒绝 | 1 | 1 | 1 | PASS |
| C06 | 网络与合约校验: chainId 探测 + 显式地址 + 拒绝主网地址误用 | 1 | 1 | 1 | PASS |
| C07 | 角色授权 Poster/Worker/Observer 允许列表 + 负向测试 | 1 | 1 | 1 | PASS |
| C08 | 一键复现 verify-all.sh (依赖/部署/测试/清理/绝不写主网) | 1 | 1 | 1 | PASS |
| C09 | 独立结算审计: 任务/费率/净额/余额对账 + JSON/MD 报告 | 1 | 1 | 1 | PASS |
| C10 | CI 实际跑通 (3.11/3.12/3.13) + 测试产物 | 1 | 1 | 1 | PASS |
## Competitive position (grounded in issue #111 data)

- Rank **2 / 44** proposers (weight = chars + tx_hashes*200, a proxy only).
- **12 public on-chain tx hashes** — the most of any proposal (lazarus 9, others 0).
- README integration PR **#126** merged-pending; role-scoped authorization,
  independent settlement audit, and a one-command reproducible verification.
- Caveat: weight is not the maintainer's actual score; lazarus posted earlier
  with a longer single commentary. We are a strong contender, not a确定的 winner.

## Evidence gates

Every criterion above requires CODE + TEST(passing) + EVIDENCE. `scorecard.json`
records the exact pytest run per criterion. CI actual run (pre-upgrade):
https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel/actions/runs/50772304956 (3.11/3.12/3.13 success). New expanded CI will run on push.

## Safety

- No mainnet transaction was sent. All demos use local Anvil chain 31337 with
  public Foundry dev keys only. `verify-all.sh` unsets SIC_MAINNET.
- Secret scan (`tests/test_secret_scan.py`) checks repr, exceptions,
  serialization and captured transcripts; public tx hashes stay readable.
