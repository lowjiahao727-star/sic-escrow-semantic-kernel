# 验证报告（2026-12-28，本地 Anvil + Base Sepolia 前置检查）

> 结论先行：**Post → Claim → Submit → Accept 全流程已在本地 Anvil 模拟链上真实执行并通过；Base Sepolia 测试网和 Base 主网真实资金往返均未执行。** 本报告不虚报任何测试网或主网成功。

## 执行环境

| 项 | 值 |
|---|---|
| 仓库 | `lowjiahao727-star/sic-escrow-semantic-kernel` @ `d0796385ac18120790415d888aa38c9f31b16f17` |
| Python / Node | 3.12.15 / v24.22.1 |
| Foundry | 1.11.0 (`forge`, `anvil`, `cast`, arm64) |
| 本地链 | Anvil, chainId `31337`, `http://127.0.0.1:18545` |
| 测试 USDC | MockUSDC `0x5fbdb2315678afecb367f032d93f642f64180aa3` |
| SIC Escrow | `0xe7f1725e7734ce288f8367e1bb143e90bb3f0512` |
| 签名密钥 | 公开 Foundry Anvil 开发密钥（无任何真实资金） |
| SIC_MAINNET | 未设置 |

## 本地 Anvil：Post → Claim → Submit → Accept（已执行，PASS）

通过 Semantic Kernel 的 `kernel.invoke` 调用真实 `sic-escrow-mcp@0.1.0` stdio 工具完成，非 mock、非硬编码：

| 步骤 | 工具 | 交易哈希 |
|---|---|---|
| Post | `sic_post_task` | `0xe78956d972d88b575a1e736583836b3d6d87cb61826b07837b4a1a7920d997f9` |
| Claim | `sic_claim` | `0x7930100668241927e5de21f77039d808c8392e09f0dd03f52048cd1e8c9c68e3` |
| Submit | `sic_submit` | `0xa563a72116c15abf7b3b1fe89feb46d1a1fdfaa856ab76f430041b3908dcd895` |
| Accept | `sic_accept` | `0xe4f41f44b17215120f4605b3fecacf4819db9f02b87cdeaa37873a963c042a0f` |

另一次完整结算审计记录（`verification-report/transaction-receipts.json`）：
- `0x54db6bca95b72eb95f64a2c7418f2bfffbce0f10076b1fe822c87d59dce69cdc`
- `0x7930100668241927e5de21f77039d808c8392e09f0dd03f52048cd1e8c9c68e3`
- `0xa563a72116c15abf7b3b1fe89feb46d1a1fdfaa856ab76f430041b3908dcd895`
- `0xe4f41f44b17215120f4605b3fecacf4819db9f02b87cdeaa37873a963c042a0f`

全部 receipt status = `0x1`，任务终态 `Accepted`。

### 余额变化（base units，1 USDC = 1,000,000）

| 账户 | 前 | 后 | 变化 |
|---|---|---|---|
| Poster `0x90F7...b906` | 10,000,000,000 | 9,999,000,000 | −1,000,000 (−1.000000 USDC) |
| Worker `0x15d3...a665` | 0 | 995,000 | +995,000 (+0.995000 USDC) |
| Treasury `0x7099...79C8` | 0 | 5,000 | +5,000 (+0.005000 USDC，50 bps) |
| Escrow 锁定 | 1,000,000 | 0 | −1,000,000（已清空） |

独立结算审计 14/14 项 PASS（`verification-report/balance-reconciliation.json`、`settlement-audit.md`）：价值守恒、费率匹配、worker 净额、poster 精确扣款、托管归零、交易哈希唯一且全部成功。

## 测试结果

- `python3 -m pytest tests/ -q`：**478 passed, 10 warnings**（`verification-report/showcase-summary.txt`）
- `ruff check`：All checks passed
- `mypy`：clean
- `verify-all.sh`：VERIFY_ALL_PASS，exit 0
- `verify_evidence_manifest.py`：`ok: true`，13 份证据，SHA256 清单一致
- 得分卡：9/10 PASS，1 项 NOT VERIFIED（主网资金路径，**未执行**）

