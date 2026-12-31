#!/usr/bin/env python3
"""Stage the Indium image's `src` layer: the monorepo at /src/rz.

The layer holds every file git tracks, with its work-tree bytes, at its
repository path under `/src/rz` (docs/DISTRIBUTION.md section 6). So `.git`,
`build/`, caches and anything untracked are out by construction, and the
relative paths inside manifests resolve on the guest as they do here.

    /src/rz/<path>              every tracked file not in src.exclude
    /src/rz/rz.toml             the real workspace file: `rz list` on the
                                guest shows every project
    /src/rz/MANIFEST.sha256     `sha256sum` lines over the shipped files,
                                what the guest's src_check verifies
    /src/rz/SOURCE_COMMIT       the commit staged, whether the work tree
                                differed from it, its first-parent count
                                and its toolchain source key: what `rz
                                package` records of a guest build
                                (docs/PACKAGES.md section 2.2)
    /share/ritzlib/<path>       hard links to /src/rz/projects/ritz/ritzlib:
                                another name for the same bytes, not a copy

The guest has no symlinks. A tracked symlink to a shipped file becomes a hard
link to it; one to a directory or to nothing ships nothing, since its target
(if any) is already in the tree at its own path.

Exclusions live in one file, `projects/indium/src.exclude`: one pattern per
line, `#` comments. `dir/` drops a directory and everything below it; any
other pattern is an fnmatch glob tested against the path and each of its
parent directories. An exclusion may never remove a directory rz.toml names:
`rz list` runs on the staged tree and must print what it prints for the
tracked tree, and rz itself refuses a member pattern or a
`[workspace.exclude]` entry that matches nothing.

The layer is a tar segment (USTAR, owner 0, mtime 0, so the same content
packs to the same bytes) that `mkinitramfs.py --layer` appends to the image.
Its key is a digest of the shipped paths and their contents. While `OUT/src.key` matches it, `stage` reuses `OUT/src.tar` and does
no work beyond hashing. SOURCE_COMMIT is not part of the key: a reused layer
names the commit that first packed those same bytes.

    src_layer.py stage --root REPO --out DIR [--exclude FILE]

writes DIR/src.tar and DIR/src.key. It stages the tree in DIR/rz to check and
pack it, then removes it: a second copy of the monorepo's sources under
`projects/` would be found by every tool that walks the tree for `.ritz`.
Exit: 0 staged or reused; 3 the tree cannot be staged (an exclusion drops a
package, a directory holds more entries than the guest's filesystem, git
fails).
"""

from __future__ import annotations

import argparse
import fnmatch
import functools
import hashlib
import importlib.util
import os
import posixpath
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path

INDIUM = Path(__file__).resolve().parent.parent
REPO = INDIUM.parent.parent
DEFAULT_EXCLUDE = INDIUM / "src.exclude"
# rz: `list` reads ./rz.toml and ./projects from its cwd. The
# ./rz wrapper builds it when it is missing or stale, but always runs it from
# the workspace root, so the staged tree runs the binary itself.
RZ_WRAPPER = REPO / "rz"
RZ = REPO / "projects" / "rz" / "build" / "debug" / "rz"
# RZ_IMPL=rz0, the wrapper's own override, lists with rz0, the bootstrap
# rz's parity harness holds rz to: RZ_ROOT names the tree, and no rz is built
# (a cold one is a package build, which no tools/ test may run).
RZ0 = REPO / "rz0"
BUILDER_SRC_KEY = REPO / "projects" / "ritz" / "tools" / "builder_src_key.py"

MANIFEST = "MANIFEST.sha256"
SOURCE_COMMIT = "SOURCE_COMMIT"
WORKSPACE = "rz.toml"
IMAGE_ROOT = "./src/rz"
RITZLIB = "projects/ritz/ritzlib"
RITZLIB_VIEW = "./share/ritzlib"
EXIT_SETUP = 3

# Bumped whenever the layer's layout changes for the same input, so a stale
# key cannot reuse a tar packed the old way.
LAYOUT_VERSION = "src-layer 1"

# The longest name a USTAR hard link can carry; a longer link ships a copy.
USTAR_LINKNAME_MAX = 100

GIT_MODE_SYMLINK = "120000"
GIT_MODE_GITLINK = "160000"
GIT_MODE_EXECUTABLE = "100755"
# The most entries a directory holds on the guest: goliath's MAX_DIR_ENTRIES
# (projects/goliath/src/namespace.ritz). The kernel's loader drops whatever
# a directory can't hold, so a tree past it is refused here instead.
DIR_ENTRIES_MAX = 65536


