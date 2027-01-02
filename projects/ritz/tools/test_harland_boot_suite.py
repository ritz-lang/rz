"""boot_suite.py splits one boot's serial log into a result per test.

init prints, for each suite a `mode=test suite=...` boot runs
(projects/indium/src/boot_suite.ritz):

    SUITE <suite> BOOT secs=<n>
    TEST <name> START
    ... the test's own output ...
    TEST <name> PASS|FAIL|TIMEOUT secs=<n>
    SUITE <suite> DONE
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "projects" / "harland" / "tools"))
# What session_suite.py and suite_checks.py import from other packages: this
# test reads them, and ritz0_scope.py counts a change to a path a test names.
IMPORTED = (
    "projects/jamz/tools/jamz_window.py",
    "projects/rperf/tools/indium_session.py",
    "projects/tempest/tools/dump_session.py",
)
import boot_suite  # noqa: E402
import ci_local  # noqa: E402
import session_suite  # noqa: E402
import suite_checks  # noqa: E402
import suite_drivers  # noqa: E402
import vcpu_steal  # noqa: E402
from case_table import assert_rows  # noqa: E402

SMOKE_LOG = """\
[OK] kernel noise\r
SUITE smoke BOOT secs=1.250\r
TEST pass START\r
Hello from /test/hello\r
TEST pass PASS secs=0.012\r
TEST fail START\r
[exitcode] exiting 42\r
TEST fail FAIL secs=0.020\r
SUITE smoke DONE\r
SUITE core BOOT secs=1.300\r
TEST hello START\r
hi\r
TEST hello PASS secs=0.010\r
TEST stuck START\r
TEST stuck TIMEOUT secs=10.001\r
SUITE core DONE\r
"""


@pytest.mark.unit
def test_split_gives_each_test_its_verdict_time_and_log():
    boot = boot_suite.split(SMOKE_LOG)
    assert [s.name for s in boot.suites] == ["smoke", "core"]
    smoke = boot.suites[0]
    assert smoke.boot_secs == 1.25
    assert smoke.done
    assert [(t.name, t.verdict, t.secs) for t in smoke.tests] == [
        ("pass", "PASS", 0.012), ("fail", "FAIL", 0.020)]
    assert smoke.tests[0].log == ["Hello from /test/hello"]
    assert smoke.tests[1].log == ["[exitcode] exiting 42"]
    core = boot.suites[1]
    assert [(t.name, t.verdict) for t in core.tests] == [("hello", "PASS"), ("stuck", "TIMEOUT")]
    assert boot.overhead_secs == 1.25


@pytest.mark.unit
def test_a_test_that_never_finished_is_incomplete_with_the_rest_of_the_log():
    log = "SUITE core BOOT secs=2.000\nTEST hello START\nhi\nKERNEL PANIC: oops\n"
    boot = boot_suite.split(log)
    (t,) = boot.suites[0].tests
    assert t.verdict == "INCOMPLETE"
    assert t.secs is None
    assert t.log == ["hi", "KERNEL PANIC: oops"]
    assert not boot.suites[0].done


@pytest.mark.unit
def test_a_suite_error_is_kept():
    boot = boot_suite.split("SUITE nope BOOT secs=unknown\n"
                            "SUITE nope ERROR no manifest at /etc/suites/nope.suite (errno 2)\n"
                            "SUITE nope DONE\n")
    (s,) = boot.suites
    assert s.boot_secs is None
    assert s.error == "no manifest at /etc/suites/nope.suite (errno 2)"
    assert s.done
    assert boot.overhead_secs is None


@pytest.mark.unit
def test_only_whole_lines_are_protocol():
    boot = boot_suite.split("SUITE core BOOT secs=1.000\n"
                            "TEST a START\n"
                            "echo TEST a PASS secs=0.1\n"
                            "TEST a FAIL secs=0.200\n"
                            "SUITE core DONE\n")
    (t,) = boot.suites[0].tests
    assert t.verdict == "FAIL"
    assert t.log == ["echo TEST a PASS secs=0.1"]


@pytest.mark.unit
def test_judge_passes_a_clean_boot_and_an_expected_failure_and_fails_the_rest():
    def judged(log, suites, expected, want):
        results = boot_suite.judge(boot_suite.split(log), suites, expected)
        assert [(r.key, r.verdict, r.ok) for r in results] == want

    fail = {"smoke/fail": "FAIL"}
    assert_rows(judged, [
        ("a clean boot and an expected failure",
         (SMOKE_LOG.replace("TIMEOUT secs=10.001", "PASS secs=0.100"), ["smoke", "core"], fail,
          [("smoke/pass", "PASS", True), ("smoke/fail", "FAIL", True),
           ("core/hello", "PASS", True), ("core/stuck", "PASS", True)])),
        ("an expected failure that never ran",
         ("SUITE smoke BOOT secs=1.000\nSUITE smoke DONE\n", ["smoke"], fail,
          [("smoke/fail", "NOT RUN", False)])),
        ("a failure and a timeout",
         (SMOKE_LOG, ["smoke", "core"], {},
          [("smoke/pass", "PASS", True), ("smoke/fail", "FAIL", False),
           ("core/hello", "PASS", True), ("core/stuck", "TIMEOUT", False)])),
        ("an unexpected pass",
         (SMOKE_LOG.replace("TEST fail FAIL", "TEST fail PASS"), ["smoke"], fail,
          [("smoke/pass", "PASS", True), ("smoke/fail", "PASS", False)])),
    ])


@pytest.mark.unit
def test_judge_fails_a_suite_that_did_not_run_finish_or_load():
    boot = boot_suite.split("SUITE core BOOT secs=1.000\nTEST a START\n"
                            "SUITE bad BOOT secs=1.000\nSUITE bad ERROR no manifest\n"
                            "SUITE bad DONE\n")
    results = boot_suite.judge(boot, ["core", "bad", "smoke"], {})
    assert [(r.key, r.verdict, r.ok) for r in results] == [
        ("core/a", "INCOMPLETE", False),
        ("core", "NOT DONE", False),
        ("bad", "ERROR", False),
        ("smoke", "NOT RUN", False)]


@pytest.mark.unit
def test_main_writes_results_and_excerpts_and_exits_on_the_verdict(tmp_path, capsys):
    log = tmp_path / "serial.log"
    log.write_text(SMOKE_LOG)
    out = tmp_path / "out"
    rc = boot_suite.main(["split", str(log), "--suites", "smoke,core",
                          "--expect-fail", "smoke/fail", "--out", str(out)])
    assert rc == 1, "core/stuck timed out"
    rows = (out / boot_suite.RESULTS_NAME).read_text().splitlines()
    assert rows == ["smoke/pass\tPASS\t0.012\tok", "smoke/fail\tFAIL\t0.020\tok",
                    "core/hello\tPASS\t0.010\tok", "core/stuck\tTIMEOUT\t10.001\tbad"]
    assert (out / "core.stuck.log").read_text() == ""
    assert (out / "smoke.fail.log").read_text() == "[exitcode] exiting 42\n"
    printed = capsys.readouterr().out
    assert "BOOT OVERHEAD secs=1.250" in printed
    assert "core/stuck" in printed

    log.write_text(SMOKE_LOG.replace("TIMEOUT secs=10.001", "PASS secs=0.100"))
    assert boot_suite.main(["split", str(log), "--suites", "smoke,core",
                            "--expect-fail", "smoke/fail", "--out", str(out)]) == 0


@pytest.mark.unit
def test_read_results_reads_what_main_wrote(tmp_path):
    (tmp_path / boot_suite.RESULTS_NAME).write_text(
        "smoke/pass\tPASS\t0.012\tok\ncore/x\tINCOMPLETE\t-\tbad\n")
    assert boot_suite.read_results(tmp_path / boot_suite.RESULTS_NAME) == [
        boot_suite.Result("smoke/pass", "PASS", 0.012, True),
        boot_suite.Result("core/x", "INCOMPLETE", None, False)]


@pytest.mark.unit
def test_a_check_fails_a_test_that_exited_well_and_reruns_it_alone():
    """A problem the host finds in a passed test's log is a FAIL with the
    problem in its log; a test that failed by itself is not read again."""
    log = ("[boot-test] PASS vm\r\nSUITE s BOOT secs=1.0\nTEST a START\n\x1b]5465;linux\x07hi\n"
           "\x1b]5465;native\x07TEST a PASS secs=0.1\nTEST b START\nTEST b PASS secs=0.1\nSUITE s DONE\n")
    words = []

    def boot(w):
        words.append(w)
        return boot_suite.BootLog(log, "off")

    def rows(check, boot_check, want):
        words.clear()
        run = boot_suite.run_suites(boot, ["s"], {}, checks={"s/a": check},
                                    boot_checks={"s": boot_check})
        assert [(r.key, r.verdict, r.ok) for r in run.results] == want
        return run

    clean = [("s/boot", "PASS", True), ("s/a", "PASS", True), ("s/b", "PASS", True)]
    rows(lambda log: [] if log == ["hi"] else [f"log {log}"],
         lambda log: [] if log == ["[boot-test] PASS vm"] else [f"preamble {log}"], clean)
    assert len(words) == 1
    run = rows(lambda log: ["no ho"], lambda log: ["no vm"], [
        ("s/boot", "BOOT CHECK", False), ("s/a", "FAIL, alone FAIL", False), ("s/b", "PASS", True)])
    assert words[1:] == ["mode=test suite=s only=a"]
    assert run.boot.suites[0].tests[0].log == ["hi", "[host] no ho"]


# --- suite_checks.py -------------------------------------------------------

# What writes to the serial line while init says how prismd's client ended.
PRISMD_CONSOLE = ("prism/src/prismd.ritz", "indium/src/init_modes.ritz")


@pytest.mark.unit
def test_what_shares_the_console_with_prismds_client_prints_whole_lines():
    """The kernel keeps one write whole, not one line: a line printed in two
    can have another process's line inside it, which `_client` then misses."""
    def prints_whole_lines(source):
        text = (Path(__file__).resolve().parents[2] / source).read_text()
        printed = re.findall(r'^\s*(?:print|eprint)\("(.*)"\)', text, re.M)
        assert printed, f"no print in {source}"
        assert [p for p in printed if not p.endswith("\\n")] == []

    assert_rows(prints_whole_lines, [(source, (source,)) for source in PRISMD_CONSOLE])


@pytest.mark.unit
def test_the_session_names_its_shell_before_the_shell_runs():
    """login_session.py reads `session: shell is pid P` from the login's
    output up to the shell's first prompt. The session prints it with the
    shell made and held, before one instruction of it runs, so the line
    can't land inside what the shell prints."""
    text = (Path(__file__).resolve().parents[2] / "prism/src/usersession/main.ritz").read_text()
    body = re.search(r"^fn run_console\(\).*?(?=^\S)", text, re.M | re.S)
    assert body, "no run_console in usersession"
    steps = [m.group(0) for m in re.finditer(r"\.spawn_held\(\)|\.spawn\(\)|session: shell is pid|\.start\(\)",
                                             body.group(0))]
    assert steps == [".spawn_held()", "session: shell is pid", ".start()"], steps


# `smptest idle` and `smptest slice` on two vCPUs, `smptest work` on one, then
# all of smptest on four, on the SVM gate: lx prints the exits, its net tier
# and its drive at the end of the idle run and the four-vCPU one.
AVX_HELD = ["smpinit: lx exited 0", "smpinit: lx exited 0", "smpinit: the guest beside it exited 0"]
SMP_IDLE = ["smp: idle 100", "smp: done", "lx: vm exits 3000 net 1g drive at-once", "smpinit: lx exited 0"]
SMP_SLICE = ["smp: slice 100", "smp: done", "smpinit: lx exited 0"]
SMP_ONE = ["smp: workers 0:370 0:371 0:369 0:372", "smp: work 1 4 372000", "smp: done",
           "smpinit: lx exited 0"]
