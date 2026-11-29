import pytest

from .support import JUNIT, PYTHON


@pytest.mark.parametrize("arg", ["", " {report}", ' "{report}"'])
def test_junit_command_and_nested_namespaces(project, arg):
    (project.repo / "suite.xml").write_text(
        '<testsuites xmlns="urn:junit"><testsuite><testsuite tests="2">'
        '<testcase name="standalone"/><testcase classname="cls" name="x"><skipped/>'
        "</testcase></testsuite></testsuite></testsuites>"
    )
    data = project.pin("--with-ids", command=JUNIT + arg)
    assert data["collected"]["ids"] == ["cls::x", "standalone"]
    assert data["skipped"]["ids"] == ["cls::x"]
    assert project.check()[0] == 0


@pytest.mark.parametrize(
    "body",
    [
        "",
        "<truncated",
        "<other/>",
        "<testsuite/>",
        '<testsuite errors="1"><testcase name="x"/></testsuite>',
        '<testsuite tests="2"><testcase name="x"/></testsuite>',
        '<testsuite><testcase name="x"><error/></testcase></testsuite>',
        '<testsuite><testcase name="x"><failure/></testcase></testsuite>',
        "<testsuite><testcase/></testsuite>",
        '<testsuite><testcase name="a"/><testcase name="a"/></testsuite>',
        '<testsuite><testcase name="a/b"/><testcase name="a\\b"/></testsuite>',
        '<testsuite><testcase name="bad&#10;id"/></testsuite>',
    ],
)
def test_inconclusive_xml_refuses(project, body):
    (project.repo / "suite.xml").write_text(body)
    code, result = project.snapshot()
    assert code == 1 and result["verdict"] == "refused"
    assert not project.baseline.exists()


def test_missing_stale_and_nonzero_reports_refuse(project):
    project.pin()
    (project.repo / "emit.py").write_text("pass\n")
    assert project.check()[0] == 1
    assert project.check("--test", "unavailable-quiet-cuts-test-command")[0] == 1
    assert project.check("--test", f'{PYTHON} -c "import sys; sys.exit(3)"')[0] == 1
    (project.repo / "emit.py").write_text(
        "import os, shutil, sys\nshutil.copyfile('suite.xml', os.environ['NO_QUIET_CUTS_REPORT'])\n"
        "sys.exit(1)\n"
    )
    assert project.check()[0] == 1


def test_placeholder_inside_option_with_spaces(project):
    (project.repo / "emit suite.py").write_text(
        "import shutil, sys\noption, path = sys.argv[1].split('=', 1)\n"
        "assert option == '--xml'\nshutil.copyfile('suite.xml', path)\n"
    )
    project.pin(command=f'{PYTHON} "emit suite.py" --xml={{report}}')
    assert project.check()[0] == 0
