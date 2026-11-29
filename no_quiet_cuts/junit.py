"""Read JUnit suites, including namespaced and nested suite reports."""

import xml.etree.ElementTree as ET

from .inventory import InvalidEvidence, Inventory, Refusal


def testcase(element):
    name = element.get("name")
    if not name or not name.strip():
        raise InvalidEvidence("a JUnit testcase has no name")
    classname = element.get("classname")
    case_id = f"{classname}::{name}" if classname else name
    outcomes = {child.tag for child in element}
    if outcomes & {"error", "failure"}:
        raise Refusal("runner_error", "JUnit reports a failed or errored test")
    return case_id, "skipped" in outcomes


def read_suite(element, collected, skipped):
    start, skipped_start = len(collected), len(skipped)
    for child in element:
        if child.tag in {"testsuite", "testsuites"}:
            read_suite(child, collected, skipped)
        elif child.tag == "testcase":
            case_id, was_skipped = testcase(child)
            collected.append(case_id)
            if was_skipped:
                skipped.append(case_id)
        elif child.tag in {"error", "failure"}:
            raise Refusal("runner_error", "JUnit reports a suite error or failure")
    actual = {
        "tests": len(collected) - start,
        "skipped": len(skipped) - skipped_start,
        "errors": 0,
        "failures": 0,
    }
    for field, count in actual.items():
        value = element.get(field)
        if value is not None and int(value) != count:
            raise InvalidEvidence(f"JUnit {field} count disagrees with completed cases")


def read_report(path):
    try:
        root = ET.parse(path).getroot()
        for element in root.iter():
            element.tag = element.tag.rsplit("}", 1)[-1]
        if root.tag not in {"testsuite", "testsuites"}:
            raise InvalidEvidence("expected a JUnit testsuite or testsuites root")
        collected, skipped = [], []
        read_suite(root, collected, skipped)
        return Inventory.measure(collected, skipped)
    except (OSError, ET.ParseError, ValueError, RecursionError, LookupError) as exc:
        raise InvalidEvidence("missing or malformed JUnit report") from exc
