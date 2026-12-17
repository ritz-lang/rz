#!/usr/bin/env python3
"""Drive /bin/deckard in a Harland shell over the serial console.

    deckard_session.py LOG TIMEOUT HTTP_PORT TLS_PORT OTHER_PORT CA_PORT BARE SRC -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, waits for rzsh's prompt and netd's
DHCP lease, then clones BARE, which `git http-backend` serves on the host's
127.0.0.1 (the guest's 10.0.2.2 through slirp) over plain HTTP at HTTP_PORT
and over TLS at TLS_PORT, whose leaf names only git.corp.test. The guest
dials git.corp.test, a name only its resolver knows (the boot script's DNS
fixture through resolvd); OTHER_PORT is a TLS server whose leaf names
another host. The reference is git's own clone of the same server. Every
command ends `; echo $?`, so each check reads deckard's exit code as well
as what it printed:

  clone over http                          0, every file's SHA-256 as git's,
                                           every symlink's target as git's
  status --short, fsck, log --oneline      clean, no errors, git's log
  add, commit, push over http              0; host git: fsck --strict, main is
                                           the guest's HEAD, its diff and modes
  fetch after the host commits more        0, origin/main is the new commit
  push of a commit beside the host's       git's refusal and exit code, main kept
  clone over https, system roots only      128, unknown issuer (the throwaway CA)
  clone over https, http.sslCAInfo set     0, every file's SHA-256 as git's
  add, commit, push over https             as over http
  clone from a leaf for another name       128, the host dialled named
  clone from a name with no address        128, the name named

The guest's author is the user.name and user.email of its own gitconfig.

Every check prints one PASS or FAIL line. Exit 0 when every check passed,
1 otherwise, 3 when QEMU could not be started.
"""

from __future__ import annotations

import hashlib
import os
import re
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

HOST = "git.corp.test"
UNRESOLVABLE = "nxdomain.test"
FILES_PER_COMMAND = 4
DOC = "projects/deckard/docs/DESIGN.md"
GUEST_NAME = "Harland Guest"
GUEST_EMAIL = "guest@harland.example"
GUEST_IDENT = f"{GUEST_NAME} <{GUEST_EMAIL}>"
COMMIT_LINE = re.compile(r"^commit ([0-9a-f]{40})\b")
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


def git_status(*args: str, cwd: str | None = None) -> subprocess.CompletedProcess:
    """git's exit code and output, for a command that may fail."""
    return subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV,
                          capture_output=True, text=True)


def _shown(text: str) -> list[str]:
    """Text as the console listing shows it: lines stripped, blanks dropped."""
    return [ln.strip() for ln in text.split("\n") if ln.strip()]


def _diff_of(lines: list[str]) -> list[str]:
    """A `show`'s diff: everything from its first `diff --git` line."""
    for i, line in enumerate(lines):
        if line.startswith("diff --git "):
            return lines[i:]
    return []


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


def guest_commit(run, repo: str, name: str) -> tuple[str, list[str]]:
    """On the guest: edit a tracked file, add an executable script and a new
    directory, `deckard add` and `deckard commit` them. Returns the commit's
    id and the diff `deckard show` prints for it."""
    def step(command: str, what: str) -> None:
        run(f"{command}; echo $?", f"{name}: {what}", lambda ls: _ends(ls, ["0"]))

    step(f"echo edited on harland for {name} >> {repo}/{DOC}", "a tracked file edited")
    step(f"mkdir -p {repo}/{name}/nested", "a new directory made")
    step(f"echo a file in a new directory > {repo}/{name}/nested/notes.txt", "a file written in it")
    step(f"echo echo pushed over {name} > {repo}/{name}.sh", "a script written")
    step(f"chmod 755 {repo}/{name}.sh", "the script made executable")
    step(f"deckard -C {repo} add {DOC} {name}.sh {name}", "deckard add exits 0")
    step(f'deckard -C {repo} commit -m "pushed from harland over {name}"', "deckard commit -m exits 0")
    log = run(f"deckard -C {repo} log --max-count=1; echo $?",
              f"{name}: the commit's author is the guest gitconfig's user",
              lambda ls: _ends(ls, ["0"]) and f"Author: {GUEST_IDENT}" in ls)
    head = next((m.group(1) for m in map(COMMIT_LINE.match, log) if m), "")
    shown = run(f"deckard -C {repo} show; echo $?", f"{name}: deckard show prints the commit's diff",
                lambda ls: _ends(ls, ["0"]) and _diff_of(ls) != [])
    return head, _diff_of(shown[:-1])