SMP_FOUR = ["smp: spread 0 1 2 3", "smp: futex 10000 5 6", "smp: shootdown ok",
            "smp: truncate ok", "smp: fork ok", "smp: touch ok",
            "smp: workers 0:99 1:97 2:98 3:100", "smp: work 4 4 100000", "smp: done",
            "lx: vm exits 900 net 1g drive at-once", "smpinit: lx exited 0"]
# Last, l4test's stall: host calls beside threads stuck on host pipes.
STALL = ["l4: host call us 41", "l4: ran on", "l4: fed ok", "l4: unstuck ok", "smpinit: stall ok"]
SMP_LOG = SMP_IDLE + SMP_SLICE + SMP_ONE + SMP_FOUR + STALL
# c6test's timed walks, which lx/calls requires.
WALKS = ["c6: short paths: worst walk took 640 us", "c6: long paths: worst walk took 701 us"]
# c6test's root pass, which lx/calls requires after the user's: one row the
# user pass skipped, run as root, and root's tally.
ROOT = ["c6: ran search as root", "c6: root done 12/12"]
# Its bound pass, in a root with /tmp bound at /bound, which lx/calls
# requires after root's.
BOUND = ["c6: bound done 2/2"]
# Its exec pass on four vCPUs, which lx/calls requires last.
SMP = ["c6: exec-smp done 17/17"]
# The user's pass, then root's, the bound one and the exec one.
USER = [*WALKS, "c6: skipped search: needs root", "c6: done 60/60"]
CALLS = [*USER, *ROOT, *BOUND, *SMP]
# What suite lx-alpine's strace prints on Linux (lx_fixtures.py STRACE_RUN).
DOCKER = "Docker version 29.10.2, build 57d3ebd"
TERRAFORM_SUM = "1adb12a74e822f9e41db5716c1b07e361bd488aaf984d5bb6b315ec07b2b7525  /usr/bin/terraform"
TERRAFORM = ["Terraform v1.17.3", "on linux_amd64", ""]
STRACE = ["10", "pipe-exit 0", "10", "traced-pipe-exit 0", "three-exit 3", "traced-three-exit 3",
          DOCKER, "go-exit 0", DOCKER, "traced-go-exit 0", TERRAFORM_SUM, *TERRAFORM, "tf-exit 0",
          *TERRAFORM, "traced-tf-exit 0", "3", "strace-saw-exit", "strace-saw-three",
          "clock-calls 0", "strace-complete"]
# On a host's SVM every vm-contain guest runs; on TCG the #DB loop is skipped.
VM_KVM_LOG = [f"[ 1.0] [boot-test] PASS {t}" for t in suite_checks._VM_TESTS] + [
    "vm-guest", "vm-woke", "[ 1.0] [vm] owner survived"]
DB_SKIPPED = "[ 1.0] [vm-contain] #DB loop: skipped: QEMU's TCG can abort on it"
VM_LOG = [*VM_KVM_LOG[:-1], DB_SKIPPED, VM_KVM_LOG[-1]]
# On VMX the kernel runs only the vm tests both backends have.
VMX_LOG = [f"[ 1.0] [boot-test] PASS {t}" for t in ("vm", "vm-grant", "vm-exit", "vm-rdtscp", "vm-contain")] + [
    "vm-guest", "vm-woke", "[ 1.0] [vm] owner survived"]


def _svm(log):
    return suite_checks.vm_self_tests(log, "svm")


def _svm_kvm(log):
    return suite_checks.vm_self_tests(log, "svm-kvm")


def _vmx(log):
    return suite_checks.vm_self_tests(log, "vmx")


# Suite lx's threads, as l4test prints it where vCPUs run at once (svm).
THREADS_LOG = [
    "l4: child SIGILL ok", "l4: child SIGALRM ok", "l4: child SIGSEGV ok", "l4: munmap isolated",
    "l4: preempted ok", "l4: signal return ok", "l4: handler context ok", "l4: cancelled ok",
    "l4: four vcpus ok", "l4: stress 4000 ok", "l4: sync ok", "l4: futex 1000 565454664", "l4: resumed ok",
    "l4: vcpus run at once",
    "l4: clock beside lock gap 15600 us, 5 calls held up to 196465 us, limit 20000 us",
    "l4: ring 3 beside munmap waited out 1 of 6, 1 of 3 munmaps, largest gap 19558 us over mmap, mmap up to 441218 us, "
    "mprotect up to 25328 us, munmap up to 57003 us, largest outside the ops 0 us, vcpus 0 and 3, "
    "fails at 3 of 6, 2 of 3 munmaps or 20000 us",
    "l4: ready beside a long call from clock 21000000 us",
    "l4: ready beside a long call gap 14658 us to clock 21400000 us, 7 calls up to 90000 us, vcpu 0 then 1, "
    "limit 20000 us",
    "l4: alone after the sibling left from clock 22000000 us",
    "l4: alone after the sibling left gap 10565 us to clock 22400000 us, 7100 us from a call's end, "
    "7 calls beside up to 90000 us, vcpu 1, limit 20000 us",
    "l4: calls beside path walks gap 16148 us, 4 walks up to 496972 us, limit 20000 us",
    "l4: naps beside calls 804, 581 without, 38498 calls, limit 50%",
    "l4: ends beside threads by kill ok", "l4: ends beside threads by kill in walks ok",
    "l4: ends beside threads by exit_group ok", "l4: ends beside a sharer of its memory ok",
    "l4: other", "l4: got abcd", "l4: busy sibling ok", "l4: stall 1 ok", "l4: stall 4 ok", "l4: done",
]
# And where they take turns (vmx): the limits count the sibling's calls.
THREADS_TURNS = {
    13: "l4: vcpus take turns",
    14: "l4: clock beside lock gap 624827 us, 1 calls held up to 624416 us, limit 644416 us",
    15: "l4: ring 3 beside munmap waited out 4 of 6, 3 of 3 munmaps, largest gap 1287368 us over mmap, "
        "mmap up to 1291816 us, mprotect up to 16830 us, munmap up to 16133 us, largest outside the ops 0 us, "
        "vcpus 0 and 3, fails at 20000 us",
    21: "l4: naps beside calls 73, 235 without, 427023 calls, no limit",
}
THREADS_VMX_LOG = [THREADS_TURNS.get(i, line) for i, line in enumerate(THREADS_LOG)]


def _threads_svm(log):
    return suite_checks.lx_threads(log, "svm")


def _threads_svm_kvm(log):
    return suite_checks.lx_threads(log, "svm-kvm")


def _threads_vmx(log):
    return suite_checks.lx_threads(log, "vmx")


# What suite lx-alpine's gdb prints on Linux (lx_fixtures.py GDB_RUN): the
# session with gdbprog, then with gdbprog-pie, which Linux loaded at
# 0x7ffff7ff3000.
GDB = ['x=3', 'prog-exit 3',
       'Breakpoint 1 at 0x4011a7: file gdbprog.c, line 11.',
       '',
       'Breakpoint 1, add (a=1, b=2) at gdbprog.c:11',
       '11\tint add(int a, int b) { return a + b; }',
       '#0  add (a=1, b=2) at gdbprog.c:11',
       '#1  0x00000000004011cb in main () at gdbprog.c:14',
       '0x00000000004011aa\t11\tint add(int a, int b) { return a + b; }',
       '$1 = (void (*)()) 0x4011aa <add+13>',
       '$2 = 40',
       '0x00000000004011cb in main () at gdbprog.c:14',
       '14\t    int x = add(counter, 2);',
       'Value returned is $3 = 3',
       'x=7',
       '[Inferior 1 (process 21) exited with code 07]',
       'gdb-exit 0',
       'x=3', 'pie-prog-exit 3',
       'Breakpoint 1 at 0x143f: file gdbprog.c, line 11.',
       '',
       'Breakpoint 1, add (a=1, b=2) at gdbprog.c:11',
       '11\tint add(int a, int b) { return a + b; }',
       '#0  add (a=1, b=2) at gdbprog.c:11',
       '#1  0x00007ffff7ff7463 in main () at gdbprog.c:14',
       '0x00007ffff7ff7442\t11\tint add(int a, int b) { return a + b; }',
       '$1 = (void (*)()) 0x7ffff7ff7442 <add+13>',
       '$2 = 40',
       '0x00007ffff7ff7463 in main () at gdbprog.c:14',
       '14\t    int x = add(counter, 2);',
       'Value returned is $3 = 3',
       'x=7',
       '[Inferior 1 (process 35) exited with code 07]',
       'pie-gdb-exit 0',
       'gdb-complete']


def _without(log, i, *instead):
    return [*log[:i], *instead, *log[i + 1:]]


def _no_control() -> int:
    raise AssertionError("the host's control was taken for a speed-up under the limit")


def _smp_problems(log):
    """lx/smp's findings but its speed-up figure, judged with the host's
    four busy processes at a perfect 250 per mille, should it be taken."""
    return [f for f in suite_checks.lx_smp(lambda: 250)(log) if not isinstance(f, suite_checks.Figure)]