class StageError(Exception):
    """The tree cannot be staged as asked."""


@dataclass(frozen=True)
class Tracked:
    """One shipped path. `target` is set for a link: the shipped file whose
    bytes it names."""
    rel: str
    executable: bool = False
    target: str | None = None


@dataclass(frozen=True)
class Layer:
    """A staged layer: its tar, its key, and whether `stage` reused it."""
    tar: Path
    key: str
    reused: bool
    files: int
    size: int


def read_exclude(path: Path) -> list[str]:
    """The patterns in an exclude file: one per line, blank lines and `#`
    comments skipped. A missing file excludes nothing."""
    try:
        text = path.read_text()
    except FileNotFoundError:
        return []
    return [line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")]


def excluded(rel: str, patterns: list[str]) -> bool:
    """Whether a pattern drops `rel`, by the path itself or one of its
    parent directories."""
    parts = rel.split("/")
    for pattern in patterns:
        directory_only = pattern.endswith("/")
        glob = pattern.rstrip("/")
        last = len(parts) - 1 if directory_only else len(parts)
        for i in range(1, last + 1):
            if fnmatch.fnmatchcase("/".join(parts[:i]), glob):
                return True
    return False


def _git(root: Path, *args: str) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                           text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        raise StageError(f"git {' '.join(args)} failed: {detail.strip()}") from exc
    return r.stdout


def _index(root: Path) -> dict[str, str]:
    """Every tracked path and its git mode."""
    modes: dict[str, str] = {}
    for record in _git(root, "ls-files", "-z", "-s").split("\0"):
        if not record:
            continue
        meta, _, rel = record.partition("\t")
        modes[rel] = meta.split(" ", 1)[0]
    return modes


def tracked(root: Path, patterns: list[str]) -> list[Tracked]:
    """The tracked files that ship, sorted by path: present in the work tree
    and not excluded. Raises StageError if an exclusion drops rz.toml."""
    modes = _index(root)
    if WORKSPACE not in modes or excluded(WORKSPACE, patterns):
        raise StageError(f"{WORKSPACE} must ship: the guest's rz reads it")
    files: dict[str, Tracked] = {}
    links: list[str] = []
    for rel, mode in sorted(modes.items()):
        if mode == GIT_MODE_GITLINK or excluded(rel, patterns):
            continue
        path = root / rel
        if mode == GIT_MODE_SYMLINK:
            links.append(rel)
        elif path.is_file() and not path.is_symlink():
            files[rel] = Tracked(rel, executable=mode == GIT_MODE_EXECUTABLE)
    shipped = dict(files)
    for rel in links:
        target = _link_target(root, rel)
        if target in files:
            shipped[rel] = Tracked(rel, target=target)
    return [shipped[rel] for rel in sorted(shipped)]


def check_directories(files: list[Tracked]) -> None:
    """Raise StageError naming each directory of the layer with more entries
    than the guest's filesystem holds (DIR_ENTRIES_MAX)."""
    children: dict[str, set[str]] = {"": {MANIFEST, SOURCE_COMMIT}}
    for f in files:
        parts = f.rel.split("/")
        for depth in range(len(parts)):
            children.setdefault("/".join(parts[:depth]), set()).add(parts[depth])
    over = [f"{d or '.'}: {len(names)} entries"
            for d, names in sorted(children.items()) if len(names) > DIR_ENTRIES_MAX]
    if over:
        raise StageError(f"a directory holds more than the guest's {DIR_ENTRIES_MAX} "
                         f"entries: {', '.join(over)}")


def _link_target(root: Path, rel: str) -> str | None:
    """The repository path a tracked symlink names, or None when it leaves
    the repository or cannot be read."""
    try:
        dest = os.readlink(root / rel)
    except OSError:
        return None
    if posixpath.isabs(dest):
        return None
    target = posixpath.normpath(posixpath.join(posixpath.dirname(rel), dest))
    if target.startswith("../") or target == "..":
        return None
    return target


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _digests(root: Path, files: list[Tracked]) -> dict[str, str]:
    """Each shipped path's sha256; a link has its target's."""
    out = {f.rel: _sha256(root / f.rel) for f in files if f.target is None}
    for f in files:
        if f.target is not None:
            out[f.rel] = out[f.target]
    return out


def layer_key(files: list[Tracked], digests: dict[str, str]) -> str:
    """The layer's content key: its layout and every shipped path with its
    kind and digest. An exclusion counts through the paths it removes."""
    h = hashlib.sha256()
    h.update(f"{LAYOUT_VERSION}\n".encode())
    for f in files:
        kind = f"link {f.target}" if f.target else ("exec" if f.executable else "file")
        h.update(f"{kind} {digests[f.rel]} {f.rel}\n".encode())
    return h.hexdigest()


@functools.cache
def _builder_src_key():
    spec = importlib.util.spec_from_file_location("builder_src_key", BUILDER_SRC_KEY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _source_commit(root: Path) -> str:
    head = _git(root, "rev-parse", "HEAD").strip()
    dirty = _git(root, "status", "--porcelain", "--untracked-files=no").strip()
    count = _git(root, "rev-list", "--count", "--first-parent", head).strip()
    toolchain = _builder_src_key().toolchain_key(root, head)
    return (f"commit {head}\ndirty {'yes' if dirty else 'no'}\n"
            f"count {count}\ntoolchain {toolchain}\n")


@functools.cache
def _ensure_rz() -> None:
    """Bring rz up to date through the ./rz wrapper, once."""
    res = subprocess.run([str(RZ_WRAPPER), "list"], cwd=REPO,
                         capture_output=True, text=True, timeout=1800)
    if res.returncode != 0 or not RZ.is_file():
        raise StageError(f"cannot build rz:\n{res.stdout}{res.stderr}")


def _rz_list(tree: Path) -> subprocess.CompletedProcess:
    if os.environ.get("RZ_IMPL") == "rz0":
        return subprocess.run([str(RZ0), "list"], cwd=tree,
                              env={**os.environ, "RZ_ROOT": str(tree)},
                              capture_output=True, text=True, timeout=120)
    _ensure_rz()
    return subprocess.run([str(RZ), "list"], cwd=tree,
                          capture_output=True, text=True, timeout=120)


def _manifests_only(root: Path, dest: Path) -> None:
    """Copy every tracked rz.toml and ritz.toml: all `rz list` reads, so the
    reference listing ignores untracked packages in the work tree."""
    for rel, mode in _index(root).items():
        if mode == GIT_MODE_SYMLINK or posixpath.basename(rel) not in (WORKSPACE, "ritz.toml"):
            continue
        src = root / rel
        if src.is_file():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest / rel)


def check_workspace(root: Path, tree: Path) -> None:
    """Raise StageError unless `rz list` on the staged `tree` succeeds and
    names exactly the projects it names for the tracked tree at `root`."""
    with tempfile.TemporaryDirectory(prefix="src-layer-ref-") as ref_dir:
        ref = Path(ref_dir)
        _manifests_only(root, ref)
        want = _rz_list(ref)
    if want.returncode != 0:
        raise StageError(f"rz list fails on the tracked tree itself:\n{want.stdout}{want.stderr}")
    got = _rz_list(tree)
    if got.returncode != 0:
        raise StageError("an exclusion breaks the workspace: rz list on the staged "
                         f"tree fails:\n{got.stdout}{got.stderr}")
    if got.stdout != want.stdout:
        lost = sorted(set(want.stdout.splitlines()) - set(got.stdout.splitlines()))
        raise StageError("an exclusion removes a package rz.toml names: rz list on the "
                         "staged tree lacks:\n" + "\n".join(lost))


def _copy_tree(root: Path, dest: Path, files: list[Tracked]) -> int:
    """Copy the shipped files into `dest` (a link as a copy of its target's
    bytes, as the guest reads it); their total size."""
    total = 0
    for f in files:
        target = dest / f.rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / (f.target or f.rel), target)
        if f.executable:
            target.chmod(0o755)
        total += target.stat().st_size
    return total


