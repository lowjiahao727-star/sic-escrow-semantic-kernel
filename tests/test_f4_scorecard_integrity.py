"""F4: scorecard integrity bypass regression tests.

Covers: integrity failure in both modes, manifest hash tampering, commit
mismatch, missing CI evidence (only explicit local mode may pass), test
failure, FAIL criteria, NOT RUN criteria and non-C10 NOT VERIFIED criteria.
"""
from __future__ import annotations

import hashlib
import json

from sic_semantic_kernel import scorecard as sc
from sic_semantic_kernel.evidence import manifest_integrity


def _criteria(not_verified=("C10",), fail=(), not_run=()):
    out = []
    for i in range(1, 11):
        cid = f"C{i:02d}"
        if cid in fail:
            status = "FAIL"
        elif cid in not_run:
            status = "NOT RUN"
        elif cid in not_verified:
            status = "NOT VERIFIED"
        else:
            status = "PASS"
        out.append({"id": cid, "title": cid, "code_ok": True,
                    "test_ok": status == "PASS",
                    "evidence_ok": status == "PASS", "status": status})
    return out


def _data(*, integrity_ok, integrity_ok_local, test_exit_code=0, fail=0,
          not_verified=1, not_run=0, passed=9, commit="abc", current="abc",
          criteria=None):
    if criteria is None:
        criteria = _criteria()
    return {
        "summary": {"total": len(criteria), "PASS": passed, "FAIL": fail,
                    "NOT VERIFIED": not_verified, "NOT RUN": not_run,
                    "test_exit_code": test_exit_code, "commit": commit},
        "criteria": criteria,
        "integrity": {"integrity_ok": integrity_ok,
                      "integrity_ok_local": integrity_ok_local,
                      "current_commit": current},
    }


def _run(monkeypatch, data, *, allow, tmp_path):
    # Never write scorecard artifacts into the repository during tests.
    monkeypatch.setattr(sc, "ROOT", tmp_path)
    monkeypatch.setattr(sc, "integrated_evaluate", lambda: data)
    return sc.main(allow_not_verified=allow)


def test_f4_integrity_failure_fails_both_modes(monkeypatch, tmp_path):
    d = _data(integrity_ok=False, integrity_ok_local=False)
    assert _run(monkeypatch, d, allow=True, tmp_path=tmp_path) == 1
    assert _run(monkeypatch, d, allow=False, tmp_path=tmp_path) == 1


def test_f4_commit_mismatch_fails_local_mode(monkeypatch, tmp_path):
    d = _data(integrity_ok=False, integrity_ok_local=True,
              commit="abc", current="def")
    assert _run(monkeypatch, d, allow=True, tmp_path=tmp_path) == 1
    assert _run(monkeypatch, d, allow=False, tmp_path=tmp_path) == 1


def test_f4_missing_ci_evidence_only_local_mode_passes(monkeypatch, tmp_path):
    # integrity_ok False = missing external CI evidence; local integrity OK.
    d = _data(integrity_ok=False, integrity_ok_local=True)
    assert _run(monkeypatch, d, allow=True, tmp_path=tmp_path) == 0
    assert _run(monkeypatch, d, allow=False, tmp_path=tmp_path) == 1


def test_f4_test_failure_fails_both_modes(monkeypatch, tmp_path):
    d = _data(integrity_ok=False, integrity_ok_local=False, test_exit_code=1,
              fail=10, not_verified=0, passed=0)
    assert _run(monkeypatch, d, allow=True, tmp_path=tmp_path) == 1
    assert _run(monkeypatch, d, allow=False, tmp_path=tmp_path) == 1


def test_f4_fail_criteria_fail_both_modes(monkeypatch, tmp_path):
    crit = _criteria(not_verified=(), fail=("C03",))
    d = _data(integrity_ok=False, integrity_ok_local=True, fail=1,
              not_verified=0, passed=9, criteria=crit)
    assert _run(monkeypatch, d, allow=True, tmp_path=tmp_path) == 1
    assert _run(monkeypatch, d, allow=False, tmp_path=tmp_path) == 1


def test_f4_not_run_fails_both_modes(monkeypatch, tmp_path):
    crit = _criteria(not_verified=(), not_run=("C05",))
    d = _data(integrity_ok=False, integrity_ok_local=True, not_run=1,
              not_verified=0, passed=9, criteria=crit)
    assert _run(monkeypatch, d, allow=True, tmp_path=tmp_path) == 1
    assert _run(monkeypatch, d, allow=False, tmp_path=tmp_path) == 1


def test_f4_non_ci_not_verified_fails_local_mode(monkeypatch, tmp_path):
    crit = _criteria(not_verified=("C10", "C03"))
    d = _data(integrity_ok=False, integrity_ok_local=True, not_verified=2,
              passed=8, criteria=crit)
    assert _run(monkeypatch, d, allow=True, tmp_path=tmp_path) == 1