@pytest.mark.unit
def test_the_lx_checks_refuse_what_an_exit_status_hides():
    checks = {**suite_checks.CHECKS, "lx/smp": _smp_problems}

    def problems(check, log, want):
        got = check(log)
        assert (want in "; ".join(map(str, got))) if want else got == [], got

    hello = ["enosys 999", "hello"]
    island = ['PRETTY_NAME="island rootfs"', "island: dotdot refused", "island: link refused",
              "island: relative link refused", "island-bound", "island: bind written",
              "island: guest done", "", "island: host sees the bind's write", "island: all done"]
    caps = ["cap: start", "cap: fds 1024 then EMFILE", "cap: tasks 1024 then EAGAIN",
            "cap: memory 762 MiB held", "cap: done", "cap: zombies hold no memory", "cap: memory refused ENOMEM",
            "cap: memory toucher killed", "lxk: out of memory: killed a task",
            "cap: copy-on-write breaker killed", "cap: done", "", "cap: all done"]
    release = ["PRETTY_NAME=\"Ubuntu 26.04.1 LTS\"", "ID=ubuntu"]
    ubuntu = ["bin", "lib64", "ls-exit 0", "total 20", "lrwxrwxrwx 1 0 0 7 Dec 28 06:59 bin -> usr/bin",
              "ls-la-exit 0", *release, "cat-exit 0", *release, "cp-exit 0", "cat", "ls",
              "gnuls-exit 0", "ubuntu-complete"]
    assert_rows(problems, [
        ("ubuntu", (checks["lx-alpine/ubuntu"], ubuntu, "")),
        ("a rust program that crashed", (checks["lx-alpine/ubuntu"],
                                         [*ubuntu[:2], "Segmentation fault", "ls-exit 139", *ubuntu[3:]],
                                         "Segmentation fault")),
        ("rseq logged", (checks["lx-alpine/ubuntu"], ["enosys 334", *ubuntu], "enosys 334")),
        ("a refused copy", (checks["lx-alpine/ubuntu"], _without(ubuntu, 11, "cp-exit 1"), "cp-exit 0")),
        ("hello", (checks["lx/hello"], hello, "")),
        ("out of order", (checks["lx/hello"], hello[::-1], "no line 'hello'")),
        ("a kernel that stopped", (checks["lx/hello"],
                                   [*hello, "lx: the guest kernel stopped: a page fault in the kernel at 0x1f0a2c"],
                                   "guest kernel stopped")),
        ("a guest that spun", (checks["lx/hello"],
                               [*hello, "lx: the guest kept parking with nothing to serve"], "kept parking")),
        ("a park with no resume", (checks["lx/hello"],
                                   [*hello, "lx: the guest parked without a resume address"], "resume address")),
        ("a vCPU it does not have", (checks["lx/hello"],
                                     [*hello, "lx: the host named a vCPU the guest does not have"], "named a vCPU")),
        ("an svm exit", (checks["lx/hello"], [*hello, "[vm] exit 0x7f info 0x0 gpa 0x0"], "[vm] exit")),
        ("a vmx exit", (checks["lx/hello"], [*hello, "[vm] vmx exit 0x2"], "vmx exit")),
        ("a vCPU vmx could not program", (checks["lx/hello"],
                                          [*hello, "[vm] vmx program failed: vcpu 1, VMPTRLD of its VMCS"],
                                          "vmx program failed")),
        ("all calls", (checks["lx/calls"], CALLS, "")),
        ("a failed call", (checks["lx/calls"], [*WALKS, "c6: done 59/60", *ROOT, *BOUND, *SMP], "59 of 60")),
        ("a short list", (checks["lx/calls"], [*WALKS, "c6: done 9/9", *ROOT, *BOUND, *SMP], "at least 50")),
        ("no such call", (checks["lx/calls"], ["enosys 41", *CALLS], "enosys 41")),
        ("no walk times", (checks["lx/calls"], CALLS[2:], "short paths")),
        ("no long walk time", (checks["lx/calls"], CALLS[:1] + CALLS[2:], "long paths")),
        ("no short walk time", (checks["lx/calls"], CALLS[1:], "short paths")),
        ("calls cut off", (checks["lx/calls"], [], "did not finish")),
        ("no root pass", (checks["lx/calls"], [*USER, *BOUND, *SMP], "root pass did not finish")),
        ("a failed root call", (checks["lx/calls"], [*USER, ROOT[0], "c6: root done 11/12", *BOUND, *SMP], "11 of 12")),
        ("a short root list", (checks["lx/calls"], [*USER, ROOT[0], "c6: root done 3/3", *BOUND, *SMP], "at least 10")),
        ("a skip root never ran", (checks["lx/calls"],
                                   [*USER, "c6: ran creation as root", ROOT[-1], *BOUND, *SMP],
                                   "'search' skipped for its uid and never run as root")),
        ("no bound pass", (checks["lx/calls"], [*USER, *ROOT, *SMP], "bound pass did not finish")),
        ("a failed bound call", (checks["lx/calls"], [*USER, *ROOT, "c6: bound done 1/2", *SMP], "1 of 2")),
        ("a short bound list", (checks["lx/calls"], [*USER, *ROOT, "c6: bound done 1/1", *SMP], "at least 2")),
        ("no exec pass", (checks["lx/calls"], [*USER, *ROOT, *BOUND], "exec-smp pass did not finish")),
        ("a failed exec call", (checks["lx/calls"], [*USER, *ROOT, *BOUND, "c6: exec-smp done 16/17"], "16 of 17")),
        ("a short exec list", (checks["lx/calls"], [*USER, *ROOT, *BOUND, "c6: exec-smp done 7/7"], "at least 17")),
        ("ptrace", (checks["lx/ptrace"], ["pt: untraced getppid 160 ns", "pt: seize ok", "pt: done 53/53"], "")),
        ("a failed ptrace check", (checks["lx/ptrace"], ["pt: seize FAIL rc 0x1", "pt: done 52/53"], "52 of 53")),
        ("ptrace cut off", (checks["lx/ptrace"], ["pt: seize ok"], "did not finish")),
        ("a short ptrace list", (checks["lx/ptrace"], ["pt: done 3/3"], "at least 53")),
        ("strace", (checks["lx-alpine/strace"], STRACE, "")),
        ("debug", (checks["lx/debug"], ["gt: untraced int3 is SIGTRAP ok", "gt: done 66/66"], "")),
        ("a failed debug check", (checks["lx/debug"], ["gt: singlestep FAIL rip 0x0", "gt: done 65/66"],
                                  "65 of 66")),
        ("debug cut off", (checks["lx/debug"], ["gt: setregs ok"], "gdbtest did not finish")),
        ("a gdbtest without the /proc checks", (checks["lx/debug"], ["gt: done 46/46"], "at least 66")),
        ("avx", (checks["lx/avx"], ["avx: done 23/23", *AVX_HELD], "")),
        ("avx on a CPU without it", (checks["lx/avx"],
                                     ["avx: no AVX, and CPUID says so ok", "avx: done 1/1", *AVX_HELD], "")),
        ("a failed avx check", (checks["lx/avx"], ["avx: page fault FAIL 16", "avx: done 22/23", *AVX_HELD],
                                "22 of 23")),
        ("a short avx list", (checks["lx/avx"], ["avx: done 1/1", *AVX_HELD], "at least 23")),
        ("no two guests at once", (checks["lx/avx"], ["avx: done 23/23", *AVX_HELD[:2]], "beside it")),
        ("gdb", (checks["lx-alpine/gdb"], GDB, "")),
        ("gdb's status lost", (checks["lx-alpine/gdb"], _without(GDB, 15, "[Inferior 1 (process 21) exited with code 03]"),
                               "'gdb-exit 0'")),
        ("the PIE's status lost", (checks["lx-alpine/gdb"],
                                   _without(GDB, 32, "[Inferior 1 (process 35) exited with code 03]"),
                                   "exited with code 07")),
        ("no PIE session", (checks["lx-alpine/gdb"], [*GDB[:17], "gdb-complete"], "'x=3' after")),
        ("a PIE breakpoint not at its file offset", (checks["lx-alpine/gdb"],
                                                     _without(GDB, 19, "Breakpoint 1 at 0x1440: file gdbprog.c, line 11."),
                                                     "0x143f")),
        ("no /proc/PID/mem", (checks["lx-alpine/gdb"],
                              _without(GDB, 3, "warning: opening /proc/self/mem file failed: No such file or directory (2)"),
                              "/proc/self/mem")),
        ("a breakpoint gdb cannot set", (checks["lx-alpine/gdb"],
                                         ["Cannot insert breakpoint 1.", *GDB], "Cannot ")),
        ("another gdb warning", (checks["lx-alpine/gdb"],
                                 ["warning: Could not trace the inferior process.", *GDB], "Could not trace")),
        ("a call gdb says failed", (checks["lx-alpine/gdb"],
                                    ["[fcntl F_SETFL failed in terminal_inferior: Invalid argument]", *GDB],
                                    "F_SETFL failed")),
        ("membarrier refused", (checks["lx-alpine/gdb"], ["enosys 324", *GDB], "enosys 324")),
        ("no ASLR switch", (checks["lx-alpine/gdb"],
                            ["warning: Error disabling address space randomization: Function not implemented",
                             *GDB], "address space randomization")),
        ("a traced exit status lost", (checks["lx-alpine/strace"], _without(STRACE, 5, "traced-three-exit 0"),
                                       "traced-three-exit 3")),
        ("a Go program traced to death", (checks["lx-alpine/strace"],
                                          _without(STRACE, 9, "traced-go-exit 2"), "traced-go-exit 0")),
        ("a staged file read short", (checks["lx-alpine/strace"],
                                      _without(STRACE, 10, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
                                               "  /usr/bin/terraform"), "/usr/bin/terraform")),
        ("terraform traced to death", (checks["lx-alpine/strace"],
                                       _without(STRACE, 18, "traced-tf-exit 2"), "traced-tf-exit 0")),
        ("a clock read by a call", (checks["lx-alpine/strace"],
                                    _without(STRACE, STRACE.index("clock-calls 0"), "clock-calls 3"),
                                    "clock-calls 0")),
        ("strace refused", (checks["lx-alpine/strace"],
                            ["strace: test_ptrace_get_syscall_info: PTRACE_TRACEME: Function not implemented",
                             *STRACE], "strace: ")),
        ("smp", (checks["lx/smp"], SMP_LOG, "")),
        ("a shared vCPU", (checks["lx/smp"], _without(SMP_LOG, 11, "smp: spread 0 1 1 3"), "four vCPUs")),
        ("no scaling", (checks["lx/smp"], _without(SMP_LOG, 18, "smp: work 4 4 186000"), "500 per mille")),
        ("scaling under the limit", (checks["lx/smp"], _without(SMP_LOG, 18, "smp: work 4 4 185000"), "")),
        ("no work time", (checks["lx/smp"], _without(SMP_LOG, 18), "no work time")),
        ("a guest clock that jumped", (checks["lx/smp"],
                                       _without(SMP_LOG, 17, "smp: workers 0:99 1:25 2:98 3:100"), "clock")),
        ("no worker times", (checks["lx/smp"], _without(SMP_LOG, 17), "clock")),
        ("three runs of four", (checks["lx/smp"], [*SMP_IDLE, *SMP_SLICE, *SMP_ONE, *SMP_FOUR[:-1], *STALL], "all four runs")),
        ("no shootdown", (checks["lx/smp"], _without(SMP_LOG, 13), "shootdown")),
        ("no truncate", (checks["lx/smp"], _without(SMP_LOG, 14), "truncate")),
        ("no fork", (checks["lx/smp"], _without(SMP_LOG, 15), "fork")),
        ("no touch", (checks["lx/smp"], _without(SMP_LOG, 16), "touch")),
        ("an idle vCPU that spun", (checks["lx/smp"],
                                    _without(SMP_LOG, 2, "lx: vm exits 3001 net 1g"), "did not sleep")),
        ("no slice", (checks["lx/smp"], _without(SMP_LOG, 4), "slice")),
        ("no exit count", (checks["lx/smp"], _without(SMP_LOG, 2), "no VM exit count")),
        ("no drive", (checks["lx/smp"], _without(SMP_LOG, 20, "lx: vm exits 900 net 1g"), "how lx drove")),
        ("a drive it does not know", (checks["lx/smp"],
                                      _without(SMP_LOG, 20, "lx: vm exits 900 net 1g drive sideways"),
                                      "drive 'sideways'")),
        ("no report after the four-vCPU run", (checks["lx/smp"], _without(SMP_LOG, 20), "how lx drove")),
        ("caps", (checks["lx/caps"], caps, "")),
        ("a cap that failed", (checks["lx/caps"], [*caps, "cap: FAIL ENOMEM after MiB 512"],
                               "found 'cap: FAIL ENOMEM after MiB 512'")),
        ("no ENOMEM", (checks["lx/caps"], _without(caps, 6), "refused ENOMEM")),
        ("no toucher killed", (checks["lx/caps"], _without(caps, 7), "toucher killed")),
        ("no stall run", (checks["lx/smp"], SMP_LOG[:-1], "stall ok")),
        ("no host call time", (checks["lx/smp"], _without(SMP_LOG, 22), "host call us")),
        ("island", (checks["lx/island"], island, "")),
        ("a leak", (checks["lx/island"], [*island, "island-secret"], "island-secret")),
        ("vm", (_svm, VM_LOG, "")),
        ("vm-runner is not vm-runner-stop", (_svm, _without(VM_LOG, 11), "PASS vm-runner")),
        ("the owner died", (_svm, VM_LOG[:-1], "owner survived")),
        ("a self-test failed", (_svm, [*VM_LOG, "[boot-test] FAIL heap"], "FAIL heap")),
        ("svm still runs its own vm tests", (_svm, VMX_LOG, "PASS vm-masked")),
        ("svm under kvm runs every vm test", (_svm_kvm, VM_KVM_LOG, "")),
        ("tcg ran the #DB loop, which can abort it", (_svm, VM_KVM_LOG, "#DB loop: skipped")),
        ("svm under kvm skipped the #DB loop", (_svm_kvm, VM_LOG, "#DB loop: skipped")),
        ("vmx skipped the #DB loop", (_vmx, [*VMX_LOG, DB_SKIPPED], "#DB loop: skipped")),
        ("svm under kvm skipped its own tests", (_svm_kvm, VMX_LOG, "PASS vm-smp")),
        ("threads on svm under kvm", (_threads_svm_kvm, THREADS_LOG, "")),
        ("vmx runs the vm tests both backends have", (_vmx, VMX_LOG, "")),
        ("vmx still runs vm-rdtscp", (_vmx, _without(VMX_LOG, 3), "PASS vm-rdtscp")),
        ("vmx still contains a guest kernel", (_vmx, _without(VMX_LOG, 4), "PASS vm-contain")),
        ("the owner died on vmx", (_vmx, VMX_LOG[:-1], "owner survived")),
        ("threads on svm", (_threads_svm, THREADS_LOG, "")),
        ("threads on vmx", (_threads_vmx, THREADS_VMX_LOG, "")),
        ("svm's vcpus take turns", (_threads_svm, THREADS_VMX_LOG, "vcpus run at once")),
        ("vmx's vcpus run at once", (_threads_vmx, THREADS_LOG, "vcpus take turns")),
        ("svm waits out two munmaps", (_threads_svm, _without(THREADS_LOG, 15, THREADS_LOG[15].replace(
            "1 of 6, 1 of 3", "2 of 6, 2 of 3")), "ring 3 beside munmap")),
        ("svm waits out shootdowns", (_threads_svm, _without(THREADS_LOG, 15, THREADS_TURNS[15]),
                                      "ring 3 beside munmap")),
    ])
    keys = set(boot_suite.manifest_keys())
    assert set(checks) <= keys, "a check of no test"


