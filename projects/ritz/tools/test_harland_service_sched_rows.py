"""harland tools/service_sched_rows.py: what test_service_sched_boot.sh holds."""

import importlib.util
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "harland" / "tools" / "service_sched_rows.py"
spec = importlib.util.spec_from_file_location("service_sched_rows", TOOL)
rows = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rows)

ROUNDS = 2000


def line(name, median, extra, iters=10):
    return (f"storeprobe: {name} iters {iters} median_ns {median} p99_ns 99999 min_ns=1 p10_ns=2 "
            f"p90_ns=88888 samples=10 {extra}")


def woken(kick=ROUNDS + 1, wait=0, switch=0):
    return f"pong_wakes_switch={switch} pong_wakes_kick={kick} pong_wakes_wait={wait}"


def kicked(ipi_ns=2000, user=ROUNDS, kernel=1):
    """The kick IPIs pong's CPU took: `user` of them into user code at
    `ipi_ns` each, `kernel` more into kernel code at ten times that."""
    return (f"pong_kicks_user={user} pong_kicks_user_ns={user * ipi_ns} pong_kicks_idle=0 "
            f"pong_kicks_idle_ns=0 pong_kicks_kernel={kernel} pong_kicks_kernel_ns={kernel * ipi_ns * 10}")


def log(call=15000, bare=10000, lent=5500, plain=6000, call_wakes=woken(), call_kicks=kicked()):
    return "\r\n".join([
        "[init] run /bin/storeprobe",
        line("shm-pingpong-park-idle", bare, "ping_home=1 pong_home=0 think_ns=100000"),
        line("shm-pingpong-park-idle", 1, "ping_home=0 pong_home=0 think_ns=100000"),
        line("shm-pingpong-park-idle", 1, "ping_home=1 pong_home=0 think_ns=2000000"),
        line("service-call-idle", call,
             f"ping_home=2 pong_home=3 think_ns=100000 ping_steal_ns=0 pong_steal_ns=7 {call_wakes} "
             f"{call_kicks}", ROUNDS),
        line("service-call-idle", 900000, "ping_home=2 pong_home=3 think_ns=2000000"),
        line("syscall-forwarded-idle", 50000, "home=2 fwd=1000 think_ns=2000000"),
        line("service-park", lent, "ping_home=2 pong_home=2"),
        line("unmarked-park", plain, "ping_home=2 pong_home=2"),
    ])


def judged(text):
    return rows.judge(rows.parse(text))


@pytest.mark.unit
def test_a_log_within_both_limits_passes_and_reports_the_loaded_call():
    v = judged(log(call_kicks=kicked(ipi_ns=14000)))
    assert (len(v.report), v.over, v.wrong, v.missing, v.inconclusive) == (5, [], [], [], [])
    late = next(t for t in v.report if "after 2 ms" in t)
    assert late.count("p10 2 ns, p90 88888 ns") == 2, "the calls after a long quiet, with their spread"
    assert ("wake paths on pong's CPU: switch 0, kick 2001, wait 0; kicks into user code "
            "2000 x 14000 ns, into the kernel 1 x 140000 ns; steal ping/pong 0/7 ns") in v.report


def inconclusive(call, bare, ipi):
    return [f"call under load INCONCLUSIVE: a call took {call} ns, {call - 2 * bare} ns over 2 x {bare} ns "
            f"bare, within 1.5 x the {ipi} ns this host took to deliver each kick to a busy CPU"]


def over(call, bare, ipi):
    return [f"a call under load took {call} ns, {call - 2 * bare} ns over 2 x {bare} ns bare, more than "
            f"1.5 x the {ipi} ns each kick took to reach a busy CPU"]


