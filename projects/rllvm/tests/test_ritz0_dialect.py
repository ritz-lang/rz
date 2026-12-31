"""ritz0's IR dialect (AGAST #5038): llvmlite's typed-pointer text.

ritz0 writes LLVM IR through llvmlite, which spells every pointer with its
pointee (`%"struct.ritz_module_1.StrView"*`), a function pointer as a typed
function type (`i8* (i64)*`), every name in quotes (`@"llvm.sadd.with.overflow.i64"`),
declares `llvm.dbg.declare(metadata, ...)` in every module with locals, and
zeroes large locals with `llvm.memset.p0i8.i64`. rllvm reads that text as
LLVM's own parser does (DESIGN.md "LLVM IR subset", "Typed pointers"): any
`T*` is `ptr`, `T (...)*` is a pointer to a function type, a quoted name is
the name inside the quotes, `llvm.dbg.*` is metadata and is skipped, and
`llvm.memset` is `rep stosb`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import corpus as c
from conftest import run
from test_parse import clang_canonical

HEAD = 'target triple = "x86_64-unknown-linux-gnu"\n'

# One runnable module in ritz0's spelling. Each line it prints is a value
# the dialect could get wrong; clang -O2 on the same text is the oracle.
RITZ0_IR = r'''
%"struct.ritz_module_1.StrView" = type {i8*, i64}
%"struct.ritz_module_1.Allocator" = type {i8*, i64 (i64, i64)*, i8* (i8*)*}
%"struct.ritz_module_1.Vec$u8" = type {i8*, i64, i64}

@"ritz_module_1.greeting" = internal constant [6 x i8] c"hello\0a"
@"ritz_module_1.alloc" = internal global %"struct.ritz_module_1.Allocator" {i8* null, i64 (i64, i64)* @"ritz_module_1.mul", i8* (i8*)* @"ritz_module_1.ident"}
@"ritz_module_1.sv" = internal global %"struct.ritz_module_1.StrView" {i8* bitcast ([6 x i8]* @"ritz_module_1.greeting" to i8*), i64 6}
@"ritz_module_1.tail" = internal global %"struct.ritz_module_1.StrView" {i8* getelementptr inbounds ([6 x i8], [6 x i8]* @"ritz_module_1.greeting", i64 0, i64 1), i64 5}

declare external void @"rt_write"(i8* %".1", i64 %".2")
declare void @"rt_hex"(i64 %".1")
declare void @"llvm.dbg.declare"(metadata %".1", metadata %".2", metadata %".3")
declare {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".1", i64 %".2")
declare void @"llvm.memset.p0i8.i64"(i8* %".1", i8 %".2", i64 %".3", i1 %".4")

define internal i64 @"ritz_module_1.mul"(i64 %"a", i64 %"b")
{
entry:
  %".4" = mul i64 %"a", %"b"
  ret i64 %".4"
}

define internal i8* @"ritz_module_1.ident"(i8* %"p")
{
entry:
  ret i8* %"p"
}

define internal i64 (i64, i64)* @"ritz_module_1.pick"(%"struct.ritz_module_1.Allocator"* %"a")
{
entry:
  %".3" = getelementptr inbounds %"struct.ritz_module_1.Allocator", %"struct.ritz_module_1.Allocator"* %"a", i32 0, i32 1
  %".4" = load i64 (i64, i64)*, i64 (i64, i64)** %".3"
  ret i64 (i64, i64)* %".4"
}

define internal void @"ritz_module_1.say"()
{
entry:
  call void @"rt_hex"(i64 51)
  ret void
}

define internal void ()* @"ritz_module_1.pick_say"()
{
entry:
  ret void ()* @"ritz_module_1.say"
}

define internal i64 @"ritz_module_1.len"(%"struct.ritz_module_1.StrView"* %"s") !dbg !5
{
entry:
  %"s.addr" = alloca %"struct.ritz_module_1.StrView"*
  store %"struct.ritz_module_1.StrView"* %"s", %"struct.ritz_module_1.StrView"** %"s.addr"
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.StrView"** %"s.addr", metadata !3, metadata !DIExpression()), !dbg !4
  %".5" = load %"struct.ritz_module_1.StrView"*, %"struct.ritz_module_1.StrView"** %"s.addr"
  %".6" = getelementptr inbounds %"struct.ritz_module_1.StrView", %"struct.ritz_module_1.StrView"* %".5", i32 0, i32 1
  %".7" = load i64, i64* %".6"
  ret i64 %".7"
}

define i32 @"main"(i32 %"argc", i8** %"argv", i8** %"envp")
{
entry:
  ; a struct through a typed pointer, and its bytes through a bitcast
  %".2" = getelementptr inbounds %"struct.ritz_module_1.StrView", %"struct.ritz_module_1.StrView"* @"ritz_module_1.sv", i32 0, i32 0
  %".3" = load i8*, i8** %".2"
  %".4" = call i64 @"ritz_module_1.len"(%"struct.ritz_module_1.StrView"* @"ritz_module_1.sv")
  call void @"rt_write"(i8* %".3", i64 %".4")
  %".t" = getelementptr inbounds %"struct.ritz_module_1.StrView", %"struct.ritz_module_1.StrView"* @"ritz_module_1.tail", i32 0, i32 0
  %".tp" = load i8*, i8** %".t"
  call void @"rt_write"(i8* %".tp", i64 5)
  br label %"next"
next:
  call void @"rt_hex"(i64 %".4")
  ; a function pointer loaded from a struct, returned, and called
  %".6" = call i64 (i64, i64)* @"ritz_module_1.pick"(%"struct.ritz_module_1.Allocator"* @"ritz_module_1.alloc")
  %".7" = call i64 %".6"(i64 6, i64 7)
  call void @"rt_hex"(i64 %".7")
  ; a pointer to a void function, returned: `ret void ()*` is not `ret void`
  %"say" = call void ()* @"ritz_module_1.pick_say"()
  call void %"say"()
  %".8" = getelementptr inbounds %"struct.ritz_module_1.Allocator", %"struct.ritz_module_1.Allocator"* @"ritz_module_1.alloc", i32 0, i32 2
  %".9" = load i8* (i8*)*, i8* (i8*)** %".8"
  %".10" = call i8* %".9"(i8* %".3")
  %".11" = ptrtoint i8* %".10" to i64
  %".12" = ptrtoint i8* %".3" to i64
  %".13" = sub i64 %".11", %".12"
  call void @"rt_hex"(i64 %".13")
  ; a quoted intrinsic name is the intrinsic, not a call to a symbol
  %".14" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 9223372036854775807, i64 1)
  %".15" = extractvalue {i64, i1} %".14", 1
  %".16" = zext i1 %".15" to i64
  call void @"rt_hex"(i64 %".16")
  ; memset of a local through an i8* bitcast, then a sum of its words
  %"buf" = alloca [16 x i64]
  %".17" = bitcast [16 x i64]* %"buf" to i8*
  call void @"llvm.memset.p0i8.i64"(i8* %".17", i8 0, i64 128, i1 0)
  %".18" = getelementptr inbounds [16 x i64], [16 x i64]* %"buf", i64 0, i64 3
  store i64 5, i64* %".18"
  %".19" = bitcast i64* %".18" to i8*
  %".20" = getelementptr inbounds i8, i8* %".19", i64 8
  call void @"llvm.memset.p0i8.i64"(i8* %".20", i8 171, i64 3, i1 0)
  %".21" = getelementptr inbounds [16 x i64], [16 x i64]* %"buf", i64 0, i64 4
  %".22" = load i64, i64* %".21"
  call void @"rt_hex"(i64 %".22")
  %".23" = load i64, i64* %".18"
  call void @"rt_hex"(i64 %".23")
  %".24" = getelementptr inbounds [16 x i64], [16 x i64]* %"buf", i64 0, i64 15
  %".25" = load i64, i64* %".24"
  call void @"rt_hex"(i64 %".25")
  ; `match` on a tag: a switch whose edges reach one phi, two cases sharing
  ; a destination, a negative case and the default
  %"tag" = trunc i64 %".4" to i8
  br label %"sw.head"
sw.head:
  %"t" = phi i8 [%"tag", %"next"], [-1, %"arm.6"], [3, %"arm.ff"]
  %"n" = phi i64 [0, %"next"], [%"n.6", %"arm.6"], [%"n.ff", %"arm.ff"]
  switch i8 %"t", label %"arm.def" [i8 0, label %"arm.0" i8 6, label %"arm.6" i8 -1, label %"arm.ff" i8 7, label %"arm.6"]
arm.0:
  br label %"arm.def"
arm.6:
  %"n.6" = add i64 %"n", 16
  br label %"sw.head"
arm.ff:
  %"n.ff" = add i64 %"n", 256
  br label %"sw.head"
arm.def:
  %"seen" = phi i64 [%"n", %"sw.head"], [1, %"arm.0"]
  call void @"rt_hex"(i64 %"seen")
  ; an i64 switch on a case above 2^32, straight into a phi: the default
  ; and one case are two edges from this block, so the phi lists it twice
  %"big" = shl i64 %"seen", 28
  switch i64 %"big", label %"big.join" [i64 4294967296, label %"big.join" i64 73014444032, label %"big.hit"]
big.hit:
  br label %"big.join"
big.join:
  %"bigv" = phi i64 [5, %"arm.def"], [5, %"arm.def"], [7, %"big.hit"]
  call void @"rt_hex"(i64 %"bigv")
  ret i32 0
}

!llvm.dbg.cu = !{ !1 }
!llvm.module.flags = !{ !6, !7 }
!0 = !DIFile(directory: "projects/rllvm/tests", filename: "ritz0.ritz")
!1 = distinct !DICompileUnit(emissionKind: FullDebug, file: !0, isOptimized: false, language: DW_LANG_C, producer: "ritz0 1.0", runtimeVersion: 0)
!2 = !DISubroutineType(types: !11)
!3 = !DILocalVariable(name: "s", scope: !5, file: !0, line: 1, type: !8)
!4 = !DILocation(line: 1, column: 1, scope: !5)
!5 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: true, line: 1, name: "len", scopeLine: 1, type: !2, unit: !1)
!6 = !{ i32 2, !"Dwarf Version", i32 4 }
!7 = !{ i32 2, !"Debug Info Version", i32 3 }
!8 = !DIBasicType(encoding: DW_ATE_signed, name: "i64", size: 64)
!11 = !{  }
'''

def test_ritz0_module_runs_like_clang(rllvm_bin, tmp_path):
    src = tmp_path / "ritz0.ll"
    src.write_text(HEAD + RITZ0_IR)
    shim = c.clang_compile(c.entry("hosted/shim.ll"), tmp_path / "shim.o")
    extra = c.assemble("hosted", tmp_path / "extra.o")
    results = []
    for tool in (["clang"], [rllvm_bin]):
        obj = tmp_path / f"ritz0.{Path(tool[0]).name}.o"
        p = run([*tool, *c.PROFILE_FLAGS["hosted"], str(src), "-o", str(obj)])
        assert p.returncode == 0, p.stderr
        assert c.check_relocations(obj, "hosted") == []
        exe = tmp_path / f"ritz0.{Path(tool[0]).name}"
        link = c.link_hosted([shim, obj, extra], exe)
        assert link.returncode == 0, link.stderr
        results.append(c.run(exe))
    oracle, ours = results
    # The StrView and its tail; its length; 6*7 through a loaded function
    # pointer; 51 through a returned void function's; the identity's offset;
    # the overflow flag; buf[4] (three 0xab bytes), buf[3], buf[15]; the
    # switch loop's count (16 + 256); the i64 switch's phi.
    assert oracle == c.RunResult(
        b"hello\nello\n0000000000000006\n000000000000002a\n0000000000000033\n"
        b"0000000000000000\n0000000000000001\n0000000000ababab\n0000000000000005\n0000000000000000\n"
        b"0000000000000110\n0000000000000007\n", 0)
    assert ours == oracle


def test_ritz0_module_symbols_are_unquoted(rllvm_bin, tmp_path):
    # The quotes are spelling: `@"rt_write"` is the symbol rt_write, and no
    # intrinsic, debug declaration or libc memset reaches the object.
    src = tmp_path / "ritz0.ll"
    src.write_text(HEAD + RITZ0_IR)
    obj = tmp_path / "ritz0.o"
    p = run([rllvm_bin, "-c", *c.PROFILE_FLAGS["hosted"][1:], str(src), "-o", str(obj)])
    assert p.returncode == 0, p.stderr
    elf = c.read_elf(obj)
    names = {s.name for s in elf.symbols}
    assert {"main", "rt_write", "rt_hex"} <= names
    assert not [n for n in names if '"' in n or n.startswith("llvm.")]
    assert elf.undefined() == {"rt_write", "rt_hex"}


@pytest.mark.parametrize("text", [
    # every pointee spelling ritz0 writes is `ptr`
    '%"struct.ritz_module_1.StrView" = type {i8*, i64}\n%"enum.ritz_module_1.ArpEvent" = type {i8, [7 x i8]}\n'
    'declare void @f(%"struct.ritz_module_1.StrView"*, %"enum.ritz_module_1.ArpEvent"**, i32*, [4 x i64]*, {i8, i64}*)\n',
    # a typed function type, as a field, a parameter and a return
    '%T = type {i8* (i64)*, i32 (i8*, i64)*, void (...)*}\ndeclare i8* (i64)* @f(i32 (i8*, ...)*)\n',
    # a call returning a function pointer, and one naming a variadic callee's type
    'declare void (i8*)* @g()\ndeclare i32 @h(i8*, ...)\ndefine void @f() {\nentry:\n'
    '  %p = call void (i8*)* @g()\n  call void %p(i8* null)\n'
    '  %r = call i32 (i8*, ...) @h(i8* null, i64 1)\n  ret void\n}\n',
    # llvm.dbg.* is metadata: the declare and its calls are skipped
    'declare void @"llvm.dbg.declare"(metadata %".1", metadata %".2", metadata %".3")\n'
    'declare void @llvm.dbg.value(metadata, metadata, metadata)\n'
    'define void @f() {\nentry:\n  %x = alloca i64, !dbg !2\n'
    '  call void @"llvm.dbg.declare"(metadata i64* %x, metadata !1, metadata !DIExpression()), !dbg !2\n'
    '  call void @llvm.dbg.value(metadata i64 0, metadata !1, metadata !DIExpression(DW_OP_plus_uconst, 8)), !dbg !2\n'
    '  switch i8 0, label %"b" [i8 1, label %"b"]  , !dbg !2\nb:\n  br label %"c", !dbg !2\nc:\n'
    '  ret void\n}\n!1 = !{}\n!2 = !{}\n',
], ids=["typed pointers", "function types", "fn-pointer calls", "dbg"])
def test_ritz0_spelling_compiles(rllvm_bin, tmp_path, text):
    src = tmp_path / "m.ll"
    src.write_text(HEAD + text)
    p = run([rllvm_bin, "-c", str(src), "-o", str(tmp_path / "m.o")])
    assert p.returncode == 0, p.stderr


@pytest.mark.parametrize("text, what", [
    # A quoted name is the same name: the intrinsic check still applies.
    ('declare void @"llvm.memcpy.p0i8.p0i8.i64"(i8*, i8*, i64, i1) ; <-\n',
     "intrinsic 'llvm.memcpy.p0i8.p0i8.i64'"),
    ('define void @f() {\nentry:\n  call void @"llvm.floor.f64"(double 1.0) ; <-\n  ret void\n}\n',
     "intrinsic 'llvm.floor.f64'"),
    # memset's length is i64 in what ritz0 and ritz1 write
    # a constant bitcast is a pointer's retyping, nothing else
    ('@g = global i64 bitcast (double 1.0 to i64) ; <-\n', "constant 'bitcast'"),
    ('declare void @llvm.memset.p0i8.i32(i8*, i8, i32, i1) ; <-\n',
     "intrinsic 'llvm.memset.p0i8.i32'"),
    # an escape in a quoted name is a spelling rllvm does not decode
    ('declare void @"a\\22b"() ; <-\n', "escaped name '@\"a\\22b\"'"),
    # a function type is a pointee, never a value's type
    ('declare void @f(i32 (i8*)) ; <-\n', "function type 'i32 (i8*)'"),
    ('%T = type {i32, i8 (i8)} ; <-\n', "function type 'i8 (i8)'"),
])
def test_ritz0_spelling_still_refuses(rllvm_bin, tmp_path, text, what):
    line = next(i for i, l in enumerate((HEAD + text).splitlines(), 1) if "; <-" in l)
    src = tmp_path / "bad.ll"
    src.write_text(HEAD + text)
    p = run([rllvm_bin, "-c", str(src), "-o", str(tmp_path / "bad.o")])
    assert p.returncode == 2, p
    assert p.stderr == f"rllvm: {src}:{line}: unsupported: {what}\n"


def test_ritz0_module_round_trips_like_clang(rllvm_ir_bin, tmp_path):
    # What rllvm-ir prints is the module clang reads from the original:
    # `inbounds`, the switch's cases and every retyped pointer included.
    src = tmp_path / "ritz0.ll"
    src.write_text(HEAD + RITZ0_IR)
    p = run([rllvm_ir_bin, str(src)])
    assert p.returncode == 0, p.stderr
    printed = tmp_path / "printed.ll"
    printed.write_text(p.stdout)
    assert (clang_canonical(printed, tmp_path / "got.ll")
            == clang_canonical(src, tmp_path / "want.ll"))


def test_ritz0_round_trip_prints_opaque_pointers(rllvm_ir_bin, tmp_path):
    # The printer writes what was parsed: every typed pointer is `ptr`, and
    # the skipped debug intrinsic is gone.
    src = tmp_path / "ritz0.ll"
    src.write_text(HEAD + RITZ0_IR)
    p = run([rllvm_ir_bin, str(src)])
    assert p.returncode == 0, p.stderr
    assert "*" not in p.stdout
    assert "llvm.dbg" not in p.stdout and "metadata" not in p.stdout
