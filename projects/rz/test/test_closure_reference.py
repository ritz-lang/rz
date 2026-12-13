"""closure_reference.py answers a corpus from a cold interface store.

A part of test_import_resolver.ritz runs closure_reference.py on a fresh
machine (a CI runner) with nothing in ritz0's interface store, so every
module of every closure is parsed. One query is one worker: a query whose
closure no other query shares (ritz1's main, ~140 large files) was parsed
file after file by one process while the rest of the pool sat idle. `warm`
parses the part's modules across the whole pool first, each once, so
answering parses nothing.

    python3 test/test_closure_reference.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import Future, ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))

import closure_reference  # noqa: E402

# A package `app` with a dependency namespace `geo`: main imports a module
# beside it, one in a subdirectory, and one through the namespace, and each
# of those imports further. `broken.ritz` imports a module that is nowhere.
TREE = {
    "app/ritz.toml": '[package]\nname = "app"\nsources = ["src"]\n',
    "app/src/main.ritz": "import util\nimport lib.shapes\nimport geo.point\n\nfn main() -> i32\n    0\n",
    "app/src/util.ritz": "import lib.text\n\npub fn util_one() -> i32\n    1\n",
    "app/src/lib/shapes.ritz": "import lib.text\n\npub fn shapes_two() -> i32\n    2\n",
    "app/src/lib/text.ritz": "pub fn text_three() -> i32\n    3\n",
    "app/src/broken.ritz": "import nowhere.at_all\n\nfn main() -> i32\n    0\n",
    "geo/ritz.toml": '[package]\nname = "geo"\nsources = ["src"]\n',
    "geo/src/point.ritz": "import vec\n\npub fn point_four() -> i32\n    4\n",
    "geo/src/vec.ritz": "pub fn vec_five() -> i32\n    5\n",
}
# Every module main's closure holds: each must be parsed exactly once.
MAIN_CLOSURE = ["app/src/main.ritz", "app/src/util.ritz", "app/src/lib/shapes.ritz",
                "app/src/lib/text.ritz", "geo/src/point.ritz", "geo/src/vec.ritz"]


def make_corpus(root: Path) -> list[dict]:
    for rel, text in TREE.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    deps = json.dumps({"geo": {"path": "<ROOT>/geo", "sources": ["src"]}})
    shape = {"project_root": "<ROOT>/app", "deps": deps, "sources": '["src"]',
             "ritz_path": "<ROOT>/geo"}
    corpus = {"shapes": [shape],
              "queries": [[0, "<ROOT>/app/src/main.ritz"], [0, "<ROOT>/app/src/util.ritz"],
                          [0, "<ROOT>/app/src/broken.ritz"]]}
    path = root / "corpus.json"
    path.write_text(json.dumps(corpus))
    text = path.read_text().replace("<ROOT>", str(root))
    return closure_reference.resolved_queries(json.loads(text))


def parsed(log: Path, root: Path) -> list[str]:
    """The modules ritz0 parsed, as paths under `root`, in log order."""
    if not log.exists():
        return []
    return [str(Path(p).resolve().relative_to(root.resolve()))
            for p in log.read_text().split()]


def check(failures: list[str], ok: bool, what: str) -> None:
    print(("ok: " if ok else "FAIL: ") + what)
    if not ok:
        failures.append(what)


def imports_without_process_cpu_count() -> str:
    """What importing closure_reference prints on a Python without
    os.process_cpu_count (3.12, CI's): empty when the import succeeds."""
    probe = ("import os, sys; os.__dict__.pop('process_cpu_count', None); "
             f"sys.path.insert(0, {str(HERE.parent / 'tools')!r}); import closure_reference")
    run = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True)
    return run.stderr.strip().splitlines()[-1] if run.returncode else ""


