#!/usr/bin/env python3
"""Build a room gate's `out/` from the published toolchain (AGAST #5071).

The room gate has no Docker, so it cannot build `rz-builder` and bootstrap
the compiler.  `toolchain_tarball.py` exports the image's `/rz` and
`/toolchain` as a content-addressed tarball; this module is the consuming
half: it resolves the artifact for the commit under test, unpacks it **once
per key**, and runs the gate against those bytes.

    toolchain_gate.py resolve [COMMIT]           # print the unpacked root
    toolchain_gate.py env ROOT                  # print the shell exports
    toolchain_gate.py build-os ROOT [--checkout DIR] [--dry-run]
    toolchain_gate.py run [COMMIT] [--checkout DIR]

`resolve` takes the artifact from, in order:

1. the cache, `<cache>/<key>/.complete` -- a second call is a no-op;
2. `--descriptor FILE|URL`, else `RZ_TOOLCHAIN_DESCRIPTOR`;
3. `--url TEMPLATE` (with `{key}`), else `RZ_TOOLCHAIN_URL`, naming the
   descriptor; the descriptor's `tarball` (relative) is fetched beside it;
4. `--tarball PATH|URL` with `--sha256`, else `RZ_TOOLCHAIN_TARBALL` with
   `RZ_TOOLCHAIN_SHA256`;
5. `RZ_TOOLCHAIN_PUBLISH_DIR/toolchain-<key>.json`.

The key is `builder_src_key.py`'s content key for the commit: the same key
the image was built with, so the tarball is the same compiler bytes.  A
tarball whose sha256 does not match the descriptor for that key is refused
before anything is written (`toolchain_tarball.verify`).  With no source
configured the exit is 3 (SETUP: the host is not told where the artifact
is), matching the toolchain-binary-missing convention.

`build-os` seeds the checkout's `projects/ritz/ritz1/build/ritz1_selfhosted`
with the tarball's binary -- `build_pipeline` resolves the compiler from
that fixed path -- then runs `projects/indium/tools/build_os.sh
ritz1_selfhosted` with the tarball's native tools first on `PATH` (and its
libraries on `LD_LIBRARY_PATH`).  That is the gate's half of B2: the same
toolchain bytes as the image write `out/<compiler>/<profile>/` and its
MANIFEST, without a container runtime.  `--dry-run` prints the environment
and command it would use and changes nothing.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import toolchain_tarball as tt  # noqa: E402

SELFHOSTED = "ritz1_selfhosted"
# The tarball's /rz ships the image's compilers at these paths; seeding the
# checkout with them is what makes build_pipeline run the published bytes.
COMPILERS = ("ritz1_selfhosted", "ritz1_bootstrap")
SELFHOSTED_REL = Path("projects/ritz/ritz1/build") / SELFHOSTED
OS_BUILD = Path("projects/indium/tools/build_os.sh")

EXIT_SETUP = 3


class GateError(Exception):
    """The gate cannot be run: a bad artifact, a bad checkout, a bad request."""


class NoArtifact(GateError):
    """No toolchain artifact is configured for this host (a SETUP error)."""


def repo_root(start: Path | None = None) -> Path:
    explicit = os.environ.get("RZ_REPO_ROOT")
    if explicit:
        return Path(explicit).resolve()
    result = subprocess.run(
        ["git", "-C", str(start or Path.cwd()), "rev-parse", "--show-toplevel"],
        capture_output=True, text=True)
    if result.returncode != 0:
        raise GateError(f"{start or Path.cwd()} is not inside a git checkout")
    return Path(result.stdout.strip())


def is_url(source: str) -> bool:
    return urllib.parse.urlparse(source).scheme in ("http", "https", "file")


def load_descriptor(source: str, downloads: Path) -> dict:
    """Read a descriptor from a path or URL (http/https/file)."""
    if is_url(source):
        name = Path(urllib.parse.urlparse(source).path).name or "descriptor.json"
        dest = downloads / name
        tt.fetch(source, dest)
        return tt.read_descriptor(dest)
    return tt.read_descriptor(Path(source))


def materialize(source: str, name: str, downloads: Path) -> Path:
    """A local file for a path or URL, downloaded once per gate run."""
    if is_url(source):
        dest = downloads / name
        if not dest.is_file():
            tt.fetch(source, dest)
        return dest
    return Path(source)


def _beside_descriptor(source: str, descriptor: str) -> str:
    """Resolve a relative tarball name beside a local descriptor file."""
    if is_url(source) or is_url(descriptor) or Path(source).is_absolute():
        return source
    return str(Path(descriptor).parent / source)


def resolve(commit: str = "HEAD", *, key: str | None = None,
            cache: Path | None = None, tarball: str | None = None,
            sha256: str | None = None, descriptor: str | None = None,
            url: str | None = None, root: Path | None = None) -> tt.Unpacked:
    """The unpacked toolchain for `commit`, from the cache or its source."""
    cache_root = tt._cache_root(cache)
    if key is None:
        from builder_src_key import src_key
        key = src_key(root or repo_root(), commit)
    tt._check_key(key)

    hit = tt.cached(cache_root, key)
    if hit is not None:
        return hit

    tarball = tarball or os.environ.get("RZ_TOOLCHAIN_TARBALL")
    sha256 = sha256 or os.environ.get("RZ_TOOLCHAIN_SHA256")
    descriptor = descriptor or os.environ.get("RZ_TOOLCHAIN_DESCRIPTOR")
    url = url or os.environ.get("RZ_TOOLCHAIN_URL")
    publish_dir = os.environ.get("RZ_TOOLCHAIN_PUBLISH_DIR")
    if descriptor is None and publish_dir:
        published = Path(publish_dir) / tt.descriptor_name(key)
        if published.is_file():
            descriptor = str(published)

    downloads = cache_root / ".downloads"
    if descriptor is not None:
        body = load_descriptor(descriptor, downloads)
        sha = _descriptor_for_key(body, key, descriptor)
        if sha256 and sha256 != sha:
            raise GateError(
                f"{descriptor}: descriptor sha256 {sha} disagrees with "
                f"RZ_TOOLCHAIN_SHA256 {sha256}")
        source = body.get("tarball") or tt.tarball_name(key)
        if is_url(descriptor):
            if not is_url(source):
                source = urllib.parse.urljoin(descriptor, source)
        else:
            source = _beside_descriptor(source, descriptor)
        path = materialize(source, tt.tarball_name(key), downloads)
        return tt.unpack(path, key, sha, cache_root)

    if url is not None:
        try:
            descriptor_url = url.format(key=key)
        except (KeyError, IndexError) as exc:
            raise GateError(f"RZ_TOOLCHAIN_URL {url!r}: {exc}") from exc
        body = load_descriptor(descriptor_url, downloads)
        sha = _descriptor_for_key(body, key, descriptor_url)
        source = urllib.parse.urljoin(
            descriptor_url, body.get("tarball") or tt.tarball_name(key))
        path = materialize(source, tt.tarball_name(key), downloads)
        return tt.unpack(path, key, sha, cache_root)

    if tarball is not None:
        if not sha256:
            raise GateError(
                "RZ_TOOLCHAIN_TARBALL needs RZ_TOOLCHAIN_SHA256 (a tarball is "
                "named by both its key and its sha256)")
        path = materialize(tarball, tt.tarball_name(key), downloads)
        return tt.unpack(path, key, sha256, cache_root)

    raise NoArtifact(
        "no toolchain artifact for this commit: set RZ_TOOLCHAIN_URL "
        "(descriptor template with {key}), RZ_TOOLCHAIN_DESCRIPTOR, or "
        "RZ_TOOLCHAIN_TARBALL + RZ_TOOLCHAIN_SHA256")


def _descriptor_for_key(body: dict, key: str, where: str) -> str:
    if body["key"] != key:
        raise GateError(
            f"{where}: descriptor names toolchain key {body['key']}, "
            f"not this commit's {key}")
    return body["sha256"]


def toolchain_bindirs(root: Path) -> list[Path]:
    dirs = sorted((root / "toolchain" / "usr" / "lib").glob("llvm-*/bin"))
    for extra in (root / "toolchain" / "usr" / "bin",
                  root / "toolchain" / "usr" / "local" / "bin"):
        if extra.is_dir():
            dirs.append(extra)
    return [d for d in dirs if d.is_dir()]


def toolchain_libdirs(root: Path) -> list[Path]:
    dirs = []
    for rel in ("toolchain/usr/lib/x86_64-linux-gnu", "toolchain/usr/lib",
                "toolchain/usr/lib64", "toolchain/lib/x86_64-linux-gnu"):
        path = root / rel
        if path.is_dir():
            dirs.append(path)
    return dirs


def gate_env(root: Path, base: dict[str, str] | None = None) -> dict[str, str]:
    """`base` with the tarball's tools first on PATH, its libs on the
    loader's search path, and the RITZ_* names its /rz carries.

    These are the variables the image sets for the same `/rz`
    (projects/builder/Dockerfile): packed ritzlib/ritzunit at
    `RITZ_PACKAGES`, and the producers the archives were packed with at
    `RITZ_RLLVM`/`RITZ_RAZM`/`RITZ_RLD`.  A staged tree without them (an
    export of /rz alone) leaves them unset and builds from source, exactly
    as a checkout mount does in the image.
    """
    env = dict(os.environ if base is None else base)
    bins = [str(d) for d in toolchain_bindirs(root)]
    env["PATH"] = os.pathsep.join(bins + ([env["PATH"]] if env.get("PATH") else []))
    libs = [str(d) for d in toolchain_libdirs(root)]
    if libs:
        prev = env.get("LD_LIBRARY_PATH")
        env["LD_LIBRARY_PATH"] = os.pathsep.join(libs + ([prev] if prev else []))
    env["RZ_TOOLCHAIN"] = str(root)
    for name, rel in (("RITZ_PACKAGES", "packages"),
                      ("RITZ_RLLVM", "producers/rllvm"),
                      ("RITZ_RAZM", "producers/razm"),
                      ("RITZ_RLD", "producers/rld")):
        path = root / "rz" / rel
        if path.exists():
            env[name] = str(path)
    return env


def toolchain_compiler(root: Path, name: str) -> Path:
    return root / "rz" / "projects" / "ritz" / "ritz1" / "build" / name


def seeded_compiler(root: Path, checkout: Path) -> Path:
    """Where the tarball's self-hosted compiler is installed in the checkout."""
    if not toolchain_compiler(root, SELFHOSTED).is_file():
        raise GateError(
            f"{root}: no rz/{SELFHOSTED_REL} (the tarball does not ship "
            f"{SELFHOSTED})")
    return checkout / SELFHOSTED_REL


