#!/usr/bin/env python3
"""The boot's pointer trail check (AGAST #6140): tools/prism_session.py finds
what a pointer move changed by diffing screendumps against the empty
desktop, and passes only a frame that differs by one arrow."""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prism_session

W, H = 64, 48


def frame(marks: dict[tuple[int, int], bytes] | None = None) -> bytes:
    rgb = bytearray(b"\x10\x18\x28" * (W * H))
    for (x, y), px in (marks or {}).items():
        rgb[(y * W + x) * 3 : (y * W + x) * 3 + 3] = px
    return bytes(rgb)


def test_changed_box_is_none_for_the_same_frame():
    assert prism_session.changed_box(W, frame(), frame()) is None


def test_changed_box_bounds_every_changed_pixel_exclusively():
    after = frame({(5, 7): b"\x00\x00\x00", (9, 20): b"\xff\xff\xff"})
    assert prism_session.changed_box(W, frame(), after) == (5, 7, 10, 21)


def test_one_arrow_passes_and_an_arrow_with_its_trail_does_not():
    arrow = frame({(30, 20): b"\x00\x00\x00", (41, 38): b"\xff\xff\xff"})
    box = prism_session.changed_box(W, frame(), arrow)
    assert prism_session.arrow_sized(box)
    trail = frame({(2, 2): b"\xff\xff\xff", (30, 20): b"\x00\x00\x00"})
    assert not prism_session.arrow_sized(prism_session.changed_box(W, frame(), trail))


# The flick: the pointer thrown between two panes, and the
# session's report of how long the arrow trailed it.

def test_flick_alternates_the_two_ends_and_ends_on_the_last():
    rects = [(0, 0, 100, 40), (0, 50, 100, 40), (0, 100, 100, 40)]
    targets = prism_session.flick_targets(rects, 4)
    assert targets == [(50, 20), (50, 120), (50, 20), (50, 120)]
    assert prism_session.flick_targets(rects, prism_session.FLICK_HZ * prism_session.FLICK_S)[-1] \
        == (50, 120)


def test_flick_verdict_allows_a_few_late_placements_however_late():
    allowed = prism_session.FLICK_OVER_ALLOWED
    assert prism_session.flick_verdict((100, 100, 2400, 13000, 0, 16667)) is None
    assert prism_session.flick_verdict((100, 100, 9100, 80000, allowed, 16667)) is None
    held = prism_session.flick_verdict((100, 100, 9000, 19600, 35, 16667))
    assert held is not None and "35 of 100" in held
    assert prism_session.flick_verdict((100, 100, 9000, 19600, allowed + 1, 16667)) is not None
    assert "never moved" in prism_session.flick_verdict((100, 0, 0, 0, 0, 16667))


# The host's share of a late placement: a loaded host deschedules the
# guest's vCPU, and its run-queue wait is lateness no guest code caused
# (prism/docs/POINTER.md, "Host preemption").

def test_flick_origin_is_the_host_second_of_the_promptest_read():
    sends = [10.0, 10.05, 10.10]
    # The first motion was read 3 ms after its send, the third 0.2 ms after.
    reads_us = [0, 47500, 97200]
    assert abs(prism_session.flick_origin(sends, reads_us) - (10.10 - 0.0972)) < 1e-9
    assert prism_session.flick_origin([], []) is None


def test_host_wait_is_the_time_any_qemu_thread_waited_for_a_cpu():
    """A vCPU the host holds off the CPU stalls the others that wait on it
    (a cross-CPU mailbox, QEMU's big lock in its main loop), so the hold is
    the time any of QEMU's threads was runnable and not running: their waits
    summed, but never more than the time that passed."""
    wait = prism_session.HostWait()
    assert wait.held(0.0, 1.0) == 0.0, "no samples, nothing held"
    ms = 1_000_000
    wait.add(0.00, waits_ns=[0, 0])
    wait.add(0.01, waits_ns=[4 * ms, 3 * ms])
    wait.add(0.02, waits_ns=[12 * ms, 9 * ms])
    assert abs(wait.held(0.0, 0.02) - 0.017) < 1e-9, "7 ms, then 14 capped at the 10 that passed"
    assert abs(wait.held(0.005, 0.015) - 0.0085) < 1e-9, "linear inside each interval"
    assert abs(wait.held(-5.0, 9.0) - 0.017) < 1e-9, "nothing is known outside the samples"


