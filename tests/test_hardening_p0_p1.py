"""P0/P1 hardening: pre-settlement verification, task evidence, hash-chained audit."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sic_semantic_kernel import pre_settlement
from sic_semantic_kernel.hash_audit import HashChainedAuditLog
from sic_semantic_kernel.task_evidence import (
    MANIFEST_VERSION,
    EvidenceError,
    build_manifest,
    verify_manifest,
)

ESCROW = "0x" + "ab" * 20
POSTER = "0x" + "11" * 20
WORKER = "0x" + "22" * 20


class FakeCfg:
    rpc_url = "http://127.0.0.1:8545"
    chain_id = 31337
    escrow = ESCROW
    signer = POSTER

    @property
    def _chain_prober(self):
        return lambda _u: 31337


def test_pre_settlement_blocks_terminal_and_unsubmitted():
    cfg = FakeCfg()
    terminal = pre_settlement.offline_task_reader(status="Accepted", poster=POSTER, worker=WORKER)
    with pytest.raises(pre_settlement.PreSettlementError, match="already settled"):
        pre_settlement.verify_before_settlement(cfg, "sic_accept", {"taskId": "1"}, task_reader=terminal)
    open_task = pre_settlement.offline_task_reader(status="Open", poster=POSTER, worker=WORKER)
    with pytest.raises(pre_settlement.PreSettlementError, match="unexpected status"):
        pre_settlement.verify_before_settlement(cfg, "sic_accept", {"taskId": "1"}, task_reader=open_task)


def test_pre_settlement_blocks_result_hash_mismatch_and_wrong_poster():
    cfg = FakeCfg()
    reader = pre_settlement.offline_task_reader(poster=WORKER, worker=WORKER)
    with pytest.raises(pre_settlement.PreSettlementError, match="not the task poster"):
        pre_settlement.verify_before_settlement(cfg, "sic_accept", {"taskId": "1"}, task_reader=reader)
    cfg2 = FakeCfg(); cfg2.signer = POSTER
    good = pre_settlement.offline_task_reader(poster=POSTER, worker=WORKER)
    with pytest.raises(pre_settlement.PreSettlementError, match="resultHash does not match"):
        pre_settlement.verify_before_settlement(cfg2, "sic_accept", {"taskId": "1"},
                                                expected_result="not the submitted result",
                                                task_reader=good)


def test_task_evidence_manifest_verifies_and_detects_tampering(tmp_path):
    (tmp_path / "proof.txt").write_text("result-proof")
    m = build_manifest(tmp_path, chain_id=84532, escrow_address=ESCROW, task_id=7,
                       spec_hash="0x" + "11" * 32, poster=POSTER, worker=WORKER,
                       files=["proof.txt"])
    assert m.manifest_version == MANIFEST_VERSION
    exp = {"chain_id": 84532, "escrow_address": ESCROW, "task_id": 7, "worker": WORKER}
    assert verify_manifest(tmp_path, m, expected=exp)["ok"] is True
    (tmp_path / "proof.txt").write_text("TAMPERED")
    r = verify_manifest(tmp_path, m, expected=exp)
    assert r["ok"] is False and any("sha256 mismatch" in i for i in r["issues"])
    assert verify_manifest(tmp_path, m, expected={"task_id": 8})["ok"] is False


def test_task_evidence_rejects_traversal_and_symlink(tmp_path):
    with pytest.raises(EvidenceError):
        build_manifest(tmp_path, chain_id=1, escrow_address=ESCROW, task_id=1,
                       spec_hash="0x" + "11" * 32, poster=POSTER, worker=WORKER,
                       files=["../secret.txt"])
    (tmp_path / "target.txt").write_text("ok")
    (tmp_path / "link.txt").symlink_to(tmp_path / "target.txt")
    with pytest.raises(EvidenceError, match="symlink"):
        build_manifest(tmp_path, chain_id=1, escrow_address=ESCROW, task_id=1,
                       spec_hash="0x" + "11" * 32, poster=POSTER, worker=WORKER,
                       files=["link.txt"])


def test_hash_chained_audit_detects_tamper_delete_reorder_and_secret(tmp_path):
    p = tmp_path / "audit.jsonl"
    log = HashChainedAuditLog(p)
    log.append({"tool": "sic_post_task", "allowed": True})
    log.append({"tool": "sic_accept", "allowed": True})
    log.append({"note": "secret 0x" + "ab" * 32})
    rep = log.verify()
    assert rep["ok"] is True and rep["count"] == 3
    assert "[REDACTED]" in p.read_text()
    assert "ab" * 32 not in p.read_text()
    lines = p.read_text().splitlines()
    tampered = [json.loads(x) for x in lines]
    tampered[1]["body"]["tool"] = "sic_cancel"
    p.write_text("\n".join(json.dumps(x, sort_keys=True) for x in tampered) + "\n")
    assert log.verify()["ok"] is False
    p.write_text("\n".join(lines[:2]) + "\n")
    assert log.verify()["ok"] is True  # prefix truncation is detect only via external head
    p.write_text("\n".join(lines[1:]) + "\n")
    assert log.verify()["ok"] is False  # deletion of first entry breaks chain
    p.write_text("\n".join([lines[1], lines[0], lines[2]]) + "\n")
    assert log.verify()["ok"] is False
    p.write_text("\n".join(lines) + "\n")
    assert log.verify()["ok"] is True


def test_verify_for_settlement_enforces_manifest_binding(tmp_path):
    from sic_semantic_kernel.task_evidence import verify_for_settlement
    (tmp_path / "proof.txt").write_text("result-proof")
    m = build_manifest(tmp_path, chain_id=31337, escrow_address=ESCROW, task_id=1,
                       spec_hash="0x" + "11" * 32, result_hash="0x" + "22" * 32,
                       poster=POSTER, worker=WORKER, files=["proof.txt"])
    mp = tmp_path / "manifest.json"
    mp.write_text(json.dumps(m.to_dict(), indent=2))

    class T:
        poster = POSTER
        worker = WORKER
        spec_hash = "0x" + "11" * 32
        result_hash = "0x" + "22" * 32

    rep = verify_for_settlement(FakeCfg(), 1, T(), manifest_path=mp)
    assert rep["ok"] is True
    with pytest.raises(EvidenceError, match="binding mismatch"):
        verify_for_settlement(FakeCfg(), 2, T(), manifest_path=mp)
    (tmp_path / "proof.txt").write_text("TAMPERED")
    with pytest.raises(EvidenceError, match="sha256 mismatch"):
        verify_for_settlement(FakeCfg(), 1, T(), manifest_path=mp)


def test_evidence_and_audit_cli_are_independent(tmp_path):
    import subprocess

    from sic_semantic_kernel.hash_audit import HashChainedAuditLog

    (tmp_path / "proof.txt").write_text("ok")
    m = build_manifest(tmp_path, chain_id=84532, escrow_address=ESCROW, task_id=3,
                       spec_hash="0x" + "11" * 32, poster=POSTER, worker=WORKER, files=["proof.txt"])
    mp = tmp_path / "m.json"
    mp.write_text(json.dumps(m.to_dict()))
    r = subprocess.run([sys.executable, "-m", "sic_semantic_kernel.task_evidence", str(mp), "task_id=3"],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0 and json.loads(r.stdout)["ok"] is True
    r2 = subprocess.run([sys.executable, "-m", "sic_semantic_kernel.task_evidence", str(mp), "task_id=4"],
                        capture_output=True, text=True, check=False)
    assert r2.returncode == 1 and json.loads(r2.stdout)["ok"] is False

    lp = tmp_path / "audit.jsonl"
    log = HashChainedAuditLog(lp)
    log.append({"tool": "sic_post_task"})
    r3 = subprocess.run([sys.executable, "-m", "sic_semantic_kernel.hash_audit", str(lp)],
                        capture_output=True, text=True, check=False)
    assert r3.returncode == 0 and json.loads(r3.stdout)["ok"] is True
    lp.write_text(lp.read_text().replace("sic_post_task", "sic_accept"))
    r4 = subprocess.run([sys.executable, "-m", "sic_semantic_kernel.hash_audit", str(lp)],
                        capture_output=True, text=True, check=False)
    assert r4.returncode == 1 and json.loads(r4.stdout)["ok"] is False
