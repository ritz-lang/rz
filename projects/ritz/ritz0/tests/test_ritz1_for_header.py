"""AGAST #2388: `for` over a Vec, a Span or a StrView runs on ritz1.

    for x in v          # LANGUAGE_SPEC §6.3; ritz0 ran it, ritz1 refused it
    for w in self.ws    # prism
    for g in @run.gs    # angelo
    for b in s          # s: StrView
    for b in s.as_bytes()

All of them are a `{ data, len, .. }` header, and the loop walks `data[0..len]`.

The element comes from the header's `data` field, not from the mangled name.  The
name only ever told ritz1 about the integers: `@v` over a Vec<f64> read each
element as an i64, a Vec<f32> was invalid IR and a Vec<S> walked at 8 bytes.  An
element ritz1 can't name is refused, at the iterable.

The loop walks the header in place and reads it on every pass, because a `for`
sees what its body writes (#2387).  So a `push` is seen, and is safe when it moves
the buffer: test_a_push_that_moves_the_buffer.  Only an rvalue gets a slot.

The programs link the real allocator: a push is what's under test, and a single
compile can't link ritzlib.gvec's `realloc`.  Each returns 0, or the number of
the first check that failed, unless it says otherwise.
"""

import atexit
import functools
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

import batching
import fast_link

import ritz0_inproc
from test_ritz1_for_iterable import (COMPILERS, MAIN, RITZ1S, SCALARS, SELFHOSTED_BIN, UNSUPPORTED,
                                     _is_refused, not_iterable)

# Each test's rows share one compile per compiler (batching.py).
pytestmark = pytest.mark.batched

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"
GVEC = "import ritzlib.gvec\n\n"
ENV = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))

# What ritzlib.gvec's `realloc` needs, as build.py would link it.
UNITS = ("memory", "sys", "str", "ascii", "fmt/digits", "stdout_buffer", "strview")


def _emit(compiler, ritz1_bin, src: Path, ll: Path):
    if compiler == "ritz0":
        return ritz0_inproc.run_ritz0([str(src), "-o", str(ll)], cwd=src.parent, env=ENV, timeout=300)
    binary = {"ritz1_bootstrap": ritz1_bin, "ritz1": SELFHOSTED_BIN}[compiler]
    return subprocess.run([str(binary), str(src), "-o", str(ll)], cwd=src.parent, env=ENV,
                          capture_output=True, text=True, timeout=300)


@functools.cache
def library_objects(compiler, ritz1_bin, units: tuple) -> tuple:
    """ritzlib's `units` compiled by `compiler` to objects, once per process.

    Each is a library module, as build.py compiles one: ritz0 gets
    `--no-runtime`, without which it makes what isn't `pub` internal, so an
    `impl Drop` method a program calls was an undefined reference (#3906).
    """
    work = Path(tempfile.mkdtemp(prefix=f"ritzlib_{compiler}_"))
    # Cached for the whole process, so no test owns it: remove it at exit, or
    # every gate leaves one per compiler per xdist worker in /tmp.
    atexit.register(shutil.rmtree, work, True)
    objects = []
    for unit in units:
        ll, src = work / f"{unit.replace('/', '_')}.ll", RITZ_ROOT / "ritzlib" / f"{unit}.ritz"
        if compiler == "ritz0":
            comp = ritz0_inproc.run_ritz0([str(src), "-o", str(ll), "--no-runtime"], cwd=work, env=ENV,
                                          timeout=300)
        else:
            comp = _emit(compiler, ritz1_bin, src, ll)
        assert comp.returncode == 0, comp.stdout + comp.stderr
        obj = ll.with_suffix(".o")
        fast_link.clang(["clang", "-w", "-c", str(ll), "-o", str(obj)], check=True)
        objects.append(str(obj))
    return tuple(objects)


def _objects(compiler, ritz1_bin) -> tuple:
    """The allocator's objects, compiled by `compiler`, once per process."""
    return library_objects(compiler, ritz1_bin, UNITS)


@pytest.fixture
def compile_with(ritz1_bin, tmp_path):
    def go(compiler, name, program):
        batching.per_row()
        work = tmp_path / f"{name}_{compiler}"
        work.mkdir()
        src, ll = work / "main.ritz", work / "main.ll"
        src.write_text(program)
        return _emit(compiler, ritz1_bin, src, ll), ll, work
    go.batch_compile = batch_compile(ritz1_bin)  # for batching.refused
    return go


def _link(compiler, ritz1_bin, ll, work, extra=()):
    exe = work / "main"
    cmd = ["clang", "-w", str(ll), *_objects(compiler, ritz1_bin), *extra, "-o", str(exe), "-nostdlib"]
    if compiler != "ritz0":
        cmd.insert(2, str(RITZ_START))
    return fast_link.clang(cmd, cwd=work, capture_output=True, text=True), exe


def batch_build(ritz1_bin, extra=lambda compiler: ()):
    """batching.run's `build`: compile and link a batch the way `run_with` does a row.

    `extra(compiler)` names objects to link beyond the allocator's.
    """
    def build(compiler, src, work):
        ll = work / "main.ll"
        comp = _emit(compiler, ritz1_bin, src, ll)
        if comp.returncode != 0 or not ll.exists():
            return False, comp.stdout + comp.stderr, None
        link, exe = _link(compiler, ritz1_bin, ll, work, extra(compiler))
        return link.returncode == 0, link.stderr, exe
    return build


def batch_compile(ritz1_bin):
    """batching.refused's `compile`, for `compile_with`'s callers."""
    def compile(compiler, src, work):
        comp = _emit(compiler, ritz1_bin, src, work / "main.ll")
        return comp.returncode, comp.stdout + comp.stderr
    return compile


@pytest.fixture
def run_with(ritz1_bin, compile_with):
    def go(compiler, name, program):
        got = batching.run(compiler, program, batch_build(ritz1_bin),
                           compile=batch_compile(ritz1_bin))
        if got is not None:
            return got
        comp, ll, work = compile_with(compiler, name, program)
        assert comp.returncode == 0 and ll.exists(), (
            f"{compiler} failed on {name}:\n{comp.stdout[-2000:]}\n{comp.stderr[-2000:]}")
        link, exe = _link(compiler, ritz1_bin, ll, work)
        assert link.returncode == 0, f"{name} would not link:\n{link.stderr[-2000:]}"
        return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
    return go


def _body(text: str, indent: str = "    ") -> str:
    return "".join(indent + line + "\n" for line in text.splitlines())


def _pushes(place: str, values) -> str:
    return "".join(f"    {place}.push({v})\n" for v in values)


def _new(ty: str, values, name: str = "v") -> str:
    return f"    var {name}: Vec<{ty}> = vec_new<{ty}>()\n" + _pushes(name, values)


# Sums a `Vec<i32>`.  Seven, from 1, 2 and 4: a skipped or repeated element shows.
SUM = "var t: i32 = 0\nfor x in {it}\n    t = t + x\nif t != 7\n    return 1\nreturn 0\n"
SEED = (1, 2, 4)
FILL_V = _new("i32", SEED)
VH = "struct VH\n    k: i64\n    v: Vec<i32>\n    z: i64\n\n"
FILL_H = "    var h: VH = VH {}\n    h.v = vec_new<i32>()\n" + _pushes("h.v", SEED)
OUTER = "struct O\n    n: i32\n    h: VH\n\n"
# A Vec field of a generic struct.  `B$i32` held a `%Vec$T`.
# ritz0 cannot monomorphise a generic struct whose field names `Vec<T>` now
# that Vec<T> has Drop (it instantiates `Vec$T_drop`, whose `sizeof(T)` is
# unresolved), so the field is a concrete Vec; the struct itself stays generic.
GB = "struct B<T>\n    k: i32\n    v: Vec<i32>\n\n"
FILL_B = "    var b: B<i32> = B<i32> { k: 0, v: vec_new<i32>() }\n" + _pushes("b.v", SEED)
# The layout row names a Vec the struct's field is the only mention of.
GB16 = "struct B<T>\n    k: i32\n    v: Vec<u16>\n\n"
# Instantiated at an enum, so its Vec field is the concrete Vec<U> (above).
GBU = "struct B<T>\n    k: i32\n    v: Vec<U>\n\n"
PH = "struct PH\n    k: i32\n    p: *Vec<i32>\n\n"

# A module-level `var` of a move-only type is never dropped, so it is refused;
# a global Vec lives on the heap behind a global pointer, allocated in main.
# malloc is not re-exported by gvec, so both import it.
MEM = "import ritzlib.memory\n\n"
GV = MEM + "var gp: *Vec<i32> = null\n\n"
GH = MEM + VH + "var ghp: *VH = null\n\n"


def _alloc_v(values=SEED, name: str = "p") -> str:
    """Allocate `gp`'s Vec in main and fill it with `values`."""
    return (f"    let {name}: *Vec<i32> = malloc(sizeof(Vec<i32>)) as *Vec<i32>\n"
            f"    *{name} = vec_new<i32>()\n"
            + "".join(f"    {name}.push({v})\n" for v in values)
            + f"    gp = {name}\n")


