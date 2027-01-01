"""harland tools/scaling_ratchet.py: what test_scaling_boot.sh holds."""

import importlib.util
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "harland" / "tools"
spec = importlib.util.spec_from_file_location("scaling_ratchet", TOOLS / "scaling_ratchet.py")
ratchet = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ratchet
spec.loader.exec_module(ratchet)

LIMITS = ratchet.Limits(cpus=16, cpu0_share_percent=10.0, forwards_per_1000_calls=36.0,
                        longest_stretch_ns=51_200_000, speedup={2: 1.0, 16: 6.0})


def log(cpus, ms, share=9.5, forwarded=34_000, steal_ns=0, top_ns=51_200_000):
    """A boot's lines as test_selfbuild_boot.sh prints them."""
    head = "[selfbuild] counters "
    rows = [f"{n} busy 40.0% forwards 7 steal_ns {steal_ns} stretches 90 over_budget 3 "
            f"top from_ns={top_ns if n == 0 else 3_200_000} site=forward:258 100000:2 {top_ns}:1"
            for n in range(cpus)]
    return "\n".join([
        "boot: KVM", f"{head}FWDRATE {ms} ms",
        f"{head}calls 1000000 forwarded {forwarded} per_mille {forwarded // 1000} cpu0_share {share}%",
        f"{head}CPUS", *[head + r for r in rows], f"{head}KINDS",
        f"{head}TIME", f"{head}0 user 2.4% syscall 12.7% forward 45.6% unaccounted 0.0%",
        "[selfbuild] ALL PASSED"])


def judged(*logs, cores=16):
    return ratchet.judge([ratchet.parse(t) for t in logs], LIMITS, cores)


def lscpu(*cpus):
    """`lscpu -e=CPU,CORE,MAXMHZ` of CPUs given as (core, max MHz)."""
    return "CPU CORE    MAXMHZ\n" + "".join(f"{n:3} {core:4} {mhz:>9}\n" for n, (core, mhz) in enumerate(cpus))


