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
~300 files and take seconds alone; most resolve a handful of files in
milliseconds. Splitting PARTS-th-query-from-the-PART-th ignores that, so an
unlucky stride can land several of the expensive ones in the same part
while others get none. And the parts run one after another on one store:
on a cold one (a fresh CI runner) each module is parsed by the first part
whose closures reach it, so the shared ones (ritzlib, its 1.4 MB
unicode_tables) all land on the first parts. `--balance` fixes a corpus's
`part_of` so that each part costs roughly the same when the parts run in
order on a cold store, answering and parsing both counted:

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

# Parsing this many bytes of source on a cold store costs ritz0 about what
# answering costs per file of a closure on a warm one (over the whole
# corpus: 1.5 us a byte, 5.8 ms a closure file).
PARSE_BYTES_PER_FILE = 4000

# The CPUs of the runner --balance sizes parts for: GitHub's ubuntu-latest,
# where test-all runs on a cold store.
RUNNER_CPUS = 4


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


class ColdParts:
    """Parts being filled with queries, and what each costs when the parts
    run in order on a cold store, in closure files answered.

    Answering a query costs its closure's file count plus one; a module of
    `sizes` (bytes) costs its parse, paid by the first part whose closures
    reach it. The pool spreads a part's work over RUNNER_CPUS, but a
    query's answer and a module's parse are each one worker's, so a part
    costs at least its longest answer plus its longest parse."""

    def __init__(self, parts: int, sizes: dict[str, int]) -> None:
        self.sizes = sizes
        self.work = [0.0] * parts
        self.longest_answer = [0.0] * parts
        self.parsed: list[dict[str, float]] = [{} for _ in range(parts)]
        self.first: dict[str, int] = {}
        self.costs = [0.0] * parts

    def parse(self, f: str) -> float:
        return self.sizes[f] / PARSE_BYTES_PER_FILE

    def _cost(self, work: float, longest_answer: float, parses: Iterable[float]) -> float:
        return max(work / RUNNER_CPUS, longest_answer + max(parses, default=0.0))

    def costs_with(self, files: list[str], part: int) -> list[float]:
        """Every part's cost were a query whose closure is `files` added to
        `part`. It takes over the parse of each of its modules a later part
        parses first."""
        answer = len(files) + 1
        work = self.work[part] + answer
        new: list[float] = []
        lost: dict[int, set[str]] = {}
        for f in files:
            was = self.first.get(f)
            if was is None or was > part:
                new.append(self.parse(f))
                work += self.parse(f)
            if was is not None and was > part:
                lost.setdefault(was, set()).add(f)
        costs = list(self.costs)
        costs[part] = self._cost(work, max(self.longest_answer[part], answer),
                                 [*self.parsed[part].values(), *new])
        for k, gone in lost.items():
            kept = [c for f, c in self.parsed[k].items() if f not in gone]
            costs[k] = self._cost(self.work[k] - sum(self.parse(f) for f in gone),
                                  self.longest_answer[k], kept)
        return costs

    def add(self, files: list[str], part: int) -> None:
        """Add a query whose closure is `files` to `part`."""
        self.costs = self.costs_with(files, part)
        self.work[part] += len(files) + 1
        self.longest_answer[part] = max(self.longest_answer[part], len(files) + 1)
        for f in files:
            was = self.first.get(f)
            if was is not None and was <= part:
                continue
            if was is not None:
                del self.parsed[was][f]
                self.work[was] -= self.parse(f)
            self.parsed[part][f] = self.parse(f)
            self.work[part] += self.parse(f)
            self.first[f] = part


def cold_loads(closures: list[list[str]], sizes: dict[str, int], part_of: list[int],
               parts: int) -> list[float]:
    """What each of `parts` parts costs (ColdParts) when query i, whose
    closure is `closures[i]`, is in part `part_of[i]`."""
    filled = ColdParts(parts, sizes)
    for files, part in zip(closures, part_of):
        filled.add(files, part)
    return filled.costs


def assign_parts(closures: list[list[str]], sizes: dict[str, int], parts: int) -> list[int]:
    """The part of `parts` for each query whose closure is `closures`, so the
    costliest part of cold_loads costs as little as greedy assignment finds:
    the costliest query first, each to the part that leaves the costliest
    part cheapest, then the part itself cheapest, then the later part (an
    earlier part can then take over a later one's parses)."""
    filled = ColdParts(parts, sizes)
    own = [len(files) + 1 + sum(filled.parse(f) for f in files) for files in closures]
    part_of = [0] * len(closures)
    for i in sorted(range(len(closures)), key=lambda i: (-own[i], i)):
        options = []
        for p in range(parts):
            costs = filled.costs_with(closures[i], p)
            options.append((max(costs), costs[p], -p, p))
        part_of[i] = min(options)[3]
        filled.add(closures[i], part_of[i])
    return part_of


def balance(corpus_path: Path, root: str, parts: int) -> None:
    """Resolve every query of `corpus_path` once for its closure, then write
    back the `part_of` assign_parts gives for `parts` parts, and print each
    part's cold_loads to stderr."""
    text = corpus_path.read_text()
    corpus = json.loads(text.replace("<ROOT>", root))
    queries = resolved_queries(corpus)
    with ProcessPoolExecutor(WORKERS) as pool:
        closures = [a.get("files", []) for a in pool.map(answer, queries, chunksize=1)]
    sizes = {f: os.path.getsize(f) for files in closures for f in files}
    part_of = assign_parts(closures, sizes, parts)
    loads = cold_loads(closures, sizes, part_of, parts)
    print("cold cost per part, in closure files: " + " ".join(f"{x:.0f}" for x in loads),
          file=sys.stderr)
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
