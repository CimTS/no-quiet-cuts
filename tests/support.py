"""Exercise the public command against disposable projects."""

import json
import os
import shlex
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = shlex.quote(sys.executable)
JUNIT = f"{PYTHON} emit.py"
ADAPTER = """\
import os
import shutil
import sys

print("private runner output")
shutil.copyfile("suite.xml", sys.argv[1] if sys.argv[1:] else os.environ["NO_QUIET_CUTS_REPORT"])
"""


class Project:
    def __init__(self, root):
        self.root = root
        self.repo = root / "candidate"
        self.repo.mkdir()
        self.baseline = root / "baseline.json"
        self.env = {
            **os.environ,
            "XDG_STATE_HOME": str(root / "state"),
            "PYTHONPATH": str(ROOT),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        }
        self.env.pop("PYTEST_ADDOPTS", None)
        self.env.pop("PYTEST_PLUGINS", None)
        (self.repo / "emit.py").write_text(ADAPTER)
        self.suite(["a", "b"])

    def suite(self, names, skipped=()):
        suite = ET.Element("testsuite", tests=str(len(names)))
        for name in names:
            case = ET.SubElement(suite, "testcase", classname="u", name=name)
            if name in skipped:
                ET.SubElement(case, "skipped")
        ET.ElementTree(suite).write(self.repo / "suite.xml", encoding="utf-8")

    def cli(self, *args):
        proc = subprocess.run(
            [sys.executable, "-m", "no_quiet_cuts", *map(str, args)],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.stdout.strip(), (proc.returncode, proc.stderr)
        report = json.loads(proc.stdout)
        assert isinstance(report, dict)
        assert "private runner output" not in proc.stdout + proc.stderr
        return proc.returncode, report

    def snapshot(self, *flags, command=JUNIT):
        args = ["snapshot", "--repo", self.repo, "--out", self.baseline, *flags]
        if command is not None:
            args += ["--test", command]
        return self.cli(*args)

    def check(self, *flags):
        return self.cli("check", "--repo", self.repo, "--baseline", self.baseline, *flags)

    def pin(self, *flags, command=JUNIT):
        code, result = self.snapshot(*flags, command=command)
        assert code == 0, result
        return json.loads(self.baseline.read_bytes())