# Shards: a suite's tests dealt across N boots by their seconds.
CORE = """\
# name   secs  exit  program
a        10    0     /test/a
b        10    0     /test/b   # a trailing comment
c        10    0     /test/c

d        10    0     /test/d
"""


def _a_check_that_skips_leaves_the_test_passed_and_names_the_skip(capsys):
    """A Skip is no problem: the test stays a PASS, not rerun, and the skip
    and its reason are printed and end the test's log."""
    log = "SUITE s BOOT secs=1.0\nTEST a START\nhi\nTEST a PASS secs=0.1\nSUITE s DONE\n"
    skip = suite_checks.Skip("the speed-up", "one vCPU at a time")
    words = []

    def boot(w):
        words.append(w)
        return boot_suite.BootLog(log, "off")

    capsys.readouterr()
    run = boot_suite.run_suites(boot, ["s"], {}, checks={"s/a": lambda log: [skip]}, boot_checks={})
    assert [(r.key, r.verdict, r.ok) for r in run.results] == [("s/a", "PASS", True)]
    assert len(words) == 1
    assert run.boot.suites[0].tests[0].log == ["hi", "[host] skipped the speed-up: one vCPU at a time"]
    assert "s/a: skipped the speed-up: one vCPU at a time" in capsys.readouterr().out


def _smp_four(work_us: int) -> list[str]:
    """SMP_LOG with the four-vCPU run taking `work_us`, of the one-vCPU
    run's 372000: 186000 is 500 per mille."""
    return _without(SMP_LOG, 18, f"smp: work 4 4 {work_us}")


def _the_speed_up_is_a_figure_on_a_pass_and_takes_no_control():
    """Under the limit the speed-up passes and says what it was, without
    timing the host."""
    load = "host load"
    got = suite_checks.lx_smp(_no_control)(_smp_four(100000))
    assert len(got) == 1 and isinstance(got[0], suite_checks.Figure), got
    assert str(got[0]).startswith("the four-worker speed-up: four workers on four vCPUs took 268 per mille "
                                  "of their time on one, under 500 per mille ("), got
    assert load in str(got[0])


def _over_the_limit_the_speed_up_is_judged_against_the_host(work_us, host, want):
    """Over the limit the host's four busy processes are timed: under twice
    their figure the host was too slow to judge, INCONCLUSIVE; at twice or
    more, a FAIL. At TURNS_LIMIT or over, a FAIL whatever the host, without
    timing it: one vCPU running all four workers measures 1000."""
    got = suite_checks.lx_smp(lambda: host if host else _no_control())(_smp_four(work_us))
    assert len(got) == 1, got
    kind = {suite_checks.Inconclusive: "INCONCLUSIVE", str: "FAIL"}.get(type(got[0]), type(got[0]).__name__)
    assert (kind, *[w for w in want[1:] if w not in str(got[0])]) == (want[0],), got


def _the_control_is_four_busy_processes_against_one(monkeypatch):
    """host_four_cpus is the four processes' time per mille of four times
    one's, as smptest's figure is, the median of its runs."""
    secs = iter([1.0, 1.8, 1.0, 4.0, 1.0, 1.6])
    monkeypatch.setattr(suite_checks, "_busy_secs", lambda n: next(secs))
    assert suite_checks.host_four_cpus() == 450


def _the_smp_speed_up_is_skipped_only_where_lx_ran_the_vcpus_here():
    """VMX: four vCPUs that took turns on lx's own thread (drive here, as
    VcpuStart is not there) cannot beat one, so the four-worker speed-up is
    skipped by name, from lx's drive, never from how slow the run was.
    Every other smp check still applies."""
    slow = _without(SMP_LOG, 18, "smp: work 4 4 372000")
    here = _without(slow, 20, "lx: vm exits 900 net 1g drive here")
    skip = suite_checks.Skip("the four-worker speed-up",
                             "lx drove the four vCPUs one at a time (drive here), so four take as long as one")
    assert _smp_problems(here) == [skip]
    assert _smp_problems(_without(here, 13)) == ["no line 'smp: shootdown ok'", skip]
    # The SVM gate: the same times with the vCPUs at once fail.
    assert "500 per mille" in "; ".join(map(str, _smp_problems(slow)))


def _vcpus_in_turn_on_the_smp_machine_are_a_problem_not_a_skip():
    """The lx suite's machine gives each of the four vCPUs a runner CPU of
    its own, so drive in-turn there means runner placement regressed: a
    problem that names it, whatever the times, never a skip."""
    in_turn = _without(SMP_LOG, 20, "lx: vm exits 900 net 1g drive in-turn")
    assert _smp_problems(in_turn) == [
        "lx drove the four vCPUs in turn: the runners had fewer CPUs than the four vCPUs, "
        "on a machine sized to give each its own"]
    slow = _without(in_turn, 18, "smp: work 4 4 372000")
    assert not any(isinstance(p, suite_checks.Skip) for p in _smp_problems(slow))


@pytest.mark.unit
def test_the_smp_speed_up_against_the_limit_and_the_host(monkeypatch):
    """One row per case; a failure names each row that failed."""
    turns = ("FAIL", "1000 per mille", "as vCPUs that took turns do")
    assert_rows(_over_the_limit_the_speed_up_is_judged_against_the_host, [
        ("GitHub's 616 on a host whose four processes took 450",
         (229152, 450, ("INCONCLUSIVE", "616 per mille", "took 450, 1.37x that, limit 2x", "too slow"))),
        ("616 on a host that gave its four processes four CPUs", (229152, 250, ("FAIL", "took 250, 2.46x"))),
        ("at the limit on a perfect host fails", (186000, 250, ("FAIL", "500 per mille", "2.00x"))),
        ("just under twice the host is inconclusive", (186000, 251, ("INCONCLUSIVE", "1.99x"))),
        ("under the turns limit is judged", (315828, 450, ("INCONCLUSIVE", "849 per mille"))),
        ("the turns limit fails whatever the host", (316200, 0, ("FAIL", "850 per mille", "took turns"))),
        ("four workers on one vCPU fail whatever the host", (372000, 0, turns)),
    ])
    assert_rows(lambda case: case(), [
        ("the speed-up is a figure on a pass and takes no control",
         (_the_speed_up_is_a_figure_on_a_pass_and_takes_no_control,)),
        ("the control is four busy processes against one",
         (lambda: _the_control_is_four_busy_processes_against_one(monkeypatch),)),
    ])


@pytest.mark.unit
def test_a_checks_skips_inconclusive_notes_and_judged_loops(capsys):
    """One row per case; a failure names each row that failed."""
    assert_rows(lambda case: case(), [
        ("a check that skips leaves the test passed and names the skip",
         (lambda: _a_check_that_skips_leaves_the_test_passed_and_names_the_skip(capsys),)),
        ("the smp speed-up is skipped only where lx ran the vCPUs here",
         (_the_smp_speed_up_is_skipped_only_where_lx_ran_the_vcpus_here,)),
        ("vCPUs in turn on the smp machine are a problem, not a skip",
         (_vcpus_in_turn_on_the_smp_machine_are_a_problem_not_a_skip,)),
        ("each disk loop fails only when late with I/O and on time without",
         (_each_disk_loop_fails_only_when_late_with_io_and_on_time_without,)),
        ("a disk loop late with I/O alone is judged against the host's steal",
         (_a_disk_loop_late_with_io_alone_is_judged_against_the_hosts_steal,)),
        ("a gap of lx/threads is judged less the host's steal at it",
         (_a_threads_gap_is_judged_less_the_hosts_steal_at_it,)),
        ("a gap that ends with a call waited for it beside any steal",
         (_a_gap_that_ends_with_a_call_waited_for_it_beside_any_steal,)),
        ("a ready gap the host explains is in the gate's summary",
         (lambda: _a_ready_gap_the_host_explains_is_in_the_gates_summary(capsys),)),
        ("a disk log without its loops' lines is a problem",
         (_a_disk_log_without_its_loops_lines_is_a_problem,)),
        ("the fault loops are judged by their own limit",
         (_the_fault_loops_are_judged_by_their_own_limit,)),
        ("an inconclusive check leaves the test passed and says so",
         (lambda: _an_inconclusive_check_leaves_the_test_passed_and_says_so(capsys),)),
        ("a figure leaves the test passed and says what it was",
         (lambda: _a_figure_leaves_the_test_passed_and_says_what_it_was(capsys),)),
        ("what a driver measured is in the log its check reads",
         (_what_a_driver_measured_is_in_the_log_its_check_reads,)),
    ])


def _disk_log(fsync_calling: tuple[int, int], read_calling: tuple[int, int] = (3, 2),
              fsync_computing: tuple[int, int] = (4, 2)) -> list[str]:
    """l4test disk's lines: each loop late `(with I/O, without)` percent."""
    def late(kind, loop, pair):
        return f"l4: beside {kind} {loop} late {pair[0]}% with I/O, {pair[1]}% without, limit 25%"
    return ["l4: disk step fill at 0 ms",
            "l4: beside fsync ops 24 beside the loop, 26 with it asleep, limit 33%",
            late("fsync", "computing", fsync_computing), late("fsync", "calling", fsync_calling),
            "l4: beside read ops 30 beside the loop, 31 with it asleep, limit 33%",
            late("read", "computing", (2, 1)), late("read", "calling", read_calling),
            "l4: disk whole", "l4: disk ok"]