def test_qemu_threads_are_every_thread_of_the_qemu_under_the_harness(tmp_path):
    def proc(pid: int, ppid: int, threads: dict[int, str]) -> None:
        (tmp_path / str(pid)).mkdir()
        (tmp_path / str(pid) / "stat").write_text(f"{pid} (x y) S {ppid} 1 1 0")
        for tid, comm in threads.items():
            (tmp_path / str(pid) / "task" / str(tid)).mkdir(parents=True)
            (tmp_path / str(pid) / "task" / str(tid) / "comm").write_text(comm + "\n")

    proc(100, 1, {100: "timeout"})
    proc(101, 100, {101: "qemu-system-x86", 102: "CPU 0/KVM", 103: "CPU 1/KVM", 104: "IO mon_iothread"})
    proc(200, 1, {201: "CPU 0/KVM"})   # another room's QEMU
    found = prism_session.qemu_threads(100, proc=tmp_path)
    assert found == [tmp_path / "101" / "task" / str(t) for t in (101, 102, 103, 104)]
    assert prism_session.qemu_threads(999, proc=tmp_path) == []
    assert prism_session.VCPU_THREAD.fullmatch("CPU 3/TCG")


def _held_wait(stalls: list[tuple[float, float]]) -> "prism_session.HostWait":
    """One QEMU thread, held off the CPU during each (start, end) of
    `stalls`, sampled every millisecond from host second 0 to 10."""
    wait = prism_session.HostWait()
    for k in range(10001):
        t = k / 1000
        held = sum(min(max(t - a, 0.0), b - a) for a, b in stalls)
        wait.add(t, waits_ns=[int(held * 1_000_000_000)])
    return wait


def test_flick_host_held_lines_each_late_placement_up_with_the_host():
    # Moves sent every 50 ms from host second 2.0, each read 0.1 ms later.
    sends = [2.0 + i * 0.05 for i in range(10)]
    reads_us = [i * 50000 for i in range(10)]
    # A 30 ms host stall at host 2.1001..2.1301, inside the placement whose
    # wait began 100 ms into the flick; none inside the one at 300 ms.
    wait = _held_wait([(2.1001, 2.1301)])
    detail = prism_session.FlickDetail(reads_us=reads_us, late=[(100000, 40000), (300000, 40000)])
    held = prism_session.flick_host_held(detail, sends, wait)
    assert [lag for lag, _ in held] == [40000, 40000]
    assert abs(held[0][1] - 30000) <= 200, held
    assert held[1][1] <= 200, held
    assert prism_session.flick_host_held(detail, [], wait) == [(40000, 0), (40000, 0)]


def test_flick_verdict_discounts_only_the_lateness_the_host_held_the_vcpu():
    allowed = prism_session.FLICK_OVER_ALLOWED
    budget = 16667
    # The loaded host: 15 late, 12 of them late only by the host's stalls.
    stalled = [(40000, 30000)] * 12 + [(20000, 0)] * 3
    assert prism_session.flick_verdict((100, 97, 10170, 160920, 15, budget), stalled) is None
    # A stall that leaves the placement over the budget is still the session's.
    partly = [(40000, 20000)] * (allowed + 1)
    assert prism_session.flick_verdict((100, 97, 9000, 40000, allowed + 1, budget), partly) is not None
    # A whole-frame repaint before each placement: every one late, the host idle.
    repaint = [(500000, 0)] * 100
    why = prism_session.flick_verdict((100, 100, 500000, 500000, 100, budget), repaint)
    assert why is not None and "100 of 100" in why and "session" in why
    # A late placement the session did not list is the session's.
    listed = [(40000, 30000)] * 10
    assert prism_session.flick_verdict((300, 300, 40000, 40000, 300, budget), listed) is not None
    # With no host measure every late placement counts, as before.
    assert prism_session.flick_verdict((100, 97, 10170, 160920, 15, budget)) is not None


