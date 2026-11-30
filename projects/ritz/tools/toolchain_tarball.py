#!/usr/bin/env python3
"""The published toolchain as a content-addressed tarball (AGAST #5071).

A room gate has no Docker, so it cannot use `rz-builder` and rebuild the
compiler itself.  The image already holds the two things such a gate needs:
`/rz` (the workspace: `rz`, the Python build driver, the Ritz sources and
`ritz1_selfhosted`) and `/toolchain` (the native tools a build calls and
their `ldd` closure; `projects/builder/collect_toolchain.sh`).  This module
exports those two trees from the image as one tarball, names it by the
builder content key (`builder_src_key.py`), and records the tarball's
sha256 beside it.  A gate unpacks it **once per key** and runs `rz` against
it -- same compiler bytes as the image, no container runtime.

The artifact is two files:

    toolchain-<key>.tar.gz    the bytes: ./rz/... and ./toolchain/...
    toolchain-<key>.json      {"key": ..., "sha256": ..., "tarball": ...}

The key is the **toolchain** key (`builder_src_key.py`): what builds the
compiler, not the whole staged tree (AGAST #5072).  Two commits that leave
the compiler alone therefore name the same artifact, and a gate fetches it
instead of running a bootstrap that would reproduce the same bytes.  The
`rz/` tree it carries is the publishing commit's workspace; a consumer that
builds package code uses its own checkout's sources and takes only the
compiled bytes and native tools from the artifact (`toolchain_gate.seed`),
so a later commit with the same key is never handed stale sources as its
own.  The sha256 is the tarball's *byte* identity; a gate is given a key
(computed from the commit under test) and the descriptor that claims a
sha256 for it, and the tarball is accepted only when its bytes hash to that
sha256.  A tarball whose sha256 does not match the descriptor for its key is
refused before anything is written, so a corrupted or swapped artifact never
reaches a build.

Unpacking is idempotent by construction: `<cache>/<key>/.complete` names
the sha256 that was extracted there, and a second request for the same key
and sha256 returns the existing tree without touching the disk.  Two gates
on one host (AGAST #4927's shared-host rule) share the one extraction.

The tarball is deterministic -- entries sorted, uid/gid 0, mtime 0, gzip
mtime 0 -- so packing the same two trees twice yields the same sha256.  That
is what lets the sha256 stand for the artifact in a descriptor.

Usage:

    toolchain_tarball.py export --image rz-builder:<tag> --out DIR [--key K]
    toolchain_tarball.py export-build --image rz-builder-bootstrap:<tag> --out DIR [--key K]
    toolchain_tarball.py pack --rz DIR --toolchain DIR --key K --out DIR
    toolchain_tarball.py unpack --key K --sha256 SHA --cache DIR TARBALL
    toolchain_tarball.py unpack --descriptor FILE --cache DIR TARBALL
    toolchain_tarball.py verify --key K --sha256 SHA TARBALL
    toolchain_tarball.py resolve-key [--root DIR] [COMMIT]

`export` needs Docker (it runs where the image is: CI's builder-image job);
`unpack`, `verify` and `resolve-key` need nothing but Python, which is the
room gate's case.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

KEY_RE = re.compile(r"^[0-9a-f]{1,64}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# builder_src_key.py (and its stage_tree import) live beside this file; make
# them importable however the module is loaded (`python -m` included).
_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

# What an unpacked tarball holds; the image's own top-level names, so a
# descriptor, a tarball's listing and a cache directory read alike.
TOP_LEVEL = ("rz", "toolchain")
COMPLETE = ".complete"
LAYOUT = 1


class ToolchainError(Exception):
    """An artifact that must not be used: bad key, bad sha256, bad layout."""


@dataclass(frozen=True)
class Artifact:
    key: str
    sha256: str
    tarball: Path
    descriptor: Path


@dataclass(frozen=True)
class Unpacked:
    root: Path
    key: str
    sha256: str
    created: bool


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _check_key(key: str) -> str:
    if not KEY_RE.fullmatch(key):
        raise ToolchainError(
            f"toolchain key {key!r} is not 1-64 lowercase hex characters")
    return key


def _check_sha256(sha256: str) -> str:
    if not SHA256_RE.fullmatch(sha256):
        raise ToolchainError(f"{sha256!r} is not a sha256")
    return sha256


def tarball_name(key: str) -> str:
    return f"toolchain-{key}.tar.gz"


def descriptor_name(key: str) -> str:
    return f"toolchain-{key}.json"


# ---------------------------------------------------------------------------
# pack: two trees -> one deterministic tarball + its descriptor
# ---------------------------------------------------------------------------

def _tree_entries(base: Path, arcroot: str):
    """(path, archive name) for base and everything under it, sorted.

    os.walk with followlinks=False: a directory symlink is packed as a
    symlink, never descended into (which could loop or leave the tree)."""
    yield base, arcroot
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames.sort()
        here = Path(dirpath)
        for name in sorted(dirnames) + sorted(filenames):
            path = here / name
            rel = path.relative_to(base).as_posix()
            if path.is_symlink() and name in dirnames:
                # A symlinked directory: packed as the link, not its contents.
                yield path, f"{arcroot}/{rel}"
                dirnames.remove(name)
            else:
                yield path, f"{arcroot}/{rel}"


def _relocatable_link(base: Path, arc: str, linkname: str) -> str:
    """An absolute link whose target is packed is rewritten as a relative one.

    collect_toolchain.sh keeps symlinks as they are, and on a host where
    `clang` resolves through /usr/local/bin it is an absolute link to
    /usr/lib/llvm-21/bin/clang.  An absolute link would, after unpacking,
    name the *host's* path rather than the artifact's copy (or escape it),
    so a target that is inside the packed tree becomes relative.  A target
    outside it cannot be shipped safely: refuse it at pack time, where the
    operator can see the cause, rather than at every gate's unpack.
    """
    if not linkname.startswith("/"):
        return linkname
    target_rel = linkname.lstrip("/")
    if not (base / target_rel).exists() and not (base / target_rel).is_symlink():
        raise ToolchainError(
            f"{arc}: symlink target {linkname!r} is not inside the packed tree")
    target = posixpath.join(arc.split("/", 1)[0], target_rel)
    return posixpath.relpath(target, posixpath.dirname(arc))


def _add_trees(tar: tarfile.TarFile, rz: Path, toolchain: Path) -> None:
    for base, arcroot in ((rz, "rz"), (toolchain, "toolchain")):
        for path, arc in _tree_entries(base, arcroot):
            info = tar.gettarinfo(str(path), arcname=arc)
            # Content-addressed: no host uid, gid or mtime reaches the bytes.
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mtime = 0
            info.mode &= 0o7777
            if info.issym():
                info.linkname = _relocatable_link(base, arc, info.linkname)
            if info.isfile():
                with open(path, "rb") as f:
                    tar.addfile(info, f)
            else:
                tar.addfile(info)


def pack(rz: Path, toolchain: Path, out_dir: Path, key: str,
         fixed_point: bool | None = None) -> Artifact:
    """Write toolchain-<key>.tar.gz and .json into out_dir; return both paths."""
    _check_key(key)
    for name, path in (("rz", rz), ("toolchain", toolchain)):
        if not path.is_dir():
            raise ToolchainError(f"{name} directory does not exist: {path}")
    out_dir.mkdir(parents=True, exist_ok=True)
    tarball = out_dir / tarball_name(key)
    descriptor = out_dir / descriptor_name(key)
    fd, tmp_name = tempfile.mkstemp(dir=out_dir, prefix=f".{tarball.name}.")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with open(tmp, "wb") as raw:
            # mtime=0: gzip stores a timestamp in its header, and a tarball
            # that changed every second could not be named by a sha256.
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw,
                               compresslevel=9, mtime=0) as gz:
                with tarfile.open(fileobj=gz, mode="w",
                                  format=tarfile.GNU_FORMAT) as tar:
                    _add_trees(tar, rz, toolchain)
        os.replace(tmp, tarball)
        tarball.chmod(0o644)  # mkstemp's 0600 is not a publishable artifact
    finally:
        tmp.unlink(missing_ok=True)
    sha = file_sha256(tarball)
    write_descriptor(descriptor, key, sha, tarball.name, fixed_point=fixed_point)
    return Artifact(key=key, sha256=sha, tarball=tarball, descriptor=descriptor)


def write_descriptor(path: Path, key: str, sha256: str,
                     tarball: str | None = None,
                     fixed_point: bool | None = None) -> None:
    _check_key(key)
    _check_sha256(sha256)
    body = {"layout": LAYOUT, "key": key, "sha256": sha256,
            "tarball": tarball or tarball_name(key)}
    # The stage-2 == stage-3 result, recorded with the key (AGAST #5072):
    # a gate that fetches a published toolchain does not re-run the check.
    if fixed_point is not None:
        body["fixed_point"] = bool(fixed_point)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, path)


def read_descriptor(path: Path) -> dict:
    try:
        body = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise ToolchainError(f"{path}: not a readable descriptor: {exc}") from exc
    if not isinstance(body, dict):
        raise ToolchainError(f"{path}: a descriptor is a JSON object")
    key = body.get("key")
    sha = body.get("sha256")
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        raise ToolchainError(f"{path}: descriptor key {key!r} is not 1-64 lowercase hex")
    if not isinstance(sha, str) or not SHA256_RE.fullmatch(sha):
        raise ToolchainError(f"{path}: descriptor sha256 {sha!r} is not a sha256")
    if body.get("layout", LAYOUT) != LAYOUT:
        raise ToolchainError(
            f"{path}: descriptor layout {body.get('layout')!r}, want {LAYOUT}")
    if "tarball" in body and not isinstance(body["tarball"], str):
        raise ToolchainError(f"{path}: descriptor tarball {body['tarball']!r} is not a name")
    if "fixed_point" in body and not isinstance(body["fixed_point"], bool):
        raise ToolchainError(
            f"{path}: descriptor fixed_point {body['fixed_point']!r} is not a bool")
    return body


# ---------------------------------------------------------------------------
# verify / unpack
# ---------------------------------------------------------------------------

def verify(tarball: Path, key: str, sha256: str) -> str:
    """Return the tarball's sha256, or raise unless it is exactly `sha256`."""
    _check_key(key)
    _check_sha256(sha256)
    actual = file_sha256(tarball)
    if actual != sha256:
        raise ToolchainError(
            f"{tarball}: sha256 {actual} does not match the sha256 {sha256} "
            f"recorded for toolchain key {key}")
    return actual


