import hashlib
import json
from pathlib import Path

import pytest


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.mark.parametrize("named", [False, True])
def test_snapshot_digest_and_allow_new(project, named):
    project.suite(["z", r"dir\case", "é"], skipped=["é"])
    data = project.pin(*(["--with-ids"] if named else []))
    ids = ["u::dir/case", "u::z", "u::é"]
    assert data["version"] == 1 and data["tool_version"]
    assert data["runner"] == "junit" and data["command"].endswith(" emit.py")
    collected = data["collected"]
    assert collected["count"] == 3 and data["skipped"]["count"] == 1
    assert collected["digest"] == sha("u::dir/case\nu::z\nu::é\n")
    assert data["skipped"]["digest"] == sha("u::é\n")
    assert collected["id_hashes"] == sorted(map(sha, ids))
    if named:
        assert collected["ids"] == ids and data["skipped"]["ids"] == ["u::é"]
    else:
        assert "ids" not in collected and "u::" not in project.baseline.read_text()
    baseline = project.baseline.read_bytes()
    project.suite(["é", "z", "dir/case"], skipped=["é"])
    assert project.check()[0] == 0
    project.suite(["é", "new", "z", "dir/case"], skipped=["é"])
    code, result = project.check("--allow-new")
    assert code == 0 and result["changes"]["added"] == ["u::new"]
    assert project.baseline.read_bytes() == baseline


def test_unskip_requires_new_snapshot(project):
    project.suite(["a", "b"], skipped=["b"])
    project.pin()
    project.suite(["a", "b"])
    code, result = project.check()
    assert code == 1 and result["rule"] == "skipped_changed"
    assert result["skipped"]["digest"] == sha("")
    assert result["changes"]["no_longer_skipped_hashes"] == [sha("u::b")]
    project.pin()
    assert project.check()[0] == 0


@pytest.mark.parametrize("kind", ["missing", "json", "version", "count", "hash", "ids", "digest"])
def test_invalid_baseline_refuses_before_running(project, kind):
    data = project.pin("--with-ids")
    edits = {
        "version": (data, "version", 98),
        "count": (data["collected"], "count", True),
        "hash": (data["collected"], "id_hashes", ["de", "ad"]),
        "ids": (data["collected"], "ids", ["u::a", "u::a"]),
        "digest": (data["skipped"], "digest", "f" * 64),
    }
    if kind == "missing":
        project.baseline.unlink()
    elif kind == "json":
        project.baseline.write_text("{")
    else:
        obj, key, val = edits[kind]
        obj[key] = val
        project.baseline.write_text(json.dumps(data))
    (project.repo / "emit.py").write_text("open('ran', 'w').close()\n")
    code, result = project.check()
    assert code == 1 and result["rule"] == "invalid_baseline"
    assert not (project.repo / "ran").exists()


def test_compact_digest_must_match_retained_members(project):
    data = project.pin()
    data["collected"]["digest"] = "0" * 64
    project.baseline.write_text(json.dumps(data))
    project.suite(["a", "b", "extra"])
    assert project.check("--allow-new")[0] == 1


def test_in_tree_baseline_requires_trusted_snapshot(project):
    project.baseline = project.repo / "baseline.json"
    project.pin()
    original = project.baseline.read_bytes()
    assert project.check()[0] == 0
    # A contributor supplies a different, internally consistent baseline.
    outside = project.root / "other.json"
    project.suite(["a"])
    project.cli("snapshot", "--repo", project.repo, "--out", outside, "--test", "python emit.py")
    project.baseline.write_bytes(outside.read_bytes())
    code, result = project.check()
    assert code == 1 and result["rule"] == "baseline_trust"
    project.baseline.write_bytes(original)
    assert project.check()[1]["rule"] == "missing"
    project.pin()
    assert project.check()[0] == 0


def test_checkout_alone_cannot_supply_in_tree_baseline(project):
    project.pin()
    data = project.baseline.read_bytes()
    project.baseline = project.repo / "baseline.json"
    project.baseline.write_bytes(data)
    code, result = project.check()
    assert code == 1 and result["rule"] == "baseline_trust"


def test_baseline_trust_checks_symlinks_in_either_direction(project):
    project.pin()
    original = project.baseline
    project.baseline = project.repo / "link.json"
    project.baseline.symlink_to(original)
    assert project.check()[1]["rule"] == "baseline_trust"
    project.baseline.unlink()
    project.baseline.write_bytes(original.read_bytes())
    outside = project.root / "link.json"
    outside.symlink_to(project.baseline)
    project.baseline = outside
    assert project.check()[1]["rule"] == "baseline_trust"


def test_check_detects_changed_external_input_during_run(project):
    project.pin()
    with (project.repo / "emit.py").open("a") as f:
        f.write(f"from pathlib import Path\nPath({str(project.baseline)!r}).write_bytes(b'changed')\n")
    code, result = project.check()
    assert code == 1 and result["rule"] == "baseline_trust"


def test_atomic_write_failure_preserves_previous_file(tmp_path, monkeypatch):
    from no_quiet_cuts.storage import atomic_write

    path = tmp_path / "result"
    path.write_bytes(b"old")

    def deny(src, dst):
        assert Path(src).parent == path.parent and Path(dst) == path
        assert Path(src).read_bytes() == b"new"
        raise OSError("replace refused")

    monkeypatch.setattr("os.replace", deny)
    with pytest.raises(OSError):
        atomic_write(path, b"new")
    assert path.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [path]


def test_empty_git_directory_does_not_expand_candidate(project):
    (project.root / ".git").mkdir()
    project.pin()
    assert project.check()[0] == 0
