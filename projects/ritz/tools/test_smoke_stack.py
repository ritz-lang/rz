#!/usr/bin/env python3
"""Self-tests for tools/smoke_stack/, the stack smoke gate (AGAST #2456).

The gate's value is in the properties that would make it say "fine" when the
stack is broken, so those are what these pin, without starting any server:

  * strict xfail: an excused check that passes is XPASS and fails the run;
    a broken precondition is FAIL even under an xfail; an XFAILS entry no
    check ran under is reported, so a rename cannot leave a dead excuse;
  * every xfail cites an AGAST ticket;
  * binaries are chosen by target, not by name: the harland ELFs (indium
    cat.elf, rzsh.elf) are out, rzsh.linux and the servers are in;
  * every process it starts is killed by process group, children included,
    and a CLI that hangs is killed at its timeout.

The live checks themselves run in main.yml's build-all job; their wiring is
pinned by test_ci_e2e.py.

Run with:
    python3 -m pytest projects/ritz/tools/test_smoke_stack.py -q
"""

from __future__ import annotations

import io
import inspect
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import smoke_stack as ss  # noqa: E402


def reporter(xfails: dict[str, str] | None = None) -> ss.Reporter:
    return ss.Reporter(xfails or {}, out=io.StringIO())


# --- strict xfail ------------------------------------------------------------

@pytest.mark.unit
def test_pass_and_fail_without_xfail():
    r = reporter()
    assert r.run("a", lambda: None) == ss.PASS
    assert r.exit_code() == 0

    def bad():
        raise ss.CheckFailed("wrong")
    assert r.run("b", bad) == ss.FAIL
    assert r.exit_code() == 1


@pytest.mark.unit
def test_xfail_that_fails_is_green():
    r = reporter({"a": "#1 known"})

    def bad():
        raise ss.CheckFailed("still broken")
    assert r.run("a", bad) == ss.XFAIL
    assert r.exit_code() == 0
    assert "#1 known" in r.out.getvalue() and "still broken" in r.out.getvalue()


@pytest.mark.unit
def test_xfail_that_passes_fails_the_run():
    r = reporter({"a": "#1 known"})
    assert r.run("a", lambda: None) == ss.XPASS
    assert r.exit_code() == 1


@pytest.mark.unit
def test_broken_precondition_is_never_excused():
    r = reporter({"a": "#1 known"})

    def no_binary():
        raise ss.Broken("missing binary")
    assert r.run("a", no_binary) == ss.FAIL
    assert r.exit_code() == 1


@pytest.mark.unit
def test_harness_crash_is_a_named_fail_even_under_xfail():
    r = reporter({"a": "#1 known"})
    assert r.run("a", lambda: {}["missing"]) == ss.FAIL
    assert "KeyError" in r.results[-1].detail


@pytest.mark.unit
def test_skip_does_not_fail_the_run():
    r = reporter()
    r.skip("a", "port taken")
    assert r.exit_code() == 0


@pytest.mark.unit
def test_unused_xfail_is_reported_only_for_suites_that_ran():
    r = reporter({"tome.uring.ping": "#1", "valet.gone": "#2", "help:x/y": "#3"})
    r.run("tome.uring.ping", lambda: (_ for _ in ()).throw(ss.CheckFailed("x")))
    assert r.unused_xfails({"tome", "valet"}) == ["valet.gone"]
    assert r.unused_xfails({"tome", "help"}) == ["help:x/y"]
    assert r.unused_xfails({"tome"}) == []


@pytest.mark.unit
def test_every_xfail_cites_a_ticket():
    for check, reason in ss.XFAILS.items():
        assert re.match(r"#\d{3,}\b", reason), f"{check}: {reason!r} cites no AGAST ticket"


@pytest.mark.unit
def test_every_xfail_belongs_to_a_suite():
    for check in ss.XFAILS:
        assert ss._suite_of(check) in ss.SUITES, check