def _cache_root(cache: Path | None) -> Path:
    if cache is not None:
        return Path(cache)
    explicit = os.environ.get("RZ_TOOLCHAIN_CACHE")
    if explicit:
        return Path(explicit)
    xdg = os.environ.get("XDG_CACHE_HOME")
    return Path(xdg) / "rz-toolchain" if xdg else Path.home() / ".cache" / "rz-toolchain"


def _complete_marker(root: Path) -> Path:
    return root / COMPLETE


def cached(cache: Path, key: str) -> Unpacked | None:
    """The extraction for `key`, if a complete one is in the cache."""
    root = _cache_root(cache) / _check_key(key)
    marker = _complete_marker(root)
    if marker.is_file() and (root / "rz").is_dir() and (root / "toolchain").is_dir():
        return Unpacked(root=root, key=key,
                        sha256=marker.read_text().strip(), created=False)
    return None


def _safe_members(tar: tarfile.TarFile) -> list[tarfile.TarInfo]:
    """Every member, after refusing anything that could leave the tree."""
    members = tar.getmembers()
    for m in members:
        name = m.name
        parts = Path(name).parts
        if name.startswith("/") or ".." in parts or not parts:
            raise ToolchainError(f"tarball member escapes the tree: {name!r}")
        if parts[0] not in TOP_LEVEL:
            raise ToolchainError(
                f"tarball member {name!r} is not under {' or '.join(TOP_LEVEL)}")
        if m.issym() or m.islnk():
            target = m.linkname
            if target.startswith("/"):
                raise ToolchainError(
                    f"tarball link {name!r} is absolute: {target!r}")
            resolved = os.path.normpath(os.path.join(os.path.dirname(name), target))
            if resolved.startswith("..") or os.path.isabs(resolved):
                raise ToolchainError(
                    f"tarball link {name!r} escapes the tree: {target!r}")
    return members


