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

The scan covers every package the workspace rz.toml's `members` match. A
package under `[workspace.exclude]` is scanned only if it has an `[indium]`
table. Two units resolving to one path, an image path outside /bin and
/test, or `ship = false` without a reason is a plan error: nothing is built
or staged.

  indium_build.py plan [--json]   the plan: `PATH PACKAGE BIN` per image path
  indium_build.py packages        each package the plan builds, one per line
  indium_build.py stage [--no-build] [--check-compiler NAME] <bin-dir> <test-dir>
                                  build every planned package's Harland
                                  bins with `rz build --target-os harland`,
                                  then copy each planned ELF (and its build
                                  manifest) into <bin-dir> (/bin) or
                                  <test-dir> (/test); both are emptied first
  indium_build.py stage --build-only
                                  build, stage nothing

  --no-build       stage what is already built; a package with nothing
                   built is skipped with a note instead of failing
  --check-compiler NAME
                   every staged ELF's manifest must name NAME, or the
                   package's applied `[indium] compiler`; an applied pin is
                   checked always

Whenever a pin applies, ritz1 is brought up to date first, once.

Environment: COMPILER, the compiler for packages without an applied pin
(unset: rz's default); INDIUM_WORKSPACE (default: the repository holding
this file), the workspace whose rz.toml is scanned; RZ_CLI (default
<workspace>/rz); PKGS_ROOT (default <workspace>/projects), where each
package's build/debug is read; RITZ1_MAKE (default `make -C
<workspace>/projects/ritz ritz1-bootstrap`, which builds ritz1_bootstrap and
then ritz1 with it); RZ_TIMING_ORIGIN and RZ_TIMING
(tools/phase.py).

Exit: 0 done; 1 a plan error, a failed build, a missing ELF or a manifest
naming the wrong compiler; 2 usage; 3 a toolchain binary is missing (a
SETUP ERROR, from `rz build`).

Standard library only.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

try:
    import tomllib
except ImportError:  # Python < 3.11
    import tomli as tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import phase  # noqa: E402

TARGET_OS = "harland"
NAME_SUFFIX = ".harland"
BIN_DIR = "/bin"
TEST_DIR = "/test"
IMAGE_DIRS = (BIN_DIR, TEST_DIR)
PIN_COMPILER = "ritz1"
PIN_MAKE_TARGET = "ritz1-bootstrap"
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


@dataclass(frozen=True)
class Plan:
    packages: tuple[Package, ...]
    units: tuple[Unit, ...]
    skipped: tuple[Skipped, ...]

    def by_path(self) -> dict[str, Unit]:
        return {p: u for u in self.units for p in u.paths()}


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


def package_rule(config: dict) -> tuple[str, str]:
    """The package's `[indium]` table: its default directory and its
    compiler pin ("" when none)."""
    table = config.get("indium", {})
    return table.get("dir", BIN_DIR), table.get("compiler", "")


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
        units.append(Unit(name, bin_name, path, aliases))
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
                   "aliases": list(u.aliases)} for u in plan.units],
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

    def build_all(self) -> int:
        self.env["RZ_TIMING_ORIGIN"] = str(phase.origin(self.env, time.monotonic_ns()))
        compilers = [self.compiler_for(p)[0] for p in self.plan.packages]
        if any(self.pin_applies(p) for p in self.plan.packages):
            self.say(f"=== Bringing {PIN_COMPILER} up to date ===")
            if subprocess.run(self.ritz1_make(), env=self.env).returncode != 0:
                print(f"FAIL: {PIN_COMPILER} did not build", flush=True)
                return EXIT_FAIL
        rz = self.env.get("RZ_CLI", str(self.root / "rz"))
        times: list[str] = []
        log: list[str] = []
        for pkg, compiler in zip(self.plan.packages, compilers):
            self.say(f"=== Building {pkg.name}{f' with {compiler}' if compiler else ''} ===")
            began = time.monotonic_ns()
            cmd = ([rz, "build", pkg.name] + (["--compiler", compiler] if compiler else [])
                   + ["--target-os", TARGET_OS])
            proc = subprocess.Popen(cmd, env=self.env, stdout=subprocess.PIPE, text=True)
            for line in proc.stdout:
                sys.stdout.write(line)
                log.append(line.rstrip("\n"))
            sys.stdout.flush()
            rc = proc.wait()
            times.append(f"{pkg.name} {phase.seconds(time.monotonic_ns() - began)}")
            if rc == EXIT_SETUP:
                print(f"SETUP ERROR: build of {pkg.name}: a toolchain binary is missing",
                      file=sys.stderr, flush=True)
                return EXIT_SETUP
            if rc != 0:
                print(f"FAIL: build of {pkg.name} failed", flush=True)
                return EXIT_FAIL
        for line in phase.summary("initramfs", times, log):
            print(line)
        return 0

    def stage_all(self, out: dict[str, Path]) -> int:
        pkgs_root = Path(self.env.get("PKGS_ROOT", str(self.root / "projects")))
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
                if not stage_one(src, out[str(p.parent)] / f"{p.name}.elf", pins[unit.package]):
                    rc = EXIT_FAIL
        return rc


def manifest_compiler(path: Path) -> str:
    try:
        return json.loads(path.read_text()).get("compiler", "")
    except (OSError, ValueError):
        return ""


def stage_one(src: Path, dest: Path, want: str) -> bool:
    """Copy one ELF and its build manifest; False (with a FAIL line) when
    `want` is set and the manifest does not name it."""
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


USAGE = ("usage: indium_build.py plan [--json] | packages | "
         "stage [--no-build] [--check-compiler NAME] <bin-dir> <test-dir> | "
         "stage --build-only")


def usage() -> int:
    print(USAGE, file=sys.stderr)
    return EXIT_USAGE


def cmd_stage(plan: Plan, root: Path, args: list[str]) -> int:
    build, build_only, check, dirs = True, False, "", []
    it = iter(args)
    for a in it:
        if a == "--no-build":
            build = False
        elif a == "--build-only":
            build_only = True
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
        rc = stager.build_all()
        if rc != 0 or build_only:
            return rc
    for d in dirs:
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    return stager.stage_all({BIN_DIR: dirs[0], TEST_DIR: dirs[1]})


def main(argv: list[str]) -> int:
    if not argv:
        return usage()
    root = Path(os.environ.get("INDIUM_WORKSPACE", default_workspace()))
    try:
        plan = make_plan(root)
    except PlanError as e:
        print(f"FAIL: the Indium plan:\n{e}", file=sys.stderr)
        return EXIT_FAIL
    cmd, rest = argv[0], argv[1:]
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
    return usage()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
