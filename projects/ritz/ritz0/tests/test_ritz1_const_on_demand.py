"""An object holds an imported const table only if its code reads it.

ritz1 lowered every const array and struct const of a file's whole import
closure into that file's object, read or not: 16,624 of the 17,068 tables in
one OS image build were never read by the object holding them, and 92% of
the image's read-only data was a second copy of a table already in the same
binary (AGAST #7087).

The rule: the object of the file that declares a const holds its data, read
or not: lowering it is what checks its value (emit_const_arrays).  Any other
object holds it only if one of its bodies reads it, an instance of an
imported generic included (emit_read_consts).
Each copy is the object's own (`internal`), under a symbol carrying the
declaring file's hash (`PRIMES__1a2b3c4d`, so two files' tables of one name
stay two symbols in one object).  No object links to another's copy: a const
is a value, as under ritz0, and a ritz1 object still links against an import
ritz0 compiled, as the regression matrix links every cell.

The run rows also hold ritz0, which keeps its own lowering: the three
compilers must read the same values.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import fast_link

from ritz0_inproc import run_ritz0

pytestmark = pytest.mark.integration

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"

RITZ1S = ["ritz1_bootstrap", "ritz1"]
COMPILERS = ["ritz0"] + RITZ1S

# One const of each kind ritz1 lowers to a global, a private one, and a
# generic that reads the private one.
TABLES = """\
import ritzlib.span { Span }
import ritzlib.strview { StrView }

pub struct Pt
    x: i32
    y: i32

pub enum Hue
    Red
    Blue

pub const PRIMES: [4]i32 = [2, 3, 5, 7]
const HIDDEN: [3]u8 = [9, 8, 7]
pub const RATES: [2]f64 = [1.5, 2.5]
pub const HUES: [2]Hue = [Hue.Red, Hue.Blue]
pub const PTS: [2]Pt = [Pt { x: 1, y: 2 }, Pt { x: 3, y: 4 }]
pub const NAMES: [2]StrView = ["one", "three"]
pub const ZEROS: [8]u8 = [6; 8]
pub const ORIGIN: Pt = Pt { x: 7, y: 9 }
pub const TITLE: StrView = "tables"
pub const LABELS: [2]StrView = [TITLE, "x"]
pub const UNREAD: [2]i64 = [11, 12]
pub const LIMIT: i64 = 40

pub fn hidden_at(i: i64) -> u8
    HIDDEN[i]

pub fn hidden_plus<T>(xs: [T]) -> i64
    xs.len + (HIDDEN[0] as i64)
"""

# Reads every table of TABLES but UNREAD and LABELS: 40 + 17 + 4 + 7 + 5 + 6 +
# 6 + 8 + 1 + 1 + (2 + 9) = 106, and ORIGIN again through a borrow of it.
MAIN = """\
import ritzlib.span { Span }
import ritzlib.strview { StrView }
import tables { PRIMES, RATES, HUES, PTS, NAMES, ZEROS, ORIGIN, TITLE, LIMIT, Pt, Hue, hidden_at, hidden_plus }
import other { primes_last, label_len }

fn y_of(p: @Pt) -> i64
    p.y as i64

pub fn main() -> i32
    var sum: i64 = LIMIT
    for p in PRIMES
        sum += p as i64
    sum += PTS[1].y as i64
    sum += ORIGIN.x as i64
    sum += NAMES[1].len
    sum += TITLE.len
    sum += ZEROS[3] as i64
    sum += hidden_at(1) as i64
    if RATES[1] > 2.0
        sum += 1
    match HUES[1]
        Hue.Blue =>
            sum += 1
        Hue.Red => pass
    let pair: [2]i32 = [0, 0]
    sum += hidden_plus<i32>(@pair)
    sum += primes_last() as i64 - 7
    sum += label_len() - 6
    sum += y_of(@ORIGIN) - 9
    sum as i32
"""
MAIN_EXIT = 106

# A second reader of PRIMES, in its own object, and the one reader of LABELS,
# whose value names TITLE.
OTHER = """\
import tables { PRIMES, LABELS }

pub fn primes_last() -> i32
    PRIMES[3]

pub fn label_len() -> i64
    LABELS[0].len
"""

# Two files, each with a private table named STEPS.
LEFT = """\
const STEPS: [2]i32 = [10, 20]

pub fn left_step(i: i64) -> i32
    STEPS[i]
"""
RIGHT = """\
const STEPS: [2]i32 = [3, 4]

pub fn right_step(i: i64) -> i32
    STEPS[i]
"""
BOTH = """\
import left { left_step }
import right { right_step }

pub fn main() -> i32
    left_step(1) + right_step(0)
