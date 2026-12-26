#!/usr/bin/env python3
"""Check out the whole rz monorepo with /bin/deckard on a Harland guest, the
way a room host does: a bare mirror, a shared clone of it, a push over ssh.

    deckard_monorepo_session.py LOG TIMEOUT CLONE_TIMEOUT TLS_PORT FILES_PORT
        SSH_PORT SSH_USER SERVED REFERENCE FILES -- QEMU_ARGV...

TLS_PORT serves SERVED, a bare mirror of the monorepo (git http-backend, a
leaf naming only git.corp.test). SSH_PORT is a hermetic OpenSSH sshd on the
host's loopback that logs SSH_USER in with the key the image carries at
/keys/id_ed25519, its host key in /keys/.ssh/known_hosts (HOME is /keys:
/home is the persistent pool); its shell runs git-receive-pack on SERVED by
its absolute path. REFERENCE is git's own clone of SERVED, checked out at
BASE, main's parent (main when it has none): the commit the room starts
from. Before the boot this script writes into FILES, which FILES_PORT serves
over plain HTTP, what the guest checks the room against, all of it taken
from REFERENCE:

  want.sha256   every regular file's SHA-256, as `sha256sum` prints it
  stat.sh       `stat -c '%F %a %N'` over every path, run from the room's root
  want.stat     what stat.sh prints in REFERENCE
  want.find     what `find .` lists outside .git, in its order, `.` first

The guest fetches the CA bundle and those files with grab, then:

  deckard clone --bare https://git.corp.test:TLS_PORT/rz.git /home/mirror.git
                                      0, within CLONE_TIMEOUT; the wall time
                                      and the memory it took
  status in the mirror                git's refusal: no work tree
  fetch origin '+refs/heads/*:refs/heads/*' in the mirror
                                      0: a refresh with nothing new
  merge-base --is-ancestor BASE main  0; main BASE (when they differ): 1
  show BASE:AGENTS.md                 host git's bytes
  clone --shared --no-checkout /home/mirror.git /home/room, then
  switch -c room BASE in /home/room   0 each; their wall time together
  .git/objects/info/alternates        /home/mirror.git/objects
  sha256sum -c --quiet want.sha256    0: every file's bytes are git's
  stat.sh's output                    want.stat: every path's type, mode and
                                      symlink target are git's
  find ., less .git                   want.find: no path git lacks
  deckard fsck, status --short        0; clean
  a commit in the room, pushed        0; host git: fsck --strict on SERVED,
    as `room` to SERVED over ssh      refs/heads/room is the guest's commit,
                                      its parent BASE, its paths, modes and
                                      diff the guest's

The guest's author is the user.name and user.email of its own gitconfig,
whose core.sshCommand names the key with -i. The guest's /home is a Goliath
pool on the second disk, so the mirror and the room are written to the
persistent tree, not RAM. The kernel's own counters give the memory:
/sys/mem/free_pages before the mirror clone, and /sys/mem/low_water (the
fewest pages free at once since boot) after it, after the room's switch and
after fsck. Every check prints one PASS or FAIL line; the last lines are the
measurements, the two timings on one `=== times:` line. Exit 0 when every
check passed, 1 otherwise, 3 when QEMU could not be started.
"""

from __future__ import annotations

import difflib
import hashlib
import os
import shlex
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deckard_session import (  # noqa: E402
    GUEST_EMAIL, GUEST_NAME, HOST, _ends, boot_and_check, git, guest_commit,
    pushed_as_committed,
)

MIRROR = "/home/mirror.git"
ROOM = "/home/room"
ROOM_BRANCH = "room"
SSH_HOST = "10.0.2.2"
SSH_HOME = "/keys"
KEY = f"{SSH_HOME}/id_ed25519"
SHOWN_PATH = "AGENTS.md"
NO_WORK_TREE = "fatal: this operation must be run in a work tree"
STAT_FORMAT = "%F %a %N"
PATHS_PER_STAT = 48
PAGE_BYTES = 4096
MIB = 1024 * 1024
DIFF_LINES_SHOWN = 60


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
    git's clone. Returns want.stat's and want.find's text and the counts."""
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
    find = ".\n" + "".join(f"./{p}\n" for p in paths)
    for name, text in (("want.stat", stat), ("want.find", find)):
        with open(os.path.join(files, name), "w") as out:
            out.write(text)
    return {"stat": stat, "find": find, "files": str(len(regular)), "paths": str(len(paths))}


def subprocess_stat(reference: str, script: str) -> str:
    """stat.sh's output in git's clone, under GNU stat in the C locale."""
    return subprocess.run(["bash", script], cwd=reference, check=True, capture_output=True,
                          text=True, env={**os.environ, "LC_ALL": "C"}).stdout


