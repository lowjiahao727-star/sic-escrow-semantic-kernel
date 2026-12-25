"""Independent evidence manifest verifier tests."""
from __future__ import annotations

import json

from scripts.verify_evidence_manifest import MANIFEST, compute_bundle_tree, verify


def test_real_manifest_is_valid():
    r = verify()
    assert r["ok"] and r["evidence_count"] >= 10 and r["bundle_tree_sha"]


def test_bundle_tree_changes_on_content_change(tmp_path):
    a = compute_bundle_tree({"x.json": "abc"})
    b = compute_bundle_tree({"x.json": "def"})
    assert a != b and a == compute_bundle_tree({"x.json": "abc"})


def test_verifier_detects_tampered_hash(tmp_path):
    m = json.loads(MANIFEST.read_text())
    m["evidence"][0]["sha256"] = "0" * 64
    p = tmp_path / "m.json"
    p.write_text(json.dumps(m))
    r = verify(p)
    assert not r["ok"] and any("mismatch" in i for i in r["issues"])


def test_verifier_rejects_cancelled_as_pass(tmp_path):
    m = json.loads(MANIFEST.read_text())
    m["ci"]["job_conclusions"] = {"test-macos-3.13": "CANCELLED"}
    p = tmp_path / "m.json"
    p.write_text(json.dumps(m))
    r = verify(p)
    assert not r["ok"] and any("CANCELLED" in i for i in r["issues"])