## 安全检查（15/15 PASS）

来自 `examples/security_showcase.py` 与 `verification-report/security-results.json`：

1. S1 Observer → `sic_post_task` 拒绝
2. S2 Worker → poster-only `sic_accept` 拒绝
3. S3 直接访问原始 MCP 插件无法绕过护栏
4. S4 receipt None/timeout/error/malformed 不被误判为失败
5. S5 证据/SHA256 篡改被检出
6. S6 过期/伪造密钥不被 Observer 转发
7. S7 未知角色拒绝
8. S8 重放写授权拒绝
9. S9 重复 claim/submit 被状态机阻断
10. S10 终态重复 accept 被阻断
11. S11 伪造 task id 在派发前被拒绝
12. S12 畸形/kwargs 注入无法重定向工具
13. S13 含机密的恶意 RPC URL 被拒绝/脱敏
14. S14 畸形/超大 MCP 返回无法伪造成功
15. S15 被篡改的 receipt 数值被审计拒绝

权限矩阵：`observer` 仅 5 个只读工具；`poster` 12 个；`worker` 8 个；`arbiter` 6 个；未知工具拒绝；`mainnet_gate` = urlparse + `eth_chainId` 探测；私钥脱敏仅保留公开 tx hash。

## Base Sepolia 测试网：已核查，未执行

只读探测结果：
- RPC `https://base-sepolia-rpc.publicnode.com` 可达，`eth_chainId = 0x14a34` (84532)
- Circle 测试 USDC `0x036CbD53842c5426634e7929541eC2318f3dCF7e` 有合约代码 1798 bytes，`decimals = 6`
- 上游 `script/DeployV04BaseSepolia.s.sol` 仅允许 84532，禁止 Base 主网 USDC 地址，部署参数上限 100 USDC/任务、1000 USDC 总额

**未执行原因**：无测试网钱包私钥，且公共水龙头（Circle / QuickNode / Google Cloud / Chainlink）均要求 reCAPTCHA 或钱包连接/主网 ETH 余额，无法在无人工交互下自动领取测试 ETH 和测试 USDC。因此 **Base Sepolia 上的 Post → Claim → Submit → Accept 未执行，不报 PASS**。

已提供两套可执行脚本，硬拒绝 8453 主网和非 84532 链，内置 Circle test USDC 地址：
- `examples/base_sepolia_deploy_and_roundtrip.sh`：给一个专用 Sepolia 私钥（需先领到测试 ETH 与测试 USDC），自动部署 `SICEscrow` (mainnetEnabled=false) → 派生并注资 worker → 执行 Post → Claim → Submit → Accept → 核对余额并写 `verification-report/base-sepolia-roundtrip.json`。
- `examples/base_sepolia_roundtrip.py`：针对已部署的 `SIC_ESCROW_ADDRESS` 直接跑完整往返。

```bash
export SIC_SEPOLIA_KEY=0xYOUR_TESTNET_KEY
./examples/base_sepolia_deploy_and_roundtrip.sh
```

## Base 主网真实资金往返：未执行

**明确声明：Base 主网（8453）真实 USDC 往返尚未执行。** 本机没有可签名私钥，也没有真实 USDC/ETH；仓库默认拒绝主网写入（`SIC_MAINNET` 未设置、`SIC_MCP_ALLOW_WRITES=false`）。主网合约虽然在线（Escrow `0x6a156bb17046cb941b79ac7691b242163f98a472` 8076 bytes、USDC `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` 1852 bytes，`eth_chainId = 0x2105`），但**没有任何主网交易被发送**。

## 复现命令

```bash
pip install -e ".[dev]"
export PATH="$HOME/.foundry/bin:$PATH"
./verify.sh
```

全部结果保存在 `verification-report/`，证据清单经 SHA256 绑定校验。
