"""COFF objects and the Win64 call ABI (../razm/DESIGN.md "UEFI").

A UEFI or Windows triple makes rllvm write an x86-64 COFF object, and every
call and definition in it uses the Win64 ABI; `win64cc` selects that ABI for
one function or call in an ELF module too. Win64 behaviour is proven by
running in hosted/win64_a.ll + win64_b.ll (test_corpus.py); these tests pin
the object format, the relocation set, the register and stack layout a PE
image cannot be run here to show, and the lld-link links.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from conftest import run

COFF = 'target triple = "x86_64-unknown-windows-gnu"\n'
ELF = 'target triple = "x86_64-unknown-linux-gnu"\n'
UEFI_FLAGS = ["--target=x86_64-unknown-windows-gnu", "-fshort-wchar",
              "-mno-red-zone", "-fno-stack-protector", "-ffreestanding"]
EXIT_UNSUPPORTED = 2


def tool(*names: str) -> str:
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    pytest.fail(f"none of {names} is installed")


READOBJ = tool("llvm-readobj", "llvm-readobj-21")
OBJDUMP = tool("llvm-objdump", "llvm-objdump-21")
LLD_LINK = tool("lld-link", "lld-link-21")


def compile_ll(rllvm_bin: str, tmp_path: Path, text: str, name: str = "m",
               flags: list[str] = UEFI_FLAGS) -> Path:
    src = tmp_path / f"{name}.ll"
    src.write_text(text)
    obj = tmp_path / f"{name}.obj"
    p = run([rllvm_bin, "-c", *flags, str(src), "-o", str(obj)])
    assert p.returncode == 0, p.stderr
    return obj


def clang_compile(tmp_path: Path, text: str, name: str) -> Path:
    src = tmp_path / f"{name}.ll"
    src.write_text(text)
    obj = tmp_path / f"{name}.clang.obj"
    p = run(["clang", "-c", *UEFI_FLAGS, str(src), "-o", str(obj)])
    assert p.returncode == 0, p.stderr
    return obj


def exits_unsupported(rllvm_bin: str, tmp_path: Path, text: str, flags=UEFI_FLAGS) -> str:
    src = tmp_path / "u.ll"
    src.write_text(text)
    p = run([rllvm_bin, "-c", *flags, str(src), "-o", str(tmp_path / "u.obj")])
    assert p.returncode == EXIT_UNSUPPORTED, p
    return p.stderr


def relocations(obj: Path) -> list[tuple[str, str, str]]:
    """(section, type, symbol) for every relocation, from llvm-readobj."""
    out = run([READOBJ, "--relocations", str(obj)]).stdout
    found, section = [], ""
    for line in out.splitlines():
        m = re.match(r"\s*Section \(\d+\) (\S+) \{", line)
        if m:
            section = m.group(1)
            continue
        m = re.match(r"\s*0x[0-9A-F]+ (IMAGE_REL_AMD64_\w+) (\S+)", line)
        if m:
            found.append((section, m.group(1), m.group(2)))
    return found


def body(obj: Path, fn: str) -> list[str]:
    """`fn`'s instructions, AT&T, without addresses or bytes."""
    out = run([OBJDUMP, "-d", "--no-show-raw-insn", str(obj)]).stdout
    lines, inside = [], False
    for line in out.splitlines():
        if re.match(r"^[0-9a-f]+ <", line):
            inside = line.endswith(f"<{fn}>:")
            continue
        if inside and "\t" in line:
            lines.append(" ".join(line.split("\t", 1)[1].split()))
    assert lines, f"{fn} not in {obj}"
    return lines


DATA = COFF + """
@ext = external global i64
@here = internal global i64 5
@ptr = global ptr @ext
@zero = global i64 0
@msg = private unnamed_addr constant [3 x i8] c"hi\\00"
declare i64 @callee(i64)

define i64 @f() {
entry:
  %a = load i64, ptr @ext
  %b = load i64, ptr @here
  %c = call i64 @callee(i64 %a)
  %d = load i8, ptr @msg
  %e = zext i8 %d to i64
  %s = add i64 %b, %c
  %t = add i64 %s, %e
  ret i64 %t
}
"""


def test_coff_object_relocations_are_rel32_and_addr64(rllvm_bin, tmp_path):
    # No GOT in a PE image: code reaches every symbol rip-relative (REL32),
    # and a pointer in data is ADDR64.
    rel = relocations(compile_ll(rllvm_bin, tmp_path, DATA))
    code = {(t, s) for sec, t, s in rel if sec == ".text"}
    data = {(t, s) for sec, t, s in rel if sec == ".data"}
    assert {t for t, _ in code} == {"IMAGE_REL_AMD64_REL32"}, rel
    assert ("IMAGE_REL_AMD64_REL32", "callee") in code
    assert ("IMAGE_REL_AMD64_REL32", "ext") in code
    assert data == {("IMAGE_REL_AMD64_ADDR64", "ext")}, rel


