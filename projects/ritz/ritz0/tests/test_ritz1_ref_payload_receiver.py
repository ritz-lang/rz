"""A `Some(x)` bound from a generic method's `Option<@V>` is typed `V`.

`impl<V> Holder<V>`'s `fn get(..) -> Option<@V>` spells its return
`Option$ref_V`. ritz1's monomorph.ritz (method_ret_at) must see V through
the `ref_`: an untyped `Some(node)` binding makes `node.clone()` want
`clone` at every Vec instance, and a Vec of a move-only type then fails to
compile in gvec.ritz.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

RITZ_ROOT = Path(__file__).resolve().parents[2]

PROGRAM = """\
import ritzlib.gvec { Vec, vec_new }
import ritzlib.option { Option }

struct Owned
    bytes: Vec<u8>

struct Node
    block: Vec<u8>

impl Node
    pub fn clone(self: @Node) -> Node
        Node { block: self.block.clone() }

struct Holder<V>
    items: Vec<V>

impl<V> Holder<V>
    fn get(self: @Holder<V>, i: i64) -> Option<@V>
        if i < self.items.len
            return Some(@self.items[i])
        None

fn first_copy(h: @Holder<Node>) -> Option<Node>
    match h.get(0)
        Some(node) => Some(node.clone())
        None => None

pub fn main() -> i32
    var owned: Vec<Owned> = vec_new<Owned>()
    owned.push(Owned { bytes: vec_new<u8>() })
    var h: Holder<Node> = Holder<Node> { items: vec_new<Node>() }
    h.items.push(Node { block: vec_new<u8>() })
    match first_copy(@h)
        Some(_) => 0
        None => 1
"""


@pytest.mark.integration
def test_ref_payload_of_a_generic_method_calls_its_own_clone(ritz1_bin, tmp_path):
    src = tmp_path / "ref_payload.ritz"
    src.write_text(PROGRAM)
    ll = tmp_path / "ref_payload.ll"
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    proc = subprocess.run([str(ritz1_bin), str(src), "-o", str(ll)], cwd=tmp_path,
                          env=env, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    ir = ll.read_text()
    assert "@Node_clone" in ir
    emitted = sorted(set(re.findall(r"@Vec\$(?:Owned|Node)_clone\b", ir)))
    assert not emitted, f"clone wanted at every Vec instance: {emitted}"