def test_f4_manifest_hash_mismatch_detected(tmp_path):
    root = tmp_path
    ev = root / "verification-report" / "e.json"
    ev.parent.mkdir(parents=True, exist_ok=True)
    ev.write_text('{"a": 1}', encoding="utf-8")
    h = hashlib.sha256(ev.read_bytes()).hexdigest()
    manifest = root / "verification-report" / "ultimate-audit" / "evidence-manifest.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    rel = "verification-report/e.json"
    bundle = hashlib.sha256(f"{rel}:{h}".encode()).hexdigest()
    manifest.write_text(json.dumps({
        "evidence": [{"path": rel, "sha256": h}],
        "runtime_generated": [],
        "bundle_tree_sha": bundle,
    }), encoding="utf-8")
    assert manifest_integrity(manifest, root)["ok"] is True
    ev.write_text('{"a": 2}', encoding="utf-8")  # tamper, hash not updated
    r = manifest_integrity(manifest, root)
    assert r["ok"] is False
    assert any("sha256 mismatch" in i for i in r["issues"])


def test_f4_unregistered_evidence_detected(tmp_path):
    root = tmp_path
    ev = root / "verification-report" / "e.json"
    ev.parent.mkdir(parents=True, exist_ok=True)
    ev.write_text('{"a": 1}', encoding="utf-8")
    h = hashlib.sha256(ev.read_bytes()).hexdigest()
    manifest = root / "verification-report" / "ultimate-audit" / "evidence-manifest.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    rel = "verification-report/e.json"
    bundle = hashlib.sha256(f"{rel}:{h}".encode()).hexdigest()
    manifest.write_text(json.dumps({
        "evidence": [{"path": rel, "sha256": h}],
        "runtime_generated": [],
        "bundle_tree_sha": bundle,
    }), encoding="utf-8")
    (root / "verification-report" / "forged.json").write_text("{}", encoding="utf-8")
    r = manifest_integrity(manifest, root)
    assert r["ok"] is False
    assert any("unregistered evidence file" in i for i in r["issues"])


def _base_manifest(tmp_path):
    root = tmp_path
    ev = root / "verification-report" / "e.json"
    ev.parent.mkdir(parents=True, exist_ok=True)
    ev.write_text('{"a": 1}', encoding="utf-8")
    h = hashlib.sha256(ev.read_bytes()).hexdigest()
    manifest = root / "verification-report" / "ultimate-audit" / "evidence-manifest.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    rel = "verification-report/e.json"
    bundle = hashlib.sha256(f"{rel}:{h}".encode()).hexdigest()
    manifest.write_text(json.dumps({
        "evidence": [{"path": rel, "sha256": h}],
        "runtime_generated": [],
        "bundle_tree_sha": bundle,
    }), encoding="utf-8")
    return root, manifest, h


def test_f4_manifest_rejects_path_traversal_and_absolute(tmp_path):
    root, manifest, h = _base_manifest(tmp_path)
    for bad in ("../outside.json", "/etc/passwd"):
        m = json.loads(manifest.read_text())
        m["evidence"].append({"path": bad, "sha256": h})
        manifest.write_text(json.dumps(m))
        r = manifest_integrity(manifest, root)
        assert r["ok"] is False
        assert any("unsafe evidence path" in i for i in r["issues"]), r["issues"]


def test_f4_manifest_rejects_symlink_evidence(tmp_path):
    root, manifest, _h = _base_manifest(tmp_path)
    target = root / "outside.json"
    target.write_text('{"a": 1}', encoding="utf-8")
    ev = root / "verification-report" / "link.json"
    ev.symlink_to(target)
    m = json.loads(manifest.read_text())
    m["evidence"].append({"path": "verification-report/link.json",
                          "sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
    manifest.write_text(json.dumps(m))
    r = manifest_integrity(manifest, root)
    assert r["ok"] is False
    assert any("symlink evidence file" in i for i in r["issues"]), r["issues"]


def test_f4_manifest_duplicate_entry_detected(tmp_path):
    root, manifest, h = _base_manifest(tmp_path)
    m = json.loads(manifest.read_text())
    m["evidence"].append({"path": "verification-report/e.json", "sha256": h})
    manifest.write_text(json.dumps(m))
    r = manifest_integrity(manifest, root)
    assert r["ok"] is False
    assert any("duplicate evidence entry" in i for i in r["issues"])


def test_f4_manifest_case_duplicate_detected(tmp_path, monkeypatch):
    from sic_semantic_kernel import evidence as ev_mod
    root, manifest, h = _base_manifest(tmp_path)
    monkeypatch.setattr(ev_mod.os.path, "normcase", lambda s: s.lower())
    m = json.loads(manifest.read_text())
    m["evidence"].append({"path": "verification-report/E.json", "sha256": h})
    manifest.write_text(json.dumps(m))
    r = manifest_integrity(manifest, root)
    assert r["ok"] is False
    assert any("duplicate evidence entry" in i for i in r["issues"]), r["issues"]