def test_qemu_argv_names_the_vcpu_threads_the_sampler_finds_qemu_by():
    argv = prism_session.qemu_argv(["qemu-system-x86_64", "-m", "2G"], "/run/q.sock")
    assert argv[:3] == ["qemu-system-x86_64", "-m", "2G"]
    assert argv[argv.index("-qmp") + 1] == "unix:/run/q.sock,server=on,wait=off"
    assert "debug-threads=on" in argv[argv.index("-name") + 1]
    named = prism_session.qemu_argv(["qemu-system-x86_64", "-name", "mine"], "/q")
    assert named.count("-name") == 1, "a machine the caller named keeps its name"


def test_qemu_sampler_of_a_process_with_no_vcpu_thread_samples_nothing():
    sampler = prism_session.QemuSampler(os.getpid())
    sampler.close()
    assert sampler.threads == 0 and sampler.wait.held(0.0, 1e9) == 0.0


def test_thread_waits_keep_a_gone_threads_last_wait_and_read_the_rest(tmp_path):
    """QEMU's worker threads come and go: one that exits mid-flick must not
    stop the sampling of the vCPUs."""
    fds = []
    for i, text in enumerate(["100 7 3\n", "200 9 4\n"]):
        (tmp_path / f"t{i}").write_text(text)
        fds.append(os.open(tmp_path / f"t{i}", os.O_RDONLY))
    try:
        assert prism_session.thread_waits(fds, [0, 0]) == [7, 9]
        os.close(fds[0])
        (tmp_path / "t1").write_text("300 12 5\n")
        assert prism_session.thread_waits(fds, [7, 9]) == [7, 12]
    finally:
        os.close(fds[1])


def test_flick_host_table_lists_each_late_placement_and_whose_it_was():
    detail = prism_session.FlickDetail(reads_us=[0], late=[(100000, 40000), (300000, 20000)])
    table = prism_session.flick_host_table(detail, [(40000, 30000), (20000, 0)], 16667)
    assert table.splitlines() == [
        "since_us lag_us held_us own_us whose",
        "100000 40000 30000 10000 host",
        "300000 20000 0 20000 session",
    ]


# The build scenario: the flicks made while the guest builds, judged together.

def test_build_flicks_pass_at_the_allowed_share_of_late_placements():
    ps = prism_session
    late = [(20000, 0)] * 10
    flicks = [((100, 100, 4000, 20000, 10, 16667), late)] * 5
    assert ps.BUILD_LATE_PERCENT == 10
    assert ps.build_flicks_verdict(flicks) is None
    one_more = flicks[:4] + [((100, 100, 4000, 20000, 11, 16667), late + [(20000, 0)])]
    why = ps.build_flicks_verdict(one_more)
    assert why is not None and "51 of 500" in why, why


def test_build_flicks_leave_out_the_placements_the_host_held():
    held = [(20000, 5000)] * 40
    flicks = [((100, 100, 4000, 20000, 40, 16667), held)] * 5
    assert prism_session.build_flicks_verdict(flicks) is None


def test_build_pace_is_judged_only_when_the_host_let_the_guest_run():
    unjudged = prism_session.build_pace_unjudged
    assert prism_session.HOST_HELD_PERCENT == 40
    assert unjudged(True, 0.0, 32.0) is None
    assert unjudged(True, 4.0, 10.0) is None
    why = unjudged(True, 4.2, 10.0)
    assert why is not None and "42% of the flicks" in why, why
    why = unjudged(False, 0.0, 32.0)
    assert why is not None and "TCG" in why, why


def test_build_needs_three_flicks_that_it_outlasted():
    assert prism_session.BUILD_FLICKS_LEAST == 3
    assert prism_session.build_flicks_short(3) is None
    why = prism_session.build_flicks_short(2)
    assert why is not None and "only 2 of the flicks" in why, why


