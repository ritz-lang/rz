"""ritz1 lexes and parses each file of an import closure once.

A type alias, an array length that names a const, and a type whose name
another file declares too are each settled before the parse, so none of them
makes ritz1 read a file again. `--parse-only` counts the files of the closure,
the lexes and the parses.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

RITZ_ROOT = Path(__file__).resolve().parents[2]

COUNTS = re.compile(r"^ritz1 parse-only: .* files=(\d+) lexes=(\d+) parses=(\d+)$", re.M)

MAIN = """\
import row { Path, first }

var grid: Path

pub fn main() -> i32
    first(@grid)
"""

# Each closure needs one fact of a file the parser reaches after the use.
CLOSURES = {
    "alias_of_an_alias": {
        "main": MAIN,
        "row": "import cell { Line }\npub type Path = Line\npub fn first(p: @Path) -> i32\n    p[0]\n",
        "cell": "pub type Line = [4]i32\n",
    },
    "imported_array_length": {
        "main": "import size { ROWS }\nstruct Grid\n    rows: [ROWS]i32\npub fn main() -> i32\n    sizeof(Grid) as i32\n",
        "size": "pub const ROWS: i32 = COLS * 2\nconst COLS: i32 = 3\n",
    },
    "same_named_types": {
        "main": "import left { one }\nstruct Tag\n    x: i32\npub fn main() -> i32\n    let t: Tag = Tag { x: 1 }\n    one() + t.x\n",
        "left": "import right { Tag }\npub fn one() -> i32\n    let t: Tag = Tag { y: 1, z: 2 }\n    t.y\n",
        "right": "pub struct Tag\n    y: i32\n    z: i32\n",
    },
    "const_continued_after_an_operator": {
        "main": "import size { ROWS, WIDE }\nstruct Grid\n    rows: [ROWS]i32\npub fn main() -> i32\n"
                "    if WIDE then sizeof(Grid) as i32 else 0\n",
        # At its own indent, deeper, past a comment, and after a `>`.
        "size": "pub const ROWS: i32 = COLS *   # each\n\n    # twice\n    2 +\n1\n"
                "pub const WIDE: bool = COLS >\n    2\nconst COLS: i32 = 3\n",
    },
    "lines_that_end_in_a_generic_list": {
        "main": "import row { WIDTH, HEIGHT }\nstruct Grid\n    cells: [WIDTH]i32\n    rows: [HEIGHT]i32\n"
                "pub fn main() -> i32\n    sizeof(Grid) as i32\n",
        # A const after each: a line read too far takes it along.
        "row": "pub struct Box<T>\n    value: T\npub type Rows = Box<Box<i32>>\npub const WIDTH: i32 = 4\n"
               "pub fn boxed() -> Box<i32>\n    let n: i32 = WIDTH\n    Box<i32> { value: n }\n"
               "pub const HEIGHT: i32 = 5\n",
    },
    "all_three": {
        "main": MAIN + "\nstruct Tag\n    x: i32\n",
        "row": "import cell { Line }\npub type Path = Line\npub fn first(p: @Path) -> i32\n    p[0]\n",
        "cell": "import size { ROWS }\nimport right { Tag }\npub type Line = [ROWS]i32\npub fn tag() -> Tag\n    Tag { y: 1 }\n",
        "size": "pub const ROWS: i32 = 4\n",
        "right": "pub struct Tag\n    y: i32\n",
    },
}


def _compile(compiler, work, files, *flags):
    for name, text in files.items():
        (work / f"{name}.ritz").write_text(text)
    # A store of its own, so each import is read from its source first and
    # from its interface text second.
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT), RITZ_CACHE_DIR=str(work / "store"))
    return subprocess.run(
        [str(compiler), str(work / "main.ritz"), "-o", str(work / "main.ll"), *flags],
        cwd=work, env=env, capture_output=True, text=True, timeout=300,
    )


@pytest.mark.parametrize("name", sorted(CLOSURES))
def test_each_file_is_lexed_and_parsed_once(ritz1_bin, tmp_path, name):
    files = CLOSURES[name]
    for read_from in ("source", "interface text"):
        proc = _compile(ritz1_bin, tmp_path, files, "--parse-only")
        assert proc.returncode == 0, proc.stderr
        counts = COUNTS.search(proc.stderr)
        assert counts, f"no counts reported:\n{proc.stderr}"
        want = (str(len(files)),) * 3
        assert counts.groups() == want, f"{read_from}: files, lexes, parses: {counts.groups()}"
    # What was settled is right, not only settled once.
    proc = _compile(ritz1_bin, tmp_path, files)
    assert proc.returncode == 0, proc.stderr


# `left` spells `(i64, i64)` in a private body only, `right` in a signature.
TUPLE_IN_A_BODY = {
    "main": "import left { one }\nimport right { two }\npub fn main() -> i32\n"
            "    let p = two()\n    (one() + p.0) as i32\n",
    "left": "pub struct Left\n    x: i64\n"
            "pub fn one() -> i64\n    let p: (i64, i64) = (1, 2)\n    p.0\n",
    "right": "pub struct Right\n    x: i64\n"
             "pub fn two() -> (i64, i64)\n    (3, 4)\n",
}


def test_ir_is_the_same_from_sources_and_from_interface_texts(ritz1_bin, tmp_path):
    for name, text in TUPLE_IN_A_BODY.items():
        (tmp_path / f"{name}.ritz").write_text(text)
    store = tmp_path / "store"
    log = tmp_path / "sources_read"
    irs = []
    for sources_read in (["main", "left", "right"], ["main"]):
        # The IR cache is under the store too, beside `objects`.
        for cached in store.glob("*"):
            if cached.name != "objects":
                shutil.rmtree(cached)
        log.unlink(missing_ok=True)
        ll = tmp_path / "main.ll"
        proc = subprocess.run(
            [str(ritz1_bin), str(tmp_path / "main.ritz"), "-o", str(ll)], cwd=tmp_path,
            env=dict(os.environ, RITZ_PATH=str(RITZ_ROOT), RITZ_CACHE_DIR=str(store),
                     RITZ1_PARSE_LOG=str(log)),
            capture_output=True, text=True, timeout=300,
        )
        assert proc.returncode == 0, proc.stderr
        assert [Path(line).stem for line in log.read_text().split()] == sources_read
        irs.append(ll.read_text())
    assert "%tuple_i64_i64 = type" in irs[0]
    assert irs[0] == irs[1]


def test_a_missing_import_is_the_only_error(ritz1_bin, tmp_path):
    """The const it might declare is not reported missing as well."""
    proc = _compile(ritz1_bin, tmp_path, {
        "main": "import gone { ROWS }\nstruct Grid\n    rows: [ROWS]i32\npub fn main() -> i32\n    0\n",
    })
    assert proc.returncode != 0
    assert "Cannot find module" in proc.stderr
    assert "array length" not in proc.stderr


def test_a_broken_alias_does_not_hide_its_files_other_errors(ritz1_bin, tmp_path):
    proc = _compile(ritz1_bin, tmp_path, {
        "main": "import row { Path }\npub fn main() -> i32\n    0\n",
        "row": "pub type Path = = i32\npub fn first() -> i32\n    1 +\n",
    })
    assert proc.returncode != 0
    # Each once, the unfinished `1 +` at the dedent after it.
    reported = re.findall(r"row\.ritz:(\d+):\d+: error: ", proc.stderr)
    assert reported == ["1", "4"], proc.stderr


def test_an_array_length_names_its_own_files_const(ritz1_bin, tmp_path):
    """`size` and `row` each declare a private ROWS."""
    files = {
        "main": "import size { small }\nimport row { Path }\nvar grid: Path\n"
                "pub fn main() -> i32\n    small() + (sizeof(Path) as i32)\n",
        "size": "const ROWS: i32 = 3\npub fn small() -> i32\n    ROWS\n",
        "row": "pub type Path = [ROWS]i32\nconst ROWS: i32 = 5\n",
    }
    proc = _compile(ritz1_bin, tmp_path, files)
    assert proc.returncode == 0, proc.stderr
    assert re.search(r"^@grid.* global \[5 x i32\]", (tmp_path / "main.ll").read_text(), re.M)


def test_a_continued_const_has_its_whole_value(ritz1_bin, tmp_path):
    """An array length sees the operands past the first line."""
    files = {
        "main": "import size { ROWS }\nvar grid: [ROWS]i32\npub fn main() -> i32\n    grid[0]\n",
        "size": "pub const ROWS: i32 = COLS *\n    2 +\n1\nconst COLS: i32 = 3\n",
    }
    proc = _compile(ritz1_bin, tmp_path, files)
    assert proc.returncode == 0, proc.stderr
    assert re.search(r"^@grid.* global \[7 x i32\]", (tmp_path / "main.ll").read_text(), re.M)
