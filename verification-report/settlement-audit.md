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
- `0x762499b922ae212bd8162884167e063847e5563aadbf84082169bf52a89ad7ef`
- `0x04da9231f2b19af3d7b6753c10d5958a3cad04dc07dfd2cafe0d948b4ccacc78`
- `0x3aa65d3be6d707fd573d1b4774b1aadf5f74c04cc8c2d7a2aa02e813b64e6130`
- `0x11a4cdd7718dc9897d9134dd82d6813010765856e9ef73c5151f7e409b060084`