"""harland tools/service_sched_rows.py: what test_service_sched_boot.sh holds."""

import importlib.util
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "harland" / "tools" / "service_sched_rows.py"
spec = importlib.util.spec_from_file_location("service_sched_rows", TOOL)
rows = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rows)


def line(name, median, extra):
    return f"storeprobe: {name} iters 10 median_ns {median} p99_ns 99999 min_ns=1 p10_ns=2 p90_ns=88888 samples=10 {extra}"


def log(call=15000, bare=10000, lent=5500, plain=6000):
    return "\r\n".join([
        "[init] run /bin/storeprobe",
        line("shm-pingpong-park-idle", bare, "ping_home=1 pong_home=0 think_ns=100000"),
        line("shm-pingpong-park-idle", 1, "ping_home=0 pong_home=0 think_ns=100000"),
        line("shm-pingpong-park-idle", 1, "ping_home=1 pong_home=0 think_ns=2000000"),
        line("service-call-idle", call, "ping_home=2 pong_home=3 think_ns=100000"),
        line("service-call-idle", 900000, "ping_home=2 pong_home=3 think_ns=2000000"),
        line("syscall-forwarded-idle", 50000, "home=2 fwd=1000 think_ns=2000000"),
        line("service-park", lent, "ping_home=2 pong_home=2"),
        line("unmarked-park", plain, "ping_home=2 pong_home=2"),
    ])


@pytest.mark.unit
def test_a_log_within_both_limits_passes():
    report, over, missing = rows.judge(rows.parse(log()))
    assert (len(report), over, missing) == (3, [], [])


@pytest.mark.unit
def test_the_calls_after_a_long_quiet_are_reported_with_their_spread():
    late = next(l for l in rows.judge(rows.parse(log()))[0] if "after 2 ms" in l)
    assert late.count("p10 2 ns, p90 88888 ns") == 2


@pytest.mark.unit
def test_the_call_under_load_is_held_to_twice_the_bare_round_trip_on_two_cpus():
    assert rows.judge(rows.parse(log(call=20000)))[1] == []
    assert len(rows.judge(rows.parse(log(call=20001)))[1]) == 1


@pytest.mark.unit
def test_a_lent_cpu_must_be_cheaper_than_an_unmarked_pair():
    assert len(rows.judge(rows.parse(log(lent=6000)))[1]) == 1


@pytest.mark.unit
@pytest.mark.parametrize("name", ["shm-pingpong-park-idle", "service-call-idle",
                                  "syscall-forwarded-idle", "service-park", "unmarked-park"])
def test_a_row_the_boot_did_not_print_is_missing(name):
    kept = "\n".join(l for l in log().splitlines() if f" {name} " not in l)
    assert rows.judge(rows.parse(kept))[2]