def same_listing(run, verdict, guest_path: str, want: str, what: str) -> None:
    """The guest's file at `guest_path` holds exactly `want`. Its SHA-256
    decides; on a difference the guest prints the file and the first lines
    that differ are shown."""
    digest = hashlib.sha256(want.encode()).hexdigest()
    lines = run(f"sha256sum {guest_path}", f"{guest_path} hashed", lambda ls: ls != [])
    if _ends(lines, [f"{digest}  {guest_path}"]):
        verdict(True, what)
        return
    got = run(f"cat {guest_path}", f"{guest_path} printed", lambda ls: True)
    diff = list(difflib.unified_diff(want.splitlines(), got, "git", "guest", lineterm="", n=0))
    print("\n".join(diff[:DIFF_LINES_SHOWN]))
    verdict(False, what, f"{len(diff)} diff lines, the first {DIFF_LINES_SHOWN} above")


def mem_pages(run, name: str, what: str) -> int:
    """The /sys/mem counter `name`, in pages."""
    lines = run(f"cat /sys/mem/{name}", what, lambda ls: ls != [] and ls[-1].isdigit())
    return int(lines[-1]) if lines and lines[-1].isdigit() else 0


def main(argv: list[str]) -> int:
    if len(argv) < 12 or argv[10] != "--":
        print("usage: deckard_monorepo_session.py LOG TIMEOUT CLONE_TIMEOUT TLS_PORT FILES_PORT"
              " SSH_PORT SSH_USER SERVED REFERENCE FILES -- QEMU_ARGV...", file=sys.stderr)
        return 2
    log_path, timeout, clone_timeout = argv[0], float(argv[1]), float(argv[2])
    tls_port, files_port, ssh_port, ssh_user = int(argv[3]), int(argv[4]), int(argv[5]), argv[6]
    served, reference, files = argv[7], argv[8], argv[9]
    main_id = git("-C", served, "rev-parse", "main").strip()
    base = git("-C", reference, "rev-parse", "HEAD").strip()
    shown = subprocess.run(["git", "-C", served, "show", f"{base}:{SHOWN_PATH}"],
                           check=True, capture_output=True).stdout
    want = write_expectations(reference, files)
    print(f"git's clone at {base[:12]} (main {main_id[:12]}): "
          f"{want['files']} files, {want['paths']} paths outside .git")
    measured: dict[str, float] = {}

    def checks(run, verdict, work: str) -> None:
        site = f"http://{HOST}:{files_port}"
        ok = lambda ls: _ends(ls, ["0"])   # noqa: E731
        run("export GIT_CONFIG_GLOBAL=/tmp/gitconfig; echo $?", "GIT_CONFIG_GLOBAL set", ok)
        # ssh.harland.exec reads ~/.ssh under HOME; /home is the pool.
        run(f"export HOME={SSH_HOME}; echo $?", "HOME set", ok)
        for name in ("ca.pem", "want.sha256", "stat.sh"):
            run(f"grab -s -o /tmp/{name} {site}/{name}; echo $?", f"{name} fetched over http", ok)
        for key, value in (("http.sslCAInfo", "/tmp/ca.pem"), ("user.name", f'"{GUEST_NAME}"'),
                           ("user.email", GUEST_EMAIL), ("core.sshCommand", f'"ssh -i {KEY}"')):
            run(f"deckard config --file /tmp/gitconfig --set {key} {value}; echo $?", f"{key} set", ok)
        run("cat /sys/storage/subtrees", "the persistent pool holds /home",
            lambda ls: ls != [] and ls[-1] == "/var /home")

        measured["total"] = mem_pages(run, "total_pages", "/sys/mem/total_pages read")
        measured["before"] = mem_pages(run, "free_pages", "free pages before the mirror clone")
        started = time.monotonic()
        run(f"deckard clone --bare https://{HOST}:{tls_port}/rz.git {MIRROR}; echo $?",
            "deckard clone --bare of the monorepo into /home exits 0", ok, wait=clone_timeout)
        measured["mirror_s"] = time.monotonic() - started
        measured["clone_low"] = mem_pages(run, "low_water", "the free-page low water after the mirror clone")
        run(f"deckard -C {MIRROR} status; echo $?", "status in the mirror: git's refusal, no work tree",
            lambda ls: NO_WORK_TREE in ls and ls[-1] != "0")
        run(f"deckard -C {MIRROR} fetch origin '+refs/heads/*:refs/heads/*'; echo $?",
            "the mirror's refreshing fetch exits 0", ok, wait=clone_timeout)
        run(f"deckard -C {MIRROR} merge-base --is-ancestor {base} main; echo $?",
            "merge-base --is-ancestor: the room's base is an ancestor of main", ok)
        if base != main_id:
            run(f"deckard -C {MIRROR} merge-base --is-ancestor main {base}; echo $?",
                "merge-base --is-ancestor: main is not an ancestor of its parent",
                lambda ls: _ends(ls, ["1"]))
        run(f"deckard -C {MIRROR} show {base}:{SHOWN_PATH} > /tmp/shown; echo $?",
            f"show {base[:12]}:{SHOWN_PATH} exits 0", ok)
        digest = hashlib.sha256(shown).hexdigest()
        run("sha256sum /tmp/shown", f"show <rev>:{SHOWN_PATH} prints host git's {len(shown)} bytes",
            lambda ls: _ends(ls, [f"{digest}  /tmp/shown"]))

        started = time.monotonic()
        run(f"deckard clone --shared --no-checkout {MIRROR} {ROOM}; echo $?",
            "deckard clone --shared --no-checkout of the mirror exits 0", ok, wait=clone_timeout)
        run(f"deckard -C {ROOM} switch -c {ROOM_BRANCH} {base}; echo $?",
            "switch -c onto the base writes the room's first checkout", ok, wait=clone_timeout)
        measured["room_s"] = time.monotonic() - started
        measured["room_low"] = mem_pages(run, "low_water", "the free-page low water after the switch")
        run(f"cat {ROOM}/.git/objects/info/alternates", "the room borrows the mirror's objects",
            lambda ls: ls != [] and ls[-1] == f"{MIRROR}/objects")

        run(f"cd {ROOM}; echo $?", "cd into the room", ok)
        run("sha256sum -c --quiet /tmp/want.sha256; echo $?",
            f"every one of git's {want['files']} files has git's bytes", ok, wait=clone_timeout)
        run("rzsh /tmp/stat.sh > /tmp/got.stat; echo $?", "stat over every path exits 0", ok,
            wait=clone_timeout)
        same_listing(run, verdict, "/tmp/got.stat", want["stat"],
                     "every path's type, mode and symlink target are git's")
        run("find . > /tmp/all.find; echo $?", "find lists the room", ok, wait=clone_timeout)
        run("ritzgrep -N -v '^\\./\\.git(/|$)' /tmp/all.find > /tmp/got.find; echo $?",
            "the listing less .git", ok)
        same_listing(run, verdict, "/tmp/got.find", want["find"],
                     f"the room holds git's {want['paths']} paths and no other")
        started = time.monotonic()
        run(f"deckard -C {ROOM} fsck; echo $?", "deckard fsck finds nothing wrong", ok,
            wait=clone_timeout)
        measured["fsck_s"] = time.monotonic() - started
        measured["fsck_low"] = mem_pages(run, "low_water", "the free-page low water after fsck")
        started = time.monotonic()
        run(f"deckard -C {ROOM} status --short; echo $?", "status --short: a clean checkout",
            lambda ls: _ends(ls, ["0"]) and len(ls) == 1, wait=clone_timeout)
        measured["status_s"] = time.monotonic() - started
        run("cd /; echo $?", "cd out of the room", ok)

        head, diff = guest_commit(run, ROOM, "ssh")
        url = f"ssh://{ssh_user}@{SSH_HOST}:{ssh_port}{served}"
        run(f"deckard -C {ROOM} push {url} {ROOM_BRANCH}; echo $?",
            f"deckard push of branch {ROOM_BRANCH} over ssh exits 0", ok, wait=clone_timeout)
        pushed_as_committed(verdict, served, head, diff, "ssh", branch=ROOM_BRANCH)
        parent = git("-C", served, "rev-parse", f"refs/heads/{ROOM_BRANCH}~1").strip()
        verdict(parent == base, f"ssh push: the pushed commit's parent is the room's base {base[:12]}",
                parent)

    rc = boot_and_check(log_path, timeout, argv[11:], checks)
    if measured.get("clone_low", 0) == 0:
        print("FAIL: the mirror clone's memory was not measured")
        return 1

    def in_use(free: float) -> int:
        return int(measured["total"] - free) * PAGE_BYTES // MIB

    print(f"memory: {in_use(0)} MiB managed; in use: {in_use(measured['before'])} MiB before the mirror "
          f"clone, {in_use(measured['clone_low'])} MiB at its peak, "
          f"{in_use(measured.get('room_low', 0))} MiB at the peak through the room's switch, "
          f"{in_use(measured.get('fsck_low', 0))} MiB at the peak through fsck")
    for key in ("mirror_s", "room_s", "fsck_s", "status_s"):
        if key in measured:
            print(f"wall: {key[:-2]} {measured[key]:.1f} s")
    if "room_s" in measured:
        print(f"=== times: mirror clone {measured['mirror_s']:.1f} s, "
              f"{in_use(measured['clone_low']) - in_use(measured['before'])} MiB; "
              f"shared clone + switch {measured['room_s']:.1f} s")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
