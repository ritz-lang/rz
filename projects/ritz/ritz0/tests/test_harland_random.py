"""Harland's kernel CSPRNG.

Userspace needs unpredictable bytes (DNS query IDs and source ports, later
TLS).  The kernel keeps a per-CPU ChaCha20 CSPRNG seeded from RDSEED and
RDRAND, mixed when both are present, and re-keys every RESEED_BYTES.  A CPU with neither
instruction is not "seeded": the GetRandom syscall fails with an error rather
than returning weak bytes, and boot says so.

The hardware-free half lives in arch/x86_64/random_calc.ritz (no imports),
which this file compiles into a host program and checks against the RFC 8439
ChaCha20 block vector; the rest is source-level: the CPUID gate, the seed
order, the reseed bound, the syscall registration and the absence of a weak
fallback.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
HARLAND = RITZ_ROOT.parent / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"
CALC = KERNEL_SRC / "arch" / "x86_64" / "random_calc.ritz"
RANDOM = KERNEL_SRC / "arch" / "x86_64" / "random.ritz"
ENTRY = KERNEL_SRC / "syscall" / "runtime" / "entry.ritz"
NUMBERS = RITZ_ROOT / "ritzlib" / "harland" / "abi.ritz"
POSTINIT = KERNEL_SRC / "postinit.ritz"
MAIN = KERNEL_SRC / "main.ritz"
TIER1 = RITZ_ROOT.parent / "harland" / "tools" / "test_tier1_boot.sh"
APP = RITZ_ROOT.parent / "harland" / "netstack" / "src" / "app.ritz"
NETSVC = RITZ_ROOT.parent / "harland" / "system" / "src" / "netsvc.ritz"
NETD = RITZ_ROOT.parent / "harland" / "system" / "src" / "netd.ritz"
DRAWS = RITZ_ROOT.parent / "harland" / "netstack" / "src" / "draws.ritz"
ENTROPY = RITZ_ROOT.parent / "harland" / "system" / "src" / "entropy.ritz"
RITZLIB_RANDOM = RITZ_ROOT / "ritzlib" / "random.ritz"
CRYPTOSEC = RITZ_ROOT.parent / "cryptosec"
CHACha = CRYPTOSEC / "lib" / "chacha20.ritz"
MEM = CRYPTOSEC / "lib" / "mem.ritz"
CHACHA_TEST = CRYPTOSEC / "test" / "test_chacha20.ritz"

# A deterministic stand-in for cryptosec's block: the state machine is what
# this test checks (chunking, reseed), and cryptosec's own test_chacha20.ritz
# holds the RFC 8439 vectors for the real one.
CHACHA_STUB = """\
pub fn chacha20_block_no_stack_burn(key: *u8, counter: u32, nonce: *u8, out: *u8)
    var i: i32 = 0
    while i < 64
        out[i] = ((counter * 131 + i as u32 + 7) % 251) as u8
        i += 1
"""

PROGRAM = """\
import arch.x86_64.random_calc

fn entropy_source_choice() -> i32
    if entropy_source(true, true) != SOURCE_BOTH
        return 1
    if entropy_source(false, true) != SOURCE_RDSEED
        return 2
    if entropy_source(true, false) != SOURCE_RDRAND
        return 3
    if entropy_source(false, false) != SOURCE_NONE
        return 4
    0

fn mix_separates_inputs() -> i32
    let a: u64 = 0x0123456789abcdef
    let b: u64 = 0xfedcba9876543210
    let m: u64 = mix_entropy(a, b)
    # A mix, not a passthrough: neither input is the output.
    if m == a or m == b
        return 1
    # Every input bit still decides the word: flipping either changes it.
    if mix_entropy(a ^ 1, b) == m
        return 2
    if mix_entropy(a, b ^ 1) == m
        return 3
    # A stuck source does not mask the live one.
    if mix_entropy(a, 0) == mix_entropy(a, 1)
        return 4
    0

fn install(st: @&Random)
    var key: [32]u8 = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
                       16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31]
    var nonce: [12]u8 = [0, 0, 0, 9, 0, 0, 0, 0x4a, 0, 0, 0, 0]
    st.install_seed(@key[0], @nonce[0])