def _each_disk_loop_fails_only_when_late_with_io_and_on_time_without():
    """Each loop beside a disk call, computing and calling, is judged against
    its own control, the same loop with the io thread idle: late with I/O and
    on time without is the disk call's doing, a FAIL; late both ways is the
    host's, not judged, so INCONCLUSIVE with both numbers, never a pass and
    never a failure. On time with I/O passes whatever the control did."""
    def judged(fsync, read, want, computing=(4, 2)):
        got = suite_checks.CHECKS["lx/disk4"](_disk_log(fsync, read, computing))
        assert [str(f) for f in got] == want, got

    late_alone = "the calling loop beside fsync was late 40% of its time with I/O and 10% without, over 25%"
    unjudged = ("INCONCLUSIVE the calling loop beside fsync: late 40% with I/O and 30% without, "
                "over 25% both ways, so the host was too slow to judge it")
    assert_rows(judged, [
        ("on time both ways", ((3, 2), (3, 2), [])),
        ("at the limit is on time", ((25, 25), (3, 2), [])),
        ("on time with I/O, late without", ((10, 40), (3, 2), [])),
        ("late with I/O alone fails", ((40, 10), (3, 2), [late_alone])),
        ("late with I/O, control at the limit, fails", ((26, 25), (3, 2), [
            "the calling loop beside fsync was late 26% of its time with I/O and 25% without, over 25%"])),
        ("late both ways is inconclusive", ((40, 30), (3, 2), [unjudged])),
        ("each kind judged apart", ((40, 30), (50, 5), [
            unjudged, "the calling loop beside read was late 50% of its time with I/O and 5% without, over 25%"])),
        ("the computing loop late with I/O alone fails", ((3, 2), (3, 2), [
            "the computing loop beside fsync was late 38% of its time with I/O and 4% without, over 25%"],
            (38, 4))),
        ("the computing loop late both ways is inconclusive", ((3, 2), (3, 2), [
            "INCONCLUSIVE the computing loop beside fsync: late 38% with I/O and 30% without, "
            "over 25% both ways, so the host was too slow to judge it"], (38, 30))),
    ])
    assert isinstance(suite_checks.CHECKS["lx/disk1"](_disk_log((40, 30)))[0], suite_checks.Inconclusive)


def _a_disk_loop_late_with_io_alone_is_judged_against_the_hosts_steal():
    """The control misses a host that shares a vCPU thread's CPU in short
    turns, which each disk call's trips out of the guest do not: late with
    I/O alone beside the host's steal of a busy vCPU thread, at STEAL_MAX
    or over, is INCONCLUSIVE with both numbers; under it, a FAIL that names
    the steal. A kind's steal excuses no other kind, and a log without the
    host's line is judged as the guest's alone."""
    limit = suite_checks.STEAL_MAX

    def judged(steals, want):
        measured = [f"[host] {vcpu_steal.steal_line(kind, {'CPU 0/TCG': s, 'CPU 1/TCG': 1}, 10.5)}"
                    for kind, s in steals]
        got = suite_checks.CHECKS["lx/disk1"]([*_disk_log((40, 10), (50, 5)), *measured])
        assert [str(f) for f in got] == want, got

    fsync_fail = "the calling loop beside fsync was late 40% of its time with I/O and 10% without, over 25%"
    read_fail = "the calling loop beside read was late 50% of its time with I/O and 5% without, over 25%"

    def unjudged(kind, with_io, without, steal):
        return (f"INCONCLUSIVE the calling loop beside {kind}: late {with_io}% with I/O and {without}% "
                f"without, over 25%, beside {steal}% steal of a busy vCPU thread, at least {limit}%, "
                "so the host was too slow to judge it")

    assert_rows(judged, [
        ("no steal measured is judged", ((), [fsync_fail, read_fail])),
        ("steal under the limit fails and says so", ((("fsync", limit - 1), ("read", 2)), [
            f"{fsync_fail}, beside {limit - 1}% steal of a busy vCPU thread",
            f"{read_fail}, beside 2% steal of a busy vCPU thread"])),
        ("steal at the limit is inconclusive", ((("fsync", limit), ("read", 2)), [
            unjudged("fsync", 40, 10, limit), f"{read_fail}, beside 2% steal of a busy vCPU thread"])),
        ("one kind's steal excuses no other", ((("fsync", 60),), [unjudged("fsync", 40, 10, 60), read_fail])),
    ])


def _a_threads_gap_is_judged_less_the_hosts_steal_at_it():
    """A reader left ready behind a long call, or taken into lxk once it is
    alone, fails whatever the host took: only the steal measured at the gap
    comes off it, and what is left is held to the guest's own limit. Left
    under it, the gap is INCONCLUSIVE with both numbers, never a pass; with
    nothing measured the whole gap is judged, and one row's steal excuses no
    other. The lock-wait row is a measured one: 24.3 ms of a 28.6 ms gap
    spent waiting for lxk's kernel lock, beside 8.5 ms of steal."""
    def judged(row, gap_us, steal, want):
        log = [re.sub(rf"(l4: {row} gap )\d+", rf"\g<1>{gap_us}", line) for line in THREADS_LOG]
        if steal is not None:
            log.append(f"[host] {vcpu_steal.gap_line(steal[0], steal[1], 'CPU 3/TCG', 52)}")
        got = suite_checks.lx_threads(log, "svm")
        assert [str(f) for f in got] == want, got

    rows = []
    for row, what, other in (
            ("ready beside a long call", "the thread ready beside a long call", "alone after the sibling left"),
            ("alone after the sibling left", "the thread alone after its sibling left", "ready beside a long call")):
        rows += [(f"{row}: {case}", (row, *of)) for case, of in [
            ("under the limit passes", (19999, None, [])),
            ("under the limit passes beside steal", (19999, (row, 15000), [])),
            ("nothing measured is judged whole", (20000, None, [
                f"{what} waited 20000 us, limit 20000 us"])),
            ("the other row's steal excuses nothing", (20000, (other, 15000), [
                f"{what} waited 20000 us, limit 20000 us"])),
            ("a real lock wait fails beside steal", (28608, (row, 8500), [
                f"{what} waited 28608 us, 20108 us of it not the host's steal, limit 20000 us"])),
            ("the limit itself is left, so it fails", (30000, (row, 10000), [
                f"{what} waited 30000 us, 20000 us of it not the host's steal, limit 20000 us"])),
            ("steal that explains it is inconclusive", (34037, (row, 31800), [
                f"INCONCLUSIVE {what}: waited 34037 us, over 20000 us, but the host kept a vCPU thread "
                "waiting 31800 us then, so the host was too slow to judge it"])),
            ("more steal than gap is inconclusive", (20609, (row, 21300), [
                f"INCONCLUSIVE {what}: waited 20609 us, over 20000 us, but the host kept a vCPU thread "
                "waiting 21300 us then, so the host was too slow to judge it"])),
        ]]
    assert_rows(judged, rows)


def _a_gap_that_ends_with_a_call_waited_for_it_beside_any_steal():
    """Measured with lxk made to wait for its kernel lock on the reader's
    slice tick, beside 4 busy loops: a 29.8 ms gap in a window where a vCPU
    thread waited 24.8 ms. Less that it is under the limit, but it ended as
    the holder's call did."""
    def judged(gap_us, from_end_us, want):
        log = [re.sub(r"left gap \d+ us (to clock \d+ us), \d+ us", rf"left gap {gap_us} us \1, {from_end_us} us", line)
               for line in THREADS_LOG]
        log.append(f"[host] {vcpu_steal.gap_line('alone after the sibling left', 24822, 'CPU 2/TCG', 55)}")
        assert [str(f) for f in suite_checks.lx_threads(log, "svm")] == want

    what = "the thread alone after its sibling left"
    assert_rows(judged, [
        ("at a call's end", (29802, 40, [
            f"{what} waited 29802 us, until 40 us from the end of a call that holds the kernel lock, limit 20000 us"])),
        ("away from one", (29802, 1000, [
            f"INCONCLUSIVE {what}: waited 29802 us, over 20000 us, but the host kept a vCPU thread "
            "waiting 24822 us then, so the host was too slow to judge it"])),
        ("under the limit at a call's end", (19999, 40, [])),
    ])


def _a_ready_gap_the_host_explains_is_in_the_gates_summary(capsys):
    """Through the suite's run as the gate starts it: the test stays a PASS,
    and the line it prints is one ci_local.py lists as INCONCLUSIVE."""
    log = [line.replace("gap 14658 us to", "gap 34037 us to") for line in THREADS_LOG]
    text = "\n".join(["SUITE lx BOOT secs=1.0", "TEST threads START", *log, "TEST threads PASS secs=9.0",
                      "SUITE lx DONE", ""])
    measured = {"lx/threads": [vcpu_steal.gap_line("ready beside a long call", 31800, "CPU 3/TCG", 52)]}
    capsys.readouterr()
    run = boot_suite.run_suites(lambda w: boot_suite.BootLog(text, "off", measured=measured), ["lx"], {},
                                checks={"lx/threads": _threads_svm}, boot_checks={})
    assert [(r.key, r.verdict, r.ok) for r in run.results] == [("lx/threads", "PASS", True)]
    assert ci_local.inconclusive_lines(capsys.readouterr().out) == [
        "lx/threads: INCONCLUSIVE the thread ready beside a long call: waited 34037 us, over 20000 us, but the "
        "host kept a vCPU thread waiting 31800 us then, so the host was too slow to judge it"]


def _a_disk_log_without_its_loops_lines_is_a_problem():
    """A guest that printed no control, or lost a line, is never judged on
    time: each kind's ops, computing and calling lines are required, in order."""
    def missing(lost, want):
        log = [line for line in _disk_log((3, 2)) if lost not in line]
        assert suite_checks.CHECKS["lx/disk4"](log) == [want]

    assert_rows(missing, [
        ("calling", ("read calling", "no line 'l4: beside read calling late .*' after the marks before it")),
        ("computing", ("fsync computing",
                       "no line 'l4: beside fsync computing late .*' after the marks before it")),
        ("ops", ("read ops", "no line 'l4: beside read ops .*' after the marks before it")),
    ])


def _the_fault_loops_are_judged_by_their_own_limit():
    """l4test bigfaults prints the percent it allows, twice disk's: a loop
    over it beside the faults and on time without them is a problem, and so is
    a run that never faulted together, or never had an access refused."""
    def log(calling, *end):
        return ["l4: faults refused, 41200 us from the disk, 310 us in memory",
                "l4: beside fault ops 36 beside the loop, 40 with it asleep, limit 33%",
                "l4: beside fault computing late 4% with I/O, 0% without, limit 50%",
                f"l4: beside fault calling late {calling}% with I/O, 4% without, limit 50%", *end]

    def judged(lines, want):
        assert [str(f) for f in suite_checks.CHECKS["lx/faults1"](lines)] == want

    end = ("l4: faults together, 292 signals", "l4: faults beside uncached ok", "l4: faults whole", "l4: faults ok")
    assert_rows(judged, [
        ("under the limit", (log(37, *end), [])),
        ("a fault that holds the vCPU", (log(91, *end), [
            "the calling loop beside fault was late 91% of its time with I/O and 4% without, over 50%"])),
        ("no signal came", (log(3, "l4: faults together, 0 signals", *end[1:]), [
            r"no line 'l4: faults together, [1-9]\\d* signals' after the marks before it"])),
        ("nothing was refused", (log(3, *end)[1:], [
            r"no line 'l4: faults refused, \\d+ us from the disk, \\d+ us in memory'"])),
    ])


