#!/usr/bin/env python3
"""indium_build.py - what the Indium image ships, and staging it.

The rule (docs/DISTRIBUTION.md section 5): a `[[bin]]` with
`target_os = "harland"` in a workspace package ships at `/bin/<name>`, the
bin's name with a trailing `.harland` stripped. Adding such a bin to any
package puts it in the next image; there is no list to edit. Exceptions sit
beside the binary in its own ritz.toml:

  [indium]                  package level
  dir = "/test"             default directory for this package's bins
  compiler = "ritz1"         the package needs ritz1: when the image
                            compiler is ritz0 (or unset) it is built with
                            ritz1 instead

  [bin.NAME.indium]         per bin
  install = "/bin/other"    an image path other than the default
  aliases = ["x"]           more names for the same ELF, in its directory
  ship = false              not packaged; `reason` is then required
  reason = "why"

  tier = "base"             at either level: in the builder image too
                            (`make builder-image`, docs/DISTRIBUTION.md
                            section 5.5), the thin image whose every
                            program is a base one. `base` is the one tier,
                            and a base program is in /bin

The scan covers every package the workspace rz.toml's `members` match. A
package under `[workspace.exclude]` is scanned only if it has an `[indium]`
table. Two units resolving to one path, an image path outside /bin and
/test, or `ship = false` without a reason is a plan error: nothing is built
or staged.

  indium_build.py plan [--json] [--tier base]
                                  the plan: `PATH PACKAGE BIN` per image path
  indium_build.py packages [--tier base]
                                  each package the plan builds, one per line
  indium_build.py stage [--tier base] [--no-build] [--check-compiler NAME]
                    [--with PACKAGE[:BIN,...]]... <bin-dir> <test-dir>
                                  build every planned package's Harland
                                  bins with `rz build --target-os harland`,
                                  then copy each planned ELF (and its build
                                  manifest) into <bin-dir> (/bin) or
                                  <test-dir> (/test); both are emptied first.
                                  A /bin ELF is staged without its symbol
                                  and line tables (elf_strip.py); the whole
                                  file stays in PACKAGE/build/debug. Each
                                  --with PACKAGE is built too, whole: its
                                  hosted bins as well, and none of it staged;
                                  --with PACKAGE:BIN,... builds only those bins
  indium_build.py stage --build-only [--tier base] [--with PACKAGE[:BIN,...]]...
                                  build, stage nothing
  indium_build.py host PACKAGE BIN
                                  build one hosted bin, a program the image's
                                  recipe runs on this machine, at
                                  PACKAGE/build/debug/BIN, with the compiler
                                  `stage` builds PACKAGE with

  --tier base      only the base tier: its plan, and builds that compile
                   no other bin (a package with other Harland bins is
                   built with `--bin` and its base ones)
  --no-build       stage what is already built; a package with nothing
                   built is skipped with a note instead of failing
  --check-compiler NAME
                   every staged ELF's manifest must name NAME, or the
                   package's applied `[indium] compiler`; an applied pin is
                   checked always

Whenever a pin applies, ritz1 is brought up to date first, once. Packages
then build side by side on this job's share of the host (package_pool.py), a
package after the ones it depends on, and their logs print in plan order. A
package that fails stops no other; the last line names every one that did.

  indium_build.py size TAR        print a packed image's size by layer and its
                                  headroom: how much it can grow before the
                                  UEFI loader refuses to read it
                                  (BOOT_FILE_MAX in LOADER_SRC). An image
                                  past that limit fails. Then its largest
                                  directories and files, a report only
  indium_build.py contents TAR [mkinitramfs.py option]...
                                  refuse a packed image that holds anything
                                  its recipe, the options mkinitramfs.py
                                  packed it with, did not ask for: a file
                                  under /src/rz or /share/ritzlib that the
                                  source layer does not ship, build output
                                  anywhere else (an object file, a build,
                                  cache or .git directory) unless a --file
                                  names it, or a path outside the recipe's
                                  directories

  indium_build.py release check [--image builder]
                  refuse a dirty tree, an INDIUM_VERSION override, a tag of
                  the other image (indium-vX.Y.Z-builder.N is the builder
                  image's, any other indium-v* tag the full image's) and,
                  unless RELEASE_DEV=1, a commit with no indium-v* tag;
                  print the release version
  indium_build.py release pack --dist DIR --efi F --kernel F --initramfs F
                  --cmdline TEXT --plan F --compiler NAME --compiler-bin F
                  --toolchain-key KEY --launcher F --install F [--seeds F]
                  [--image builder --fetcher F]
                  check again, then write DIR/indium-<ver>/ (see
                  release_artifacts): the boot disk holding exactly the
                  four boot files, its zstd, the loose files, the QEMU
                  launcher and its INSTALL.md, manifest.json and
                  SHA256SUMS; for the builder image also --fetcher, the
                  script that fetches and boots it. Refuses an initramfs
                  with a /test entry, a signing key, an account store or a
                  home's starter files, and one whose /etc/os-release names
                  another version

Environment: COMPILER, the compiler for packages without an applied pin
(unset: rz's default); INDIUM_WORKSPACE (default: the repository holding
this file), the workspace whose rz.toml is scanned; RZ_CLI (default
<workspace>/rz); PKGS_ROOT (default <workspace>/projects), where each
package's build/debug is read; RITZ1_MAKE (default `make -C
<workspace>/projects/ritz ritz1-bootstrap`, which builds ritz1_bootstrap and
then ritz1 with it); RZ_TIMING_ORIGIN and RZ_TIMING
(tools/phase.py); RZ_GATE_JOBS and RZ_GATE_JOBS_FILE, the share
(package_pool.py).

Exit: 0 done; 1 a plan error, a failed build, a missing ELF or a manifest
naming the wrong compiler; 2 usage; 3 a toolchain binary is missing (a
SETUP ERROR, from `rz build`) and nothing else is wrong.

Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

try:
    import tomllib
except ImportError:  # Python < 3.11
    import tomli as tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import elf_strip  # noqa: E402
import indium_version  # noqa: E402
import package_pool  # noqa: E402
import phase  # noqa: E402
import src_layer  # noqa: E402

TARGET_OS = "harland"
NAME_SUFFIX = ".harland"
BIN_DIR = "/bin"
TEST_DIR = "/test"
IMAGE_DIRS = (BIN_DIR, TEST_DIR)
# The directories whose programs are staged without their symbol and line
# tables (elf_strip.py). Nothing on Harland reads a program's: the kernel
# loads by program headers. /test keeps them, because a host profiler is
# given a staged fixture by its path (harland tools/test_prof_boot.sh,
# doom and prism tools/profile_*.sh, tools/rdb_smoke.sh).
STRIPPED_DIRS = (BIN_DIR,)
# The builder image's tier: the one value `tier` takes.
BASE_TIER = "base"
PIN_COMPILER = "ritz1"
PIN_MAKE_TARGET = "ritz1-bootstrap"
# A package's directories that its build compiles nothing from.
NOT_BUILT_DIRS = frozenset({"build", "test", "tests", "bench", "examples"})
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_SETUP = 3


class PlanError(Exception):
    """A plan that must not be built: every problem found, one per line."""


@dataclass(frozen=True)
class Unit:
    """One ELF in the image."""
    package: str            # the `rz build` argument: relative to projects/
    bin: str                # the [[bin]] name; the ELF is build/debug/<bin>.elf
    path: str               # /bin/NAME or /test/NAME
    aliases: tuple[str, ...] = ()   # more image paths, beside `path`
    tier: str = ""                  # BASE_TIER, or "" for the full image only

    def paths(self) -> tuple[str, ...]:
        return (self.path, *self.aliases)


@dataclass(frozen=True)
class Skipped:
    """A Harland bin declared `ship = false`, and why."""
    package: str
    bin: str
    reason: str


@dataclass(frozen=True)
class Package:
    """A package the plan builds, and its `[indium] compiler` pin."""
    name: str
    compiler: str
    bins: tuple[str, ...] = ()      # the [[bin]]s to build; () is every Harland one


@dataclass(frozen=True)
class Plan:
    packages: tuple[Package, ...]
    units: tuple[Unit, ...]
    skipped: tuple[Skipped, ...]

    def by_path(self) -> dict[str, Unit]:
        return {p: u for u in self.units for p in u.paths()}

    def for_tier(self, tier: str) -> Plan:
        """The plan of `tier`'s units alone. A package that has a Harland bin
        outside it names the bins to build, so the others never compile."""
        units = tuple(u for u in self.units if u.tier == tier)
        packages = []
        for p in self.packages:
            mine = tuple(dict.fromkeys(u.bin for u in units if u.package == p.name))
            if not mine:
                continue
            every = {u.bin for u in self.units if u.package == p.name} | {
                s.bin for s in self.skipped if s.package == p.name}
            packages.append(Package(p.name, p.compiler, () if every == set(mine) else mine))
        return Plan(tuple(packages), units, ())


def default_workspace() -> Path:
    return Path(__file__).resolve().parents[3]


def _load(path: Path) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def _excluded(pkg_dir: Path, excluded: list[Path]) -> bool:
    return any(pkg_dir == d or d in pkg_dir.parents for d in excluded)


def workspace_packages(root: Path) -> list[tuple[Path, dict]]:
    """Every package the plan scans: the rz.toml members' ritz.toml files,
    an excluded one only when it has an `[indium]` table."""
    ws = _load(root / "rz.toml").get("workspace", {})
    excluded = [root / rel for rel in ws.get("exclude", {})]
    found: dict[Path, dict] = {}
    for pattern in ws.get("members", []):
        for toml_path in sorted(root.glob(f"{pattern}/ritz.toml")):
            pkg_dir = toml_path.parent
            if pkg_dir in found or "build" in pkg_dir.relative_to(root).parts:
                continue
            config = _load(toml_path)
            if _excluded(pkg_dir, excluded) and "indium" not in config:
                continue
            found[pkg_dir] = config
    return sorted(found.items())


def package_name(root: Path, pkg_dir: Path) -> str:
    """The `rz build` argument: the path under projects/, else the
    workspace-relative path."""
    rel = pkg_dir.relative_to(root)
    if rel.parts[:1] == ("projects",):
        rel = Path(*rel.parts[1:])
    return rel.as_posix()


def dependency_dirs(pkg_dir: Path, config: dict) -> list[Path]:
    """The packages `config`'s `[dependencies]` name by path."""
    return [Path(os.path.normpath(pkg_dir / dep["path"]))
            for dep in config.get("dependencies", {}).values()
            if isinstance(dep, dict) and "path" in dep]


