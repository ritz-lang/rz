"""A poll reads its future's fields through the future's address.

The poll of an async fn names a field of its future `(*self).name`.  Read as
the field of a value, that loaded the whole future and took the field out of
it, at every read: with a large local in the future, LLVM spent minutes on
the aggregate (`clang -c` did not finish in 300 s for a 100 KB struct, and
took a minute for two 16 KB arrays), where the same fn without `async`
compiles in a fraction of a second.  A field read through a dereferenced
pointer loads the field alone.  ritz0 only.
"""

from __future__ import annotations

import os
import subprocess

import pytest

from ritz0_inproc import run_ritz0
from test_imported_async_fn import RITZ_ROOT
from test_table_rows import ritzlib_build

pytestmark = pytest.mark.integration

PROGRAMS = {
    # `connect` holds a 100 KB `Client` as a local, and awaits once.
    "a_large_struct_local": ("""\
import ritzlib.box { Box, box_new }
import ritzlib.errno { Errno }
import ritzlib.result { Result }

const CAP: i64 = 100000

struct Client
    state: i32
    buf: [CAP]u8

struct Conn
    client: Box<Client>
    n: i32

fn client_init(c: *Client) -> i32
    c.state = 1
    0

async fn shake(conn: @&Conn) -> Result<(), Errno>
    conn.n += 1
    Ok(())

async fn connect(n: i32) -> Result<Conn, Errno>
    var client: Client
    if client_init(@client) != 0
        return Err(Errno.Inval)
    var conn: Conn = Conn { client: box_new<Client>(client), n: n }
    match await shake(@&conn)
        Ok(_) => Ok(conn)
        Err(e) => Err(e)

fn main() -> i32
    match await connect(3)
        Ok(c) => c.n - 4
        Err(_) => 1
""", "connect"),
    # `once` holds two 16 KB arrays, one of them a local of its loop's body.
    "array_locals_one_in_a_loop": ("""\
import ritzlib.errno { Errno }
import ritzlib.result { Result }
import ritzlib.span { Span }

const CAP: i64 = 16389

async fn fill(buf: [u8]) -> Result<(), Errno>
    buf[0] = 7
    Ok(())

async fn once(rounds: i32) -> Result<i64, Errno>
    var out: [CAP]u8
    let all_out: [u8] = @out
    (await fill(all_out[0..4]))?
    var round: i32 = 0
    loop
        round += 1
        if round > rounds
            return Ok(out[0] as i64)
        var record: [CAP]u8
        let all: [u8] = @record
        (await fill(all[0..4]))?
        (await fill(all[4..8]))?
        if record[0] != 7
            return Err(Errno.Inval)

async fn outer(rounds: i32) -> Result<i64, Errno>
    let n: i64 = (await once(rounds))?
    Ok(n)

fn main() -> i32
    match await outer(2)
        Ok(v) => (v - 7) as i32
        Err(_) => 1
""", "once"),
}

# Generous: about a second on an idle machine.
CLANG_SECONDS = 20


def _ir(name: str, tmp_path) -> str:
    (tmp_path / "main.ritz").write_text(PROGRAMS[name][0])
    ll = tmp_path / "main.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    proc = run_ritz0(["main.ritz", "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return str(ll)


@pytest.mark.parametrize("level", ["-O2", "-O0"])
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_clang_compiles_a_poll_over_a_large_local_in_seconds(name, level, tmp_path):
    ll = _ir(name, tmp_path)
    done = subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", "-c", level, ll,
                           "-o", str(tmp_path / "main.o")],
                          capture_output=True, text=True, timeout=CLANG_SECONDS)
    assert done.returncode == 0, done.stderr[-3000:]


@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_no_poll_loads_the_whole_future_that_holds_the_local(name, tmp_path):
    fn = PROGRAMS[name][1]
    text = open(_ir(name, tmp_path)).read()
    assert f'@"{fn}$poll"(' in text
    assert f'load %"struct.ritz_module_1.{fn}$Future",' not in text


@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_the_program_runs(name, tmp_path):
    src = tmp_path / "main.ritz"
    src.write_text(PROGRAMS[name][0])
    built, said, exe = ritzlib_build(None)("ritz0", src, tmp_path)
    assert built, said[-3000:]
    assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode == 0
