#!/usr/bin/env python3
"""Alpine for `linux` (projects/lx): the minirootfs an Indium image carries,
and package trees for the lx boot tests, symlinks and all.

The minirootfs is pinned: one release, MINIROOTFS_VERSION, whose file must
hash to MINIROOTFS_SHA256 (Alpine's latest-releases.yaml publishes it).
Moving the pin is a commit that changes both. Packages and the minirootfs
are cached under $XDG_CACHE_HOME/ritz/alpine (default ~/.cache/ritz/alpine),
so a second run fetches nothing.

  alpine_tree.py packages DEST PKG...    unpack PKG and its dependencies
  alpine_tree.py minirootfs DEST.tar.gz  copy the pinned minirootfs there
  alpine_tree.py docker-cli DEST         write the pinned docker CLI there
  alpine_tree.py docker-static DEST      write Docker's own static CLI there
  alpine_tree.py terraform DEST          write HashiCorp's pinned terraform there
  alpine_tree.py check-image IMAGE.tar   the image carries it at IMAGE_PATH

`packages`, `minirootfs`, `docker-cli`, `docker-static` and `terraform` print what they leave. Exit 1 on any failure,
a digest that is not the pin among them.
"""

import contextlib
import gzip
import hashlib
import http.client
import os
import shutil
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

MIRROR = "https://dl-cdn.alpinelinux.org/alpine/latest-stable/"
# A fetch's limits: seconds one connect or read may stall, tries in all, and
# seconds before the second try (twice that before the third). Three stalled
# tries take 195 s, inside the 300 s the boot test waits for its mirror.
FETCH_TIMEOUT = 60
FETCH_TRIES = 3
FETCH_BACKOFF = 5
REPOS = ("main", "community")
ARCH = "x86_64"

MINIROOTFS_VERSION = "3.25.0"
MINIROOTFS_SHA256 = "2ca566adec81d9e0002c2a50366c3a139236bfc9b5763165fd02809613bab568"
MINIROOTFS_NAME = "alpine-minirootfs-" + MINIROOTFS_VERSION + "-" + ARCH + ".tar.gz"
MINIROOTFS_URL = ("https://dl-cdn.alpinelinux.org/alpine/v"
                  + ".".join(MINIROOTFS_VERSION.split(".")[:2])
                  + "/releases/" + ARCH + "/" + MINIROOTFS_NAME)
# Alpine's docker CLI for the lx Engine API boot test, from a branch past its
# end of life: its packages no longer change.
DOCKER_CLI_NAME = "docker-cli-26.1.5-r0.apk"
DOCKER_CLI_SHA256 = "9066bb821872bce6d8f0a0c603cc840a74fa573ff21bf954198e9d98f478d103"
DOCKER_CLI_URL = ("https://dl-cdn.alpinelinux.org/alpine/v3.20/community/" + ARCH + "/"
                  + DOCKER_CLI_NAME)
DOCKER_CLI_MEMBER = "usr/bin/docker"
# Docker's release of the same CLI for the same test: static, linked at a
# fixed address, 0x400000 to 0x4384568.
DOCKER_STATIC_NAME = "docker-29.10.2.tgz"
DOCKER_STATIC_SHA256 = "6813af07af22b513006ef8c5a06ce9de8e19342274fdd300999ebd11ef5501d9"
DOCKER_STATIC_URL = "https://download.docker.com/linux/static/stable/" + ARCH + "/" + DOCKER_STATIC_NAME
DOCKER_STATIC_MEMBER = "docker/docker"
# HashiCorp's terraform, a static Go program of 129,527,970 bytes, past the
# 64 MiB harland's initramfs once loaded: the zip's sha256 is the release's
# SHA256SUMS line, the binary's what the guest checks it read.
TERRAFORM_VERSION = "1.17.3"
TERRAFORM_NAME = "terraform_" + TERRAFORM_VERSION + "_linux_amd64.zip"
TERRAFORM_SHA256 = "c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510"
TERRAFORM_URL = "https://releases.hashicorp.com/terraform/" + TERRAFORM_VERSION + "/" + TERRAFORM_NAME
TERRAFORM_MEMBER = "terraform"
TERRAFORM_BINARY_SHA256 = "1adb12a74e822f9e41db5716c1b07e361bd488aaf984d5bb6b315ec07b2b7525"
# Where an image carries it: lx's MINIROOTFS (lib/linuxcmd.ritz), unrooted
# as a tar member is.
IMAGE_PATH = "share/linux/alpine-minirootfs.tar.gz"