def check_balance(failures: list[str]) -> None:
    """--balance weighs a part by what it costs when the parts run in order
    on a cold store (closure_reference.ColdParts). Sizes are in
    PARSE_BYTES_PER_FILE units, so a module of 10 units costs what
    answering with ten closure files does; the runner has 4 CPUs."""
    unit = closure_reference.PARSE_BYTES_PER_FILE
    check(failures, closure_reference.RUNNER_CPUS == 4, "the costs below are for 4 CPUs")

    # Y, in part 0, parses s: its answer (1 file + 1) then the parse, one
    # after the other. X, in part 1, finds s parsed.
    sizes = {"s": 10 * unit, "x": 0}
    loads = closure_reference.cold_loads([["s", "x"], ["s"]], sizes, [1, 0], 2)
    check(failures, loads == [12, 3], f"a module is parsed by the first part reaching it: {loads}")
    sizes["y"] = 0
    loads = closure_reference.cold_loads([["s"], ["s", "x"], ["y"]], sizes, [0, 1, 0], 2)
    check(failures, loads == [12, 3], f"whatever order the queries are listed in: {loads}")

    # Eight one-file queries, each module 1 unit: 8 * (2 + 1) of work on
    # 4 CPUs outlasts any one answer and parse (3).
    closures = [[f"m{i}"] for i in range(8)]
    sizes = {f"m{i}": unit for i in range(8)}
    loads = closure_reference.cold_loads(closures, sizes, [0] * 8, 1)
    check(failures, loads == [6], f"a part's work is spread over the runner's CPUs: {loads}")

    # One query reaches a big module, three a small one each. The big
    # one's part costs its parse whatever else it holds; the rest share the
    # other part, which stays cheaper.
    closures = [["big"], ["b"], ["c"], ["d"]]
    sizes = {"big": 10 * unit, "b": unit, "c": unit, "d": unit}
    part_of = closure_reference.assign_parts(closures, sizes, 2)
    loads = closure_reference.cold_loads(closures, sizes, part_of, 2)
    check(failures, part_of == [1, 0, 0, 0] and loads == [3, 12],
          f"a big module's part holds nothing else: {part_of} {loads}")

    # P answers 19 files and parses nothing. T, then S, reach s: in P's
    # part each would answer after P's 20 and parse s (30); in the other,
    # S finds s parsed by T.
    closures = [[f"p{i}" for i in range(19)], ["s"], ["s", "t"]]
    sizes = {f"p{i}": 0 for i in range(19)} | {"s": 10 * unit, "t": 0}
    part_of = closure_reference.assign_parts(closures, sizes, 2)
    loads = closure_reference.cold_loads(closures, sizes, part_of, 2)
    check(failures, part_of == [1, 0, 0] and loads == [13, 20],
          f"queries sharing a module share its parse: {part_of} {loads}")

    # C (s and u among nine files) costs 20 wherever it goes: part 1. B
    # and A, in part 0, take s's parse, then u's, over from it, leaving it
    # 10. Were part 1 still charged for them, A would go there (13).
    closures = [["u"], ["s"], ["s", "u", "v", "w", "x", "y", "z", "q", "r"]]
    sizes = {f: 0 for f in "svwxyzqr"} | {"s": 10 * unit, "u": 3 * unit}
    part_of = closure_reference.assign_parts(closures, sizes, 2)
    loads = closure_reference.cold_loads(closures, sizes, part_of, 2)
    check(failures, part_of == [0, 0, 1] and loads == [12, 10],
          f"an earlier part takes a module's parse over: {part_of} {loads}")


def main() -> int:
    failures: list[str] = []
    error = imports_without_process_cpu_count()
    check(failures, error == "", f"closure_reference imports on Python 3.12: {error}")
    check_balance(failures)
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch) / "tree"
        root.mkdir()
        queries = make_corpus(root)
        log = Path(scratch) / "parsed.log"
        os.environ["RITZ_CACHE_DIR"] = str(Path(scratch) / "store")
        os.environ["RITZ0_PARSE_LOG"] = str(log)
        os.environ.pop("RITZ0_NO_INTERFACES", None)

        answered = Future()
        answered.set_result({})
        with ProcessPoolExecutor(2) as pool:
            closure_reference.warm(pool, queries, [answered])
        check(failures, parsed(log, root) == [],
              f"warm for queries already answered parses nothing: {parsed(log, root)}")

        unanswered = Future()  # never done: the walk runs to its end
        with ProcessPoolExecutor(2) as pool:
            closure_reference.warm(pool, queries, [unanswered])
        warmed = parsed(log, root)
        check(failures, sorted(set(MAIN_CLOSURE) | {"app/src/broken.ritz"}) == sorted(warmed),
              f"warm parses every module the closures reach, each once: {warmed}")

        log.unlink(missing_ok=True)
        answers = [closure_reference.answer(q) for q in queries]
        check(failures, parsed(log, root) == [],
              f"answering after warm parses nothing: {parsed(log, root)}")

        files = [str(Path(f).resolve().relative_to(root.resolve())) for f in answers[0]["files"]]
        check(failures, sorted(files) == sorted(MAIN_CLOSURE), f"main's closure: {files}")
        check(failures, answers[2] == {"error": "Cannot find module: nowhere.at_all"},
              f"a module that is nowhere is still ritz0's error: {answers[2]}")

        # The answers are ritz0's with or without warming: a second, cold
        # store, answered directly.
        os.environ["RITZ_CACHE_DIR"] = str(Path(scratch) / "cold")
        direct = [closure_reference.answer(q) for q in queries]
        check(failures, answers == direct, "warming changes no answer")
        os.environ["RITZ_CACHE_DIR"] = str(Path(scratch) / "cold2")
        with ProcessPoolExecutor(2) as pool:
            together = closure_reference.answer_all(pool, 2, queries)
        check(failures, together == direct, "answer_all gives ritz0's answers, in order")
    if failures:
        print(f"{len(failures)} closure_reference check(s) failed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