def _alloc_h(values=SEED, name: str = "hp") -> str:
    """Allocate `ghp`'s VH in main and fill its Vec with `values`."""
    return (f"    let {name}: *VH = malloc(sizeof(VH)) as *VH\n"
            f"    *{name} = VH {{ v: vec_new<i32>() }}\n"
            + "".join(f"    {name}.v.push({v})\n" for v in values)
            + f"    ghp = {name}\n")


def _callee(sig: str, it: str, call: str, fill: str = FILL_V, pre: str = "") -> str:
    return (GVEC + pre + f"fn f({sig}) -> i32\n" + _body(SUM.format(it=it)) + "\n" + MAIN + fill
            + f"    return {call}\n")


def _in_main(it: str, fill: str, pre: str = "") -> str:
    return GVEC + pre + MAIN + fill + _body(SUM.format(it=it))


# Every way to hold a Vec<i32>.
HOLDERS = {
    "local": _in_main("v", FILL_V),
    "addr_of_local": _in_main("@v", FILL_V),
    "addr_mut_of_local": _in_main("@&v", FILL_V),
    "by_value_param": _callee("v: Vec<i32>", "v", "f(v)"),
    "reference_param": _callee("v: @Vec<i32>", "v", "f(@v)"),
    "mut_reference_param": _callee("v: @&Vec<i32>", "v", "f(@&v)"),
    "borrow_param": _callee("v:& Vec<i32>", "v", "f(@&v)"),
    "pointer_param": _callee("v: *Vec<i32>", "v", "f(@v)"),
    "field": _in_main("h.v", FILL_H, VH),
    "addr_of_field": _in_main("@h.v", FILL_H, VH),
    "addr_mut_of_field": _in_main("@&h.v", FILL_H, VH),
    "nested_field": _in_main("o.h.v", "    var o: O = O {}\n    o.h.v = vec_new<i32>()\n"
                             + _pushes("o.h.v", SEED), VH + OUTER),
    "field_through_pointer": _callee("h: *VH", "h.v", "f(@h)", FILL_H, VH),
    "field_through_reference": _callee("h: @VH", "h.v", "f(@h)", FILL_H, VH),
    "field_through_borrow": _callee("h:& VH", "h.v", "f(@&h)", FILL_H, VH),
    "addr_of_field_through_pointer": _callee("h: *VH", "@h.v", "f(@h)", FILL_H, VH),
    "self_field": (GVEC + VH + "impl VH\n    fn f(self:&) -> i32\n"
                   + _body(SUM.format(it="self.v"), " " * 8) + "\n" + MAIN + FILL_H
                   + "    return h.f()\n"),
    "addr_of_self_field": (GVEC + VH + "impl VH\n    fn f(self: @VH) -> i32\n"
                           + _body(SUM.format(it="@self.v"), " " * 8) + "\n" + MAIN + FILL_H
                           + "    return h.f()\n"),
    "pointer_field": _in_main("q.p", FILL_V + "    var q: PH = PH {}\n    q.p = @v\n", PH),
    "global": _in_main("gp", _alloc_v(), GV),
    "addr_of_global": _in_main("*gp", _alloc_v(), GV),
    "global_pointer": _in_main("gp", FILL_V + "    gp = @v\n", "var gp: *Vec<i32> = null\n\n"),
    "global_struct_field": _in_main("ghp.v", _alloc_h(), GH),
    "call": _in_main("mk()", "", "fn mk() -> Vec<i32>\n" + FILL_V + "    return v\n\n"),
    "generic_call": _in_main("mk<i32>(1)", "", "fn mk<T>(a: T) -> Vec<T>\n"
                             "    var v: Vec<T> = vec_new<T>()\n    v.push(a)\n"
                             "    v.push(a + 1)\n    v.push(a + 3)\n    return v\n\n"),
    "method_call": (GVEC + "struct K\n    n: i32\n\nimpl K\n    fn mk(self: @K) -> Vec<i32>\n"
                    + _body(FILL_V, "    ") + "        return v\n\n" + MAIN
                    + "    var k: K = K {}\n" + _body(SUM.format(it="k.mk()"))),
    "field_of_a_call": _in_main("mk().v", "", VH + "fn mk() -> VH\n" + FILL_H + "    return h\n\n"),
    "generic_fn": (GVEC + "fn f<T>(v: @Vec<T>) -> i32\n" + _body(SUM.format(it="v")) + "\n" + MAIN
                   + FILL_V + "    return f<i32>(@v)\n"),
    "unannotated_reference": _in_main("r", FILL_V + "    let r = @v\n"),
    # A `let` has no storage ritz0 can name, and nothing can write to it.
    "let": _in_main("w", FILL_V + "    let w: Vec<i32> = v\n"),
    "generic_struct_field": (GVEC + GB + "fn f<T>(b: @B<T>) -> i32\n" + _body(SUM.format(it="b.v"))
                             + "\n" + MAIN + FILL_B + "    return f<i32>(@b)\n"),
    "addr_of_generic_struct_field": (GVEC + GB + "fn f<T>(b: @B<T>) -> i32\n"
                                     + _body(SUM.format(it="@b.v")) + "\n" + MAIN + FILL_B
                                     + "    return f<i32>(@b)\n"),
    "generic_struct_field_in_main": _in_main("b.v", FILL_B, GB),
    "field_of_a_let": _in_main("k.v", FILL_H + "    let k: VH = h\n", VH),
    # Each walked in place.
    "deref": _in_main("*p", FILL_V + "    var p: *Vec<i32> = @v\n"),
    # An array still owns its elements, so a move-only element is borrowed: a
    # pointer keeps the bare-place row distinct from addr_of_array_element.
    "array_element": _in_main("*p", FILL_V + "    var vs: [2]Vec<i32> = [Vec<i32> { data: null, len: 0, cap: 0 }, Vec<i32> { data: null, len: 0, cap: 0 }]\n    vs[1] = v\n    var p: *Vec<i32> = @vs[1]\n"),
    "addr_of_array_element": _in_main("@vs[1]", FILL_V + "    var vs: [2]Vec<i32> = [Vec<i32> { data: null, len: 0, cap: 0 }, Vec<i32> { data: null, len: 0, cap: 0 }]\n    vs[1] = v\n"),
}


@pytest.mark.integration
def test_ritz0s_allocator_objects_export_every_function(ritz1_bin):
    # A unit is a library module, as build.py compiles one.  Without
    # `--no-runtime` ritz0 made what isn't `pub` internal, ritzlib.memory's
    # helpers and any `impl Drop` method: a program dropping one of its types
    # had an undefined reference (HashMapI64_drop).  An internal function is a
    # local `t` symbol in its object.  ritz0 only: ritz1 keeps a Drop method
    # global by itself, and its objects are what build.py links.  The
    # compiler's own `__ritz_` helpers (@__ritz_match_trap, @__ritz_sret_copy)
    # and a generic's instances (`span_from_ptr$u8`, `Span$u8_len`) are
    # internal on purpose: every object that needs one carries its own copy.
    local = {}
    for obj in _objects("ritz0", ritz1_bin):
        out = subprocess.run(["nm", "--defined-only", obj], capture_output=True, text=True,
                             check=True).stdout
        if names := [ln.split()[-1] for ln in out.splitlines()
                     if ln.split()[1:2] == ["t"] and not ln.split()[-1].startswith("__ritz_")
                     and "$" not in ln.split()[-1]]:
            local[Path(obj).stem] = names
    assert not local, f"internal functions in the allocator's objects: {local}"


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(HOLDERS))
def test_every_holder_runs(run_with, compiler, name):
    assert run_with(compiler, name, HOLDERS[name]) == 0


# The example in §6.3, as the spec has it: an unannotated `let`, and nothing in it.
SPEC = (GVEC + "import ritzlib.io\n\nfn main() -> i32\n    let v = vec_new<i32>()\n"
        "    for item in v\n        print(\"{item}\\n\")\n    0\n")


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_the_spec_example_compiles(compile_with, compiler):
    comp, ll, _ = compile_with(compiler, "spec", SPEC)
    assert comp.returncode == 0, comp.stdout + comp.stderr
    assert ll.exists()


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_unannotated_binding_holds_a_vec(run_with, compiler):
    program = (GVEC + MAIN + "    var v = vec_new<i32>()\n" + _pushes("v", SEED)
               + _body(SUM.format(it="v")))
    assert run_with(compiler, "unannotated", program) == 0


def _check(ty: str, values: tuple) -> str:
    v0, v1, v2 = values
    return (f"    var w: {ty} = x\n    if i == 0\n        if w != {v0}\n            return 1\n"
            f"    if i == 1\n        if w != {v1}\n            return 2\n"
            f"    if i == 2\n        if w != {v2}\n            return 3\n")


