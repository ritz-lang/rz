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
def test_a_log_within_both_limits_passes():
    v = judged(log())
    assert (len(v.report), v.over, v.wrong, v.missing, v.inconclusive) == (5, [], [], [], [])


@pytest.mark.unit
def test_the_calls_after_a_long_quiet_are_reported_with_their_spread():
    late = next(t for t in judged(log()).report if "after 2 ms" in t)
    assert late.count("p10 2 ns, p90 88888 ns") == 2


@pytest.mark.unit
def test_the_wake_paths_kicks_and_steal_of_the_loaded_call_are_reported():
    paths = next(t for t in judged(log(call_kicks=kicked(ipi_ns=14000))).report
                 if t.startswith("wake paths"))
    assert paths == ("wake paths on pong's CPU: switch 0, kick 2001, wait 0; kicks into user code "
                     "2000 x 14000 ns, into the kernel 1 x 140000 ns; steal ping/pong 0/7 ns")


@pytest.mark.unit
def test_the_call_under_load_is_held_to_twice_the_bare_round_trip_on_two_cpus():
    v = judged(log(call=20000))
    assert (v.over, v.inconclusive) == ([], [])
    assert len(judged(log(call=20001, call_kicks=kicked(ipi_ns=0))).over) == 1, "a kick too fast to excuse it"


@pytest.mark.unit
@pytest.mark.parametrize("call, bare, ipi", [
    (25261, 5754, 14122),       # base 1 of GitHub run 52288777475
    (26164, 5883, 16087),       # base 2
    (25322, 5825, 13596),       # base 3
])
def test_a_slow_call_the_hosts_kick_accounts_for_is_inconclusive(call, bare, ipi):
    """GitHub's nested KVM, AGAST #7511: every call kicked, and the kick's
    delivery to a busy vCPU accounts for the call's excess."""
    v = judged(log(call=call, bare=bare, call_kicks=kicked(ipi_ns=ipi)))
    assert (v.over, v.wrong) == ([], [])
    assert v.inconclusive == [
        f"call under load INCONCLUSIVE: a call took {call} ns, {call - 2 * bare} ns over 2 x {bare} ns "
        f"bare, within 1.5 x the {ipi} ns this host took to deliver each kick to a busy CPU"]


@pytest.mark.unit
def test_an_excess_the_hosts_kick_does_not_account_for_fails():
    """The same host with 30 us more in the kernel's own path after the
    kick: the delivery is as fast, the call is not."""
    v = judged(log(call=55818, bare=5883, call_kicks=kicked(ipi_ns=15765)))
    assert v.inconclusive == []
    assert v.over == ["a call under load took 55818 ns, 44052 ns over 2 x 5883 ns bare, more than "
                      "1.5 x the 15765 ns each kick took to reach a busy CPU"]


@pytest.mark.unit
def test_each_loaded_verdict_prints_call_bare_kick_and_ratio():
    v = judged(log(call=25261, bare=5754, call_kicks=kicked(ipi_ns=14122)))
    assert "call 25261 ns, bare 5754 ns, kick 14122 ns, excess/kick 0.97" in v.report


@pytest.mark.unit
def test_the_kick_accounts_for_at_most_one_and_a_half_times_its_delivery():
    assert judged(log(call=23000, bare=5000, call_kicks=kicked(ipi_ns=8667))).inconclusive
    assert judged(log(call=23000, bare=5000, call_kicks=kicked(ipi_ns=8666))).over


@pytest.mark.unit
def test_kicks_into_the_kernel_excuse_nothing():
    """A kick that landed in kernel code may have waited out interrupts
    held off by this kernel: only those into user code time the host."""
    v = judged(log(call=40000, bare=5000, call_kicks=kicked(ipi_ns=20000, user=0, kernel=ROUNDS)))
    assert v.inconclusive == []
    assert v.over == ["a call under load took 40000 ns, 30000 ns over 2 x 5000 ns bare, and no kick "
                      "into user code timed the host's delivery"]


@pytest.mark.unit
def test_a_loaded_call_whose_wakes_waited_for_a_pick_missed_its_kick():
    """A wake that sent no kick to a busy CPU waits for its tick: the
    mutant that drops #7155's kick, however fast the host."""
    v = judged(log(call_wakes=woken(kick=1, wait=ROUNDS)))
    assert v.wrong == [f"service-call-idle: {ROUNDS} of {ROUNDS + 1} wakes on pong's CPU sent no kick"]


@pytest.mark.unit
def test_a_wake_or_two_with_no_kick_is_not_a_missed_path():
    assert judged(log(call_wakes=woken(kick=ROUNDS, wait=ROUNDS // 100))).wrong == []
    assert len(judged(log(call_wakes=woken(kick=ROUNDS, wait=ROUNDS // 100 + 1))).wrong) == 1


@pytest.mark.unit
def test_wake_paths_or_kick_times_the_boot_could_not_read_are_missing():
    unread = "pong_wakes_switch=? pong_wakes_kick=? pong_wakes_wait=?"
    assert judged(log(call_wakes=unread)).missing == ["wake paths of service-call-idle"]
    assert judged(log(call_kicks="")).missing == ["kick times of service-call-idle"]


@pytest.mark.unit
def test_a_lent_cpu_must_be_cheaper_than_an_unmarked_pair():
    assert len(judged(log(lent=6000)).over) == 1


@pytest.mark.unit
@pytest.mark.parametrize("name", ["shm-pingpong-park-idle", "service-call-idle",
                                  "syscall-forwarded-idle", "service-park", "unmarked-park"])
def test_a_row_the_boot_did_not_print_is_missing(name):
    kept = "\n".join(t for t in log().splitlines() if f" {name} " not in t)
    assert judged(kept).missing


def run_main(tmp_path, capsys, text, hold):
    path = tmp_path / "serial.log"
    path.write_text(text)
    code = rows.main([f"--hold={hold}", str(path)])
    return code, capsys.readouterr().out.splitlines()


@pytest.mark.unit
def test_main_exits_inconclusive_with_its_line_last(tmp_path, capsys):
    code, out = run_main(tmp_path, capsys, log(call=25261, bare=5754, call_kicks=kicked(14122)), 1)
    assert code == rows.EXIT_INCONCLUSIVE
    assert out[-1].startswith("call under load INCONCLUSIVE: ")


@pytest.mark.unit
def test_main_holds_a_missed_kick_on_any_host(tmp_path, capsys):
    code, out = run_main(tmp_path, capsys, log(call_wakes=woken(kick=0, wait=ROUNDS)), 0)
    assert code == 1
    assert "FAIL: service-call-idle: 2000 of 2000 wakes on pong's CPU sent no kick" in out


@pytest.mark.unit
def test_main_leaves_latency_unheld_where_the_host_cannot_time_it(tmp_path, capsys):
    code, out = run_main(tmp_path, capsys, log(call=99999), 0)
    assert code == 0
    assert any(t.startswith("not held on this host: a call under load took 99999 ns") for t in out)
