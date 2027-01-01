"""AGAST #1440: a struct's layout comes from its source definition.

THE DEFECT

ritz1's emitter carried hard-coded copies of ~20 struct layouts (NFA,
Transition, ArgParser, LineBounds, String, the Vec$/Span$ monomorphs, ...)
in two places: `emit_builtin_struct_types` (the `%Name = type {...}` strings)
and `register_builtin_structs` (the field table used for member lookup). Both
were installed before the module's own structs and both won:

  * `register_builtin_structs` prepended its StructDefs to `m.structs`, so
    `find_struct("Transition")` returned the copy, not the program's struct;
  * `emit_builtin_struct_types` marked each name emitted, so the program's
    `%Transition = type {...}` was never written.

So any program naming a struct `Transition`, `NFA`, `ArgParser`, `String`,
`LineBounds`, ... got ritz1's layout instead of its own. Fields the copy did
not have were unreadable ("unhandled EXPR_MEMBER"), and fields it had in a
different position were silently read and written at the wrong offset.

It also meant every edit to one of those structs (`struct NFA` in
ritz1/src/nfa.ritz, `struct ArgParser` in ritzlib/args.ritz, ...) needed a
matching hand-edit in two places in emitter.ritz, or ritz1 would silently
drop stores to the new field (#1436 hit exactly this).

The fix deletes the copies: ritz1 already resolves imports and monomorphises
generic structs, so every layout is available from source. Removing them
exposed two monomorph gaps the Vec$ copies had been hiding (instantiations
named only through `@&Vec<T>` params / specialised fns were never created,
and a cloned `data: *T` lost its pointee, breaking `v.data + i` stride).

One type stays compiler-supplied: `Span$u8`, which bare string literals
lower to. It is added only when the source lacks it; a source `Span$u8`
wins, and when its layout is not `{ ptr, i64 }` literals lower to the
layout-equal `StrView` instead (AGAST #4666; it was an error).

THE TESTS

  * user-struct: a program defines a struct with a formerly-built-in name and
    its OWN fields; it must compile and compute the right answer.
  * layout: a program defines `struct Transition` with the built-in's field
    NAMES in a different ORDER; the first declared field must sit at offset 0.
    Name-lookup alone cannot pass this — only the source layout can.
  * import: programs that take these structs from ritzlib (String,
    Vec<LineBounds>) must still compile and run — the copies are not needed.
    (ArgParser was imported here too until AGAST #4046 deleted ritzlib/args.ritz.)
  * static: emitter*.ritz contains no hard-coded `%Name = type` layout for a
    struct that has a source definition.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import batching
import fast_link
from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap"
RITZ1_SRC = RITZ_ROOT / "ritz1" / "src"
# Not launched here (ritz0 runs via run_ritz0), but imported by
# sibling test modules.
RITZ0 = RITZ_ROOT / "ritz0" / "ritz0.py"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"


def _batch_compile(compiler: str, src: Path, work: Path):
    """batching.run's `compile`: the compile alone, into `work/main.ll` (AGAST #2867)."""
    ll = work / "main.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        comp = run_ritz0([str(src), "-o", str(ll)], cwd=work, env=env, timeout=300)
    else:
        comp = subprocess.run([str(RITZ1_BIN), str(src), "-o", str(ll)], cwd=work, env=env,
                              capture_output=True, text=True, timeout=300, check=False)
    return comp.returncode, comp.stdout + comp.stderr


def _batch_build(compiler: str, src: Path, work: Path):
    """batching.run's `build`: compile and link a batch the way `_run` does a row."""
    ll = work / "main.ll"
    code, output = _batch_compile(compiler, src, work)
    if code != 0 or not ll.exists():
        return False, output, None
    exe = work / "main"
    cmd = ["clang", str(ll), "-o", str(exe), "-nostdlib"]
    if compiler == "ritz1_bootstrap":
        cmd.insert(2, str(RITZ_START))
    link = fast_link.clang(cmd, cwd=work, capture_output=True, text=True)
    return link.returncode == 0, link.stderr, exe


