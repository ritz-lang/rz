"""A stale cached APKINDEX heals itself.

`alpine_tree.py` caches Alpine's latest-stable APKINDEX, which moves on: a
package the cached index names can be gone from the mirror. A 404 for one
fetches the index again, once, and resolves the packages anew. No test here
touches the network: a fake mirror answers.
"""

from __future__ import annotations

import importlib.util
import io
import tarfile
import urllib.error
from pathlib import Path

import pytest

from case_table import assert_rows

TOOLS = Path(__file__).resolve().parents[2] / "harland" / "tools"


def index(*packages: tuple[str, str, str]) -> bytes:
    """An APKINDEX.tar.gz of (name, version, depends) entries."""
    text = "".join(
        f"P:{name}\nV:{version}\nD:{deps}\n\n" for name, version, deps in packages
    )
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        info = tarfile.TarInfo("APKINDEX")
        info.size = len(text)
        tar.addfile(info, io.BytesIO(text.encode()))
    return out.getvalue()


def apk(path: str, data: bytes) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        info = tarfile.TarInfo(path)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


class Mirror:
    """What the fake mirror serves, by path under MIRROR; the paths asked."""

    def __init__(self, mod, files: dict[str, bytes]):
        self.mod = mod
        self.files = files
        self.asked: list[str] = []

    def urlopen(self, url, *args, **kwargs):
        path = url.removeprefix(self.mod.MIRROR)
        self.asked.append(path)
        if path not in self.files:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return io.BytesIO(self.files[path])


def load(root: Path, monkeypatch):
    """A fresh alpine_tree whose cache lives under *root*."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(root / "cache"))
    spec = importlib.util.spec_from_file_location(
        "alpine_tree_index_test", TOOLS / "alpine_tree.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stale_cache(mod) -> None:
    """The cache's indexes name hello 1.0, which needs libhello 1.0."""
    cache = Path(mod.cache_dir())
    (cache / "APKINDEX-main.tar.gz").write_bytes(STALE_MAIN)
    (cache / "APKINDEX-community.tar.gz").write_bytes(index())


def serve(mod, monkeypatch, files):
    mirror = Mirror(mod, files)
    monkeypatch.setattr(mod.urllib.request, "urlopen", mirror.urlopen)
    monkeypatch.setattr(mod, "FETCH_BACKOFF", 0)
    return mirror


NEW_MAIN = index(("hello", "1.1-r0", "libhello"), ("libhello", "1.1-r0", ""))
STALE_MAIN = index(("hello", "1.0-r0", "libhello"), ("libhello", "1.0-r0", ""))
NEW_INDEXES = {
    "main/x86_64/APKINDEX.tar.gz": NEW_MAIN,
    "community/x86_64/APKINDEX.tar.gz": index(),
}
HELLO_1_0 = {"main/x86_64/hello-1.0-r0.apk": apk("usr/bin/hello", b"hello 1.0")}
HELLO_1_1 = {"main/x86_64/hello-1.1-r0.apk": apk("usr/bin/hello", b"hello 1.1")}
LIB_1_0 = {"main/x86_64/libhello-1.0-r0.apk": apk("usr/lib/libhello.so", b"lib 1.0")}
LIB_1_1 = {"main/x86_64/libhello-1.1-r0.apk": apk("usr/lib/libhello.so", b"lib 1.1")}
TREE_1_1 = {"usr/bin/hello": b"hello 1.1", "usr/lib/libhello.so": b"lib 1.1"}


@pytest.mark.unit
def test_a_stale_index_is_refetched_once_and_a_fresh_one_never(tmp_path, monkeypatch):
    def heals(name, files, tree, fetches, cached, missing):
        root = tmp_path / name
        alpine = load(root, monkeypatch)
        stale_cache(alpine)
        mirror = serve(alpine, monkeypatch, files)
        dest = root / "tree"
        try:
            alpine.unpack_packages(str(dest), ["hello"])
            assert missing is None, f"no failure naming {missing}"
        except SystemExit as exc:
            assert missing is not None and missing in str(exc), (
                f"unexpected exit: {exc}"
            )
        for path, data in tree.items():
            assert (dest / path).read_bytes() == data, path
        asked = {path: mirror.asked.count(path) for path in NEW_INDEXES}
        assert asked == dict.fromkeys(NEW_INDEXES, fetches)
        assert (
            Path(alpine.cache_dir()) / "APKINDEX-main.tar.gz"
        ).read_bytes() == cached

    assert_rows(
        heals,
        [
            (name, (name, *row))
            for name, row in {
                "a package gone from the mirror refetches the index once": (
                    {**NEW_INDEXES, **HELLO_1_1, **LIB_1_1},
                    TREE_1_1,
                    1,
                    NEW_MAIN,
                    None,
                ),
                "nothing is unpacked from the stale index": (
                    {**NEW_INDEXES, **LIB_1_0, **HELLO_1_1, **LIB_1_1},
                    TREE_1_1,
                    1,
                    NEW_MAIN,
                    None,
                ),
                "a package still gone after the refetch fails without looping": (
                    {**NEW_INDEXES, **LIB_1_1},
                    {},
                    1,
                    NEW_MAIN,
                    "hello-1.1-r0.apk",
                ),
                "a fresh index is not fetched again": (
                    {**HELLO_1_0, **LIB_1_0},
                    {"usr/bin/hello": b"hello 1.0", "usr/lib/libhello.so": b"lib 1.0"},
                    0,
                    STALE_MAIN,
                    None,
                ),
            }.items()
        ],
    )
