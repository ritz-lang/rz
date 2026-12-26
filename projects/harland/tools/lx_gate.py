"""Apply the workspace boot gate to named lx cases with exact failure statuses."""
import hashlib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ritz/tools"))
import known_failures


def key(suite, case):
    # Boot checks allow lowercase letters, digits and dashes. Keep a readable
    # case name and distinguish punctuation, capitalization and path separators.
    slug = re.sub("[^a-z0-9]+", "-", case.lower()).strip("-")
    digest = hashlib.sha256(case.encode()).hexdigest()[:12]
    return f"harland/tools/test_lx_l9_boot.sh {suite}-{slug}-{digest}"


# The packages lx_hosted.py runs, and where each keeps its tests.
HOSTED = {"ritzlib-tests": "ritz/ritzlib/tests", "coreutils": "coreutils/test"}


def hosted_cases():
    """`package/file::test` for every test of HOSTED's packages."""
    projects = Path(__file__).resolve().parents[2]
    return {f"{package}/{file.stem}::{test}"
            for package, tests in HOSTED.items()
            for file in (projects / tests).glob("test_*.ritz")
            for test in re.findall(r"^\[\[test\]\]\n(?:\[\[.*\]\]\n)*fn (\w+)", file.read_text(), re.M)}


def checks():
    """Every unit `key` can give a case of the checked-in POSIX and LTP
    tables or a hosted test, so a known-failures entry for a case that is
    gone can be refused."""
    tools = Path(__file__).resolve().parent
    rows = [line.split("\t") for line in (tools / "lx_posix_expected.tsv").read_text().splitlines()]
    units = {key("posix", row[0]) for row in rows}
    units |= {key("ltp", line.split("\t")[0]) for line in (tools / "lx_ltp.tsv").read_text().splitlines()}
    return units | {key("hosted", case) for case in hosted_cases()}


def classify(suite, cases, known):
    results = {key(suite, case): status for case, status in cases.items()}
    return known_failures.outcome(
        known, results,
        scope=lambda k, unit: k.rpartition("-")[0] == unit,
        covers=lambda k, unit, status: k == f"{unit}-{status}",
    )


def check(suite, cases):
    known = known_failures.known("boot", "ritz1")
    outcome = classify(suite, cases, known)
    for unit, entry in outcome.known.items():
        print(f"KNOWN {unit} {known[entry]}")
    for entry in outcome.xpass:
        print(f"XPASS {entry} {known[entry]}")
    for unit in outcome.hard:
        print(f"FAIL {unit}")
    return outcome