def test_coff_sections_follow_clang_names(rllvm_bin, tmp_path):
    out = run([READOBJ, "--sections", str(compile_ll(rllvm_bin, tmp_path, DATA))]).stdout
    names = re.findall(r"Name: (\S+) \(", out)
    assert set(names) == {".text", ".data", ".bss", ".rdata"}, names


def test_coff_comdat_function_gets_its_own_section(rllvm_bin, tmp_path):
    obj = compile_ll(rllvm_bin, tmp_path, COFF + """
$odr = comdat any
define linkonce_odr i64 @odr() comdat {
entry:
  ret i64 1
}
""")
    out = run([READOBJ, "--sections", "--symbols", str(obj)]).stdout
    assert "Name: .text$odr" in out
    assert "IMAGE_SCN_LNK_COMDAT" in out
    assert re.search(r"Name: odr\n\s*Value: 0\n\s*Section: \.text\$odr", out), out


@pytest.mark.parametrize("decl, name", [
    ("define weak void @w() {\nentry:\n  ret void\n}\n", "w"),
    # ritz1 writes every global of a UEFI module weak_odr.
    ("@g = weak_odr global i64 5\n", "g"),
])
def test_coff_weak_definition_is_a_weak_external(rllvm_bin, tmp_path, decl, name):
    # As clang writes it: the weak external `name`, searched as an alias of
    # `.weak.<name>.default.<first strong global>`.
    obj = compile_ll(rllvm_bin, tmp_path, COFF + decl + "define void @anchor() {\nentry:\n  ret void\n}\n")
    out = run([READOBJ, "--symbols", str(obj)]).stdout
    assert re.search(rf"Name: {name}\n\s*Value: 0\n\s*Section: IMAGE_SYM_UNDEFINED \(0\)\n"
                     r"(.*\n){2}\s*StorageClass: WeakExternal", out), out
    assert f"Name: .weak.{name}.default.anchor" in out, out


# --- the Win64 call ABI -----------------------------------------------------

SIX = """
define {cc}i64 @six(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e, i64 %f) {{
entry:
  %s1 = add i64 %a, %b
  %s2 = add i64 %s1, %c
  %s3 = add i64 %s2, %d
  %s4 = add i64 %s3, %e
  %s5 = add i64 %s4, %f
  ret i64 %s5
}}
"""


@pytest.mark.parametrize("module", ["coff", "win64cc"])
def test_win64_callee_takes_positions_and_shadow_stack(rllvm_bin, tmp_path, module):
    text = COFF + SIX.format(cc="") if module == "coff" else ELF + SIX.format(cc="win64cc ")
    flags = UEFI_FLAGS if module == "coff" else ["-fPIC"]
    code = body(compile_ll(rllvm_bin, tmp_path, text, flags=flags), "six")
    joined = "\n".join(code)
    for reg in ("%rcx", "%rdx", "%r8", "%r9"):
        assert re.search(rf"movq {reg}, -0x[0-9a-f]+\(%rbp\)", joined), (reg, code)
    # Stack positions 4 and 5 sit above the return address, the saved %rbp
    # and the 32-byte shadow area.
    assert re.search(r"0x30\(%rbp\)", joined), code
    assert re.search(r"0x38\(%rbp\)", joined), code
    assert not re.search(r"movq %rdi, -0x[0-9a-f]+\(%rbp\)\n.*movq %rsi", joined)


@pytest.mark.parametrize("module", ["coff", "win64cc"])
def test_win64_callee_preserves_rsi_and_rdi(rllvm_bin, tmp_path, module):
    text = COFF + SIX.format(cc="") if module == "coff" else ELF + SIX.format(cc="win64cc ")
    flags = UEFI_FLAGS if module == "coff" else ["-fPIC"]
    code = body(compile_ll(rllvm_bin, tmp_path, text, flags=flags), "six")
    for reg in ("%rsi", "%rdi"):
        saves = [i for i, ln in enumerate(code) if re.fullmatch(rf"movq {reg}, -0x[0-9a-f]+\(%rbp\)", ln)]
        loads = [i for i, ln in enumerate(code) if re.fullmatch(rf"movq -0x[0-9a-f]+\(%rbp\), {reg}", ln)]
        assert saves and loads and saves[0] < loads[-1] < code.index("retq"), (reg, code)


