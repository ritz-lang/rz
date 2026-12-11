"""The guest's build of an app that imports the image's libraries undeclared.

Stages an image root the way Indium lays one out (/bin's compiler, assembler
and linker, /lib's start object and linker script, /share/ritzlib, and the
monorepo at /src/rz), writes the package `rz new weather` makes on the dev
box with a main that fetches a URL through grab and libnet, neither of
which its manifest names, and builds it with `rz build --image-root`: the
same plan the guest runs.

    python3 test/test_guest_image.py path/to/rz

Exit 0 when the program links, 1 when it does not, and 77 (skip) when a
host tool the image needs has not been built.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

SKIP = 77
ROOT = Path(__file__).resolve().parents[3]
PROJECTS = ROOT / "projects"

# The image's file, and the host build product it is.
IMAGE = {
    "bin/ritz1_bootstrap": PROJECTS / "ritz/ritz1/build/ritz1_bootstrap",
    "bin/rllvm": PROJECTS / "rllvm/build/debug/rllvm",
    "bin/rld": PROJECTS / "rld/build/debug/rld",
    "lib/ritz_start.o": PROJECTS / "ritz/runtime/ritz_start.harland.x86_64.o",
    "lib/linker_pie.ld": PROJECTS / "ritz/runtime/harland/linker_pie.ld",
    "share/ritzlib": PROJECTS / "ritz/ritzlib",
    "src/rz": ROOT,
}

APP = """\
# weather: fetch a URL with grab over Harland's TCP and print the body.

import ritzlib.fmt
import ritzlib.span { Span }
import ritzlib.strview { StrView }

import grab.fetch { fetch }
import grab.harland_dial { HarlandStream, dial_harland }
import grab.options { Options }
import libnet.resolve_client { lookup_host }

const DEFAULT_URL: StrView = "http://wttr.in/?format=3"

pub fn main(args: Span<StrView>) -> i32
    let url: StrView = if args.len > 1 then args[1] else DEFAULT_URL
    let opts: Options = Options.for_url(url)
    match fetch<HarlandStream>(url, @opts, dial_harland, lookup_host)
        Ok(got) =>
            print("{got.body.as_view()}")
            0
        Err(e) =>
            eprint("weather: {e.describe().as_view()}\\n")
            1
"""


def manifest(image: Path) -> str:
    """`rz new weather`'s Harland manifest, its /share/ritzlib under `image`."""
    return (
        "[package]\n"
        "name = \"weather\"\n"
        "version = \"0.1.0\"\n"
        "\n"
        "sources = [\"src\"]\n"
        "\n"
        "[[bin]]\n"
        "name = \"weather\"\n"
        "entry = \"main::main\"\n"
        "target = \"x86_64-unknown-none\"\n"
        "target_os = \"harland\"\n"
        "freestanding = true\n"
        "link_runtime = true\n"
        "\n"
        "[dependencies]\n"
        f"ritzlib = {{ path = \"{image}/share/ritzlib\" }}\n")


def stage(image: Path) -> None:
    for rel, target in IMAGE.items():
        link = image / rel
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)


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
        app = Path(tmp) / "weather"
        (app / "src").mkdir(parents=True)
        (app / "ritz.toml").write_text(manifest(image))
        (app / "src" / "main.ritz").write_text(APP)
        env = {k: v for k, v in os.environ.items() if k != "RITZ_PATH"}
        run = subprocess.run(
            [str(rz), "build", "--image-root", str(image)],
            cwd=app, env=env, capture_output=True, text=True, timeout=1200)
        program = app / "build" / "debug" / "weather"
        if run.returncode != 0 or not program.is_file():
            print(f"FAIL: rz build --image-root exited {run.returncode}")
            print(run.stdout[-4000:])
            print(run.stderr[-4000:])
            return 1
        with program.open("rb") as f:
            if f.read(4) != b"\x7fELF":
                print(f"FAIL: {program} is not an ELF")
                return 1
    print("ok: weather links against grab, http and libnet from src/rz, none declared")
    return 0


if __name__ == "__main__":
    sys.exit(main())
