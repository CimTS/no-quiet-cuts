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
        f.write(
            f"from pathlib import Path\nPath({str(project.baseline)!r}).write_bytes(b'changed')\n"
        )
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


@pytest.mark.parametrize("route", ["directory_alias", "chained_link"])
def test_trust_follows_each_symlink_component(project, route):
    project.pin()
    (project.repo / "indirect").symlink_to(project.baseline)
    if route == "directory_alias":
        alias = project.root / "alias"
        alias.symlink_to(project.repo, target_is_directory=True)
        project.baseline = alias / "indirect"
    else:
        project.baseline = project.root / "indirect"
        project.baseline.symlink_to(project.repo / "indirect")
    code, report = project.check()
    assert code == 1 and report["rule"] == "baseline_trust"


@pytest.mark.parametrize("target", ["baseline", "pin"])
def test_failed_in_tree_snapshot_preserves_previous_pair(tmp_path, monkeypatch, target):
    from no_quiet_cuts import storage

    baseline = tmp_path / "baseline"
    pin = tmp_path / "state" / "pin"
    storage.save_baseline(baseline, pin, b"old")
    original_write = storage.atomic_write

    def refuse_one(path, data):
        if path == (baseline if target == "baseline" else pin):
            raise OSError("file could not be replaced")
        original_write(path, data)

    monkeypatch.setattr(storage, "atomic_write", refuse_one)
    with pytest.raises(OSError):
        storage.save_baseline(baseline, pin, b"new")
    assert storage.read_baseline(baseline, pin) == b"old"


def test_simultaneous_snapshots_leave_one_complete_pair(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from no_quiet_cuts import storage

    baseline, pin = tmp_path / "baseline", tmp_path / "state" / "pin"
    first_published, second_started, second_done = Event(), Event(), Event()
    original_write = storage.atomic_write

    def write(path, data):
        original_write(path, data)
        if path == baseline and data == b"first":
            first_published.set()
            assert second_started.wait(5)
            second_done.wait(0.2)

    def second():
        assert first_published.wait(5)
        second_started.set()
        storage.save_baseline(baseline, pin, b"second")
        second_done.set()

    monkeypatch.setattr(storage, "atomic_write", write)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(storage.save_baseline, baseline, pin, b"first")
        b = pool.submit(second)
        a.result(timeout=8)
        b.result(timeout=8)
    assert storage.read_baseline(baseline, pin) == b"second"


def test_in_tree_baseline_in_parent_of_test_directory(project):
    import subprocess

    checkout = project.repo
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    project.repo = checkout / "tests"
    project.repo.mkdir()
    for filename in ("emit.py", "suite.xml"):
        (checkout / filename).rename(project.repo / filename)
    project.baseline = checkout / "baseline.json"
    project.pin()
    replacement = project.root / "other.json"
    project.suite(["a"])
    code, _ = project.cli(
        "snapshot", "--repo", project.repo, "--out", replacement, "--test", "python emit.py"
    )
    assert code == 0
    project.baseline.write_bytes(replacement.read_bytes())
    assert project.check()[1]["rule"] == "baseline_trust"


def test_symlink_loop_returns_a_refusal(project):
    project.baseline.symlink_to(project.baseline)
    code, report = project.check()
    assert code == 1 and report["verdict"] == "refused"
