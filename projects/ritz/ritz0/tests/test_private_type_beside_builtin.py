"""A private type named as a built-in stays in its file (LANGUAGE_SPEC §15.3).

ritzlib.span's `struct Span<T>` is the type `[T]` names in every file, and
R36's `impl Bytes for Span<u8>` stands in span.ritz because its target is
that built-in.  A file may still declare a private `struct Span` of its own:
it is invisible outside that file, so it neither breaks an importer's
`Span<T>` nor the file's own `[T]`.

The twin rule renamed every definition the compiled file did not see, and a
non-`pub` ritzlib `Span<T>` is seen by no file, so the built-in was renamed
too (`Span__<hash>`), and span.ritz's impl was refused:

    span.ritz:220:16: an impl covers every instantiation of `Span__2b0f64d7`

The built-in's own declaration keeps its name; its twin is the one renamed.
On all three compilers, each file compiled to its own object, linked and run.
"""

import pytest

from test_private_const_no_clash import COMPILERS, _run, _write

pytestmark = pytest.mark.integration

# The ritzmmo shape: a private, non-generic Span with a method and a private
# fn that use it, behind a pub fn.
HEIGHTS = """\
struct Span
    at: i32
    next: i32

impl Span
    fn width(self: @Span) -> i32
        self.next - self.at

fn span_of(n: i32) -> Span
    Span { at: n, next: n + 3 }

pub fn sample_height(n: i32) -> i32
    let s: Span = span_of(n)
    s.width()
"""

IMPORTER = """\
import ritzlib.span
import heights { sample_height }

pub fn main() -> i32
    let xs: [i32] = [4, 5]
    let s: Span<i32> = span_slice<i32>(@xs, 0, 2)
    s.len as i32 * 10 + sample_height(1)
"""

# One file: its own private Span, and ritzlib's through `[T]`.
OWN_BESIDE_SLICE = """\
import ritzlib.span

struct Span
    at: i32
    next: i32

impl Span
    fn width(self: @Span) -> i32
        self.next - self.at

pub fn main() -> i32
    let xs: [i32] = [4]
    let s: Span = Span { at: 1, next: 4 }
    xs.len as i32 * 10 + s.width()
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_imports_private_span_beside_span_t(compiler, tmp_path):
    """The ticket's case: heights' private Span, the importer's Span<T>."""
    _write(tmp_path, {"heights": HEIGHTS, "t": IMPORTER})
    assert _run(compiler, tmp_path, ["heights", "t"]) == 23


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_files_own_private_span_beside_its_slices(compiler, tmp_path):
    """`Span` written in the file is its own; `[i32]` is the built-in."""
    _write(tmp_path, {"t": OWN_BESIDE_SLICE})
    assert _run(compiler, tmp_path, ["t"]) == 13

