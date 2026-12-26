"""Two traits of one name, in modules that do not see each other.

A trait is in a file's namespace as a fn is (LANGUAGE_SPEC §15.3): declared
there, or `pub` in a module the file imports.  Two `pub` traits of one name
coexist when no file has both; each `impl Trait for T`, bound and async
check means the trait in the namespace of the file it is written in; a file
that has both is refused, naming both files.  The merged program had one
trait per name, the last registered: an impl was checked against another
module's trait.  ritz0 only.
"""

from __future__ import annotations

import os
import subprocess

import pytest

import fast_link
from ritz0_inproc import run_ritz0
from test_imported_async_fn import RITZ_ROOT

pytestmark = pytest.mark.integration

# One `Write` is ordinary, the other's method is async.
DISK = """\
# One module's `Write`: an ordinary method.
pub trait Write
    fn write_all(self: @&Self, n: i32) -> i32

pub struct File
    total: i32

impl Write for File
    fn write_all(self: @&File, n: i32) -> i32
        self.total += n
        self.total
"""

WIRE = """\
# Another module's `Write`: an async method.
pub trait Write
    async fn write_all(self: @&Self, n: i32) -> i32

pub struct Socket
    total: i32

impl Write for Socket
    async fn write_all(self: @&Socket, n: i32) -> i32
        self.total += n
        self.total
"""

ONE_ASYNC = {"lib/disk.ritz": DISK, "lib/wire.ritz": WIRE, "main.ritz": """\
import lib.disk { File }
import lib.wire { Socket }

fn main() -> i32
    var f: File = File { total: 0 }
    var s: Socket = Socket { total: 0 }
    let a: i32 = f.write_all(2)
    let b: i32 = await s.write_all(3)
    a + b - 5
"""}

# Both ordinary, of different signatures, each with a generic fn bounded by
# its own.
FLAT = """\
# One module's `Shape`: an area, as it is.
pub trait Shape
    fn area(self: @Self) -> i32

pub struct Square
    side: i32

impl Shape for Square
    fn area(self: @Square) -> i32
        self.side * self.side

pub fn flat_area<T: Shape>(shape: @T) -> i32
    shape.area()
"""

SCALED = """\
# Another module's `Shape`: an area at a scale, wider.
pub trait Shape
    fn area(self: @Self, scale: i64) -> i64

pub struct Disc
    radius: i64

impl Shape for Disc
    fn area(self: @Disc, scale: i64) -> i64
        3 * self.radius * self.radius * scale

pub fn scaled_area<T: Shape>(shape: @T, scale: i64) -> i64
    shape.area(scale)
"""

TWO_SIGNATURES = {"lib/flat.ritz": FLAT, "lib/scaled.ritz": SCALED, "main.ritz": """\
import lib.flat { Square, flat_area }
import lib.scaled { Disc, scaled_area }

fn main() -> i32
    let s: Square = Square { side: 3 }
    let d: Disc = Disc { radius: 2 }
    let direct: i64 = s.area() as i64 + d.area(2)
    let bounded: i64 = flat_area<Square>(@s) as i64 + scaled_area<Disc>(@d, 2)
    (direct + bounded - 66) as i32
"""}

SEES_BOTH = {"lib/flat.ritz": FLAT, "lib/scaled.ritz": SCALED, "main.ritz": """\
import lib.flat
import lib.scaled

fn main() -> i32
    0
"""}


def _compile(files: dict, tmp_path):
    """Each file of `files` compiled on its own, `main.ritz` first:
    [(name, process, .ll path)]."""
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    done = []
    for name in sorted(files, key=lambda n: n != "main.ritz"):
        ll = tmp_path / (name.replace("/", "_") + ".ll")
        extra = () if name == "main.ritz" else ("--no-runtime",)
        proc = run_ritz0([name, "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        done.append((name, proc, ll))
    return done


@pytest.mark.parametrize("name, files", [("one_async", ONE_ASYNC),
                                         ("two_signatures_and_bounds", TWO_SIGNATURES)])
def test_each_impl_and_bound_means_its_own_files_trait(name, files, tmp_path):
    done = _compile(files, tmp_path)
    for unit, proc, _ in done:
        assert proc.returncode == 0, (unit, proc.stderr + proc.stdout)
    exe = tmp_path / "main"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *(str(ll) for _, _, ll in done),
                            "-o", str(exe), "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode == 0


def test_a_file_that_sees_both_is_refused_naming_both_files(tmp_path):
    name, proc, _ = _compile(SEES_BOTH, tmp_path)[0]
    said = proc.stderr + proc.stdout
    assert name == "main.ritz" and proc.returncode != 0, said
    assert "Conflicting trait definition for 'Shape': defined in both" in said, said
    assert "lib/flat.ritz" in said and "lib/scaled.ritz" in said, said
