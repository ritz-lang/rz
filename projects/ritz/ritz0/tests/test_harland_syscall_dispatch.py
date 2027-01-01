"""Harland dispatches syscalls through a table keyed by `enum Syscall: u64` (AGAST #2121).

syscall_handler (kernel/src/main.ritz, now syscall/runtime/entry.ritz) was a
29-arm `if rax == SYS_X` ladder, cyclomatic complexity 62. #1880 gave the language enums with explicit
discriminants and `E.from(v) -> Option<E>`; harland now declares its syscall
ABI as `pub enum Syscall: u64` (syscall/numbers.ritz) and dispatches through a
handler table (syscall/dispatch.ritz) that syscall/runtime/entry.ritz fills
once at init (it was main.ritz until #2751).

The tests compile the real harland modules into small host programs, so each
claim is checked as behaviour on every compiler:

* the enum's discriminants are exactly the syscall ABI user programs rely on;
* the table calls the registered handler with the caller's arguments, and an
  unregistered, undeclared or out-of-range number gets Errno.NoSys (-ENOSYS);

plus the ticket's acceptance at source level: ritz-metrics reports
syscall_handler CC <= 15, and the kernel registers the same syscalls the
ladder dispatched.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from resolve import package_import_namespaces, read_manifest  # noqa: E402

import fast_link

import test_ir

from ritz0_inproc import run_ritz0

# The per-CPU hooks proc/table.ritz, fs/syscall.ritz and syscall/dispatch.ritz
# declare `extern`: the kernel's are arch/x86_64/percpu.ritz
# cpu_index and sync/idle.ritz cpu_kick_if_idle. One CPU here.
CPU_HOOKS = """
pub fn cpu_index() -> i32
    0

pub fn cpu_kick_if_idle(cpu: i32)
    return

pub fn cpu_kick(cpu: i32)
    return
"""


RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"
HARLAND = RITZ_ROOT.parent / "harland"


def harland_deps_args() -> list[str]:
    """`["--deps", <json>]`: harland's [dependencies] (goliath, cryptosec:
    AGAST #1881), as `rz build harland` passes them to ritz0."""
    deps = {name: {"path": str(spec.path), "sources": spec.sources}
            for name, spec in package_import_namespaces(read_manifest(HARLAND), HARLAND).items()}
    return ["--deps", json.dumps(deps)]
KERNEL_SRC = HARLAND / "kernel" / "src"
# The boot_abi package the kernel shares with the UEFI loader.
# HARLAND on RITZ_PATH resolves `boot_abi.x` as boot_abi/src/x.ritz.
BOOT_ABI_SRC = HARLAND / "boot_abi" / "src"
# syscall_init, syscall_table_init and syscall_handler moved here from main.ritz.
ENTRY = KERNEL_SRC / "syscall" / "runtime" / "entry.ritz"
METRICS = RITZ_ROOT.parent / "larb" / "tools" / "ritz-metrics" / "ritz_metrics.py"

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

# The syscall numbers live in ritzlib/harland/abi.ritz. This file parses
# that enum; it does not keep a second table.