def _extract(tarball: Path, dest: Path) -> None:
    with tarfile.open(tarball, "r:gz") as tar:
        members = _safe_members(tar)
        # Python 3.12+'s data filter re-checks what _safe_members refuses and
        # rejects device nodes, absolute paths and escaping links as well.
        if hasattr(tarfile, "data_filter"):
            tar.extractall(dest, members=members, filter="data")
        else:  # pragma: no cover - 3.11 without the backport
            tar.extractall(dest, members=members)
    for name in TOP_LEVEL:
        if not (dest / name).is_dir():
            raise ToolchainError(f"{tarball}: no {name}/ at the top level")


def unpack(tarball: Path, key: str, sha256: str,
           cache: Path | None = None) -> Unpacked:
    """Verify and extract `tarball` under cache/<key>, exactly once.

    A tarball whose bytes do not hash to `sha256` is refused before the
    cache is touched.  A complete extraction for the same key and sha256 is
    returned as-is (`created=False`) -- a second unpack is a no-op.  An
    extraction left by an interrupted run, or one whose marker names a
    different sha256, is replaced.
    """
    _check_key(key)
    _check_sha256(sha256)
    root_cache = _cache_root(cache)
    dest = root_cache / key

    existing = cached(root_cache, key)
    if existing is not None:
        if existing.sha256 != sha256:
            raise ToolchainError(
                f"{dest} holds toolchain key {key} at sha256 {existing.sha256}, "
                f"not the requested {sha256}; refusing to mix artifacts")
        return existing

    # Verify BEFORE creating anything: a mismatch leaves no trace.
    verify(tarball, key, sha256)

    root_cache.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=root_cache, prefix=f".{key}."))
    try:
        _extract(tarball, work)
        _complete_marker(work).write_text(sha256 + "\n")
        for _attempt in range(2):
            try:
                os.rename(work, dest)  # atomic; replaces an empty stale dir
                break
            except OSError:
                # Another gate won the race, or an interrupted run left an
                # incomplete dest and shutil.rmtree() below did not clear it.
                other = cached(root_cache, key)
                if other is not None:
                    if other.sha256 != sha256:
                        raise ToolchainError(
                            f"{dest} holds toolchain key {key} at sha256 "
                            f"{other.sha256}, not the requested {sha256}")
                    shutil.rmtree(work, ignore_errors=True)
                    return other
                shutil.rmtree(dest, ignore_errors=True)
        else:
            raise ToolchainError(f"could not install the toolchain at {dest}")
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return Unpacked(root=dest, key=key, sha256=sha256, created=True)


