"""AGAST #6754: a method called directly on a call that returns an enum.

`answer.reply().count()`, where `reply()` returns `@SearchReply` (an enum),
was refused by ritz1 with "Cannot call method 'count' on unknown type"; the
same shape on a struct-returning call compiled.  Each row calls the enum's
method straight on the call, by reference and by value, from a free
function and from a method.
"""

from __future__ import annotations

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_runs

_PRELUDE = """\
enum Reply
    Empty
    Found(i32)

impl Reply
    fn count(self: @Reply) -> i32
        match self
            Reply.Empty => 0
            Reply.Found(n) => n

    fn twice(self: Reply) -> i32
        match self
            Reply.Empty => 0
            Reply.Found(n) => n * 2

struct Answer
    reply: Reply

impl Answer
    fn reply(self: @Answer) -> @Reply
        @self.reply

    fn copy(self: @Answer) -> Reply
        self.reply

enum Shade
    Light
    Dark

impl Shade
    fn level(self: @Shade) -> i32
        match self
            Shade.Light => 1
            Shade.Dark => 2

struct Lamp
    shade: Shade

impl Lamp
    fn shade(self: @Lamp) -> @Shade
        @self.shade

fn found(n: i32) -> Reply
    Reply.Found(n)

fn reply_of(a: @Answer) -> @Reply
    @a.reply

"""


def _main(expr: str) -> str:
    return (
        _PRELUDE
        + "pub fn main() -> i32\n    let answer = Answer { reply: Reply.Found(5) }\n"
        + f"    {expr}\n"
    )


# name -> (program, exit code)
RUNS = {
    # The ticket's shape: a method returning `@Enum`, then the enum's method.
    "method_ref_enum": (_main("answer.reply().count()"), 5),
    "fn_ref_enum": (_main("reply_of(@answer).count()"), 5),
    # A fieldless enum by reference, and the result in an expression.
    "fieldless_ref_enum": (_main("let lamp = Lamp { shade: Shade.Dark }\n    lamp.shade().level() + answer.reply().count()"), 7),
    # By value, from a method and from a free function.
    "method_value_enum": (_main("answer.copy().twice()"), 10),
    "fn_value_enum": (_main("found(4).twice() + found(3).count()"), 11),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_method_on_an_enum_returning_call(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUNS)