# What the old `if rax ==` ladder dispatched (Write and DebugPrint shared an arm),
# plus Lseek and Mkdir, whose fs/syscall.ritz implementations were never wired
# up, and Stat and Fstat. Every declared syscall is
# dispatched: see
# test_every_declared_syscall_is_dispatched.
DISPATCHED = {
    "Exit", "Open", "Close", "Write", "DebugPrint", "Read", "Yield", "Getpid",
    "Readdir", "Spawn", "SpawnArgs", "SpawnBg", "Wait", "ChannelCreate", "IpcSend",
    "IpcRecv", "IpcClose", "CapGrant", "CapRevoke", "CapClose", "CapDerive", "CapInfo",
    "CapCheck", "NsNarrow", "Mmap", "Munmap", "Getcwd", "Chdir", "Symlink", "Readlink", "Lstat", "Fsync", "InputPoll", "InputRead", "InputAxis", "DeviceAssign", "DeviceFreeze", "DeviceNarrow", "QueueGrant", "VfGrant",
    "DatasetClone", "DatasetOpen", "DatasetConfirm", "DatasetRollback", "DatasetDiscard", "DatasetReady",
    "AcpiPoweroff", "FbInfo", "FbMap", "FbEpoch", "FbPresent", "IvshmemMap", "GpuSubmit", "GpuMap", "Lseek", "Mkdir", "TtyGetattr", "TtySetattr", "TtySetfg",
    "Sync", "Smp", "ShmMap", "DrvIrqWait", "DrvMmioMap", "DrvDmaAlloc", "DrvDmaFree", "NetInfo", "NetAddr", "NetAttach", "Poll",
    "ShmWait", "ShmNotify", "NetPublish", "NetPublishAsync", "DrvNotifyWait",
    "Stat", "Fstat", "SmpUser", "SmpUserLocal", "Getdents64",
    "Rmdir", "Unlink", "Pipe", "SpawnIo", "SpawnTraced", "SpawnStart", "PtyOpen", "TtyGetwinsize", "TtySetwinsize",
    "TtyAttach",
    "WaitNohang", "WaitAny", "GroupKill", "Kill", "Nanosleep", "ClockGettime", "ClockSettime", "Rename",
    "Ftruncate", "Link", "Utimensat", "Statfs", "Chmod", "Fchmod", "Unlinkat", "Symlinkat", "Fcntl", "WriteNow", "ReadNow", "FileStart",
    "GetRandom", "Openat", "Mkdirat", "SysfsRegister",
    "PcmPlay", "PcmOpen", "PcmWrite", "PcmStatus", "PcmClose", "ShmCreate", "ResolverServe", "ResolverAttach", "ResolverNarrow", "WifiServe", "WifiAttach", "RadioCheck",
    "ServiceServe", "ServiceHandover", "ServiceConnect", "ServiceNarrow",
    "BlockKeyInstall", "BlockKeyWipe", "BlockHeaderRead", "BlockHeaderWrite", "BlockSetupFinish", "SetupAnswers", "ProfStart", "ProfStop", "ProfDrain",
    "Reboot", "BootProgress", "TraceRead", "TraceAttach", "TraceDetach", "PanicTest", "JobCreate", "JobKill", "JobList", "JobSetLimits", "JobOpen", "ProcessAncestry", "HomeKeyLoad",
    "VmCreate", "VcpuCreate", "VmMap", "VmDestroy",
    "VcpuRun", "VcpuRegs", "VcpuInject", "VmTimer", "VcpuStart", "VcpuWait", "VmIpi", "VmIdle", "VcpuIrq",
    "PagerServe", "PagerFaults", "PagerGrants", "ObjectMake", "ObjectNext", "ObjectSupply",
    "ObjectReserve", "ObjectClean", "ObjectCleanDone", "ObjectEvict", "ObjectRevoke", "ObjectRefuse",
    "ObjectDirty", "ObjectMap", "FaultRecover",
}


def _compile(compiler, tmp_path, src, name, extra=()):
    path = tmp_path / f"{name}.ritz"
    path.write_text(src)
    return _compile_file(compiler, tmp_path, path, name, extra)


def _compile_file(compiler, tmp_path, path, name, extra=()):
    ll = tmp_path / f"{name}_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{KERNEL_SRC}:{HARLAND}:{tmp_path}")
    if compiler == "ritz0":
        proc = run_ritz0([str(path), "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
    else:
        binary = RITZ1_BUILD / compiler
        # Never skip: the gate builds both ritz1 binaries before pytest.
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary), str(path), "-o", str(ll)], cwd=tmp_path,
                              env=env, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0 and ll.exists(), \
        f"{compiler} rejected {name}:\n{proc.stdout}{proc.stderr}"
    return ll


def _run(compiler, tmp_path, src, modules):
    """Compile `src` and each harland module (own object each, as a build does), link, run."""
    objs = []
    for mod in modules:
        # ritzlib.* (e.g. ritzlib.fmt.digits, which serial.ritz imports) lives
        # under the ritz tree, boot_abi.* in harland's boot_abi package;
        # every other module is a harland kernel module.
        if mod.startswith("ritzlib."):
            path = RITZ_ROOT / (mod.replace(".", "/") + ".ritz")
        elif mod.startswith("boot_abi."):
            path = BOOT_ABI_SRC / (mod.removeprefix("boot_abi.").replace(".", "/") + ".ritz")
        else:
            path = KERNEL_SRC / (mod.replace(".", "/") + ".ritz")
        extra = ("--no-runtime",) if compiler == "ritz0" else ()
        # From its own place, where its importers find it: a copy is another
        # file, whose types over its private names are its own (§15.3).
        objs.append(str(_compile_file(compiler, tmp_path, path, mod.replace(".", "_"), extra)))
    # A program with its own cpu_index stub (the PMM tests drive the CPU) keeps it.
    hooked = src if "fn cpu_index" in src else src + CPU_HOOKS
    objs.insert(0, str(_compile(compiler, tmp_path, hooked, "t")))
    if compiler != "ritz0":
        objs.insert(0, str(RITZ_START))
    exe = tmp_path / f"t_{compiler}"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                           "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler}: link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