def _walk(it: str, n: int, check: str) -> str:
    return (f"var i: i32 = 0\nfor x in {it}\n" + check + f"    i = i + 1\nif i != {n}\n"
            "    return 9\nreturn 0\n")


NUMBERS = sorted(set(SCALARS) - {"bool"})
FORMS = ["v", "@v"]


# `@v` is here too: it read a float as an i64, or wrote IR that didn't assemble.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("it", FORMS)
@pytest.mark.parametrize("ty", NUMBERS)
def test_a_number_is_read_at_its_own_width(run_with, compiler, it, ty):
    vs = SCALARS[ty]
    program = GVEC + MAIN + _new(ty, vs) + _body(_walk(it, 3, _check(ty, vs)))
    assert run_with(compiler, f"n_{ty}", program) == 0


# Field by field, each struct on the far side of 8 bytes from the old stride.
STRUCTS = {
    "two_bytes": ("struct S\n    a: u8\n    b: u8\n\n",
                  ("S { a: 1, b: 2 }", "S { a: 3, b: 4 }", "S { a: 5, b: 6 }"),
                  "    if x.a != ((i * 2 + 1) as u8)\n        return 1\n"
                  "    if x.b != ((i * 2 + 2) as u8)\n        return 2\n"),
    "eight_bytes": ("struct S\n    a: i32\n    b: i32\n\n",
                    ("S { a: 1, b: 2 }", "S { a: 3, b: 4 }", "S { a: 5, b: 6 }"),
                    "    if x.a != i * 2 + 1\n        return 1\n"
                    "    if x.b != i * 2 + 2\n        return 2\n"),
    "twelve_bytes": ("struct S\n    a: i32\n    b: i32\n    c: i32\n\n",
                     ("S { a: 1, b: 2, c: 3 }", "S { a: 4, b: 5, c: 6 }", "S { a: 7, b: 8, c: 9 }"),
                     "    if x.a != i * 3 + 1\n        return 1\n"
                     "    if x.c != i * 3 + 3\n        return 2\n"),
    "twenty_four_bytes": ("struct S\n    a: i64\n    b: i32\n    c: i64\n\n",
                          ("S { a: 1, b: 2, c: 3 }", "S { a: 4, b: 5, c: 6 }",
                           "S { a: 7, b: 8, c: 9 }"),
                          "    if x.a != ((i * 3 + 1) as i64)\n        return 1\n"
                          "    if x.b != i * 3 + 2\n        return 2\n"
                          "    if x.c != ((i * 3 + 3) as i64)\n        return 3\n"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("it", FORMS)
@pytest.mark.parametrize("name", sorted(STRUCTS))
def test_a_struct_is_walked_at_its_own_stride(run_with, compiler, it, name):
    pre, values, check = STRUCTS[name]
    program = GVEC + pre + MAIN + _new("S", values) + _body(_walk(it, 3, check))
    assert run_with(compiler, name, program) == 0


# The same, held in a field: the name is on the field, not on a local.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("it", ["h.v", "@h.v"])
def test_a_struct_field_vec_is_walked_at_its_stride(run_with, compiler, it):
    pre, values, check = STRUCTS["twenty_four_bytes"]
    program = (GVEC + pre + "struct H\n    k: i32\n    v: Vec<S>\n\n" + MAIN
               + "    var h: H = H {}\n    h.v = vec_new<S>()\n" + _pushes("h.v", values)
               + _body(_walk(it, 3, check)))
    assert run_with(compiler, "field", program) == 0


POINTERS = {
    # The neighbour is in the bytes a wide read would take, and `as i64` keeps them.
    "scalar": (GVEC + MAIN + "    var a: [3]i32 = [-70000, 5, 6]\n"
               "    var v: Vec<*i32> = vec_new<*i32>()\n    v.push(@a[0])\n    v.push(@a[1])\n"
               "    var t: i64 = 0\n    for x in {it}\n        t = t + (*x as i64)\n"
               "    if t != -69995\n        return 1\n    return 0\n"),
    "stride": (GVEC + MAIN + "    var a: [3]i32 = [1, 2, 4]\n"
               "    var v: Vec<*i32> = vec_new<*i32>()\n    v.push(@a[0])\n    var t: i32 = 0\n"
               "    for x in {it}\n        t = *(x + 2)\n    if t != 4\n        return 1\n"
               "    return 0\n"),
    "byte": (GVEC + MAIN + "    var a: [2]u8 = [200, 201]\n    var v: Vec<*u8> = vec_new<*u8>()\n"
             "    v.push(@a[0])\n    v.push(@a[1])\n    var t: i32 = 0\n    for x in {it}\n"
             "        var w: u8 = *x\n        if w != 200\n            if w != 201\n"
             "                return 1\n        t = t + 1\n    if t != 2\n        return 2\n"
             "    return 0\n"),
    "struct": (GVEC + "struct P\n    a: i64\n    b: i32\n\n" + MAIN + "    var p: P = P {{}}\n    p.b = 5\n"
               "    var v: Vec<*P> = vec_new<*P>()\n    v.push(@p)\n    var t: i32 = 0\n"
               "    for x in {it}\n        t = t + x.b\n    if t != 5\n        return 1\n"
               "    return 0\n"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("it", FORMS)
@pytest.mark.parametrize("name", sorted(POINTERS))
def test_a_pointer_element_knows_what_it_points_at(run_with, compiler, it, name):
    assert run_with(compiler, f"p_{name}", POINTERS[name].format(it=it)) == 0


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_vec_of_vecs(run_with, compiler):
    program = (GVEC + MAIN + _new("i32", (1, 2), "a") + _new("i32", (4,), "b")
               + "    var v: Vec<Vec<i32>> = vec_new<Vec<i32>>()\n    v.push(a)\n    v.push(b)\n"
               + _body("var t: i32 = 0\nfor r in v\n    for x in r\n        t = t + x\n"
                       "if t != 7\n    return 1\nreturn 0\n"))
    assert run_with(compiler, "vv", program) == 0


# `usize` / `isize` are names to ritz1, not primitives, and a
# Vec<usize> had no element size.  The middle value doesn't fit 32 bits.
WORDS = {"usize": (1, 5000000000, 7), "isize": (-3, 5000000000, -70000)}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("it", FORMS)
@pytest.mark.parametrize("ty", sorted(WORDS))
def test_a_word_element_is_read_at_its_width(run_with, compiler, it, ty):
    vs = WORDS[ty]
    program = GVEC + MAIN + _new(ty, vs) + _body(_walk(it, 3, _check(ty, vs)))
    assert run_with(compiler, f"w_{ty}", program) == 0


# A Vec of a user enum.  `Vec$C` was taken for a type parameter's
# placeholder, so it had no struct.  The payload enum is 16 bytes, the unit one
# 1: each is walked at its own stride.  The weights make the order count.
UNIT_ENUM = "enum U\n    A\n    Bb\n    Cc\n\n"
PAYLOAD_ENUM = "enum C\n    R(i64)\n    B\n\n"
_FILL_U = "    var v: Vec<U> = vec_new<U>()\n" + _pushes("v", ("U.A", "U.Cc", "U.Bb"))
_FILL_C = "    var v: Vec<C> = vec_new<C>()\n" + _pushes("v", ("C.R(5)", "C.B", "C.R(7)"))


# Weights each element by its position; `{{it}}` survives the first format.
_TE_WALK = ("var t: i64 = 0\nvar i: i64 = 1\nfor x in {{it}}\n    match x\n{arms}"
            "    i = i + 1\nif t != {want}\n    return 1\nreturn 0\n")
ENUM_WALKS = {
    # 1 + 30 + 200
    "unit": (UNIT_ENUM, _FILL_U, "var t: i64 = 0\nvar i: i64 = 1\nfor x in {it}\n    match x\n"
             "        U.A => t = t + i\n        U.Bb => t = t + 2 * i\n"
             "        U.Cc => t = t + 3 * i\n    i = i * 10\nif t != 231\n    return 1\n"
             "return 0\n"),
    # 5 + 200 + 21
    "payload": (PAYLOAD_ENUM, _FILL_C, "var t: i64 = 0\nvar i: i64 = 1\nfor x in {it}\n"
                "    match x\n        C.R(n) => t = t + n * i\n        C.B => t = t + 100 * i\n"
                "    i = i + 1\nif t != 226\n    return 1\nreturn 0\n"),
    # prism's shape: Vec<WindowEvent>, Vec<DrawCommand>.  A longer name was never
    # taken for a placeholder, but was walked at no stride all the same.
    "named": ("enum Event\n    Key(i32)\n    Quit\n\n",
              "    var v: Vec<Event> = vec_new<Event>()\n"
              + _pushes("v", ("Event.Key(5)", "Event.Quit", "Event.Key(7)")),
              "var t: i32 = 0\nvar i: i32 = 1\nfor x in {it}\n    match x\n"
              "        Event.Key(k) => t = t + k * i\n        Event.Quit => t = t + 100 * i\n"
              "    i = i + 1\nif t != 226\n    return 1\nreturn 0\n"),
    # A Vec of an Option / Result, walked at the tagged enum's own
    # stride (2 bytes for Option<u8>, 16 for Option<i64> and Result<i64, i32>).
    # ritz1 refused the element: a tagged enum is no struct find_struct knows.
    # 200 + 200 + 21
    "option_u8": ("", _new("Option<u8>", ("Some(200)", "None", "Some(7)")),
                  _TE_WALK.format(arms="        Some(n) => t = t + n as i64 * i\n"
                                  "        None => t = t + 100 * i\n", want=421)),
    # 12 + 200 - 15000000000
    "option_i64": ("", _new("Option<i64>", ("Some(12)", "None", "Some(-5000000000)")),
                   _TE_WALK.format(arms="        Some(n) => t = t + n * i\n"
                                   "        None => t = t + 100 * i\n", want=-14999999788)),
    # 5000000000 - 6000 + 21
    "result": ("", _new("Result<i64, i32>", ("Ok(5000000000)", "Err(-3)", "Ok(7)")),
               _TE_WALK.format(arms="        Ok(n) => t = t + n * i\n"
                               "        Err(e) => t = t + e as i64 * 1000 * i\n",
                               want=4999994021)),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("it", FORMS)
@pytest.mark.parametrize("name", sorted(ENUM_WALKS))
def test_an_enum_element_is_walked_at_its_stride(run_with, compiler, it, name):
    pre, fill, walk = ENUM_WALKS[name]
    program = GVEC + pre + MAIN + fill + _body(walk.format(it=it))
    assert run_with(compiler, f"e_{name}", program) == 0


# The same, with no `for`.  Each failed to compile on ritz1 before
# any loop was involved.  The values are what ritz0 returns.
NO_LOOP = {
    "enum_vec_get": (GVEC + UNIT_ENUM + MAIN + _FILL_U + "    let g: U = v.get(1)\n"
                     "    match g\n        U.Cc => 0\n        _ => 1\n", 0),
    "enum_vec_push": (GVEC + UNIT_ENUM + MAIN + "    var v: Vec<U> = vec_new<U>()\n"
                      "    v.push(U.Bb)\n    let g: U = v.get(0)\n"
                      "    match g\n        U.Bb => 0\n        _ => 1\n", 0),
    "enum_len": (GVEC + UNIT_ENUM + MAIN + _FILL_U + "    return v.len as i32\n", 3),
    "payload_enum_vec_get": (GVEC + PAYLOAD_ENUM + MAIN + _FILL_C
                             + "    let g: C = v.get(2)\n    match g\n"
                             "        C.R(n) => n as i32\n        C.B => 100\n", 7),
    "usize_push_get_len": (GVEC + MAIN + "    var v: Vec<usize> = vec_new<usize>()\n"
                           "    v.push(5000000000)\n    v.push(7)\n"
                           "    let g: usize = v.get(0)\n    if g != 5000000000\n"
                           "        return 1\n    return v.len as i32\n", 2),
    "generic_struct_field_len": (GVEC + GB + "fn f<T>(b: @B<T>) -> i32\n"
                                 "    return b.v.len as i32\n\n" + MAIN + FILL_B
                                 + "    return f<i32>(@b)\n", 3),
    "generic_struct_field_len_in_main": (GVEC + GB + MAIN + FILL_B + "    return b.v.len as i32\n",
                                         3),
    # Only the field names `Vec$u16`: nothing else instantiates it.  The Vec
    # field is concrete (see GB), written whole because Vec has Drop.
    "generic_struct_field_layout": (GVEC + GB16 + MAIN + "    var b: B<u16> = B<u16> { k: 4 }\n"
                                    "    return b.k\n", 4),
    "generic_struct_of_an_enum": (GVEC + UNIT_ENUM + GBU + "fn f<T>(b: @B<T>) -> i32\n"
                                  "    return b.v.len as i32\n\n" + MAIN
                                  + "    var b: B<U> = B<U> { k: 0, v: vec_new<U>() }\n"
                                  "    b.v.push(U.A)\n    b.v.push(U.Cc)\n"
                                  "    return f<U>(@b)\n", 2),
    # A Vec of an Option / Result.  `vec_push$Option$i64`'s `data + i`
    # had "element size of pointee unknown": a tagged enum is no struct ritz1 finds.
    # The AGAST repro: a None pushed, read back, and the length.
    "option_none_push_get_len": (GVEC + MAIN + "    var v: Vec<Option<i64>> = vec_new<Option<i64>>()\n"
                                 "    let o: Option<i64> = None\n    v.push(o)\n"
                                 "    let b: Option<i64> = v.get(0)\n"
                                 "    match b\n        Some(n) => return 9\n        None => pass\n"
                                 "    return v.len() as i32\n", 1),
}

# Some and None round-trip through a Vec of each tagged enum, at its
# own stride: Option<u8> is 2 bytes, Option<i32> 8, Option<i64> 16, Result<i64, i32>
# 16.  The middle element is the other variant, so a stride off by any amount reads
# the wrong tag or payload.  Each value is checked; the return is what ritz0 gives.
_TE_ROWS = {
    "option_u8": ("Option<u8>", ("Some(200)", "None", "Some(7)"),
                  "        Some(n) => t = t + n as i64 * i\n        None => t = t + 100 * i\n",
                  200 + 200 + 21),
    "option_i32": ("Option<i32>", ("Some(-70000)", "None", "Some(7)"),
                   "        Some(n) => t = t + n as i64 * i\n        None => t = t + 100 * i\n",
                   -70000 + 200 + 21),
    "option_i64": ("Option<i64>", ("Some(12)", "None", "Some(-5000000000)"),
                   "        Some(n) => t = t + n * i\n        None => t = t + 100 * i\n",
                   12 + 200 - 15000000000),
    "result_i64_i32": ("Result<i64, i32>", ("Ok(5000000000)", "Err(-3)", "Ok(7)"),
                       "        Ok(n) => t = t + n * i\n        Err(e) => t = t + e as i64 * 1000 * i\n",
                       5000000000 - 6000 + 21),
}


def _te_program(ty: str, values, arms: str, want: int) -> str:
    """Push `values`, read each back with vec_get, weight by position, compare to want."""
    pushes = "".join(f"    v.push({x})\n" for x in values)
    reads = "".join(f"    i = {k + 1}\n    match v.get({k})\n" + arms
                    for k in range(len(values)))
    return (GVEC + MAIN + f"    var v: Vec<{ty}> = vec_new<{ty}>()\n" + pushes
            + "    var t: i64 = 0\n    var i: i64 = 0\n" + reads
            + f"    if t != {want}\n        return 1\n    return v.len as i32\n")


for _name, (_ty, _vs, _arms, _want) in _TE_ROWS.items():
    NO_LOOP[f"{_name}_round_trip"] = (_te_program(_ty, _vs, _arms, _want), 3)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(NO_LOOP))
def test_a_vec_ritz1_had_no_struct_for(run_with, compiler, name):
    program, want = NO_LOOP[name]
    assert run_with(compiler, name, program) == want


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("it", FORMS)
def test_a_bool_element_is_a_condition(run_with, compiler, it):
    program = (GVEC + MAIN + "    var v: Vec<bool> = vec_new<bool>()\n"
               + _pushes("v", ("true", "false", "true"))
               + _body(f"var t: i32 = 0\nfor x in {it}\n    if x\n        t = t + 1\n"
                       "if t != 2\n    return 1\nreturn 0\n"))
    assert run_with(compiler, "bools", program) == 0


_DROPS = """\
struct D
    x: i32

var drops: i32 = 0

impl Drop for D
    fn drop(self:&)
        drops = drops + 1

"""


# The binding is a view of an element, as over an array.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_move_only_element_is_not_dropped_by_the_loop(run_with, compiler):
    # `d` is built whole: a D has its own drop, so `var d: D` then `d.x = 5`
    # is a store into an unwritten D (§13.6).
    program = (GVEC + _DROPS + MAIN + "    var v: Vec<D> = vec_new<D>()\n    var d = D { x: 5 }\n"
               "    v.push(d)\n"
               + _body("var t: i32 = 0\nfor e in v\n    t = t + e.x\nif t != 5\n    return 1\n"
                       "if drops != 0\n    return 2\nreturn 0\n"))
    assert run_with(compiler, "drops", program) == 0


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_struct_binding_is_a_let(compile_with, compiler):
    pre, values, _ = STRUCTS["eight_bytes"]
    program = (GVEC + pre + MAIN + _new("S", values)
               + "    for x in v\n        x.a = 5\n    return 0\n")
    comp, ll, _ = compile_with(compiler, "store", program)
    assert comp.returncode != 0
    assert not ll.exists()
    assert "`let`" in comp.stdout + comp.stderr


# Trips, with `push` in the body while there's room: 3 was walking a copy, and 6
# sees the new `len`.  The method receiver auto-borrows its place, so this is
# the one call shape now that the free `vec_push` is gone;
# `_TRIPS_AT` keeps the rows that spell the `@&` borrow explicitly.
_TRIPS = "var n: i32 = 0\nfor x in {it}\n    if n < 3\n        {place}.push(x)\n    n = n + 1\nreturn n\n"
_TRIPS_AT = _TRIPS


def _trips_in(sig: str, it: str, place: str, call: str, fill: str = FILL_V, pre: str = "") -> str:
    return (GVEC + pre + f"fn f({sig}) -> i32\n" + _body(_TRIPS.format(it=it, place=place)) + "\n"
            + MAIN + fill + f"    return {call}\n")


PUSHES = {
    "local": (GVEC + MAIN + FILL_V + "    var p: *Vec<i32> = @v\n"
              + _body(_TRIPS.format(it="v", place="(*p)"))),
    # A bare by-value iterable is moved into the loop, so the body's push goes
    # through a pointer taken before it: the loop still walks `v` in place.
    "by_value_param": (GVEC + "fn f(v: Vec<i32>) -> i32\n    var p: *Vec<i32> = @v\n"
                       + _body(_TRIPS.format(it="v", place="(*p)")) + "\n" + MAIN + FILL_V
                       + "    return f(v)\n"),
    "borrow_param": _trips_in("v:& Vec<i32>", "v", "v", "f(@&v)"),
    "mut_reference_param": _trips_in("v: @&Vec<i32>", "v", "v", "f(@&v)"),
    "pointer_param": _trips_in("v: *Vec<i32>", "v", "v", "f(@v)"),
    "field": (GVEC + VH + MAIN + FILL_H + "    var p: *Vec<i32> = @h.v\n"
              + _body(_TRIPS.format(it="h.v", place="(*p)"))),
    "nested_field": (GVEC + VH + OUTER + MAIN + "    var o: O = O {}\n    o.h.v = vec_new<i32>()\n"
                     + _pushes("o.h.v", SEED) + "    var p: *Vec<i32> = @o.h.v\n"
                     + _body(_TRIPS.format(it="o.h.v", place="(*p)"))),
    "field_through_pointer": _trips_in("h: *VH", "h.v", "h.v", "f(@h)", FILL_H, VH),
    "field_through_borrow": _trips_in("h:& VH", "h.v", "h.v", "f(@&h)", FILL_H, VH),
    "field_through_two_levels": (GVEC + VH + "fn f(p: **VH, h: *VH) -> i32\n"
                                 + _body(_TRIPS.format(it="p.v", place="h.v")) + "\n" + MAIN + FILL_H
                                 + "    var q: *VH = @h\n    return f(@q, @h)\n"),
    "self_field": (GVEC + VH + "impl VH\n    fn f(self:&) -> i32\n"
                   + _body(_TRIPS.format(it="self.v", place="self.v"), " " * 8) + "\n" + MAIN
                   + FILL_H + "    return h.f()\n"),
    "global": (GVEC + GV + MAIN + _alloc_v()
               + _body(_TRIPS_AT.format(it="gp", place="(*gp)"))),
    "global_struct_field": (GVEC + GH + MAIN + _alloc_h()
                            + _body(_TRIPS_AT.format(it="ghp.v", place="ghp.v"))),
    "addr_of_local": GVEC + MAIN + FILL_V + _body(_TRIPS.format(it="@v", place="v")),
    "addr_of_field": GVEC + VH + MAIN + FILL_H + _body(_TRIPS.format(it="@h.v", place="h.v")),
    "addr_of_global": (GVEC + GV + MAIN + _alloc_v()
                       + _body(_TRIPS_AT.format(it="*gp", place="(*gp)"))),
    "pointer_field": (GVEC + PH + MAIN + FILL_V + "    var q: PH = PH {}\n    q.p = @v\n"
                      + _body(_TRIPS.format(it="q.p", place="v"))),
    "deref": (GVEC + MAIN + FILL_V + "    var p: *Vec<i32> = @v\n"
              + _body(_TRIPS.format(it="*p", place="v"))),
    "array_element": (GVEC + MAIN + FILL_V + "    var vs: [2]Vec<i32> = [Vec<i32> { data: null, len: 0, cap: 0 }, Vec<i32> { data: null, len: 0, cap: 0 }]\n    vs[1] = v\n    var p: *Vec<i32> = @vs[1]\n"
                      + _body(_TRIPS.format(it="*p", place="(*p)"))),
    # A place reached through a call, a Vec or a Box.
    "vec_element": (GVEC + MAIN + FILL_V + "    var vv: Vec<Vec<i32>> = vec_new<Vec<i32>>()\n"
                    "    vv.push(v)\n" + _body(_TRIPS_AT.format(it="vv[0]", place="vv[0]"))),
    "field_of_a_pointer_call": (GVEC + GH + "fn mkp() -> *VH\n    return ghp\n\n"
                                + MAIN + _alloc_h() + _body(_TRIPS_AT.format(it="mkp().v", place="ghp.v"))),
    "deref_of_a_call": (GVEC + GV + "fn mkp() -> *Vec<i32>\n    return gp\n\n" + MAIN
                        + _alloc_v() + _body(_TRIPS_AT.format(it="*mkp()", place="(*gp)"))),
    # LARB R17: `b.v` reaches through the Box by its `Deref`.
    "field_behind_a_box": (GVEC + "struct Box<T>\n    ptr: *T\n\n"
                           "impl<T> Deref for Box<T>\n    fn deref(self: @Box<T>) -> @T\n"
                           "        @*self.ptr\n\n" + VH + MAIN + FILL_H
                           + "    var b: Box<VH> = Box<VH> {}\n    b.ptr = @h\n"
                           + _body(_TRIPS.format(it="b.v", place="h.v"))),
}
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(PUSHES))
def test_a_push_in_the_body_is_seen(run_with, compiler, name):
    assert run_with(compiler, name, PUSHES[name]) == 6


# `vv[i]`'s index, and the call `*mkp()` derefs, run once, before
# the loop.  The trip count, or 0 when either ran other than once.
_ONCE = "var calls: i32 = 0\n\nfn at(i: i64) -> i64\n    calls = calls + 1\n    return i\n\n"
_ONCE_TRIPS = "var n: i32 = 0\nfor x in {it}\n    n = n + 1\nif calls != 1\n    return 0\nreturn n\n"


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name,program", [
    ("vec_element", GVEC + _ONCE + MAIN + FILL_V + "    var vv: Vec<Vec<i32>> = vec_new<Vec<i32>>()\n"
     "    vv.push(vec_new<i32>())\n    vv.push(v)\n" + _body(_ONCE_TRIPS.format(it="vv[at(1)]"))),
    ("deref_of_a_call", GVEC + GV + _ONCE
     + "fn mkp() -> *Vec<i32>\n    at(0)\n    return gp\n\n"
     + MAIN + _alloc_v() + _body(_ONCE_TRIPS.format(it="*mkp()"))),
], ids=["vec_element", "deref_of_a_call"])
def test_what_names_the_header_runs_once(run_with, compiler, name, program):
    assert run_with(compiler, name, program) == 3


# An rvalue's header is its own: `gp` growing is no write to it.  The buffer is
# still shared, so what it sees of the elements is what's there.  The heap Vec's
# capacity is big enough that the pushes don't realloc, so the shared buffer
# stays the one the call result's header names.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_call_results_header_is_its_own(run_with, compiler):
    program = (GVEC + GV + "fn mk() -> Vec<i32>\n"
               "    return Vec<i32> { data: gp.data, len: gp.len, cap: gp.cap }\n\n"
               + MAIN
               + "    let p: *Vec<i32> = malloc(sizeof(Vec<i32>)) as *Vec<i32>\n"
               + "    let buf: *i32 = malloc(64) as *i32\n"
               + "    *p = Vec<i32> { data: buf, len: 0, cap: 16 }\n"
               + "    p.push(1)\n    p.push(2)\n"
               + "    p.push(4)\n    gp = p\n"
               + _body(_TRIPS_AT.format(it="mk()", place="(*gp)")))
    assert run_with(compiler, "own_header", program) == 3


# A slice is a view made there and then: a value, though it's written like a place.
_SPAN_OF_A = ("import ritzlib.span\n\n" + MAIN + "    var a: [3]i32 = [1, 2, 4]\n"
              "    var s: Span<i32> = span_from_ptr<i32>(@a[0], 3)\n    var t: i32 = 0\n"
              "    for x in s[1..3]\n        t = t + x\n    return t\n")


# ritz1 types a field of `s.slice(lo, hi)`'s result.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_slice_is_walked(run_with, compiler):
    assert run_with(compiler, "slice", _SPAN_OF_A) == 6


def _moves(it: str, place: str) -> str:
    """Eight 1s, and a push on the first pass big enough to move the buffer.

    Every element is checked, at the index it should be at: the 1s are read after
    the move, out of the new buffer, and a read of the old one finds what `free`
    left there.
    """
    return ("var n: i32 = 0\nvar t: i64 = 0\n"
            f"for x in {it}\n    if n == 0\n        for k in 0..100000\n"
            f"            {place}.push(2)\n"
            "    if n < 8\n        if x != 1\n            return 1\n"
            "    else\n        if x != 2\n            return 2\n"
            "    t = t + (x as i64)\n    n = n + 1\n"
            "if n != 100008\n    return 3\nif t != 200008\n    return 4\nreturn 0\n")


_EIGHT = "    var v: Vec<i32> = vec_new<i32>()\n    for k in 0..8\n        v.push(1)\n"
_EIGHT_H = "    var h: VH = VH {}\n    h.v = vec_new<i32>()\n    for k in 0..8\n        h.v.push(1)\n"
MOVES = {
    "local": (GVEC + MAIN + _EIGHT + "    var p: *Vec<i32> = @v\n"
              + _body(_moves("v", "(*p)"))),
    "addr_of_local": GVEC + MAIN + _EIGHT + _body(_moves("@v", "v")),
    "field": (GVEC + VH + MAIN + _EIGHT_H + "    var p: *Vec<i32> = @h.v\n"
              + _body(_moves("h.v", "(*p)"))),
    "addr_of_field": GVEC + VH + MAIN + _EIGHT_H + _body(_moves("@h.v", "h.v")),
    "reference_param": (GVEC + "fn f(v: @&Vec<i32>) -> i32\n" + _body(_moves("v", "v")) + "\n" + MAIN
                        + _EIGHT + "    return f(@&v)\n"),
    "borrow_param": (GVEC + "fn f(v:& Vec<i32>) -> i32\n" + _body(_moves("v", "v")) + "\n" + MAIN
                     + _EIGHT + "    return f(@&v)\n"),
    "by_value_param": (GVEC + "fn f(v: Vec<i32>) -> i32\n    var p: *Vec<i32> = @v\n"
                       + _body(_moves("v", "(*p)")) + "\n" + MAIN + _EIGHT + "    return f(v)\n"),
    "field_through_pointer": (GVEC + VH + "fn f(h: *VH) -> i32\n" + _body(_moves("h.v", "h.v")) + "\n"
                              + MAIN + _EIGHT_H + "    return f(@h)\n"),
    "self_field": (GVEC + VH + "impl VH\n    fn f(self:&) -> i32\n"
                   + _body(_moves("self.v", "self.v"), " " * 8) + "\n" + MAIN + _EIGHT_H
                   + "    return h.f()\n"),
}


# Safe, not refused.  Nothing from before the push is kept.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(MOVES))
def test_a_push_that_moves_the_buffer(run_with, compiler, name):
    assert run_with(compiler, name, MOVES[name]) == 0


# A struct element, wider than the binding's old i64 slot.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_struct_binding_survives_the_move(run_with, compiler):
    pre, values, _ = STRUCTS["twenty_four_bytes"]
    program = (GVEC + pre + MAIN + _new("S", values) + "    let w: S = S { a: 7, b: 8, c: 9 }\n"
               + "    var p: *Vec<S> = @v\n"
               + _body("var t: i64 = 0\nvar n: i32 = 0\nfor x in v\n    if n == 0\n"
                       "        for k in 0..100000\n            (*p).push(w)\n"
                       "    if n == 0\n        if x.c != 3\n            return 1\n"
                       "    n = n + 1\nif n != 100003\n    return 2\nreturn 0\n"))
    assert run_with(compiler, "moved_s", program) == 0


# The elements were always shared.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("it", FORMS)
def test_an_element_write_in_the_body_is_seen(run_with, compiler, it):
    # A bare `v` is moved into the loop, so the write goes through a pointer
    # taken before it; `@v` is a view and writes `v` directly.
    if it == "v":
        fill, write = FILL_V + "    var p: *Vec<i32> = @v\n", "    (*p).set(2, 50)\n"
    else:
        fill, write = FILL_V, "    v.set(2, 50)\n"
    program = (GVEC + MAIN + fill
               + _body(f"var t: i32 = 0\nfor x in {it}\n" + write + "    t = t + x\nreturn t\n"))
    assert run_with(compiler, "set", program) == 53


# `@v` walks the Vec in place without moving it, so the body may shrink or
# reassign the header it is reading.  The `assign` body builds its Vec inside
# the loop: a move-only `w` can only be moved once.
_ADJUST = (GVEC + MAIN + FILL_V
           + "    var n: i32 = 0\n    for x in @v\n        n = n + 1\n{body}    return n\n")


# Anything that changes the header, not only a push.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name,body,trips", [
    ("pop", "        v.pop()\n", 2),
    ("clear", "        v.clear()\n", 1),
    ("assign", "        var w: Vec<i32> = vec_new<i32>()\n        w.push(1)\n        v = w\n", 1),
    # A raw-memory `deinit` (the API's remaining use) zeroes the header, so
    # the loop ends after one pass; the scope's Drop then finds `data == null`
    # and frees nothing twice. An owned binding is freed by the compiler.
    ("drop", "        let vp: *Vec<i32> = @&v\n        vp.deinit()\n", 1),
], ids=["pop", "clear", "assign", "drop"])
def test_a_shorter_header_ends_the_loop(run_with, compiler, name, body, trips):
    assert run_with(compiler, name, _ADJUST.format(body=body)) == trips