class Gone(SystemExit):
    """A fetch the mirror answered 404 or 410: the file is not there."""


def cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    path = os.path.join(base, "ritz", "alpine")
    os.makedirs(path, exist_ok=True)
    return path


def fetch(url, dest):
    """`dest`, fetched from `url` unless it is already there. A connection
    that stalls for FETCH_TIMEOUT, or a 5xx, is retried; after FETCH_TRIES
    tries (or any other error) it exits 1, leaving no partial file: by Gone
    when the mirror says the file is not there."""
    if os.path.exists(dest):
        return dest
    print("fetch", url, file=sys.stderr, flush=True)
    # Two boots' makes can fetch one cache file at once: each writes its own
    # partial file and renames it over dest, so neither writes into the
    # other's or finds it renamed away.
    part = "%s.%d.%d.part" % (dest, os.getpid(), threading.get_ident())
    error = None                          # the last try's, for the next one
    for attempt in range(FETCH_TRIES):
        if attempt:
            time.sleep(FETCH_BACKOFF * attempt)
            print("fetch", url, "again:", error, file=sys.stderr, flush=True)
        try:
            # read() in one call: it raises IncompleteRead on a short body,
            # where read(n) in a copy loop ends quietly.
            with urllib.request.urlopen(url, timeout=FETCH_TIMEOUT) as response, open(part, "wb") as out:
                out.write(response.read())
            os.replace(part, dest)
            return dest
        except (OSError, http.client.HTTPException) as e:
            error = e
            with contextlib.suppress(FileNotFoundError):
                os.remove(part)
            if isinstance(e, urllib.error.HTTPError) and e.code in (404, 410):
                raise Gone("fetch %s: %s" % (url, e)) from e
            if isinstance(e, urllib.error.HTTPError) and e.code < 500:
                break
    raise SystemExit("fetch %s: %s" % (url, error))


def index_url(repo):
    return MIRROR + repo + "/" + ARCH + "/APKINDEX.tar.gz"


def index_path(repo):
    return os.path.join(cache_dir(), "APKINDEX-" + repo + ".tar.gz")


def refetch_indexes():
    """Replace each cached index with the mirror's. Each is fetched beside
    the cache and renamed over it, so a reader sees the old or the new."""
    for repo in REPOS:
        fresh = "%s.%d.fresh" % (index_path(repo), os.getpid())
        os.replace(fetch(index_url(repo), fresh), index_path(repo))


def read_index(repo):
    path = fetch(index_url(repo), index_path(repo))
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


def fetch_packages(seeds):
    """The cached files of `seeds` and their dependencies, as the index
    names them."""
    paths = []
    for pkg in closure(seeds):
        name = pkg["P"][0] + "-" + pkg["V"][0] + ".apk"
        paths.append(fetch(MIRROR + pkg["repo"] + "/" + ARCH + "/" + name, os.path.join(cache_dir(), name)))
    return paths


def unpack_packages(dest, seeds):
    """Unpack `seeds` and their dependencies into `dest`. The cached index
    of latest-stable goes stale as Alpine moves on: when a package it names
    is gone, the index is fetched again, once, before anything is unpacked."""
    os.makedirs(dest, exist_ok=True)
    try:
        paths = fetch_packages(seeds)
    except Gone as gone:
        print("stale index (%s): fetching it again" % gone, file=sys.stderr, flush=True)
        refetch_indexes()
        paths = fetch_packages(seeds)
    for path in paths:
        with tarfile.open(path, "r:gz") as tar:
            members = [m for m in tar.getmembers() if not m.name.startswith(".")]
            tar.extractall(dest, members=members, filter="tar")
    return dest


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch_pinned(url, name, pin):
    """The cached file `name`, fetched from `url` once; exits 1 unless its
    sha256 is `pin`."""
    path = fetch(url, os.path.join(cache_dir(), name))
    got = sha256_of(path)
    if got != pin:
        raise SystemExit(path + ": sha256 " + got + ", not the pinned " + pin
                         + "; remove it to fetch it again")
    return path


