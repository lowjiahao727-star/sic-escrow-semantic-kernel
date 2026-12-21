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
- `0x99a04a5236c62eb309dd7388ed0bdda24e202c2944ff734aea52a3bd5e3fd869`
- `0xfff3d81b2212a06af4b9253789738f84a9e899b3779120ce34f4ea2e7bbec07c`
- `0xb3e351dde94a13ba12a55293a7e401fe537e25dbcb377b2bcdb4b8858dcd46c4`
- `0xb0a112996f00b928f242eeb716666356509a6b58dc66bb9bc1407504fe9da3fe`