def build_needs(root: Path, names: list[str]) -> dict[str, frozenset[str]]:
    """For each of `names`, the others it depends on, directly or through
    packages that are not in `names`."""
    dirs = {name: _package_dir(root, name) for name in names}
    named = {d: name for name, d in dirs.items()}
    direct: dict[Path, list[Path]] = {}

    def deps(d: Path) -> list[Path]:
        if d not in direct:
            toml_path = d / "ritz.toml"
            direct[d] = dependency_dirs(d, _load(toml_path)) if toml_path.is_file() else []
        return direct[d]

    needs: dict[str, frozenset[str]] = {}
    for name, start in dirs.items():
        seen: set[Path] = set()
        found: set[str] = set()
        todo = list(deps(start))
        while todo:
            d = todo.pop()
            if d in seen:
                continue
            seen.add(d)
            if d in named:
                found.add(named[d])
            else:
                todo += deps(d)
        needs[name] = frozenset(found - {name})
    return needs


def source_bytes(pkg_dir: Path) -> int:
    """The size of a package's own Ritz: what a build of it costs, roughly."""
    total = 0
    for d, subdirs, files in os.walk(pkg_dir):
        subdirs[:] = [s for s in subdirs if s not in NOT_BUILT_DIRS
                      and not (Path(d) / s / "ritz.toml").is_file()]
        total += sum((Path(d) / f).stat().st_size for f in files if f.endswith(".ritz"))
    return total


def _package_dir(root: Path, name: str) -> Path:
    """The directory `package_name` names."""
    under = root / "projects" / name
    return under if under.is_dir() else root / name


def package_rule(config: dict) -> tuple[str, str]:
    """The package's `[indium]` table: its default directory and its
    compiler pin ("" when none)."""
    table = config.get("indium", {})
    return table.get("dir", BIN_DIR), table.get("compiler", "")


