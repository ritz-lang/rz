"""ritz1's IR builders take the emitter, not a pointer to its register counter.

They allocate their destination with `next_reg(s)`, so no `*i32` into
`FnCtx.reg_counter` is handed out (AGAST #6796).
"""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from standard_report import scan_tree, summarise

pytestmark = pytest.mark.unit

RITZ1_SRC = Path(__file__).resolve().parent.parent.parent / "ritz1" / "src"


def test_emitter_ir_has_no_out_params():
    summary = summarise(scan_tree([RITZ1_SRC / "emitter_ir.ritz"]))
    assert summary["out-param"] == {"violations": 0, "exempt": 0}


def test_no_pointer_to_the_register_counter_leaves_fnctx():
    takes = re.compile(r"@\s*s\.fcx\.reg_counter\b")
    sites = [
        f"{p.name}:{n}"
        for p in sorted(RITZ1_SRC.glob("*.ritz"))
        for n, line in enumerate(p.read_text().splitlines(), 1)
        if takes.search(line)
    ]
    assert sites == []
