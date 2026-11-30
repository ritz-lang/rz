#!/usr/bin/env python3
"""Emit the TOML corpus reference used by ritzlib/toml.ritz's parity test.

The corpus is a **fixed** set of fixture files under
`ritzlib/tests/toml_fixtures/`, each parsed with Python's `tomllib` (the
reference implementation), canonicalised to JSON, and written to
`ritzlib/tests/toml_corpus.json`.  The Ritz test
`ritzlib/tests/test_toml_corpus.ritz` parses the same fixtures with
`ritzlib.toml`, turns each document into the same JSON shape, and compares
the two texts: agreement for every fixture is the parity claim of AGAST
#5099.

The corpus is frozen on purpose.  It began as every `ritz.toml` in the tree,
which went stale whenever another change added or moved one; a fixed fixture
set (a few real manifests frozen as text, plus documents for every scalar,
array and table form) cannot be invalidated by an unrelated change.  Add a
fixture and rerun `--write` to grow it.

    python3 tools/toml_corpus.py            # print the reference to stdout
    python3 tools/toml_corpus.py --write    # regenerate the checked-in file
    python3 tools/toml_corpus.py --check    # exit 1 if the file is stale

`test_toml_corpus.py` runs `--check` (through `render`) in `make tools-unit`.
The checked-in file is generated data: never edit it by hand.  A float in a
fixture would abort with a message rather than emit an inexact value: the
reference has no float representation (ritzlib's unit tests cover floats).
Datetimes are emitted as their ISO-8601 lexical form, matching ritzlib.toml's
datetime-as-Text rule.
"""

import argparse
import datetime
import json
import sys
import tomllib
from pathlib import Path

# projects/ritz/tools/toml_corpus.py -> the repository root.
REPO = Path(__file__).resolve().parents[3]
REFERENCE = REPO / "projects/ritz/ritzlib/tests/toml_corpus.json"
CORPUS = Path("projects/ritz/ritzlib/tests/toml_fixtures")


def corpus_files(repo: Path = REPO) -> list[Path]:
    """Every fixture `.toml` under the fixed corpus directory, sorted."""
    return sorted((repo / CORPUS).glob("*.toml"))


def canonical(value):
    """`value` as the JSON shape the Ritz test produces for the same TOML.

    Tables become objects in insertion order, arrays become arrays, strings
    stay strings.  A datetime has no JSON form, so it becomes its ISO-8601
    text (ritzlib.toml keeps the same lexeme as a Text value).
    """
    if isinstance(value, dict):
        return {k: canonical(v) for k, v in value.items()}
    if isinstance(value, list):
        return [canonical(v) for v in value]
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        raise ValueError(
            f"float in the corpus ({value!r}): the reference has no float "
            "representation; extend canonicalisation and ritzlib.toml's "
            "corpus dump together")
    if isinstance(value, str):
        return value
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    raise ValueError(f"unexpected TOML value {value!r} ({type(value).__name__})")


def reference(repo: Path = REPO) -> dict:
    """The whole reference document: every corpus file and its canonical value."""
    files = []
    for path in corpus_files(repo):
        with path.open("rb") as f:
            data = tomllib.load(f)
        files.append({
            "path": path.relative_to(repo).as_posix(),
            "value": canonical(data),
        })
    return {"files": files}


def render(repo: Path = REPO) -> str:
    """The checked-in file's exact text: `indent=2`, UTF-8 kept verbatim."""
    return json.dumps(reference(repo), indent=2, ensure_ascii=False) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true",
                       help=f"rewrite {REFERENCE.relative_to(REPO)}")
    group.add_argument("--check", action="store_true",
                       help="exit 1 if the checked-in file is stale")
    args = parser.parse_args(argv)

    text = render()
    if args.write:
        REFERENCE.write_text(text, encoding="utf-8")
        print(f"wrote {REFERENCE.relative_to(REPO)}: "
              f"{len(reference()['files'])} files")
        return 0
    if args.check:
        current = REFERENCE.read_text(encoding="utf-8") if REFERENCE.is_file() else ""
        if current != text:
            print(f"{REFERENCE.relative_to(REPO)} is stale; "
                  "run python3 tools/toml_corpus.py --write", file=sys.stderr)
            return 1
        print(f"{REFERENCE.relative_to(REPO)}: current")
        return 0
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
