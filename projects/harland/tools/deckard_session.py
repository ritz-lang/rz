#!/usr/bin/env python3
"""Drive /bin/deckard in a Harland shell over the serial console.

    deckard_session.py LOG TIMEOUT HTTP_PORT TLS_PORT CA_PORT BARE SRC -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, waits for rzsh's prompt and netd's
DHCP lease, then clones BARE, which `git http-backend` serves on the host's
127.0.0.1 (the guest's 10.0.2.2 through slirp) over plain HTTP at HTTP_PORT
and over TLS at TLS_PORT. The reference is git's own clone of the same
server. Every command ends `; echo $?`, so each check reads deckard's exit
code as well as what it printed:

  clone over http                          0, every file's SHA-256 as git's,
                                           every symlink's target as git's
  status --short, fsck, log --oneline      clean, no errors, git's log
  fetch after the host commits more        0, origin/main is the new commit
  clone over https, system roots only      128, unknown issuer (the throwaway CA)
  clone over https, http.sslCAInfo set     0, every file's SHA-256 as git's

Every check prints one PASS or FAIL line. Exit 0 when every check passed,
1 otherwise, 3 when QEMU could not be started.
"""

from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shell_session import (  # noqa: E402
    Console, EXIT_MARKERS, NETD_CONFIGURED, PROMPT, _in_order, _lines,
    _listing, _ok,
)

HOST = "10.0.2.2"
FILES_PER_COMMAND = 4
GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Boot",
    "GIT_AUTHOR_EMAIL": "boot@example.com",
    "GIT_COMMITTER_NAME": "Boot",
    "GIT_COMMITTER_EMAIL": "boot@example.com",
}


def git(*args: str, cwd: str | None = None) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, env=GIT_ENV, check=True,
        capture_output=True, text=True,
    ).stdout


def manifest(root: str) -> dict[str, str]:
    """Every file under `root` outside .git: relative path -> SHA-256. A
    symlink is not a file here: links() has it."""
    found = {}
    for here, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in names:
            path = os.path.join(here, name)
            if os.path.islink(path):
                continue
            with open(path, "rb") as f:
                found[os.path.relpath(path, root)] = hashlib.sha256(f.read()).hexdigest()
    return found


def links(root: str) -> dict[str, str]:
    """Every symlink under `root` outside .git, to a file or a directory:
    relative path -> the target it holds."""
    found = {}
    for here, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in dirs + names:
            path = os.path.join(here, name)
            if os.path.islink(path):
                found[os.path.relpath(path, root)] = os.readlink(path)
    return found


def _ends(lines: list[str], want: list[str]) -> bool:
    """True when a command's output ends with exactly `want`. Only the tail
    is the command's own: a service's first log lines can land on the console
    before the first command's output."""
    return lines[-len(want):] == want


def checkout_matches(run, want: dict[str, str], guest_root: str, what: str) -> None:
    """The guest's sha256sum of every file against git's checkout."""
    paths = sorted(want)
    for i in range(0, len(paths), FILES_PER_COMMAND):
        batch = paths[i:i + FILES_PER_COMMAND]
        expect = [f"{want[p]}  {guest_root}/{p}" for p in batch]
        names = " ".join(f"{guest_root}/{p}" for p in batch)
        run(f"sha256sum {names}", f"{what}: {', '.join(batch)} match git's",
            lambda ls, expect=expect: _ends(ls, expect))


def links_match(run, want: dict[str, str], guest_root: str, what: str) -> None:
    """The guest's `stat -c %N` of every symlink: the link, not its target,
    holding git's text."""
    for p in sorted(want):
        expect = [f"'{guest_root}/{p}' -> '{want[p]}'"]
        run(f"stat -c %N {guest_root}/{p}", f"{what}: {p} links to {want[p]} as git's does",
            lambda ls, expect=expect: _ends(ls, expect))


