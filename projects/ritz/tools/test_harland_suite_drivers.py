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
import vcpu_steal  # noqa: E402
from case_table import assert_rows  # noqa: E402
from suite_drivers import Driver, Drivers, Measured  # noqa: E402


class Boot:
    """A boot's serial log and, on a machine that records it, its sound
    file, grown by the test."""

    def __init__(self, work: Path, drivers: dict[str, Driver], sound: bool = True) -> None:
        self.work = work
        self.serial = work / "serial.log"
        self.serial.write_bytes(b"")
        if sound:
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


@pytest.mark.unit
def test_a_terminal_control_string_before_a_line_hides_it_from_no_driver(tmp_path):
    """lx marks who holds the terminal with ESC ] ... BEL strings on no line
    of their own (boot_suite.py split drops them): a verdict or step line
    behind one still ends its test, and still counts as a step."""
    seen = []

    def play(stage):
        m = stage.next_match(suite_drivers._DISK_STEP, 0)
        stage.over.wait(5)
        seen.append(m[1] if m else None)
        return [Measured(f"{len(seen)}")]

    osc = "\x1b]5465;native\x07"
    boot = Boot(tmp_path, {"s/a": Driver(play), "s/b": Driver(play)}, sound=False)
    boot.say(f"SUITE s BOOT secs=1.0\nTEST a START\n{osc}l4: disk step fill at 1 ms\n{osc}TEST a PASS secs=1.0\n")
    assert seen == ["fill"], "a's verdict ended a"
    boot.say(f"TEST b START\n{osc}TEST b PASS secs=1.0\n")
    assert boot.drivers.finish({}) == {} and boot.drivers.measured() == {"s/a": ["1"], "s/b": ["2"]}


def _times(**threads: tuple[int, int]) -> dict[str, vcpu_steal.Times]:
    """vCPU threads' (ran, waited) ms as vcpu_times gives them, by `CPU<n>`."""
    return {f"CPU {name[3:]}/TCG": vcpu_steal.Times(ran * 1_000_000, waited * 1_000_000)
            for name, (ran, waited) in threads.items()}


@pytest.mark.unit
def test_the_hosts_steal_is_read_from_qemus_threads_and_placed(tmp_path):
    assert_rows(lambda check: check(), [
        ("a busy vCPU thread's steal is its wait of its wait and run",
         (_steal_is_each_busy_vcpu_threads_wait_of_its_wait_and_run,)),
        ("vcpu_times reads QEMU's vCPU threads and nothing else",
         (lambda: _vcpu_times_reads_qemus_vcpu_threads_and_nothing_else(tmp_path),)),
        ("a window's steal is the one thread that waited most inside it",
         (_a_windows_steal_is_the_one_thread_that_waited_most_inside_it,)),
        ("the gap's window is its span on the host's clock",
         (_the_gaps_window_is_its_span_on_the_hosts_clock,)),
    ])


def _steal_is_each_busy_vcpu_threads_wait_of_its_wait_and_run():
    """A thread that waited half as long as it ran lost a third; one that
    ran under BUSY_SHARE of the window was halted, its steal noise; a
    thread only one sample has is left out."""
    before = _times(CPU0=(100, 0), CPU1=(0, 0), CPU2=(0, 0))
    after = _times(CPU0=(700, 300), CPU1=(5000, 0), CPU2=(50, 50), CPU3=(900, 900))
    assert vcpu_steal.steal(before, after, 5.0) == {"CPU 0/TCG": 33, "CPU 1/TCG": 0}
    line = vcpu_steal.steal_line("fsync", {"CPU 0/TCG": 33, "CPU 1/TCG": 0}, 10.54)
    assert line == "beside fsync steal 33% over 10.5 s: CPU 0/TCG 33%, CPU 1/TCG 0%"
    assert vcpu_steal.read_steal([f"[host] {line}", "l4: beside fsync steal 99% over 1.0 s: x"]) == {"fsync": 33}


