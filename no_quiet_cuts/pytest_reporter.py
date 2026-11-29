"""Child-process plugin loaded before the target project's conftest files."""

import json
import os
import re
import sys
from pathlib import Path

import pytest

_XDIST_VALUE = {
    "-n",
    "--numprocesses",
    "--dist",
    "--tx",
    "--px",
    "--maxprocesses",
    "--max-worker-restart",
}


def _serial_args(args, collect_only):
    # At this hook pytest has combined its ini file, PYTEST_ADDOPTS and command line.
    configured = iter(args)
    for arg in configured:
        if arg == "--":
            yield arg
            yield from configured
            break
        if arg in _XDIST_VALUE:
            next(configured, None)
        elif arg.partition("=")[0] in _XDIST_VALUE or re.fullmatch(
            r"-n(?:[0-9]+|auto|logical)", arg
        ):
            continue
        elif arg in {"-d", "--looponfail", "-f"}:
            continue
        elif not collect_only and arg in {"--collect-only", "--collectonly", "--co"}:
            continue
        else:
            yield arg


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(args):
    args[:] = _serial_args(args, os.environ["_QUIET_CUTS_PHASE"] == "collection")
    # pytest and this observer have loaded. Restore normal project-root imports.
    sys.path[:0] = [os.getcwd(), *json.loads(os.environ.pop("_QUIET_CUTS_IMPORTS"))]


def pytest_configure(config):
    if config.pluginmanager.hasplugin("xdist") or config.pluginmanager.hasplugin("xdist.plugin"):
        raise pytest.UsageError("no-quiet-cuts requires serial pytest")
    config.pluginmanager.register(Observer(Path(os.environ.pop("_QUIET_CUTS_FILE"))))


class Observer:
    def __init__(self, path):
        self.path = path
        self.collected = None
        self.collect_errors = []
        self.collect_skips = set()
        self.skipped = set()
        self.terminal = set()
        self.teardown = set()
        self.failed = False

    def pytest_collectreport(self, report):
        if report.failed:
            self.collect_errors.append(report.nodeid)
        elif report.skipped:
            self.collect_skips.add(report.nodeid)

    def pytest_collection_finish(self, session):
        self.collected = [item.nodeid for item in session.items]

    def pytest_runtest_logreport(self, report):
        self.failed |= report.failed
        if report.skipped:
            self.skipped.add(report.nodeid)
        if report.when == "call" or (report.when == "setup" and report.skipped):
            self.terminal.add(report.nodeid)
        if report.when == "teardown":
            self.teardown.add(report.nodeid)

    def pytest_sessionfinish(self, session):
        self.path.write_text(
            json.dumps(
                {
                    "collect_only": session.config.option.collectonly,
                    "collected": self.collected,
                    "collect_errors": self.collect_errors,
                    "collect_skips": sorted(self.collect_skips),
                    "skipped": sorted(self.skipped),
                    "finished": sorted(self.terminal & self.teardown),
                    "failed": self.failed,
                }
            ),
            encoding="utf-8",
        )
