"""AGAST #5423: an instance's free calls resolve through its defining
module's imports, not the consumer's.

A generic body is emitted in the file that instantiates it. Its free calls
name what its *own* module imports, which the consumer need not import:
`ptr_read<T>` used to call `ritzlib.str`'s `memcpy`, and a file that
instantiates it need not import `ritzlib.str`. The .ll then referenced
`memcpy` with no definition and did not link on its own (`undefined
reference to memcpy in ptr_read$T`).

A callee whose body is self-contained -- no call, no module var or const --
is now defined in the instantiating object too, its body read from the
callee's own source, not from the interface cache whose stripped bodies
differ with the cache state (`RITZ0_NO_INTERFACES`). Each row compiles one
file and links that one .ll, as the pytest harness does.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
sys.path.insert(0, str(RITZ0_DIR / "harness"))

from ritz0_inproc import run_ritz0  # noqa: E402
from module_interface import body_is_self_contained  # noqa: E402
from parser import parse  # noqa: E402
import ritz_ast as rast  # noqa: E402

# p imports q, and its generic calls q's `helper`; main imports only p.
Q = """\
pub fn helper(n: i64) -> i64
    var total: i64 = 0
    for i in 0..n
        total = total + i
    total
"""
P = """\
import q

pub fn gen<T>(x: T) -> i64
    helper(9)
"""
MAIN = """\
import p { gen }

pub fn main() -> i32
    gen<i32>(1) as i32
"""


def _compile_and_link(tmp_path, name, files, env_extra):
    work = tmp_path / name
    work.mkdir()
    for filename, text in files.items():
        (work / filename).write_text(text)
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT), **env_extra)
    ll = work / "main.ll"
    comp = run_ritz0([str(work / "main.ritz"), "-o", str(ll)], cwd=work,
                     env=env, timeout=300)
    assert comp.returncode == 0, comp.stdout + comp.stderr
    exe = work / "main"
    link = subprocess.run(
        ["clang", "--target=x86_64-unknown-linux-gnu", str(ll), "-o", str(exe),
         "-nostdlib", "-no-pie"],
        cwd=work, capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-2000:]
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


@pytest.mark.integration
@pytest.mark.parametrize("interfaces", ["on", "off"])
def test_a_generics_callee_links_without_its_module(tmp_path, interfaces):
    env_extra = {} if interfaces == "on" else {"RITZ0_NO_INTERFACES": "1"}
    rc = _compile_and_link(
        tmp_path, f"two_{interfaces}",
        {"q.ritz": Q, "p.ritz": P, "main.ritz": MAIN}, env_extra)
    assert rc == 36


@pytest.mark.unit
def test_only_a_self_contained_callee_may_be_copied():
    """The boundary the copy rule stands on: a body naming only its params
    and locals introduces no symbol; one that calls or reads its module's
    names does, and must stay external."""
    module = parse(
        "pub fn leaf(a: *u8, n: i64) -> *u8\n"
        "    for i in 0..n\n"
        "        *(a + i) = 0\n"
        "    a\n"
        "\n"
        "fn helper() -> i64\n"
        "    1\n"
        "\n"
        "pub fn calls(n: i64) -> i64\n"
        "    helper() + n\n"
        "\n"
        "var g: i64 = 0\n"
        "\n"
        "pub fn reads_module() -> i64\n"
        "    g + 1\n")
    fns = {item.name: item for item in module.items
           if isinstance(item, rast.FnDef)}
    assert body_is_self_contained(fns["leaf"])
    assert not body_is_self_contained(fns["calls"])
    assert not body_is_self_contained(fns["reads_module"])

