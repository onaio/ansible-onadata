import os
import shlex

import pytest
import testinfra.utils.ansible_runner

testinfra_hosts = testinfra.utils.ansible_runner.AnsibleRunner(
    os.environ["MOLECULE_INVENTORY_FILE"]
).get_hosts("all")

VENV_BIN = "/home/onadata/.virtualenvs/onadata/bin"
WORKDIR = "/tmp/odk-validate"

MAKE_FORM = """
import sys
from openpyxl import Workbook

book = Workbook()
survey = book.active
survey.title = "survey"
survey.append(["type", "name", "label", "relevant"])
survey.append(["text", "name", "Name", ""])
survey.append(["integer", "age", "Age", sys.argv[2]])
settings = book.create_sheet("settings")
settings.append(["form_title", "form_id"])
settings.append(["Validate", "validate"])
book.save(sys.argv[1])
"""


def run_xls2xform(host, java_home, relevant):
    host.run_expect([0], f"mkdir -p {WORKDIR}")
    host.run_expect(
        [0],
        f"{VENV_BIN}/python -c {shlex.quote(MAKE_FORM)} {WORKDIR}/form.xlsx "
        f"{shlex.quote(relevant)}",
    )
    return host.run(
        f"PATH={java_home}/bin:{VENV_BIN}:/usr/bin:/bin "
        f"xls2xform --json {WORKDIR}/form.xlsx {WORKDIR}/form.xml"
    )


JAVA_8_AWT = pytest.mark.xfail(
    strict=True,
    reason="Ubuntu 26.04's OpenJDK 8 enables the GNOME accessibility bridge, "
    "so ODK Validate dies with AWTError: Assistive Technology not found",
)


@pytest.mark.parametrize("java", [pytest.param(8, marks=JAVA_8_AWT), 21, 25])
def test_odk_validate_runs_on_java(host, java):
    if host.system_info.codename != "resolute":
        pytest.skip("JRE matrix runs on Ubuntu 26.04 only")
    java_home = host.check_output(
        f"ls -d /usr/lib/jvm/java-{java}-openjdk-* | head -1"
    )
    assert java_home, f"openjdk-{java}-jre-headless is not installed"
    version = host.run(f"{java_home}/bin/java -version")
    assert version.rc == 0, version.stderr

    valid = run_xls2xform(host, java_home, "${name} != ''")
    assert valid.rc == 0, valid.stdout + valid.stderr
    assert '"code": 100' in valid.stderr, valid.stdout + valid.stderr

    invalid = run_xls2xform(host, java_home, "no_such_function(${name})")
    assert "ODK Validate" in invalid.stdout + invalid.stderr
    assert '"code": 100' not in invalid.stderr, invalid.stdout + invalid.stderr