def _vcpu_times_reads_qemus_vcpu_threads_and_nothing_else(tmp_path):
    def task(tid, comm, schedstat):
        d = tmp_path / "77" / "task" / str(tid)
        d.mkdir(parents=True)
        (d / "comm").write_text(comm + "\n")
        if schedstat is not None:
            (d / "schedstat").write_text(schedstat + "\n")

    task(77, "qemu-system-x86", "5 6 7")
    task(78, "CPU 0/TCG", "1000 200 30")
    task(79, "CPU 1/KVM", "3000 0 9")
    task(80, "CPU 2/TCG", None)          # gone between its listing and its read
    assert vcpu_steal.vcpu_times(77, tmp_path) == {
        "CPU 0/TCG": vcpu_steal.Times(1000, 200), "CPU 1/KVM": vcpu_steal.Times(3000, 0)}
    assert vcpu_steal.vcpu_times(78, tmp_path) == {}


@pytest.mark.unit
def test_the_disk_driver_measures_steal_over_each_beside_step(tmp_path, monkeypatch):
    """Each `beside_<kind>` step of l4test disk, to the step after it, is
    one line of the vCPU threads' steal, sampled from the QEMU that runs
    the boot; a machine with no sound records none, and a boot whose QEMU
    is unknown measures nothing."""
    samples = iter([_times(CPU0=(0, 0)), _times(CPU0=(600, 400)), _times(CPU0=(1600, 400))])
    pids = []
    monkeypatch.setattr(vcpu_steal, "vcpu_times", lambda pid: pids.append(pid) or next(samples))
    monkeypatch.setattr(suite_drivers.time, "monotonic", iter([0.0, 2.0, 4.0]).__next__)
    boot = Boot(tmp_path, suite_drivers.DRIVERS, sound=False)
    boot.drivers.started(4242)
    boot.say("SUITE lx BOOT secs=1.0\nTEST disk1 START\nl4: disk step fill at 7 ms\n")
    boot.say("l4: disk step beside_fsync at 9 ms\nl4: beside fsync ops 25 beside the loop\n")
    boot.say("l4: disk step beside_read at 19 ms\n")
    boot.say("l4: disk step killed_syncing at 29 ms\nl4: disk step outlives_threads at 31 ms\nl4: disk ok\n")
    boot.say("TEST disk1 PASS secs=1.0\nSUITE lx DONE\n")
    assert boot.drivers.finish({"lx/disk1": []}) == {}
    assert boot.drivers.measured() == {"lx/disk1": [
        "beside fsync steal 40% over 2.0 s: CPU 0/TCG 40%",
        "beside read steal 0% over 2.0 s: CPU 0/TCG 0%"]}

    (tmp_path / "unknown").mkdir()
    unknown = Boot(tmp_path / "unknown", suite_drivers.DRIVERS, sound=False)
    unknown.say("SUITE lx BOOT secs=1.0\nTEST disk4 START\nl4: disk step beside_fsync at 9 ms\n")
    unknown.say("l4: disk step beside_read at 19 ms\nTEST disk4 PASS secs=1.0\nSUITE lx DONE\n")
    assert unknown.drivers.finish({"lx/disk4": []}) == {} and unknown.drivers.measured() == {}
    assert pids == [4242] * 3


def _waits(*samples: tuple[float, int, int]) -> list[tuple[float, dict[str, vcpu_steal.Times]]]:
    """Samples of CPU 0 and CPU 1's waited ms, each at its host second."""
    return [(at, _times(CPU0=(0, zero), CPU1=(0, one))) for at, zero, one in samples]


def _a_windows_steal_is_the_one_thread_that_waited_most_inside_it():
    """Only what one vCPU thread waited between the samples inside the window
    counts: two threads' waits are not added up, a stall on either side is
    left out, and a window with no two samples in it has none."""
    samples = _waits((1.00, 0, 0), (1.10, 90, 0), (1.12, 100, 5), (1.14, 110, 30), (1.16, 110, 30), (1.30, 400, 30))
    assert vcpu_steal.most_waited(samples, 1.09, 1.17) == ("CPU 1/TCG", 30_000)
    assert vcpu_steal.most_waited(samples, 1.11, 1.15) == ("CPU 1/TCG", 25_000)
    assert vcpu_steal.most_waited(samples, 1.17, 1.29) is None
    assert vcpu_steal.most_waited([], 0.0, 9.0) is None
    line = vcpu_steal.gap_line("ready beside a long call", 25_000, "CPU 1/TCG", 52)
    assert line == "ready beside a long call steal 25000 us of CPU 1/TCG, in the 52 ms about its gap"
    assert vcpu_steal.read_gaps([f"[host] {line}"]) == {"ready beside a long call": 25_000}
    assert vcpu_steal.read_gaps([line, "l4: done"]) == {}, "a line the guest printed is not the host's"