def seed_compiler(root: Path, checkout: Path, name: str = SELFHOSTED) -> Path:
    """Install the tarball's compiler where build_pipeline looks for it."""
    source = toolchain_compiler(root, name)
    if not source.is_file():
        raise GateError(f"{root}: the tarball does not ship {name}")
    dest = checkout / "projects/ritz/ritz1/build" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".toolchain-tmp")
    shutil.copy2(source, tmp)
    tmp.chmod(0o755)
    os.replace(tmp, dest)
    return dest


def seed_compilers(root: Path, checkout: Path) -> list[Path]:
    """Seed every compiler the tarball ships (at least the self-hosted one).

    The runtime image ships `ritz1_selfhosted`; a tarball that also carries
    the stage-1 `ritz1_bootstrap` seeds that too, so an initramfs entry still
    pinned to ritz1_bootstrap builds from the published bytes instead of
    reaching for make.
    """
    seeded = [seed_compiler(root, checkout, SELFHOSTED)]
    for name in COMPILERS[1:]:
        if toolchain_compiler(root, name).is_file():
            seeded.append(seed_compiler(root, checkout, name))
    return seeded


@dataclass(frozen=True)
class Plan:
    command: list[str]
    env: dict[str, str]
    seed: Path


def plan_build_os(root: Path, checkout: Path,
                  compiler: str = SELFHOSTED) -> Plan:
    if compiler != SELFHOSTED:
        raise GateError(
            f"the published toolchain ships only {SELFHOSTED}, not {compiler}")
    if not (checkout / "rz").is_file():
        raise GateError(f"{checkout}: no ./rz (not a workspace root)")
    seeded_compiler(root, checkout)  # validate the artifact's layout
    env = gate_env(root)
    # stage_initramfs.sh rebuilds ritz1_bootstrap with `make -C projects/ritz ritz1_bootstrap`
    # whenever a package is pinned to it. The published tarball's compiler
    # is already that build; a rebuild would use the checkout's toolchain
    # instead of the published bytes, so the gate refuses to make one.
    env.setdefault("RITZ1_MAKE", "true")
    return Plan(command=["bash", str(checkout / OS_BUILD), compiler],
                env=env, seed=checkout / SELFHOSTED_REL)


