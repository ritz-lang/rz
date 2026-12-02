"""The Harland sampling profiler's renderer and record format (AGAST #5492).

The kernel samples on the scheduler tick into one ring per CPU
(harland/kernel/src/prof), and prof_dump writes the capture as status and
sample lines. tools/prof_report.py turns those lines into flat and
per-process hot lists, resolving instruction pointers against one or more
ELF images. These tests pin the parser, the nm symbol table (sized and
unsized) and the resolver's pid-specific image choice; the ring itself is
test/test_prof.ritz and the tick path is the prof-sampling boot self-test.
"""

import json
import re
import sys
from pathlib import Path

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
HARLAND_TOOLS = RITZ_ROOT.parent / "harland" / "tools"
KERNEL_SRC = RITZ_ROOT.parent / "harland" / "kernel" / "src"
sys.path.insert(0, str(HARLAND_TOOLS))

import prof_report as pr  # noqa: E402


LOG = """
Harland kernel starting...
[prof] status enabled=0 every=1 tick_hz=100 capacity=256 produced=4 consumed=0 dropped=0
[prof] sample rip=0xFFFFFFFF80100100 rbp=0xFFFFFFFF8010FF00 pid=7 cpu=0 flags=1
[prof] sample rip=0xFFFFFFFF80100100 rbp=0xFFFFFFFF8010FF00 pid=7 cpu=0 flags=1
[prof] sample rip=0xFFFFFFFF80100200 rbp=0xFFFFFFFF8010FF00 pid=1 cpu=0 flags=0
[prof] sample rip=0xFFFFFFFF80999999 rbp=0x0 pid=0 cpu=1 flags=0
not ours
"""

NM_SIZED = """
0000000000001000 0000000000000100 T pi
0000000000001100 0000000000000010 t helper
0000000000001200 0000000000000000 T tail_symbol
"""

NM_UNSIZED = """
0000000000001000 T pi
0000000000001100 t helper
0000000000001200 T tail_symbol
"""

# The same layout at the kernel's linked addresses, for the resolver tests.
NM_KERNEL = """
FFFFFFFF80100100 0000000000000100 T pi
FFFFFFFF80100200 0000000000000010 t helper
"""


def test_parse_profile_reads_status_and_samples():
    status, samples = pr.parse_profile(LOG)
    assert status["produced"] == 4
    assert status["tick_hz"] == 100
    assert [s.rip for s in samples] == [
        0xFFFFFFFF80100100, 0xFFFFFFFF80100100, 0xFFFFFFFF80100200, 0xFFFFFFFF80999999
    ]
    assert [s.pid for s in samples] == [7, 7, 1, 0]
    assert samples[0].user is True
    assert samples[2].user is False


def test_parse_profile_keeps_only_the_last_dump():
    # The klog-dump boot option repeats the serial log, so a boot log holds
    # the profile dump twice; its records must not be counted twice.
    status, samples = pr.parse_profile(LOG + "\n" + LOG)
    assert status["produced"] == 4
    assert len(samples) == 4


def test_parse_profile_ignores_other_lines():
    status, samples = pr.parse_profile("hello\n[prof] sample pid=1\n")
    assert status == {}
    assert samples == []


def test_parse_nm_uses_sizes_and_bounds_unsized_symbols():
    sized = pr.parse_nm(NM_SIZED)
    assert [s.name for s in sized] == ["pi", "helper", "tail_symbol"]
    assert sized[0].size == 0x100
    assert sized[2].size == 1  # names only the byte at its address

    unsized = pr.parse_nm(NM_UNSIZED)
    assert unsized[0].size == 0x100  # bounded by the next symbol
    assert unsized[1].size == 0x100
    assert unsized[2].size == 1


def test_find_symbol_is_half_open():
    symbols = pr.parse_nm(NM_SIZED)
    assert pr.find_symbol(0x1000, symbols).name == "pi"
    assert pr.find_symbol(0x10FF, symbols).name == "pi"
    assert pr.find_symbol(0x1100, symbols).name == "helper"
    assert pr.find_symbol(0x0FFF, symbols) is None
    assert pr.find_symbol(0x1110, symbols) is None  # helper is 0x10 bytes


