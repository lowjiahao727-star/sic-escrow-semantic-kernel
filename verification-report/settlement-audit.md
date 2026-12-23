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
- `0x6f2df8dc639be2273b6dbfe95fa16ba41ce8002f43d650690883bad270f7c11c`
- `0x7930100668241927e5de21f77039d808c8392e09f0dd03f52048cd1e8c9c68e3`
- `0xa563a72116c15abf7b3b1fe89feb46d1a1fdfaa856ab76f430041b3908dcd895`
- `0xe4f41f44b17215120f4605b3fecacf4819db9f02b87cdeaa37873a963c042a0f`