def _write_manifest(dest: Path, files: list[Tracked], digests: dict[str, str]) -> None:
    lines = [f"{digests[f.rel]}  {f.rel}" for f in files]
    (dest / MANIFEST).write_text("\n".join(lines) + "\n")


def _info(name: str, kind: bytes, mode: int, size: int = 0, linkname: str = "") -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.mode = mode
    info.size = size
    info.linkname = linkname
    info.mtime = 0
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info


class _Packer:
    """Writes the layer's entries, each directory before what it holds."""

    def __init__(self, tar: tarfile.TarFile):
        self.tar = tar
        self.dirs: set[str] = set()

    def directory(self, name: str) -> None:
        parent = name.rsplit("/", 1)[0]
        if parent != "." and parent not in self.dirs:
            self.directory(parent)
        if name not in self.dirs:
            self.tar.addfile(_info(name, tarfile.DIRTYPE, 0o755))
            self.dirs.add(name)

    def file(self, name: str, path: Path, executable: bool) -> None:
        self.directory(name.rsplit("/", 1)[0])
        with open(path, "rb") as f:
            self.tar.addfile(_info(name, tarfile.REGTYPE, 0o755 if executable else 0o644,
                                   path.stat().st_size), f)

    def link(self, name: str, target: str, path: Path) -> None:
        """`name` as another name for the earlier entry `target`; a copy of
        `path` when the target's name is too long for a USTAR link."""
        if len(target) > USTAR_LINKNAME_MAX:
            self.file(name, path, False)
            return
        self.directory(name.rsplit("/", 1)[0])
        self.tar.addfile(_info(name, tarfile.LNKTYPE, 0o644, linkname=target))