def test_resolver_prefers_a_pids_own_image():
    shared = pr.parse_nm(NM_KERNEL)
    pid7 = [pr.Symbol(0xFFFFFFFF80100100, 0x10, "pid7_main")]
    # A pid-specific image is searched before the shared ones.
    resolver = pr.Resolver(shared, {7: pid7})
    assert resolver.resolve(0xFFFFFFFF80100100, 7) == "pid7_main+0x0"
    assert resolver.resolve(0xFFFFFFFF80100100, 1) == "pi+0x0"
    assert resolver.resolve(0xDEAD, 1) == "0xdead"


def test_flat_counts_are_sorted_and_per_pid_is_split():
    _, samples = pr.parse_profile(LOG)
    resolver = pr.Resolver(pr.parse_nm(NM_KERNEL), {})
    flat = pr.flat_counts(samples, resolver)
    assert flat[0] == ("pi+0x0", 2)
    per_pid = pr.per_pid_counts(samples, resolver)
    assert set(per_pid) == {0, 1, 7}
    assert per_pid[7] == [("pi+0x0", 2)]
    assert per_pid[1] == [("helper+0x0", 1)]


def test_cli_renders_text_and_json(tmp_path, capsys):
    log = tmp_path / "boot.log"
    log.write_text(LOG)

    # load_symbols shells out to nm, so the CLI runs without an ELF here;
    # the pure parser and resolver tests above cover symbolization.
    assert pr.main([str(log)]) == 0
    out = capsys.readouterr().out
    assert "Profile: 4 samples" in out
    assert "Flat (hot functions):" in out
    assert "0xffffffff80100100" in out

    assert pr.main([str(log), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["samples"] == 4
    assert payload["status"]["produced"] == 4
    assert len(payload["per_pid"]) == 3


def test_cli_refuses_a_file_with_no_records(tmp_path, capsys):
    empty = tmp_path / "empty.log"
    empty.write_text("nothing here\n")
    assert pr.main([str(empty)]) == 1
    assert "No profile records" in capsys.readouterr().err


def test_ritzlib_wraps_prof_with_the_kernel_number():
    """The Harland-only wrapper is one syscall4 of SYS_PROF (Prof, 235)."""
    src = (RITZ_ROOT / "ritzlib" / "sys.ritz").read_text()
    assert re.search(
        r'\[\[target_os = "harland"\]\]\npub const SYS_PROF: i64 = 235', src
    ), "SYS_PROF is not Harland's 235"
    assert re.search(
        r"pub fn sys_prof\(op: i64, a1: i64, a2: i64, a3: i64\) -> i64\n"
        r"    return syscall4\(SYS_PROF, op, a1, a2, a3\)",
        src,
    ), "sys_prof does not hand the four registers to SYS_PROF"


def test_kernel_registers_and_handles_every_prof_op():
    """Prof has a handler, and the handler names every ProfOp."""
    entry = (KERNEL_SRC / "syscall" / "runtime" / "entry.ritz").read_text()
    assert "import syscall.runtime.prof { sys_prof_handler }" in entry
    assert "syscall_register(Syscall.Prof, sys_prof_handler)" in entry

    handler = (KERNEL_SRC / "syscall" / "runtime" / "prof.ritz").read_text()
    for op in ("Start", "Stop", "Read", "Status", "Reset"):
        assert f"ProfOp.{op}" in handler, f"{op} has no handler arm"
    assert "CAP_RIGHT_WRITE" in handler and "CAP_RIGHT_READ" in handler

    # The boot self-test drives Start/Stop through the handler, so the
    # capability check runs on a real boot too.
    postinit = (KERNEL_SRC / "postinit.ritz").read_text()
    assert "sys_prof_handler(ProfOp.Start as u64" in postinit
    assert "sys_prof_handler(ProfOp.Stop as u64" in postinit