def _run(compiler: str, tmp_path: Path, name: str, program: str) -> int:
    """Compile `program` with `compiler`, link it, run it, return the exit code."""
    got = batching.run(compiler, program, _batch_build, compile=_batch_compile)
    if got is not None:
        return got
    batching.per_row()
    src = tmp_path / f"{name}_{compiler}.ritz"
    src.write_text(program)
    ll = tmp_path / f"{name}_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        comp = run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    else:
        cmd = [str(RITZ1_BIN), str(src), "-o", str(ll)]
        comp = subprocess.run(
            cmd, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300
        )
    assert comp.returncode == 0 and ll.exists(), (
        f"{compiler} failed to compile {name}:\n"
        f"{comp.stdout[-2000:]}\n{comp.stderr[-2000:]}"
    )
    exe = tmp_path / f"{name}_{compiler}"
    link_cmd = ["clang", str(ll), "-o", str(exe), "-nostdlib"]
    if compiler == "ritz1_bootstrap":
        link_cmd.insert(2, str(RITZ_START))
    link = subprocess.run(link_cmd, cwd=tmp_path, capture_output=True, text=True)
    assert link.returncode == 0, (
        f"{compiler} emitted IR that would not link for {name}:\n{link.stderr[-2000:]}"
    )
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


def _run_pkg(compiler: str, tmp_path: Path, name: str, program: str,
             extra: dict[str, str] | None = None) -> int:
    """Build `program` as a package via build.py (which compiles and links
    every transitively imported module), run it, return the exit code.

    `extra` maps more `src/` file names to their text (a second module)."""
    pkg = tmp_path / f"{name}_{compiler}"
    (pkg / "src").mkdir(parents=True)
    (pkg / "src" / "main.ritz").write_text(program)
    for fname, text in (extra or {}).items():
        (pkg / "src" / fname).write_text(text)
    (pkg / "ritz.toml").write_text(
        f'[package]\nname = "{name}"\nversion = "0.1.0"\n'
    )
    # Build with the cache.  The session's content-addressed
    # store (RITZ_CACHE_DIR, conftest.py) hands every case after the first
    # its ritzlib objects, compiled by this same compiler binary; only
    # main.ritz is compiled per case.  `--no-cache` recompiled all of
    # ritzlib every time (3-6 s a case, 17 files).  The per-project index
    # goes in the package, so the tree's .ritz-cache is left alone.
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT),
               RITZ_BUILD_CACHE_DIR=str(pkg / ".build-cache"))
    proc = subprocess.run(
        [
            "python3",
            str(RITZ_ROOT / "build.py"),
            "build",
            str(pkg),
            "--compiler",
            compiler,
        ],
        cwd=RITZ_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    exe = pkg / "build" / "debug" / name
    assert proc.returncode == 0 and exe.exists(), (
        f"{compiler} failed to build {name}:\n"
        f"{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"
    )
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


# Every non-generic name ritz1 once hard-coded. A user program may name a
# struct any of these; none is reserved by the language.
FORMER_BUILTINS = [
    "Transition",
    "NFA",
    "NFAState",
    "NFAFragment",
    "TokenPattern",
    "LineBounds",
    "ArgParser",
    "OptDef",
    "PosDef",
    "String",
]


def _user_struct_program(name: str) -> str:
    # Field names none of the old copies had, so lookup must use this struct.
    # `gamma` is then read back RAW from offset 8, where this layout puts it.
    # Every old copy had its third member at offset 16 (or no third member),
    # so a stale `%{name} = type` string fails here even when the field table
    # is right — OptDef/PosDef/String had exactly that split: no registered
    # fields, but a hard-coded LLVM type.
    return f"""\
struct {name}
    alpha: i32
    beta: u8
    gamma: i64

fn main() -> i32
    var t: {name}
    t.alpha = 30
    t.beta = 5
    t.gamma = 7
    let base: *u8 = @t as *u8
    let gp: *i64 = (base + 8) as *i64
    return t.alpha + t.beta as i32 + *gp as i32
"""


# The old %Transition was { kind, char_lo, char_hi, from_state, to_state }, all
# i64. Declaring to_state FIRST means a correct compiler stores it at offset 0.
# With the copy shadowing the source, `t.to_state` resolved to member 4
# (offset 32) and the raw read at offset 0 saw `kind` (= 1) instead.
TRANSITION_REORDERED = """\
struct Transition
    to_state: i64
    kind: i64

fn main() -> i32
    var t: Transition
    t.to_state = 42
    t.kind = 1
    let p: *i64 = @t as *i64
    return *p as i32
"""


@pytest.mark.integration
@pytest.mark.parametrize("name", FORMER_BUILTINS)
def test_ritz0_oracle_user_struct(tmp_path, name):
    assert _run("ritz0", tmp_path, name, _user_struct_program(name)) == 42


@pytest.mark.integration
@pytest.mark.parametrize("name", FORMER_BUILTINS)
def test_ritz1_user_struct_uses_its_own_fields(ritz1_bin, tmp_path, name):
    """A program's own `struct <name>` wins; no field of it is unknown."""
    assert _run("ritz1_bootstrap", tmp_path, name, _user_struct_program(name)) == 42


@pytest.mark.integration
def test_ritz0_oracle_transition_layout(tmp_path):
    assert _run("ritz0", tmp_path, "trans_layout", TRANSITION_REORDERED) == 42


@pytest.mark.integration
def test_ritz1_transition_uses_source_layout(ritz1_bin, tmp_path):
    """The ticket's acceptance case: same field names, different layout."""
    assert _run("ritz1_bootstrap", tmp_path, "trans_layout", TRANSITION_REORDERED) == 42


# --- the copies are not needed: imported layouts still work ---------------

STRING_IMPORTED = """\
import ritzlib.memory
import ritzlib.string

fn main() -> i32
    var s: String = string_new()
    s.push(65)
    s.push(66)
    let n: i64 = s.len()
    let b: u8 = s.get(1)
    return n as i32 + b as i32 - 26
"""

VEC_LINEBOUNDS_IMPORTED = """\
import ritzlib.memory
import ritzlib.gvec

fn main() -> i32
    var v: Vec<LineBounds> = vec_new<LineBounds>()
    var a: LineBounds
    a.start = 10
    a.length = 2
    var b: LineBounds
    b.start = 30
    b.length = 12
    v.push(a)
    v.push(b)
    let second: *LineBounds = v.data + 1
    return second.length as i32 + v.len as i32 * 15 - 0
"""

# No annotation anywhere names `Vec$i16`: the only place it appears is the
# return type of the specialised `vec_new$i16`. So the struct instantiation
# has to be collected from specialised fns, and `v.data + 1` must stride by
# sizeof(i16), which needs the cloned `data: *T` to keep its pointee.
VEC_I16_INFERRED = """\
import ritzlib.memory
import ritzlib.gvec

fn main() -> i32
    var v = vec_new<i16>()
    v.push(5)
    v.push(40)
    # vec_push$i16 stores at `v.data + len`, striding by the FIELD's pointee.
    # Reading through a local `*i16` strides by 2 regardless, so a lost
    # pointee (stride 8) is caught instead of cancelling itself out.
    let base: *i16 = v.data
    let p: *i16 = base + 1
    return *p as i32 + v.len as i32
"""


def _vec_user_struct_program(name: str, annotated: bool) -> str:
    """Vec<T> for a user struct T, read back through a `@&Vec<T>` param.

    A one-letter struct name (`P`) mangles to `Vec$P`, which has exactly the
    shape of the unsubstituted placeholder `Vec$T`. Monomorph must not
    mistake it for one (#1487 found 988bd60 doing exactly that). `second.b`
    at `data + 1` also checks the stride is sizeof(T) = 16.
    """
    decl = f"var w: Vec<{name}> = " if annotated else "var w = "
    return f"""\
import ritzlib.memory
import ritzlib.gvec

struct {name}
    a: i64
    b: i64

fn second_b(w: @&Vec<{name}>) -> i64
    let second: *{name} = w.data + 1
    second.b

fn main() -> i32
    {decl}vec_new<{name}>()
    var x: {name}
    x.a = 1
    x.b = 2
    var y: {name}
    y.a = 3
    y.b = 40
    w.push(x)
    w.push(y)
    return second_b(@&w) as i32 + w.len as i32
"""


IMPORTED = {
    "string": (STRING_IMPORTED, 42),
    "vec_linebounds": (VEC_LINEBOUNDS_IMPORTED, 42),
    "vec_i16_inferred": (VEC_I16_INFERRED, 42),
    # One-letter names collide with the `Vec$T` placeholder shape; `Pt` is
    # the control.
    "vec_user_p_annotated": (_vec_user_struct_program("P", True), 42),
    "vec_user_p_inferred": (_vec_user_struct_program("P", False), 42),
    "vec_user_pt_annotated": (_vec_user_struct_program("Pt", True), 42),
    "vec_user_pt_inferred": (_vec_user_struct_program("Pt", False), 42),
}


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(IMPORTED))
def test_ritz0_oracle_imported(tmp_path, name):
    program, want = IMPORTED[name]
    assert _run_pkg("ritz0", tmp_path, name, program) == want


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(IMPORTED))
def test_ritz1_imported_layout(ritz1_bin, tmp_path, name):
    program, want = IMPORTED[name]
    assert _run_pkg("ritz1_bootstrap", tmp_path, name, program) == want


