"""The link swap: a package's prebuilt archive in place of its modules (AGAST #4866).

docs/PACKAGES.md §4. A build's import closure may reach modules of a
package (a directory holding `ritz-package.toml`, cas.file_anchor's rule).
For each such package, `plan` decides between two ways to link them:

- **prebuilt**: the package's `[[archive]]` for this binary's profile
  passes `check` (the stamp). None of its modules is compiled; the link
  takes `<package>/<archive path>`.
- **source**: the stamp is refused, with a one-line reason. The modules
  this build reaches are compiled from the shipped source through the CAS,
  as for any module, and `ar`ed (compile_library's member order) into a
  scratch `lib<name>.a`, which the link takes the same way.

One link rule for both, so the two binaries differ only if their objects
do, and with equal keys they can't. All or nothing per package: never some
members from the archive and others from source.

The callers (build_pipeline.compile_binary and compile_freestanding_binary,
ritz0/test_runner.build_test_binary) pass `key_of`, the CAS key function
for their import context and object flags, so this module needs nothing
from build_pipeline.
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable, Optional

import cas
import packages


def profile_name(key_flags: Optional[dict]) -> str:
    """An object profile's name (docs/PACKAGES.md §1): `hosted` for the
    hosted object flags (Target.key_flags None), else `<target_os>-<first 8
    hex of sha256 of the key flags>`."""
    if key_flags is None:
        return packages.HOSTED
    blob = json.dumps(key_flags, sort_keys=True, separators=(",", ":")).encode()
    return f"{key_flags.get('target_os') or 'none'}-{hashlib.sha256(blob).hexdigest()[:8]}"


def package_root(path: Path) -> Optional[Path]:
    """The directory of the package `path` is a module of, by
    cas.file_anchor's rule (the nearest marker naming a package, unless a
    `.git` is nearer), or None."""
    real = Path(path).resolve()
    kind, key = cas.file_anchor(str(real))
    if kind != "pkg":
        return None
    depth = len(PurePosixPath(key.split("/", 2)[2]).parts)
    return real.parents[depth - 1]


@dataclass
class Swap:
    """How one package's modules reach this link."""
    info: packages.PackageInfo
    modules: list           # this build's modules of the package, closure order
    archive: Optional[packages.ArchiveInfo] = None   # set when the stamp holds
    reason: str = ""        # why not, when it doesn't
    scratch: Optional[Path] = None   # the fallback archive, once written

    @property
    def prebuilt(self) -> bool:
        return self.archive is not None

    def rel(self, module: Path) -> str:
        return Path(module).resolve().relative_to(self.info.dir.resolve()).as_posix()

    def path(self) -> Path:
        """The archive the link takes."""
        if self.prebuilt:
            return self.info.dir / self.archive.path
        assert self.scratch is not None, f"{self.info.name}: no scratch archive written"
        return self.scratch

    def record(self) -> list:
        """binary_provenance's entry: the prebuilt archive's sha256, or
        `source` (then the module sources the record lists decide the
        objects, as for any module)."""
        if self.prebuilt:
            return [self.info.name, self.info.version, "prebuilt", self.archive.archive_sha256]
        return [self.info.name, self.info.version, "source", None]

    def note(self) -> str:
        head = f"  📦 {self.info.name} {self.info.version}: "
        if self.prebuilt:
            return head + f"linking {self.archive.path} (prebuilt)"
        return head + f"compiling {len(self.modules)} module(s) from source: {self.reason}"

    def scratch_order(self, objects: dict) -> list:
        """The fallback's objects (`objects`: module -> object) in the order
        compile_library archives a package's modules (sorted paths), so the
        scratch archive's members sit as the prebuilt one's do."""
        return [objects[m] for m in sorted(self.modules, key=lambda m: PurePosixPath(self.rel(m)))]


def forced_source_dirs(dependencies: Optional[dict]) -> set:
    """The directories of the `dependencies` (name -> spec with `path`,
    `package` and `prebuilt`, resolve.DependencySpec) that say `prebuilt =
    false`: their packages compile from source."""
    return {Path(s.path).resolve() for s in (dependencies or {}).values()
            if getattr(s, "package", None) is not None and not getattr(s, "prebuilt", True)}


