"""Build a private artifact store from the host's (cas.default_root()).

A tools/ test that needs a store holding ritzunit's closure gets one of its
own, to read, copy and edit. Filling it compiled ~30 CPU-s of modules the
host's store usually holds: its keys name the sources, the compiler, the
flags and the target, so an object is the same wherever it was built.
"""

from __future__ import annotations

import shutil


def read_through(monkeypatch, cas, host) -> None:
    """Until `monkeypatch` is undone, a store that misses takes the entry from
    the ArtifactStore `host`, and what it builds is kept there as well."""
    real = cas.ArtifactStore.get_or_build

    def copy(src, dst, key: str) -> None:
        for ext in ("ll", "o"):
            if src.path(key, ext).is_file():
                cas._atomic_copy(src.path(key, ext), dst.path(key, ext))
        if src.meta_path(key).is_file():
            dst.meta_path(key).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src.meta_path(key), dst.meta_path(key))

    def get_or_build(self, key, ext, build_fn, **kwargs):
        if not self.path(key, ext).is_file():
            # get() keeps the entry from the next gc, which drops the least
            # recently used.
            if host.path(key, ext).is_file() and host.get(key, ext):
                try:
                    copy(host, self, key)
                except FileNotFoundError:
                    pass  # a gc took it meanwhile: build it
        stored, built = real(self, key, ext, build_fn, **kwargs)
        if built:
            copy(self, host, key)
        return stored, built

    monkeypatch.setattr(cas.ArtifactStore, "get_or_build", get_or_build)