def package_tier(config: dict) -> str:
    """The package's `[indium] tier`, "" when it has none."""
    return config.get("indium", {}).get("tier", "")


def _check_tier(where: str, tier: str, problems: list[str]) -> None:
    if tier not in ("", BASE_TIER):
        problems.append(f"{where}tier = '{tier}': the one tier is '{BASE_TIER}'")


def bin_rule(entry: dict) -> dict:
    """A bin's `[bin.NAME.indium]` table, `{}` when it has none."""
    own = entry.get(entry.get("name", ""), {})
    return own.get("indium", {}) if isinstance(own, dict) else {}


def image_name(bin_name: str) -> str:
    return bin_name.removesuffix(NAME_SUFFIX)


def _check_path(where: str, path: str, problems: list[str]) -> None:
    p = PurePosixPath(path)
    if str(p.parent) not in IMAGE_DIRS or p.name in ("", ".", ".."):
        problems.append(f"{where}: '{path}' is not a file in "
                        f"{' or '.join(IMAGE_DIRS)}")


def plan_package(name: str, config: dict, problems: list[str]
                 ) -> tuple[list[Unit], list[Skipped]]:
    """The units and skips of one package's Harland bins."""
    default_dir, _compiler = package_rule(config)
    units: list[Unit] = []
    skipped: list[Skipped] = []
    for entry in config.get("bin", []):
        if entry.get("target_os") != TARGET_OS:
            continue
        bin_name = entry["name"]
        where = f"{name}: bin '{bin_name}'"
        rule = bin_rule(entry)
        if rule.get("ship", True) is False:
            reason = rule.get("reason", "").strip()
            if not reason:
                problems.append(f"{where}: ship = false needs a reason")
            skipped.append(Skipped(name, bin_name, reason))
            continue
        path = rule.get("install", f"{default_dir}/{image_name(bin_name)}")
        image_dir = str(PurePosixPath(path).parent)
        aliases = tuple(f"{image_dir}/{a}" for a in rule.get("aliases", []))
        for p in (path, *aliases):
            _check_path(where, p, problems)
        tier = rule.get("tier", package_tier(config))
        _check_tier(f"{where}: ", tier, problems)
        if tier == BASE_TIER and image_dir != BIN_DIR:
            problems.append(f"{where}: {path} is a test fixture: the builder image has no "
                            f"{TEST_DIR}")
        units.append(Unit(name, bin_name, path, aliases, tier))
    return units, skipped


def make_plan(root: Path) -> Plan:
    """The image's plan, or PlanError naming every problem."""
    problems: list[str] = []
    packages: list[Package] = []
    units: list[Unit] = []
    skipped: list[Skipped] = []
    for pkg_dir, config in workspace_packages(root):
        name = package_name(root, pkg_dir)
        default_dir, compiler = package_rule(config)
        _check_path(f"{name}: [indium] dir", f"{default_dir}/x", problems)
        if compiler not in ("", PIN_COMPILER):
            problems.append(f"{name}: [indium] compiler = '{compiler}': only "
                            f"'{PIN_COMPILER}' can be pinned")
        _check_tier(f"{name}: [indium] ", package_tier(config), problems)
        pkg_units, pkg_skipped = plan_package(name, config, problems)
        if pkg_units:
            packages.append(Package(name, compiler))
        units += pkg_units
        skipped += pkg_skipped
    owners: dict[str, Unit] = {}
    for u in units:
        for p in u.paths():
            first = owners.setdefault(p, u)
            if first is not u:
                problems.append(f"{p}: two owners, {first.package}:{first.bin} "
                                f"and {u.package}:{u.bin}")
    if problems:
        raise PlanError("\n".join(problems))
    return Plan(tuple(packages), tuple(units), tuple(skipped))


def plan_json(plan: Plan) -> str:
    return json.dumps({
        "packages": [{"name": p.name, "compiler": p.compiler} for p in plan.packages],
        "units": [{"package": u.package, "bin": u.bin, "path": u.path,
                   "aliases": list(u.aliases), "tier": u.tier} for u in plan.units],
        "skipped": [{"package": s.package, "bin": s.bin, "reason": s.reason}
                    for s in plan.skipped],
    }, indent=1)


# --- staging -----------------------------------------------------------------


