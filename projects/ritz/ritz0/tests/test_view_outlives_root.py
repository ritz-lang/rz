"""A view that outlives the value it borrows from is a located error
(LANGUAGE_SPEC §13.5, AGAST #6246).

A value borrows from a local root when it's `@x`, `@&x` or `@x.f` of it, or the
result of a call returning a view type (StrView, Span<T>, `@T`, `@&T`, or a type
holding one) that was given a receiver or argument rooted in it. Borrowing
follows `let`/`var`, arm and block tails, Option/Result/tuple/struct literals
and assignment. A read of a borrowing value after its root is dropped (its
block, arm or loop body ends), moved or reassigned is an error at the read,
naming both and where the root went.

The refused rows mark the read with `^` and where the root went with `~`. The
message carries the file, so rows aren't batched: each is its own main.ritz.
"""

import re

import pytest

from ref_rules import view_outlives
import test_ritz1_for_header as for_header
import test_slice_value_local as slice_local
from test_ref_into_value import COMPILERS

# A String needs ritzlib.string linked in (slice_local's run_with).
compile_with = for_header.compile_with
run_with = slice_local.run_with

pytestmark = [pytest.mark.integration, pytest.mark.batched]

TYPES = """\
import ritzlib.string
import ritzlib.strview
import ritzlib.option

struct Holder
    text: StrView

struct Slot
    n: Option<i64>

fn make() -> String
    string_from("abcd")

fn len_of(v: StrView) -> i64
    v.len

fn consume(s: String) -> i64
    s.len()
"""

ARM = "dropped at {at} (end of match arm)"
BLOCK = "dropped at {at} (end of block)"
LOOP = "dropped at {at} (end of loop body)"
MOVED = "moved at {at}"
REASSIGNED = "reassigned at {at}"

# Each: (body of `fn f(n: i64) -> i64`, view, root, how, scrutinee).
REFUSED = {
    # `@k` after a write of the place `k` matched: the arm's own copy.
    "payload_of_a_written_place": ("    var s = Slot { n: Some(n) }\n"
                                   "    let r: @&Slot = @&s\n"
                                   "    var kept: Option<@i64> = None\n"
                                   "    match r.n\n"
                                   "        Some(k) =>\n"
                                   "            r.n = None\n"
                                   "            ~kept = Some(@k)\n"
                                   "        None => pass\n"
                                   "    match ^kept\n"
                                   "        Some(k) => 1\n"
                                   "        None => 0\n",
                                   "kept", "k", ARM, ""),
    # 's dash: the String moves into the arm, whose end drops it.
    "match_arm_payload": ("    let cmdline: Option<String> = Some(make())\n"
                          "    let args: Option<StrView> = match cmdline\n"
                          "        Some(text) => ~Some(text.as_view())\n"
                          "        None => None\n"
                          "    match ^args\n"
                          "        Some(v) => v.len\n"
                          "        None => 0\n",
                          "args", "text", ARM, "cmdline"),
    # A block arm's tail: `let v = { let s = make(); s.as_view() }`.
    "match_arm_block_tail": ("    let o: Option<i64> = Some(n)\n"
                             "    let v: StrView = match o\n"
                             "        Some(k) =>\n"
                             "            let s = make()\n"
                             "            ~s.as_view()\n"
                             "        None => \"x\"\n"
                             "    ^v.len\n",
                             "v", "s", ARM, ""),
    "if_arm_tail": ("    let v: StrView = if n > 0\n"
                    "        let s = make()\n"
                    "        ~s.as_view()\n"
                    "    else\n"
                    "        \"x\"\n"
                    "    ^v.len\n",
                    "v", "s", BLOCK, ""),
    "struct_field": ("    var h = Holder { text: \"\" }\n"
                     "    if n > 0\n"
                     "        let s = make()\n"
                     "        ~h.text = s.as_view()\n"
                     "    ^h.text.len\n",
                     "h", "s", BLOCK, ""),
    "struct_literal": ("    var h = Holder { text: \"\" }\n"
                       "    if n > 0\n"
                       "        let s = make()\n"
                       "        ~h = Holder { text: s.as_view() }\n"
                       "    ^h.text.len\n",
                       "h", "s", BLOCK, ""),
    "reassigned_root": ("    var s = make()\n"
                        "    let v = s.as_view()\n"
                        "    ~s = make()\n"
                        "    ^v.len\n",
                        "v", "s", REASSIGNED, ""),
    # Moved into a call, which drops it.
    "moved_root": ("    let s = make()\n"
                   "    let v = s.as_view()\n"
                   "    let k = consume(~s)\n"
                   "    ^v.len + k\n",
                   "v", "s", MOVED, ""),
    # The next iteration reads the last one's String.
    "loop_iteration": ("    var last: StrView = \"\"\n"
                       "    var total: i64 = 0\n"
                       "    for i in 0..n\n"
                       "        total = total + ^last.len\n"
                       "        let s = make()\n"
                       "        ~last = s.as_view()\n"
                       "    total\n",
                       "last", "s", LOOP, ""),
    # Borrowing follows a `let` of a borrowing value.
    "through_a_let": ("    var w: StrView = \"\"\n"
                      "    if n > 0\n"
                      "        let s = make()\n"
                      "        let v = s.as_view()\n"
                      "        ~w = v\n"
                      "    ^w.len\n",
                      "w", "s", BLOCK, ""),
}