@pytest.mark.unit
def test_child_tickets_each_have_a_check():
    """#2456's acceptance: every child ticket's repro is one of its checks.
    A fixed child drops out of the XFAILS set in the change that fixes it.
    All of them are fixed (#2457, #2458, #2459, #2460, #2461, and #2787 last:
    sage runs JS), so their checks are plain passing checks and no XFAILS
    entry may cite them; the last one's check must still be run."""
    cited = {m for reason in ss.XFAILS.values() for m in re.findall(r"#(\d+)", reason)}
    assert not cited & {"2457", "2458", "2459", "2460", "2461", "2787"}
    from smoke_stack import hollow
    assert '"hollow.sage_runs_js"' in inspect.getsource(hollow.suite_hollow)


# --- binaries by target --------------------------------------------------------

@pytest.mark.unit
@pytest.mark.parametrize("target,target_os,linux", [
    ("", "", True),
    ("x86_64-unknown-linux-gnu", "linux", True),
    ("", "linux", True),
    ("x86_64-unknown-none", "harland", False),
    ("x86_64-none-elf", "", False),          # harland kernel: no target_os at all
    ("x86_64-unknown-uefi", "", False),      # bootx64
    ("", "harland", False),
])
def test_targets_linux(target, target_os, linux):
    assert ss.targets_linux(target, target_os) is linux


@pytest.mark.unit
def test_linux_bins_selects_by_target_not_name():
    bins, known = ss.linux_bins()
    ids = {b.check for b in bins}
    assert "help:rzsh/rzsh.linux" in ids
    assert "help:rzsh/rzsh" not in ids              # harland rzsh.elf
    # Harland and indium build for the kernel; the Linux [[bin]]s under them
    # are host-side tools: netstack's interop tool and pcap's savefile writer.
    assert {c for c in ids if c.startswith("help:harland/")} == {
        "help:harland/netstack/tcp_interop", "help:harland/pcap/pcap-write"}
    assert not any(c.startswith("help:indium/") for c in ids)
    assert "help:prism/prism" in ids                # Linux; its siblings are harland .elfs
    assert "help:prism/prism_demo" not in ids and "help:prism/hello_gfx" not in ids
    for server in ("valet/valet", "zeus/zeus", "nexus/nexus", "tome/tome-server",
                   "tome/tome-cli", "mausoleum/mausoleum", "mausoleum/wiki-seed"):
        assert f"help:{server}" in ids
    assert all(not str(b.path).endswith(".elf") for b in bins)
    assert not {"tempest", "lexis"} & set(known)  # delisted


@pytest.mark.unit
def test_help_xfails_name_real_binaries():
    ids = {b.check for b in ss.linux_bins()[0]}
    stale = [c for c in ss.XFAILS if c.startswith("help:") and c not in ids]
    assert not stale, f"help xfails for binaries that are not Linux [[bin]]s: {stale}"


@pytest.mark.unit
def test_help_exit_names_real_binaries():
    """HELP_EXIT, like XFAILS, must track a check some Linux [[bin]] still
    runs: a renamed or delisted binary should not leave a dead override."""
    ids = {b.check for b in ss.linux_bins()[0]}
    stale = [c for c in ss.HELP_EXIT if c not in ids]
    assert not stale, f"HELP_EXIT names binaries that are not Linux [[bin]]s: {stale}"


@pytest.mark.integration
def test_check_help_accepts_the_named_exit_override(tmp_path):
    """`false --help` reports failure on purpose (GNU parity): a Bin named
    in HELP_EXIT must pass at that exit code, not only at 0."""
    script = tmp_path / "false_help.sh"
    script.write_text("#!/bin/sh\necho 'usage: false'\nexit 1\n")
    script.chmod(0o755)
    b = ss.Bin(project="coreutils", name="false.linux", path=script)
    assert ss.HELP_EXIT.get(b.check) == 1, "false.linux's own override"
    ss.check_help(b, tmp_path)  # must not raise


@pytest.mark.integration
def test_check_help_still_rejects_an_unnamed_nonzero_exit(tmp_path):
    """A binary not in HELP_EXIT is still held to exit 0: the override is
    an exception for a named tool, not a general escape hatch."""
    script = tmp_path / "broken_help.sh"
    script.write_text("#!/bin/sh\necho 'usage: broken'\nexit 1\n")
    script.chmod(0o755)
    b = ss.Bin(project="coreutils", name="broken.linux", path=script)
    assert b.check not in ss.HELP_EXIT
    with pytest.raises(ss.CheckFailed):
        ss.check_help(b, tmp_path)