def pushed_as_committed(verdict, bare: str, head: str, diff: list[str], name: str) -> None:
    """Host git's view of what the guest pushed: a sound repository whose main
    is the guest's commit, with the guest's diff and modes."""
    fsck = git_status("-C", bare, "fsck", "--strict")
    verdict(fsck.returncode == 0, f"{name} push: host git fsck --strict passes on the served repository",
            fsck.stdout + fsck.stderr)
    ref = git_status("-C", bare, "rev-parse", "refs/heads/main").stdout.strip()
    verdict(head != "" and ref == head, f"{name} push: the served main is the guest's HEAD", f"{ref} != {head}")
    raw = git_status("-C", bare, "diff-tree", "-r", "--no-commit-id", ref).stdout
    changes = {}
    for line in raw.splitlines():
        meta, _, path = line.partition("\t")
        old_mode, new_mode, _, _, status = meta.lstrip(":").split()
        changes[path] = (old_mode, new_mode, status)
    want = {DOC: ("100644", "100644", "M"),
            f"{name}.sh": ("000000", "100755", "A"),
            f"{name}/nested/notes.txt": ("000000", "100644", "A")}
    verdict(changes == want, f"{name} push: the pushed commit's paths and modes are the guest's",
            f"unexpected {sorted(set(changes.items()) - set(want.items()))}, "
            f"missing {sorted(set(want.items()) - set(changes.items()))}")
    patch = _shown(git_status("-C", bare, "log", "-p", "-1", "--format=", ref).stdout)
    verdict(patch != [] and patch == diff, f"{name} push: host git log -p matches the guest's diff",
            "\n".join(patch))
    author = git_status("-C", bare, "log", "-1", "--format=%an <%ae>", ref).stdout.strip()
    verdict(author == GUEST_IDENT, f"{name} push: the pushed commit's author is the guest's", author)


def git_refused_push(work: str, http_port: int) -> tuple[int, list[str]]:
    """What git prints, and its exit code, pushing a commit that does not
    descend from the served main: the reference a refused deckard push matches."""
    url = f"http://127.0.0.1:{http_port}/repo.git"
    clone = os.path.join(work, "diverged")
    git("clone", "-q", url, clone)
    git("reset", "-q", "--hard", "HEAD~1", cwd=clone)
    with open(os.path.join(clone, DOC), "a") as f:
        f.write("diverged on the host\n")
    git("commit", "-q", "-am", "diverged", cwd=clone)
    push = git_status("push", cwd=clone)
    return push.returncode, _shown(push.stderr.replace(f"127.0.0.1:{http_port}", f"{HOST}:{http_port}"))


