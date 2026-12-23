"""The manifest generator must use the same file-set rule as the verifier."""
from __future__ import annotations

import json

from scripts.build_evidence_manifest import MANIFEST, build, compute_bundle_tree


def test_build_manifest_file_set_rule(tmp_path):
    root = tmp_path
    vr = root / "verification-report"
    vr.mkdir()
    (vr / "a.json").write_text("{}", encoding="utf-8")
    (vr / "b.md").write_text("x", encoding="utf-8")
    (vr / "c.txt").write_text("x", encoding="utf-8")
    (vr / "rt.json").write_text("{}", encoding="utf-8")  # runtime_generated
    (vr / "archive").mkdir()
    (vr / "archive" / "old.json").write_text("{}", encoding="utf-8")
    (vr / "ultimate").mkdir()
    (vr / "ultimate" / ".anvil_state.json").write_text("{}", encoding="utf-8")
    manifest = vr / "ultimate" / "evidence-manifest.json"
    manifest.write_text(json.dumps({
        "runtime_generated": ["verification-report/rt.json"],
        "evidence": [], "bundle_tree_sha": ""}), encoding="utf-8")
    new = build(manifest, root)
    paths = [e["path"] for e in new["evidence"]]
    assert paths == ["verification-report/a.json", "verification-report/b.md",
                     "verification-report/c.txt"]
    assert new["bundle_tree_sha"] == compute_bundle_tree(
        {e["path"]: e["sha256"] for e in new["evidence"]})


def test_real_manifest_is_up_to_date_with_generator():
    expected = json.dumps(build(MANIFEST), indent=2) + "\n"
    assert MANIFEST.read_text(encoding="utf-8") == expected


def test_build_manifest_is_sorted_by_posix_path_case_sensitively(tmp_path):
    root = tmp_path
    vr = root / "verification-report"
    (vr / "sub").mkdir(parents=True)
    (vr / "B.json").write_text("{}", encoding="utf-8")
    (vr / "a.json").write_text("{}", encoding="utf-8")
    (vr / "sub" / "C.md").write_text("x", encoding="utf-8")
    manifest = vr / "evidence-manifest.json"
    manifest.write_text(json.dumps({"runtime_generated": [], "evidence": [],
                                    "bundle_tree_sha": ""}), encoding="utf-8")
    new = build(manifest, root)
    paths = [e["path"] for e in new["evidence"]]
    assert paths == sorted(paths)  # ASCII order: uppercase before lowercase