# A view is the same: a `for` over a StrView sees it reassigned.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_view_written_in_the_body_is_seen(run_with, compiler):
    program = (MAIN + "    var s: StrView = \"abc\"\n    let e: StrView = \"a\"\n    var n: i32 = 0\n"
               "    for b in s\n        s = e\n        n = n + 1\n    return n\n")
    assert run_with(compiler, "view", program) == 1


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_view_field_written_in_the_body_is_seen(run_with, compiler):
    program = ("struct W\n    k: i32\n    s: StrView\n\n" + MAIN
               + "    let e: StrView = \"a\"\n    var w: W\n    w.s = \"abc\"\n"
               "    var n: i32 = 0\n    for b in w.s\n        w.s = e\n        n = n + 1\n"
               "    return n\n")
    assert run_with(compiler, "view_field", program) == 1


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_call_is_evaluated_once(run_with, compiler):
    program = (GVEC + "var calls: i32 = 0\n\nfn mk() -> Vec<i32>\n    calls = calls + 1\n" + FILL_V
               + "    return v\n\n" + MAIN
               + _body("var t: i32 = 0\nfor x in mk()\n    t = t + x\nif t != 7\n    return 1\n"
                       "if calls != 1\n    return 2\nreturn 0\n"))
    assert run_with(compiler, "once", program) == 0


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_fields_base_is_evaluated_once(run_with, compiler):
    program = (GVEC + VH + "var calls: i32 = 0\n\nfn mk() -> VH\n    calls = calls + 1\n" + FILL_H
               + "    return h\n\n" + MAIN
               + _body("var t: i32 = 0\nfor x in mk().v\n    t = t + x\nif t != 7\n    return 1\n"
                       "if calls != 1\n    return 2\nreturn 0\n"))
    assert run_with(compiler, "base_once", program) == 0