@dataclass
class Stager:
    plan: Plan
    root: Path
    env: dict
    build: bool
    check: str

    def say(self, text: str) -> None:
        print(f"{phase.stamp(self.env, time.monotonic_ns())}{text}", flush=True)

    def pin_applies(self, pkg: Package) -> bool:
        """A pin stands in only for ritz0 (or no COMPILER); any ritz1
        compiler builds the package as itself."""
        return pkg.compiler != "" and self.env.get("COMPILER", "") in ("", "ritz0")

    def compiler_for(self, pkg: Package) -> tuple[str, str]:
        """The compiler `rz build` gets ("" for rz's default) and the one
        the staged manifests must name ("" when nothing is checked)."""
        if self.pin_applies(pkg):
            return pkg.compiler, pkg.compiler
        return self.env.get("COMPILER", ""), self.check

    def ritz1_make(self) -> list[str]:
        cmd = self.env.get("RITZ1_MAKE")
        if cmd:
            return shlex.split(cmd)
        return ["make", "-C", str(self.root / "projects" / "ritz"), PIN_MAKE_TARGET]

    def pkgs_root(self) -> Path:
        return Path(self.env.get("PKGS_ROOT", str(self.root / "projects")))

    def begin(self, packages: tuple[Package, ...]) -> int:
        """Start the build's clock, and bring ritz1 up to date when a pin of
        `packages` applies."""
        self.env["RZ_TIMING_ORIGIN"] = str(phase.origin(self.env, time.monotonic_ns()))
        if any(self.pin_applies(p) for p in packages):
            self.say(f"=== Bringing {PIN_COMPILER} up to date ===")
            if subprocess.run(self.ritz1_make(), env=self.env).returncode != 0:
                print(f"FAIL: {PIN_COMPILER} did not build", flush=True)
                return EXIT_FAIL
        return 0

    def rz(self) -> str:
        return self.env.get("RZ_CLI", str(self.root / "rz"))

    def heading(self, pkg: Package) -> str:
        compiler = self.compiler_for(pkg)[0]
        return (f"{phase.stamp(self.env, time.monotonic_ns())}"
                f"=== Building {pkg.name}{f' with {compiler}' if compiler else ''} ===")

    def build_command(self, pkg: Package, select: list[str]) -> tuple[str, ...]:
        """`rz build` for the bins of `pkg` that the `select` options name."""
        compiler = self.compiler_for(pkg)[0]
        return (self.rz(), "build", pkg.name,
                *(["--compiler", compiler] if compiler else []), *select)

    def whole_select(self, pkg: Package) -> list[str]:
        """The options that build every target of `pkg`, or only its named bins."""
        return ["--bin", ",".join(pkg.bins)] if pkg.bins else []

    def harland_select(self, pkg: Package) -> list[str]:
        """The options that build `pkg`'s planned Harland bins and no other."""
        return ["--target-os", TARGET_OS, *(["--bin", ",".join(pkg.bins)] if pkg.bins else [])]

    def verdict(self, name: str, rc: int) -> int:
        """This tool's status for a build of `name` that exited `rc`; a
        failure is reported."""
        if rc == EXIT_SETUP:
            print(f"SETUP ERROR: build of {name}: a toolchain binary is missing",
                  file=sys.stderr, flush=True)
            return EXIT_SETUP
        if rc != 0:
            print(f"FAIL: build of {name} failed", flush=True)
            return EXIT_FAIL
        return 0

    def prepare(self, packages: tuple[Package, ...]) -> int:
        """Have `./rz` rebuild itself and each compiler `packages` use where
        they are stale. Every command of it does that first, and two at once
        would write the same files."""
        for compiler in sorted({self.compiler_for(p)[0] for p in packages}):
            cmd = [self.rz(), "build", "--help"] + (["--compiler", compiler] if compiler else [])
            rc = subprocess.run(cmd, env=self.env, stdout=subprocess.DEVNULL).returncode
            if rc != 0:
                return self.verdict(f"rz and {compiler or 'its compiler'}", rc)
        return 0

    def build_all(self, extra: dict[str, tuple[str, ...]] | None = None) -> int:
        """Build every planned package's Harland bins, and each package
        `extra` names: whole, or only the bins it maps to."""
        extra = extra or {}
        planned = tuple(p for p in self.plan.packages if p.name not in extra)
        pins = {p.name: p.compiler for p in self.plan.packages}
        whole = tuple(Package(name, pins.get(name, ""), bins) for name, bins in extra.items())
        packages = whole + planned
        names = [p.name for p in packages]
        needs = build_needs(self.root, names)
        by_name = dict(zip(names, packages))
        # rz writes only a package's own build/, so an order buys nothing but
        # objects: a dependent takes from the store the modules a dependency
        # compiled, if the two build for the same target with the same
        # compiler. A package built whole (the kernel, a host tool) never does.
        way = {p.name: (p in whole, self.compiler_for(p)[0]) for p in packages}
        waits = {n: frozenset(d for d in needs[n] if not way[n][0] and way[d] == way[n])
                 for n in names}
        tasks = [package_pool.Task(
            p.name, self.build_command(p, self.whole_select(p) if p in whole
                                       else self.harland_select(p)),
            waits[p.name], source_bytes(_package_dir(self.root, p.name))) for p in packages]
        rcs: dict[str, int] = {}

        def ended(build: package_pool.Build) -> None:
            rcs[build.task.name] = self.verdict(build.task.name, build.rc)

        rc = self.begin(packages) or self.prepare(packages)
        if rc != 0:
            return rc
        began = time.monotonic_ns()
        try:
            builds = package_pool.run(tasks, self.env,
                                      lambda t: self.heading(by_name[t.name]), ended)
        except package_pool.CycleError as e:
            print(f"FAIL: packages depend on each other: {e}", flush=True)
            return EXIT_FAIL
        failed = [name for name in names if rcs[name] != 0]
        if failed:
            print(f"FAIL: {len(failed)} of {len(names)} packages: {', '.join(failed)}", flush=True)
            return EXIT_FAIL if EXIT_FAIL in rcs.values() else EXIT_SETUP
        times = [f"{b.task.name} {phase.seconds(b.nanos)}" for b in builds]
        log = [line.rstrip("\n") for b in builds for line in b.lines]
        for line in phase.summary("initramfs", times, log, time.monotonic_ns() - began):
            print(line)
        return 0

    def build_host(self, pkg: Package, bin_name: str) -> int:
        rc = self.begin((pkg,))
        if rc != 0:
            return rc
        print(self.heading(pkg), flush=True)
        cmd = self.build_command(pkg, ["--bin", bin_name])
        rc = self.verdict(pkg.name, subprocess.run(cmd, env=self.env).returncode)
        if rc != 0:
            return rc
        if not (self.pkgs_root() / pkg.name / "build" / "debug" / bin_name).is_file():
            print(f"FAIL: {pkg.name} built no {bin_name}")
            return EXIT_FAIL
        return 0

    def stage_all(self, out: dict[str, Path]) -> int:
        pkgs_root = self.pkgs_root()
        pins = {p.name: self.compiler_for(p)[1] for p in self.plan.packages}
        rc = 0
        for unit in self.plan.units:
            src = pkgs_root / unit.package / "build" / "debug" / f"{unit.bin}.elf"
            if not src.is_file():
                if not self.build:
                    print(f"note: {unit.package}: {unit.bin}.elf not built; not staged")
                    continue
                print(f"FAIL: {unit.package} built no {unit.bin}.elf")
                return EXIT_FAIL
            for path in unit.paths():
                p = PurePosixPath(path)
                if not stage_one(src, out[str(p.parent)] / f"{p.name}.elf", pins[unit.package],
                                 strip=str(p.parent) in STRIPPED_DIRS):
                    rc = EXIT_FAIL
        return rc


def manifest_compiler(path: Path) -> str:
    try:
        return json.loads(path.read_text()).get("compiler", "")
    except (OSError, ValueError):
        return ""