# (call, bare, user-landed kick ns, kicks into user code, expected over, expected inconclusive)
LOADED = [
    # Twice the bare round trip passes on any host; one more is judged.
    (20000, 10000, 2000, ROUNDS, [], []),
    (20001, 10000, 0, ROUNDS, 1, []),
    # GitHub's nested KVM, AGAST #7511, run 52288777475: every call kicked,
    # and the kick's delivery to a busy vCPU accounts for the excess.
    (25261, 5754, 14122, ROUNDS, [], inconclusive(25261, 5754, 14122)),
    (26164, 5883, 16087, ROUNDS, [], inconclusive(26164, 5883, 16087)),
    (25322, 5825, 13596, ROUNDS, [], inconclusive(25322, 5825, 13596)),
    # The same host with 30 us more in the kernel's own path: the delivery
    # is as fast, the call is not.
    (55818, 5883, 15765, ROUNDS, over(55818, 5883, 15765), []),
    # The kick accounts for at most 1.5 times its delivery.
    (23000, 5000, 8667, ROUNDS, [], inconclusive(23000, 5000, 8667)),
    (23000, 5000, 8666, ROUNDS, over(23000, 5000, 8666), []),
    # A kick that landed in kernel code may have waited out interrupts held
    # off by this kernel: only those into user code time the host.
    (40000, 5000, 20000, 0, ["a call under load took 40000 ns, 30000 ns over 2 x 5000 ns bare, and no kick "
                             "into user code timed the host's delivery"], []),
]


@pytest.mark.unit
def test_a_call_under_load_is_judged_against_twice_bare_and_the_hosts_kick():
    for call, bare, ipi, user, want_over, want_inconclusive in LOADED:
        kernel = ROUNDS if user == 0 else 1
        v = judged(log(call=call, bare=bare, call_kicks=kicked(ipi_ns=ipi, user=user, kernel=kernel)))
        got_over = len(v.over) if isinstance(want_over, int) else v.over
        assert (got_over, v.inconclusive, v.wrong) == (want_over, want_inconclusive, []), (call, bare, ipi)
    v = judged(log(call=25261, bare=5754, call_kicks=kicked(ipi_ns=14122)))
    assert "call 25261 ns, bare 5754 ns, kick 14122 ns, excess/kick 0.97" in v.report


@pytest.mark.unit
def test_a_loaded_call_whose_wakes_sent_no_kick_missed_its_path():
    """A wake that sent no kick to a busy CPU waits for its tick: the
    mutant that drops #7155's kick, however fast the host. One percent is
    let through."""
    v = judged(log(call_wakes=woken(kick=1, wait=ROUNDS)))
    assert v.wrong == [f"service-call-idle: {ROUNDS} of {ROUNDS + 1} wakes on pong's CPU sent no kick"]
    assert judged(log(call_wakes=woken(kick=ROUNDS, wait=ROUNDS // 100))).wrong == []
    assert len(judged(log(call_wakes=woken(kick=ROUNDS, wait=ROUNDS // 100 + 1))).wrong) == 1


@pytest.mark.unit
def test_readings_the_boot_did_not_print_are_missing():
    unread = "pong_wakes_switch=? pong_wakes_kick=? pong_wakes_wait=?"
    assert judged(log(call_wakes=unread)).missing == ["wake paths of service-call-idle"]
    assert judged(log(call_kicks="")).missing == ["kick times of service-call-idle"]
    for name in ["shm-pingpong-park-idle", "service-call-idle", "syscall-forwarded-idle", "service-park",
                 "unmarked-park"]:
        kept = "\n".join(t for t in log().splitlines() if f" {name} " not in t)
        assert judged(kept).missing, name


@pytest.mark.unit
def test_a_lent_cpu_must_be_cheaper_than_an_unmarked_pair():
    assert len(judged(log(lent=6000)).over) == 1


@pytest.mark.unit
def test_main_exit_status_and_its_last_line(tmp_path, capsys):
    path = tmp_path / "serial.log"
    cases = [
        # (log, --hold, exit, a line that must be printed, it must be last)
        (log(call=25261, bare=5754, call_kicks=kicked(14122)), 1, rows.EXIT_INCONCLUSIVE,
         "call under load INCONCLUSIVE: ", True),
        (log(call_wakes=woken(kick=0, wait=ROUNDS)), 0, 1,
         "FAIL: service-call-idle: 2000 of 2000 wakes on pong's CPU sent no kick", False),
        (log(call=99999), 0, 0, "not held on this host: a call under load took 99999 ns", False),
    ]
    for text, hold, want, printed, last in cases:
        path.write_text(text)
        code = rows.main([f"--hold={hold}", str(path)])
        out = capsys.readouterr().out.splitlines()
        assert code == want, printed
        assert any(t.startswith(printed) for t in out), printed
        if last:
            assert out[-1].startswith(printed)