# --- the enum is the ABI -------------------------------------------------------

def _abi_program():
    checks = "\n".join(
        f"    if Syscall.{name} as u64 != {num}\n        return {i + 1}"
        for i, (name, num) in enumerate(_abi().items()))
    return f"""\
import ritzlib.option
import syscall.numbers

fn main() -> i32
{checks}
    0
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_syscall_enum_discriminants_are_the_abi(compiler, tmp_path):
    rc = _run(compiler, tmp_path, _abi_program(), ["syscall.numbers"])
    names = list(_abi())
    assert rc == 0, f"{compiler}: Syscall.{names[rc - 1]} is not {_abi()[names[rc - 1]]}" \
        if 0 < rc <= len(names) else f"{compiler}: exit {rc}"


# A native number is group << 8 | index, index from 1. These groups are the
# ones the enum declares.
SYSCALL_GROUPS = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15}


def test_syscall_enum_is_native_grouped():
    """Every discriminant is a native syscall, and numbers.ritz is not a second table."""
    abi = _abi()
    assert len(abi) == 180, len(abi)
    for name, n in abi.items():
        index = n & 0xFF
        group = n >> 8
        assert n >= 0x100 and 1 <= index < 64 and group in SYSCALL_GROUPS, (name, hex(n))
        assert n == (group << 8) | index
    numbers = (KERNEL_SRC / "syscall" / "numbers.ritz").read_text()
    assert "pub enum Syscall" not in numbers
    assert "pub import ritzlib.harland.abi { Syscall }" in numbers


# --- the dispatch table ----------------------------------------------------------

DISPATCH = """\
import ritzlib.option
import syscall.errno
import syscall.numbers
import syscall.dispatch

fn h_sum(a: u64, b: u64, c: u64, d: u64) -> i64
    (a + b * 10 + c * 100 + d * 1000) as i64

fn h_seven(a: u64, b: u64, c: u64, d: u64) -> i64
    7

fn main() -> i32
    syscall_register(Syscall.Write, h_sum)
    syscall_register(Syscall.DebugPrint, h_sum)
    syscall_register(Syscall.Read, h_seven)
    # Nothing dispatched yet (#4768: the latency window's syscalls/echo).
    if syscall_count() != 0
        return 11
    # Registered: the handler runs with the caller's four arguments.
    # Write is 0x102, DebugPrint 0xF01, Read 0x101.
    if syscall_dispatch(0x102, 1, 2, 3, 4) != 4321
        return 1
    if syscall_dispatch(0xF01, 4, 3, 2, 1) != 1234
        return 2
    if syscall_dispatch(0x101, 0, 0, 0, 0) != 7
        return 3
    if not syscall_has_handler(0x102)
        return 4
    # Declared (Open, 0x103) but not registered by this program.
    if syscall_has_handler(0x103) or syscall_dispatch(0x103, 0, 0, 0, 0) != Errno.NoSys as i64
        return 5
    # Not a native syscall: group 0, a zero index, and a number past every group.
    if syscall_has_handler(5) or syscall_dispatch(5, 0, 0, 0, 0) != Errno.NoSys as i64
        return 6
    if syscall_has_handler(256) or syscall_dispatch(256, 0, 0, 0, 0) != Errno.NoSys as i64
        return 7
    if syscall_dispatch(0xFFFFFFFFFFFFFFFF, 0, 0, 0, 0) != Errno.NoSys as i64
        return 8
    if Errno.NoSys as i64 != -38
        return 9
    # Re-registering replaces the handler.
    syscall_register(Syscall.Read, h_sum)
    if syscall_dispatch(0x101, 1, 0, 0, 0) != 1
        return 10
    # Every dispatch above counted, NoSys ones included: 3 + 4 + 1.
    if syscall_count() != 8
        return 12
    # Only what is marked is local. 0 and 256 are not native syscalls, and
    # Write stays unmarked.
    if syscall_is_local(0)
        return 13
    syscall_mark_local(Syscall.Read)
    if not syscall_is_local(0x101) or syscall_is_local(0x102) or syscall_is_local(256)
        return 14
    0
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_dispatch_table(compiler, tmp_path):
    assert _run(compiler, tmp_path, DISPATCH, ["syscall.errno", "syscall.numbers", "syscall.dispatch", "proc.table", "proc.job",
                                                  "proc.runclock", "arch.x86_64.tsc_calc"]) == 0


