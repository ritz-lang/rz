"""The Harland kernel image holds no VEX or EVEX instruction.

The kernel and its loaders run with AVX off (XCR0 is set per process, not
for the kernel's own code), and the image must boot on any x86-64-v2 CPU,
TCG's qemu64 included. One stray `vxorps` in vm_alloc made every lx boot
take #UD there.

harland/tools/check_no_avx.py reads a linked binary's encodings: any
instruction whose opcode starts with a VEX (C4/C5) or EVEX (62) prefix is
refused, so AVX, AVX-512, the %k mask ops and the VEX-encoded BMI integer
ops (andn, shlx, ...) are all caught, while VMX/SVM's `vm*` mnemonics,
which are not VEX, pass. indium/tools/build_os.sh runs it on every
compiler's staged image, so no boot test consumes one that fails it.

The checker is tested here on code clang assembles, and on the kernel
`./rz build harland` produces.
"""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
BUILD = ROOT / "projects" / "harland" / "build" / "debug"
CHECKER = ROOT / "projects" / "harland" / "tools" / "check_no_avx.py"


@pytest.fixture(scope="module")
def checker():
    spec = importlib.util.spec_from_file_location("harland_check_no_avx", CHECKER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# What a kernel may hold: SSE (with and without a 66/F3/REX prefix), VMX
# and SVM, a segment-prefixed and a locked instruction.
CLEAN = """
    movups %xmm0, (%rax)
    xorps %xmm1, %xmm1
    pxor %xmm8, %xmm9
    movq %fs:0x28, %rax
    lock cmpxchgq %rcx, (%rdx)
    vmread %rax, %rcx
    vmwrite %rdx, %rax
    vmresume
    vmrun
    vmload
    vmsave
    clgi
    stgi
    ret
"""

# One instruction per encoding the checker must refuse.
VEX_FORMS = {
    "vex2_xmm": "vxorps %xmm0, %xmm0, %xmm0",
    "vex3_ymm": "vmovups %ymm0, 0x30(%r13)",
    "vex_mask_op": "kmovw %k1, %eax",
    "vex_bmi1": "andn %rax, %rbx, %rcx",
    "vex_bmi2": "shlx %rax, %rbx, %rcx",
    "evex_zmm": "vpaddd %zmm0, %zmm1, %zmm2",
    "evex_xmm16": "vmovdqu64 %xmm16, (%rax)",
    "vex_after_segment": "vmovups %fs:(%rax), %xmm0",
    "evex_after_segment": "vmovdqu64 %gs:(%rax), %zmm3",
}


def _assemble(tmp_path: Path, name: str, body: str) -> Path:
    src = tmp_path / f"{name}.s"
    src.write_text(f"    .text\n    .globl {name}\n{name}:\n{body}\n")
    obj = tmp_path / f"{name}.o"
    subprocess.run(["clang", "--target=x86_64-none-elf", "-c", str(src), "-o", str(obj)],
                   check=True, capture_output=True)
    return obj


def _check(checker, path: Path) -> dict:
    return checker.vex_functions(checker.disassemble(str(path)))


@pytest.mark.integration
def test_sse_vmx_and_svm_pass(checker, tmp_path):
    assert _check(checker, _assemble(tmp_path, "clean", CLEAN)) == {}


@pytest.mark.integration
@pytest.mark.parametrize("form", sorted(VEX_FORMS))
def test_each_vex_and_evex_form_is_refused(checker, tmp_path, form):
    obj = _assemble(tmp_path, form, CLEAN + "    " + VEX_FORMS[form] + "\n")
    found = _check(checker, obj)
    assert list(found) == [form], found
    assert len(found[form]) == 1, found


@pytest.mark.integration
def test_the_cli_exits_1_naming_the_function(checker, tmp_path):
    good = _assemble(tmp_path, "good", CLEAN)
    bad = _assemble(tmp_path, "vm_alloc", "    vxorps %xmm0, %xmm0, %xmm0\n    ret\n")
    r = subprocess.run(["python3", "-I", str(CHECKER), str(good), str(bad)],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "vm_alloc" in r.stdout and "vxorps" in r.stdout
    assert str(good) not in r.stdout.split("FAIL", 1)[1]


@pytest.mark.integration
def test_the_cli_exits_2_on_an_unreadable_binary(tmp_path):
    r = subprocess.run(["python3", "-I", str(CHECKER), str(tmp_path / "missing.elf")],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 2, r.stdout + r.stderr


@pytest.mark.integration
def test_kernel_and_loaders_have_no_vex_instruction(checker):
    # `rz build` is incremental: a no-op when the image is current.
    subprocess.run([str(ROOT / "rz"), "build", "harland"], cwd=ROOT, check=True,
                   capture_output=True)
    if shutil.which("objdump") is None:
        pytest.skip("no objdump")
    for binary in ("harland.elf", "BOOTX64.EFI", "HWINV.EFI"):
        found = _check(checker, BUILD / binary)
        assert not found, f"VEX in {binary}: {sorted(found)[:10]}"
