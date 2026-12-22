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
- `0x75701a0654c88dcc2ce5de61a1f0387ff346d815b58c862f902a8f6ca0e6a234`
- `0xd72d8a6b12d634cd3d2e0652d21126758184155ae14b3da85a70dadc7e96f81a`
- `0x4a8ff63597f53ec25f41ffb12faf142aecee5761c7c4b3252ee06173aeb4c470`
- `0x27d674f15445b994bdb376ed2a1d76d2dbd93f4b7f2918bd7e02afc7f3e91b39`