def stage_one(src: Path, dest: Path, want: str, strip: bool = False) -> bool:
    """Copy one ELF and its build manifest, the ELF without its symbol and
    line tables when `strip` (`src` keeps them); False (with a FAIL line)
    when the ELF is damaged, or `want` is set and the manifest does not
    name it."""
    if strip:
        try:
            dest.write_bytes(elf_strip.strip(src.read_bytes()))
        except elf_strip.StripError as e:
            print(f"FAIL: {src.name}: {e}")
            return False
    else:
        shutil.copyfile(src, dest)
    dest.chmod(0o755)
    manifest = Path(f"{src}.manifest.json")
    if manifest.is_file():
        shutil.copyfile(manifest, f"{dest}.manifest.json")
    if not want:
        return True
    if not manifest.is_file():
        print(f"FAIL: {src.name} has no build manifest ({manifest})")
        return False
    by = manifest_compiler(manifest)
    if by != want:
        print(f"FAIL: {src.name} was built by {by or 'an unknown compiler'}, not {want}")
        return False
    return True


USAGE = ("usage: indium_build.py plan [--json] [--tier base] | packages [--tier base] | "
         "stage [--tier base] [--no-build] [--check-compiler NAME] [--with PACKAGE[:BIN,...]]... "
         "<bin-dir> <test-dir> | "
         "stage --build-only [--tier base] [--with PACKAGE[:BIN,...]]... | host PACKAGE BIN | size TAR | "
         "contents TAR [mkinitramfs.py option]... | release check [--image builder] | release pack ...")


def usage() -> int:
    print(USAGE, file=sys.stderr)
    return EXIT_USAGE


def cmd_stage(plan: Plan, root: Path, args: list[str]) -> int:
    build, build_only, check, dirs = True, False, "", []
    extra: dict[str, tuple[str, ...]] = {}
    it = iter(args)
    for a in it:
        if a == "--no-build":
            build = False
        elif a == "--build-only":
            build_only = True
        elif a == "--with":
            name, colon, bins = next(it, "").partition(":")
            if not name or (colon and not bins):
                return usage()
            extra[name] = tuple(bins.split(",")) if bins else ()
        elif a == "--check-compiler":
            check = next(it, "")
            if not check:
                return usage()
        elif a.startswith("-"):
            return usage()
        else:
            dirs.append(Path(a))
    if build_only:
        if dirs or not build or check:
            return usage()
    elif len(dirs) != 2:
        return usage()
    elif dirs[0] == dirs[1]:
        print(f"FAIL: <bin-dir> and <test-dir> are the same: {dirs[0]}", file=sys.stderr)
        return EXIT_USAGE
    stager = Stager(plan, root, dict(os.environ), build, check)
    if build:
        rc = stager.build_all(extra)
        if rc != 0 or build_only:
            return rc
    for d in dirs:
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    return stager.stage_all({BIN_DIR: dirs[0], TEST_DIR: dirs[1]})


def cmd_host(plan: Plan, root: Path, args: list[str]) -> int:
    if len(args) != 2 or any(a.startswith("-") for a in args):
        return usage()
    name, bin_name = args
    pkg = next((p for p in plan.packages if p.name == name), None)
    if pkg is None:
        print(f"FAIL: {name} is not a package of the Indium plan", file=sys.stderr)
        return EXIT_FAIL
    return Stager(plan, root, dict(os.environ), build=True, check="").build_host(pkg, bin_name)


# --- the release -------------------------------------------------------------

RELEASE_DEV_ENV = "RELEASE_DEV"
RELEASE_COMPILER = "ritz1"
ARCH = "x86_64"
ZSTD_LEVEL = 19
MANIFEST_SCHEMA = 1

# The initramfs's layers (docs/DISTRIBUTION.md section 7.2), by image path:
# the first prefix that matches names an entry's layer; anything else is the
# dev-box layer. `test` is never in a release.
LAYER_PREFIXES = (
    ("test", ("test",)),
    ("src", ("src", "share/ritzlib")),
    ("bin", ("bin",)),
    ("base", ("etc", "tmp", "share/zoneinfo")),
)
DEVBOX_LAYER = "devbox"
# What only an image made on the machine that runs it may hold, and what to
# call it. The development signing chain (mkinitramfs.py --dev-keys) has a
# secret release key that signs anything its own root trusts; an account in
# the image is one password and one home key for every machine; a home's
# starter files may hold a token.
PRIVATE_PREFIXES = {
    "etc/keys/dev/": "the development signing chain",
    "etc/keys/dev-signer/": "the development signing chain",
    "etc/authd/": "an account store",
    "etc/skel/": "a home's starter files",
}
MIB = 1024 * 1024
# The UEFI loader, whose BOOT_FILE_MAX is the largest initramfs it reads.
LOADER_SRC = "projects/harland/boot/src/main.ritz"
# `size` lists this many directories and files, a directory being the first
# REPORT_DEPTH parts of a path: a package is /src/rz/projects/NAME.
REPORT_TOP = 10
REPORT_DEPTH = 4
# The directories mkinitramfs.py fills in every image, whatever its options.
PACKER_DIRS = ("bin", "etc", "tmp", "share/zoneinfo", "share/fonts")
SOURCE_ROOT = src_layer.IMAGE_ROOT.removeprefix("./")
RITZLIB_VIEW = src_layer.RITZLIB_VIEW.removeprefix("./")
BUILD_OUTPUT = re.compile(r".*\.(o|ll|bc|a|pyc|ritz\.sig)|build|\.build|\.git|__pycache__|"
                          r"worktrees|\.[\w-]*(cache|store)[\w-]*")
# `contents` names this many refused paths, then counts the rest.
REFUSED_SHOWN = 20


class ReleaseError(Exception):
    """The tree, or what was built from it, is not a release."""


# The compiler's own releases (projects/ritz/docs/RELEASE.md).
RITZ1_TAG_PREFIX = "ritz1-v"
# The QEMU launcher and its instructions, shipped beside the disk.
LAUNCHER = "indium-run"
INSTALL_DOC = "INSTALL.md"
# The two images a release can be: the full one, and the builder image
# (docs/DISTRIBUTION.md section 5.5), which ships FETCHER too.
FULL_IMAGE = "release"
BUILDER_IMAGE = "builder"
IMAGES = (FULL_IMAGE, BUILDER_IMAGE)
FETCHER = "indium-builder"
BUILDER_VERSION = re.compile(r"\d+\.\d+\.\d+-builder\.\d+")


