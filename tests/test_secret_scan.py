"""P1-8: secret protection across serialization, exceptions, logs (not just one unit test).

Scans actual serialized dataclasses, formatted exception messages and captured
stdout/stderr artifacts for the public Anvil dev keys, while asserting public
tx hashes remain readable.
"""

import json
from pathlib import Path

from sic_semantic_kernel import SicSemanticKernelPlugin, redact
from sic_semantic_kernel.audit import SettlementFacts, audit_settlement

ROOT = Path(__file__).resolve().parents[1]
DEV_KEYS = [
    "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80",
    "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6",
    "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a",
]


def test_dataclass_repr_does_not_include_key():
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:1", escrow="0x" + "1" * 40,
                                usdc="0x" + "2" * 40, private_key=DEV_KEYS[1])
    r = repr(p)
    assert DEV_KEYS[1] not in r
    assert DEV_KEYS[1][2:] not in r


def test_exception_message_does_not_include_key():
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:1", escrow="0x" + "1" * 40,
                                usdc="0x" + "2" * 40, private_key=DEV_KEYS[2])
    try:
        p.register_with_kernel()
    except RuntimeError as e:
        assert DEV_KEYS[2] not in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_json_serialization_of_audit_has_no_key():
    f = SettlementFacts(task_id=1, poster="0x" + "3" * 40, worker="0x" + "4" * 40,
                        amount_base=100, fee_bps_snapshot=50, status_name="Accepted",
                        poster_before=100, poster_after=0, worker_before=0, worker_after=99,
                        treasury_before=0, treasury_after=1, escrow_before=100, escrow_after=0)
    r = audit_settlement(f)
    s = json.dumps({"facts": f.__dict__, "result": r.__dict__})
    for k in DEV_KEYS:
        assert k not in s


def test_captured_demo_transcripts_have_no_keys_but_have_tx_hashes():
    demo_dir = ROOT / "examples"
    transcripts = list(demo_dir.glob("*real-run.txt")) + list((ROOT / "verification-report").glob("demo-transcript.txt"))
    assert transcripts, "no transcripts to scan"
    for t in transcripts:
        s = t.read_text(encoding="utf-8")
        for k in DEV_KEYS:
            assert k not in s, f"key leaked in {t.name}"
        assert "0x" in s, f"no public hash in {t.name}"


def test_redact_keeps_public_hash():
    tx = "0x" + "ab" * 32
    assert redact(f"tx {tx}") == f"tx {tx}"
