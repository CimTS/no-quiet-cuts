"""The snapshot and check commands."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .inventory import Inventory, Refusal
from .policy import REASONS, compare
from .runner import DEFAULT_COMMAND, arguments, measure, pytest_start
from .storage import atomic_write, json_bytes, read_baseline, same_file, save_baseline, trust_pin


class Usage(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Usage(message)


def options():
    parser = Parser(prog="no-quiet-cuts", description="Guard collected and skipped test IDs.")
    sub = parser.add_subparsers(dest="action", required=True)
    snapshot = sub.add_parser("snapshot", help="measure a trusted reference suite")
    check = sub.add_parser("check", help="compare a candidate with a trusted baseline")
    for cmd in (snapshot, check):
        cmd.add_argument("--repo", required=True, type=Path, help="candidate project directory")
        cmd.add_argument(
            "--test", metavar="CMD", help="pytest command or a JUnit-producing command"
        )
        cmd.add_argument("--receipt", type=Path, metavar="FILE", help="also save the JSON decision")
    snapshot.add_argument(
        "--out", required=True, type=Path, dest="baseline", help="baseline to write"
    )
    snapshot.add_argument("--with-ids", action="store_true", help="keep readable ID lists")
    check.add_argument("--baseline", required=True, type=Path, help="reference baseline to read")
    check.add_argument("--allow-new", action="store_true", help="admit additions to the suite")
    return parser


def independent_outputs(args, pin):
    if args.receipt and same_file(args.baseline, args.receipt):
        raise Usage("receipt and baseline require separate files")
    reserved = (pin, pin.with_suffix(".lock")) if pin else ()
    if any(same_file(p, r) for p in (args.baseline, args.receipt) if p for r in reserved):
        raise Usage("output paths must be separate from the trust pin")


def load_reference(path, pin):
    raw = read_baseline(path, pin)
    try:
        obj = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise Refusal("invalid_baseline", "cannot decode baseline JSON") from exc
    return raw, Inventory.load(obj), obj["command"]


def evaluate(args, repo, pin, report):
    command = DEFAULT_COMMAND
    if args.action == "check":
        raw, before, command = load_reference(args.baseline, pin)
    if args.test is not None:
        command = args.test
    try:
        argv = arguments(command)
    except ValueError as exc:
        raise Usage("expected a nonempty test command with balanced quotes") from exc
    runner = "junit" if pytest_start(argv) is None else "pytest"
    report.update(runner=runner, command=command)
    current = measure(argv, repo)
    report.update(collected=current.collected.summary(), skipped=current.skipped.summary())
    if args.action == "snapshot":
        data = current.baseline(runner, command, args.with_ids)
        save_baseline(args.baseline, pin, json_bytes(data))
        return "wrote the baseline"
    if raw != read_baseline(args.baseline, pin):
        raise Refusal("baseline_trust", "the baseline changed during the check")
    rule, report["changes"] = compare(before, current, args.allow_new)
    if rule:
        raise Refusal(rule, REASONS[rule])
    return "all baselined tests are present and the skip set matches"


def main(argv=None):
    report = {"version": 1, "tool_version": __version__, "verdict": "refused"}
    receipt = None
    try:
        args = options().parse_args(argv)
        report["action"] = args.action
        if not args.repo.is_dir():
            raise Usage("--repo must name an existing directory")
        repo = args.repo.resolve()
        pin = trust_pin(repo, args.baseline)
        independent_outputs(args, pin)
        receipt = args.receipt
        reason = evaluate(args, repo, pin, report)
        report.update(verdict="accepted", rule="accepted", reason=reason)
        status = 0
    except Refusal as exc:
        report.update(rule=exc.rule, reason=str(exc))
        status = 1
    except Usage as exc:
        report.update(rule="usage", reason=str(exc))
        status = 2
    except OSError:
        report.update(rule="io_error", reason="could not prepare or write the requested files")
        status = 2
    if receipt:
        try:
            independent_outputs(args, pin)
            atomic_write(receipt, json_bytes(report))
        except (OSError, Usage, Refusal):
            report.update(
                verdict="refused", rule="receipt_error", reason="could not save the receipt"
            )
            status = 2
    sys.stdout.write(json_bytes(report).decode("utf-8"))
    return status
