"""Run the contract against the guard itself, exclusively in temporary repositories."""

import os
import shutil
import subprocess
import sys

import pytest

from .support import PYTHON, ROOT

# Renames and swaps are two explanations for the same observable ID-set change.
CASES = [
    ("missing", "policy.py", 'return "missing"'),
    ("missing_even_when_suite_grows", "policy.py", 'return "missing"'),
    ("renamed", "policy.py", 'return "identity_changed"'),
    ("swapped", "policy.py", 'return "identity_changed"'),
    ("equal_count_different_digest", "policy.py", 'return "identity_changed"'),
    ("newly_skipped", "policy.py", 'return "newly_skipped"'),
    ("skipped_digest", "policy.py", 'return "skipped_changed"'),
    ("collection_error_despite_zero_exit", "pytest_reporter.py", "if report.failed:"),
    ("new_tests_need_permission", "policy.py", 'return "new_tests"'),
]


def temporary_source(repo):
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for name in ["no_quiet_cuts", "tests"]:
        shutil.copytree(ROOT / name, repo / name, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(ROOT / "pyproject.toml", repo / "pyproject.toml")


@pytest.mark.parametrize(("case", "module", "guard"), CASES, ids=[case[0] for case in CASES])
def test_rule_removal(tmp_path, case, module, guard):
    repo = tmp_path / "guard"
    temporary_source(repo)
    file = repo / "no_quiet_cuts" / module
    good = file.read_text()
    assert good.count(guard) == 1
    replacement = "if False:" if guard.startswith("if ") else "return None"
    mutant = good.replace(guard, replacement)
    env = {
        **os.environ,
        "PYTHONPATH": str(repo),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTEST_ADDOPTS": "",
        "PYTEST_PLUGINS": "",
    }
    node = f"tests/test_rules.py::test_{case}"
    for phase, text, expected in [("red", mutant, 1), ("green", good, 0), ("revert", mutant, 1)]:
        file.write_text(text)
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=short", node],
            env=env,
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == expected, proc.stdout + proc.stderr
        if expected:
            # The disabled guard must accept the bad candidate. A crash cannot kill a mutant.
            assert "assert 0 == 1" in proc.stdout and "1 failed" in proc.stdout, proc.stdout
        else:
            assert "1 passed" in proc.stdout
        print(f"{case} {phase} pytest={proc.returncode}")


def test_guard_measures_its_own_digest_tests(project):
    temporary_source(project.repo)
    project.pin("--with-ids", command=f"{PYTHON} -m pytest -q tests/test_digest.py")
    path = project.repo / "tests" / "test_digest.py"
    old = "test_digest_is_sorted_utf8_with_final_lf"
    path.write_text(path.read_text().replace(old, "test_other"))
    code, result = project.check("--allow-new")
    assert code == 1 and result["rule"] == "identity_changed"
    assert result["changes"]["missing"] == [f"tests/test_digest.py::{old}"]
    assert result["changes"]["added"] == ["tests/test_digest.py::test_other"]
