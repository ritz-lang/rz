"""The self-build boot holds the kernel's stretches to a limit (AGAST #7455).

projects/harland/tools/stretch_budget.py reads the counters a self-build boot
printed and compares its over-budget stretches per 1,000 system calls with the
limits in stretch_budget.toml. These tests pin, without QEMU:

  * the two rates, summed over the CPUs, and the verdict on each side of each
    limit, with the boot's steal;
  * a boot over a limit that lost over 3% of its CPU time to the host is not
    judged, and one that lost 3% or less still fails (AGAST #7776);
  * a failure names the sites, the one with the most first;
  * a log without the counters, or whose sites do not add up, fails;
  * the boot script runs the check on the ritz1 build under KVM, on a target
    that has limits.

One test: the tools/ suite is at its cap (tools_budget.toml).

Runs in `make tools-unit`.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

from case_table import assert_rows

pytestmark = pytest.mark.unit

TOOLS = Path(__file__).resolve().parents[2] / "harland" / "tools"

LOG = """\
[   3.1] boot\r
[selfbuild] counters FWDRATE 1000 ms\r
[selfbuild] counters calls 2000 forwarded 40 per_mille 20 cpu0_share 11.0%\r
[selfbuild] counters CPUS\r
[selfbuild] counters 0 busy 67.2% forwards 0 steal_ns 1 stretches 99 over_budget 5 top from_ns=1 site=x 100000:5\r
[selfbuild] counters 1 busy 53.2% forwards 1 steal_ns 1 stretches 44 over_budget 3 top from_ns=1 site=y 100000:3\r
[selfbuild] counters OVER_BUDGET\r
[selfbuild] counters 0 syscall:259 1 longest_ns 962714\r
[selfbuild] counters 0 forward:258 4 longest_ns 3596905\r
[selfbuild] counters 1 vector:14 3 longest_ns 200000\r
"""


sys.path.insert(0, str(TOOLS))  # stretch_budget.py imports scaling_ratchet.py beside it
SPEC = importlib.util.spec_from_file_location("stretch_budget", TOOLS / "stretch_budget.py")
budget = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = budget
SPEC.loader.exec_module(budget)

BOOT_CHECK = """\
if [ "$TARGET" = ritz1 ] && [ -z "$LOAD" ] && [ "$ACCEL" = kvm ]; then
    python3 "$SCRIPT_DIR/stretch_budget.py" "$LOG" ritz1
    case $? in 0|"$EXIT_INCONCLUSIVE") ;; *) rc=1 ;; esac
fi
"""


def without(text):
    """LOG with the lines that hold `text` lost."""
    return "\n".join(line for line in LOG.split("\n") if text not in line)


def stolen(ns):
    """LOG with `ns` stolen from each of its two CPUs, of a 1 s build."""
    return LOG.replace("steal_ns 1 ", f"steal_ns {ns} ")


def test_the_boot_holds_ritz1_to_its_limits(tmp_path, capsys):
    got = budget.read_log(LOG)
    assert (got.calls, got.over_budget) == (2000, 8)
    assert got.rates() == {"calls": 2.5, "all": 4.0}

    def verdict(log, calls, everything, rc, said, target="ritz1"):
        (tmp_path / "log").write_text(log)
        (tmp_path / "limits.toml").write_text(f"[ritz1]\ncalls = {calls}\nall = {everything}\n")
        got = budget.main([str(tmp_path / "log"), target, "--limits", str(tmp_path / "limits.toml")])
        out = capsys.readouterr().out
        assert got == rc, f"exit {got}: {out}"
        assert ("FAIL" in out) == (rc in (1, 2)), out
        assert ("\nstretch INCONCLUSIVE: " in out) == (rc == 4), out
        assert said in out, out
        if "the sites" in out:
            assert out.index("cpu 0 forward:258: 4, longest 3596 us") < out.index("cpu 1 vector:14: 3")

    missing = "counters are missing"
    assert_rows(verdict, [
        ("at both limits", (LOG, 2.5, 4.0, 0, "8 in 2000 calls")),
        ("calls over", (LOG, 2.49, 4.0, 1, "FAIL: calls: 2.50 per 1,000 (limit 2.49), steal 0.00%")),
        ("all over", (LOG, 2.5, 3.99, 1, "FAIL: all: 4.00 per 1,000 (limit 3.99), steal 0.00%")),
        ("over at 3% steal", (stolen(30_000_000), 2.49, 4.0, 1, "(limit 2.49), steal 3.00%")),
        ("over past 3% steal", (stolen(30_100_000), 2.49, 3.99, 4,
                                "stretch INCONCLUSIVE: the boot lost 3.01% of its CPU time to the host, over 3%: "
                                "calls: 2.50 per 1,000 (limit 2.49); all: 4.00 per 1,000 (limit 3.99)\n")),
        ("within past 3% steal", (stolen(500_000_000), 2.5, 4.0, 0, "steal 50.00%")),
        ("no build time", (without("FWDRATE"), 9, 9, 1, missing)),
        ("no calls line", (without("calls "), 9, 9, 1, missing)),
        ("no CPU lines", (without(" busy "), 9, 9, 1, missing)),
        ("a site lost", (without("forward:258"), 9, 9, 1, missing)),
        ("no limits", (LOG, 9, 9, 2, "no limits for netd", "netd")),
    ])
    assert (TOOLS / "test_selfbuild_boot.sh").read_text().count(BOOT_CHECK) == 1
    assert set(budget.limits_of(budget.LIMITS, "ritz1")) == {"calls", "all"}