# --- Span$u8: the one type ritz1 supplies itself ---------------------------
# A bare "..." literal lowers to a %Span$u8 aggregate, so ritz1 must provide
# the type when the source does not. When the source does (ritzlib's
# `struct Span<T>` at u8), the source wins; a layout the literal lowering
# cannot honour is an error, never a silent shadow.

STRING_LITERAL_NO_IMPORTS = """\
fn main() -> i32
    let s = "hello, world"
    return s.len as i32 + 30
"""

SPAN_FROM_SOURCE = """\
import ritzlib.memory
import ritzlib.span

fn main() -> i32
    var sp: Span<u8>
    sp.len = 30
    let s: StrView = "hello, world"
    return sp.len as i32 + s.len as i32
"""

SPAN_MISMATCHED = """\
struct Span<T>
    len: i64
    ptr: *T

fn main() -> i32
    var s: Span<u8>
    s.len = 3
    let lit: StrView = "hi"
    return s.len as i32
"""


@pytest.mark.integration
def test_ritz1_supplies_string_literal_type(ritz1_bin, tmp_path):
    assert _run("ritz1_bootstrap", tmp_path, "lit", STRING_LITERAL_NO_IMPORTS) == 42


@pytest.mark.integration
def test_ritz1_source_span_u8_wins(ritz1_bin, tmp_path):
    assert _run_pkg("ritz1_bootstrap", tmp_path, "span_src", SPAN_FROM_SOURCE) == 42


