#!/usr/bin/env python3
"""`rz test` on Harland, in CI, for the native-passing set.

`rz_test_native.list` names the packages whose tests pass under the guest's
own `rz test` (docs/ROOM_HOST.md, "The native-passing set"): the set a Harland
room may be given. `harland/tools/test_rz_test_boot.sh --set` boots once per
package and runs them, and a `boots` step of .github/workflows/main.yml runs
that. These pins keep the list, the boot, the workflow and the design doc
naming one set:

  * the list parses and `--plan` prints it;
  * `--plan` refuses a malformed line and a directory with no ritz.toml,
    naming the line;
  * main.yml has a boot step that runs `--set` on the shipped list;
  * ROOM_HOST.md's set is the list's, package for package.

    python3 -m pytest projects/indium/test/test_rz_test_native.py -q
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
LIST = REPO / "projects/indium/rz_test_native.list"
BOOT = REPO / "projects/harland/tools/test_rz_test_boot.sh"
MAIN_YML = REPO / ".github/workflows/main.yml"
ROOM_HOST = REPO / "projects/indium/docs/ROOM_HOST.md"


def plan(list_path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(BOOT), "--plan", str(list_path)],
                          capture_output=True, text=True, timeout=30)


def listed() -> list[str]:
    out = plan(LIST)
    assert out.returncode == 0, out.stderr
    return [line.split()[0] for line in out.stdout.splitlines()]


def test_plan_prints_the_shipped_list():
    pkgs = listed()
    assert pkgs, "the native-passing set is empty"
    assert len(pkgs) == len(set(pkgs)), "a package is listed twice"
    for pkg in pkgs:
        assert (REPO / pkg / "ritz.toml").is_file(), pkg


def test_plan_refuses_a_line_with_no_timeout(tmp_path):
    bad = tmp_path / "bad.list"
    bad.write_text("# a comment\nprojects/ssh 300\nprojects/dns\n")
    out = plan(bad)
    assert out.returncode == 2
    assert f"{bad}:3:" in out.stderr


def test_plan_refuses_a_directory_with_no_manifest(tmp_path):
    bad = tmp_path / "bad.list"
    bad.write_text("projects/no-such-package 60\n")
    out = plan(bad)
    assert out.returncode == 2
    assert f"{bad}:1: projects/no-such-package has no ritz.toml" in out.stderr


def test_main_yml_boots_the_set():
    text = MAIN_YML.read_text()
    runs = re.findall(r"^\s+.*test_rz_test_boot\.sh --set\s*$", text, re.M)
    assert len(runs) == 1, "main.yml must run test_rz_test_boot.sh --set once"
    assert "REQUIRE_KVM=1 SKIP_BUILD=1" in runs[0]


def test_room_host_names_the_set():
    text = ROOM_HOST.read_text()
    m = re.search(r"^### 10\.1 The native-passing set\n(.*?)(?=^##)", text, re.M | re.S)
    assert m, "ROOM_HOST.md has no `### 10.1 The native-passing set`"
    rows = re.findall(r"^\| `(projects/[^`]+)` \| pass", m.group(1), re.M)
    assert sorted(rows) == sorted(listed())
