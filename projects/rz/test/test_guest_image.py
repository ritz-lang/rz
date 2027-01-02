"""The guest's build of an app that imports the image's libraries undeclared.

Stages an image root the way Indium lays one out (/bin's compiler, assembler
and linker, /lib's start object and linker script, /share/ritzlib, and the
monorepo at /src/rz), writes the package `rz new weather` makes on the dev
box with the main steven's harland-app skill teaches, which fetches a URL
through grab and libnet, neither of which its manifest names, and builds it with `rz build --image-root`: the
same plan the guest runs.

Then two packages that name one /share/ritzlib by different import search
paths build in turn on one empty object store: the second links only if the
store's key tells the first's objects from its own.

Last, `rz package` on this checkout: the program it packs is the one the
guest's plan builds from a copy of the package in another workspace.

    python3 test/test_guest_image.py path/to/rz

Exit 0 when every program links and the packed one is the guest's, 1 when not, and 77 (skip) when a
host tool the image needs has not been built.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKIP = 77
ROOT = Path(__file__).resolve().parents[3]
PROJECTS = ROOT / "projects"
sys.path.insert(0, str(PROJECTS / "indium" / "tools"))
import elf_strip  # noqa: E402
import rzpkg  # noqa: E402

# A package of one Harland program that names no dependency.
PACKED = "rzsh"

# The image's file, and the host build product it is.
IMAGE = {
    "bin/ritz1": PROJECTS / "ritz/ritz1/build/ritz1",
    "bin/rllvm": PROJECTS / "rllvm/build/debug/rllvm",
    "bin/rld": PROJECTS / "rld/build/debug/rld",
    "lib/ritz_start.o": PROJECTS / "ritz/runtime/ritz_start.harland.x86_64.o",
    "lib/linker_pie.ld": PROJECTS / "ritz/runtime/harland/linker_pie.ld",
    "share/ritzlib": PROJECTS / "ritz/ritzlib",
    "src/rz": ROOT,
}

# The program the image teaches: steven's harland-app skill, the weather app
# a session on Indium writes. Building it here keeps the skill compiling.
SKILL = PROJECTS / "steven/share/skills/harland-app/SKILL.md"


def app_source() -> str | None:
    """The skill's ritz block, or None when it has none."""
    m = re.search(r"```ritz\n(.*?)```", SKILL.read_text(), re.S)
    return m.group(1) if m else None


# A program whose objects call methods of ritzlib's String, a type private to
# its file: their symbols carry the file's path below the search entry.
STRING_APP = """import ritzlib.io { prints }
import ritzlib.string { String, string_from }

pub fn main() -> i32
    let s: String = string_from("hello")
    prints(s.as_view())
    0
"""


def manifest(name: str, ritzlib: Path | None) -> str:
    """The Harland manifest `rz new <name>` writes, its ritzlib dependency at
    `ritzlib`, or with no dependency when None."""
    dependency = f"\n[dependencies]\nritzlib = {{ path = \"{ritzlib}\" }}\n" if ritzlib else ""
    return (
        "[package]\n"
        f"name = \"{name}\"\n"
        "version = \"0.1.0\"\n"
        "\n"
        "sources = [\"src\"]\n"
        "\n"
        "[[bin]]\n"
        f"name = \"{name}\"\n"
        "entry = \"main::main\"\n"
        "target = \"x86_64-unknown-none\"\n"
        "target_os = \"harland\"\n"
        "freestanding = true\n"
        "link_runtime = true\n"
        + dependency)


def stage(image: Path) -> None:
    for rel, target in IMAGE.items():
        link = image / rel
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)


