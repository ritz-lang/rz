"""The checked-in TOML corpus reference must match Python's tomllib (AGAST #5099).

`tools/toml_corpus.py` generates `ritzlib/tests/toml_corpus.json` from every
`ritz.toml` under `projects/`; `ritzlib/tests/test_toml_corpus.ritz` compares
ritzlib.toml's parse of the same files against it.  This test closes the loop
from the Python side: if a ritz.toml is added or changed, the reference is
stale and this fails until `python3 tools/toml_corpus.py --write` runs.

Runs in `make tools-unit` (`pytest tools/`).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import toml_corpus
from toml_corpus import REFERENCE, REPO, reference, render

pytestmark = pytest.mark.unit


def test_reference_matches_tomllib_for_every_corpus_file():
    """Fresh tomllib output equals the checked-in reference, file for file."""
    assert REFERENCE.is_file(), f"missing {REFERENCE}"
    entries = reference(REPO)["files"]
    # The corpus is every `projects/**/ritz.toml`, not a sample.  A file
    # added or removed changes this set, hence the rendered text, hence the
    # equality below.
    assert len(entries) >= 100
    for entry in entries:
        assert entry["path"].startswith("projects/")
        assert entry["path"].endswith("/ritz.toml")
    assert REFERENCE.read_text(encoding="utf-8") == render(REPO), (
        "ritzlib/tests/toml_corpus.json is stale; regenerate it with "
        "python3 tools/toml_corpus.py --write")