def _the_gaps_window_is_its_span_on_the_hosts_clock():
    """The guest's clock is placed by when its `from clock` line came: after
    the last look without it and by the first look with it. The gap's window
    runs from the earliest to the latest it can have been, and GAP_SLACK_S
    more each way."""
    slack = suite_drivers.GAP_SLACK_S
    # The line said 2 s, and came between host second 100.000 and 100.005.
    assert suite_drivers.gap_window(2_000_000, (100.0, 100.005), 30_000, 2_400_000) == pytest.approx(
        (100.370 - slack, 100.405 + slack))


@pytest.mark.unit
def test_the_threads_driver_measures_the_steal_at_each_gap(tmp_path, monkeypatch):
    """Each case prints the clock first, and says later when its gap ended: a
    stall of a vCPU thread at a gap is measured there and at no other. The
    driver stops at the last case's line, and measures none without a QEMU."""
    clock = [0.0]
    log = tmp_path / "log"
    lines = [(0.0, "l4: clock beside lock gap 9 us, 5 calls held up to 9 us, limit 20000 us\n"),
             (2.0, "l4: ready beside a long call from clock 8000000 us\n"),
             (2.6, "l4: ready beside a long call gap 31000 us to clock 8400000 us, 9 calls up to 9 us, "
                   "vcpu 0 then 1, limit 20000 us\n"),
             (3.0, "l4: alone after the sibling left from clock 9000000 us\n"),
             (3.6, "l4: alone after the sibling left gap 31000 us to clock 9400000 us, 7 us from a call's end, "
                   "9 calls beside up to 9 us, vcpu 1, limit 20000 us\n")]
    ready, alone = "ready beside a long call", "alone after the sibling left"

    class Clocked(suite_drivers.Stage):
        def text(self):
            return "".join(line for at, line in lines if at <= clock[0])

        def sleep(self, secs):
            clock[0] += secs

    monkeypatch.setattr(suite_drivers.time, "monotonic", lambda: clock[0])

    def measured(stalled_at, qemu, want):
        clock[0] = 0.0
        monkeypatch.setattr(vcpu_steal, "vcpu_times", lambda _pid: _times(
            CPU0=(0, 30 if clock[0] >= stalled_at else 0)))
        found = suite_drivers._threads_steal(Clocked(tmp_path, log, 0, qemu))
        assert vcpu_steal.read_gaps([f"[host] {m.line}" for m in found]) == want

    assert_rows(measured, [
        ("a stall at the ready gap", (2.4, 4242, {ready: 30_000, alone: 0})),
        ("a stall at the last gap", (3.4, 4242, {ready: 0, alone: 30_000})),
        ("a stall elsewhere", (1.9, 4242, {ready: 0, alone: 0})),
        ("no QEMU to measure", (2.4, None, {})),
    ])


def _manifest(suite: str) -> set[str]:
    rows = [line.split() for line in (SUITES / f"{suite}.suite").read_text().splitlines()]
    return {f"{suite}/{row[0]}" for row in rows if row and not row[0].startswith("#")}


@pytest.mark.unit
def test_every_lx_and_prismd_test_is_judged_and_every_judgement_has_a_test():
    tests = _manifest("lx") | _manifest("lx-alpine") | _manifest("prismd")
    assert set(suite_checks.CHECKS) == tests
    assert set(suite_drivers.DRIVERS) == _manifest("prismd") | {
        "lx/disk1", "lx/disk4", "lx/faults1", "lx/faults4", "lx/threads"}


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
