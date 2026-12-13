"""closure_reference.py answers a corpus from a cold interface store.

A part of test_import_resolver.ritz runs closure_reference.py on a fresh
machine (a CI runner) with nothing in ritz0's interface store, alongside
the other test files, one per CPU. --balance sizes the parts for that: a
part costs its answers and the parses it pays, one after another, and
parse_in has earlier parts parse ahead the modules of a later part's large
closures (ritz1's main, ~140 large files).

    python3 test/test_closure_reference.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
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


def by_files(closures: list[list[str]]) -> list[float]:
    """An answer cost per closure: its file count plus one."""
    return [len(files) + 1 for files in closures]


def check_balance(failures: list[str]) -> None:
    """--balance weighs a part by what it costs, in seconds, when the parts
    run in order on a cold store (closure_reference.ColdParts). Here a
    query's answer costs its closure's file count plus one second, and a
    module of 10 units takes 10 s to parse. A part's work is one CPU's: the
    runner runs one test file per CPU."""
    unit = closure_reference.PARSE_BYTES_PER_SECOND

    # Y, in part 0, parses s: its answer (1 file + 1) then the parse, one
    # after the other. X, in part 1, finds s parsed.
    sizes = {"s": 10 * unit, "x": 0}
    closures = [["s", "x"], ["s"]]
    loads = closure_reference.cold_loads(closures, by_files(closures), sizes, [1, 0], 2)
    check(failures, loads == [12, 3], f"a module is parsed by the first part reaching it: {loads}")
    sizes["y"] = 0
    closures = [["s"], ["s", "x"], ["y"]]
    loads = closure_reference.cold_loads(closures, by_files(closures), sizes, [0, 1, 0], 2)
    check(failures, loads == [14, 3], f"whatever order the queries are listed in: {loads}")

    # Eight one-file queries, each module 1 unit: 8 * (2 + 1), all of it.
    closures = [[f"m{i}"] for i in range(8)]
    sizes = {f"m{i}": unit for i in range(8)}
    loads = closure_reference.cold_loads(closures, by_files(closures), sizes, [0] * 8, 1)
    check(failures, loads == [24], f"a part's work is one CPU's: {loads}")

    # A one-file query whose answer takes 8 s and two three-file ones of
    # 4 s each: by its answer, not its files, the first fills a part alone.
    closures = [["a"], ["b", "c", "d"], ["e", "f", "g"]]
    sizes = {f: 0 for f in "abcdefg"}
    part_of = closure_reference.assign_parts(closures, [8, 4, 4], sizes, 2)
    loads = closure_reference.cold_loads(closures, [8, 4, 4], sizes, part_of, 2)
    check(failures, part_of == [1, 0, 0] and loads == [8, 8],
          f"a query weighs what its answer takes: {part_of} {loads}")

    # One query reaches a big module, three a small one each. The big
    # one's part costs its parse whatever else it holds; the rest share the
    # other part, which stays cheaper.
    closures = [["big"], ["b"], ["c"], ["d"]]
    sizes = {"big": 10 * unit, "b": unit, "c": unit, "d": unit}
    part_of = closure_reference.assign_parts(closures, by_files(closures), sizes, 2)
    loads = closure_reference.cold_loads(closures, by_files(closures), sizes, part_of, 2)
    check(failures, part_of == [1, 0, 0, 0] and loads == [9, 12],
          f"a big module's part holds nothing else: {part_of} {loads}")

    # P answers 19 files and parses nothing. T, then S, reach s: in P's
    # part each would answer after P's 20 and parse s (30); in the other,
    # S finds s parsed by T.
    closures = [[f"p{i}" for i in range(19)], ["s"], ["s", "t"]]
    sizes = {f"p{i}": 0 for i in range(19)} | {"s": 10 * unit, "t": 0}
    part_of = closure_reference.assign_parts(closures, by_files(closures), sizes, 2)
    loads = closure_reference.cold_loads(closures, by_files(closures), sizes, part_of, 2)
    check(failures, part_of == [1, 0, 0] and loads == [15, 20],
          f"queries sharing a module share its parse: {part_of} {loads}")

    # C (s and u among nine files) costs 23 wherever it goes: part 1. B,
    # in part 0, takes s's parse over from it (12), leaving it 13; A then
    # joins C, which parses u already (15). Were part 1 still charged for
    # s, B would cost 25 there and A would go to part 0 (17).
    closures = [["u"], ["s"], ["s", "u", "v", "w", "x", "y", "z", "q", "r"]]
    sizes = {f: 0 for f in "svwxyzqr"} | {"s": 10 * unit, "u": 3 * unit}
    part_of = closure_reference.assign_parts(closures, by_files(closures), sizes, 2)
    loads = closure_reference.cold_loads(closures, by_files(closures), sizes, part_of, 2)
    check(failures, part_of == [1, 0, 1] and loads == [12, 15],
          f"an earlier part takes a module's parse over: {part_of} {loads}")


def check_parses(failures: list[str]) -> None:
    """assign_parses moves a module's parse from the costliest part to an
    earlier one (parse_in) while that leaves the costliest part cheaper:
    one query of three big modules need not parse all three itself."""
    unit = closure_reference.PARSE_BYTES_PER_SECOND

    # Parts 0 and 1 answer one free file each (2); part 2 answers three
    # files (4) and parses r1, r2, r3 (4 each): 16. r1 goes to part 0
    # (6, 2, 12), r2 to part 1 (6, 6, 8); r3 anywhere would cost 10.
    closures = [["a"], ["b"], ["r1", "r2", "r3"]]
    sizes = {"a": 0, "b": 0, "r1": 4 * unit, "r2": 4 * unit, "r3": 4 * unit}
    part_of = [0, 1, 2]
    parse_in = closure_reference.assign_parses(closures, by_files(closures), sizes, part_of, 3)
    loads = closure_reference.cold_loads(closures, by_files(closures), sizes, part_of, 3, parse_in)
    check(failures, parse_in == {"r1": 0, "r2": 1} and loads == [6, 6, 8],
          f"a costly part's parses move to earlier parts: {parse_in} {loads}")

    # Part 0 is the costly one (11), but a parse never moves after the
    # first part reaching its module: the parts run in order.
    closures = [["r1", "r2"], ["b"]]
    parse_in = closure_reference.assign_parses(closures, by_files(closures), sizes, [0, 1], 2)
    loads = closure_reference.cold_loads(closures, by_files(closures), sizes, [0, 1], 2, parse_in)
    check(failures, parse_in == {} and loads == [11, 2],
          f"never to a later part: {parse_in} {loads}")


def run_part(root: Path, corpus: Path, part: int, parts: int) -> subprocess.CompletedProcess:
    """closure_reference.py answering `part` of `parts` of `corpus`."""
    tool = HERE.parent / "tools" / "closure_reference.py"
    argv = [sys.executable, str(tool), str(corpus), str(root), str(part), str(parts)]
    return subprocess.run(argv, capture_output=True, text=True)


def check_prefetch(failures: list[str], root: Path, scratch: Path) -> None:
    """A part also parses the modules the corpus's parse_in gives it, so the
    later part reaching them finds them in the store; --balance writes
    parse_in with the corpus's `<ROOT>`, so the corpus stays portable."""
    corpus = json.loads((root / "corpus.json").read_text())
    corpus["part_of"] = "[1, 1, 0]"
    corpus["parse_in"] = {"<ROOT>/geo/src/vec.ritz": 0}
    path = scratch / "prefetch.json"
    path.write_text(json.dumps(corpus))
    log = scratch / "prefetch.log"
    os.environ["RITZ_CACHE_DIR"] = str(scratch / "prefetch-store")
    os.environ["RITZ0_PARSE_LOG"] = str(log)
    run = run_part(root, path, 0, 2)
    first = sorted(set(parsed(log, root)))
    check(failures, run.returncode == 0 and first == ["app/src/broken.ritz", "geo/src/vec.ritz"],
          f"part 0 parses broken.ritz and, ahead of part 1, vec.ritz: {first} {run.stderr}")
    log.unlink(missing_ok=True)
    run = run_part(root, path, 1, 2)
    second = parsed(log, root)
    check(failures, run.returncode == 0 and "geo/src/vec.ritz" not in second
          and "geo/src/point.ritz" in second,
          f"part 1 finds vec.ritz parsed: {second} {run.stderr}")

    del corpus["parse_in"]
    path.write_text(json.dumps(corpus))
    closure_reference.balance(path, str(root), 2)
    balanced = json.loads(path.read_text())
    keys = list(balanced.get("parse_in", {"missing": 0}))
    check(failures, all(k.startswith("<ROOT>/") for k in keys) and "part_of" in balanced,
          f"--balance writes part_of and a portable parse_in: {keys}")


