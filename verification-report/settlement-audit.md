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
- `0x444d00f68e82781ccab4ff66e3b30d332860de463077950a3b0edf4716a44a37`
- `0x94160e3b2b6eaa48335ece0b3a46c90a8c8b6cc5022bda173ffcb43b2ad3f60a`
- `0xff8c4fc366e7f968400cdc2c140d8e5cad570abbe3d32846639610d2105cdfbd`
- `0xb8bb5f300d627f714f1d1645c9a11bc0d55aa1cdbb7e69a5b317e662e03434c2`