def unpack_descriptor(descriptor: Path, tarball: Path,
                      cache: Path | None = None) -> Unpacked:
    body = read_descriptor(descriptor)
    return unpack(tarball, body["key"], body["sha256"], cache)


# ---------------------------------------------------------------------------
# fetch: a descriptor and tarball over http(s) or file://
# ---------------------------------------------------------------------------

def fetch(url: str, dest: Path, timeout: float = 300) -> Path:
    """Download `url` to `dest` atomically; local paths are copied."""
    parsed = urllib.parse.urlparse(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.")
    tmp = Path(tmp_name)
    os.close(fd)
    try:
        if parsed.scheme in ("", "file"):
            source = Path(urllib.request.url2pathname(parsed.path)
                          if parsed.scheme == "file" else url)
            shutil.copyfile(source, tmp)
        elif parsed.scheme in ("http", "https"):
            with urllib.request.urlopen(url, timeout=timeout) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f)
        else:
            raise ToolchainError(f"{url}: unsupported scheme {parsed.scheme!r}")
        os.replace(tmp, dest)
        dest.chmod(0o644)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


# ---------------------------------------------------------------------------
# export: /rz and /toolchain out of the builder image
# ---------------------------------------------------------------------------

def _docker(*args: str, docker: str = "docker") -> str:
    result = subprocess.run([docker, *args], capture_output=True, text=True)
    if result.returncode != 0:
        stderr = result.stderr.strip()
        raise ToolchainError(f"{docker} {' '.join(args)}: {stderr or 'failed'}")
    return result.stdout.strip()