def check(info: packages.PackageInfo, modules: Iterable[Path], *,
          key_of: Callable[[Path], Optional[str]], compiler: str, compiler_fp: str,
          key_flags: Optional[dict], in_build: dict) -> tuple:
    """`(archive, "")` when `info`'s archive for this profile proves it was
    built from these sources by this compiler for this target, else
    `(None, reason)`.

    The cheap fields first (no key is computed): the profile exists, the
    compiler and its fingerprint, `cas.target_id()`, the object flags, and
    each packed-against dependency that this build also holds as a package
    (`in_build`, name -> PackageInfo) by source_sha256. Then the archive's
    own sha256, each shipped source against `[source]`, and last the stamp:
    every module's CAS key (`key_of`) equal to the recorded one. The key
    covers the imports' interfaces too, so a dependency that is not a
    package but differs from pack's still refuses it.
    """
    profile = profile_name(key_flags)
    arc = next((a for a in info.archives if a.profile == profile), None)
    if arc is None:
        return None, f"no {profile} archive"
    if arc.compiler != compiler:
        return None, f"packed by {arc.compiler}, this build uses {compiler}"
    if arc.compiler_fp != compiler_fp:
        return None, (f"packed by {compiler} {arc.compiler_fp[:12]}, "
                      f"this {compiler} is {compiler_fp[:12]}")
    if arc.target != cas.target_id():
        return None, f"packed for {arc.target}, this is {cas.target_id()}"
    if arc.object_flags != (key_flags or {}):
        return None, "packed with other object flags"
    for dep, want in sorted(info.dependencies.items()):
        have = in_build.get(dep)
        if have is not None and have.source_sha256 != want["source_sha256"]:
            return None, (f"packed against {dep} {want['version']} "
                          f"({want['source_sha256'][:12]}), this build has "
                          f"{dep} {have.version} ({have.source_sha256[:12]})")
    root = info.dir.resolve()
    for m in modules:
        rel = Path(m).resolve().relative_to(root).as_posix()
        if rel not in arc.modules:
            return None, f"{rel} is not in {arc.path}"
    try:
        digest = packages.file_sha256(info.dir / arc.path)
    except OSError:
        return None, f"{arc.path} is missing"
    if digest != arc.archive_sha256:
        return None, f"{arc.path} differs from its archive_sha256"
    for rel in sorted(arc.modules):
        try:
            same = packages.file_sha256(info.dir / rel) == info.source.get(rel)
        except OSError:
            return None, f"{rel} is missing"
        if not same:
            return None, f"{rel} was edited after pack"
    for rel, stamp in sorted(arc.modules.items()):
        key = key_of(info.dir / rel)
        if key is None:
            return None, f"{rel} has no CAS key (an import does not resolve or parse)"
        if key != stamp.key:
            return None, (f"{rel}: CAS key {key[:12]} is not the stamp {stamp.key[:12]} "
                          "(its imports differ from pack's)")
    return arc, ""


@dataclass
class Plan:
    """`own`: the modules linked as objects (no package), in source order;
    `swaps`: one per package, in order of first appearance."""
    own: list
    swaps: list = field(default_factory=list)

    def compiled(self, sources: Iterable[Path]) -> list:
        """`sources` less the modules a prebuilt archive supplies: what the
        build compiles, in their order."""
        skip = {Path(m).resolve() for s in self.swaps if s.prebuilt for m in s.modules}
        return [s for s in sources if Path(s).resolve() not in skip]

    def archives(self) -> list:
        return [s.path() for s in self.swaps]

    def records(self) -> list:
        return [s.record() for s in self.swaps]


def plan(sources: Iterable[Path], *, key_of: Callable[[Path], Optional[str]], compiler: str,
         compiler_fp: str, key_flags: Optional[dict] = None, use_cache: bool = True,
         forced: Iterable[Path] = (), decided: Optional[list] = None) -> Plan:
    """Group `sources` by package and decide each package's swap.

    A package directory in `forced` (a dependency that says `prebuilt =
    false`: forced_source_dirs) compiles from source, as every package does
    when `use_cache` is False (the build compiles everything). A package whose
    marker does not parse is linked as objects, as before packages.
    `decided` (an earlier plan's swaps, the test runner's) are kept, each
    extended by this closure's modules of it; one whose archive lacks one
    of them is switched to source.
    """
    forced = {Path(d).resolve() for d in forced}
    by_dir = {s.info.dir.resolve(): s for s in decided or ()}
    own, new = [], []
    for src in sources:
        root = package_root(src)
        if root is None:
            own.append(src)
            continue
        swap = by_dir.get(root)
        if swap is None:
            try:
                info = packages.read_package(root)
            except packages.PackageError as e:
                print(f"  ⚠ {e}: linking its modules as objects", file=sys.stderr)
                own.append(src)
                continue
            swap = by_dir[root] = Swap(info, [])
            new.append(swap)
        if Path(src).resolve() not in {Path(m).resolve() for m in swap.modules}:
            swap.modules.append(src)
            if swap.prebuilt and swap.rel(src) not in swap.archive.modules:
                swap.archive, swap.reason = None, f"{swap.rel(src)} is not in the archive"
    in_build = {s.info.name: s.info for s in by_dir.values()}
    for swap in new:
        if not use_cache:
            swap.reason = "the build cache is off"
        elif swap.info.dir.resolve() in forced:
            swap.reason = "prebuilt = false"
        else:
            swap.archive, swap.reason = check(
                swap.info, swap.modules, key_of=key_of, compiler=compiler,
                compiler_fp=compiler_fp, key_flags=key_flags, in_build=in_build)
    return Plan(own, [*(decided or ()), *new])
