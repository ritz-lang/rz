#!/usr/bin/env python3
"""Clone the whole rz monorepo with /bin/deckard on a Harland guest.

    deckard_monorepo_session.py LOG TIMEOUT CLONE_TIMEOUT TLS_PORT FILES_PORT REFERENCE FILES -- QEMU_ARGV...

TLS_PORT serves a bare mirror of the monorepo (git http-backend, a leaf
naming only git.corp.test); REFERENCE is git's own clone of that mirror.
Before the boot this script writes into FILES, which FILES_PORT serves over
plain HTTP, what the guest checks its clone against, all of it taken from
REFERENCE:

  want.sha256   every regular file's SHA-256, as `sha256sum` prints it
  stat.sh       `stat -c '%F %a %N'` over every path, run from the clone's root
  want.stat     what stat.sh prints in REFERENCE
  want.find     the paths `find .` lists outside .git, in its order

The guest fetches the CA bundle and those files with grab, then:

  deckard clone https://git.corp.test:TLS_PORT/rz.git /home/rz
                                      0, within CLONE_TIMEOUT; the wall time
  sha256sum -c --quiet want.sha256    0: every file's bytes are git's
  stat.sh's output                    want.stat: every path's type, mode and
                                      symlink target are git's
  find ., less .git                   want.find: no path git lacks
  deckard fsck, status --short        0; clean

The guest's /home is a Goliath pool on the second disk, so the clone is
written to the persistent tree, not RAM. The kernel's free-page low water,
printed at power-off, and /sys/mem before and after the clone give the
memory the clone took. Every check prints one PASS or FAIL line; the last
lines are the measurements. Exit 0 when every check passed, 1 otherwise,
3 when QEMU could not be started.
"""

from __future__ import annotations

import hashlib
import os
import re
import shlex
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deckard_session import HOST, _ends, boot_and_check  # noqa: E402

GUEST_ROOT = "/home/rz"
STAT_FORMAT = "%F %a %N"
PATHS_PER_STAT = 48
PAGE_BYTES = 4096
MIB = 1024 * 1024
LOW_WATER = re.compile(rb"\[exit\] free pages low water (\d+)")


def walk(root: str) -> list[str]:
    """Every path under `root` outside .git, relative, in the order the
    guest's `find` lists them: preorder, each directory's children sorted by
    name, a symlink to a directory not descended."""
    found: list[str] = []

    def visit(rel: str) -> None:
        here = os.path.join(root, rel) if rel else root
        for name in sorted(os.listdir(here), key=os.fsencode):
            if not rel and name == ".git":
                continue
            child = f"{rel}/{name}" if rel else name
            found.append(child)
            path = os.path.join(root, child)
            if os.path.isdir(path) and not os.path.islink(path):
                visit(child)

    visit("")
    return found


def write_expectations(reference: str, files: str) -> dict[str, str]:
    """The four files the guest checks against, written to `files` from
    git's clone. Returns the SHA-256 of want.stat and want.find."""
    paths = walk(reference)
    regular = [p for p in paths
               if os.path.isfile(os.path.join(reference, p))
               and not os.path.islink(os.path.join(reference, p))]
    with open(os.path.join(files, "want.sha256"), "w") as out:
        for p in regular:
            with open(os.path.join(reference, p), "rb") as f:
                out.write(f"{hashlib.sha256(f.read()).hexdigest()}  {p}\n")
    lines = []
    for i in range(0, len(paths), PATHS_PER_STAT):
        batch = " ".join(shlex.quote(p) for p in paths[i:i + PATHS_PER_STAT])
        lines.append(f"stat -c {shlex.quote(STAT_FORMAT)} {batch}\n")
    with open(os.path.join(files, "stat.sh"), "w") as out:
        out.writelines(lines)
    stat = subprocess_stat(reference, os.path.join(files, "stat.sh"))
    find = "".join(f"./{p}\n" for p in paths)
    for name, text in (("want.stat", stat), ("want.find", find)):
        with open(os.path.join(files, name), "w") as out:
            out.write(text)
    return {"stat": hashlib.sha256(stat.encode()).hexdigest(),
            "find": hashlib.sha256(find.encode()).hexdigest(),
            "files": str(len(regular)), "paths": str(len(paths))}


def subprocess_stat(reference: str, script: str) -> str:
    """stat.sh's output in git's clone, under GNU stat in the C locale."""
    return subprocess.run(["bash", script], cwd=reference, check=True, capture_output=True,
                          text=True, env={**os.environ, "LC_ALL": "C"}).stdout


def free_pages(run, what: str) -> int:
    lines = run("cat /sys/mem/free_pages", what,
                lambda ls: ls != [] and ls[-1].isdigit())
    return int(lines[-1]) if lines and lines[-1].isdigit() else 0