# The iterable is evaluated once: the loop walks the Vec `p` pointed at to begin
# with.  It's that Vec's writes it sees, not `p`'s.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_the_loop_doesnt_follow_a_repointed_reference(run_with, compiler):
    program = (GVEC + MAIN + FILL_V + "    var u: Vec<i32> = vec_new<i32>()\n"
               "    var p: *Vec<i32> = @v\n"
               + _body("var t: i32 = 0\nfor x in p\n    p = @u\n    t = t + x\n"
                       "if t != 7\n    return 1\nreturn 0\n"))
    assert run_with(compiler, "repoint", program) == 0


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("it", FORMS)
def test_an_empty_vec_is_no_trips(run_with, compiler, it):
    program = (GVEC + MAIN + "    var v: Vec<i32> = vec_new<i32>()\n"
               + _body(f"for x in {it}\n    return 1\nreturn 0\n"))
    assert run_with(compiler, "empty", program) == 0


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_vec_can_be_walked_again(run_with, compiler):
    # Walking is a borrow of a move-only Vec, so both loops borrow it.
    program = (GVEC + MAIN + FILL_V + _body("var t: i32 = 0\nfor x in @v\n    t = t + x\n"
                                            "for x in @v\n    t = t + x\n"
                                            "return t + (v.len as i32)\n"))
    assert run_with(compiler, "again", program) == 17


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("it", FORMS)
def test_break_and_continue(run_with, compiler, it):
    program = (GVEC + MAIN + _new("i32", (1, 2, 4, 8))
               + _body(f"var t: i32 = 0\nfor x in {it}\n    if x == 2\n        continue\n"
                       "    if x == 4\n        break\n    t = t + x\n"
                       "if t != 1\n    return 1\nreturn 0\n"))
    assert run_with(compiler, "control", program) == 0