def deckard_checks(run, ports: tuple[int, int, int], bare: str, src: str, work: str) -> None:
    http_port, tls_port, ca_port = ports
    reference = os.path.join(work, "reference")
    git("clone", "-q", f"http://127.0.0.1:{http_port}/repo.git", reference)
    want = manifest(reference)
    want_links = links(reference)
    subjects = git("log", "--format=%s", cwd=reference).split("\n")[:-1]
    assert "run.sh" in want and len(want) > 10
    assert want_links == {"CLAUDE.md": "AGENTS.md", "grablib": "projects/grab/lib"}, want_links

    run("export GIT_AUTHOR_NAME=Boot GIT_AUTHOR_EMAIL=boot@example.com "
        "GIT_COMMITTER_NAME=Boot GIT_COMMITTER_EMAIL=boot@example.com; echo $?",
        "identity exported", lambda ls: _ends(ls, ["0"]))

    run(f"deckard clone http://{HOST}:{http_port}/repo.git /tmp/plain; echo $?",
        "deckard clone over http exits 0", lambda ls: _ends(ls, ["0"]))
    checkout_matches(run, want, "/tmp/plain", "http clone")
    links_match(run, want_links, "/tmp/plain", "http clone")
    run("deckard -C /tmp/plain status --short; echo $?",
        "status --short: a clean checkout", lambda ls: _ends(ls, ["0"]) and len(ls) == 1)
    run("deckard -C /tmp/plain fsck; echo $?",
        "fsck finds nothing wrong", lambda ls: _ends(ls, ["0"]))
    run("deckard -C /tmp/plain log --oneline; echo $?",
        "log --oneline lists git's commits, newest first",
        lambda ls: [l.split(" ", 1)[1] for l in ls[:-1]][-len(subjects):] == subjects
        and ls[-1] == "0")

    with open(os.path.join(src, "added_later.txt"), "w") as f:
        f.write("committed after the clone\n")
    git("add", "-A", cwd=src)
    git("commit", "-q", "-m", "after the clone", cwd=src)
    git("push", "-q", bare, "main", cwd=src)
    newest = git("rev-parse", "--short", "HEAD", cwd=src).strip()
    run("deckard -C /tmp/plain fetch; echo $?",
        "deckard fetch exits 0", lambda ls: _ends(ls, ["0"]))
    run("deckard -C /tmp/plain log --oneline --max-count=1 origin/main; echo $?",
        "origin/main is the commit made after the clone",
        lambda ls: len(ls) >= 2 and newest in ls[-2] and ls[-1] == "0")

    run(f"deckard clone https://{HOST}:{tls_port}/repo.git /tmp/untrusted; echo $?",
        "clone over https with only the system roots is refused for its issuer (128)",
        lambda ls: _ends(ls, ["fatal: TLS: bad certificate: unknown issuer", "128"]))

    run(f"grab -s -o /tmp/ca.pem http://{HOST}:{ca_port}/ca.pem; echo $?",
        "the CA bundle is fetched over http", lambda ls: _ends(ls, ["0"]))
    run("export GIT_CONFIG_GLOBAL=/tmp/gitconfig; echo $?",
        "GIT_CONFIG_GLOBAL set", lambda ls: _ends(ls, ["0"]))
    run("deckard config --file /tmp/gitconfig --set http.sslCAInfo /tmp/ca.pem; echo $?",
        "http.sslCAInfo set", lambda ls: _ends(ls, ["0"]))
    run(f"deckard clone https://{HOST}:{tls_port}/repo.git /tmp/secure; echo $?",
        "deckard clone over verified https exits 0", lambda ls: _ends(ls, ["0"]))
    want_now = manifest(reference)
    want_now["added_later.txt"] = hashlib.sha256(b"committed after the clone\n").hexdigest()
    checkout_matches(run, want_now, "/tmp/secure", "https clone")
    links_match(run, want_links, "/tmp/secure", "https clone")


def main(argv: list[str]) -> int:
    if len(argv) < 9 or argv[7] != "--":
        print("usage: deckard_session.py LOG TIMEOUT HTTP_PORT TLS_PORT CA_PORT BARE SRC -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    ports = (int(argv[2]), int(argv[3]), int(argv[4]))
    bare, src = argv[5], argv[6]
    qemu = argv[8:]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    sock_dir = tempfile.mkdtemp(prefix="rz_deckard_", dir=os.environ.get("SOCK_DIR", "/tmp"))
    sock_path = os.path.join(sock_dir, "con.sock")
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(sock_path)
    srv.listen(1)
    srv.settimeout(30)
    qemu += ["-chardev", f"socket,id=con,path={sock_path}",
             "-serial", "none",
             "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600"]
    try:
        proc = subprocess.Popen(qemu, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as e:
        print(f"SETUP ERROR: could not start QEMU: {e}", file=sys.stderr)
        return 3

    rc = 0
    try:
        try:
            conn, _ = srv.accept()
        except TimeoutError:
            err = proc.stderr.read().decode(errors="replace") if proc.poll() is not None else ""
            print(f"FAIL: QEMU never connected its serial port {err.strip()}")
            return 1
        with open(log_path, "wb") as log, tempfile.TemporaryDirectory(prefix="rz_deckard_ref_") as work:
            con = Console(conn, log)
            if con.expect(PROMPT, timeout) is None:
                print(f"FAIL: no rzsh prompt within {timeout:.0f}s "
                      f"(guest stopped, panicked or hung up)")
                if proc.poll() is not None:
                    err = proc.stderr.read().decode(errors="replace").strip()
                    if err:
                        print(f"qemu exited {proc.returncode}: {err}")
                return 1
            if NETD_CONFIGURED not in con.seen and con.expect(NETD_CONFIGURED, timeout) is None:
                print(f"FAIL: netd logged no DHCP lease within {timeout:.0f}s")
                return 1
            time.sleep(1.0)          # let the lease line and its prompt redraw land

            def run(command: str, what: str, check) -> None:
                nonlocal rc
                con.type_line(command)
                out = con.expect(PROMPT, timeout)
                if out is None:
                    print(f"FAIL: `{command}`: no prompt afterwards within {timeout:.0f}s")
                    rc = 1
                    return
                lines = _listing(_lines(out[: -len(PROMPT)]))
                rc |= _ok(check(lines), what, out)

            deckard_checks(run, ports, bare, src, work)

            con.type_line("exit")
            tail = con.drain(timeout)
            try:
                qrc = proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                qrc = None
            rc |= _ok(_in_order(tail, EXIT_MARKERS) and qrc == 0,
                      "`exit`: rzsh returns to init (mode=shell) and the VM powers off",
                      tail)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        srv.close()
        try:
            os.unlink(sock_path)
            os.rmdir(sock_dir)
        except OSError:
            pass
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
