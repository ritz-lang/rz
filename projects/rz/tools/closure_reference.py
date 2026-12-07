#!/usr/bin/env python3
"""ritz0's import closure for every query of a corpus, the reference
projects/rz/src/import_resolver.ritz is held to.

A ritz0 build asks ritz0/list_deps.py for each target's import closure; any
other build answers the same query natively (src/import_resolver.ritz).
testdata/closure_queries.json holds the queries an Indium image build asks
(every package indium_build.py stages, the kernel and rz itself), with the
repository root written `<ROOT>`:

    {"shapes": [{"project_root", "deps", "sources", "ritz_path"}, ...],
     "queries": [[shape index, entry], ...],
     "part_of": "[part per query, ...]"}  # optional, see --balance

This prints a JSON list with one `{"query", "answer"}` per query, in
order: the query with `<ROOT>` replaced (its `entry` beside the shape's
fields) and what `list_deps.py --record` prints for it, `{"files",
"misses", "configs"}`, or `{"error": message}` when it fails. It runs
ritz0's resolver in a pool of worker processes, not one list_deps.py per
query, so test/test_import_resolver.ritz can compare all of them within a
test's time limit. PART of PARTS answers the queries `part_of` assigns to
PART (0-based), or every PARTS-th query from the PART-th when the corpus
has no `part_of`, so the comparison can be split across tests.

    closure_reference.py CORPUS ROOT [PART PARTS]

A few queries (deckard's main, twice in the corpus) resolve a closure of
~150 files and take seconds alone; most resolve a handful of files in
milliseconds. Splitting PARTS-th-query-from-the-PART-th ignores that, so an
unlucky stride can land several of the expensive ones in the same part
while others get none. `--balance` fixes a corpus's `part_of` so that each
part holds roughly the same total closure size instead:

    closure_reference.py --balance CORPUS ROOT PARTS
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


def resolved_queries(corpus: dict) -> list[dict]:
    """Every query of `corpus`, as `answer` takes them, in corpus order."""
    shapes = corpus["shapes"]
    return [dict(shapes[i], entry=entry) for i, entry in corpus["queries"]]


def indices_of(corpus: dict, part: int, parts: int) -> range | list[int]:
    """The indices into `corpus["queries"]` that make up `part` of `parts`."""
    part_of = corpus.get("part_of")
    if part_of is None:
        return range(part, len(corpus["queries"]), parts)
    return [i for i, p in enumerate(json.loads(part_of)) if p == part]


def balance(corpus_path: Path, root: str, parts: int) -> None:
    """Resolve every query of `corpus_path` once to weigh it by its answer's
    closure size, then write back a `part_of` that spreads that weight as
    evenly as it can across `parts` parts (longest-processing-time first:
    the heaviest query goes to the lightest part, then the next-heaviest,
    and so on)."""
    text = corpus_path.read_text()
    corpus = json.loads(text.replace("<ROOT>", root))
    queries = resolved_queries(corpus)
    with ProcessPoolExecutor(WORKERS) as pool:
        answers = pool.map(answer, queries, chunksize=1)
        weights = [len(a.get("files", [])) + 1 for a in answers]
    loads = [0] * parts
    part_of = [0] * len(weights)
    for weight, i in sorted(zip(weights, range(len(weights))), reverse=True):
        lightest = min(range(parts), key=lambda p: (loads[p], p))
        loads[lightest] += weight
        part_of[i] = lightest
    original = json.loads(text)  # <ROOT> intact: the corpus on disk stays portable
    original["part_of"] = json.dumps(part_of)
    corpus_path.write_text(json.dumps(original, indent=1) + "\n")


USAGE = "closure_reference.py CORPUS ROOT [PART PARTS] | --balance CORPUS ROOT PARTS"


def main(argv: list[str]) -> int:
    if argv[:1] == ["--balance"]:
        if len(argv) != 4:
            print(USAGE, file=sys.stderr)
            return 2
        balance(Path(argv[1]), argv[2], int(argv[3]))
        return 0
    if len(argv) not in (2, 4):
        print(USAGE, file=sys.stderr)
        return 2
    part, parts = (int(argv[2]), int(argv[3])) if len(argv) == 4 else (0, 1)
    corpus = json.loads(Path(argv[0]).read_text().replace("<ROOT>", argv[1]))
    all_queries = resolved_queries(corpus)
    queries = [all_queries[i] for i in indices_of(corpus, part, parts)]
    # One query per task: a few queries (deckard's main) take seconds alone,
    # and batching others behind them on one worker sets the part's wall
    # time; --balance keeps those few from landing in the same part.
    with ProcessPoolExecutor(WORKERS) as pool:
        answers = list(pool.map(answer, queries, chunksize=1))
    print(json.dumps([{"query": q, "answer": a} for q, a in zip(queries, answers)]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
