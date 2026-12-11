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


def main() -> int:
    failures: list[str] = []
    error = imports_without_process_cpu_count()
    check(failures, error == "", f"closure_reference imports on Python 3.12: {error}")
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