# --- the stack's own store ---------------------------------------

@pytest.mark.integration
def test_start_adds_env_to_the_inherited_environment(tmp_path, monkeypatch):
    # zeus gets MAUSOLEUM_PORT this way and passes it on to nexus.
    monkeypatch.setenv("SMOKE_INHERITED", "kept")
    procs = ss.Procs(tmp_path)
    p = procs.start("env", ["sh", "-c", 'echo "$SMOKE_INHERITED $SMOKE_ADDED"'], tmp_path,
                    env={"SMOKE_ADDED": "added"})
    p.wait(timeout=5)
    assert Path(p.log).read_text().strip() == "kept added"


@pytest.mark.unit
def test_every_zeus_the_stack_starts_gets_the_store_env():
    # A zeus started without it runs nexus workers that dial 127.0.0.1:7777,
    # i.e. some other stack's mausoleum (zeus_alone did).
    import ast
    zeus_starts = [
        (src.name, n) for src in sorted(Path(ss.__file__).parent.glob("*.py"))
        for n in ast.walk(ast.parse(src.read_text()))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "start"
        and len(n.args) >= 2 and isinstance(n.args[1], ast.List)
        and any(isinstance(e, ast.Call) and ast.unparse(e) in ("str(zeus)", "str(ctx.zeus)")
                for e in n.args[1].elts)
    ]
    assert len(zeus_starts) >= 2
    missing = [f"{f}:{n.lineno}" for f, n in zeus_starts if not any(k.arg == "env" for k in n.keywords)]
    assert not missing, f"zeus started without env= at {missing}"


# --- process hygiene -----------------------------------------------------------

def dead_within(pid: int, deadline: float = 2.0) -> bool:
    """True once pid is gone or a zombie, polling up to deadline seconds.

    A SIGKILLed orphan stays a zombie until init reaps it, and kill -0
    succeeds on a zombie, so a fixed sleep then kill -0 flakes under load
    (#3674). A live process (state other than Z) for the whole deadline is a
    real leak and returns False."""
    end = time.monotonic() + deadline
    while True:
        try:
            with open(f"/proc/{pid}/stat") as f:
                if f.read().rsplit(") ", 1)[1].startswith("Z"):
                    return True
        except (FileNotFoundError, ProcessLookupError):
            return True  # no such pid, or reaped between open() and read()
        if time.monotonic() >= end:
            return False
        time.sleep(0.02)


@pytest.mark.integration
def test_dead_within_counts_a_zombie_as_dead():
    # Our own unreaped child is a zombie: kill -0 still says alive (a known
    # flake), dead_within must say dead at once.
    p = subprocess.Popen(["true"])
    try:
        t = time.monotonic()
        while Path(f"/proc/{p.pid}/stat").read_text().rsplit(") ", 1)[1][0] != "Z":
            assert time.monotonic() - t < 10, "child never became a zombie"
            time.sleep(0.01)
        assert subprocess.run(["kill", "-0", str(p.pid)], check=False).returncode == 0
        assert dead_within(p.pid, deadline=0)
    finally:
        p.wait()


@pytest.mark.integration
def test_dead_within_reports_a_live_process_after_the_deadline():
    p = subprocess.Popen(["sleep", "60"])
    try:
        t = time.monotonic()
        assert not dead_within(p.pid, deadline=0.3)
        assert time.monotonic() - t >= 0.3
    finally:
        p.kill()
        p.wait()

@pytest.mark.integration
def test_stop_kills_the_whole_group(tmp_path):
    procs = ss.Procs(tmp_path)
    # A parent that ignores SIGTERM and a background child: the zeus shape.
    p = procs.start("tree", ["sh", "-c", "trap '' TERM; sleep 60 & sleep 60"], tmp_path)
    time.sleep(0.2)
    procs.stop(p, grace=0.5)
    assert procs.survivors() == []


