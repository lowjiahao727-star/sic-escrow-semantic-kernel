# Acceptance scorecard

A criterion passes only with CODE + TEST(passing) + EVIDENCE.

**9/10 PASS, FAIL=0, NOT VERIFIED=1, NOT RUN=0**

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
| C10 | CI 实际跑通 (3.11/3.12/3.13) + 测试产物 | 1 | 1 | 0 | NOT VERIFIED |