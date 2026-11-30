"""The checked-in TOML corpus reference must match Python's tomllib (AGAST #5099).

`tools/toml_corpus.py` generates `ritzlib/tests/toml_corpus.json` from the
fixed fixtures under `ritzlib/tests/toml_fixtures/`;
`ritzlib/tests/test_toml_corpus.ritz` compares ritzlib.toml's parse of the
same fixtures against it.  This test closes the loop from the Python side: if
a fixture is added or changed, the reference is stale and this fails until
`python3 tools/toml_corpus.py --write` runs.  The corpus is frozen on
purpose, so an unrelated change to the tree cannot make it stale.

Runs in `make tools-unit` (`pytest tools/`).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import toml_corpus
from toml_corpus import CORPUS, REFERENCE, REPO, reference, render

pytestmark = pytest.mark.unit


def test_reference_matches_tomllib_for_every_corpus_file():
    """Fresh tomllib output equals the checked-in reference, file for file."""
    assert REFERENCE.is_file(), f"missing {REFERENCE}"
    entries = reference(REPO)["files"]
    # The corpus is the fixed fixture set, not a sample: a fixture added or
    # removed changes this set, hence the rendered text, hence the equality
    # below.  The floor keeps it from silently shrinking to nothing.
    assert len(entries) >= 8
    corpus_prefix = CORPUS.as_posix() + "/"
    for entry in entries:
        assert entry["path"].startswith(corpus_prefix), entry["path"]
        assert entry["path"].endswith(".toml")
    assert REFERENCE.read_text(encoding="utf-8") == render(REPO), (
        "ritzlib/tests/toml_corpus.json is stale; regenerate it with "
        "python3 tools/toml_corpus.py --write")