def build_os(root: Path, checkout: Path, compiler: str = SELFHOSTED,
             dry_run: bool = False) -> int:
    """Seed the compiler and run the checkout's OS build; its exit code."""
    plan = plan_build_os(root, checkout, compiler)
    if dry_run:
        print("toolchain: " + str(root))
        print("seed: " + str(plan.seed))
        for key in ("PATH", "LD_LIBRARY_PATH", "RZ_TOOLCHAIN"):
            if key in plan.env:
                print(f"env {key}={plan.env[key]}")
        print("$ " + " ".join(shlex.quote(a) for a in plan.command))
        return 0
    seed_compilers(root, checkout)
    return subprocess.run(plan.command, cwd=str(checkout), env=plan.env).returncode


def _print_env(args) -> int:
    root = args.root.resolve()
    env = gate_env(root)
    for key in ("RZ_TOOLCHAIN", "PATH", "LD_LIBRARY_PATH"):
        if key in env:
            print(f"export {key}={shlex.quote(env[key])}")
    return 0


def _print_resolve(args) -> int:
    result = resolve(args.commit, key=args.key, cache=args.cache,
                     tarball=args.tarball, sha256=args.sha256,
                     descriptor=args.descriptor, url=args.url,
                     root=args.repo_root)
    state = "unpacked" if result.created else "already unpacked"
    print(f"{state} {result.key} at {result.root}", file=sys.stderr)
    print(result.root)
    return 0