def test_build_flicks_go_on_until_five_or_the_build_ends():
    more = prism_session.build_flicks_more
    assert prism_session.BUILD_FLICKS == 5
    assert more(4, None)
    assert not more(5, None)
    assert not more(1, 0)
    assert not more(1, 1), "a failed build ends the flicks too"


def test_build_flicks_fail_when_the_arrow_never_moved():
    why = prism_session.build_flicks_verdict([((100, 0, 0, 0, 0, 16667), [])] * 5)
    assert why is not None and "never moved" in why, why


def test_flick_parts_reads_every_piece_a_stall_split_a_flick_into():
    lines = [
        "prism: pointer flick reads 0 50000",
        "prism: pointer flick late 10+20000",
        "prism: pointer flick 2 moves, 2 frames, mean 9000us, slowest 20000us, 1 over 16667us",
        "prism: frame rims 6688px",
        "prism: pointer flick reads 0",
        "prism: pointer flick 1 moves, 1 frames, mean 900us, slowest 900us, 0 over 16667us",
        "prism: pointer flick reads 0 50000",
    ]
    assert prism_session.flick_parts(lines) == [
        ((2, 2, 9000, 20000, 1, 16667), prism_session.FlickDetail([0, 50000], [(10, 20000)])),
        ((1, 1, 900, 900, 0, 16667), prism_session.FlickDetail([0], [])),
    ]
    assert prism_session.flick_parts(lines[:2]) == []


def test_build_exit_is_the_status_the_shell_printed():
    typed = "~/src> " + prism_session.BUILD_COMMAND
    assert prism_session.build_exit([typed, "  compile lib.cells"]) is None, "the typed line is no status"
    assert prism_session.build_exit([typed, "BUILT=0", "~/src>"]) == 0
    assert prism_session.build_exit(["BUILT=1", "/>"]) == 1


# A flick reported in pieces: QEMU held for longer than the flick's quiet
# (pointer_lag.ritz's FLICK_QUIET_US) ends one report and starts the next.

def _piece(moves: int, late: list[tuple[int, int]] = (), mean: int = 200, slowest: int = 400):
    summary = (moves, moves, mean, slowest, len(late), 16667)
    return summary, prism_session.FlickDetail([i * 50000 for i in range(moves)], list(late))


def test_flick_done_counts_the_moves_of_every_piece():
    # A boot on a busy disk reported its 100 moves in these five pieces.
    parts = [_piece(n) for n in (15, 42, 13, 27, 3)]
    assert prism_session.flick_done(parts, sent=100, waited=0.0)
    assert not prism_session.flick_done(parts[:4], sent=100, waited=0.0), "3 moves are still to come"
    assert not prism_session.flick_done([], sent=100, waited=1e9)


def test_flick_done_takes_what_came_once_the_wait_is_over():
    least = prism_session.FLICK_MIN_MOVES
    over = prism_session.FLICK_TIMEOUT_S + 1
    assert prism_session.flick_done([_piece(least)], sent=100, waited=over)
    assert not prism_session.flick_done([_piece(least - 1)], sent=100, waited=over)


def test_flick_whole_sums_the_pieces_and_weighs_their_means():
    whole = prism_session.flick_whole([(10, 8, 1000, 5000, 0, 16667), (30, 24, 2000, 90000, 3, 16667)])
    assert whole == (40, 32, 1750, 90000, 3, 16667)
    assert prism_session.flick_whole([(4, 0, 0, 0, 0, 16667)]) == (4, 0, 0, 0, 0, 16667)


def test_flick_parts_held_pairs_each_piece_with_its_own_moves():
    sends = [2.0 + i * 0.05 for i in range(20)]
    # The host held QEMU inside the second piece's late placement only.
    wait = _held_wait([(2.60, 2.63)])
    parts = [_piece(10, [(100000, 40000)]), _piece(10, [(100000, 40000)])]
    held = prism_session.flick_parts_held(parts, sends, wait)
    assert [len(h) for h in held] == [1, 1]
    assert held[0][0][1] <= 200, held
    assert abs(held[1][0][1] - 30000) <= 200, held