def main(argv: list[str]) -> int:
    if len(argv) < 9 or argv[7] != "--":
        print("usage: deckard_monorepo_session.py LOG TIMEOUT CLONE_TIMEOUT TLS_PORT FILES_PORT"
              " REFERENCE FILES -- QEMU_ARGV...", file=sys.stderr)
        return 2
    log_path, timeout, clone_timeout = argv[0], float(argv[1]), float(argv[2])
    tls_port, files_port = int(argv[3]), int(argv[4])
    reference, files = argv[5], argv[6]
    want = write_expectations(reference, files)
    print(f"git's clone: {want['files']} files, {want['paths']} paths outside .git")
    measured: dict[str, float] = {}

    def checks(run, verdict, work: str) -> None:
        site = f"http://{HOST}:{files_port}"
        ok = lambda ls: _ends(ls, ["0"])   # noqa: E731
        run("export GIT_CONFIG_GLOBAL=/tmp/gitconfig; echo $?", "GIT_CONFIG_GLOBAL set", ok)
        for name in ("ca.pem", "want.sha256", "stat.sh"):
            run(f"grab -s -o /tmp/{name} {site}/{name}; echo $?", f"{name} fetched over http", ok)
        run("deckard config --file /tmp/gitconfig --set http.sslCAInfo /tmp/ca.pem; echo $?",
            "http.sslCAInfo set", ok)
        run("cat /sys/storage/subtrees", "the persistent pool holds /home",
            lambda ls: ls != [] and ls[-1] == "/var /home")
        total = int((run("cat /sys/mem/total_pages", "/sys/mem/total_pages read",
                         lambda ls: ls != [] and ls[-1].isdigit()) or ["0"])[-1])
        before = free_pages(run, "free pages before the clone")
        started = time.monotonic()
        run(f"deckard clone https://{HOST}:{tls_port}/rz.git {GUEST_ROOT}; echo $?",
            "deckard clone of the monorepo into /home exits 0", ok, wait=clone_timeout)
        measured["clone_s"] = time.monotonic() - started
        after = free_pages(run, "free pages after the clone")
        measured.update(total=total, before=before, after=after)

        run(f"cd {GUEST_ROOT}; echo $?", "cd into the clone", ok)
        run("sha256sum -c --quiet /tmp/want.sha256; echo $?",
            f"every one of git's {want['files']} files has git's bytes", ok, wait=clone_timeout)
        run("rzsh /tmp/stat.sh > /tmp/got.stat; echo $?", "stat over every path exits 0", ok,
            wait=clone_timeout)
        run("sha256sum /tmp/got.stat", "every path's type, mode and symlink target are git's",
            lambda ls: _ends(ls, [f"{want['stat']}  /tmp/got.stat"]))
        run("find . > /tmp/all.find; echo $?", "find lists the clone", ok, wait=clone_timeout)
        run("ritzgrep -N -v '^\\./\\.git(/|$)' /tmp/all.find > /tmp/got.find; echo $?",
            "the listing less .git", ok)
        run("sha256sum /tmp/got.find", f"the clone holds git's {want['paths']} paths and no other",
            lambda ls: _ends(ls, [f"{want['find']}  /tmp/got.find"]))
        started = time.monotonic()
        run(f"deckard -C {GUEST_ROOT} fsck; echo $?", "deckard fsck finds nothing wrong", ok,
            wait=clone_timeout)
        measured["fsck_s"] = time.monotonic() - started
        started = time.monotonic()
        run(f"deckard -C {GUEST_ROOT} status --short; echo $?", "status --short: a clean checkout",
            lambda ls: _ends(ls, ["0"]) and len(ls) == 1, wait=clone_timeout)
        measured["status_s"] = time.monotonic() - started
        run("cd /; echo $?", "cd out of the clone", ok)

    rc = boot_and_check(log_path, timeout, argv[8:], checks)
    with open(log_path, "rb") as f:
        low = LOW_WATER.findall(f.read())
    if "total" in measured and low:
        total = int(measured["total"])
        peak = (total - int(low[-1])) * PAGE_BYTES // MIB
        base = (total - int(measured["before"])) * PAGE_BYTES // MIB
        print(f"memory: {total * PAGE_BYTES // MIB} MiB managed, {base} MiB in use before the clone, "
              f"{peak} MiB in use at the boot's peak (free-page low water)")
    else:
        print("FAIL: no [exit] free pages low water line, or the clone never ran")
        rc = 1
    for key in ("clone_s", "fsck_s", "status_s"):
        if key in measured:
            print(f"wall: {key[:-2]} {measured[key]:.1f} s")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
