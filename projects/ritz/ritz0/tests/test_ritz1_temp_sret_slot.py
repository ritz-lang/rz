"""AGAST #6126: a move-only sret temporary lives in its call's sret slot.

THE DEFECT

A call whose result is a temporary that needs a drop (`holds(@run(..))`,
`run(..).field`) was spilled by own_note_temp with a first-class aggregate
copy: the sret slot was loaded as a `%T` value and stored into a second
`; temporary` alloca.  #4461 keeps such copies out of the IR everywhere else
(the load is held and the store becomes `@__ritz_sret_copy`), but the
temporary's store was written as text and never asked.  clang -O2 splits a
first-class `%T` load/store into one scalar per leaf, and SLPVectorizer then
spends quadratic time on the runs of stores: buddhafinger's test_editor,
with 380 such copies of its ~1.5 KB Editor, took ~180 s in `clang -c`, half
of it in SLP.

THE FIX

The call's sret slot already holds the value and nothing else writes it, so
the slot is the temporary: no second alloca, no copy.  The held load stays
held, so a later reader of the value still gets it under the #4461 rules.
A field read off such a temporary (`member_ptr_of_call`) GEPs into the
temporary's slot instead of copying the struct into a third one.

THE TESTS

One program per compiler: a lent temporary, a method receiver and a field
read, each of a move-only sret-sized struct.  `main`'s IR has no first-class
`%Big` load or store, and each temporary is dropped exactly once.
"""

import re
import subprocess

import pytest
import test_ir

import fast_link
from test_ownership_free_count import PRELUDE, RITZ_START, _compile

RITZ1S = ("ritz1_bootstrap", "ritz1")

# Big is move-only (its Tracked field) and over the sret threshold (its pad).
PROGRAM = PRELUDE + """\
struct Big
    t: Tracked
    pad: [512]u8
    n: i32

fn big(id: i32) -> Big
    Big { t: make(id), pad: [0; 512], n: id }

fn n_of(b: @Big) -> i32
    b.n

impl Big
    fn get(self: @Big) -> i32
        self.n

pub fn main() -> i32
    let a = n_of(@big(1))
    let b = big(2).get()
    let c = big(3).n
    return DROPS * 10 + a + b + c
"""

AGG_BIG = re.compile(r"(?m)^\s*(store %Big |%[\w.]+ = load %Big,).*$")


@pytest.mark.integration
@pytest.mark.parametrize("compiler", RITZ1S)
def test_sret_temporary_is_its_call_slot(request, tmp_path, compiler):
    request.getfixturevalue("ritz1_bin")
    src = tmp_path / "main.ritz"
    src.write_text(PROGRAM)
    ll = tmp_path / "main.ll"
    comp = _compile(compiler, src, ll, tmp_path)
    assert comp.returncode == 0 and ll.exists(), comp.stdout[-2000:] + comp.stderr[-2000:]
    main = test_ir.define_text(ll.read_text(), "main")
    copies = [m.group(0).strip() for m in AGG_BIG.finditer(main)]
    assert not copies, f"{compiler}: first-class %Big copies in main: {copies}\n{main}"
    exe = tmp_path / "main"
    link = fast_link.clang(["clang", str(RITZ_START), str(ll), "-o", str(exe), "-nostdlib"],
                           cwd=tmp_path, capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-2000:]
    rc = subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
    # Three temporaries, each dropped once; 1 + 2 + 3 read through them.
    assert rc == 3 * 10 + 6, f"{compiler}: exit {rc}"