# At 16 bytes a pass, a slot left in the loop overruns the stack.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_call_results_slot_does_not_grow_the_stack(run_with, compiler):
    program = (GVEC + "fn mk() -> StrView\n    return \"ab\"\n\n" + MAIN
               + _body("var t: i32 = 0\nvar i: i32 = 0\nwhile i < 2000000\n"
                       "    for x in mk()\n        t = t + 1\n    i = i + 1\n"
                       "if t != 4000000\n    return 1\nreturn 0\n"))
    assert run_with(compiler, "stack", program) == 0


_BYTES = "var t: i32 = 0\nfor b in {it}\n    t = t + (b as i32)\nreturn t\n"
_SV = "    let s: StrView = \"ab\"\n"
_W = "struct W\n    k: i32\n    s: StrView\n\n"

# 97 + 98.
VIEWS = {
    "strview": MAIN + _SV + _body(_BYTES.format(it="s")),
    "as_bytes": MAIN + _SV + _body(_BYTES.format(it="s.as_bytes()")),
    "strview_param": ("fn f(s: StrView) -> i32\n" + _body(_BYTES.format(it="s")) + "\n" + MAIN
                      + "    return f(\"ab\")\n"),
    "strview_reference": ("fn f(s: @StrView) -> i32\n" + _body(_BYTES.format(it="s")) + "\n" + MAIN
                          + _SV + "    return f(@s)\n"),
    "strview_field": (_W + MAIN + "    var w: W\n    w.s = \"ab\"\n"
                      + _body(_BYTES.format(it="w.s"))),
    "addr_of_strview_field": (_W + MAIN + "    var w: W\n    w.s = \"ab\"\n"
                              + _body(_BYTES.format(it="@w.s"))),
    "as_bytes_through_a_reference": ("fn f(s: @StrView) -> i32\n"
                                     + _body(_BYTES.format(it="s.as_bytes()")) + "\n" + MAIN + _SV
                                     + "    return f(@s)\n"),
    "imported_strview": ("import ritzlib.strview\n\n" + MAIN + _SV + _body(_BYTES.format(it="s"))),
    "strview_const": "const S: StrView = \"ab\"\n\n" + MAIN + _body(_BYTES.format(it="S")),
    "string_literal": MAIN + _body(_BYTES.format(it="\"ab\"")),
    "span": ("import ritzlib.span\n\n" + MAIN + "    var a: [2]u8 = [97, 98]\n"
             "    var s: Span<u8> = span_from_ptr<u8>(@a[0], 2)\n" + _body(_BYTES.format(it="s"))),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(VIEWS))
