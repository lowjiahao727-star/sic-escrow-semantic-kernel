# Settlement audit

- Task: **1** — status `Accepted`
- Poster: `0x90F79bf6EB2c4f870365E785982E1f101E93b906`
- Worker: `0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65`
- Amount: 100.000000 USDC (100000000 base units)
- Fee snapshot: 50 bps

| Check | Result |
| --- | --- |
| task_id_valid | PASS |
| addresses_valid | PASS |
| parties_distinct | PASS |
| status_accepted | PASS |
| fee_matches_protocol | PASS |
| worker_net_matches | PASS |
| poster_spent_exact | PASS |
| escrow_drained | PASS |
| value_conserved | PASS |
| tx_hash_count_exact | PASS |
| tx_hashes_well_formed | PASS |
| tx_hashes_unique | PASS |
| receipt_count_exact | PASS |
| all_receipts_success | PASS |

- Expected fee: 0.500000 USDC; actual: 0.500000 USDC
- Expected worker net: 99.500000 USDC; actual: 99.500000 USDC
- Overall: **PASS**

Transaction hashes:
- `0x258fb3cc24494d4707025942700b047d1afeb9f9c3d46b0ea64aaf3b513c8c7e`
- `0x9bfe861238b41e46ea2cce7e771ef1c6a0d2dc1c999b24a5eb148ed637af6d7e`
- `0xf583b92dea2d143a5765bb3eb360b83b618197a13c38ead6651f335f79fd9bef`
- `0x142ab6fa43987f308c68625c21d71aa74b5365d54564aea2abde19bebd1b7dcc`