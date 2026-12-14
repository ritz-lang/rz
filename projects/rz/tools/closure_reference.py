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
     "part_of": "[part per query, ...]",  # optional, see --balance
     "parse_in": {module: part, ...}}     # optional, see --balance

This prints a JSON list with one `{"query", "answer"}` per query, in
order: the query with `<ROOT>` replaced (its `entry` beside the shape's
fields) and what `list_deps.py --record` prints for it, `{"files",
"misses", "configs"}`, or `{"error": message}` when it fails. It runs
ritz0's resolver in a pool of worker processes, not one list_deps.py per
query, so test/test_import_resolver.ritz can compare all of them within a
test's time limit. PART of PARTS answers the queries `part_of` assigns to
PART (0-based), or every PARTS-th query from the PART-th when the corpus
has no `part_of`, so the comparison can be split across tests; it also
loads into the store each module `parse_in` gives PART.

    closure_reference.py CORPUS ROOT [PART PARTS]

A few queries (deckard's main, twice in the corpus) resolve a closure of
~300 files and take seconds alone; most resolve a handful of files in
milliseconds. Splitting PARTS-th-query-from-the-PART-th ignores that, so an
unlucky stride can land several of the expensive ones in the same part
while others get none. And the parts run one after another on one store:
on a cold one (a fresh CI runner) each module is parsed by the first part
whose closures reach it, so the shared ones (ritzlib, its 1.4 MB
unicode_tables) all land on the first parts, and a part holding one
large closure (ritz1's main, ~140 large modules) parses all of it.
`--balance` fixes a corpus's `part_of` so that each part costs roughly the
same when the parts run in order on a cold store, answering and parsing
both counted, and its `parse_in`, the modules an earlier part parses ahead
of the costly part reaching them:

    closure_reference.py --balance CORPUS ROOT PARTS
"""

import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, wait
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects/ritz/ritz0"))

from import_resolver import collect_closure  # noqa: E402
from list_deps import failure_reason, parse_deps_arg  # noqa: E402
from module_interface import load_interface  # noqa: E402

# Enough workers to answer the corpus in a few seconds, one per CPU this
# process may run on. Each sets RITZ_PATH per query, which a process of its
# own makes safe.
WORKERS = min(32, len(os.sched_getaffinity(0)))

# The bytes of source ritz0 parses a second on one CPU (~2 us a byte over
# the corpus's largest modules; unicode_tables 2.7).
PARSE_BYTES_PER_SECOND = 500_000


def answer(query: dict) -> dict:
    os.environ["RITZ_PATH"] = query["ritz_path"]
    sources = json.loads(query["sources"]) if query["sources"] else None
    deps = parse_deps_arg(query["deps"]) if query["deps"] else None
    try:
        return collect_closure(query["entry"], project_root=query["project_root"] or None,
                               dependencies=deps, source_roots=sources)
    except Exception as e:  # list_deps.py reports any failure the same way
        return {"error": failure_reason(e)}


def timed_answer(query: dict) -> float:
    """The seconds `answer` takes for `query`."""
    start = time.perf_counter()
    answer(query)
    return time.perf_counter() - start


def parse_ahead(path: str) -> None:
    """Load module `path`'s interface into ritz0's store, so the later part
    reaching it finds it there. A module that does not parse is left out:
    answering its query reports the error."""
    try:
        load_interface(path)
    except Exception:
        pass


def answer_all(pool: ProcessPoolExecutor, queries: list[dict]) -> list[dict]:
    """`answer` for each of `queries`, in order, one task each on `pool`."""
    return list(pool.map(answer, queries, chunksize=1))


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
    """Parts being filled with queries, and what each costs, in seconds, when
    the parts run in order on a cold store.

    A query costs its answer on a warm store; a module of `sizes` (bytes)
    costs its parse, paid by the first part whose closures reach it unless
    `move` gives it to an earlier one. A part's work is
    summed, not spread over the runner's CPUs: test-all runs one test file
    per CPU, and a closure's parses follow its imports one after another."""

    def __init__(self, parts: int, sizes: dict[str, int]) -> None:
        self.sizes = sizes
        self.parsed: list[dict[str, float]] = [{} for _ in range(parts)]
        self.first: dict[str, int] = {}     # each module: the first part reaching it
        self.parser: dict[str, int] = {}    # each module: the part parsing it
        self.costs = [0.0] * parts

    def parse(self, f: str) -> float:
        return self.sizes[f] / PARSE_BYTES_PER_SECOND

    def costs_with(self, files: list[str], answer: float, part: int) -> list[float]:
        """Every part's cost were a query whose closure is `files` and whose
        answer costs `answer` added to `part`. It takes over the parse of
        each of its modules a later part parses first."""
        costs = list(self.costs)
        costs[part] += answer
        for f in files:
            was = self.first.get(f)
            if was is None or was > part:
                costs[part] += self.parse(f)
            if was is not None and was > part:
                costs[was] -= self.parse(f)
        return costs

    def add(self, files: list[str], answer: float, part: int) -> None:
        """Add a query whose closure is `files` and whose answer costs
        `answer` to `part`."""
        self.costs = self.costs_with(files, answer, part)
        for f in files:
            was = self.first.get(f)
            if was is not None and was <= part:
                continue
            if was is not None:
                del self.parsed[was][f]
            self.parsed[part][f] = self.parse(f)
            self.first[f] = part
            self.parser[f] = part

    def move(self, f: str, part: int) -> None:
        """Have `part`, no later than the first part reaching module `f`,
        parse it."""
        if part > self.first[f]:
            raise ValueError(f"{f} is first reached in part {self.first[f]}, not by {part}")
        was = self.parser[f]
        cost = self.parsed[was].pop(f)
        self.costs[was] -= cost
        self.parsed[part][f] = cost
        self.costs[part] += cost
        self.parser[f] = part


def filled_parts(closures: list[list[str]], answers: list[float], sizes: dict[str, int],
                 part_of: list[int], parts: int,
                 parse_in: dict[str, int] | None = None) -> ColdParts:
    """ColdParts with query i, whose closure is `closures[i]` and whose
    answer costs `answers[i]`, in part `part_of[i]`, and each module of
    `parse_in` parsed by its part there."""
    filled = ColdParts(parts, sizes)
    for files, cost, part in zip(closures, answers, part_of):
        filled.add(files, cost, part)
    for f, part in (parse_in or {}).items():
        filled.move(f, part)
    return filled


def cold_loads(closures: list[list[str]], answers: list[float], sizes: dict[str, int],
               part_of: list[int], parts: int,
               parse_in: dict[str, int] | None = None) -> list[float]:
    """What each of `parts` parts costs (ColdParts), as filled_parts fills
    them."""
    return filled_parts(closures, answers, sizes, part_of, parts, parse_in).costs


def assign_parts(closures: list[list[str]], answers: list[float], sizes: dict[str, int],
                 parts: int) -> list[int]:
    """The part of `parts` for each query whose closure is `closures` and
    whose answer costs `answers`, so the
    costliest part of cold_loads costs as little as greedy assignment finds:
    the costliest query first, each to the part that leaves the costliest
    part cheapest, then the part itself cheapest, then the later part (an
    earlier part can then take over a later one's parses)."""
    filled = ColdParts(parts, sizes)
    own = [cost + sum(filled.parse(f) for f in files) for files, cost in zip(closures, answers)]
    part_of = [0] * len(closures)
    for i in sorted(range(len(closures)), key=lambda i: (-own[i], i)):
        options = []
        for p in range(parts):
            costs = filled.costs_with(closures[i], answers[i], p)
            options.append((max(costs), costs[p], -p, p))
        part_of[i] = min(options)[3]
        filled.add(closures[i], answers[i], part_of[i])
    return part_of


def assign_parses(closures: list[list[str]], answers: list[float], sizes: dict[str, int],
                  part_of: list[int], parts: int) -> dict[str, int]:
    """The modules to parse ahead of the first part reaching them, each with
    the part to parse it: while the costliest part has a parse that the
    cheapest part allowed to take it (no later than the first reaching it)
    would still finish under its cost, the largest such one moves there. A
    query's answer stays in its part, but its closure's parses need not."""
    filled = filled_parts(closures, answers, sizes, part_of, parts)
    while True:
        worst = max(range(parts), key=lambda p: (filled.costs[p], p))
        moved = False
        for f, cost in sorted(filled.parsed[worst].items(), key=lambda fc: (-fc[1], fc[0])):
            allowed = [p for p in range(filled.first[f] + 1) if p != worst]
            if not allowed:
                continue
            to = min(allowed, key=lambda p: (filled.costs[p], p))
            if filled.costs[to] + cost < filled.costs[worst]:
                filled.move(f, to)
                moved = True
                break
        if not moved:
            break
    return {f: p for f, p in sorted(filled.parser.items()) if p != filled.first[f]}


def prefetch_of(corpus: dict, part: int) -> list[str]:
    """The modules `corpus`'s parse_in gives `part` to parse ahead of the
    later part reaching them."""
    return sorted(f for f, p in corpus.get("parse_in", {}).items() if p == part)


def portable(path: str, root: str) -> str:
    """`path`, under `root`, as the corpus writes it: from `<ROOT>`."""
    relative = os.path.relpath(path, root)
    if relative.startswith(".."):
        raise ValueError(f"{path} is outside the repository {root}")
    return "<ROOT>/" + relative


def balance(corpus_path: Path, root: str, parts: int) -> None:
    """Resolve every query of `corpus_path` once for its closure, and again
    on the store that warmed to time its answer, then write back the
    `part_of` assign_parts gives for `parts` parts and the `parse_in`
    assign_parses gives for it, and print each part's cold_loads to
    stderr."""
    text = corpus_path.read_text()
    corpus = json.loads(text.replace("<ROOT>", root))
    queries = resolved_queries(corpus)
    with ProcessPoolExecutor(WORKERS) as pool:
        closures = [a.get("files", []) for a in pool.map(answer, queries, chunksize=1)]
        answers = list(pool.map(timed_answer, queries, chunksize=1))  # the store is warm now
    sizes = {f: os.path.getsize(f) for files in closures for f in files}
    part_of = assign_parts(closures, answers, sizes, parts)
    parse_in = assign_parses(closures, answers, sizes, part_of, parts)
    loads = cold_loads(closures, answers, sizes, part_of, parts, parse_in)
    print("cold cost per part, in seconds on one CPU: " + " ".join(f"{x:.1f}" for x in loads),
          file=sys.stderr)
    original = json.loads(text)  # <ROOT> intact: the corpus on disk stays portable
    original["part_of"] = json.dumps(part_of)
    original["parse_in"] = {portable(f, root): p for f, p in parse_in.items()}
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
        ahead = [pool.submit(parse_ahead, f) for f in prefetch_of(corpus, part)]
        answers = answer_all(pool, queries)
        wait(ahead)
    print(json.dumps([{"query": q, "answer": a} for q, a in zip(queries, answers)]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