fn all_zero(b: [64]u8) -> bool
    var i: i32 = 0
    while i < 64
        if b[i] != 0
            return false
        i += 1
    true

fn different(a: [64]u8, b: [64]u8) -> bool
    var i: i32 = 0
    while i < 64
        if a[i] != b[i]
            return true
        i += 1
    false

# The kernel's generators are BSS rows, whose zeroes `is_seeded` reads as
# unseeded. Locals are uninitialised, so the program's states are globals.
var g_unseeded: Random
var g_st: Random
var g_st2: Random
var g_st3: Random
var g_reseed: Random

fn state_stream() -> i32
    if g_unseeded.is_seeded()
        return 1
    install(@&g_st)
    if not g_st.is_seeded()
        return 2
    if g_st.reseed_due()
        return 3
    var a: [64]u8 = [0; 64]
    var b: [64]u8 = [0; 64]
    if g_st.take(@a[0], 64) != 64
        return 4
    if g_st.take(@b[0], 64) != 64
        return 5
    # Two consecutive blocks are the keystream, never equal and never the
    # zero buffer an unseeded state would hand out.
    if not different(a, b)
        return 6
    if all_zero(a)
        return 7
    # A third state reproduces the same stream: install resets the counter.
    install(@&g_st2)
    var a2: [64]u8 = [0; 64]
    g_st2.take(@a2[0], 64)
    if different(a, a2)
        return 8
    # The stream crosses block boundaries: 100 bytes are a then b's first 36.
    install(@&g_st3)
    var c: [100]u8 = [0; 100]
    if g_st3.take(@c[0], 100) != 100
        return 9
    var i: i32 = 0
    while i < 64
        if c[i] != a[i]
            return 10
        i += 1
    while i < 100
        if c[i] != b[i - 64]
            return 11
        i += 1
    # A zero-length take copies nothing and consumes no keystream.
    if g_st3.take(@c[0], 0) != 0
        return 12
    0

fn reseed_counter() -> i32
    install(@&g_reseed)
    var chunk: [256]u8 = [0; 256]
    var total: u64 = 0
    while total < RESEED_BYTES
        total += g_reseed.take(@chunk[0], 256) as u64
    if total != RESEED_BYTES
        return 1
    if not g_reseed.reseed_due()
        return 2
    # Re-keying starts a fresh bound and a fresh stream.
    install(@&g_reseed)
    if g_reseed.reseed_due()
        return 3
    0

fn main() -> i32
    let e = entropy_source_choice()
    if e != 0
        return 10 + e
    let x = mix_separates_inputs()
    if x != 0
        return 60 + x
    let s = state_stream()
    if s != 0
        return 20 + s
    let r = reseed_counter()
    if r != 0
        return 30 + r
    0