# An i7-13850HX: 8 cores of two threads, two of them faster, and 12 slow cores.
HYBRID = lscpu(*[(n // 2, "5300.0000" if n // 2 in (4, 5) else "5100.0000") for n in range(16)],
               *[(n, "3800.0000") for n in range(8, 20)])
# Two EPYC 9R45s, one thread a core; and as many CPUs, two threads a core.
EPYC = lscpu(*[(n, "4510.2051") for n in range(192)])
THREADED = lscpu(*[(n % 96, "3900.0000") for n in range(192)])


def curve(at16=None, one=None, two=80_000):
    return [one or log(1, 90_000, share=100.0, forwarded=0), log(2, two), at16 or log(16, 12_000)]


def check_a_boot_is_read_from_its_counters_lines():
    boot = ratchet.parse(log(16, 12_000, steal_ns=120_000_000))
    assert (boot.cpus, boot.ms, boot.cpu0_share, boot.forwards) == (16, 12_000, 9.5, 34.0)
    assert (boot.longest_ns, boot.longest_at) == (51_200_000, "CPU 0 forward:258")
    assert boot.steal_percent == pytest.approx(1.0)
    assert ratchet.parse("boot: KVM\n[selfbuild] FAILED\n") is None


def check_a_curve_at_every_limit_passes():
    v = judged(*curve(log(16, 15_000, share=10.0, forwarded=36_000), two=90_000))
    assert (v.over, v.unjudged, v.missing, v.repeat) == ([], [], [], [])
    assert len(v.report) == 5, "three figures at 16 CPUs and two speedups"


# (the 16-CPU boot, what the one failure says)
REGRESSIONS = [
    (log(16, 12_000, share=10.1), "CPU 0's share of all busy time"),
    (log(16, 12_000, forwarded=36_100), "forwards per 1,000 system calls"),
    (log(16, 12_000, top_ns=102_400_000), "longest non-preemptible stretch"),
    (log(16, 15_100), "speedup at 16 CPUs"),
]


def check_each_figure_past_its_limit_fails_alone():
    for boot, said in REGRESSIONS:
        v = judged(*curve(boot))
        assert len(v.over) == 1 and said in v.over[0], (said, v.over)
        assert 16 in v.repeat
    v = judged(*curve(two=90_100))
    assert len(v.over) == 1 and "speedup at 2 CPUs" in v.over[0]
    assert v.repeat == [2]


def check_a_repeat_that_meets_the_limit_passes():
    """A busy host only adds to a figure, so the best boot is judged."""
    slow = log(16, 20_000, share=12.0, top_ns=102_400_000)
    assert len(judged(*curve(slow)).over) == 3
    assert judged(*curve(slow), log(16, 12_000)).over == []


# 10% of a 12 s boot's time on each CPU.
STOLEN = 1_200_000_000


def check_a_figure_a_busy_host_left_within_its_limit_passes():
    """Steal can only have made it worse. CPU 0's share it can lower."""
    v = judged(*curve(log(16, 12_000, steal_ns=STOLEN)))
    assert v.over == [] and v.repeat == [16]
    assert len(v.unjudged) == 1 and "CPU 0's share" in v.unjudged[0]


def check_a_figure_past_its_limit_only_on_a_busy_host_is_not_judged():
    busy = log(16, 20_000, share=30.0, steal_ns=2 * STOLEN, forwarded=36_100, top_ns=102_400_000)
    v = judged(*curve(busy))
    assert v.over == [] and len(v.unjudged) == 4 and v.repeat == [16]
    settled = judged(*curve(busy), log(16, 12_000))
    assert (settled.over, settled.unjudged) == ([], []), "the quiet boot is judged"
    assert len(judged(*curve(busy), log(16, 20_000)).over) == 1, "and fails when it is slow too"


def check_a_boot_whose_stretches_went_unjudged_is_repeated():
    """stretch_budget.py's line in a boot's output (AGAST #7776). A boot past
    the budget on a quiet host never gets here: it fails."""
    rate = "calls: 1.62 per 1,000 (limit 1.5)"
    busy = log(2, 80_000) + f"\nstretch INCONCLUSIVE: the boot lost 9.97% of its CPU time to the host, over 3%: {rate}\n"
    v = judged(*curve()[::2], busy)
    assert (v.over, v.repeat) == ([], [2])
    assert v.unjudged == [f"stretches over 100 us at 2 CPUs: {rate}"]
    settled = judged(*curve(), busy)
    assert (settled.over, settled.unjudged, settled.repeat) == ([], [], []), "another boot at 2 CPUs was judged"


def check_the_speedup_is_over_the_1_cpu_build_less_its_steal():
    """Else a busy host's slow 1-CPU boot would hide a lost speedup."""
    v = judged(*curve(log(16, 16_000), one=log(1, 100_000, share=100.0, steal_ns=10_000_000_000)))
    assert [line for line in v.over if "speedup at 16 CPUs: 5.62" in line], v.over


def check_a_hosts_full_cores_are_counted():
    """Each core once, and only those about as fast as the fastest."""
    cases = [
        (HYBRID, 8),
        (EPYC, 192),
        (THREADED, 96),
        (lscpu(*[(n, "-") for n in range(32)]), 32),    # a host that reports no speeds
        (lscpu(*[(n, "3800.0000") for n in range(15)], (15, "-")), 15),
    ]
    for text, want in cases:
        assert ratchet.full_cores(text) == want, text
    for text in ("", "CPU CORE\n  0    0\n"):
        with pytest.raises(ValueError):
            ratchet.full_cores(text)


def check_only_the_speedups_go_unjudged_without_enough_full_cores():
    """Met or missed, and never repeated: no boot there can settle one."""
    for at16 in (log(16, 12_000), log(16, 40_000)):
        v = judged(*curve(at16), cores=15)
        assert (v.over, v.unjudged, v.repeat) == ([], [], [])
        assert len(v.report) == 5, "the speedups are still reported"
        assert ["speedup at 2 CPUs" in v.unfit[0], "speedup at 16 CPUs" in v.unfit[1]] == [True, True]
        assert judged(*curve(at16), cores=16).unfit == []
    for boot, said in REGRESSIONS[:3]:
        v = judged(*curve(boot), cores=15)
        assert len(v.over) == 1 and said in v.over[0] and v.repeat == [16], (said, v.over)


def check_a_boot_that_did_not_report_is_missing():
    assert judged(*curve()[1:]).missing == ["1 CPUs"]
    assert judged(*curve()[:2]).missing == ["16 CPUs"]


def check_main_exit_status_and_its_last_line(tmp_path, capsys):
    unfit = "scaling INCONCLUSIVE: this host has 8 equal full cores, fewer than the guest's 16, for speedup at 2 CPUs: "
    cases = [
        (EPYC, curve(), 0, "speedup at 16 CPUs: 7.50, stored floor "),
        (THREADED, curve(log(16, 40_000)), 1, "boots to repeat: 16"),
        (EPYC, curve(log(16, 40_000, steal_ns=4_000_000_000)), ratchet.EXIT_INCONCLUSIVE, "boots to repeat: 16"),
        (HYBRID, curve(log(16, 40_000)), ratchet.EXIT_INCONCLUSIVE, unfit),
        (HYBRID, curve(log(16, 12_000, forwarded=36_100)), 1, "boots to repeat: 16"),
    ]
    host = tmp_path / "lscpu.txt"
    table = tmp_path / "limits.toml"
    table.write_text("cpus = 16\ncpu0_share_percent = 10.0\nforwards_per_1000_calls = 36.0\n"
                     "longest_stretch_ns = 51_200_000\n[speedup]\n2 = 1.0\n16 = 6.0\n")
    for cpus, logs, want, last in cases:
        host.write_text(cpus)
        paths = []
        for i, text in enumerate(logs):
            paths.append(tmp_path / f"{i}.txt")
            paths[-1].write_text(text)
        code = ratchet.main(["--limits", str(table), "--host", str(host), *map(str, paths)])
        out = capsys.readouterr().out.splitlines()
        assert code == want and out[-1].startswith(last), out


def check_the_stored_limits_cover_the_curve():
    stored = ratchet.load_limits(TOOLS / "scaling_ratchet.toml")
    assert stored.cpus == 16
    assert sorted(stored.speedup) == [2, 4, 8, 16]
    assert stored.cpu0_share_percent >= 100 / 16, "no share is under a fair one"


def check_an_unknown_or_missing_limit_is_refused(tmp_path):
    good = (TOOLS / "scaling_ratchet.toml").read_text()
    for text in (good.replace("cpu0_share_percent", "cpu0_share"), good.replace("[speedup]", "[speed]")):
        path = tmp_path / "limits.toml"
        path.write_text(text)
        with pytest.raises(ValueError):
            ratchet.load_limits(path)


# One test: the tools suite caps its test count (tools/tools_budget.toml), and a
# failure's traceback names the check_ function that failed.
@pytest.mark.unit
def test_the_scaling_ratchet(tmp_path, capsys):
    check_a_boot_is_read_from_its_counters_lines()
    check_a_curve_at_every_limit_passes()
    check_each_figure_past_its_limit_fails_alone()
    check_a_repeat_that_meets_the_limit_passes()
    check_a_figure_a_busy_host_left_within_its_limit_passes()
    check_a_figure_past_its_limit_only_on_a_busy_host_is_not_judged()
    check_a_boot_whose_stretches_went_unjudged_is_repeated()
    check_the_speedup_is_over_the_1_cpu_build_less_its_steal()
    check_a_hosts_full_cores_are_counted()
    check_only_the_speedups_go_unjudged_without_enough_full_cores()
    check_a_boot_that_did_not_report_is_missing()
    check_main_exit_status_and_its_last_line(tmp_path, capsys)
    check_the_stored_limits_cover_the_curve()
    check_an_unknown_or_missing_limit_is_refused(tmp_path)