"""

DEFINITION = re.compile(r"^@([\w$]+)__[0-9a-f]{8} = internal constant ", re.M)


def _write(tmp_path, files):
    for name, text in files.items():
        (tmp_path / f"{name}.ritz").write_text(text)


def _compile(compiler, tmp_path, name):
    """`name`.ritz as IR text in a file, by `compiler`."""
    src = tmp_path / f"{name}.ritz"
    ll = tmp_path / f"{name}_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{tmp_path}",
               RITZ_CACHE_DIR=str(tmp_path / "cache"))
    args = [str(src), "-o", str(ll)]
    if compiler == "ritz0":
        proc = run_ritz0(args + ["--no-runtime"], cwd=tmp_path, env=env, timeout=300)
    else:
        binary = RITZ1_BUILD / compiler
        # Never skip: the gate builds both ritz1 binaries before pytest.
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary)] + args, cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0 and ll.exists(), (
        f"{compiler} rejected {name}:\n{proc.stderr}{proc.stdout}")
    return ll


def _link_and_run(compiler, tmp_path, names, imports_by=None):
    """Each file compiled to its own object, linked and run: (exit code, exe).

    The last of `names` is compiled by `compiler`, the files it imports by
    `imports_by` (the same compiler unless given)."""
    imports_by = imports_by or compiler
    objs = [str(RITZ_START)] + [str(_compile(imports_by, tmp_path, n)) for n in names[:-1]]
    objs.append(str(_compile(compiler, tmp_path, names[-1])))
    exe = tmp_path / f"t_{compiler}"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                           "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler}: link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode, exe


def _symbols(exe, stem):
    """The symbols of `exe` named `stem` or `stem__<file hash>`."""
    out = subprocess.run(["nm", str(exe)], capture_output=True, text=True, check=True).stdout
    names = [line.split()[-1] for line in out.splitlines() if line.strip()]
    return [n for n in names if n == stem or n.startswith(stem + "__")]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_every_kind_of_const_reads_the_same_through_an_import(compiler, tmp_path):
    _write(tmp_path, {"tables": TABLES, "other": OTHER, "main": MAIN})
    code, _ = _link_and_run(compiler, tmp_path, ["tables", "other", "main"])
    assert code == MAIN_EXIT


@pytest.mark.parametrize("compiler", COMPILERS)
def test_two_files_private_tables_of_one_name_stay_apart(compiler, tmp_path):
    _write(tmp_path, {"left": LEFT, "right": RIGHT, "main": BOTH})
    code, _ = _link_and_run(compiler, tmp_path, ["left", "right", "main"])
    assert code == 23


OWN_TABLES = ["HIDDEN", "HUES", "LABELS", "NAMES", "ORIGIN", "PRIMES", "PTS", "RATES", "TITLE",
              "UNREAD", "ZEROS"]


@pytest.mark.parametrize("compiler", RITZ1S)
def test_an_importer_holds_only_the_tables_its_code_reads(compiler, tmp_path):
    _write(tmp_path, {"tables": TABLES, "other": OTHER, "main": MAIN})
    owner = _compile(compiler, tmp_path, "tables").read_text()
    reader = _compile(compiler, tmp_path, "main").read_text()
    narrow = _compile(compiler, tmp_path, "other").read_text()

    # The declaring file's object holds every one, read or not.
    assert sorted(DEFINITION.findall(owner)) == OWN_TABLES
    # HIDDEN reaches main through the instance of hidden_plus it holds.
    assert sorted(DEFINITION.findall(reader)) == [
        "HIDDEN", "HUES", "NAMES", "ORIGIN", "PRIMES", "PTS", "RATES", "TITLE", "ZEROS"]
    for unread in ("UNREAD", "LABELS"):
        assert unread not in reader
    # LABELS holds a copy of TITLE's text, not TITLE.
    assert sorted(DEFINITION.findall(narrow)) == ["LABELS", "PRIMES"]
    for ir in (owner, reader, narrow):
        assert "external constant" not in ir


@pytest.mark.parametrize("compiler", RITZ1S)
def test_a_table_no_importer_reads_is_in_its_own_files_object_alone(compiler, tmp_path):
    _write(tmp_path, {"tables": TABLES, "other": OTHER, "main": MAIN})
    _, exe = _link_and_run(compiler, tmp_path, ["tables", "other", "main"])
    assert len(_symbols(exe, "UNREAD")) == 1
    assert len(_symbols(exe, "TITLE")) == 2, "and main, which reads it"
    assert len(_symbols(exe, "PRIMES")) == 3, "and main and other"


@pytest.mark.parametrize("compiler", RITZ1S)
def test_an_object_links_against_imports_ritz0_compiled(compiler, tmp_path):
    _write(tmp_path, {"tables": TABLES, "other": OTHER, "main": MAIN})
    code, _ = _link_and_run(compiler, tmp_path, ["tables", "other", "main"], imports_by="ritz0")
    assert code == MAIN_EXIT