def test_a_view_walks_its_bytes(run_with, compiler, name):
    assert run_with(compiler, name, VIEWS[name]) == 195


# ritz1 alone: ritz0 fails to store the `@s` of a StrView.  The values are the
# programs'.  A local can't take a global's name, so `for` reading a
# local over a global is test_ritz1_for_iterable.py's refusal now.
RITZ1_RUNS = {
    "addr_of_strview": (MAIN + _SV + _body(_BYTES.format(it="@s")), 195),
    # 200 and its neighbour: a wide read isn't 200, nor a sign-extended one.
    "a_byte_pointer_reads_a_byte": (GVEC + MAIN + "    var a: [2]u8 = [200, 201]\n"
                                    "    var v: Vec<*u8> = vec_new<*u8>()\n    v.push(@a[0])\n"
                                    "    var t: i32 = 0\n    for x in v\n"
                                    "        t = *x as i32\n    if t != 200\n        return 1\n"
                                    "    return 0\n", 0),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", RITZ1S)
@pytest.mark.parametrize("name", sorted(RITZ1_RUNS))
def test_ritz1_runs(run_with, compiler, name):
    program, want = RITZ1_RUNS[name]
    assert run_with(compiler, name, program) == want


# A byte is unsigned: 200 isn't -56.  ritz0 sign-extended a `for` binding:
# its rows are test_ritz0_a_byte_widens_unsigned.
_WIDE = (MAIN + "    var a: [2]u8 = [200, 97]\n    var s: StrView\n    s.ptr = @a[0]\n    s.len = 2\n"
         "    var t: i32 = 0\n    for b in s\n        t = t + (b as i32)\n"
         "    if t != 297\n        return 1\n    return 0\n")


@pytest.mark.integration
@pytest.mark.parametrize("compiler", RITZ1S)
def test_a_byte_widens_unsigned(run_with, compiler):
    assert run_with(compiler, "wide", _WIDE) == 0


# Ritz0's `for` binding keeps its element's Ritz type, so a u8 widens
# with zext over each kind of iterable it walks.  ritz1's rows are above.
_A2 = "    var a: [2]u8 = [200, 201]\n"
_CHECK = "    if t != 200\n        return 1\n    return 0\n"
RITZ0_BYTES = {
    "array": MAIN + _A2 + "    var t: i32 = 0\n    for b in a\n        t = b as i32\n        break\n" + _CHECK,
    "vec": (GVEC + MAIN + "    var v: Vec<u8> = vec_new<u8>()\n    v.push(200)\n"
            "    var t: i32 = 0\n    for b in v\n        t = b as i32\n" + _CHECK),
    "array_pointer": (MAIN + _A2 + "    var p: *[2]u8 = @a\n    var t: i32 = 0\n    for b in p\n"
                      "        t = b as i32\n        break\n" + _CHECK),
    "strview": _WIDE,
    "byte_pointer": RITZ1_RUNS["a_byte_pointer_reads_a_byte"][0],
}


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(RITZ0_BYTES))
def test_ritz0_a_byte_widens_unsigned(run_with, name):
    assert run_with("ritz0", name, RITZ0_BYTES[name]) == 0


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_span_of_a_wider_element(run_with, compiler):
    pre, values, check = STRUCTS["twelve_bytes"]
    program = ("import ritzlib.span\n" + GVEC + pre + MAIN + _new("S", values)
               + "    var s: Span<S> = span_from_ptr<S>(v.data, 3)\n" + _body(_walk("s", 3, check)))
    assert run_with(compiler, "span_s", program) == 0


# A user's `as_bytes` isn't the builtin one.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_users_as_bytes_is_not_a_span(compile_with, compiler):
    program = ("struct U\n    n: i32\n\nimpl U\n    fn as_bytes(self: @U) -> i32\n        return 1\n\n"
               + MAIN + "    var u: U = U {}\n    var t: i32 = 0\n    for b in u.as_bytes()\n"
               "        t = t + 1\n    return t\n")
    comp, ll, _ = compile_with(compiler, "user", program)
    _is_refused(comp, ll, not_iterable("i32"), program)


# ritz0 walks anything that opens with a pointer and an integer; ritz1 only
# takes the types it knows.
ONLY_RITZ0_WALKS = {
    "user_struct": ("struct L\n    d: *i32\n    n: i64\n\n" + MAIN + "    var l: L = L {}\n    var t: i32 = 0\n"
                    "    for x in l\n        t = t + 1\n    return t\n"),
    "narrow_len": ("struct Vec<T>\n    data: *T\n    len: i32\n\n" + MAIN
                   + "    var v: Vec<i32> = Vec<i32> {}\n    var t: i32 = 0\n    for x in v\n"
                   "        t = t + 1\n    return t\n"),
}

NO_FIELD = (GVEC + VH + MAIN + "    var h: VH = VH {}\n    var t: i32 = 0\n    for x in h.nope\n"
            "        t = t + 1\n    return t\n")

# Not a header, whatever it looks like, and the type each compiler names.
NOT_A_HEADER_TYPE = {"len_first": "Vec$i32", "no_pointer": "Vec$i32", "scalar_call": "i32",
                     "addr_of_pointer_field": "@*Vec$i32", "pointer_to_pointer": "**Vec$i32"}
NOT_A_HEADER = {
    "len_first": ("struct Vec<T>\n    len: i64\n    data: *T\n\n" + MAIN
                  + "    var v: Vec<i32> = Vec<i32> {}\n    var t: i32 = 0\n    for x in v\n"
                  "        t = t + 1\n    return t\n"),
    "no_pointer": ("struct Vec<T>\n    len: i64\n    cap: i64\n    x: T\n\n" + MAIN
                   + "    var v: Vec<i32> = Vec<i32> {}\n    var t: i32 = 0\n    for x in v\n"
                   "        t = t + 1\n    return t\n"),
    "addr_of_pointer_field": (GVEC + PH + MAIN + "    var q: PH = PH {}\n    var t: i32 = 0\n"
                              "    for x in @q.p\n        t = t + 1\n    return t\n"),
    "scalar_call": ("fn mk() -> i32\n    return 1\n\n" + MAIN + "    var t: i32 = 0\n"
                    "    for x in mk()\n        t = t + 1\n    return t\n"),
    "pointer_to_pointer": (GVEC + "fn f(v: **Vec<i32>) -> i32\n    var t: i32 = 0\n    for x in v\n"
                           "        t = t + 1\n    return t\n\n" + MAIN + "    return 0\n"),
}


