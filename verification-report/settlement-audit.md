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
- `0x7af4736e55617985894bf890ee179391f721a6f704c3de3ebe4ebde0a38a9c60`
- `0x3143bc4a4289887df34736eb34ef3c846a2001c71faad5c612d35a2f9948739e`
- `0x96d437a3991f8190bbf96b991bff71f7fe4cea3e7f33ed8a9a40f1fde63f05b6`
- `0xeffdc28c9e7f03409b19e8ea979d5af78860fb97a9eb760f3e0db8f9117bd066`