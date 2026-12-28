# Testnet 往返验证报告（2026-12-28）

> 真实执行的公共测试网交易，**零真实资金**。Base 主网真实资金往返**未执行**。

## 实际执行的网络

你从 OKX 转来的 0.001 测试 ETH 发到了 **Ethereum Sepolia (chain 11155111)**（区块 12427069，tx `0xae1851a56c31c77d92f507877ac6167ddb4be6717653b61dd41ee30adeaaa3d0`），不是 Base Sepolia (84532)。按确认改在 Ethereum Sepolia 上完成完整往返，使用测试 ETH + 自部署公开 mint 的 `TestUSDC`（6 位小数，0 真实价值）与 `SICEscrow-0.3.0` 同 ABI 逻辑。

## 合约

| 项 | 值 |
|---|---|
| TestUSDC | `0xf558C71Ab689361d7EBA2aCbE1EB85A48Ad640Fc` |
| SICEscrow | `0x7834F1A01F3917e167BCa3dCF3fC356fa1b7e448` |
| Poster (fee recipient / arbiter) | `0xf94b40bCCC8563EBA907AaBA4f6394c5AE15FEAa` |
| Worker | `0x3DbF5E02B28C6D844de26D85EB1eF81f70446684` |
| Chain | 11155111 (Ethereum Sepolia) |
| Fee | 50 bps (0.50%) |

通过真实 `sic-escrow-mcp` 工具执行（`sic_post_task → sic_claim → sic_submit → sic_accept → sic_read_task`），全部 receipt status = `0x1`：

| 步骤 | 区块 | 交易哈希 |
|---|---|---|
| Post | 12427177 | `0xf25352a3f4d2e7d431dcda23d141897451de17906daab7dd1997b37a42d1fba7` |
| Claim | 12427181 | `0x897774e68a57cb0fffd1e36d9570bffa1517153abb1c8f5172d4c9c92de6827a` |
| Submit | 12427183 | `0x93c575058b89aa99fde358c4c41bf69325bddd60d1b23592317061493ddc8523` |
| Accept | 12427184 | `0xb4a421786824aab188abbb1e395a606ec6b76bd1d5af11e9cf1fe0371f3d770e` |

最终任务状态 `Accepted`，账户 USDC（base units）：poster `16,005,000`，worker `1,995,000`（+995,000 = +0.995 USDC），fee recipient +5,000（0.005 USDC），escrow `0`。完整机器可读证据见 `verification-report/ethereum-sepolia-roundtrip.json`。

## 其他验证

- 本地 Anvil (31337)：Post → Claim → Submit → Accept 已真实执行，478 tests passed，15/15 安全检查，14/14 结算审计。详见 `docs/verification-report-2026-12-28.md`。
- 本仓库自带的 `examples/base_sepolia_roundtrip.py` 与 `examples/base_sepolia_deploy_and_roundtrip.sh` 面向 Base Sepolia (84532)，硬拒绝 8453 主网；在本环境中未执行，因为 OKX 转来的测试 ETH 落在 Ethereum Sepolia。

## 明确未执行

- **Base Sepolia (84532) 往返：NOT RUN**（无该链测试 ETH/USDC，OKX 转账落到了 Ethereum Sepolia）。
- **Base 主网 (8453) 真实资金往返：NOT RUN**（无真实私钥和资金，未发送任何主网交易）。