# A `*[N]Vec<T>` is a pointer to an array, whose elements are Vecs: 3 + 0.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_pointer_to_an_array_of_vecs_walks_the_vecs(run_with, compiler):
    program = (GVEC + "fn f(vs: *[2]Vec<i32>) -> i32\n    var t: i32 = 0\n    for x in vs\n"
               "        t = t + (x.len as i32) * 10 + 1\n    return t\n\n" + MAIN + FILL_V
               + "    var vs: [2]Vec<i32> = [Vec<i32> { data: null, len: 0, cap: 0 }, Vec<i32> { data: null, len: 0, cap: 0 }]\n    vs[0] = v\n    vs[1] = vec_new<i32>()\n"
               "    return f(@vs)\n")
    assert run_with(compiler, "array_of_vecs", program) == 32


@pytest.mark.integration
@pytest.mark.parametrize("compiler", RITZ1S)
@pytest.mark.parametrize("name", sorted(ONLY_RITZ0_WALKS))
def test_a_header_of_the_programs_own_is_refused(compile_with, compiler, name):
    comp, ll, _ = compile_with(compiler, name, ONLY_RITZ0_WALKS[name])
    _is_refused(comp, ll, UNSUPPORTED, ONLY_RITZ0_WALKS[name])


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(NOT_A_HEADER))
def test_anything_else_is_refused(compile_with, compiler, name):
    comp, ll, _ = compile_with(compiler, name, NOT_A_HEADER[name])
    _is_refused(comp, ll, not_iterable(NOT_A_HEADER_TYPE[name]), NOT_A_HEADER[name])


# A field that isn't there is refused as one, before the `for` is.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", RITZ1S)
def test_a_missing_field_is_refused_at_the_field(compile_with, compiler):
    comp, ll, _ = compile_with(compiler, "no_field", NO_FIELD)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0 and not ll.exists(), out
    assert "main.ritz:11:16: error: `VH` has no field `nope`" in out, out


_T = "    var t: i32 = 0\n    for x in {it}\n        t = t + 1\n    return t\n"


# Two pointers from the header is no iterable, however it's reached.
@pytest.mark.integration
@pytest.mark.parametrize("it,pre", [
    ("mkpp()", ""),
    ("p", "    var p: **Vec<i32> = mkpp()\n"),
    ("q.pp", "    var q: QQ\n    q.pp = mkpp()\n"),
], ids=["call", "local", "field"])
def test_ritz0_two_pointers_are_refused(compile_with, it, pre):
    program = (GVEC + MEM + "struct QQ\n    n: i32\n    pp: **Vec<i32>\n\n"
               "var gp: *Vec<i32> = null\n\n"
               "fn mkpp() -> **Vec<i32>\n"
               "    let p: *Vec<i32> = malloc(sizeof(Vec<i32>)) as *Vec<i32>\n"
               "    *p = vec_new<i32>()\n"
               "    gp = p\n"
               "    return @gp\n\n" + MAIN + pre + _T.format(it=it))
    comp, ll, _ = compile_with("ritz0", "two_pointers", program)
    assert comp.returncode != 0
    assert not ll.exists()
    assert "for loop iterable not supported" in comp.stdout + comp.stderr
    assert "Traceback" not in comp.stdout + comp.stderr   # located, not raised


ELEMENT = "this `for` element type is not supported in ritz1"

# Refused, not guessed at.  ritz0 runs these.  An element Vec has no struct for
# is refused as an iterable, and one that it can't name as an element.
REFUSED_ELEMENTS = {
    # `Vec<[2]i32>` is `Vec$arr2_i32` (not a bare `Vec$`): its element is what's refused.
    "array": (GVEC + MAIN + "    var v: Vec<[2]i32> = vec_new<[2]i32>()\n" + _T.format(it="v"),
              ELEMENT),
    "pointer_to_an_array": ("struct Vec<T>\n    data: *[2]i32\n    len: i64\n\n" + MAIN
                            + "    var v: Vec<i32> = Vec<i32> {}\n" + _T.format(it="v"), ELEMENT),
    "pointer_to_void": ("struct Vec<T>\n    data: *void\n    len: i64\n\n" + MAIN
                        + "    var v: Vec<i32> = Vec<i32> {}\n" + _T.format(it="v"), ELEMENT),
    "pointer_to_a_pointer": (GVEC + MAIN + "    var v: Vec<**i32> = vec_new<**i32>()\n"
                             + _T.format(it="v"), ELEMENT),
    "pointer_to_a_pointer_to_a_struct": (GVEC + "struct S\n    a: i64\n\n" + MAIN
                                         + "    var v: Vec<**S> = vec_new<**S>()\n"
                                         + _T.format(it="v"), ELEMENT),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", RITZ1S)
@pytest.mark.parametrize("name", sorted(REFUSED_ELEMENTS))
def test_an_element_ritz1_cant_name_is_refused(compile_with, compiler, name):
    program, message = REFUSED_ELEMENTS[name]
    comp, ll, _ = compile_with(compiler, name, program)
    _is_refused(comp, ll, "error: " + message, program)


# An element named by nothing but the Vec, Option$i32 here.  ritz1
# instantiates a specialised struct's pointee (Vec$Option$i32's `data: *T`),
# so it can name the element.  Before, it refused this as one it couldn't.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_element_only_its_vec_names(run_with, compiler):
    program = (GVEC + "import ritzlib.option\n\n" + MAIN
               + "    var v: Vec<Option<i32>> = vec_new<Option<i32>>()\n" + _T.format(it="v"))
    assert run_with(compiler, "only_vec", program) == 0


REFUSED_HOLDERS = {
    "addr_of_reference": (GVEC + "fn f(v: @Vec<i32>) -> i32\n" + _T.format(it="@v") + "\n" + MAIN
                          + FILL_V + "    return f(@v)\n"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(REFUSED_HOLDERS))
def test_the_address_of_a_reference_is_refused(compile_with, compiler, name):
    comp, ll, _ = compile_with(compiler, name, REFUSED_HOLDERS[name])
    _is_refused(comp, ll, not_iterable("@@Vec$i32"), REFUSED_HOLDERS[name])


# `for x in f()?` walks what the `?` yields, as `let xs = f()?` then `for x in
# xs` does; on an Err the fn returns before the loop.  sum(true) is 7 and
# sum(false) is the Err, -1.
_TRY_SUM = ("enum E\n    Bad\n\n{pre}fn sum(ok: bool) -> Result<i32, E>\n{setup}"
            "    var t: i32 = 0\n    for x in {it}\n        t = t + x\n    Ok(t)\n\n"
            + MAIN + "    if sum(true).unwrap_or(-1) != 7\n        return 1\n"
            "    if sum(false).unwrap_or(-1) != -1\n        return 2\n    return 0\n")
_TRY_VEC = ("fn three(ok: bool) -> Result<Vec<i32>, E>\n    if not ok\n        return Err(E.Bad)\n"
            "    var v: Vec<i32> = vec_new<i32>()\n    v.push(1)\n    v.push(2)\n    v.push(4)\n"
            "    Ok(v)\n\n")
_TRY_SRC = ("struct Src\n    k: i32\n\nimpl Src\n    fn three(self: @Src, ok: bool) -> Result<Vec<i32>, E>\n"
            + "".join("    " + line + "\n" for line in _TRY_VEC.splitlines()[1:-1]) + "\n")
_TRY_ARR = ("fn three(ok: bool) -> Result<[3]i32, E>\n    if not ok\n        return Err(E.Bad)\n"
            "    Ok([1, 2, 4])\n\n")
TRY_ITERABLES = {
    "vec_call": _TRY_SUM.format(pre=GVEC + _TRY_VEC, setup="",
                                it="three(ok)?"),
    "vec_method": _TRY_SUM.format(pre=GVEC + _TRY_SRC,
                                  setup="    let s: Src = Src { k: 0 }\n", it="s.three(ok)?"),
    "array_call": _TRY_SUM.format(pre=_TRY_ARR, setup="", it="three(ok)?"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(TRY_ITERABLES))
def test_a_try_iterable_runs(run_with, compiler, name):
    assert run_with(compiler, f"try_{name}", TRY_ITERABLES[name]) == 0


# The payload is a temporary, dropped once after the loop, as a call's
# result is: each `D` of the `[2]D` once, so 12.
_TRY_DROPS = ("enum E\n    Bad\n\nvar drops: i32 = 0\n\nstruct D\n    x: i32\n\n"
              "impl Drop for D\n    fn drop(self:&)\n        drops = drops + 1\n\n"
              "fn mk() -> Result<[2]D, E>\n    Ok([D { x: 3 }, D { x: 4 }])\n\n"
              "fn sum() -> Result<i32, E>\n    var t: i32 = 0\n    for d in mk()?\n"
              "        t = t + d.x\n    Ok(t)\n\n"
              + MAIN + "    if sum().unwrap_or(-1) != 7\n        return 1\n    return 10 + drops\n")


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_try_iterable_drops_its_payload(run_with, compiler):
    assert run_with(compiler, "try_drops", _TRY_DROPS) == 12
