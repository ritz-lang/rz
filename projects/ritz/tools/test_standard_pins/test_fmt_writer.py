"""AGAST #4539: fmt/writer.ritz raw *T parameters are converted or exempt.

No exemption: `push_bytes` is a Span<u8> (AGAST #4555), and `write_str` and
every sink take a StrView (AGAST #6400), so nothing is a raw pair.

A failure is an Errno, never a number (AGAST #6984): standard_report counts
`pub fn` status returns, so the sinks, private fns reached through a field,
are pinned here.
"""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from standard_report import scan_tree, summarise

pytestmark = pytest.mark.unit

RITZ_ROOT = Path(__file__).resolve().parent.parent.parent
WRITER = RITZ_ROOT / "ritzlib" / "fmt" / "writer.ritz"
SINK_TYPE = "fn(@&Writer, StrView) -> Result<(), Errno>"


def _code() -> str:
    """writer.ritz without its comments."""
    return re.sub(r"#.*", "", WRITER.read_text())


def test_fmt_writer_module_has_no_raw_pointer_parameters():
    """AGAST #4539: every raw *T parameter is converted or exempted with a reason."""
    summary = summarise(scan_tree([RITZ_ROOT / "ritzlib" / "fmt" / "writer.ritz"]))
    assert summary["raw-ptr-param"] == {"violations": 0, "exempt": 0}
    assert summary["ptr-len-param"] == {"violations": 0, "exempt": 0}
    assert summary["exempt-malformed"] == {"violations": 0, "exempt": 0}


def test_the_sink_field_returns_a_result():
    """The type both compilers check and call (LANGUAGE_SPEC §2.6)."""
    assert re.findall(r"^    sink: (.*?) *$", _code(), re.M) == [SINK_TYPE]


def test_every_sink_has_the_fields_type():
    sinks = re.findall(r"^fn \w+_sink\((.*?)\) -> (.*?) *$", _code(), re.M)
    assert len(sinks) == 4, sinks
    assert set(sinks) == {("w: @&Writer, data: StrView", "Result<(), Errno>")}


def test_no_fn_returns_an_integer_status():
    """`len` counts bytes; nothing else in the module returns an integer."""
    returns = re.findall(r"fn (\w+)\(.*\) -> [iu]\d+ *$", _code(), re.M)
    assert returns == ["len"]
    assert not re.search(r"return -\d", _code()), "a negative errno literal"
