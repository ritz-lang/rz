"""AGAST #4539: memory.ritz raw *T parameters are converted or exempt.

8 exemptions: the allocator itself.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from standard_report import scan_tree, summarise

pytestmark = pytest.mark.unit

RITZ_ROOT = Path(__file__).resolve().parent.parent.parent


def test_memory_module_has_no_raw_pointer_parameters():
    """AGAST #4539: every raw *T parameter is converted or exempted with a reason."""
    summary = summarise(scan_tree([RITZ_ROOT / "ritzlib" / "memory.ritz"]))
    assert summary["raw-ptr-param"] == {"violations": 0, "exempt": 8}
    assert summary["exempt-malformed"] == {"violations": 0, "exempt": 0}


def test_memory_module_null_and_pointer_returns_only_go_down():
    """What is left: malloc and its kin, the process heap, the Allocator methods."""
    summary = summarise(scan_tree([RITZ_ROOT / "ritzlib" / "memory.ritz"]))
    assert summary["null-return"] == {"violations": 0, "exempt": 8}
    assert summary["ptr-return"] == {"violations": 0, "exempt": 9}


def test_the_bump_arena_has_no_raw_pointer_in_its_api():
    """AGAST #6983: BumpArena lends `Option<@&T>` and `Option<[T]>`."""
    summary = summarise(scan_tree([RITZ_ROOT / "ritzlib" / "bump.ritz"]))
    for key in ("raw-ptr-param", "ptr-len-param", "ptr-return", "null-return", "free-fn-method"):
        assert summary[key] == {"violations": 0, "exempt": 0}, key