@pytest.mark.integration
def test_kill_all_leaves_nothing(tmp_path):
    procs = ss.Procs(tmp_path)
    for i in range(3):
        procs.start(f"s{i}", ["sh", "-c", "sleep 60 & sleep 60"], tmp_path)
    time.sleep(0.2)
    procs.kill_all()
    assert procs.survivors() == []


@pytest.mark.integration
def test_run_cmd_times_out_and_kills_the_group(tmp_path):
    marker = tmp_path / "child.pid"
    t = time.monotonic()
    res = ss.run_cmd(["sh", "-c", f"sleep 60 & echo $! > {marker}; wait"], tmp_path, timeout=0.5)
    assert res.returncode == 124
    assert time.monotonic() - t < 5
    pid = int(marker.read_text())
    assert dead_within(pid), "the hung command's child survived its timeout"


@pytest.mark.integration
def test_run_cmd_interrupted_kills_the_group(tmp_path):
    """A SIGTERM to the gate arrives as an exception inside communicate();
    the CLI it was waiting on must not outlive it."""
    import signal

    class Interrupted(Exception):
        pass

    def boom(*_):
        raise Interrupted
    marker = tmp_path / "child.pid"
    old = signal.signal(signal.SIGALRM, boom)
    signal.setitimer(signal.ITIMER_REAL, 0.5)
    try:
        with pytest.raises(Interrupted):
            ss.run_cmd(["sh", "-c", f"echo $$ > {marker}; sleep 60"], tmp_path, timeout=30)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
    pid = int(marker.read_text())
    assert dead_within(pid), "the interrupted command survived"


@pytest.mark.integration
def test_wait_listening_rejects_a_process_that_dies(tmp_path):
    procs = ss.Procs(tmp_path)
    p = procs.start("dies", ["sh", "-c", "echo bind failed; exit 3"], tmp_path)
    with pytest.raises(ss.Broken, match="exited 3"):
        ss.wait_listening(p, ss.free_port(), timeout=3)
    procs.kill_all()


@pytest.mark.unit
def test_resp_exchange_reset_is_a_check_failure_not_a_crash():
    port = ss.free_port()  # nothing listens: connection refused
    with pytest.raises(ss.CheckFailed, match="ConnectionRefused"):
        ss.resp_exchange(port, ss.resp_cmd("PING"), b"+PONG\r\n")


@pytest.mark.unit
def test_resp_encoding():
    assert ss.resp_cmd("SET", "k", "vv") == b"*3\r\n$3\r\nSET\r\n$1\r\nk\r\n$2\r\nvv\r\n"


@pytest.mark.unit
def test_unknown_suite_is_an_error_exit_1(capsys):
    assert ss.main(["nope"]) == 1
    assert "unknown suite" in capsys.readouterr().err


# --- unix socket paths fit sun_path -----------------------------------

@pytest.mark.unit
def test_unix_socket_path_over_sun_path_is_broken_naming_its_length():
    # 107 bytes + NUL fills sun_path[108]; one more and bind() fails, which
    # zeus showed only as "never created zeus.sock" after START_TIMEOUT.
    fits = Path("/" + "a" * 106)
    assert ss.unix_socket_path(fits) == fits
    with pytest.raises(ss.Broken, match=r"socket path too long: 108 bytes"):
        ss.unix_socket_path(Path("/" + "a" * 107))


@pytest.mark.unit
def test_stack_socket_binds_whatever_tmpdir(tmp_path):
    # A long gate name put <TMPDIR>/smoke_stack_XXXXXXXX/stack/
    # zeus.sock at 108 bytes. The socket lives in a short dir of its own.
    import socket
    import shutil

    from smoke_stack.stack import StackCtx
    work = tmp_path / ("t" * 120) / "smoke_stack_XXXXXXXX" / "stack"
    ctx = StackCtx(ss.Procs(tmp_path), work, Path("m7m"), Path("zeus"), Path("valet"), Path("nexus"))
    try:
        assert len(bytes(ctx.sock)) <= 107
        with socket.socket(socket.AF_UNIX) as s:
            s.bind(str(ctx.sock))
    finally:
        shutil.rmtree(ctx.sock_dir)
