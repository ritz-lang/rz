#!/usr/bin/env python3
"""An Alpine tree for the lx boot tests, symlinks and all.

Packages and the minirootfs are cached under
$XDG_CACHE_HOME/ritz/alpine (default ~/.cache/ritz/alpine), so a second
run fetches nothing.

  alpine_tree.py packages DEST PKG...   unpack PKG and its dependencies
  alpine_tree.py minirootfs DEST.tar.gz copy the release minirootfs there

`packages` prints the tree it leaves. Exit 1 on any failure.
"""

import gzip
import os
import shutil
import sys
import tarfile
import urllib.request

MIRROR = "https://dl-cdn.alpinelinux.org/alpine/latest-stable/"
REPOS = ("main", "community")
ARCH = "x86_64"


def cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    path = os.path.join(base, "ritz", "alpine")
    os.makedirs(path, exist_ok=True)
    return path


def fetch(url, dest):
    if os.path.exists(dest):
        return dest
    print("fetch", url, file=sys.stderr, flush=True)
    part = dest + ".part"
    urllib.request.urlretrieve(url, part)
    os.replace(part, dest)
    return dest


def read_index(repo):
    path = fetch(MIRROR + repo + "/" + ARCH + "/APKINDEX.tar.gz",
                 os.path.join(cache_dir(), "APKINDEX-" + repo + ".tar.gz"))
    with tarfile.open(path, "r:gz") as tar:
        member = tar.extractfile("APKINDEX")
        if member is None:
            raise SystemExit("APKINDEX missing in " + repo)
        raw = member.read()
    if raw.startswith(b"\x1f\x8b"):
        raw = gzip.decompress(raw)
    pkgs = []
    cur = {}
    for line in raw.decode("utf-8", "replace").split("\n"):
        if line == "":
            if cur.get("P"):
                cur["repo"] = repo
                pkgs.append(cur)
            cur = {}
            continue
        if len(line) > 2 and line[1] == ":":
            cur.setdefault(line[0], []).append(line[2:])
    if cur.get("P"):
        cur["repo"] = repo
        pkgs.append(cur)
    return pkgs


def closure(seeds):
    pkgs = []
    for repo in REPOS:
        pkgs.extend(read_index(repo))
    by_name = {}
    for p in pkgs:
        by_name.setdefault(p["P"][0], p)
    by_provide = {}
    for p in pkgs:
        for item in p.get("p", []):
            for prov in item.split():
                by_provide.setdefault(prov.split("=", 1)[0], p["P"][0])
    want = []
    seen = set()

    def add(name):
        name = name.split("=", 1)[0].split(">", 1)[0].split("<", 1)[0].split("~", 1)[0]
        if name.startswith("!"):
            return
        if name not in by_name:
            owner = by_provide.get(name)
            if owner is None:
                if name.startswith("cmd:"):
                    return
                raise SystemExit("no package provides " + name)
            name = owner
        if name in seen:
            return
        seen.add(name)
        want.append(by_name[name])
        for item in by_name[name].get("D", []):
            for dep in item.split():
                add(dep)

    for seed in seeds:
        add(seed)
    return want


def unpack_packages(dest, seeds):
    os.makedirs(dest, exist_ok=True)
    for pkg in closure(seeds):
        name = pkg["P"][0] + "-" + pkg["V"][0] + ".apk"
        path = fetch(MIRROR + pkg["repo"] + "/" + ARCH + "/" + name, os.path.join(cache_dir(), name))
        with tarfile.open(path, "r:gz") as tar:
            members = [m for m in tar.getmembers() if not m.name.startswith(".")]
            tar.extractall(dest, members=members, filter="tar")
    return dest


def minirootfs(dest):
    index = fetch(MIRROR + "releases/" + ARCH + "/latest-releases.yaml",
                  os.path.join(cache_dir(), "latest-releases.yaml"))
    name = None
    with open(index, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("file:") and "minirootfs" in line:
                name = line.split(":", 1)[1].strip()
                break
    if name is None:
        raise SystemExit("no minirootfs in latest-releases.yaml")
    path = fetch(MIRROR + "releases/" + ARCH + "/" + name, os.path.join(cache_dir(), name))
    shutil.copyfile(path, dest)
    return dest


def main(argv):
    if len(argv) >= 4 and argv[1] == "packages":
        print(unpack_packages(argv[2], argv[3:]))
        return 0
    if len(argv) == 3 and argv[1] == "minirootfs":
        print(minirootfs(argv[2]))
        return 0
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