def _an_inconclusive_check_leaves_the_test_passed_and_says_so(capsys):
    """An Inconclusive note is no problem, as a Skip is not: the test stays
    a PASS, not rerun, and the note, by name, is printed for the gate's
    summary and ends the test's log."""
    log = "SUITE s BOOT secs=1.0\nTEST a START\nhi\nTEST a PASS secs=0.1\nSUITE s DONE\n"
    note = suite_checks.Inconclusive("the loop", "late 40% with I/O and 30% without")
    capsys.readouterr()
    run = boot_suite.run_suites(lambda w: boot_suite.BootLog(log, "off"), ["s"], {},
                                checks={"s/a": lambda log: [note]}, boot_checks={})
    assert [(r.key, r.verdict, r.ok) for r in run.results] == [("s/a", "PASS", True)]
    assert run.boot.suites[0].tests[0].log == [
        "hi", "[host] INCONCLUSIVE the loop: late 40% with I/O and 30% without"]
    assert "s/a: INCONCLUSIVE the loop: late 40% with I/O and 30% without" in capsys.readouterr().out


def _a_figure_leaves_the_test_passed_and_says_what_it_was(capsys):
    """A Figure, what a passing check measured, fails nothing: the test
    stays a PASS and the figure is printed and ends the test's log."""
    log = "SUITE s BOOT secs=1.0\nTEST a START\nhi\nTEST a PASS secs=0.1\nSUITE s DONE\n"
    figure = suite_checks.Figure("the speed-up", "268 per mille")
    capsys.readouterr()
    run = boot_suite.run_suites(lambda w: boot_suite.BootLog(log, "off"), ["s"], {},
                                checks={"s/a": lambda log: [figure]}, boot_checks={})
    assert [(r.key, r.verdict, r.ok) for r in run.results] == [("s/a", "PASS", True)]
    assert run.boot.suites[0].tests[0].log == ["hi", "[host] the speed-up: 268 per mille"]
    assert "s/a: the speed-up: 268 per mille" in capsys.readouterr().out


def _what_a_driver_measured_is_in_the_log_its_check_reads():
    """A driver's measurements join its test's log, after the guest's lines
    and before the check reads it, so a check judges by them; they fail
    nothing on their own."""
    log = "SUITE s BOOT secs=1.0\nTEST a START\nhi\nTEST a PASS secs=0.1\nSUITE s DONE\n"
    read = []
    run = boot_suite.run_suites(
        lambda w: boot_suite.BootLog(log, "off", measured={"s/a": ["beside x steal 3%"]}), ["s"], {},
        checks={"s/a": lambda log: read.append(list(log)) or []}, boot_checks={})
    assert [(r.key, r.verdict, r.ok) for r in run.results] == [("s/a", "PASS", True)]
    assert read == [["hi", "[host] beside x steal 3%"]]
    assert run.boot.suites[0].tests[0].log == ["hi", "[host] beside x steal 3%"]


@pytest.mark.unit
def test_partition_deals_longest_first_onto_the_least_loaded():
    """LPT: longest first onto the bin with the least cost so far; an
    unknown item costs the table's longest; equal costs still spread; each
    bin keeps the declared order."""
    def deal(items, n, costs, want):
        got = boot_suite.boot_costs.partition(items, n, costs, lambda x: x)
        assert got == want, got

    assert_rows(deal, [
        ("lpt", (["a", "b", "c", "d"], 2, {"a": 1, "b": 5, "c": 4, "d": 3},
                 [["a", "b"], ["c", "d"]])),
        ("unknown is the longest", (["a", "new", "b"], 2, {"a": 1, "b": 3},
                                    [["a", "new"], ["b"]])),
        ("no costs still spread", (["a", "b", "c"], 2, {}, [["a", "c"], ["b"]])),
        ("more bins than items", (["a"], 3, {"a": 1}, [["a"], [], []])),
        ("one bin is all", (["b", "a"], 1, {"a": 9}, [["b", "a"]])),
    ])


@pytest.mark.unit
def test_plan_shard_deals_each_test_and_a_suite_with_no_manifest_whole():
    costs = {"core/a": 4.0, "core/b": 3.0, "core/c": 2.0, "core/d": 1.0, "tier1": 6.0}
    shards = [boot_suite.plan_shard(["tier1", "core"], {"core": CORE}, k, 2, costs)
              for k in (1, 2)]
    assert [(s.suites, s.tests, s.secs) for s in shards] == [
        (["tier1", "core"], {"tier1": None, "core": ["c"]}, 8.0),
        (["core"], {"core": ["a", "b", "d"]}, 8.0)]
    assert set().union(*(s.keys() for s in shards)) == {f"core/{t}" for t in "abcd"}
    whole = boot_suite.plan_shard(["core"], {"core": CORE}, 1, 1, {})
    assert whole.tests == {"core": ["a", "b", "c", "d"]}


@pytest.mark.unit
def test_boot_limit_grows_with_the_costs_of_the_tests_a_boot_runs():
    """A boot's limit by its tests' costs: half again their seconds and a
    minute for the boot, whole seconds rounded up. Suite lx on VMX took
    ~215 s of tests against 254.7 by the table, so a limit at the table's
    sum would be cut short by any host slower than the one it measured."""
    def limit(secs, want):
        assert boot_suite.boot_limit_secs(secs) == want

    assert_rows(limit, [
        ("no tests", (0.0, 60)),
        ("a cheap suite", (0.5, 61)),
        ("suite lx today", (254.7, 443)),
        ("with faults1 and faults4", (382.7, 635)),
    ])


@pytest.mark.unit
def test_manifest_names_shards_and_cut_manifests():
    assert boot_suite.manifest_test_names(CORE) == ["a", "b", "c", "d"]
    cut = boot_suite.keep_tests(CORE, {"b", "d"})
    assert boot_suite.manifest_test_names(cut) == ["b", "d"]
    assert cut.startswith("# name   secs")

    def shard(text, want):
        if want is None:
            with pytest.raises(ValueError):
                boot_suite.parse_shard(text)
        else:
            assert boot_suite.parse_shard(text) == want

    assert_rows(shard, [("1/1", ("1/1", (1, 1))), ("2/3", ("2/3", (2, 3))),
                        ("zero", ("0/2", None)), ("past", ("3/2", None)),
                        ("no slash", ("2", None)), ("words", ("a/b", None))])


@pytest.mark.unit
def test_plan_writes_the_shards_manifests_and_its_expected_failures(tmp_path, capsys):
    """`plan` prints the suites shard K boots, then the --expect-fail and
    the --expect-crash tests among them, then the seconds a boot of its tests
    needs by their costs; every manifest goes out, the dealt ones cut; a shard
    dealt nothing prints an empty suite list."""
    src = tmp_path / "suites"
    src.mkdir()
    (src / "core.suite").write_text(CORE)
    (src / "smoke.suite").write_text("pass 10 0 /test/hello\nfail 10 0 /test/exitcode\n")
    (src / "other.suite").write_text("x 10 0 /test/x\n")
    costs = tmp_path / "costs.toml"
    costs.write_text('[boots]\n[tests]\n"core/a" = 10.0\n"smoke/fail" = 4.0\n'
                     '"smoke/pass" = 1.0\n"core/b" = 1.0\n"core/c" = 1.0\n"core/d" = 1.0\n')

    def plan(k, n):
        out = tmp_path / f"out-{k}-{n}"
        assert boot_suite.main(["plan", "--suites", "smoke,core", "--shard", f"{k}/{n}",
                                "--expect-fail", "smoke/fail", "--expect-crash", "core/a",
                                "--out", str(out),
                                "--manifests", str(src), "--costs", str(costs)]) == 0
        return capsys.readouterr().out.splitlines(), out

    lines, out = plan(1, 2)
    assert lines == ["core", "", "core/a", "75"]
    assert boot_suite.manifest_test_names((out / "core.suite").read_text()) == ["a"]
    assert (out / "smoke.suite").read_text() == (src / "smoke.suite").read_text()
    assert (out / "other.suite").read_text() == "x 10 0 /test/x\n"
    lines, out = plan(2, 2)
    assert lines == ["smoke,core", "smoke/fail", "", "72"]
    assert boot_suite.manifest_test_names((out / "core.suite").read_text()) == ["b", "c", "d"]
    assert plan(1, 1)[0] == ["smoke,core", "smoke/fail", "core/a", "87"]
    assert plan(9, 9)[0] == ["", "", "", "60"]


# --- reboot and resume after a kill; a failure reruns alone ---------------
#
# A fake guest stands in for QEMU: it runs `suite=` with init's `skip=` and
# `only=` words over a table of tests, each of which passes, fails, panics
# the kernel, or fails only when another test ran before it in the boot
# (state one test leaves behind for the next).

FAKE_SUITES = {
    "crash": [("one", "PASS"), ("panic", "PANIC"), ("three", "PASS"), ("four", "FAIL")],
    "leak": [("first", "PASS"), ("victim", "FAIL_AFTER_OTHERS")],
}


class FakeGuest:
    """Boots the FAKE_SUITES tests the way init would and records each boot's
    init words."""

    def __init__(self, suites=FAKE_SUITES):
        self.suites = suites
        self.words: list[str] = []

    def __call__(self, words: str) -> boot_suite.BootLog:
        self.words.append(words)
        args = dict(w.split("=", 1) for w in words.split())
        skip = int(args.get("skip", "0"))
        only = args.get("only")
        out = []
        index = 0
        for suite in args["suite"].split(","):
            out.append(f"SUITE {suite} BOOT secs=1.000")
            ran = 0
            for name, how in self.suites[suite]:
                index += 1
                if index <= skip or (only is not None and only != name):
                    continue
                out.append(f"TEST {name} START")
                if how == "PANIC":
                    out += ["[panic-test] raising #UD in the kernel", "*** KERNEL PANIC ***"]
                    return boot_suite.BootLog("\n".join(out) + "\n", "panic")
                verdict = how
                if how == "FAIL_AFTER_OTHERS":
                    verdict = "FAIL" if ran else "PASS"
                out.append(f"TEST {name} {verdict} secs=0.010")
                ran += 1
            out.append(f"SUITE {suite} DONE")
        return boot_suite.BootLog("\n".join(out) + "\n", "off")


@pytest.mark.unit
def test_a_panic_in_test_2_of_4_is_a_crash_and_the_suite_resumes_at_test_3():
    guest = FakeGuest()
    run = boot_suite.run_suites(guest, ["crash"], {"crash/four": "FAIL"})
    assert guest.words == ["mode=test suite=crash", "mode=test suite=crash skip=2",
                           "mode=test suite=crash only=panic"]
    assert [(r.key, r.verdict, r.ok) for r in run.results] == [
        ("crash/one", "PASS", True),
        ("crash/panic", "CRASH, alone CRASH", False),
        ("crash/three", "PASS", True),
        ("crash/four", "FAIL", True)]
    (panic,) = [t for t in run.boot.suites[0].tests if t.name == "panic"]
    assert panic.log[-1] == "*** KERNEL PANIC ***", "the crash keeps its log"


@pytest.mark.unit
def test_an_expected_crash_passes_and_is_not_rerun():
    guest = FakeGuest()
    run = boot_suite.run_suites(guest, ["crash"], {"crash/panic": "CRASH", "crash/four": "FAIL"})
    assert all(r.ok for r in run.results)
    assert len(guest.words) == 2, "the first boot and its resume: no rerun"


@pytest.mark.unit
def test_a_failure_reruns_alone_and_a_pass_alone_is_isolation():
    guest = FakeGuest()
    run = boot_suite.run_suites(guest, ["leak"], {})
    assert guest.words == ["mode=test suite=leak", "mode=test suite=leak only=victim"]
    assert [(r.key, r.verdict, r.ok) for r in run.results] == [
        ("leak/first", "PASS", True),
        ("leak/victim", "ISOLATION: FAIL in the suite, PASS alone", False)]
    assert run.alone["leak/victim"].verdict == "PASS"


