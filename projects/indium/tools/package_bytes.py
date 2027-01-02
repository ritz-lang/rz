#!/usr/bin/env python3
"""package_bytes.py - hold the packages Linux builds to the ones Indium builds
(docs/PACKAGES.md section 8).

The packages are reproducible.toml's, or the ones named. The boot that builds
them is projects/harland/tools/test_package_bytes_boot.sh:

  package_bytes.py list [NAME...]
      each package's directory, a line each
  package_bytes.py script [NAME...]
      the rzsh script the guest runs
  package_bytes.py compare --linux DIR --guest DIR [--guest DIR...] [NAME...]
      every difference between DIR's packages, a line each

Exit: 0 every package is the same; 1 one differs or is missing; 2 usage, or
no package to compare.

Standard library only.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import indium_build  # noqa: E402
import rzpkg  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
REPRODUCIBLE = "projects/indium/reproducible.toml"

# On the guest. /var and /home are on the storage disk.
STATE = "/var/package-bytes"
OUT = f"{STATE}/out"
# Where rz keeps objects when no HOME is set (projects/rz/lib/cache.ritz).
CACHE = "/var/cache/ritz"
# The trees a package is built from: a user's clone (work_tree.sh's), and a
# copy of the image's own sources, which are read-only.
TREES = {"home": "/home/harland/rz", "src": f"{STATE}/rz"}


def listed(root: Path, names: list[str] | None = None) -> dict[str, str]:
    """The directory of each package in `names`, or in reproducible.toml."""
    wanted = names or tomllib.loads((root / REPRODUCIBLE).read_text())["packages"]
    where = {config["package"]["name"]: d.relative_to(root).as_posix()
             for d, config in indium_build.workspace_packages(root) if "package" in config}
    unknown = [n for n in wanted if n not in where]
    if unknown:
        raise SystemExit(f"no package is named {', '.join(unknown)}")
    return {n: where[n] for n in wanted}


def guest_script(packages: dict[str, str]) -> str:
    """Package each of `packages` from each tree, from an empty cache."""
    lines = [f"mkdir -p {STATE}", f"cp -r /src/rz {TREES['src']}"]
    for name, tree in TREES.items():
        lines.append(f"rm -rf {CACHE}")
        for package, where in packages.items():
            lines += [f"/bin/rz package {tree}/{where} -o {OUT}/{name}",
                      f'echo "[package-bytes] {name} {package} $?"']
    return "\n".join(lines) + "\n"


def read_packages(directory: Path) -> dict[str, tuple[dict, rzpkg.Package]]:
    """Each package in `directory`, with its index, by name."""
    found = {}
    for file in sorted(directory.glob(f"*{rzpkg.SUFFIX}")):
        package = rzpkg.unpack(file.read_bytes())
        index = tomllib.loads(package.index.decode())
        found[index["name"]] = index, package
    return found


def file_difference(path: str, linux: bytes, guest: bytes) -> str:
    if len(linux) != len(guest):
        return f"{path}: {len(linux)} bytes on Linux, {len(guest)} on Indium"
    at = next(i for i, (a, b) in enumerate(zip(linux, guest)) if a != b)
    count = sum(a != b for a, b in zip(linux, guest))
    return f"{path}: byte {at} of {len(linux)} is the first of {count} that differ"


def index_differences(linux: dict, guest: dict, at: str = "") -> list[str]:
    """Each key the two indexes differ at. A file's hash is left to
    file_difference, which says where."""
    out = []
    for key in dict.fromkeys([*linux, *guest]):
        a, b = linux.get(key), guest.get(key)
        if a == b or key in ("built_on", "sha256"):
            continue
        if isinstance(a, dict) and isinstance(b, dict):
            out += index_differences(a, b, f"{at}{key}.")
        elif key == "file":
            ours, theirs = ({f["path"]: f for f in files or []} for files in (a, b))
            for path in sorted(ours.keys() | theirs.keys()):
                out += index_differences(ours.get(path, {}), theirs.get(path, {}), f"{path}: ")
        else:
            out.append(f"{at}{key} is {a!r} on Linux, {b!r} on Indium")
    return out


def differences(names: list[str], linux: Path, guest: Path) -> list[str]:
    """Every way the packages `names` in `guest` are not those in `linux`."""
    ours, theirs = read_packages(linux), read_packages(guest)
    out = []
    for name in names:
        missing = [d for d, have in ((linux, ours), (guest, theirs)) if name not in have]
        if missing:
            out += [f"{name}: no package in {d.name}" for d in missing]
            continue
        (index, package), (other_index, other) = ours[name], theirs[name]
        wrong = [f"{name}: built_on is {i['build']['built_on']!r}, not {want!r}"
                 for i, want in ((index, "linux"), (other_index, "harland"))
                 if i["build"]["built_on"] != want]
        if wrong:
            out += wrong
            continue
        out += [f"{name}: {line}" for line in index_differences(index, other_index)]
        guests = {f.path: f.data for f in other.files}
        out += [f"{name}: {file_difference(f.path, f.data, guests[f.path])}"
                for f in package.files if f.path in guests and guests[f.path] != f.data]
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    commands = {name: sub.add_parser(name) for name in ("list", "script", "compare")}
    commands["compare"].add_argument("--linux", type=Path, required=True)
    commands["compare"].add_argument("--guest", type=Path, action="append", required=True)
    for p in commands.values():
        p.add_argument("names", nargs="*")
    args = ap.parse_args(argv)
    packages = listed(ROOT, args.names)
    if not packages:
        print(f"{REPRODUCIBLE} lists no package", file=sys.stderr)
        return 2
    if args.cmd == "list":
        print("\n".join(packages.values()))
        return 0
    if args.cmd == "script":
        print(guest_script(packages), end="")
        return 0
    failed = False
    for guest in args.guest:
        found = differences(list(packages), args.linux, guest)
        for line in found:
            print(f"FAIL: {guest.name}: {line}")
        failed = failed or bool(found)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