def build(rz: Path, image: Path, app: Path, manifest_text: str, source: str,
          store: Path | None = None) -> bool:
    """Write the package `app` and build it on `image`, through the object
    store at `store` when given. False, saying why, when it does not link."""
    (app / "src").mkdir(parents=True)
    (app / "ritz.toml").write_text(manifest_text)
    (app / "src" / "main.ritz").write_text(source)
    env = {k: v for k, v in os.environ.items() if k != "RITZ_PATH"}
    if store is not None:
        env["RITZ_CACHE_DIR"] = str(store)
    run = subprocess.run(
        [str(rz), "build", "--image-root", str(image)],
        cwd=app, env=env, capture_output=True, text=True, timeout=1200)
    program = app / "build" / "debug" / app.name
    if run.returncode != 0 or not program.is_file():
        print(f"FAIL: rz build --image-root exited {run.returncode} for {app.name}")
        print(run.stdout[-4000:])
        print(run.stderr[-4000:])
        return False
    with program.open("rb") as f:
        if f.read(4) != b"\x7fELF":
            print(f"FAIL: {program} is not an ELF")
            return False
    return True


def second_package_links(rz: Path, tmp: Path) -> bool:
    """Build a package that depends on /share/ritzlib, as `rz new` writes it,
    then one that names no dependency, on one store. ritzlib is a copy: the
    checkout's is named by its repository whatever the search path."""
    image = tmp / "shared-img"
    stage(image)
    ritzlib = image / "share" / "ritzlib"
    ritzlib.unlink()
    shutil.copytree(IMAGE["share/ritzlib"], ritzlib)
    store = tmp / "store"
    return (build(rz, image, tmp / "declares", manifest("declares", ritzlib), STRING_APP, store)
            and build(rz, image, tmp / "plain", manifest("plain", None), STRING_APP, store))


def package_is_the_guests(rz: Path, image: Path, tmp: Path) -> bool:
    """`rz package` of PACKED here, against the release the guest's plan
    makes of a copy of it, each on an object store of its own."""
    workspace = tmp / "elsewhere"
    copy = workspace / "projects" / PACKED
    shutil.copytree(PROJECTS / PACKED, copy, ignore=shutil.ignore_patterns("build"))
    shutil.copy(ROOT / "rz.toml", workspace)
    out = tmp / "packed"
    env = {k: v for k, v in os.environ.items() if k != "RITZ_PATH"}
    for store, cwd, argv in (
            ("guest", workspace, ["build", "--image-root", str(image), f"projects/{PACKED}",
                                  "--bin", PACKED, "--release"]),
            ("linux", ROOT, ["package", f"projects/{PACKED}", "-o", str(out)])):
        run = subprocess.run([str(rz), *argv], cwd=cwd, capture_output=True, text=True,
                             env={**env, "RITZ_CACHE_DIR": str(tmp / store)}, timeout=1200)
        if run.returncode != 0:
            print(f"FAIL: rz {' '.join(argv)} exited {run.returncode}")
            print(run.stdout[-4000:])
            print(run.stderr[-4000:])
            return False
    package = rzpkg.unpack(next(out.glob(f"*{rzpkg.SUFFIX}")).read_bytes())
    packed = next(f.data for f in package.files if f.path == f"/bin/{PACKED}")
    guest = elf_strip.strip((copy / "build" / "release" / PACKED).read_bytes())
    if packed != guest:
        print(f"FAIL: rz package's {PACKED} is {len(packed)} bytes, "
              f"not the guest's {len(guest)}, or other bytes")
        return False
    return True


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: test_guest_image.py RZ", file=sys.stderr)
        return 2
    rz = Path(sys.argv[1]).resolve()
    missing = [str(p) for p in [rz, *IMAGE.values()] if not p.exists()]
    if missing:
        print(f"SKIP: not built: {', '.join(missing)}")
        return SKIP
    with tempfile.TemporaryDirectory(prefix="rz-guest-image-") as tmp:
        image = Path(tmp) / "img"
        stage(image)
        source = app_source()
        if source is None:
            print(f"FAIL: {SKILL} has no ritz block")
            return 1
        if not build(rz, image, Path(tmp) / "weather",
                     manifest("weather", image / "share" / "ritzlib"), source):
            return 1
        print("ok: weather links against grab, http and libnet from src/rz, none declared")
        if not second_package_links(rz, Path(tmp)):
            return 1
        print("ok: a second package with another search path links from the same store")
        if not package_is_the_guests(rz, image, Path(tmp)):
            return 1
        print(f"ok: rz package packs the {PACKED} the guest's plan builds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
