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
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from pathlib import Path
from typing import Iterable

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects/ritz/ritz0"))

from import_resolver import ImportResolver, collect_closure  # noqa: E402
from list_deps import parse_deps_arg  # noqa: E402
from module_interface import load_interface  # noqa: E402
from ritz_ast import Import  # noqa: E402

# Enough workers to answer the corpus in a few seconds, one per CPU this
# process may run on. Each sets RITZ_PATH per query, which a process of its
# own makes safe.
WORKERS = min(32, len(os.sched_getaffinity(0)))


def answer(query: dict) -> dict:
    os.environ["RITZ_PATH"] = query["ritz_path"]
    sources = json.loads(query["sources"]) if query["sources"] else None
    deps = parse_deps_arg(query["deps"]) if query["deps"] else None
    try:
        return collect_closure(query["entry"], project_root=query["project_root"] or None,
                               dependencies=deps, source_roots=sources)
    except Exception as e:  # list_deps.py reports any failure the same way
        return {"error": str(e)}


def _context(query: dict) -> tuple:
    """What `query`'s imports resolve against: its shape, and, when it names
    no project root, the directory ritz0 looks for one from."""
    anchor = "" if query["project_root"] else str(Path(query["entry"]).resolve().parent)
    return (query["project_root"], query["deps"], query["sources"], query["ritz_path"], anchor)


def _resolver(context: tuple, resolvers: dict[tuple, ImportResolver]) -> ImportResolver:
    """`resolvers`' resolver for `context`, built as collect_closure builds
    one the first time it is asked for."""
    resolver = resolvers.get(context)
    if resolver is None:
        project_root, deps, sources, ritz_path, anchor = context
        os.environ["RITZ_PATH"] = ritz_path
        resolver = ImportResolver(project_root or None, use_cache=False,
                                  dependencies=parse_deps_arg(deps) if deps else None,
                                  source_roots=json.loads(sources) if sources else None,
                                  use_interfaces=True)
        if resolver.project_root is None:
            resolver.project_root = resolver._find_project_root(Path(anchor))
        resolvers[context] = resolver
    return resolver


def _import_names(path: str) -> list[list[str]]:
    """The names module `path` imports, its interface loaded into the store
    on the way. A module that does not parse imports nothing here: answering
    its query reports the error."""
    try:
        module = load_interface(path)
    except Exception:
        return []
    return [item.path for item in module.items if isinstance(item, Import)]


def warm(pool: ProcessPoolExecutor, queries: list[dict], until: Iterable[Future]) -> None:
    """Load the modules the closures of `queries` reach into ritz0's
    interface store, each parsed once, spread across `pool`, until every
    future of `until` is done or every module is loaded.

    The pool parses each module as soon as an import reaches it, and this
    process resolves its imports as it finishes, in each context that
    reached it: a query answered after the walk parses nothing."""
    resolvers: dict[tuple, ImportResolver] = {}
    reached: set[tuple[str, tuple]] = set()
    names_of: dict[str, list[list[str]]] = {}   # each module parsed, by path
    waiting: dict[str, list[tuple]] = {}        # each module being parsed: its contexts
    running: dict[Future, str] = {}

    def follow(path: str, names: list[list[str]], context: tuple) -> None:
        resolver = _resolver(context, resolvers)
        os.environ["RITZ_PATH"] = context[3]
        for name in names:
            try:
                file = resolver._resolve_import_path(name, path)
            except Exception:  # answering reports it
                continue
            if file is not None:
                reach(file, context)

    def reach(path: str, context: tuple) -> None:
        if (path, context) in reached:
            return
        reached.add((path, context))
        if path in names_of:
            follow(path, names_of[path], context)
        elif path in waiting:
            waiting[path].append(context)
        else:
            waiting[path] = [context]
            running[pool.submit(_import_names, path)] = path

    until = {f for f in until if not f.done()}
    if not until:
        return
    for query in queries:
        reach(str(Path(query["entry"]).resolve()), _context(query))
    while running:
        done, _ = wait(set(running) | until, return_when=FIRST_COMPLETED)
        until -= done
        if not until:
            break
        for future in done & running.keys():
            path = running.pop(future)
            names_of[path] = future.result()
            for context in waiting.pop(path):
                follow(path, names_of[path], context)
    for future in running:
        future.cancel()


def answer_all(pool: ProcessPoolExecutor, workers: int, queries: list[dict]) -> list[dict]:
    """`answer` for each of `queries`, in order, on `pool` of `workers`.

    A query is one task, so on a cold store (a fresh CI runner) a closure no
    other query shares is parsed file by file in one worker: ritz1's main,
    ~140 large modules, took seconds while the rest of the pool sat idle.
    Once a worker is idle, the closures of the queries still unanswered are
    parsed on the idle workers (warm), ahead of the workers answering them."""
    answers = [pool.submit(answer, query) for query in queries]
    pending = set(answers)
    while len(pending) >= workers:
        _, pending = wait(pending, return_when=FIRST_COMPLETED)
    slow = [query for query, future in zip(queries, answers) if future in pending]
    warm(pool, slow, pending)
    return [future.result() for future in answers]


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
        answers = answer_all(pool, WORKERS, queries)
    print(json.dumps([{"query": q, "answer": a} for q, a in zip(queries, answers)]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
