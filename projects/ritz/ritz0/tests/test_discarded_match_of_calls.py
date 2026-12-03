#!/usr/bin/env python3
"""AGAST #5479: a discarded statement match whose arms are calls of different
types joins them with no phi.

The two shapes are the ssh client's: a `for` body ending in a match over
`load_identity` whose arms are a `Vec<AuthIdentity>` push (an i1 widened to
i64) and an interpolated `eprint` (a `Result<(), Errno>`), and a `loop` body
ending in a match over an event enum whose arms include a block-tail
`eprint`, a `pass` and an assignment. ritz1 typed the phi from one arm and
joined the other's value, which clang refused:

    '%.42' defined with type 'i64' but expected '%Result$unit_Errno'

A statement match's value is read by nothing, so its arms needn't agree. The
neighbouring rows on the general shapes live in
test_discarded_match_mixed_arms.py. Every row compiles here on ritz0,
ritz1_bootstrap and ritz1, and clang accepts the emitted IR.
"""

import os
import subprocess
from pathlib import Path

import fast_link
import pytest

from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

# `file_identities`: the push arm beside an interpolated eprint arm.
IDENTITY_FILES = """\
import ritzlib.option
import ritzlib.string
import ritzlib.gvec

struct AuthIdentity
    key: String

fn load_identity(path: StrView) -> Option<AuthIdentity>
    None

fn file_identities(paths: Vec<StrView>) -> Vec<AuthIdentity>
    var keys: Vec<AuthIdentity> = vec_new<AuthIdentity>()
    for i in 0..paths.len()
        let path: StrView = paths[i]
        match load_identity(path)
            Some(identity) => keys.push(identity)
            None => eprint("ssh: cannot use the identity file {path}\\n")
    keys

fn main() -> i32
    0
"""

# `drain_events`: a block-tail eprint, `pass` and an assignment in one match.
DRAIN_EVENTS = """\
import ritzlib.option
import ritzlib.string
import ritzlib.result

enum ClientEvent
    Banner(StrView)
    ServerSigAlgs(i64)
    Authenticated
    Failed(String, i64)
    Disconnected(i64, StrView)

fn next_event() -> Option<ClientEvent>
    None

fn drain_events(methods: @&String) -> Result<(), i32>
    loop
        let event: ClientEvent = match next_event()
            Some(value) => value
            None => return Ok(())
        match event
            ClientEvent.Banner(text) => eprint("{text}\\n")
            ClientEvent.ServerSigAlgs(_) => pass
            ClientEvent.Authenticated => pass
            ClientEvent.Failed(offered, _) => *methods = offered
            ClientEvent.Disconnected(_, description) =>
                eprint("{description}\\n")
                return Err(1)

fn main() -> i32
    0
"""

# `describe`: the last arm is a block whose tail is a bool, beside an arm
# whose value is a String (AGAST #5627). #5479 left this shape refused with
# "cannot use bool as an integer" at the next statement.
STATEMENT_MATCH_BOOL_TAIL = """\
import ritzlib.string { String, string_new }

enum E
    A
    B(i64)

fn grow(s: @&String) -> bool
    true

fn describe(e: E) -> String
    var out: String = string_new()
    match e
        A => format_into(@&out, "a")
        B(n) =>
            format_into(@&out, "b {n}")
            grow(@&out)
    out

fn main() -> i32
    0
"""

ROWS = {
    "event_loop": DRAIN_EVENTS,
    "identity_file_set": IDENTITY_FILES,
    "statement_match_bool_tail": STATEMENT_MATCH_BOOL_TAIL,
}


def _compile(request, compiler, work, source):
    src = work / "unit.ritz"
    src.write_text(source)
    ll = work / "unit.ll"
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{work}")
    if compiler == "ritz0":
        proc = run_ritz0([str(src), "-o", str(ll)], cwd=work, env=env, timeout=300)
    else:
        request.getfixturevalue("ritz1_bin")
        binary = RITZ1_BUILD / compiler
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary), str(src), "-o", str(ll)], cwd=work, env=env,
                              capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0 and ll.exists(), (proc.stdout + proc.stderr)[-2000:]
    obj = work / "unit.o"
    cc = fast_link.clang(
        ["clang", "-c", str(ll), "-o", str(obj)],
        capture_output=True, text=True,
    )
    assert cc.returncode == 0, cc.stderr[-2000:]


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_discarded_match_of_calls_builds_on_every_compiler(request, tmp_path, compiler):
    failed = []
    for name in sorted(ROWS):
        work = tmp_path / name
        work.mkdir()
        try:
            _compile(request, compiler, work, ROWS[name])
        except AssertionError as exc:
            failed.append(f"{name}: {exc}")
    assert failed == [], f"{compiler}:\n" + "\n".join(failed)
