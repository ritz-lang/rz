"""A parse error reports file:line:col, the token it stopped at, and on its
own line the tokens the grammar would have accepted there (AGAST #1819):

    t.ritz:3:1: error: cannot parse item starting at ')'
      expected one of: fn, pub, extern, ...

The message line is the same on every compiler (AGAST #6801, self-hosting
goal 3: same diagnostics): `unexpected '<lexeme>'`, never a token kind.  The
expected set is a line of its own because ritz1 computes it from the farthest
point its parse reached, which ritz0's parser has no equivalent of; ritz0
prints it where the set is fixed (an item's first token).
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]
RITZ1S = COMPILERS[1:]

pytestmark = pytest.mark.integration

ITEM_STARTS = "fn, pub, extern, var, const, struct, import, impl, trait, enum, type, async, [["
AFTER_PUB = "fn, extern, var, const, struct, import, trait, enum, type, async"

# name -> (source, location, message line, expected-set line (None: not
#          pinned, the grammar's follow set), compilers that print the set).
ROWS = {
    # A stray `)` where a top-level item should start: no item alternative
    # can consume it, so the farthest failure is the item's first token.
    "stray_close": ("fn main() -> i32\n    0\n)\n", "3:1",
                    "cannot parse item starting at ')'",
                    f"expected one of: {ITEM_STARTS}", COMPILERS),
    "after_pub": ("pub 42\n", "1:5", "unexpected '42'",
                  f"expected one of: {AFTER_PUB}", COMPILERS),
    # Inside an item ritz1 knows what it wanted at the farthest token; the
    # message line is still ritz0's.
    "colon_eq_field": ("struct P\n    x := 1\n", "2:7", "unexpected ':='",
                       "expected one of: :, :&", RITZ1S),
    "bad_float_suffix": ("fn f() -> f64\n    1.5f16\n", "2:8", "unexpected 'f16'",
                         None, RITZ1S),
    "missing_arg": ("fn g(a: i32, b: i32) -> i32\n    a\nfn f() -> i32\n    g(1, , 2)\n",
                    "4:10", "unexpected ','", None, RITZ1S),
}


def _output(compiler, tmp_path, src):
    path = tmp_path / "t.ritz"
    path.write_text(src)
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{tmp_path}")
    args = [str(path), "-o", str(tmp_path / "t.ll")]
    if compiler == "ritz0":
        proc = run_ritz0(args, cwd=tmp_path, env=env, timeout=120)
    else:
        binary = RITZ1_BUILD / compiler
        # Never skip: the gate builds both ritz1 binaries before pytest.
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary), *args], cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=120)
    assert proc.returncode != 0, f"{compiler} accepted:\n{src}"
    return proc.stdout + proc.stderr


@pytest.mark.parametrize("name", sorted(ROWS))
@pytest.mark.parametrize("compiler", COMPILERS)
def test_parse_error_message_and_expected_line(compiler, name, tmp_path):
    src, at, message, expected, lists = ROWS[name]
    out = _output(compiler, tmp_path, src)
    lines = out.splitlines()
    first = next((i for i, ln in enumerate(lines) if re.search(r"t\.ritz:\d+:\d+:", ln)), None)
    assert first is not None, f"{compiler}: no located diagnostic:\n{out}"
    # The whole message, located at the token, with no list appended.
    assert re.search(rf"t\.ritz:{at}: (error: )?{re.escape(message)}$", lines[first]), \
        f"{compiler}: want {at}: {message!r}:\n{out}"
    following = lines[first + 1] if first + 1 < len(lines) else ""
    if compiler in lists:
        want = f"  {expected}" if expected else "  expected one of: "
        assert following.startswith(want) and (expected is None or following == want), \
            f"{compiler}: want {want!r} next:\n{out}"
    else:
        assert "expected" not in following, f"{compiler}: an unexpected set line:\n{out}"
