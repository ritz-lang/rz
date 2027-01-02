"""What tools/ tests take from the host's artifact store instead of redoing it.

host_store.read_through: conftest's ritzunit closure is built into a private
store, from the host store's objects where it holds them.
parse_corpus.py: a file the current parser has parsed clean is not parsed again.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
RITZ = TOOLS.parent
for d in (str(RITZ), str(TOOLS)):
    if d not in sys.path:
        sys.path.insert(0, d)

cas = importlib.import_module("cas")
host_store = importlib.import_module("host_store")

KEY = "ab" + "0" * 62


@pytest.mark.unit
def test_a_build_is_kept_by_the_host_store_and_read_from_it(tmp_path, monkeypatch):
    monkeypatch.setattr(cas, "STATS", cas.Stats())
    host = cas.ArtifactStore(tmp_path / "host")
    host_store.read_through(monkeypatch, cas, host)
    builds = []

    def fetch(name: str) -> tuple[bool, bytes]:
        dest = tmp_path / f"{name}.o"

        def build() -> dict[str, Path]:
            builds.append(name)
            dest.write_bytes(b"object")
            return {"o": dest}

        built = cas.ArtifactStore(tmp_path / name).fetch(KEY, "o", build, dest, meta={"m": 1})
        return built, dest.read_bytes()

    assert fetch("first") == (True, b"object")
    assert fetch("second") == (False, b"object")
    assert builds == ["first"]
    # The second store holds the entry itself: tests copy and edit it.
    second = cas.ArtifactStore(tmp_path / "second")
    assert second.path(KEY, "o").read_bytes() == b"object"
    assert json.loads(second.meta_path(KEY).read_text()) == {"m": 1}
    # An entry gc takes from the host is built again.
    host.path(KEY, "o").unlink()
    assert fetch("third") == (True, b"object")


@pytest.mark.unit
def test_a_failed_build_reaches_no_store(tmp_path, monkeypatch):
    monkeypatch.setattr(cas, "STATS", cas.Stats())
    host = cas.ArtifactStore(tmp_path / "host")
    host_store.read_through(monkeypatch, cas, host)

    def build() -> dict[str, Path]:
        raise cas.BuildFailed("no")

    with pytest.raises(cas.BuildFailed):
        cas.ArtifactStore(tmp_path / "private").fetch(KEY, "o", build, tmp_path / "x.o")
    assert not host.path(KEY, "o").exists()


@pytest.mark.integration
def test_a_file_is_parsed_again_only_if_it_or_the_parser_changed(tmp_path):
    ritz0 = tmp_path / "ritz0"
    ritz0.mkdir()
    parser = ritz0 / "parser.py"
    parser.write_text("def parse(text, path):\n    if 'bad' in text:\n"
                      "        raise ValueError('no parse')\n")
    good, other = tmp_path / "good.ritz", tmp_path / "other.ritz"
    good.write_text("good")
    other.write_text("other")
    record = tmp_path / "store" / "parsed" / "shard0"

    def run() -> dict:
        proc = subprocess.run(
            [sys.executable, str(TOOLS / "parse_corpus.py"), str(ritz0), str(record)],
            input=f"{good}\n{other}", capture_output=True, text=True, check=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        return json.loads(proc.stdout)

    assert run() == {"bad": [], "parsed": 2}
    assert run() == {"bad": [], "parsed": 0}
    # A file that doesn't parse says so every time.
    other.write_text("bad")
    for _ in range(2):
        assert run() == {"bad": [[str(other), "ValueError: no parse"]], "parsed": 1}
    # Back to text that parsed before the last run: that run dropped it.
    other.write_text("other")
    assert run() == {"bad": [], "parsed": 1}
    # A module the parser loads only once it parses is one of its sources.
    (ritz0 / "late.py").write_text("x = 1\n")
    parser.write_text("def parse(text, path):\n    import late\n")
    assert [run()["parsed"] for _ in range(2)] == [2, 0]
    (ritz0 / "late.py").write_text("x = 2\n")
    assert run()["parsed"] == 2
    # Another parser has parsed nothing, and its verdict is its own.
    parser.write_text("def parse(text, path):\n    if 'good' in text:\n"
                      "        raise ValueError('refused')\n")
    assert run() == {"bad": [[str(good), "ValueError: refused"]], "parsed": 2}
