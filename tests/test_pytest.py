import json
import os
from pathlib import Path

import pytest

from .support import PYTHON


def test_real_pytest_collects_then_observes_runtime_skips(project):
    (project.repo / "conftest.py").write_text(
        "from pathlib import Path\ndef pytest_sessionstart(session):\n"
        "    with Path('phases').open('a') as f: print(session.config.option.collectonly, file=f)\n"
    )
    path = project.repo / "test_math.py"
    path.write_text(
        "import pytest\n"
        "@pytest.mark.parametrize('n', [2, 1])\n"
        "def test_value(n):\n    if n == 2: pytest.skip('dynamic')\n"
        "    print('private runner output')\n"
    )
    data = project.pin("--with-ids", command=None)
    assert data["runner"] == "pytest" and "pytest" in data["command"]
    assert data["collected"]["ids"] == [
        "test_math.py::test_value[1]",
        "test_math.py::test_value[2]",
    ]
    assert data["skipped"]["ids"] == ["test_math.py::test_value[2]"]
    assert (project.repo / "phases").read_text().splitlines() == ["True", "False"]
    with path.open("a") as f:
        f.write("    pytest.skip('now the other parameter skips too')\n")
    code, report = project.check()
    assert code == 1 and report["changes"]["newly_skipped"] == ["test_math.py::test_value[1]"]


def test_selectors_and_serial_configuration(project):
    project.env.pop("PYTEST_DISABLE_PLUGIN_AUTOLOAD")
    project.env["PYTEST_ADDOPTS"] = "-n2"
    (project.repo / "pytest.ini").write_text("[pytest]\naddopts = -n auto --dist=load\n")
    (project.repo / "test_selected.py").write_text(
        "def test_one(pytestconfig):\n"
        "    assert not hasattr(pytestconfig, 'workerinput')\n"
        "    assert not pytestconfig.pluginmanager.hasplugin('xdist')\n"
        "def test_no(): assert False\n"
    )
    data = project.pin("--with-ids", command="pytest -n 3 --dist load -k one")
    assert data["collected"]["ids"] == ["test_selected.py::test_one"]


def test_skip_markers_fixtures_module_and_xfail(project):
    (project.repo / "test_modes.py").write_text(
        "import pytest\n"
        "@pytest.fixture\ndef setup(): pytest.skip('setup')\n"
        "@pytest.mark.skipif(True, reason='conditional')\ndef test_mark(): pass\n"
        "def test_fix(setup): pass\n"
        "@pytest.mark.xfail\ndef test_xf(): assert False\n"
        "@pytest.fixture\ndef cleanup():\n    yield\n    pytest.skip('teardown')\n"
        "def test_td(cleanup): pass\ndef test_runs(): pass\n"
    )
    (project.repo / "test_optional.py").write_text(
        "import pytest\npytest.skip('optional module', allow_module_level=True)\n"
    )
    data = project.pin("--with-ids", command=None)
    assert data["collected"]["count"] == 5
    assert data["skipped"]["ids"] == [
        "test_modes.py::test_fix",
        "test_modes.py::test_mark",
        "test_modes.py::test_td",
        "test_modes.py::test_xf",
        "test_optional.py",
    ]


def test_conftest_deselection_is_missing(project):
    (project.repo / "test_pair.py").write_text("def test_a(): pass\ndef test_b(): pass\n")
    project.pin("--with-ids", command=None)
    (project.repo / "conftest.py").write_text(
        "def pytest_collection_modifyitems(items): items.pop()\n"
    )
    code, result = project.check()
    assert code == 1 and result["changes"]["missing"] == ["test_pair.py::test_b"]


def test_runtime_collection_must_match_first_pass(project):
    (project.repo / "test_pair.py").write_text("def test_a(): pass\ndef test_b(): pass\n")
    (project.repo / "conftest.py").write_text(
        "def pytest_collection_modifyitems(config, items):\n"
        "    if not config.option.collectonly: items.pop()\n"
    )
    assert project.snapshot(command=None)[1]["rule"] == "incomplete_run"


@pytest.mark.parametrize(
    "body",
    [
        "raise SyntaxError('broken collection')",
        "def test_failure(): assert False",
        "import pytest\n"
        "@pytest.fixture\ndef broken(): raise ValueError()\ndef test_err(broken): pass",
        "import pytest\ndef test_stop(): pytest.exit('stopped early', returncode=0)",
        "x = 1",
    ],
)
def test_inconclusive_pytest_refuses(project, body):
    (project.repo / "test_example.py").write_text(body + "\n")
    code, result = project.snapshot(command=None)
    assert code == 1 and result["verdict"] == "refused" and not project.baseline.exists()


def test_collect_only_command_still_measures_skips(project):
    (project.repo / "test_s.py").write_text("import pytest\ndef test_s(): pytest.skip()\n")
    data = project.pin("--with-ids", command=f"{PYTHON} -m pytest --collect-only -q")
    assert data["skipped"]["ids"] == ["test_s.py::test_s"]


def test_project_pythonpath_is_available_after_pytest_starts(project):
    (project.repo / "src").mkdir()
    (project.repo / "src" / "sample.py").write_text("value = 3\n")
    (project.repo / "test_sample.py").write_text(
        "from sample import value\ndef test_value(): assert value == 3\n"
    )
    project.env["PYTHONPATH"] += os.pathsep + "src"
    data = project.pin("--with-ids", command=None)
    assert data["collected"]["ids"] == ["test_sample.py::test_value"]


def test_unknown_option_is_not_silently_dropped(project):
    (project.repo / "test_sample.py").write_text("def test_one(): pass\n")
    code, _ = project.snapshot(command=f"{PYTHON} -m pytest -not-a-pytest-option")
    assert code == 1


def test_runner_retains_other_pytest_options(project):
    (project.repo / "test_sample.py").write_text("def test_one(): pass\n")
    project.pin(command=f"{PYTHON} -m pytest --cache-clear")


@pytest.mark.parametrize("field", ["finished", "skipped"])
def test_truncated_observer_record_is_a_json_refusal(project, monkeypatch, capsys, field):
    from no_quiet_cuts import runner
    from no_quiet_cuts.cli import main

    def incomplete(argv, repo, env):
        collect = env["_QUIET_CUTS_PHASE"] == "collection"
        obj = {
            "collected": ["test_a"],
            "collect_errors": [],
            "collect_only": collect,
            "failed": False,
            "skipped": [],
            "collect_skips": [],
            "finished": ["test_a"],
        }
        if not collect:
            del obj[field]
        Path(env["_QUIET_CUTS_FILE"]).write_text(json.dumps(obj))
        return 0

    monkeypatch.setattr(runner, "invoke", incomplete)
    status = main(["snapshot", "--repo", str(project.repo), "--out", str(project.baseline)])
    assert status == 1 and json.loads(capsys.readouterr().out)["rule"] == "invalid_evidence"


def test_empty_collection_with_zero_exit_keeps_the_error(project):
    path = project.repo / "test_one.py"
    path.write_text("def test_one(): pass\n")
    project.pin(command=None)
    path.write_text("raise RuntimeError('cannot collect module')\n")
    (project.repo / "conftest.py").write_text(
        "def pytest_sessionfinish(session): session.exitstatus = 0\n"
    )
    code, report = project.check()
    assert code == 1 and report["rule"] == "collection_error"