def release_artifacts(version: str, image: str = FULL_IMAGE) -> tuple[str, ...]:
    """Every file in dist/indium-<version>/, in SHA256SUMS order."""
    img = f"indium-{version}-{ARCH}.img"
    return (img, f"{img}.zst", "BOOTX64.EFI", "kernel.elf", "initramfs.tar",
            LAUNCHER, INSTALL_DOC, *((FETCHER,) if image == BUILDER_IMAGE else ()),
            "manifest.json", "SHA256SUMS")


def _git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise ReleaseError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip()


def release_version(root: Path, env: dict, image: str = FULL_IMAGE) -> indium_version.Version:
    """The version of the release of `image` that `root`'s HEAD makes;
    ReleaseError when it makes none."""
    if indium_version.VERSION_ENV in env:
        raise ReleaseError(f"{indium_version.VERSION_ENV} is set: a release takes its "
                           f"version from its tag alone; unset it")
    if _git(root, "status", "--porcelain", "--untracked-files=normal"):
        raise ReleaseError("the tree is dirty: a release builds a committed tree "
                           "(git status lists the changes)")
    try:
        v = indium_version.compute(root, {})
    except indium_version.VersionError as e:
        raise ReleaseError(str(e)) from e
    if "-dev+" in v.version and env.get(RELEASE_DEV_ENV) != "1":
        raise ReleaseError(f"HEAD has no {indium_version.TAG_PREFIX}* tag "
                           f"({indium_version.TAG_PREFIX}X.Y.Z, decision R-D1): tag it, "
                           f"or set {RELEASE_DEV_ENV}=1 for a {v.version} build")
    if "-dev+" not in v.version:
        tagged = BUILDER_IMAGE if BUILDER_VERSION.fullmatch(v.version) else FULL_IMAGE
        if tagged != image:
            raise ReleaseError(f"{v.version} names a {tagged} image, not a {image} one "
                               f"(docs/RELEASE.md, \"The gold builder image\")")
    return v


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def layer_of(name: str) -> str:
    """The layer an initramfs entry belongs to, by its image path."""
    path = name.removeprefix("./").strip("/")
    for layer, prefixes in LAYER_PREFIXES:
        if any(path == p or path.startswith(p + "/") for p in prefixes):
            return layer
    return DEVBOX_LAYER