# --- the net calls before a driver or service exists ---------------
#
# NetInfo, NetAttach and NetPublish reach the cap table, the shm objects and
# the wait set, so syscall/runtime/net.ritz does not link
# into a host program alone. Their NoDev answers are boot-tested instead:
# net-attach calls NetAttach before a service registers, and net-info's
# stub calls NetInfo before the first publish and after the snapshot is
# invalidated (postinit.ritz).


# --- the kernel's use of it ------------------------------------------------------

@pytest.mark.integration
def test_syscall_handler_cc_at_most_15(tmp_path):
    out = tmp_path / "m.json"
    proc = subprocess.run([sys.executable, str(METRICS), "--json", str(out),
                           str(ENTRY)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    fns = [f for f in json.loads(out.read_text())["functions"] if f["name"] == "syscall_handler"]
    assert len(fns) == 1, fns
    assert fns[0]["complexity"] <= 15, f"syscall_handler CC {fns[0]['complexity']}"


def test_kernel_registers_every_dispatched_syscall():
    src = ENTRY.read_text()
    regs = re.findall(r"^\s+syscall_register\(Syscall\.(\w+),\s*(\w+)\)", src, re.M)
    names = [n for n, _ in regs]
    assert len(names) == len(set(names)), f"registered twice: {names}"
    assert set(names) == DISPATCHED
    assert not re.search(r"\brax == SYS_", src), "the `if rax ==` ladder is back"


@pytest.mark.integration
def test_syscall_init_fills_the_table(tmp_path):
    """syscall/runtime/entry.ritz compiles as `rz build harland` does, and
    syscall_init (run before any user program) fills the table: without it every
    syscall is ENOSYS."""
    out = tmp_path / "entry.ll"
    proc = subprocess.run(
        [sys.executable, str(RITZ0_DIR / "ritz0.py"), str(ENTRY), "-o", str(out),
         "--no-runtime", "--project-root", str(HARLAND), "--sources", '["kernel/src"]',
         "--target", "x86_64-none-elf", *harland_deps_args()],
        capture_output=True, text=True, cwd=RITZ0_DIR, timeout=300,
        env=dict(os.environ, RITZ_PATH=str(RITZ_ROOT)))
    assert proc.returncode == 0 and out.exists(), proc.stdout + proc.stderr
    ir = out.read_text()
    m = re.search(test_ir.define("syscall_init") + r'.*?^}', ir, re.M | re.S)
    assert m, "no definition of syscall_init"
    assert re.search(test_ir.symbol("syscall_table_init") + r'\(', m.group(0)), m.group(0)


# --- one ABI: ritzlib's harland numbers are the kernel's -----------

RITZLIB_SYS = RITZ_ROOT / "ritzlib" / "sys.ritz"


ABI_RITZ = RITZ_ROOT / "ritzlib" / "harland" / "abi.ritz"


def _parse_syscall_enum(src):
    """{variant: number} from `pub enum Syscall: u64` in `src`."""
    m = re.search(r"^pub enum Syscall: u64\n((?:[ \t]+.*\n|[ \t]*\n|#.*\n)+)", src, re.M)
    assert m, "no `pub enum Syscall: u64`"
    found = re.findall(r"^\s+(\w+)\s*=\s*(0x[0-9A-Fa-f]+|\d+)\s*$", m.group(1), re.M)
    return {k: int(v, 0) for k, v in found}


def _abi():
    """The native syscall numbers, from ritzlib.harland.abi."""
    return _parse_syscall_enum(ABI_RITZ.read_text())


def _kernel_enum():
    """{variant: number}. The kernel re-exports ritzlib.harland.abi."""
    return _abi()


def _ritzlib_harland_numbers(src):
    """{SYS_NAME: number} for every `const SYS_*` a harland build of ritzlib sees:
    those under `[[target_os = "harland"]]` and those with no target attribute."""
    nums = {}
    attr = None
    for line in src.splitlines():
        a = re.match(r'^\[\[target_os\s*=\s*"(\w+)"\]\]', line)
        if a:
            attr = a.group(1)
            continue
        # Any other attribute (`[[target_arch = "x86_64"]]`)
        # does not change which OS the following const is gated to.
        if line.strip().startswith("[[") and line.strip().endswith("]]"):
            continue
        c = re.match(
            r"^(?:pub\s+)?const\s+(SYS_\w+)\s*:\s*\w+\s*=\s*(0x[0-9A-Fa-f]+|\d+)", line)
        if c and attr in (None, "harland"):
            assert c.group(1) not in nums, f"ritzlib declares {c.group(1)} twice for harland"
            nums[c.group(1)] = int(c.group(2), 0)
        if line.strip() and not line.startswith("#"):
            attr = None
    return nums


def _variant(sys_name):
    """SYS_SPAWN_ARGS -> SpawnArgs: the Syscall variant a ritzlib constant names.

    A constant whose variant spells a word in CamelCase (SYS_GETRANDOM ->
    GetRandom, the Linux call's own spelling) matches case-insensitively.
    """
    words = sys_name[len("SYS_"):].split("_")
    guess = "".join(w.capitalize() for w in words)
    enum = _kernel_enum()
    if guess in enum:
        return guess
    key = "".join(words).lower()
    for name in enum:
        if name.lower() == key:
            return name
    return guess


def test_ritzlib_harland_numbers_match_kernel():
    """ritzlib/sys.ritz can't import a kernel module, so its harland block keeps
    its own SYS_* constants; this diff is what keeps them from drifting. Each one
    names a Syscall variant with the same number, and so is dispatched."""
    kernel = _kernel_enum()
    lib = _ritzlib_harland_numbers(RITZLIB_SYS.read_text())
    # Not vacuous: the parser sees the shared, the platform-split and the
    # harland-only constants.
    assert {"SYS_READ", "SYS_WRITE", "SYS_EXIT", "SYS_MMAP", "SYS_INPUT_READ"} <= set(lib), lib
    wrong = {n: (v, kernel.get(_variant(n))) for n, v in lib.items() if kernel.get(_variant(n)) != v}
    assert not wrong, "ritzlib SYS_* (value, kernel Syscall value) disagree: " + repr(wrong)


def test_ritzlib_diff_sees_a_drifted_number():
    """The diff's parser on a ritzlib that disagrees with the kernel: a harland
    constant is picked up (and a Linux one is not), so a wrong number shows."""
    src = ('[[target_os = "linux"]]\nconst SYS_MMAP: i64 = 9\n'
           '[[target_os = "harland"]]\nconst SYS_MMAP: i64 = 10\n'
           'const SYS_READ: i64 = 0\n')
    assert _ritzlib_harland_numbers(src) == {"SYS_MMAP": 10, "SYS_READ": 0}
    assert _kernel_enum()[_variant("SYS_MMAP")] != 10


def test_every_declared_syscall_is_dispatched():
    """No declared-but-undispatched syscalls: a user program can only name a
    number the kernel has a handler for (anything else answers ENOSYS)."""
    src = ENTRY.read_text()
    registered = set(re.findall(r"^\s+syscall_register\(Syscall\.(\w+),", src, re.M))
    assert set(_kernel_enum()) == registered, \
        f"declared, not dispatched: {sorted(set(_kernel_enum()) - registered)}"


# docs/SMP_USER.md §2 "Which syscalls run on the AP": exactly
# these may run on an AP. A new entry needs the doc's row-by-row reason.
SYS_LOCAL_ALLOWLIST = {
    "Getpid", "Yield", "ShmWait", "ShmNotify", "DrvIrqWait", "DrvNotifyWait",
    "CapInfo", "CapCheck", "CapDerive", "Mmap", "Munmap", "DebugPrint", "Smp",
    "SmpUserLocal", "GetRandom", "NetPublishAsync", "VcpuRun", "VmTimer", "VcpuStart",
    "VcpuWait", "ClockGettime", "DeviceFreeze", "Poll", "FbEpoch", "FbPresent",
    "PagerFaults", "ObjectSupply", "ObjectReserve", "ObjectCleanDone", "ObjectRefuse",
    "ObjectDirty", "ObjectClean", "ObjectEvict", "ObjectRevoke", "FaultRecover",
}


def test_sys_local_is_the_documented_allowlist():
    src = ENTRY.read_text()
    marked = re.findall(r"^\s+syscall_mark_local\(Syscall\.(\w+)\)", src, re.M)
    assert len(marked) == len(set(marked)), marked
    assert set(marked) == SYS_LOCAL_ALLOWLIST
    doc = (HARLAND / "docs" / "SMP_USER.md").read_text()
    table = doc[doc.index("| Runs locally on an AP (`SYS_LOCAL`)"):doc.index("Everything else is forwarded")]
    for name in SYS_LOCAL_ALLOWLIST:
        assert name in table, name
    # Smp is marked where its handler is registered, before syscall_init.
    smp = src[src.index("pub fn syscall_register_smp_test()"):]
    assert "syscall_mark_local(Syscall.Smp)" in smp.split("\n\n", 1)[0]


def test_no_second_kernel_syscall_table():
    """The dead arch/x86_64/syscall.ritz (SYS_MMAP = 10 against numbers.ritz's 9)
    is gone, and nothing points readers at it."""
    assert not (KERNEL_SRC / "arch" / "x86_64" / "syscall.ritz").exists()
    # harland has one build system: the old build.py is gone too.
    assert not (HARLAND / "build.py").exists()
    program = (HARLAND / "kernel" / "user_program.s").read_text()
    assert "arch/x86_64/syscall.ritz" not in program


# --- indium user programs speak the same ABI ----------------------

# Indium's own programs, and harland's Tier-1 fixtures.
USER_DIRS = (RITZ_ROOT.parent / "indium" / "src", RITZ_ROOT.parent / "harland" / "tier1" / "src")
TIER1 = RITZ_ROOT.parent / "harland" / "tier1"


def _user_programs():
    return sorted(p for d in USER_DIRS for p in d.glob("*.ritz"))


def _indium_drift():
    """{file: {SYS_NAME: (value, kernel value)}} for every `const SYS_*` an indium
    user program declares for harland (harland-targeted or untargeted) whose
    number is not the kernel's. Linux branches ([[target_os = "linux"]]) are
    another ABI and are skipped."""
    kernel = _kernel_enum()
    drift = {}
    for path in _user_programs():
        nums = _ritzlib_harland_numbers(path.read_text())
        wrong = {n: (v, kernel.get(_variant(n))) for n, v in nums.items()
                 if kernel.get(_variant(n)) != v}
        if wrong:
            drift[path.name] = wrong
    return drift


def test_indium_user_sys_numbers_match_kernel():
    """Every SYS_* number an indium user program declares for harland is the
    kernel's `enum Syscall` number: a private table can't send Yield as Spawn."""
    scanned = {p.name: _ritzlib_harland_numbers(p.read_text()) for p in _user_programs()}
    # Not vacuous: the scan reaches the programs that still declare numbers.
    # tool_io takes SYS_MKDIR and the sys_open wrapper from
    # ritzlib.sys; minimal_syscall, freestanding, still carries its own.
    assert scanned["tool_io.ritz"] == {}, scanned
    assert scanned["minimal_syscall.ritz"] == {"SYS_EXIT": 513}, scanned
    drift = _indium_drift()
    assert not drift, "indium SYS_* (value, kernel Syscall value) disagree: " + repr(drift)


def test_portable_getpid_takes_its_syscalls_from_ritzlib():
    """portable_getpid is harland-only: it uses ritzlib.sys's wrappers, which the
    #2122 diff pins to the kernel, rather than its own table, and its bin is
    built for target_os harland so ritzlib selects the harland numbers."""
    src = (TIER1 / "src" / "portable_getpid.ritz").read_text()
    assert not re.search(r"^\s*(?:pub\s+)?const\s+SYS_", src, re.M), "private SYS_* table is back"
    m = re.search(r"^import ritzlib\.sys \{([^}]*)\}", src, re.M)
    assert m and {"sys_write", "sys_exit", "sys_yield", "sys_getpid"} <= \
        set(re.findall(r"\w+", m.group(1))), "portable_getpid doesn't import ritzlib.sys's wrappers"
    toml = (TIER1 / "ritz.toml").read_text()
    b = re.search(r'^name = "portable_getpid"\n((?:(?!\[).*\n)*)', toml, re.M)
    assert b and re.search(r'^target_os = "harland"$', b.group(1), re.M), b and b.group(1)