def main() -> int:
    failures: list[str] = []
    error = imports_without_process_cpu_count()
    check(failures, error == "", f"closure_reference imports on Python 3.12: {error}")
    check_balance(failures)
    check_parses(failures)
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch) / "tree"
        root.mkdir()
        queries = make_corpus(root)
        log = Path(scratch) / "parsed.log"
        os.environ["RITZ_CACHE_DIR"] = str(Path(scratch) / "store")
        os.environ["RITZ0_PARSE_LOG"] = str(log)
        os.environ.pop("RITZ0_NO_INTERFACES", None)

        for module in MAIN_CLOSURE:
            closure_reference.parse_ahead(str(root / module))
        closure_reference.parse_ahead(str(root / "app/src/missing.ritz"))
        ahead = parsed(log, root)
        check(failures, sorted(ahead) == sorted(MAIN_CLOSURE),
              f"parse_ahead parses each module it is given, skipping one that is not there: {ahead}")

        log.unlink(missing_ok=True)
        answers = [closure_reference.answer(q) for q in queries]
        check(failures, parsed(log, root) == ["app/src/broken.ritz"],
              f"answering after parse_ahead parses only what it did not reach: {parsed(log, root)}")

        files = [str(Path(f).resolve().relative_to(root.resolve())) for f in answers[0]["files"]]
        check(failures, sorted(files) == sorted(MAIN_CLOSURE), f"main's closure: {files}")
        check(failures, answers[2] == {"error": "Cannot find module: nowhere.at_all"},
              f"a module that is nowhere is still ritz0's error: {answers[2]}")

        # The answers are ritz0's whether parsed ahead or not: a second,
        # cold store, answered directly.
        os.environ["RITZ_CACHE_DIR"] = str(Path(scratch) / "cold")
        direct = [closure_reference.answer(q) for q in queries]
        check(failures, answers == direct, "parsing ahead changes no answer")
        os.environ["RITZ_CACHE_DIR"] = str(Path(scratch) / "cold2")
        with ProcessPoolExecutor(2) as pool:
            together = closure_reference.answer_all(pool, queries)
        check(failures, together == direct, "answer_all gives ritz0's answers, in order")

        check_prefetch(failures, root, Path(scratch))
    if failures:
        print(f"{len(failures)} closure_reference check(s) failed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