def test_sysv_callee_does_not_save_rsi_and_rdi(rllvm_bin, tmp_path):
    # The prologue may load a parameter into %rsi or %rdi to compute with;
    # the epilogue restores neither.
    code = body(compile_ll(rllvm_bin, tmp_path, ELF + SIX.format(cc=""), flags=["-fPIC"]), "six")
    tail = code[code.index("movq %rbp, %rsp") - 2:]
    assert not any(re.fullmatch(r"movq -0x[0-9a-f]+\(%rbp\), %r[sd]i", ln) for ln in tail), code


def test_win64_caller_reserves_the_shadow_area(rllvm_bin, tmp_path):
    obj = compile_ll(rllvm_bin, tmp_path, COFF + """
declare i64 @six(i64, i64, i64, i64, i64, i64)
define i64 @g() {
entry:
  %r = call i64 @six(i64 1, i64 2, i64 3, i64 4, i64 5, i64 6)
  ret i64 %r
}
""")
    code = body(obj, "g")
    call = next(i for i, ln in enumerate(code) if ln.startswith("callq"))
    before = "\n".join(code[:call])
    assert "subq $0x30, %rsp" in before, code   # 32 shadow + 2 slots
    assert re.search(r"movq %r11, 0x20\(%rsp\)", before), code
    assert re.search(r"movq %r11, 0x28\(%rsp\)", before), code
    for reg in ("%ecx", "%edx", "%r8d", "%r9d"):
        assert re.search(rf"\$0x[1-4], {reg}|, {reg}", before), (reg, code)


def test_win64_demoted_return_pointer_is_rcx(rllvm_bin, tmp_path):
    obj = compile_ll(rllvm_bin, tmp_path, COFF + """
%Four = type { i64, i64, i64, i64 }
declare %Four @four(i64)
define i64 @g() {
entry:
  %r = call %Four @four(i64 9)
  %x = extractvalue %Four %r, 3
  ret i64 %x
}
define %Four @h(i64 %x) {
entry:
  %r = insertvalue %Four zeroinitializer, i64 %x, 0
  ret %Four %r
}
""")
    g = body(obj, "g")
    call = next(i for i, ln in enumerate(g) if ln.startswith("callq"))
    assert any(re.fullmatch(r"leaq -?0x[0-9a-f]+\(%rbp\), %rcx", ln) for ln in g[:call]), g
    assert any(re.fullmatch(r"movl \$0x9, %edx", ln) for ln in g[:call]), g
    h = body(obj, "h")
    assert re.search(r"movq %rcx, -0x[0-9a-f]+\(%rbp\)", "\n".join(h)), h
    assert re.search(r"movq %rdx, -0x[0-9a-f]+\(%rbp\)", "\n".join(h)), h


XMM_SAVES = [f"%xmm{n}" for n in range(6, 16)]


def saved_xmms(code: list[str]) -> set[str]:
    return {m.group(1) for ln in code
            if (m := re.fullmatch(r"movdqu (%xmm\d+), -?0x[0-9a-f]+\(%rbp\)", ln))}


def test_win64_function_calling_sysv_preserves_xmm6_to_15(rllvm_bin, tmp_path):
    obj = compile_ll(rllvm_bin, tmp_path, ELF + """
declare void @sysv(i64)
define win64cc void @w(i64 %x) {
entry:
  call void @sysv(i64 %x)
  ret void
}
""", flags=["-fPIC"])
    assert saved_xmms(body(obj, "w")) == set(XMM_SAVES)


def test_win64_function_calling_win64_saves_no_xmm(rllvm_bin, tmp_path):
    obj = compile_ll(rllvm_bin, tmp_path, COFF + """
declare void @other(i64)
define void @w(i64 %x) {
entry:
  call void @other(i64 %x)
  ret void
}
""")
    assert saved_xmms(body(obj, "w")) == set()


@pytest.mark.parametrize("case, what", [
    ("declare void @g(ptr byval({ i64, i64, i64 }) align 8)\n"
     "define void @f(ptr %p) {\nentry:\n  call void @g(ptr byval({ i64, i64, i64 }) align 8 %p)\n  ret void\n}\n",
     "byval"),
    ("declare void @g(<4 x i32>)\n"
     "define void @f() {\nentry:\n  call void @g(<4 x i32> zeroinitializer)\n  ret void\n}\n",
     "vector argument"),
    ("define <4 x i32> @f() {\nentry:\n  ret <4 x i32> zeroinitializer\n}\n",
     "vector in a Win64 return"),
])
def test_win64_outside_v1_exits_2(rllvm_bin, tmp_path, case, what):
    assert what in exits_unsupported(rllvm_bin, tmp_path, COFF + case)