def _print_run(args) -> int:
    root = resolve(args.commit, key=args.key, cache=args.cache,
                   tarball=args.tarball, sha256=args.sha256,
                   descriptor=args.descriptor, url=args.url,
                   root=args.repo_root).root
    if args.print_root:
        print(root)
    checkout = args.checkout.resolve() if args.checkout else repo_root(args.repo_root)
    return build_os(root, checkout, args.compiler, dry_run=args.dry_run)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sources = argparse.ArgumentParser(add_help=False)
    sources.add_argument("--key")
    sources.add_argument("--cache", type=Path)
    sources.add_argument("--tarball")
    sources.add_argument("--sha256")
    sources.add_argument("--descriptor")
    sources.add_argument("--url")
    sources.add_argument("--root", dest="repo_root", type=Path)
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("resolve", parents=[sources],
                       help="unpack (once) and print the toolchain root")
    r.add_argument("commit", nargs="?", default="HEAD")
    r.set_defaults(func=_print_resolve)

    e = sub.add_parser("env", help="print PATH/RZ_TOOLCHAIN exports for a root")
    e.add_argument("root", type=Path)
    e.set_defaults(func=_print_env)

    b = sub.add_parser("build-os", help="seed the compiler and build out/")
    b.add_argument("root", type=Path)
    b.add_argument("--checkout", type=Path)
    b.add_argument("--compiler", default=SELFHOSTED)
    b.add_argument("--dry-run", action="store_true")
    b.set_defaults(func=lambda a: build_os(a.root.resolve(),
                                          (a.checkout or repo_root()).resolve(),
                                          a.compiler, dry_run=a.dry_run))

    n = sub.add_parser("run", parents=[sources],
                       help="resolve, then seed and build out/")
    n.add_argument("commit", nargs="?", default="HEAD")
    n.add_argument("--checkout", type=Path)
    n.add_argument("--compiler", default=SELFHOSTED)
    n.add_argument("--dry-run", action="store_true")
    n.add_argument("--print-root", action="store_true")
    n.set_defaults(func=_print_run)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except NoArtifact as exc:
        print(f"toolchain: {exc}", file=sys.stderr)
        return EXIT_SETUP
    except (GateError, tt.ToolchainError, OSError) as exc:
        print(f"toolchain: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