def deckard_checks(run, verdict, ports: tuple[int, int, int], bare: str, src: str, work: str) -> None:
    http_port, tls_port, other_port, ca_port = ports
    reference = os.path.join(work, "reference")
    git("clone", "-q", f"http://127.0.0.1:{http_port}/repo.git", reference)
    want = manifest(reference)
    want_links = links(reference)
    subjects = git("log", "--format=%s", cwd=reference).split("\n")[:-1]
    assert "run.sh" in want and len(want) > 10
    assert want_links == {"CLAUDE.md": "AGENTS.md", "grablib": "projects/grab/lib"}, want_links

    # The guest's identity comes from its global gitconfig, which later also
    # names the CA bundle.
    run("export GIT_CONFIG_GLOBAL=/tmp/gitconfig; echo $?",
        "GIT_CONFIG_GLOBAL set", lambda ls: _ends(ls, ["0"]))
    run(f'deckard config --file /tmp/gitconfig --set user.name "{GUEST_NAME}"; echo $?',
        "user.name set in the guest gitconfig", lambda ls: _ends(ls, ["0"]))
    run(f"deckard config --file /tmp/gitconfig --set user.email {GUEST_EMAIL}; echo $?",
        "user.email set in the guest gitconfig", lambda ls: _ends(ls, ["0"]))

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

    head, diff = guest_commit(run, "/tmp/plain", "http")
    run("deckard -C /tmp/plain push; echo $?",
        "deckard push over http exits 0", lambda ls: _ends(ls, ["0"]))
    pushed_as_committed(verdict, bare, head, diff, "http")

    # The host commits on top of what the guest pushed.
    git("pull", "-q", "--ff-only", bare, "main", cwd=src)
    with open(os.path.join(src, "added_later.txt"), "w") as f:
        f.write("committed after the clone\n")
    git("add", "-A", cwd=src)
    git("commit", "-q", "-m", "after the clone", cwd=src)
    git("push", "-q", bare, "main", cwd=src)
    newest = git("rev-parse", "HEAD", cwd=src).strip()
    run("deckard -C /tmp/plain fetch; echo $?",
        "deckard fetch exits 0", lambda ls: _ends(ls, ["0"]))
    run("deckard -C /tmp/plain log --oneline --max-count=1 origin/main; echo $?",
        "origin/main is the commit made after the clone",
        lambda ls: len(ls) >= 2 and newest[:7] in ls[-2] and ls[-1] == "0")

    # A guest commit beside the host's: the push is refused as git refuses it.
    git_rc, git_says = git_refused_push(work, http_port)
    verdict(git_rc == 1 and any("[rejected]" in l for l in git_says),
            "host git refuses the same non-fast-forward push (1)", "\n".join(git_says))
    run(f"echo diverged on harland >> /tmp/plain/{DOC}; echo $?",
        "non-fast-forward: a tracked file edited", lambda ls: _ends(ls, ["0"]))
    run(f"deckard -C /tmp/plain add {DOC}; echo $?",
        "non-fast-forward: the edit added", lambda ls: _ends(ls, ["0"]))
    run('deckard -C /tmp/plain commit -m "diverged"; echo $?',
        "non-fast-forward: a commit beside the host's", lambda ls: _ends(ls, ["0"]))
    run("deckard -C /tmp/plain push; echo $?",
        "non-fast-forward: deckard push prints git's refusal and exits as git does",
        lambda ls: _ends(ls, git_says + [str(git_rc)]))
    verdict(git("-C", bare, "rev-parse", "refs/heads/main").strip() == newest,
            "non-fast-forward: the served main is unchanged")

    run(f"deckard clone https://{HOST}:{tls_port}/repo.git /tmp/untrusted; echo $?",
        "clone over https with only the system roots is refused for its issuer (128)",
        lambda ls: _ends(ls, ["fatal: TLS: bad certificate: unknown issuer", "128"]))

    run(f"grab -s -o /tmp/ca.pem http://{HOST}:{ca_port}/ca.pem; echo $?",
        "the CA bundle is fetched over http", lambda ls: _ends(ls, ["0"]))
    run("deckard config --file /tmp/gitconfig --set http.sslCAInfo /tmp/ca.pem; echo $?",
        "http.sslCAInfo set", lambda ls: _ends(ls, ["0"]))
    run(f"deckard clone https://{HOST}:{tls_port}/repo.git /tmp/secure; echo $?",
        "deckard clone over verified https exits 0", lambda ls: _ends(ls, ["0"]))
    served = os.path.join(work, "served-now")
    git("clone", "-q", bare, served)
    checkout_matches(run, manifest(served), "/tmp/secure", "https clone")
    links_match(run, want_links, "/tmp/secure", "https clone")

    head, diff = guest_commit(run, "/tmp/secure", "https")
    run("deckard -C /tmp/secure push; echo $?",
        "deckard push over verified https exits 0", lambda ls: _ends(ls, ["0"]))
    pushed_as_committed(verdict, bare, head, diff, "https")

    run(f"deckard clone https://{HOST}:{other_port}/repo.git /tmp/elsewhere; echo $?",
        "clone over https from a leaf for another name is refused naming the host (128)",
        lambda ls: _ends(ls, [f"fatal: TLS: certificate does not match the host name '{HOST}'", "128"]))
    run(f"deckard clone https://{UNRESOLVABLE}:{tls_port}/repo.git /tmp/nowhere; echo $?",
        "clone from a name with no address is refused naming it (128)",
        lambda ls: _ends(ls, [f"fatal: cannot resolve '{UNRESOLVABLE}': no address for this host", "128"]))
    run("stat -c %N /tmp/elsewhere /tmp/nowhere; echo $?",
        "the refused clones leave no directory",
        lambda ls: ls[-1] != "0" and not any(l.startswith("'/tmp/") for l in ls))


def main(argv: list[str]) -> int:
    if len(argv) < 10 or argv[8] != "--":
        print("usage: deckard_session.py LOG TIMEOUT HTTP_PORT TLS_PORT OTHER_PORT CA_PORT BARE SRC -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    ports = (int(argv[2]), int(argv[3]), int(argv[4]), int(argv[5]))
    bare, src = argv[6], argv[7]
    qemu = argv[9:]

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

            def run(command: str, what: str, check) -> list[str]:
                """Type `command`, check what it printed; returns those lines."""
                nonlocal rc
                con.type_line(command)
                out = con.expect(PROMPT, timeout)
                if out is None:
                    print(f"FAIL: `{command}`: no prompt afterwards within {timeout:.0f}s")
                    rc = 1
                    return []
                lines = _listing(_lines(out[: -len(PROMPT)]))
                rc |= _ok(check(lines), what, out)
                return lines

            def verdict(cond: bool, what: str, detail: str = "") -> None:
                """A check made on the host, reported as a guest one is."""
                nonlocal rc
                rc |= _ok(cond, what, detail.encode())

            deckard_checks(run, verdict, ports, bare, src, work)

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