# Each runs, and returns its value: `f(3)`.
LEGAL = {
    # 's fix: the arm borrows the scrutinee in place, which outlives it.
    "match_a_reference": ("    let cmdline: Option<String> = Some(make())\n"
                          "    let args: Option<StrView> = match @cmdline\n"
                          "        Some(text) => Some(text.as_view())\n"
                          "        None => None\n"
                          "    match args\n"
                          "        Some(v) => v.len\n"
                          "        None => 0\n", 4),
    "view_of_a_param": ("    g(make(), @make())\n", 8),
    "view_of_a_mut_param": ("    var s = make()\n    h(s)\n", 4),
    # Passed straight into a call: nothing holds it.
    "view_into_a_call": ("    var total: i64 = 0\n"
                         "    for i in 0..n\n"
                         "        let s = make()\n"
                         "        total = total + len_of(s.as_view())\n"
                         "    total\n", 12),
    # The String outlives every read of its view.
    "longer_lived_root": ("    let s = make()\n"
                          "    var w: StrView = \"\"\n"
                          "    if n > 0\n"
                          "        w = s.as_view()\n"
                          "    w.len\n", 4),
    # The dangling view is written before it's read again.
    "view_reassigned_first": ("    var w: StrView = \"\"\n"
                              "    var k: i64 = 0\n"
                              "    if n > 0\n"
                              "        let s = make()\n"
                              "        w = s.as_view()\n"
                              "        k = w.len\n"
                              "    w = \"xyz\"\n"
                              "    w.len + k - 4\n", 3),
    # Read in the iteration that owns the String, never after.
    "loop_view_reset": ("    var total: i64 = 0\n"
                        "    for i in 0..n\n"
                        "        let s = make()\n"
                        "        var v: StrView = s.as_view()\n"
                        "        total = total + v.len\n"
                        "        v = \"\"\n"
                        "    total\n", 12),
    # Moved into a local: the String's bytes move with it, and live on.
    "moved_into_a_local": ("    let s = make()\n"
                           "    let v = s.as_view()\n"
                           "    let t = s\n"
                           "    let h = Holder { text: v }\n"
                           "    h.text.len + t.len() - 5\n", 3),
    # A moved root's views, never read after the move.
    "moved_after_last_read": ("    let s = make()\n"
                              "    let v = s.as_view()\n"
                              "    let k = v.len\n"
                              "    let t = s\n"
                              "    k + t.len() - 5\n", 3),
    # A root moved on a path that leaves: the view is read on the other.
    "moved_then_returned": ("    let s = make()\n"
                            "    let v = s.as_view()\n"
                            "    if n > 5\n"
                            "        let t = s\n"
                            "        return t.len()\n"
                            "    v.len - 1\n", 3),
}

HELPERS = """\
fn g(s: String, r: @String) -> i64
    let v = s.as_view()
    let w = r.as_view()
    v.len + w.len

fn h(s:& String) -> i64
    let v = s.as_view()
    v.len
"""


def _program(body):
    return f"{TYPES}\n{HELPERS}\nfn f(n: i64) -> i64\n{body}\npub fn main() -> i32\n    f(3) as i32\n"


def _locate(text, mark):
    """`text` without its first `mark`, and where it was as `line:col`."""
    i = text.index(mark)
    before = text[:i]
    return text[:i] + text[i + 1:], f"{before.count(chr(10)) + 1}:{i - before.rfind(chr(10))}"


def _params(table):
    for site in sorted(table):
        for compiler in COMPILERS:
            yield pytest.param(site, compiler, id=f"{site}-{compiler}")


@pytest.mark.parametrize("site,compiler", list(_params(REFUSED)))
def test_a_view_read_after_its_root_is_refused(compile_with, compiler, site):
    body, view, root, how, scrutinee = REFUSED[site]
    src = _program(body)
    src, gone = _locate(src, "~")
    src, use = _locate(src, "^")
    # `~` after `^` on one line would shift: no row does that.
    assert src.count("^") == 0 and src.count("~") == 0
    comp, ll, _work = compile_with(compiler, site, src)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0, f"{compiler} accepted {site}:\n{src}"
    found = [(at, re.sub(r"\S*main\.ritz:", "main.ritz:", msg))
             for at, msg in re.findall(r"main\.ritz:(\d+:\d+): (?:error: )?(.*)", out)]
    want = view_outlives(view, root, how.format(at=f"main.ritz:{gone}"), scrutinee)
    assert (use, want) in found, f"{compiler}: {site}, wanted {use}: {want}\n{src}\n{out[-2000:]}"


@pytest.mark.parametrize("site,compiler", list(_params(LEGAL)))
def test_a_view_read_while_its_root_lives_runs(run_with, compiler, site):
    body, want = LEGAL[site]
    assert run_with(compiler, site, _program(body)) == want
