import json
import os
import subprocess

import pytest

from .support import JUNIT, ROOT


def test_receipts_are_atomic_on_accept_and_refusal(project):
    receipt = project.root / "receipt.json"
    receipt.write_text("old")
    previous = project.root / "previous"
    os.link(receipt, previous)
    code, report = project.snapshot("--receipt", receipt)
    assert code == 0 and report["verdict"] == "accepted"
    assert json.loads(receipt.read_bytes()) == report
    assert previous.read_text() == "old"
    baseline = project.baseline.read_bytes()
    project.suite(["a"])
    code, report = project.check("--receipt", receipt)
    assert code == 1 and report["verdict"] == "refused"
    assert json.loads(receipt.read_bytes()) == report
    assert project.baseline.read_bytes() == baseline


@pytest.mark.parametrize("args", [[], ["check"], ["unknown"], ["snapshot", "--typo"]])
def test_usage_error_is_json(project, args):
    code, report = project.cli(*args)
    assert code == 2 and report["verdict"] == "refused"


def test_usage_and_output_errors(project):
    for command in ("   ", "'unterminated"):
        assert project.snapshot(command=command)[0] == 2
    assert project.snapshot("--receipt", project.root / "absent" / "receipt")[0] == 2
    project.baseline = project.root / "absent" / "out.json"
    assert project.snapshot()[0] == 2


@pytest.mark.parametrize("alias", ["same", "symlink", "hardlink"])
def test_receipt_cannot_overwrite_baseline(project, alias):
    project.pin()
    original = project.baseline.read_bytes()
    path = project.baseline
    if alias != "same":
        path = project.root / "alias"
        if alias == "symlink":
            path.symlink_to(project.baseline)
        else:
            os.link(project.baseline, path)
    assert project.check("--receipt", path)[0] == 2
    assert project.snapshot("--receipt", path)[0] == 2
    assert project.baseline.read_bytes() == original


def test_root_executable_and_explicit_command_override(project):
    project.pin(command=f"{JUNIT} {{report}}")
    proc = subprocess.run(
        [
            ROOT / "no-quiet-cuts",
            "check",
            "--repo",
            project.repo,
            "--baseline",
            project.baseline,
            "--test",
            JUNIT,
        ],
        capture_output=True,
        text=True,
        cwd=project.root,
        env=project.env,
        check=False,
    )
    assert proc.returncode == 0 and json.loads(proc.stdout)["command"] == JUNIT


def test_failed_snapshot_preserves_baseline(project):
    project.pin()
    previous = project.baseline.read_bytes()
    project.suite([])
    code, result = project.snapshot()
    assert code == 1 and result["rule"] == "empty_suite"
    assert project.baseline.read_bytes() == previous