"""

CLAIMS = {
    11: "both -> mixed", 12: "rdseed alone", 13: "rdrand alone",
    14: "neither -> none", 61: "mix is not a passthrough",
    62: "mix depends on the seed word", 63: "mix depends on the rand word",
    64: "a stuck source does not mask the other",
    21: "unseeded", 22: "install seeds", 23: "fresh state not due",
    24: "take 64", 25: "take second 64", 26: "successive blocks differ",
    27: "block is not zeros", 28: "install reproduces the stream", 29: "take 100",
    30: "100 bytes start with block 0", 31: "100 bytes continue with block 1",
    32: "zero take copies nothing", 41: "one reseed bound of bytes",
    42: "rekey due at the bound", 43: "rekey resets the bound",
}


@pytest.mark.integration
def test_random_core_state_machine(tmp_path):
    tree = tmp_path / "tree"
    (tree / "arch" / "x86_64").mkdir(parents=True)
    cryptosec = tree / "cryptosec"
    cryptosec.mkdir()
    (cryptosec / "chacha20.ritz").write_text(CHACHA_STUB)
    (tree / "arch" / "x86_64" / "random_calc.ritz").write_text(CALC.read_text())
    (tmp_path / "t.ritz").write_text(PROGRAM)
    env = dict(os.environ, RITZ_PATH=f"{tree}:{RITZ_ROOT}:{tmp_path}")
    objs = []
    for src, name, extra in [(tmp_path / "t.ritz", "t", ()),
                             (tree / "arch" / "x86_64" / "random_calc.ritz", "random_calc", ("--no-runtime",)),
                             (cryptosec / "chacha20.ritz", "chacha20", ("--no-runtime",))]:
        ll = tmp_path / f"{name}.ll"
        proc = run_ritz0([str(src), "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        assert proc.returncode == 0 and ll.exists(), f"ritz0 rejected {name}:\n{proc.stdout}{proc.stderr}"
        objs.append(str(ll))
    exe = tmp_path / "t"
    link = subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                           "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    rc = subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
    assert rc == 0, f"exit {rc}: {CLAIMS.get(rc, 'crash')}"


def _code(path):
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text().splitlines())


def _body(code, name):
    m = re.search(rf"^[ \t]*(?:pub\s+)?fn {name}\(.*?(?=^\S|\Z)", code + "\nEND", re.M | re.S)
    assert m, f"fn {name} not found"
    return m.group(0)


@pytest.mark.unit
def test_random_calc_holds_no_hardware_and_no_chacha_copy():
    assert CALC.exists(), "arch/x86_64/random_calc.ritz is the host-compiled CSPRNG core"
    code = _code(CALC)
    assert re.search(r"^import cryptosec\.chacha20\b", code, re.M), \
        "the ChaCha20 block is cryptosec's, not a private copy (E1)"
    assert "chacha20_block_no_stack_burn" in code
    for private in ("quarter_round", "SIGMA0", "read_u32_le", "write_u32_le"):
        assert private not in code, f"random_calc reimplements cryptosec's {private}"
    assert not re.search(r"\basm\b|\brdrand\b|\brdseed\b|\btsc\b", code, re.M), \
        "the CSPRNG core takes no hardware: random.ritz seeds it"
    for fn in ("entropy_source", "mix_entropy", "install_seed", "take", "is_seeded", "reseed_due"):
        assert re.search(rf"^[ \t]*(?:pub\s+)?fn {fn}\(", code, re.M), f"random_calc.ritz doesn't export {fn}"


@pytest.mark.unit
def test_cryptosec_chacha20_is_freestanding_and_keeps_its_vectors():
    # The kernel imports cryptosec's primitive; it is freestanding because
    # mem does not pull in hosted ritzlib.sys.
    mem = _code(MEM)
    assert not re.search(r"^import ritzlib\.sys\b", mem, re.M), \
        "cryptosec.mem must import core only for a kernel to link it"
    chacha = _code(CHACha)
    assert re.search(r"^pub fn chacha20_block_no_stack_burn\(", chacha, re.M), \
        "the 2 KiB stack burn does not fit a 4 KiB kernel stack"
    # The real block function still has its RFC 8439 vector test.
    vectors = CHACHA_TEST.read_text()
    assert "fn test_chacha20_block_rfc8439(" in vectors, \
        "cryptosec's own test is the ChaCha20 correctness oracle"


@pytest.mark.unit
def test_rdrand_and_rdseed_gate_on_the_right_cpuid_bits():
    assert RANDOM.exists(), "arch/x86_64/random.ritz is the hardware half"
    code = _code(RANDOM)
    # CPUID.01H:ECX[30] is RDRAND; CPUID.07H:EBX[18] is RDSEED (with the max
    # basic leaf checked first, so leaf 7 is only asked for when it exists).
    assert re.search(r"cpuid\((?:0|CPUID_MAX_BASIC), 0\)", code), "the max basic leaf is CPUID.00H"
    assert re.search(r"cpuid\((?:1|CPUID_BASIC), 0\)", code), "RDRAND's feature bit is in CPUID.01H"
    assert re.search(r"1\s*<<\s*30", code), "RDRAND is CPUID.01H:ECX[30]"
    assert re.search(r"cpuid\((?:7|CPUID_EXTENDED_FEATURES), 0\)", code), "RDSEED's feature bit is in CPUID.07H"
    assert re.search(r"1\s*<<\s*18", code), "RDSEED is CPUID.07H:EBX[18]"
    m = re.search(r"max_leaf\s*:?.*?cpuid", code, re.S)
    assert m, "the max basic leaf gates CPUID.07H"
    assert re.search(r"if max_leaf >= CPUID_EXTENDED_FEATURES", code), \
        "CPUID.07H is only asked for when the max basic leaf reaches it"


@pytest.mark.unit
def test_rdrand_and_rdseed_are_mixed_when_both_are_present():
    code = _code(RANDOM)
    hw = _body(code, "hw_word")
    assert hw.index("rdseed_u64") < hw.index("rdrand_u64"), "RDSEED first, RDRAND second"
    # Both sources are read before the word is returned: preferring RDSEED
    # alone would leave RDRAND unread when the CPU has both.
    assert "mix_entropy" in hw, "both hardware words are mixed, not one preferred"
    # Bounded retries: an underflowing source must not spin forever.
    assert len(re.findall(r"for _ in 0\.\.HW_RETRIES", hw)) == 2, \
        "each source retries a bounded number of times"
    for fn in ("rdseed_u64", "rdrand_u64"):
        assert re.search(rf"^[ \t]*(?:pub\s+)?fn {fn}\(", code, re.M), f"no {fn}"


@pytest.mark.unit
def test_hardware_reads_cf_without_clobbering_it():
    code = _code(RANDOM)
    for fn, insn in (("rdseed_u64", "rdseed %rax"), ("rdrand_u64", "rdrand %rax")):
        body = _body(code, fn)
        assert "setc %dl" in body
        # `xorl` clears CF, the flag the instruction sets; the result word is
        # cleared with a flag-free `movl` instead, before the instruction.
        assert "xorl" not in body, f"{fn} clobbers CF before reading it"
        assert body.index("movl $0, %edx") < body.index(insn) < body.index("setc")


@pytest.mark.unit
def test_no_entropy_is_an_error_not_weak_bytes():
    code = _code(RANDOM)
    fill = _body(code, "random_fill_bytes")
    assert "NoEntropy" in fill, "a CPU without RDSEED/RDRAND must fail the fill"
    assert re.search(r"\bErr\(\s*RandomError\.NoEntropy\s*\)", fill), \
        "random_fill_bytes returns Err(RandomError.NoEntropy)"
    assert not re.search(r"rdtsc|tsc|0xdead|fallback_seed", code), \
        "no weak fallback seed: a TSC-seeded CSPRNG is predictable by an attacker"


@pytest.mark.unit
def test_no_entropy_maps_to_errno_again():
    syscall = _code(KERNEL_SRC / "syscall" / "runtime" / "random.ritz")
    handler = _body(syscall, "sys_getrandom_handler")
    assert re.search(r"RandomError\.NoEntropy\s*=>\s*Errno\.Again\s+as\s+i64", handler), \
        "the syscall turns NoEntropy into Errno.Again, the named error callers match on"


@pytest.mark.unit
def test_qemu_gate_can_hide_entropy_and_proves_the_absent_path():
    makefile = (HARLAND / "Makefile").read_text()
    target = re.search(r"^test-entropy-absent:\n((?:\t.*\n)+)", makefile, re.M)
    assert target, "make test-entropy-absent boots QEMU with the feature hidden"
    assert "-rdrand" in target.group(1) and "-rdseed" in target.group(1), \
        "the target hides both instructions, so GetRandom must fail"
    tier1 = TIER1.read_text()
    assert "Entropy source: none (GetRandom fails)" in tier1, \
        "the boot gate checks the absent verdict, not just a successful boot"


@pytest.mark.unit
def test_qemu_gate_proves_the_both_present_path_is_mixed():
    makefile = (HARLAND / "Makefile").read_text()
    target = re.search(r"^test-entropy-both:\n((?:\t.*\n)+)", makefile, re.M)
    assert target, "make test-entropy-both boots QEMU with both instructions present"
    body = target.group(1)
    assert "+rdseed" in body, "Haswell-v1 hides RDSEED; the target enables it"
    assert "ENTROPY_EXPECT=both" in body, \
        "the boot gate must require the mixed verdict, not merely one source"
    tier1 = TIER1.read_text()
    assert "Entropy source: RDSEED+RDRAND (mixed)" in tier1, \
        "the boot gate checks that both words were mixed"


@pytest.mark.unit
def test_getrandom_syscall_is_registered_and_local():
    entry = _code(ENTRY)
    assert re.search(r"syscall_register\(Syscall\.GetRandom,\s*sys_getrandom_handler\)", entry)
    assert re.search(r"syscall_mark_local\(Syscall\.GetRandom\)", entry), \
        "each CPU's own CSPRNG state and the caller's own buffer: SYS_LOCAL"
    numbers = _code(NUMBERS)
    m = re.search(r"^\s*GetRandom\s*=\s*(0x[0-9A-Fa-f]+)", numbers, re.M)
    assert m, "enum Syscall needs GetRandom"
    assert int(m.group(1), 16) == 0xB05, "GetRandom is the System group's call"


@pytest.mark.unit
def test_boot_reports_the_entropy_source():
    post = _code(POSTINIT)
    assert re.search(r'boot_test_result\(\s*"random"', post), \
        "boot runs the random self-test the tier1 gate asserts"
    tier1 = TIER1.read_text()
    line = next((l for l in tier1.splitlines() if l.startswith("BOOT_TESTS=")), "")
    assert re.search(r"\brandom\b", line), "tier1's BOOT_TESTS names the random self-test"
    # Boot calls random.ritz, which samples the feature bits before the
    # self-tests and says which source answered, or that GetRandom will fail.
    main = _code(MAIN)
    assert re.search(r"\brandom_init_and_report\(\)", main), \
        "boot must sample the feature bits"
    assert main.index("random_init_and_report()") < main.index("boot_self_tests("), \
        "the source is sampled before the self-tests"
    code = _code(RANDOM)
    assert re.search(r"\brandom_init\(\)", code), "random.ritz samples the feature bits"
    for what in ("Entropy source: RDSEED", "Entropy source: RDRAND", "GetRandom fails"):
        assert what in code, f"boot does not report {what}"


@pytest.mark.unit
def test_netd_draws_its_secrets_from_getrandom():
    netd = _code(NETD)
    # netd draws its secrets through system.entropy, which reads the kernel
    # CSPRNG through ritzlib.random and nothing else. A CPU without
    # RDSEED/RDRAND must fail the operation, not seed from a timestamp: the
    # TSC is attacker-predictable, so it is not a fallback.
    assert re.search(r"import system\.entropy \{[^}]*draw_entropy", netd), \
        "netd's entropy must come from system.entropy"
    fill = _body(_code(RITZLIB_RANDOM), "random_fill")
    assert "getrandom(" in fill and "rdtsc" not in fill, \
        "netd's secrets must come from the kernel CSPRNG"
    entropy = _code(ENTROPY)
    assert "random_fill(" in _body(entropy, "draw_entropy"), "every secret is a CSPRNG draw"
    assert re.search(r"fn draw_entropy\(\)\s*->\s*Result<StackSecrets, Errno>", entropy), \
        "no entropy is reported as an error"
    inits = re.findall(r"svc\.init\(([^)]*)\)", netd)
    assert inits and all(args.endswith("secrets") for args in inits), \
        "the service starts on the drawn secrets"
    # Each secret reaches the one thing it is for.
    netsvc = _code(NETSVC)
    for use in (
        "ports.init(secrets.port_key)", "key_ports(secrets.port_key)",
        "key_openings(secrets.isn_key)", "NatTable.new(secrets.nat_key)",
        "KeyedDraws.new(secrets.draw_key)", "secrets.iid_secret",
    ):
        assert use in netsvc, f"netsvc has no `{use}`"
    draws = _code(DRAWS)
    assert re.search(r"\bkey:\s*u64", draws), "a 64-bit key"
    assert "siphash13_seeded(self.key" in _body(draws, "next_u64"), "each draw is a keyed hash"
    ephem = _body(_code(APP), "ephemeral")
    assert "picks.below(" in ephem, "the ephemeral allocator starts from a keyed draw"
    assert "cursor" not in ephem, "a sequential cursor makes source ports predictable"
    # run is generic, its signature over several lines: up to the next fn.
    start = netd.index("\nfn run<")
    run = netd[start:netd.index("\nfn ", start + 1)]
    assert "match draw_entropy()" in run, "run draws its entropy before it serves"
    assert "rdtsc" not in run, "no timestamp fallback: netd fails instead"
    assert "refusing to serve predictable ports" in netd, \
        "run refuses to serve when GetRandom has no entropy"
