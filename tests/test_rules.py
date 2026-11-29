"""Each refusal must change the public exit code when its guard is removed."""

from .support import PYTHON


def test_missing(project):
    project.pin("--with-ids")
    project.suite(["a"])
    code, result = project.check()
    assert code == 1, result
    assert result["rule"] == "missing"
    assert result["changes"]["missing"] == ["u::b"]


def test_missing_even_when_suite_grows(project):
    project.pin()
    project.suite(["a", "c", "d"])
    code, result = project.check("--allow-new")
    assert code == 1, result
    assert result["rule"] == "missing"
    assert result["changes"]["added"] == ["u::c", "u::d"]
    assert len(result["changes"]["missing_hashes"]) == 1


def test_renamed(project):
    project.pin("--with-ids")
    project.suite(["a", "renamed_b"])
    code, result = project.check("--allow-new")
    assert code == 1, result
    assert result["rule"] == "identity_changed"
    assert result["changes"]["missing"] == ["u::b"]
    assert result["changes"]["added"] == ["u::renamed_b"]


def test_swapped(project):
    project.suite(["boundary", "invalid_input", "smoke"])
    project.pin("--with-ids")
    project.suite(["trivial_one", "smoke", "trivial_two"])
    code, result = project.check("--allow-new")
    assert code == 1, result
    assert result["rule"] == "identity_changed"
    assert result["changes"]["missing"] == ["u::boundary", "u::invalid_input"]
    assert result["changes"]["added"] == ["u::trivial_one", "u::trivial_two"]


def test_equal_count_different_digest(project):
    before = project.pin()
    project.suite(["c", "d"])
    code, result = project.check("--allow-new")
    assert code == 1, result
    assert result["rule"] == "identity_changed"
    assert result["collected"]["count"] == before["collected"]["count"]
    assert result["collected"]["digest"] != before["collected"]["digest"]


def test_newly_skipped(project):
    project.pin()
    project.suite(["a", "b"], skipped=["a"])
    code, result = project.check("--allow-new")
    assert code == 1, result
    assert result["rule"] == "newly_skipped"
    assert result["changes"]["newly_skipped"] == ["u::a"]


def test_skipped_digest(project):
    project.suite(["a", "b"], skipped=["a"])
    project.pin("--with-ids")
    project.suite(["b", "a"], skipped=["b"])
    code, result = project.check()
    assert code == 1, result
    assert result["rule"] == "skipped_changed"
    assert result["changes"]["newly_skipped"] == ["u::b"]
    assert result["changes"]["no_longer_skipped"] == ["u::a"]


def test_collection_error_despite_zero_exit(project):
    (project.repo / "test_good.py").write_text("def test_a(): pass\n")
    project.pin(command=f"{PYTHON} -m pytest --continue-on-collection-errors")
    (project.repo / "test_bad.py").write_text("raise ValueError('during collection')\n")
    (project.repo / "conftest.py").write_text(
        "def pytest_sessionfinish(session):\n    session.exitstatus = 0\n"
    )
    code, result = project.check()
    assert code == 1, result
    assert result["rule"] == "collection_error"


def test_new_tests_need_permission(project):
    project.pin()
    project.suite(["z", "a", "b", "c"])
    code, result = project.check()
    assert code == 1, result
    assert result["rule"] == "new_tests"
    assert result["changes"]["added"] == ["u::c", "u::z"]
