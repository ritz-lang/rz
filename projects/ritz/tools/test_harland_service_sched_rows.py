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


def log(call=15000, bare=10000, control=14000, lent=5500, plain=6000,
        call_wakes=woken(), control_wakes=woken()):
    return "\r\n".join([
        "[init] run /bin/storeprobe",
        line("shm-pingpong-park-idle", bare, "ping_home=1 pong_home=0 think_ns=100000"),
        line("shm-pingpong-park-idle", 1, "ping_home=0 pong_home=0 think_ns=100000"),
        line("shm-pingpong-park-idle", 1, "ping_home=1 pong_home=0 think_ns=2000000"),
        line("service-call-idle", call,
             f"ping_home=2 pong_home=3 think_ns=100000 ping_steal_ns=0 pong_steal_ns=7 {call_wakes}",
             ROUNDS),
        line("service-call-idle", 900000, "ping_home=2 pong_home=3 think_ns=2000000"),
        line("syscall-forwarded-idle", 50000, "home=2 fwd=1000 think_ns=2000000"),
        line("service-park", lent, "ping_home=2 pong_home=2"),
        line("unmarked-park", plain, "ping_home=2 pong_home=2"),
        line("unmarked-call-idle", control,
             f"ping_home=0 pong_home=1 think_ns=100000 ping_steal_ns=0 pong_steal_ns=0 {control_wakes}",
             ROUNDS),
    ])


def judged(text):
    return rows.judge(rows.parse(text))


@pytest.mark.unit
def test_a_log_within_both_limits_passes():
    v = judged(log())
    assert (len(v.report), v.over, v.wrong, v.missing, v.inconclusive) == (4, [], [], [], [])


@pytest.mark.unit
def test_the_calls_after_a_long_quiet_are_reported_with_their_spread():
    late = next(l for l in judged(log()).report if "after 2 ms" in l)
    assert late.count("p10 2 ns, p90 88888 ns") == 2


@pytest.mark.unit
def test_the_wake_paths_and_steal_of_both_loaded_calls_are_reported():
    paths = next(l for l in judged(log()).report if l.startswith("wake paths"))
    assert "service-call-idle: switch 0, kick 2001, wait 0, steal 0/7 ns" in paths
    assert "unmarked-call-idle: switch 0, kick 2001, wait 0, steal 0/0 ns" in paths


@pytest.mark.unit
def test_the_call_under_load_is_held_to_twice_the_bare_round_trip_on_two_cpus():
    assert judged(log(call=20000)).over == []
    assert judged(log(call=20000)).inconclusive == []
    assert len(judged(log(call=20001, control=10000)).over) == 1


@pytest.mark.unit
def test_a_slow_call_the_control_kept_pace_with_is_the_hosts_and_inconclusive():
    """35.7 us against 8.5 us bare on a GitHub runner, as AGAST #7511 saw it:
    the same kick over batch loops took as long, so the host, not the call."""
    v = judged(log(call=35733, bare=8459, control=34000))
    assert v.over == []
    assert v.inconclusive == [
        "call under load INCONCLUSIVE: a call took 35733 ns, over 2 x 8459 ns bare, and an unmarked "
        "call over batch loops took 34000 ns: the kick to a busy CPU costs this host that much"]


@pytest.mark.unit
def test_a_call_over_twice_the_control_fails_however_slow_the_host():
    v = judged(log(call=68001, bare=8459, control=34000))
    assert v.inconclusive == []
    assert v.over == ["a call under load took 68001 ns, over 2 x 8459 ns bare and 2 x 34000 ns "
                      "for an unmarked call over batch loops"]


@pytest.mark.unit
@pytest.mark.parametrize("name", ["service-call-idle", "unmarked-call-idle"])
def test_a_loaded_call_whose_wakes_waited_for_a_pick_missed_its_kick(name):
    """A wake that sent no kick to a busy CPU waits for its tick: the
    mutant that drops #7155's kick, however fast the host."""
    missed = woken(kick=1, wait=ROUNDS)
    text = log(call_wakes=missed) if name == "service-call-idle" else log(control_wakes=missed)
    v = judged(text)
    assert v.wrong == [f"{name}: {ROUNDS} of {ROUNDS + 1} wakes on pong's CPU sent no kick"]


@pytest.mark.unit
def test_a_wake_or_two_with_no_kick_is_not_a_missed_path():
    assert judged(log(call_wakes=woken(kick=ROUNDS, wait=ROUNDS // 100))).wrong == []
    assert len(judged(log(call_wakes=woken(kick=ROUNDS, wait=ROUNDS // 100 + 1))).wrong) == 1


@pytest.mark.unit
def test_wake_paths_the_boot_could_not_read_are_missing():
    unread = "pong_wakes_switch=? pong_wakes_kick=? pong_wakes_wait=?"
    assert judged(log(call_wakes=unread)).missing == ["wake paths of service-call-idle"]
    assert judged(log(control_wakes="")).missing == ["wake paths of unmarked-call-idle"]


@pytest.mark.unit
def test_a_lent_cpu_must_be_cheaper_than_an_unmarked_pair():
    assert len(judged(log(lent=6000)).over) == 1


@pytest.mark.unit
@pytest.mark.parametrize("name", ["shm-pingpong-park-idle", "service-call-idle",
                                  "syscall-forwarded-idle", "service-park", "unmarked-park",
                                  "unmarked-call-idle"])
def test_a_row_the_boot_did_not_print_is_missing(name):
    kept = "\n".join(l for l in log().splitlines() if f" {name} " not in l)
    assert judged(kept).missing


def run_main(tmp_path, capsys, text, hold):
    path = tmp_path / "serial.log"
    path.write_text(text)
    code = rows.main([f"--hold={hold}", str(path)])
    return code, capsys.readouterr().out.splitlines()


@pytest.mark.unit
def test_main_exits_inconclusive_with_its_line_last(tmp_path, capsys):
    code, out = run_main(tmp_path, capsys, log(call=35733, bare=8459, control=34000), 1)
    assert code == rows.EXIT_INCONCLUSIVE
    assert out[-1].startswith("call under load INCONCLUSIVE: ")


@pytest.mark.unit
def test_main_holds_a_missed_kick_on_any_host(tmp_path, capsys):
    code, out = run_main(tmp_path, capsys, log(call_wakes=woken(kick=0, wait=ROUNDS)), 0)
    assert code == 1
    assert "FAIL: service-call-idle: 2000 of 2000 wakes on pong's CPU sent no kick" in out


@pytest.mark.unit
def test_main_leaves_latency_unheld_where_the_host_cannot_time_it(tmp_path, capsys):
    code, out = run_main(tmp_path, capsys, log(call=99999, control=10000), 0)
    assert code == 0
    assert any(l.startswith("not held on this host: a call under load took 99999 ns") for l in out)