def test_a_flick_is_unjudged_only_past_the_share_the_host_may_hold():
    unjudged = prism_session.host_held_unjudged
    assert prism_session.HOST_HELD_PERCENT == 40
    assert unjudged(2.0, 5.0) is None
    why = unjudged(2.1, 5.0)
    assert why is not None and "42% of the flicks" in why, why


def test_disk_sleep_is_read_from_a_threads_state(tmp_path):
    """The state follows a name that may itself hold spaces and brackets."""
    fds = []
    for i, text in enumerate(["7 (CPU 0/KVM) D 1 1\n", "8 (a) D (b) S 1 1\n"]):
        (tmp_path / f"s{i}").write_text(text)
        fds.append(os.open(tmp_path / f"s{i}", os.O_RDONLY))
    try:
        assert prism_session.asleep_on_disk(fds) == [True, False]
        gone = os.dup(fds[0])
        os.close(gone)
        assert prism_session.asleep_on_disk([gone]) == [False], "a thread that has exited"
    finally:
        for fd in fds:
            os.close(fd)


def test_only_the_threads_that_can_stop_the_guest_are_watched_for_disk_sleep(tmp_path):
    """A worker asleep on the guest's own disk read holds nothing up; a vCPU,
    or the main loop under QEMU's big lock, does."""
    tasks = []
    for tid, comm in ((101, "qemu-system-x86"), (102, "CPU 0/KVM"), (103, "worker"), (104, "CPU 1/TCG")):
        task = tmp_path / "101" / "task" / str(tid)
        task.mkdir(parents=True)
        (task / "comm").write_text(comm + "\n")
        tasks.append(task)
    assert [t.name for t in prism_session.guest_holders(tasks)] == ["101", "102", "104"]


def test_a_sampler_counts_disk_sleep_as_the_hosts_hold(tmp_path):
    task = tmp_path / "101" / "task" / "101"
    task.mkdir(parents=True)
    (task / "comm").write_text("CPU 0/KVM\n")
    (task / "schedstat").write_text("5 0 1\n")
    (task / "stat").write_text("101 (CPU 0/KVM) D 1 1\n")
    started = time.monotonic()
    sampler = prism_session.QemuSampler(0, tasks=[task])
    time.sleep(0.2)
    sampler.close()
    ended = time.monotonic()
    held = sampler.wait.held(started, ended)
    assert 0.1 < held <= ended - started, held


# What QEMU writes for the harness stays off the host's disk while it runs: a
# write there stops the guest for as long as the disk takes.

def test_the_serial_log_is_in_memory_until_the_tail_closes(tmp_path):
    log = tmp_path / "serial.log"
    tail = prism_session.SerialTail(log)
    try:
        with log.open("w") as f:
            f.write("one\n")
        assert tail.wait_for("one", 2.0)
        home = log.resolve()
        assert home.is_relative_to(prism_session.MEMORY_DIR), home
    finally:
        tail.close()
    assert log.is_file() and not log.is_symlink() and log.read_text() == "one\n"
    assert not home.parent.exists(), "nothing is left in memory"


def test_the_serial_log_of_a_boot_that_wrote_none_is_no_file(tmp_path):
    log = tmp_path / "serial.log"
    prism_session.SerialTail(log).close()
    assert not log.exists() and not log.is_symlink()


def test_a_host_with_no_memory_dir_writes_where_it_was_told(tmp_path, monkeypatch):
    monkeypatch.setattr(prism_session, "MEMORY_DIR", tmp_path / "none")
    log = tmp_path / "serial.log"
    tail = prism_session.SerialTail(log)
    try:
        log.write_text("one\n")
        assert tail.wait_for("one", 2.0) and not log.is_symlink()
    finally:
        tail.close()
    assert log.read_text() == "one\n"
