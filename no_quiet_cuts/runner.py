"""Collect in a subprocess and accept only complete runner evidence."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import junit
from .inventory import InvalidEvidence, Inventory, Refusal, normalized_ids

DEFAULT_COMMAND = "python -m pytest"
_PLUGIN = "_no_quiet_cuts_observer"
_SERIAL = ["-p", "no:xdist", "-p", "no:xdist.plugin", "-p", "no:xdist.looponfail"]


def arguments(command):
    argv = shlex.split(command)
    if not argv or not argv[0] or any("\0" in arg for arg in argv):
        raise ValueError("invalid command")
    if argv[0] == "python":
        argv[0] = sys.executable
    return argv


def pytest_start(argv):
    program = Path(argv[0]).name.removesuffix(".exe")
    if program in ("pytest", "py.test"):
        return 1
    if not re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)*)?", program):
        return None
    i = 1
    while i < len(argv) and argv[i].startswith("-"):
        if argv[i] == "-m":
            return i + 2 if argv[i + 1 : i + 2] == ["pytest"] else None
        if argv[i] in ("-c", "--"):
            break
        i += 2 if argv[i] in ("-W", "-X") else 1
    return None


def invoke(argv, repo, env):
    try:
        return subprocess.run(
            argv,
            cwd=repo,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
    except OSError as exc:
        raise Refusal("runner_error", "the test command could not start") from exc


def pytest_env(private, repo):
    imports = [
        (repo / entry).resolve()
        for entry in os.environ.get("PYTHONPATH", "").split(os.pathsep)
        if entry
    ]
    external = [str(path) for path in imports if not path.is_relative_to(repo)]
    return {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(private), *external]),
        "PYTHONSAFEPATH": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "_QUIET_CUTS_IMPORTS": json.dumps(list(map(str, imports))),
    }


def observation(data, name, rc):
    if not isinstance(data, dict) or not isinstance(data["collect_errors"], list):
        raise InvalidEvidence(f"invalid pytest {name} record")
    if data["collect_errors"]:
        raise Refusal("collection_error", "pytest reported a collection error")
    if type(data["failed"]) is not bool or data["collect_only"] is not (name == "collection"):
        raise InvalidEvidence(f"invalid pytest {name} status")
    if rc or data["failed"]:
        raise Refusal("runner_error", f"pytest {name} failed (exit {rc})")
    for key in ("collected", "collect_skips", "skipped", "finished"):
        if not isinstance(data[key], list):
            raise InvalidEvidence(f"incomplete pytest {name} record")
        data[key] = normalized_ids(data[key])
    if set(data["skipped"]) - set(data["collected"]):
        raise InvalidEvidence("pytest reported a runtime skip outside its collection")
    return data


def phase(argv, start, repo, env, directory, name):
    report = directory / (name + ".json")
    options = ["-q", "-p", _PLUGIN]
    if name == "collection":
        options.append("--collect-only")
    end = argv.index("--", start) if "--" in argv[start:] else len(argv)
    cmd = [*argv[:start], *options, *argv[start:end], *_SERIAL, *argv[end:]]
    rc = invoke(cmd, repo, {**env, "_QUIET_CUTS_PHASE": name, "_QUIET_CUTS_FILE": str(report)})
    try:
        return observation(json.loads(report.read_bytes()), name, rc)
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        raise InvalidEvidence(f"missing or invalid pytest {name} report (exit {rc})") from exc


def pytest_inventory(argv, start, repo, directory):
    shutil.copyfile(Path(__file__).with_name("pytest_reporter.py"), directory / (_PLUGIN + ".py"))
    env = pytest_env(directory, repo)
    first = phase(argv, start, repo, env, directory, "collection")
    baseline = Inventory.measure(first["collected"], first["collect_skips"])
    run = phase(argv, start, repo, env, directory, "execution")
    collected = run["collected"]
    if (
        collected != baseline.collected.ids
        or run["finished"] != collected
        or run["collect_skips"] != baseline.skipped.ids
    ):
        raise Refusal("incomplete_run", "collection and the completed serial run disagree")
    return Inventory.measure(collected, set(run["skipped"]) | set(run["collect_skips"]))


def measure(argv, repo):
    start = pytest_start(argv)
    with tempfile.TemporaryDirectory(prefix="no-quiet-cuts-") as temp:
        directory = Path(temp).resolve()
        if start is not None:
            return pytest_inventory(argv, start, repo, directory)
        report = directory / "junit.xml"
        cmd = [arg.replace("{report}", str(report)) for arg in argv]
        rc = invoke(cmd, repo, {**os.environ, "NO_QUIET_CUTS_REPORT": str(report)})
        if rc:
            raise Refusal("runner_error", f"the JUnit command exited {rc}")
        return junit.read_report(report)