@pytest.mark.unit
def test_report_prints_a_bad_tests_lines_from_the_suite_and_no_others(capsys):
    """The rerun's log is not the failure's, and the logs' directory may be
    gone by the time the gate log is read."""
    last = boot_suite.EXCERPT_LINES
    in_suite = [f"line {i}" for i in range(last + 2)]
    tests = [boot_suite.TestRun("good", "PASS", 0.1, ["good's line"]),
             boot_suite.TestRun("victim", "FAIL", 0.1, in_suite),
             boot_suite.TestRun("meant", "FAIL", 0.1, ["meant's line"])]
    boot = boot_suite.Boot([boot_suite.SuiteRun("s", 1.0, tests, done=True)])
    rows = [boot_suite.Result("s/good", "PASS", 0.1, True),
            boot_suite.Result("s/victim", "ISOLATION: FAIL in the suite, PASS alone", 0.1, False),
            boot_suite.Result("s/meant", "FAIL", 0.1, True)]
    alone = {"s/victim": boot_suite.TestRun("victim", "PASS", 0.1, ["alone's line"])}
    assert boot_suite.report(boot, rows, None, alone) == 1
    printed = capsys.readouterr().out.splitlines()
    assert [line for line in printed if "line" in line] == [
        f"----- s/victim in the suite: the last {last} of {last + 2} lines -----",
        *(f"  | {line}" for line in in_suite[2:])]


@pytest.mark.unit
def test_a_failure_that_fails_alone_too_reports_both():
    guest = FakeGuest()
    run = boot_suite.run_suites(guest, ["crash"], {"crash/panic": "CRASH"})
    (four,) = [r for r in run.results if r.key == "crash/four"]
    assert (four.verdict, four.ok) == ("FAIL, alone FAIL", False)
    assert guest.words[-1] == "mode=test suite=crash only=four"


@pytest.mark.unit
def test_resume_counts_tests_across_the_suites_of_the_boot():
    guest = FakeGuest()
    boot_suite.run_suites(guest, ["leak", "crash"],
                          {"crash/panic": "CRASH", "crash/four": "FAIL", "leak/victim": "FAIL"})
    assert guest.words[:2] == ["mode=test suite=leak,crash",
                               "mode=test suite=leak,crash skip=4"]


@pytest.mark.unit
def test_a_boot_that_dies_outside_any_test_is_a_crash_of_the_boot_and_not_retried():
    def dead(words):
        return boot_suite.BootLog("SUITE crash BOOT secs=1.000\n*** KERNEL PANIC ***\n", "panic")
    run = boot_suite.run_suites(dead, ["crash"], {})
    assert [(r.key, r.verdict, r.ok) for r in run.results] == [
        ("crash", "NOT DONE", False), ("boot.1", "CRASH (panic)", False)]


@pytest.mark.unit
def test_a_panic_between_tests_is_a_crash_of_that_boot_and_the_suite_still_resumes():
    calls = []

    def between(words):
        calls.append(words)
        if len(calls) == 1:
            return boot_suite.BootLog("SUITE s BOOT secs=1.000\nTEST a START\n"
                                      "TEST a PASS secs=0.010\n*** KERNEL PANIC ***\n", "panic")
        return boot_suite.BootLog("SUITE s BOOT secs=1.000\nTEST b START\n"
                                  "TEST b PASS secs=0.010\nSUITE s DONE\n", "off")
    run = boot_suite.run_suites(between, ["s"], {})
    assert calls == ["mode=test suite=s", "mode=test suite=s skip=1"]
    assert [(r.key, r.verdict, r.ok) for r in run.results] == [
        ("s/a", "PASS", True), ("s/b", "PASS", True), ("boot.1", "CRASH (panic)", False)]


@pytest.mark.integration
def test_watch_serial_ends_on_power_off_panic_silence_and_timeout(tmp_path):
    def guest(script):
        prog = tmp_path / f"guest{len(list(tmp_path.iterdir()))}.py"
        prog.write_text(
            "import sys, time\n"
            "log = open(sys.argv[-1].removeprefix('file:'), 'w', buffering=1)\n"
            + script)
        return [sys.executable, str(prog)]

    off = boot_suite.watch_serial(guest("log.write('TEST a START\\n')\n"),
                                  tmp_path / "off.log", idle_secs=5, timeout_secs=20)
    assert (off.end, off.text) == ("off", "TEST a START\n")

    panic = boot_suite.watch_serial(
        guest("log.write('*** KERNEL PANIC ***\\nrip=0\\n')\ntime.sleep(60)\n"),
        tmp_path / "panic.log", idle_secs=30, timeout_secs=60, panic_grace_secs=0.5)
    assert panic.end == "panic"
    assert panic.text.endswith("rip=0\n"), "the dump after the banner is kept"

    silent = boot_suite.watch_serial(guest("log.write('hung\\n')\ntime.sleep(60)\n"),
                                     tmp_path / "silent.log", idle_secs=1, timeout_secs=60)
    assert silent.end == "silent"

    # A test's driver is told the QEMU that runs it, and what it measured
    # comes back with the boot's log.
    drivers = suite_drivers.Drivers(
        {"s/a": suite_drivers.Driver(lambda stage: [suite_drivers.Measured(f"qemu {stage.qemu}")])},
        tmp_path, tmp_path / "driven.log")
    driven = boot_suite.watch_serial(
        guest("import os\nlog.write(f'SUITE s BOOT secs=1\\nTEST a START\\n{os.getpid()}\\n')\ntime.sleep(0.5)\n"
              "log.write('TEST a PASS secs=1\\nSUITE s DONE\\n')\n"),
        tmp_path / "driven.log", idle_secs=5, timeout_secs=20, drivers=drivers)
    assert driven.measured == {"s/a": [f"qemu {driven.text.splitlines()[2]}"]}

    # A boot ended for silence or its timeout names the test that was running
    # and prints the serial log's last lines, the evidence a gate's job log
    # keeps once the boot's files are gone; one that powered off says no more.
    text = "SUITE lx BOOT secs=1.000\nTEST disk1 START\nTEST disk1 FAIL secs=9.000\nTEST disk4 START\n" + "".join(
        f"l4: line {i}\n" for i in range(50))
    assert boot_suite.ended(1, boot_suite.BootLog(text, "silent")) == [
        "--- boot 1 ended: silent", f"--- running lx/disk4; the last {boot_suite.LAST_WORDS} serial lines:",
        *[f"  | l4: line {i}" for i in range(50 - boot_suite.LAST_WORDS, 50)]]
    assert boot_suite.ended(2, boot_suite.BootLog("SUITE lx BOOT secs=1.000\nTEST a START\nTEST a PASS secs=1.000\n",
                                                  "timeout"))[1] == "--- running no test; the last 3 serial lines:"
    assert boot_suite.ended(3, boot_suite.BootLog(text, "off")) == ["--- boot 3 ended: off"]

    # Stopped by SIGTERM (the gate's step cap) mid-boot: the same report, then exit 143.
    serial, booting = tmp_path / "stopped.log", tmp_path / "booting"
    serial.write_text("SUITE lx BOOT secs=1.000\nTEST disk4 START\nl4: disk step fill at 7 ms\n")
    script = (f"import sys, time; sys.path.insert(0, {str(Path(boot_suite.__file__).parent)!r})\n"
              "import boot_suite\n"
              "def boot():\n"
              f"    open({str(booting)!r}, 'w').close()\n"
              # Short sleeps, as watch_serial polls: a signal that lands just
              # before a sleep starts is not handled until that sleep ends.
              "    for _ in range(600):\n"
              "        time.sleep(0.05)\n"
              f"boot_suite.until_stopped(4, boot_suite.Path({str(serial)!r}), boot)\n")
    child = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)
    # A loaded host takes seconds to start python: stop the boot once it runs
    deadline = time.monotonic() + 60
    while not booting.exists() and child.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    child.terminate()
    out, _ = child.communicate(timeout=20)
    assert child.returncode == 143, out
    assert out.splitlines() == ["--- boot 4 stopped: SIGTERM", "--- running lx/disk4; the last 3 serial lines:",
                                "  | SUITE lx BOOT secs=1.000", "  | TEST disk4 START",
                                "  | l4: disk step fill at 7 ms"], out

    chatty = boot_suite.watch_serial(
        guest("while True:\n    log.write('.\\n')\n    time.sleep(0.1)\n"),
        tmp_path / "chatty.log", idle_secs=5, timeout_secs=1)
    assert chatty.end == "timeout"


@pytest.mark.unit
def test_each_shard_resumes_past_its_own_crash_and_reruns_its_own_failures():
    """A shard boots its cut manifests, so init's `skip=` and `only=` count
    and name the shard's tests alone: the panic resumes inside its shard,
    and the failure reruns alone inside its own."""
    manifests = {name: "".join(f"{t} 10 0 /test/{t}\n" for t, _ in tests)
                 for name, tests in FAKE_SUITES.items()}
    costs = {"crash/one": 0.1, "crash/panic": 9.0, "crash/three": 0.1, "crash/four": 0.5}
    expect = {"crash/panic": "CRASH"}
    words = []
    seen = set()
    for k in (1, 2):
        shard = boot_suite.plan_shard(["crash"], manifests, k, 2, costs)
        mine = {s: [(t, how) for t, how in FAKE_SUITES[s] if t in shard.tests[s]]
                for s in shard.suites}
        guest = FakeGuest(mine)
        mine_expect = {key: v for key, v in expect.items() if boot_suite.in_shard(shard, key)}
        run = boot_suite.run_suites(guest, shard.suites, mine_expect)
        words.append(guest.words)
        seen |= {r.key for r in run.results}
        if k == 1:
            assert shard.tests == {"crash": ["panic"]}, "the reboot's cost earns it a shard"
            assert [(r.key, r.verdict, r.ok) for r in run.results] == [
                ("crash/panic", "CRASH", True)]
        else:
            assert [(r.key, r.verdict, r.ok) for r in run.results] == [
                ("crash/one", "PASS", True), ("crash/three", "PASS", True),
                ("crash/four", "FAIL, alone FAIL", False)]
    assert words == [["mode=test suite=crash", "mode=test suite=crash skip=1"],
                     ["mode=test suite=crash", "mode=test suite=crash only=four"]]
    assert seen == {f"crash/{t}" for t, _ in FAKE_SUITES["crash"]}, "every test, once"


# --------------------------------------------------------------------------
# session_suite.py: the same results from tests the host types, here at a
# stub guest that prints what each test tells it to.
# --------------------------------------------------------------------------


class StubGuest(session_suite.Guest):
    """A guest at a prompt; `dead` once a test has killed it."""

    def __init__(self, log_path):
        self.con = types.SimpleNamespace(seen=b"rzsh> ")
        self.failed, self.dead, self.timeout, self.log_path = 0, False, 1.0, log_path
        self.services_on_console = False
        if log_path is not None:
            log_path.write_bytes(b"")

    def settle(self):
        pass

    def close(self):
        pass

    def typed(self, command, wait=None):
        if self.dead:
            raise session_suite.NoPrompt(command)
        self.con.seen += f"{command}\n".encode()
        return b"rzsh> "

    def prompt_again(self):
        return not self.dead


def _passes(guest, _host):
    guest.verdict(True, "it works")


def _fails(guest, _host):
    guest.verdict(False, "it works")


def _panics(guest, _host):
    guest.con.seen += b"KERNEL PANIC: stub\n"
    guest.dead = True
    guest.typed("anything")


def _fills_a_mailbox(guest, _host):
    guest.con.seen += b"[mbox] full: cpu 0\n"