def export_image(image: str, out_dir: Path, key: str | None = None,
                 docker: str = "docker", commit: str | None = None,
                 repo_root: Path | None = None) -> Artifact:
    """Export <image>:/rz and :/toolchain into a content-addressed tarball.

    Runs where a Docker daemon can (CI's builder-image job), never in a
    room gate.  `key` is normally the content key the image was built for;
    otherwise it is derived from the image's `dev.ritz.rz.commit` label, or
    from `commit`.
    """
    if key is None:
        if commit is None:
            commit = _docker("inspect", "--format",
                             '{{ index .Config.Labels "dev.ritz.rz.commit" }}',
                             image, docker=docker)
        if not commit:
            raise ToolchainError(
                f"{image}: no dev.ritz.rz.commit label; pass --key or --commit")
        from builder_src_key import toolchain_key  # same directory, tools/
        key = toolchain_key(Path(repo_root or Path.cwd()), commit)
    _check_key(key)

    work = Path(tempfile.mkdtemp(prefix="rz-toolchain-export-"))
    cid = None
    try:
        cid = _docker("create", image, docker=docker)
        try:
            for name in TOP_LEVEL:
                _docker("cp", f"{cid}:/{name}", str(work / name), docker=docker)
        finally:
            _docker("rm", "-f", cid, docker=docker)
            cid = None
        # The image's bootstrap stage ran check_fixed_point.sh, so a runtime
        # image that exists names a fixed-point-checked compiler: record that
        # with the key so a fetching gate need not re-run it (AGAST #5072).
        return pack(work / "rz", work / "toolchain", out_dir, key,
                    fixed_point=True)
    finally:
        if cid:
            try:
                _docker("rm", "-f", cid, docker=docker)
            except ToolchainError:
                pass
        shutil.rmtree(work, ignore_errors=True)


def export_build(image: str, out_dir: Path, key: str | None = None,
                 docker: str = "docker", commit: str | None = None,
                 repo_root: Path | None = None) -> Artifact:
    """Export the **bootstrap** image's compiled tree and /toolchain.

    The runtime image ships only `ritz1_selfhosted`.  A fetched toolchain a
    CI run seeds must also satisfy `make ritz1-bootstrap`, whose prerequisites
    are the stage-1 `ritz1`, the .ll/.o/.d intermediates and the runtime
    objects -- otherwise a later `make ritz1-bootstrap` (a prerequisite of
    ritzlib-tests-ritz1 and build-all-ritz1) rebuilds them, negating the
    skip.  The bootstrap stage image has all of them at
    `/src/projects/ritz/ritz1/build`, so this exports that directory (as
    `rz/projects/ritz/ritz1/build`) and `/toolchain`, named by the key.
    Seeding the result makes the bootstrap a no-op (AGAST #5072)."""
    if key is None:
        if commit is None:
            commit = _docker("inspect", "--format",
                             '{{ index .Config.Labels "dev.ritz.rz.commit" }}',
                             image, docker=docker)
        if not commit:
            raise ToolchainError(
                f"{image}: no dev.ritz.rz.commit label; pass --key or --commit")
        from builder_src_key import toolchain_key
        key = toolchain_key(Path(repo_root or Path.cwd()), commit)
    _check_key(key)

    work = Path(tempfile.mkdtemp(prefix="rz-toolchain-build-"))
    cid = None
    try:
        cid = _docker("create", image, docker=docker)
        try:
            build = work / "rz" / "projects" / "ritz" / "ritz1" / "build"
            build.parent.mkdir(parents=True, exist_ok=True)
            _docker("cp", f"{cid}:/src/projects/ritz/ritz1/build", str(build),
                    docker=docker)
            _docker("cp", f"{cid}:/toolchain", str(work / "toolchain"),
                    docker=docker)
        finally:
            _docker("rm", "-f", cid, docker=docker)
            cid = None
        return pack(work / "rz", work / "toolchain", out_dir, key,
                    fixed_point=True)
    finally:
        if cid:
            try:
                _docker("rm", "-f", cid, docker=docker)
            except ToolchainError:
                pass
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cmd_pack(args) -> int:
    artifact = pack(args.rz, args.toolchain, args.out, args.key)
    print(artifact.tarball)
    print(artifact.descriptor)
    print(artifact.sha256)
    return 0


