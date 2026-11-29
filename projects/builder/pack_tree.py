#!/usr/bin/env python3
"""Pack the staged ritzlib and ritzunit in place (AGAST #4867).

    python3 projects/builder/pack_tree.py <stage> [--compiler ritz1_selfhosted]

docs/PACKAGES.md §5 "Consumers". The Dockerfile's bootstrap stage runs this
on stage_tree.py's output, with the image's own ritz1_selfhosted, so every
container links ritzlib's and ritzunit's prebuilt archives instead of
compiling both again on a cold CAS. In dependency order, each package in
PACKED is:

1. packed (`packages.py pack`: its [[lib]] module set, ritz.toml with path
   dependencies rewritten to versions, the marker, one lib<name>.a per
   profile: hosted, and for ritzlib the Harland user programs'),
2. installed under `<stage>/packages` (the image's RITZ_PACKAGES), which
   checks every source, archive and member hash,
3. moved to its usual path, replacing the staged source tree, and the
   install directory made a relative link to it.

Step 3 is what lets the in-tree `ritz.toml`s keep naming `../ritz/ritzlib`:
a path dependency whose directory holds the marker is a package
(PACKAGES.md §2). The link is for ritzunit's packed `ritz.toml`, which names
ritzlib by version: both reach one tree, so a module has one real path.

The staged tree is replaced whole: anything under the old one that is not
in the package goes (ritzunit's `inventory` demo package and `examples/`),
because a file below the marker would be named as one of the package's
modules (cas.file_anchor). A packed package's version has no `+g<sha>`: the
image's tree has no .git. The source_sha256 the marker and ritzunit's
dependency record is what tells two packs apart.

`--compiler` and the driver (the `projects/ritz` whose packages.py packs)
must be the ones that build in the image, or no stamp matches: the compiler
fingerprint covers the driver files (cache.RITZ0_DRIVER_FILES). The default
driver is the stage's own. So must the producers (stage_producers): pack
runs with the rllvm and razm it stages, which the image then names. The
Dockerfile runs this with the system python3, which has no llvmlite, so
producers.tool_compiler() builds them with ritz1_selfhosted, as a container
did.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

# Dependency order: ritzunit is packed against the packed ritzlib. Each with
# its profiles (packages.PROFILES): ritzlib also for the Harland user
# programs the image builds (buddhafinger's Harland ELFs, indium's and
# prism's); ritzunit is linked into hosted test binaries only.
PACKED = {
    "projects/ritz/ritzlib": ["hosted", "harland-user"],
    "projects/ritzunit": ["hosted"],
}

# Under the stage, so the image's /rz/packages: RITZ_PACKAGES in the
# Dockerfile's runtime stage.
PACKAGES_DIR = "packages"

# rllvm, razm and rld (#4812), built once here: the image's RITZ_RLLVM,
# RITZ_RAZM and RITZ_RLD
# (/rz/producers/<tool>). An object's CAS key holds its producer's sha256
# (producers.obj_identity), so a harland-user archive's stamp holds in a
# container only if the container runs the rllvm pack ran; and a container
# no longer builds both on every cold start.
PRODUCERS_DIR = "producers"
PRODUCERS = ("rllvm", "razm", "rld")

_TOOL_PATHS = "import producers\nfor t in {tools!r}:\n    print(producers.tool(t))\n"


def stage_producers(stage: Path, driver: Path, env: dict) -> dict:
    """Build (or find current) rllvm and razm through the driver's
    producers.tool, as a build there would, and copy each binary to
    `<stage>/producers/`; RITZ_RLLVM / RITZ_RAZM naming the copies. The
    binary only: without its manifest, nothing in the key names the
    directory it was built in (producers._razm_lib_sha)."""
    r = subprocess.run([sys.executable, "-c", _TOOL_PATHS.format(tools=PRODUCERS)],
                       env=dict(env, PYTHONPATH=str(driver)), cwd=driver,
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"pack_tree: building {' and '.join(PRODUCERS)} failed:\n{r.stderr}")
    out = stage / PRODUCERS_DIR
    out.mkdir(exist_ok=True)
    named = {}
    for tool, built in zip(PRODUCERS, r.stdout.split()):
        shutil.copyfile(built, out / tool)
        (out / tool).chmod(0o755)
        named[f"RITZ_{tool.upper()}"] = str(out / tool)
    return named


def _package_name(tree: Path) -> str:
    return tomllib.loads((tree / "ritz.toml").read_text())["package"]["name"]


def pack_tree(stage: Path, *, compiler: str, driver: Path | None = None,
              env: dict | None = None) -> list[tuple[str, str, str]]:
    """Pack every PACKED tree under `stage` in place; (name, version,
    stage-relative path) of each, in order. Exits naming the first package
    that is not staged or does not pack."""
    stage = Path(stage).resolve()
    driver = Path(driver).resolve() if driver else stage / "projects" / "ritz"
    missing = [rel for rel in PACKED if not (stage / rel / "ritz.toml").is_file()]
    if missing:
        sys.exit(f"pack_tree: {', '.join(missing)}: not staged under {stage}")
    root = stage / PACKAGES_DIR
    base = dict(os.environ if env is None else env)
    left_before = _leftovers(stage)
    # In the caller's environment, as any build there would build them.
    tools = stage_producers(stage, driver, base)
    env = dict(base, **tools, RITZ_PACKAGES=str(root),
               RITZ_PATH=str(stage / "projects" / "ritz"))
    packages_py = [sys.executable, str(driver / "packages.py")]
    done = []
    with tempfile.TemporaryDirectory(prefix="pack-tree-") as tmp:
        for rel, profiles in PACKED.items():
            tree = stage / rel
            name = _package_name(tree)
            tarball = Path(tmp) / f"{name}.tar.gz"
            pack = ["pack", str(tree), "--compiler", compiler, "-o", str(tarball)]
            pack += [arg for p in profiles for arg in ("--profile", p)]
            for argv in (pack, ["install", str(tarball)]):
                r = subprocess.run([*packages_py, *argv], env=env, cwd=stage)
                if r.returncode != 0:
                    sys.exit(f"pack_tree: {argv[0]} {rel} failed (exit {r.returncode})")
            [installed] = (root / name).iterdir()
            shutil.rmtree(tree)
            os.replace(installed, tree)
            installed.symlink_to(os.path.relpath(tree, installed.parent))
            done.append((name, installed.name, rel))
            print(f"  {rel}: {name} {installed.name}, packed by {compiler} "
                  f"({', '.join(profiles)})")
    # What packing and building the producers left in the stage (the
    # driver's build/producers and build caches, rllvm's and razm's build
    # trees, Python's bytecode) does not ship: test.sh's stray check.
    for d in sorted(_leftovers(stage) - left_before):
        shutil.rmtree(d, ignore_errors=True)
    return done


def _leftovers(stage: Path) -> set:
    """Every build tree, build cache and bytecode directory under `stage`."""
    return {p for p in stage.rglob("*") if p.is_dir() and not p.is_symlink()
            and (p.name in ("build", "__pycache__") or p.name.startswith(".ritz-cache"))}


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("stage")
    p.add_argument("--compiler", default="ritz1_selfhosted",
                   choices=["ritz0", "ritz1_bootstrap", "ritz1_selfhosted"])
    args = p.parse_args(argv)
    pack_tree(Path(args.stage), compiler=args.compiler)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