class LoggedGuest(StubGuest):
    """A guest whose services write to their logs: `logs` has each one's
    lines at every reading, the last for good."""

    def __init__(self, console: bytes, **logs):
        super().__init__(None)
        self.con.seen, self.logs, self.waited = console, logs, []
        self.con.drain = lambda _secs: b""

    def wait_for(self, line, what):
        self.waited.append(line)

    def service_log(self, name):
        readings = self.logs.get(name, [[]])
        return readings.pop(0) if len(readings) > 1 else readings[0]


LEASE_AT = "+3.120 [netd] configured 10.0.2.15"
SERVING_AT = "+3.400 [resolvd] serving"


@pytest.mark.unit
def test_a_session_suite_reads_its_services_logs(capsys):
    """The suites' services are not on the console a test types at: whether
    the network is up, and what netd said, is read from their logs. The
    kernel's netd, which svcd's takes over from, has the console alone."""
    def comes_up(console, netd, resolvd, sshd):
        guest = LoggedGuest(console, netd=netd, resolvd=resolvd)
        session_suite.network_up(guest, sshd)
        assert guest.waited == ([b"sshd: listening on port 22"] if sshd else [])

    def never_up(netd, resolvd):
        with pytest.raises(session_suite.NoPrompt):
            session_suite.network_up(LoggedGuest(b"", netd=netd, resolvd=resolvd), False)

    def stayed(console, netd, svcd, failed):
        guest = LoggedGuest(console, netd=[netd], svcd=[svcd])
        session_suite._netd_stayed(guest)
        assert guest.failed == failed, capsys.readouterr().out

    page, start = "+1.000 [netd] control page from svcd", "+0.900 [svcd] started netd pid 9 job 3"
    assert_rows(comes_up, [
        ("lease-in-the-log", (b"", [[LEASE_AT]], [[SERVING_AT]], False)),
        ("lease-later", (b"", [[], [LEASE_AT]], [[], [], [SERVING_AT]], False)),
        ("the-kernels-netd", (b"[netd] configured 10.0.2.15\n", [[]], [[SERVING_AT]], False)),
        ("sshd-too", (b"", [[LEASE_AT]], [[SERVING_AT]], True)),
    ])
    assert_rows(never_up, [("no-lease", ([[]], [[SERVING_AT]])), ("no-resolvd", ([[LEASE_AT]], [[]]))])
    assert_rows(stayed, [
        ("svcds-one", (b"", [page], [start], 0)),
        ("restarted", (b"", [page, page], [start, start], 0)),
        ("log-shown-twice", (f"{page}\n{page}\n".encode(), [page], [start], 0)),
        ("another-netd", (b"[netd] control page from svcd\n", [page], [start], 1)),
        ("told-to-exit", (b"[net] netd pid 4 died (status 137)\n", [page], [start], 0)),
        ("died", (b"[net] netd pid 4 died (status 1)\n", [page], [start], 1)),
    ])


@pytest.mark.unit
def test_a_guest_waits_for_a_line_of_this_boot(monkeypatch):
    """power_on keeps what the console said before it, for the log: a line a
    service logs once a boot is then still to come."""
    import session_guest

    class Con:
        def __init__(self, _conn=None, log=None):
            self.conn, self.log, self.seen, self.coming = types.SimpleNamespace(close=lambda: None), log, b"", b""

        def expect(self, _marker, _timeout):
            self.seen, self.coming = self.seen + self.coming, b""
            return b"" if _marker is session_guest.PROMPT or _marker in self.seen else None

    monitor = types.SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(session_guest, "Console", Con)
    monkeypatch.setattr(session_guest, "_stop", lambda _proc: "")
    monkeypatch.setattr(session_guest, "_start", lambda _qemu: (None, None, monitor))
    guest = session_guest.Guest([], None, Con(), monitor, 1.0, None)
    asked = []
    guest.con.seen = b"[svcd] a is ready\n"
    guest.wait_for(b"a is ready", "a is not ready")
    guest.power_on()
    assert guest.con.seen == b"[svcd] a is ready\n", "the log goes on"
    guest.con.expect = lambda marker, _timeout: asked.append(marker)
    with pytest.raises(session_guest.NoPrompt):
        guest.wait_for(b"a is ready", "a is not ready")
    assert asked == [b"a is ready"]
    guest.con.seen += b"[svcd] a is ready\n"
    guest.wait_for(b"a is ready", "a is not ready")


@pytest.mark.integration
def test_a_guest_knows_whether_its_services_are_on_the_console(tmp_path, monkeypatch):
    """By its suite's words, or as a repeat: a test that counts a line of
    theirs there and in a log would count it twice."""
    monkeypatch.setattr(session_suite, "machine", lambda *_: [])
    monkeypatch.setattr(session_suite, "stage", lambda *_: None)
    monkeypatch.setattr(session_suite.Guest, "boot", lambda _qemu, log, _timeout: StubGuest(log))
    image = session_suite.Image(*[tmp_path] * 5, None, [])

    def check(words, repeat, want):
        told = []
        tests = (session_suite.Test("t", lambda guest, _host: told.append(guest.services_on_console)),)
        monkeypatch.setitem(session_suite.SUITES, "stub", session_suite.Suite(tests, words=words))
        session_suite.boot_and_play(image, "stub", tests, tmp_path, tmp_path / "log", 1.0, repeat)
        assert told == [want]

    assert_rows(check, [
        ("in-their-logs", ("mode=shell", False, False)),
        ("the-suites-words", ("mode=shell services-log=console", False, True)),
        ("a-repeat", ("mode=shell", True, True)),
    ])


@pytest.mark.integration
def test_a_failure_shows_what_the_services_said(tmp_path, monkeypatch, capsys):
    """In the gate's output, as the console has none of it: their logs where
    the guest still prompts; else a repeat with them on the console. (A dead
    guest is first booted past.)"""
    said, words = "+9.000 [svcd] authd hung", []

    class Guest(StubGuest):
        def service_log(self, name):
            self.typed(f"svclog {name}")
            return [said] if name == "svcd" else []

        def wait_for(self, line, what):
            pass

        def typed(self, command, wait=None):
            if self.dead and "services-log=console" in words[-1]:
                self.con.seen += b"[svcd] authd hung\n"
            return super().typed(command, wait)

    monkeypatch.setattr(session_suite, "machine", lambda *_: [])
    monkeypatch.setattr(session_suite, "stage", lambda _image, suite, _host: words.append(suite.words))

    def boots(log, no_prompt=False):
        if no_prompt:
            log.write_bytes(b"[init] up\n" + b"[svcd] authd hung\n" * ("services-log" in words[-1]))
            raise session_suite.BootFailed("no rzsh prompt")
        return Guest(log)

    def check(play, no_prompt, shown, consoles):
        monkeypatch.setattr(session_suite.Guest, "boot", lambda _q, log, _t: boots(log, no_prompt))
        words.clear()
        tests = [session_suite.Test("t", play)]
        monkeypatch.setitem(session_suite.SUITES, "stub", session_suite.Suite(tuple(tests)))
        out = tmp_path / f"{play.__name__}{no_prompt}"
        out.mkdir()
        boot = session_suite.booter(session_suite.Image(*[tmp_path] * 5, None, []), "stub", tests,
                                    out, out, 1.0)
        run = boot_suite.run_suites(boot, ["stub"], {})
        assert boot_suite.report(run.boot, run.results, out, run.alone) == (play is not _passes or no_prompt)
        printed = capsys.readouterr().out
        assert shown in printed.splitlines(), printed
        assert ["services-log=console" in w for w in words] == consoles

    assert_rows(check, [
        ("fails", (_fails, False, f"  | {said}", [False, True])),
        ("hangs", (_panics, False, "  | [svcd] authd hung", [False, False, True])),
        ("never-up", (_passes, True, "  | [svcd] authd hung", [False, True])),
    ])


@pytest.mark.integration
def test_a_session_suite_pins_each_failure_on_its_own_test(tmp_path, monkeypatch, capsys):
    """Four tests, the second as each row says: it alone is reported, the
    ones after it run, and a dead guest is booted past, not run again."""
    monkeypatch.setattr(session_suite, "machine", lambda *_: [])
    monkeypatch.setattr(session_suite, "stage", lambda *_: None)
    monkeypatch.setattr(session_suite.Guest, "boot", lambda _qemu, log, _timeout: StubGuest(log))
    image = session_suite.Image(*[tmp_path] * 5, None, [])

    def check(play, second, boots):
        tests = [session_suite.Test("a", _passes), session_suite.Test("b", play),
                 session_suite.Test("c", _passes), session_suite.Test("d", _passes)]
        monkeypatch.setitem(session_suite.SUITES, "stub", session_suite.Suite(tuple(tests)))
        work = tmp_path / play.__name__
        out = work / "out"
        out.mkdir(parents=True)
        run = boot_suite.run_suites(
            session_suite.booter(image, "stub", tests, work, out, 1.0), ["stub"], {})
        rc = boot_suite.report(run.boot, run.results, out, run.alone)
        rows = [ln.split("\t") for ln in (out / "suite-results.tsv").read_text().splitlines()]
        assert [(r[0], r[1], r[3]) for r in rows] == [
            ("stub/a", "PASS", "ok"), ("stub/b", second, "ok" if second == "PASS" else "bad"),
            ("stub/c", "PASS", "ok"), ("stub/d", "PASS", "ok")]
        assert rc == (0 if second == "PASS" else 1)
        said = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("--- stub")]
        assert said == boots

    assert_rows(check, [
        ("all pass", (_passes, "PASS", ["--- stub: a, b, c, d"])),
        ("a failed check reruns alone", (_fails, "FAIL, alone FAIL", ["--- stub: a, b, c, d", "--- stub.2: b"])),
        ("so does a kernel complaint",
         (_fills_a_mailbox, "FAIL, alone FAIL", ["--- stub: a, b, c, d", "--- stub.2: b"])),
        ("a dead guest is booted past",
         (_panics, "CRASH, alone CRASH", ["--- stub: a, b, c, d", "--- stub.2: c, d", "--- stub.3: b"])),
    ])


@pytest.mark.unit
def test_a_session_suite_runs_what_is_named_and_what_the_host_can(monkeypatch):
    def names(*picks):
        return {s: [t.name for t in ts] for s, ts in session_suite.chosen(picks).items()}

    assert names("net/grab", "net/dig", "lan") == {
        "net": ["dig", "grab"], "lan": ["dig-lease", "dns-acceptance"]}, "in the suite's order"
    for wrong in ("nope", "net/nope", "/dig"):
        with pytest.raises(ValueError):
            session_suite.chosen([wrong])

    def check(accel, allow, ran):
        monkeypatch.setenv("ACCEL", accel)
        monkeypatch.setenv("ALLOW_TCG", allow)
        tests = session_suite.chosen(["console/shell", "console/ritz1"])["console"]
        assert [t.name for t in session_suite.runnable("console", tests)] == ran

    assert_rows(check, [
        ("KVM", ("kvm", "0", ["shell", "ritz1"])),
        ("TCG", ("tcg", "0", ["shell"])),
        ("TCG allowed", ("tcg", "1", ["shell", "ritz1"])),
    ])


def test_svcd_keeps_a_boot_of_its_own():
    """order_probe stops and restarts services and asserts every move svcd
    makes, so it cannot share a boot whose svcd also runs netd and the other
    suites' services (boot_suites.md)."""
    every = {t.name for suite in session_suite.SUITES.values() for t in suite.tests}
    assert "svcd" not in every
    script = (Path(session_suite.__file__).parent / "test_svcd_boot.sh").read_text()
    assert "session_suite.sh" not in script and "order_probe" in script