def minirootfs(dest):
    """Copy the pinned minirootfs to dest, fetching it into the cache once."""
    shutil.copyfile(fetch_pinned(MINIROOTFS_URL, MINIROOTFS_NAME, MINIROOTFS_SHA256), dest)
    return dest


def docker_cli(dest):
    """Write the pinned package's docker binary to dest, executable."""
    path = fetch_pinned(DOCKER_CLI_URL, DOCKER_CLI_NAME, DOCKER_CLI_SHA256)
    # An apk is gzip members end to end: the signature, the control data,
    # the files. ignore_zeros reads past the first two tars' ends.
    with tarfile.open(path, "r:gz", ignore_zeros=True) as tar:
        with tar.extractfile(DOCKER_CLI_MEMBER) as member, open(dest, "wb") as out:
            shutil.copyfileobj(member, out)
    os.chmod(dest, 0o755)
    return dest


def docker_static(dest):
    """Write the docker binary of Docker's pinned static release to dest,
    executable."""
    path = fetch_pinned(DOCKER_STATIC_URL, DOCKER_STATIC_NAME, DOCKER_STATIC_SHA256)
    with tarfile.open(path, "r:gz") as tar:
        with tar.extractfile(DOCKER_STATIC_MEMBER) as member, open(dest, "wb") as out:
            shutil.copyfileobj(member, out)
    os.chmod(dest, 0o755)
    return dest


def terraform(dest):
    """Write the pinned release's terraform binary to dest, executable;
    exits 1 unless it hashes to TERRAFORM_BINARY_SHA256."""
    path = fetch_pinned(TERRAFORM_URL, TERRAFORM_NAME, TERRAFORM_SHA256)
    with zipfile.ZipFile(path) as archive, archive.open(TERRAFORM_MEMBER) as member, \
            open(dest, "wb") as out:
        shutil.copyfileobj(member, out)
    got = sha256_of(dest)
    if got != TERRAFORM_BINARY_SHA256:
        raise SystemExit(dest + ": sha256 " + got + ", not the pinned " + TERRAFORM_BINARY_SHA256)
    os.chmod(dest, 0o755)
    return dest


def check_image(image):
    """Refuse an image tar without the pinned minirootfs at IMAGE_PATH."""
    with tarfile.open(image, "r:") as tar:
        member = None
        for name in (IMAGE_PATH, "./" + IMAGE_PATH):
            try:
                member = tar.extractfile(name)
            except KeyError:
                continue
            if member is not None:
                break
        if member is None:
            raise SystemExit(image + ": no Alpine minirootfs at /" + IMAGE_PATH)
        h = hashlib.sha256()
        for block in iter(lambda: member.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != MINIROOTFS_SHA256:
        raise SystemExit(image + ": /" + IMAGE_PATH + " has sha256 " + h.hexdigest()
                         + ", not the pinned " + MINIROOTFS_SHA256)
    return image


def main(argv):
    if len(argv) >= 4 and argv[1] == "packages":
        print(unpack_packages(argv[2], argv[3:]))
        return 0
    if len(argv) == 3 and argv[1] == "minirootfs":
        print(minirootfs(argv[2]))
        return 0
    if len(argv) == 3 and argv[1] == "docker-cli":
        print(docker_cli(argv[2]))
        return 0
    if len(argv) == 3 and argv[1] == "docker-static":
        print(docker_static(argv[2]))
        return 0
    if len(argv) == 3 and argv[1] == "terraform":
        print(terraform(argv[2]))
        return 0
    if len(argv) == 3 and argv[1] == "check-image":
        print(check_image(argv[2]) + ": Alpine " + MINIROOTFS_VERSION + " at /" + IMAGE_PATH)
        return 0
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