def _unpack_from_args(args) -> Unpacked:
    if args.descriptor:
        body = read_descriptor(Path(args.descriptor))
        key, sha = body["key"], body["sha256"]
        if args.key and args.key != key:
            raise ToolchainError(
                f"descriptor names key {key}, not the requested {args.key}")
        if args.sha256 and args.sha256 != sha:
            raise ToolchainError(
                f"descriptor names sha256 {sha}, not the requested {args.sha256}")
        return unpack(Path(args.tarball), key, sha, args.cache)
    if not (args.key and args.sha256):
        raise ToolchainError("unpack wants --key and --sha256, or --descriptor")
    return unpack(Path(args.tarball), args.key, args.sha256, args.cache)


def _cmd_unpack(args) -> int:
    result = _unpack_from_args(args)
    state = "unpacked" if result.created else "already unpacked"
    print(f"{state} {result.key} -> {result.root}", file=sys.stderr)
    print(result.root)
    return 0


def _cmd_verify(args) -> int:
    verify(Path(args.tarball), args.key, args.sha256)
    print(args.sha256)
    return 0


def _cmd_export(args) -> int:
    artifact = export_image(args.image, args.out, key=args.key,
                            docker=args.docker, commit=args.commit,
                            repo_root=args.root)
    print(artifact.tarball)
    print(artifact.descriptor)
    print(artifact.sha256)
    return 0


def _cmd_export_build(args) -> int:
    artifact = export_build(args.image, args.out, key=args.key,
                            docker=args.docker, commit=args.commit,
                            repo_root=args.root)
    print(artifact.tarball)
    print(artifact.descriptor)
    print(artifact.sha256)
    return 0


def _cmd_resolve_key(args) -> int:
    from builder_src_key import toolchain_key
    print(toolchain_key(Path(args.root), args.commit))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)

    e = sub.add_parser("export", help="export /rz and /toolchain from an image")
    e.add_argument("--image", required=True)
    e.add_argument("--out", required=True, type=Path)
    e.add_argument("--key")
    e.add_argument("--commit")
    e.add_argument("--root", type=Path, help="checkout to compute the key from")
    e.add_argument("--docker", default="docker")
    e.set_defaults(func=_cmd_export)

    eb = sub.add_parser(
        "export-build", help="export the bootstrap image's compiler build tree")
    eb.add_argument("--image", required=True)
    eb.add_argument("--out", required=True, type=Path)
    eb.add_argument("--key")
    eb.add_argument("--commit")
    eb.add_argument("--root", type=Path, help="checkout to compute the key from")
    eb.add_argument("--docker", default="docker")
    eb.set_defaults(func=_cmd_export_build)

    pk = sub.add_parser("pack", help="pack two trees into a content-addressed tarball")
    pk.add_argument("--rz", required=True, type=Path)
    pk.add_argument("--toolchain", required=True, type=Path)
    pk.add_argument("--key", required=True)
    pk.add_argument("--out", required=True, type=Path)
    pk.set_defaults(func=_cmd_pack)

    u = sub.add_parser("unpack", help="verify and unpack once per key")
    u.add_argument("tarball")
    u.add_argument("--key")
    u.add_argument("--sha256")
    u.add_argument("--descriptor", type=Path)
    u.add_argument("--cache", type=Path)
    u.set_defaults(func=_cmd_unpack)

    v = sub.add_parser("verify", help="check a tarball's sha256")
    v.add_argument("tarball")
    v.add_argument("--key", required=True)
    v.add_argument("--sha256", required=True)
    v.set_defaults(func=_cmd_verify)

    k = sub.add_parser("resolve-key", help="print a commit's toolchain content key")
    k.add_argument("commit", nargs="?", default="HEAD")
    k.add_argument("--root", default=".", type=Path)
    k.set_defaults(func=_cmd_resolve_key)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ToolchainError, OSError) as exc:
        print(f"toolchain: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
