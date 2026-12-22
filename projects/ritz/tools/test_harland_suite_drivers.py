"""The boot suites' host side, without a boot: suite_drivers.py cuts one
recording into a test's own and reports what a driver found,
suite_machine.sh gives each suite its machine, and boot_suites.md names
every test that still boots alone."""

from __future__ import annotations

import re
import subprocess
import sys
import wave
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
TOOLS = REPO / "projects" / "harland" / "tools"
SUITES = REPO / "projects" / "indium" / "suites"
sys.path.insert(0, str(TOOLS))
import suite_checks  # noqa: E402
import suite_drivers  # noqa: E402
from suite_drivers import Driver, Drivers  # noqa: E402


class Boot:
    """A boot's serial log and sound file, grown by the test."""

    def __init__(self, work: Path, drivers: dict[str, Driver]) -> None:
        self.work = work
        self.serial = work / "serial.log"
        self.serial.write_bytes(b"")
        (work / suite_drivers.SOUND).write_bytes(bytes(suite_drivers.WAV_HEADER_BYTES))
        (work / suite_drivers.TRACE).write_text("")
        self.drivers = Drivers(drivers, work, self.serial)

    def say(self, text: str) -> None:
        with open(self.serial, "ab") as f:
            f.write(text.encode())
        self.drivers.poll()

    def play(self, pcm: bytes) -> None:
        with open(self.work / suite_drivers.SOUND, "ab") as f:
            f.write(pcm)

    def overrun(self) -> None:
        with open(self.work / suite_drivers.TRACE, "a") as f:
            f.write("hda_audio_overrun output\n")


def _sound(recording: suite_drivers.Recording) -> bytes:
    with wave.open(str(recording.wav)) as w:
        return w.readframes(w.getnframes())


@pytest.mark.unit
def test_each_test_is_judged_on_its_own_sound_and_overruns(tmp_path):
    heard = {}

    def judge(log, recording):
        heard[log[0]] = (_sound(recording), recording.overruns)
        return []

    boot = Boot(tmp_path, {"s/a": Driver(judge=judge), "s/c": Driver(judge=judge)})
    boot.say("SUITE s BOOT secs=1.0\nTEST a START\n")
    boot.play(b"AAAA" * 3)
    boot.say("TEST a PASS secs=1.0\nTEST b START\n")
    boot.play(b"BBBB" * 2)
    boot.overrun()
    boot.say("TEST b PASS secs=1.0\nTEST c START\n")
    boot.play(b"CCCC")
    boot.overrun()
    boot.say("TEST c PASS secs=1.0\nSUITE s DONE\n")
    assert boot.drivers.finish({"s/a": ["a"], "s/b": ["b"], "s/c": ["c"]}) == {}
    assert heard == {"a": (b"AAAA" * 3, 0), "c": (b"CCCC", 1)}


@pytest.mark.unit
def test_what_a_driver_finds_is_the_tests_problem(tmp_path):
    def play(stage):
        return [] if stage.wait_for("ready") else ["never ready"]

    def broken(stage):
        raise ConnectionError("no QMP")

    boot = Boot(tmp_path, {"s/a": Driver(play), "s/b": Driver(play), "s/c": Driver(broken),
                           "s/d": Driver(judge=lambda _log, _rec: ["silence"])})
    # b's `ready` is a's to see only after a has ended: it does not count.
    boot.say("SUITE s BOOT secs=1.0\nTEST a START\nTEST a PASS secs=1.0\n")
    boot.say("TEST b START\nready\n")
    boot.say("TEST b PASS secs=1.0\nTEST c START\n")
    boot.say("TEST c PASS secs=1.0\nTEST d START\nTEST d PASS secs=1.0\n")
    assert boot.drivers.finish({"s/a": [], "s/b": [], "s/c": [], "s/d": []}) == {
        "s/a": ["never ready"],
        "s/c": ["the host's driver stopped: no QMP"],
        "s/d": ["silence"],
    }


@pytest.mark.unit
def test_a_driver_that_never_returns_fails_its_test_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(suite_drivers, "JOIN_S", 0.05)
    release = []

    def stuck(stage):
        while not release:
            stage.over.wait(0.01)
        return []

    boot = Boot(tmp_path, {"s/a": Driver(stuck)})
    boot.say("SUITE s BOOT secs=1.0\nTEST a START\nTEST a PASS secs=1.0\n")
    release.append(True)
    assert boot.drivers.finish({"s/a": []}) == {"s/a": ["the host's driver never finished"]}


@pytest.mark.unit
def test_half_a_line_is_not_acted_on_until_it_is_whole(tmp_path):
    started = []
    boot = Boot(tmp_path, {"s/ab": Driver(lambda stage: started.append(stage.text()) or [])})
    boot.say("SUITE s BOOT secs=1.0\nTEST ab STA")
    assert boot.drivers._stage is None
    boot.say("RT\n")
    boot.say("TEST ab PASS secs=1.0\n")
    assert boot.drivers.finish({"s/ab": []}) == {} and len(started) == 1


def _manifest(suite: str) -> set[str]:
    rows = [line.split() for line in (SUITES / f"{suite}.suite").read_text().splitlines()]
    return {f"{suite}/{row[0]}" for row in rows if row and not row[0].startswith("#")}


@pytest.mark.unit
def test_every_lx_and_prismd_test_is_judged_and_every_judgement_has_a_test():
    tests = _manifest("lx") | _manifest("lx-alpine") | _manifest("prismd")
    assert set(suite_checks.CHECKS) == tests
    assert set(suite_drivers.DRIVERS) == _manifest("prismd")


def _machine(suites: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-c", 'ROOT_DIR="$1"; . "$2"; suite_machine "$3"; echo "$MACHINE"', "_",
         str(REPO), str(TOOLS / "suite_machine.sh"), suites],
        capture_output=True, text=True, check=False, timeout=30)


@pytest.mark.integration
def test_the_suites_of_one_boot_share_a_machine():
    got = {s: _machine(s).stdout.strip() for s in ("smoke,core,crash", "lx,lx-alpine", "prismd")}
    assert got == {"smoke,core,crash": "default", "lx,lx-alpine": "lx", "prismd": "prismd"}
    mixed = _machine("smoke,lx")
    assert mixed.returncode == 1 and "two machines (default and lx)" in mixed.stderr, mixed


@pytest.mark.unit
def test_every_boot_script_is_on_the_page_of_tests_that_boot_alone():
    page = (TOOLS / "boot_suites.md").read_text()
    scripts = {p.relative_to(REPO / "projects").as_posix()
               for p in (REPO / "projects").glob("*/tools/test_*boot*.sh")}
    named = set(re.findall(r"[\w/]*test_\w*boot\w*\.sh", page))

    def is_named(script: str) -> bool:
        package, _, name = script.split("/")
        twins = [s for s in scripts if s.endswith(f"/{name}")]
        return script in named or (len(twins) == 1 and name in named)

    missing = sorted(s for s in scripts if not is_named(s))
    assert not missing, f"boot_suites.md says nothing of {missing}"
    gone = sorted(n for n in named if not any(s == n or s.endswith(f"/{n}") for s in scripts))
    assert not gone, f"boot_suites.md names scripts that are gone: {gone}"