def _tar_bytes(member: tarfile.TarInfo) -> int:
    """What one entry takes in the tar: its header and its padded data."""
    data = member.size if member.isreg() else 0
    return tarfile.BLOCKSIZE + -(-data // tarfile.BLOCKSIZE) * tarfile.BLOCKSIZE


def initramfs_layers(tar_path: Path, v: indium_version.Version) -> dict:
    """{layer: {"entries", "bytes", "sha256"}} for a shipped initramfs; a
    layer's sha256 covers its entries' names, kinds and contents in order.
    ReleaseError for a /test entry, one of PRIVATE_PREFIXES or an
    /etc/os-release of another version."""
    layers: dict[str, dict] = {}
    digests: dict[str, "hashlib._Hash"] = {}
    os_release = None
    with tarfile.open(tar_path) as tar:
        for m in tar:
            layer = layer_of(m.name)
            if layer == "test":
                raise ReleaseError(f"{tar_path}: {m.name} is the test layer, "
                                   f"which a release never ships")
            path = m.name.removeprefix("./") + "/"
            for prefix, what in PRIVATE_PREFIXES.items():
                if path.startswith(prefix):
                    raise ReleaseError(f"{tar_path}: {m.name} is {what}, "
                                       f"which a release never ships")
            entry = layers.setdefault(layer, {"entries": 0, "bytes": 0})
            entry["entries"] += 1
            entry["bytes"] += _tar_bytes(m)
            h = digests.setdefault(layer, hashlib.sha256())
            h.update(f"{m.name}\0{m.type.decode()}\0{m.linkname}\0{m.mode:o}\0".encode())
            if m.isreg():
                data = tar.extractfile(m).read()
                h.update(data)
                if m.name.removeprefix("./") == "etc/os-release":
                    os_release = data.decode()
    if os_release != indium_version.os_release(v):
        raise ReleaseError(f"{tar_path}: /etc/os-release is not version {v.version}'s: "
                           f"rebuild the initramfs on this commit")
    for layer, entry in layers.items():
        entry["sha256"] = digests[layer].hexdigest()
    return dict(sorted(layers.items()))


def loader_file_limit(root: Path) -> int:
    """The largest boot file, in bytes, the loader in `root` reads."""
    text = (root / LOADER_SRC).read_text()
    m = re.search(r"^const BOOT_FILE_MAX: u64 = (0x[0-9A-Fa-f]+|\d+)$", text, re.M)
    if not m:
        raise ValueError(f"{LOADER_SRC} defines no BOOT_FILE_MAX")
    return int(m.group(1), 0)


def cmd_size(root: Path, args: list[str]) -> int:
    if len(args) != 1:
        return usage()
    tar_path = Path(args[0])
    layers: Counter[str] = Counter()
    dirs: Counter[str] = Counter()
    files: Counter[str] = Counter()
    with tarfile.open(tar_path) as tar:
        for m in tar:
            layers[layer_of(m.name)] += _tar_bytes(m)
            if not m.isdir():
                path = m.name.removeprefix("./")
                files[path] = _tar_bytes(m)
                dirs["/".join(path.split("/")[:-1][:REPORT_DEPTH])] += _tar_bytes(m)
    size, limit = tar_path.stat().st_size, loader_file_limit(root)
    parts = ", ".join(f"{name} {n / MIB:.1f}"
                      for name, n in layers.most_common())
    print(f"{tar_path.name}: {size / MIB:.1f} MiB ({parts})")
    if size > limit:
        print(f"FAIL: {tar_path}: {size - limit} bytes over the {limit / MIB:.1f} MiB "
              f"the UEFI loader reads (BOOT_FILE_MAX, {LOADER_SRC})", file=sys.stderr)
        return EXIT_FAIL
    print(f"{tar_path.name}: headroom {limit - size} bytes ({(limit - size) / MIB:.1f} MiB) "
          f"under the {limit / MIB:.1f} MiB the UEFI loader reads")
    for title, sizes in (("directories", dirs), ("files", files)):
        print(f"largest {title}:")
        for path, n in sizes.most_common(REPORT_TOP):
            print(f"{n / MIB:8.1f} MiB  /{path}")
    return 0


def shipped_source(root: Path) -> list[src_layer.Tracked]:
    """The files of the tree at `root` that its source layer ships."""
    exclude = root / "projects" / "indium" / src_layer.DEFAULT_EXCLUDE.name
    return src_layer.tracked(root, src_layer.read_exclude(exclude))


def _with_parents(paths: Iterable[str]) -> frozenset[str]:
    """`paths` and every directory above one."""
    found: set[str] = set()
    for path in paths:
        while path and path not in found:
            found.add(path)
            path = path.rpartition("/")[0]
    return frozenset(found)


@dataclass(frozen=True)
class Recipe:
    """What an image was asked to hold, as paths with no leading slash."""
    files: frozenset[str]       # each --file
    dirs: frozenset[str]        # the trees that may hold any file but build output
    source: frozenset[str]      # the source layer's paths and their parents

    def refuses(self, path: str, parents: frozenset[str]) -> str | None:
        """Why the image may not hold `path`, whose own parents it may."""
        if path in self.files or path in parents:
            return None
        if path.startswith((f"{SOURCE_ROOT}/", f"{RITZLIB_VIEW}/")) and self.source:
            return None if path in self.source else "not a file the source layer ships"
        if BUILD_OUTPUT.fullmatch(path.rpartition("/")[2]):
            return "build output"
        if any(path.startswith(f"{d}/") for d in self.dirs):
            return None
        return "outside every directory the recipe names"


def image_recipe(root: Path, args: list[str]) -> Recipe:
    """The recipe in mkinitramfs.py's options `args`; ValueError for one
    this does not know. A --layer is the source layer of the tree at `root`."""
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
    for flag in ("--file", "--dir", "--layer"):
        parser.add_argument(flag, action="append", default=[])
    for flag in ("--test-dir", "--dev-keys"):
        parser.add_argument(flag)
    try:
        got, unknown = parser.parse_known_args(args)
    except argparse.ArgumentError as e:
        raise ValueError(str(e)) from e
    if unknown:
        raise ValueError(f"unknown recipe option: {' '.join(unknown)}")

    def dests(specs: list[str]) -> list[str]:
        return [spec.partition(":")[2].strip("/") for spec in specs]

    source: list[str] = []
    if got.layer:
        rels = [f.rel for f in shipped_source(root)]
        source = [f"{SOURCE_ROOT}/{rel}"
                  for rel in (*rels, src_layer.MANIFEST, src_layer.SOURCE_COMMIT)]
        source += [RITZLIB_VIEW + rel.removeprefix(src_layer.RITZLIB) for rel in rels
                   if rel.startswith(f"{src_layer.RITZLIB}/")]
    return Recipe(frozenset(dests(got.file)),
                  frozenset((*PACKER_DIRS, *dests(got.dir), *(["test"] if got.test_dir else []))),
                  _with_parents(source))


def refused_entries(names: Iterable[str], recipe: Recipe) -> dict[str, str]:
    """Each path among `names` that `recipe` did not ask for, and why. A
    refused directory stands for everything below it."""
    parents = _with_parents((*recipe.files, *recipe.dirs)) | recipe.source
    allowed: set[str] = set()
    refused: dict[str, str] = {}
    for name in names:
        path = ""
        for part in name.removeprefix("./").strip("/").split("/"):
            path = f"{path}/{part}" if path else part
            if path in allowed:
                continue
            if path in refused:
                break
            why = recipe.refuses(path, parents)
            if why:
                refused[path] = why
                break
            allowed.add(path)
    return refused


def cmd_contents(root: Path, args: list[str]) -> int:
    if not args:
        return usage()
    tar_path = Path(args[0])
    try:
        recipe = image_recipe(root, args[1:])
    except (ValueError, src_layer.StageError) as e:
        print(f"FAIL: {tar_path}: {e}", file=sys.stderr)
        return EXIT_FAIL
    with tarfile.open(tar_path) as tar:
        names = [m.name for m in tar]
    refused = sorted(refused_entries(names, recipe).items())
    if not refused:
        print(f"{tar_path.name}: {len(names)} entries, all from the recipe")
        return 0
    print(f"FAIL: {tar_path} holds what its recipe did not ask for:", file=sys.stderr)
    for path, why in refused[:REFUSED_SHOWN]:
        print(f"  /{path}: {why}", file=sys.stderr)
    if len(refused) > REFUSED_SHOWN:
        print(f"  and {len(refused) - REFUSED_SHOWN} more", file=sys.stderr)
    return EXIT_FAIL


def ritz1_release(root: Path, seeds: Path, commit: str) -> str | None:
    """The ritz1 release cut from `commit`, or None: its newest `ritz1-v*`
    tag, else its line in projects/ritz/release/seeds, which lands on main
    only after the tag's own build."""
    tags = _git(root, "tag", "--points-at", commit, "--list", f"{RITZ1_TAG_PREFIX}*",
                "--sort=-version:refname").splitlines()
    if tags:
        return tags[0]
    if not seeds.exists():
        return None
    for line in seeds.read_text().splitlines():
        fields = line.split("#", 1)[0].split()
        if len(fields) >= 5 and fields[0] == "release" and fields[4] == commit:
            return fields[1]
    return None


def compress(src: Path, dest: Path) -> None:
    """`src` as zstd at ZSTD_LEVEL on one thread, which zstd keeps
    byte-identical from run to run; a frame carries no name or time."""
    zstd = shutil.which("zstd")
    if zstd is None:
        raise ReleaseError("zstd not found on PATH")
    with open(dest, "wb") as out:
        subprocess.run([zstd, "-q", f"-{ZSTD_LEVEL}", "-T1", "--no-progress", "-c", str(src)],
                       stdout=out, check=True)


@dataclass(frozen=True)
class ReleaseInputs:
    efi: Path
    kernel: Path
    initramfs: Path
    cmdline: str
    plan: Path
    compiler: str
    compiler_bin: Path
    toolchain_key: str
    seeds: Path
    launcher: Path
    install: Path
    image: str = FULL_IMAGE
    fetcher: Path | None = None     # the builder image's FETCHER


def pack_release(root: Path, dist: Path, inputs: ReleaseInputs, env: dict) -> Path:
    """Write dist/indium-<version>/ and return it. Nothing is left behind
    on a failure; an earlier dist for the same version is replaced whole."""
    # Here, not at the top: the disk packer reaches into harland's tree,
    # which `plan` and `stage` never need.
    import mkec2disk
    v = release_version(root, env, inputs.image)
    if inputs.compiler != RELEASE_COMPILER:
        raise ReleaseError(f"a release is built with {RELEASE_COMPILER}, not {inputs.compiler}")
    if (inputs.fetcher is not None) != (inputs.image == BUILDER_IMAGE):
        raise ReleaseError(f"the builder image, and no other, ships {FETCHER} (--fetcher)")
    names = release_artifacts(v.version, inputs.image)
    img_name, zst_name = names[0], names[1]
    out = dist / f"indium-{v.version}"
    work = dist / f".indium-{v.version}.tmp"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        layers = initramfs_layers(inputs.initramfs, v)
        loose = [(inputs.efi, "BOOTX64.EFI"), (inputs.kernel, "kernel.elf"),
                 (inputs.initramfs, "initramfs.tar"), (inputs.launcher, LAUNCHER),
                 (inputs.install, INSTALL_DOC)]
        if inputs.fetcher is not None:
            loose.append((inputs.fetcher, FETCHER))
        for src, name in loose:
            shutil.copyfile(src, work / name)
            if name in (LAUNCHER, FETCHER):
                (work / name).chmod(0o755)
        mkec2disk.build_release(work / img_name, work / "BOOTX64.EFI", work / "kernel.elf",
                                work / "initramfs.tar", inputs.cmdline, v.version)
        compress(work / img_name, work / zst_name)
        files = [{"name": n, "sha256": sha256_file(work / n), "size": (work / n).stat().st_size}
                 for n in names if n not in ("manifest.json", "SHA256SUMS")]
        commit = _git(root, "rev-parse", "HEAD")
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "version": v.version,
            "version_id": v.version_id,
            "build_id": v.build_id,
            "build_time": v.built,
            "commit": commit,
            "arch": ARCH,
            "image": inputs.image,
            "compiler": {"name": inputs.compiler, "sha256": sha256_file(inputs.compiler_bin)},
            "toolchain_key": inputs.toolchain_key,
            "ritz1_release": ritz1_release(root, inputs.seeds, commit),
            "cmdline": inputs.cmdline,
            "files": files,
            "layers": layers,
            "plan": json.loads(inputs.plan.read_text()),
        }
        (work / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
        sums = "".join(f"{sha256_file(work / n)}  {n}\n" for n in names if n != "SHA256SUMS")
        (work / "SHA256SUMS").write_text(sums)
        shutil.rmtree(out, ignore_errors=True)
        work.replace(out)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return out


def _release_args(args: list[str]) -> dict[str, str] | None:
    want = {"--dist", "--efi", "--kernel", "--initramfs", "--cmdline", "--plan",
            "--compiler", "--compiler-bin", "--toolchain-key", "--seeds", "--launcher",
            "--install", "--image", "--fetcher"}
    got: dict[str, str] = {}
    it = iter(args)
    for a in it:
        value = next(it, None)
        if a not in want or a in got or value is None:
            return None
        got[a] = value
    return got


def cmd_release(root: Path, args: list[str]) -> int:
    env = dict(os.environ)
    try:
        if args[:1] == ["check"]:
            if args[1:] not in ([], ["--image", BUILDER_IMAGE]):
                return usage()
            print(release_version(root, env, args[2] if args[1:] else FULL_IMAGE).version)
            return 0
        if not args or args[0] != "pack":
            return usage()
        got = _release_args(args[1:])
        required = {"--dist", "--efi", "--kernel", "--initramfs", "--cmdline", "--plan",
                    "--compiler", "--compiler-bin", "--toolchain-key", "--launcher",
                    "--install"}
        if got is None or not required <= got.keys():
            return usage()
        image = got.get("--image", FULL_IMAGE)
        if image not in IMAGES:
            return usage()
        fetcher = Path(got["--fetcher"]) if "--fetcher" in got else None
        seeds = got.get("--seeds", str(root / "projects" / "ritz" / "release" / "seeds"))
        inputs = ReleaseInputs(Path(got["--efi"]), Path(got["--kernel"]),
                               Path(got["--initramfs"]), got["--cmdline"],
                               Path(got["--plan"]), got["--compiler"],
                               Path(got["--compiler-bin"]), got["--toolchain-key"],
                               Path(seeds), Path(got["--launcher"]), Path(got["--install"]),
                               image, fetcher)
        out = pack_release(root, Path(got["--dist"]), inputs, env)
    except (ReleaseError, OSError, subprocess.CalledProcessError, tarfile.TarError) as e:
        print(f"FAIL: release: {e}", file=sys.stderr)
        return EXIT_FAIL
    print(f"release: {out}")
    print((out / "SHA256SUMS").read_text(), end="")
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        return usage()
    root = Path(os.environ.get("INDIUM_WORKSPACE", default_workspace()))
    if argv[0] == "release":
        return cmd_release(root, argv[1:])
    if argv[0] == "size":
        return cmd_size(root, argv[1:])
    if argv[0] == "contents":
        return cmd_contents(root, argv[1:])
    try:
        plan = make_plan(root)
    except PlanError as e:
        print(f"FAIL: the Indium plan:\n{e}", file=sys.stderr)
        return EXIT_FAIL
    cmd, rest = argv[0], argv[1:]
    if cmd in ("plan", "packages", "stage") and "--tier" in rest:
        at = rest.index("--tier")
        if rest[at + 1:at + 2] != [BASE_TIER]:
            return usage()
        rest = rest[:at] + rest[at + 2:]
        plan = plan.for_tier(BASE_TIER)
    if cmd == "plan" and rest in ([], ["--json"]):
        if rest:
            print(plan_json(plan))
        else:
            for u in plan.units:
                for p in u.paths():
                    print(f"{p} {u.package} {u.bin}")
        return 0
    if cmd == "packages" and not rest:
        for p in plan.packages:
            print(p.name)
        return 0
    if cmd == "stage":
        return cmd_stage(plan, root, rest)
    if cmd == "host":
        return cmd_host(plan, root, rest)
    return usage()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