def _write_tar(out: Path, tree: Path, files: list[Tracked]) -> None:
    def image(rel: str) -> str:
        return f"{IMAGE_ROOT}/{rel}"

    with tarfile.open(out, "w", format=tarfile.USTAR_FORMAT) as tar:
        pack = _Packer(tar)
        pack.directory(IMAGE_ROOT)
        for f in files:
            if f.target is None:
                pack.file(image(f.rel), tree / f.rel, f.executable)
        for meta in (MANIFEST, SOURCE_COMMIT):
            pack.file(image(meta), tree / meta, False)
        for f in files:
            if f.target is not None:
                pack.link(image(f.rel), image(f.target), tree / f.rel)
        pack.directory(RITZLIB_VIEW)
        for f in files:
            if f.rel.startswith(RITZLIB + "/"):
                view = f"{RITZLIB_VIEW}/{f.rel[len(RITZLIB) + 1:]}"
                pack.link(view, image(f.target or f.rel), tree / f.rel)


def stage(root: Path, out: Path, exclude: Path = DEFAULT_EXCLUDE) -> Layer:
    """Stage `root`'s tracked tree as OUT/rz and pack OUT/src.tar, or reuse
    them while OUT/src.key matches. Raises StageError."""
    patterns = read_exclude(exclude)
    files = tracked(root, patterns)
    check_directories(files)
    digests = _digests(root, files)
    key = layer_key(files, digests)
    tar_path = out / "src.tar"
    key_path = out / "src.key"
    tree = out / "rz"
    size = sum((root / (f.target or f.rel)).stat().st_size for f in files)
    if (key_path.is_file() and key_path.read_text().strip() == key
            and tar_path.is_file()):
        return Layer(tar_path, key, True, len(files), size)

    key_path.unlink(missing_ok=True)
    if tree.exists():
        shutil.rmtree(tree)
    tree.mkdir(parents=True)
    _copy_tree(root, tree, files)
    _write_manifest(tree, files, digests)
    (tree / SOURCE_COMMIT).write_text(_source_commit(root))
    check_workspace(root, tree)
    work = out / "src.tar.tmp"
    _write_tar(work, tree, files)
    os.replace(work, tar_path)
    shutil.rmtree(tree)
    key_path.write_text(key + "\n")
    return Layer(tar_path, key, False, len(files), size)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("stage", help="stage the tree and pack its layer")
    p.add_argument("--root", type=Path, default=REPO, help="the workspace root")
    p.add_argument("--out", type=Path, required=True,
                   help="the directory for rz/, src.tar and src.key")
    p.add_argument("--exclude", type=Path, default=DEFAULT_EXCLUDE,
                   help="the exclude file (default: projects/indium/src.exclude)")
    args = parser.parse_args(argv)

    try:
        layer = stage(args.root.resolve(), args.out.resolve(), args.exclude)
    except StageError as exc:
        print(f"src_layer: {exc}", file=sys.stderr)
        return EXIT_SETUP
    state = "reused" if layer.reused else "packed"
    print(f"src layer: {layer.files} files, {layer.size} bytes of source, "
          f"tar {layer.tar.stat().st_size} bytes, {state} (key {layer.key[:12]}) "
          f"-> {layer.tar}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
