"""The store never holds an edge-instrumented object (AGAST #5796).

Every store key is a plain build's: no caller asks the store for a
`--fuzz-counters` object (the fuzz runner compiles those uncached). An
object carrying the edge-counter slots under such a key is a compiler cache
serving instrumented IR for a plain request. Linked into a plain binary it
fails on undefined `__ritz_edges_*`, or links instrumentation into a green
build. So the store refuses to keep one, and evicts and rebuilds one it
already holds.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
RITZ0_DIR = PKG_DIR / "ritz0"
for d in (str(PKG_DIR), str(RITZ0_DIR)):
    if d not in sys.path:
        sys.path.insert(0, d)

cas = importlib.import_module("cas")

KEY = "ab" + "0" * 62
# IR as ritz1 emits it. The plain module is ritzunit's fuzz_coverage in
# miniature (the driver accessors as externs) plus ritz1's emitter (the slot's
# name inside a string constant): neither is instrumentation.
PLAIN = (b'@.str.0 = private constant [36 x i8] c"@__ritz_edges_cells = external global"\n'
         b"declare i64 @__ritz_edges_install(ptr)\n")
INSTRUMENTED = (b"@__ritz_edges_cells = external global ptr\n"
                b"@__ritz_edges_prev = external global ptr\n")


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv(cas.CAS_DIR_ENV, str(tmp_path / "cas"))
    monkeypatch.setattr(cas, "STATS", cas.Stats())
    return cas.ArtifactStore()


def _builder(tmp_path: Path, content: bytes):
    """A build_fn writing `content` as the "o" output, counting its calls."""
    calls = []

    def build_fn():
        calls.append(1)
        out = tmp_path / f"built-{len(calls)}.o"
        out.write_bytes(content)
        return {"o": out}
    return build_fn, calls


@pytest.mark.unit
def test_store_never_holds_an_edge_instrumented_object(store, tmp_path):
    """Refused when built, evicted and rebuilt when already stored; a plain
    object naming the driver accessors or the slot as text is kept."""
    build_fn, _ = _builder(tmp_path, INSTRUMENTED)
    with pytest.raises(cas.BuildFailed, match="__ritz_edges_cells"):
        store.get_or_build(KEY, "o", build_fn, identity="m.ritz")
    assert not store.path(KEY, "o").exists(), "an instrumented build was stored"

    poisoned = tmp_path / "poisoned.o"
    poisoned.write_bytes(INSTRUMENTED)
    store.put(KEY, "o", poisoned)
    build_fn, calls = _builder(tmp_path, PLAIN)
    built = store.fetch(KEY, "o", build_fn, tmp_path / "dest.o", identity="m.ritz")
    assert built and calls == [1], "a stored instrumented entry was served"
    assert store.path(KEY, "o").read_bytes() == PLAIN, "the plain rebuild was not kept"
