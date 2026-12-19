"""AGAST #6826: ritz1 passes a run of tokens as a `[Token]`, never a
(`*Token`, count) pair, and owes no exemption for it.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from standard_report import scan_tree, summarise

pytestmark = pytest.mark.unit

RITZ_ROOT = Path(__file__).resolve().parent.parent.parent


def test_ritz1_has_no_pointer_length_pairs():
    summary = summarise(scan_tree([RITZ_ROOT / "ritz1" / "src"]))
    assert summary["ptr-len-param"] == {"violations": 0, "exempt": 0}
