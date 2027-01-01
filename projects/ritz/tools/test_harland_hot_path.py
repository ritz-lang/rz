"""netd's packet path makes no indirect call (harland docs/NETWORK_FASTPATH.md
section 2).

NetSvc is generic over its NIC queue, its clock and its app wake, so every
call from a pass is to a known function. projects/harland/tools/
check_hot_path.py reads netd's IR, follows the direct calls from every
NetSvc instance's pass, and fails on an indirect one; test_tcp_boot.sh runs
it on the real build. These check its reading of the IR on small modules.
Runs in `make tools-unit`.
"""

import importlib.util
from pathlib import Path

import pytest

from case_table import assert_rows

pytestmark = pytest.mark.unit

HARLAND = Path(__file__).resolve().parents[2] / "harland"


@pytest.fixture(scope="module")
def hot():
    path = HARLAND / "tools" / "check_hot_path.py"
    spec = importlib.util.spec_from_file_location("harland_check_hot_path", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ROOT = "NetSvc$LoopNic_ManualClock_CountWake_service"

# A pass that reaches a wake through a helper. The wake calls whatever
# `{wake_call}` is.
PASS_IR = """
define internal void @NetSvc$LoopNic_ManualClock_CountWake_service(ptr %self) {
entry:
  call void @"NetSvc$LoopNic_ManualClock_CountWake_rx_take"(ptr %self, i64 1)
  ret void
}

define internal void @"NetSvc$LoopNic_ManualClock_CountWake_rx_take"(ptr %self, i64 %n) {
entry:
  %.3 = call %Option$u64 @take_notify__1a2b(ptr %self)
  call void @Wake_wake__77(ptr %self, i64 1, i32 2)
  call void asm sideeffect "movq %rax, (%r8)", "~{memory}"()
  ret void
}

define void @Wake_wake__77(ptr %self, i64 %h, i32 %b) {
entry:
  {wake_call}
  ret void
}

define %Option$u64 @take_notify__1a2b(ptr %self) {
entry:
  ret %Option$u64 zeroinitializer
}

; A failed check's way out: it flushes stdout through a pointer, and exits.
define internal void @__ritz_slice_trap(ptr %msg, i64 %len) cold noinline noreturn nounwind {
entry:
  call void @stdout_release__3()
  unreachable
}

define internal void @__ritz_overflow_trap(ptr %msg, i64 %len) cold noinline noreturn nounwind {
entry:
  call void @stdout_release__3()
  unreachable
}

define void @ritz_platform_fatal(ptr %msg, i64 %len) {
entry:
  call void @stdout_release__3()
  ret void
}

define void @stdout_release__3() {
entry:
  %.2 = call i64 %.1(ptr null)
  ret void
}

; Reached from nothing: an indirect call here is off the packet path.
define void @setup__99(ptr %hook) {
entry:
  call void %hook(i64 0, i32 0)
  ret void
}
"""


def _ir(wake_call: str) -> str:
    return PASS_IR.replace("{wake_call}", wake_call)


def _fns(hot, wake_call: str):
    fns = {}
    hot.parse_module(_ir(wake_call), fns)
    return fns


DIRECT = "call void @post_bits__5(i64 %h, i32 %b)"
INDIRECT = "call void %.10(i64 %h, i32 %b)"
TAKE = "NetSvc$LoopNic_ManualClock_CountWake_rx_take"


def _direct_calls_and_asm_are_not_indirect(hot, _tmp):
    fns = _fns(hot, DIRECT)
    assert fns[ROOT].callees == {TAKE}
    assert fns[TAKE].callees == {"take_notify__1a2b", "Wake_wake__77"}
    assert fns[TAKE].indirect == [], "inline asm names registers, and is not a call through one"
    assert hot.indirect_paths(fns, [ROOT]) == []


def _an_indirect_call_two_calls_down_is_found_with_its_path(hot, _tmp):
    found = hot.indirect_paths(_fns(hot, INDIRECT), [ROOT])
    assert len(found) == 1
    assert found[0].startswith(ROOT + " -> " + TAKE + " -> Wake_wake__77: call void %.10(")


def _an_indirect_call_nothing_on_the_path_reaches_is_ignored(hot, _tmp):
    fns = _fns(hot, DIRECT)
    assert fns["setup__99"].indirect, "the module does call through a pointer"
    assert hot.indirect_paths(fns, [ROOT]) == []


def _a_stop_that_ends_netd_is_not_on_the_path(hot, _tmp):
    for stop in ("__ritz_overflow_trap", "__ritz_slice_trap", "ritz_platform_fatal"):
        trap = f"call void @{stop}(ptr @.str.0, i64 42)"
        fns = _fns(hot, trap)
        assert fns["stdout_release__3"].indirect, "the stop does flush through a pointer"
        assert hot.indirect_paths(fns, [ROOT]) == [], stop
    found = hot.indirect_paths(_fns(hot, trap + "\n  " + INDIRECT), [ROOT])
    assert len(found) == 1, "a function that can trap is still checked"
    found = hot.indirect_paths(_fns(hot, "call void @stdout_release__3()"), [ROOT])
    assert len(found) == 1, "the same flush outside a stop is on the path"


def _the_roots_are_every_instances_passes(hot, _tmp):
    names = [
        "NetSvc$VirtioNic_NetdClock_ShmWake_service",
        "NetSvc$E1000eNic_MmioRegs_NetdClock_ShmWake_poll",
        "NetSvc$LoopNic_ManualClock_CountWake_poll_phased",
        "NetSvc$LoopNic_ManualClock_CountWake_poll__0123456789abcdef",
    ]
    assert all(hot.ROOTS.match(n) for n in names)
    assert not hot.ROOTS.match("NetSvc$VirtioNic_NetdClock_ShmWake_deadline")
    assert not hot.ROOTS.match("Poller_poll__12")


def _an_ir_dir_with_no_pass_is_an_error_not_a_pass(hot, tmp):
    empty = tmp / "empty"
    empty.mkdir()
    (empty / "e.ll").write_text("define void @f() {\nentry:\n  ret void\n}\n")
    assert hot.check(empty) == 2
    assert hot.check(tmp / "missing") == 2


def _a_clean_ir_dir_passes_and_a_dirty_one_fails(hot, tmp):
    for name, call, want in (("clean", DIRECT, 0), ("dirty", INDIRECT, 1)):
        d = tmp / name
        d.mkdir()
        (d / "m.ll").write_text(_ir(call))
        assert hot.check(d) == want, name


ROWS = [
    ("direct calls and asm are not indirect", _direct_calls_and_asm_are_not_indirect),
    ("an indirect call two calls down is found with its path",
     _an_indirect_call_two_calls_down_is_found_with_its_path),
    ("an indirect call nothing on the path reaches is ignored",
     _an_indirect_call_nothing_on_the_path_reaches_is_ignored),
    ("a stop that ends netd is not on the path", _a_stop_that_ends_netd_is_not_on_the_path),
    ("the roots are every instance's passes", _the_roots_are_every_instances_passes),
    ("an IR dir with no pass is an error, not a pass", _an_ir_dir_with_no_pass_is_an_error_not_a_pass),
    ("a clean IR dir passes and a dirty one fails", _a_clean_ir_dir_passes_and_a_dirty_one_fails),
]


def test_the_checker_reads_netds_ir(hot, tmp_path):
    rows = []
    for i, (name, case) in enumerate(ROWS):
        tmp = tmp_path / str(i)
        tmp.mkdir()
        rows.append((name, (case, tmp)))
    assert_rows(lambda case, tmp: case(hot, tmp), rows)
