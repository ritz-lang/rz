"""AGAST #6412: a print placeholder can't hold a string literal.

`print("{\\"x\\"}")` printed `{"x"}` verbatim in ritz0 and ritz1: a placeholder
ends at the literal's closing quote, and inside a "..." literal a quote is
always the escaped `\\"`, so the `{` was taken as a literal brace. That text
reads as a placeholder holding the string literal `"x"`, and also as JSON;
the compilers can't tell which was meant, so neither guesses. A `{` whose
matching `}` lies past a `\\"` is refused in a literal the print builtins
split, naming the fix: `\\{` for a literal brace, or a name bound to the
string. A `{` with no match at all stays a literal brace, and a literal
anywhere else keeps its bytes.

ORACLE: each refused program fails to compile under both compilers with the
same named message; each accepted one prints a pinned byte string under both.
"""

import pytest

from test_ritz1_print_interpolation import _assert_parity, _compile

pytestmark = [pytest.mark.usefixtures("ritz1_bin"), pytest.mark.integration]

MESSAGE = "a print placeholder can't hold a string literal"

# One row per builtin family that splits its literal: print (the ticket's
# repro), a nested JSON object, format_into, and println, which splits only
# when the literal holds a real placeholder too.
REFUSE = {
    "print": 'print("{\\"x\\"}\\n")',
    "json": 'let x: i64 = 9\n    print("{\\"k\\": {x}}\\n")',
    "format_into": (
        'var s: String = String.new()\n'
        '    format_into(@&s, "{\\"x\\"}")\n'
        '    prints(s.as_view())'
    ),
    "println": 'let x: i64 = 9\n    println("{x} {\\"y\\"}")',
}


@pytest.mark.parametrize("case", sorted(REFUSE))
def test_placeholder_past_a_quote_is_refused(tmp_path, case):
    program = (
        "import ritzlib.io\nimport ritzlib.string\nimport ritzlib.fmt\n\n"
        "pub fn main() -> i32\n    " + REFUSE[case] + "\n    return 0\n"
    )
    for compiler in ("ritz0", "ritz1_bootstrap"):
        comp, _ = _compile(compiler, tmp_path, f"refuse_{case}", program)
        out = comp.stdout + comp.stderr
        assert comp.returncode != 0, f"{compiler} accepted {case}:\n{out[-1500:]}"
        assert "Traceback" not in out, out[-2000:]
        assert MESSAGE in out, f"{compiler} ({case}) did not name the rule:\n{out[-1500:]}"


# What still prints: the escaped-brace form of the refused JSON, a `{` with
# no match (ritzunit's bench JSON), and a literal outside a print, which keeps
# its bytes and prints through a placeholder naming it.
ACCEPT = """\
pub fn main() -> i32
    let x: i64 = 9
    let s: StrView = "{\\"x\\"}"
    print("\\{\\"k\\": {x}\\}\\n")
    print("{\\"name\\":\\"{x}\\",\\n")
    print("{s}\\n")
    return 0
"""


def test_unambiguous_braces_still_print(tmp_path):
    _assert_parity(
        tmp_path, "accept", ACCEPT, b'{"k": 9}\n{"name":"9",\n{"x"}\n'
    )