# `Span` is not reserved.  A program's own `Span<T>` of another
# layout is its own (ritz0 takes it); string literals lower to the
# layout-equal %StrView then.  ritz1 refused it ("Span$u8 must be { ptr, len }").
@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap"])
def test_program_span_u8_of_another_layout_is_its_own(ritz1_bin, tmp_path, compiler):
    assert _run(compiler, tmp_path, "span_own", SPAN_MISMATCHED) == 3


# --- static: no second copy of a source layout ----------------------------


def _source_struct_names() -> set[str]:
    names = set()
    for root in (RITZ1_SRC, RITZ_ROOT / "ritzlib"):
        for path in root.rglob("*.ritz"):
            names.update(re.findall(r"^struct (\w+)", path.read_text(), re.M))
    return names


@pytest.mark.unit
def test_emitter_has_no_hardcoded_source_layouts():
    """A `%Name = type {...}` string for a struct that has a source definition
    is a second copy of that layout, and the two drift (#1436, #1440).

    Scans all of ritz1/src, not just emitter*.ritz: the pattern is a layout
    only wherever it is written (#4546)."""
    defined = _source_struct_names()
    # Generic templates count too: `Vec$u8` is a copy of `struct Vec<T>`.
    offenders = []
    for path in sorted(RITZ1_SRC.rglob("*.ritz")):
        for m in re.finditer(r'c"%(\w+)(?:\$\w+)? = type \{', path.read_text()):
            if m.group(1) in defined:
                offenders.append(f"{path.relative_to(RITZ1_SRC)}: {m.group(0)}")
    assert not offenders, "hard-coded struct layouts in ritz1:\n" + "\n".join(offenders)


# --- static: no programmatic second copy of a source layout --------
# The literal scan above only sees `%Name = type { ... }` strings.  A layout
# built by hand as a StructDef in code -- sema's view, monomorph's Span<T>,
# register_builtin_structs' ~20 copies all began that way -- was invisible to
# it.  Every place ritz1 allocates a StructDef is a place a layout can be
# hard-coded, so each is allowlisted here with the number of layout structs it
# legitimately builds.  Anything else fails, including a second allocation
# inside an allowlisted builder.  The ratchet only shrinks: an entry whose
# builder does not allocate fails too.

_STRUCTDEF_BUILDERS = {
    # The parser's declarations: the layout is the source it parsed.
    ("ast_type_syntax.ritz", "struct_def_new"): 1,
    ("ast_helpers.ritz", "generic_struct_def_new"): 1,
    # The one compiler-supplied view, `{ ptr, len }`.
    ("types.ritz", "view_struct_new"): 1,
    # Tuple structs: nameless literals the source cannot spell.
    ("sema.ritz", "sema_tuple_new"): 1,
    ("emitter_decl.ritz", "tuple_struct_new"): 1,
    ("mono_clone.ritz", "tuple_subst"): 1,
    # A generic specialisation clones its fields from the source template.
    ("mono_clone.ritz", "clone_and_specialize_struct"): 2,
    # The async lowering's per-coroutine and root `Future` structs, and the
    # overlaid place for the futures a coroutine awaits.
    ("async_lower.ritz", "al_future_struct"): 1,
    ("async_lower.ritz", "al_awaited_struct"): 1,
    ("async_check.ritz", "al_inject_future"): 1,
    # `f$Block { future }`, the heap block `box_future` builds `f`'s future in.
    ("boxed_future.ritz", "block_struct"): 1,
}