def test_win64_call_to_a_variadic_declare_is_an_ordinary_call(rllvm_bin, tmp_path):
    # ritz1 declares other modules' functions `(...)` and calls them with
    # the argument types alone; LLVM lowers that as a fixed-argument call.
    obj = compile_ll(rllvm_bin, tmp_path, COFF + """
declare i64 @v(...)
define i64 @g() {
entry:
  %r = call i64 @v(i64 1, double 2.0)
  ret i64 %r
}
""")
    code = body(obj, "g")
    call = next(i for i, ln in enumerate(code) if ln.startswith("callq"))
    before = "\n".join(code[:call])
    assert re.search(r"movsd -?0x[0-9a-f]+\(%rbp\), %xmm1", before), code
    assert not re.search(r", %rdx$", before, re.M), code


def test_win64_variadic_call_passes_a_float_in_its_gpr_too(rllvm_bin, tmp_path):
    obj = compile_ll(rllvm_bin, tmp_path, COFF + """
declare i64 @v(i64, ...)
define i64 @g() {
entry:
  %r = call i64 (i64, ...) @v(i64 1, double 2.0)
  ret i64 %r
}
""")
    code = body(obj, "g")
    call = next(i for i, ln in enumerate(code) if ln.startswith("callq"))
    before = "\n".join(code[:call])
    assert re.search(r"movsd -?0x[0-9a-f]+\(%rbp\), %xmm1", before), code
    assert re.search(r"movq -?0x[0-9a-f]+\(%rbp\), %rdx", before), code
    assert "%al" not in before, code


def test_win64cc_in_an_elf_module_is_still_elf(rllvm_bin, tmp_path):
    obj = compile_ll(rllvm_bin, tmp_path, ELF + SIX.format(cc="win64cc "), flags=["-fPIC"])
    assert obj.read_bytes()[:4] == b"\x7fELF"


# --- the PE link: lld-link (DESIGN.md "UEFI") -------------------------------

APP = COFF + """
declare i64 @lib_add(i64, i64, i64, i64, i64)
@table = global [2 x ptr] [ptr @efi_main, ptr @lib_add]

define i64 @efi_main(ptr %image, ptr %systab) {
entry:
  %r = call i64 @lib_add(i64 1, i64 2, i64 3, i64 4, i64 5)
  ret i64 %r
}
"""
LIB = COFF + """
define i64 @lib_add(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e) {
entry:
  %s1 = add i64 %a, %b
  %s2 = add i64 %s1, %c
  %s3 = add i64 %s2, %d
  %s4 = add i64 %s3, %e
  ret i64 %s4
}
"""


def lld_link(objs: list[Path], out: Path):
    return run([LLD_LINK, "/subsystem:efi_application", "/entry:efi_main",
                f"/out:{out}", *map(str, objs)])


@pytest.mark.parametrize("mix", ["rllvm", "app_rllvm", "lib_rllvm"])
def test_uefi_app_links_with_lld_link(rllvm_bin, tmp_path, mix):
    app = (compile_ll(rllvm_bin, tmp_path, APP, "app") if mix != "lib_rllvm"
           else clang_compile(tmp_path, APP, "app"))
    lib = (compile_ll(rllvm_bin, tmp_path, LIB, "lib") if mix != "app_rllvm"
           else clang_compile(tmp_path, LIB, "lib"))
    efi = tmp_path / f"{mix}.efi"
    p = lld_link([app, lib], efi)
    assert p.returncode == 0, p.stderr + p.stdout
    head = run([READOBJ, "--file-headers", str(efi)]).stdout
    assert "Subsystem: IMAGE_SUBSYSTEM_EFI_APPLICATION" in head
    assert "Magic: 0x20B" in head          # PE32+


def test_uefi_link_resolves_the_call(rllvm_bin, tmp_path):
    efi = tmp_path / "app.efi"
    p = lld_link([compile_ll(rllvm_bin, tmp_path, APP, "app"),
                  compile_ll(rllvm_bin, tmp_path, LIB, "lib")], efi)
    assert p.returncode == 0, p.stderr
    dis = run([OBJDUMP, "-d", str(efi)]).stdout
    m = re.search(r"^([0-9a-f]+) <lib_add>:", dis, re.M)
    calls = re.findall(r"callq\s+0x([0-9a-f]+)", dis)
    if m is None:
        # A stripped image names no functions: the one call must land on
        # the start of the second function, past efi_main's padding.
        starts = re.findall(r"^\s*([0-9a-f]+):\s+55\s+pushq\s+%rbp", dis, re.M)
        assert len(starts) == 2 and calls == [starts[1]], dis
    else:
        assert calls == [m.group(1).lstrip("0")], dis
