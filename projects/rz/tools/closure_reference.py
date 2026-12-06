#!/usr/bin/env python3
"""ritz0's import closure for every query of a corpus, the reference
projects/rz/src/import_resolver.ritz is held to.

A ritz0 build asks ritz0/list_deps.py for each target's import closure; any
other build answers the same query natively (src/import_resolver.ritz).
testdata/closure_queries.json holds the queries an Indium image build asks
(every package indium_build.py stages, the kernel and rz itself), with the
repository root written `<ROOT>`:

    {"shapes": [{"project_root", "deps", "sources", "ritz_path"}, ...],
     "queries": [[shape index, entry], ...]}

This prints a JSON list with one `{"query", "answer"}` per query, in
order: the query with `<ROOT>` replaced (its `entry` beside the shape's
fields) and what `list_deps.py --record` prints for it, `{"files",
"misses", "configs"}`, or `{"error": message}` when it fails. It runs
ritz0's resolver in a pool of worker processes, not one list_deps.py per
query, so test/test_import_resolver.ritz can compare all of them within a
test's time limit. PART of PARTS answers every PARTS-th query from the
PART-th (0-based), so the comparison can be split across tests.

    closure_reference.py CORPUS ROOT [PART PARTS]
"""

import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects/ritz/ritz0"))

from import_resolver import collect_closure  # noqa: E402
from list_deps import parse_deps_arg  # noqa: E402

# Enough workers to answer the corpus in a few seconds. Each sets RITZ_PATH
# per query, which a process of its own makes safe.
WORKERS = min(32, os.cpu_count() or 1)


def answer(query: dict) -> dict:
    os.environ["RITZ_PATH"] = query["ritz_path"]
    sources = json.loads(query["sources"]) if query["sources"] else None
    deps = parse_deps_arg(query["deps"]) if query["deps"] else None
    try:
        return collect_closure(query["entry"], project_root=query["project_root"] or None,
                               dependencies=deps, source_roots=sources)
    except Exception as e:  # list_deps.py reports any failure the same way
        return {"error": str(e)}


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 4):
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    part, parts = (int(argv[2]), int(argv[3])) if len(argv) == 4 else (0, 1)
    corpus = json.loads(Path(argv[0]).read_text().replace("<ROOT>", argv[1]))
    shapes = corpus["shapes"]
    queries = [dict(shapes[i], entry=entry) for i, entry in corpus["queries"][part::parts]]
    # One query per task: a few queries (deckard's main) take ~3 s alone, and
    # batching others behind them on one worker sets the part's wall time.
    with ProcessPoolExecutor(WORKERS) as pool:
        answers = list(pool.map(answer, queries, chunksize=1))
    print(json.dumps([{"query": q, "answer": a} for q, a in zip(queries, answers)]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