_FN_RE = re.compile(r"^(?:pub\s+)?(?:async\s+)?fn\s+(\w+)", re.M)


def _enclosing_fn(src: str, offset: int) -> str | None:
    name = None
    for m in _FN_RE.finditer(src, 0, offset):
        name = m.group(1)
    return name


@pytest.mark.unit
def test_ritz1_builds_no_hardcoded_struct_layouts():
    """Every StructDef built in ritz1/src is a compiler-synthesized layout,
    allowlisted above.  A new one is a hand-written copy until it is not."""
    found: dict[tuple[str, str], int] = {}
    for path in sorted(RITZ1_SRC.rglob("*.ritz")):
        src = path.read_text()
        rel = path.relative_to(RITZ1_SRC).as_posix()
        # `sizeof(StructDef)`, or a typed allocator's `parser_new<StructDef>`
        # / `compile_new<StructDef>`.
        for m in re.finditer(r"sizeof\(StructDef\)|\b(?:parser|compile)_new(?:_n)?<StructDef>", src):
            fn = _enclosing_fn(src, m.start())
            assert fn is not None, f"{rel}: StructDef allocated outside a function"
            found[(rel, fn)] = found.get((rel, fn), 0) + 1

    unexpected = sorted(set(found) - set(_STRUCTDEF_BUILDERS))
    stale = sorted(set(_STRUCTDEF_BUILDERS) - set(found))
    drifted = [
        f"{rel}: {fn}() builds {found[(rel, fn)]}, expected {n}"
        for (rel, fn), n in sorted(_STRUCTDEF_BUILDERS.items())
        if (rel, fn) in found and found[(rel, fn)] != n
    ]
    assert not unexpected, (
        "unallowlisted StructDef construction in ritz1/src (a layout built by "
        "hand):\n" + "\n".join(f"{rel}: {fn}()" for rel, fn in unexpected)
    )
    assert not stale, (
        "allowlisted StructDef builders that no longer construct one (shrink "
        "the ratchet):\n" + "\n".join(f"{rel}: {fn}()" for rel, fn in stale)
    )
    assert not drifted, "StructDef builder counts drifted:\n" + "\n".join(drifted)


# --- the compiler-supplied view has one definition ----------------
# `{ ptr, len }` is built in one place: separate builders (sema's static view,
# the emitter's string-literal fallback, monomorph's `Span<T>` template, with
# its field names assumed again in span_view_in_place) drift independently.  One constructor in types.ritz builds the
# shape and exposes its field names; every site reads it from there.


def test_view_layout_is_built_once():
    src = {p.name: p.read_text() for p in RITZ1_SRC.glob("*.ritz")}
    types_rz = src["types.ritz"]
    assert "pub fn view_struct_new(" in types_rz, "no shared view constructor"
    assert "pub fn view_layout_ok(" in types_rz, "no shared view validator"
    assert "pub fn view_ptr_name(" in types_rz, "field names not exposed"
    assert "pub fn view_len_name(" in types_rz, "field names not exposed"

    # All three former builders now go through the one constructor...
    # emitter_consts.ritz was split out of emitter.ritz.
    for mod in ("sema.ritz", "emitter_consts.ritz", "monomorph.ritz"):
        assert "view_struct_new(" in src[mod], (
            f"{mod} still builds the {{ ptr, len }} layout itself"
        )
    # ...and the emitter validates a source layout through the shared check.
    assert "view_layout_ok(" in src["emitter_consts.ritz"]

    # No private copy of the shape, its names, or its validator survives.
    assert "g_sema_view_ptr" not in src["sema.ritz"]
    for mod in ("emitter.ritz", "emitter_consts.ritz"):
        assert "string_literal_field" not in src[mod]
        assert "is_string_literal_layout" not in src[mod]
    assert "view_ptr_name(" in src["monomorph.ritz"]
    assert "view_len_name(" in src["monomorph.ritz"]
