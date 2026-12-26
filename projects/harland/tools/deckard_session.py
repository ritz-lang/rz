#!/usr/bin/env python3
"""Drive /bin/deckard in a Harland shell over the serial console.

    deckard_session.py LOG TIMEOUT HTTP_PORT TLS_PORT OTHER_PORT CA_PORT AUTH_PORT BARE SRC -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, waits for rzsh's prompt and netd's
DHCP lease, then clones BARE, which `git http-backend` serves on the host's
127.0.0.1 (the guest's 10.0.2.2 through slirp) over plain HTTP at HTTP_PORT
and over TLS at TLS_PORT, whose leaf names only git.corp.test. The guest
dials git.corp.test, a name only its resolver knows (the boot script's DNS
fixture through resolvd); OTHER_PORT is a TLS server whose leaf names
another host. AUTH_PORT serves BARE over HTTP behind Basic auth for the
user `boot` and the password in $DECKARD_AUTH_SECRET; CA_PORT also serves
`credential-answer`, a helper's answer naming them. The reference is git's
own clone of the same server, and git's own words for a refused login.
Every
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
  clone behind Basic auth, no credential   git's words with no prompt, 128
  clone with a wrong password in the URL   git's refusal, 128
  clone with the password in the URL,      0; ~/.git-credentials is the line
    credential.helper store                git credential-store writes
  clone with no userinfo, the same helper  0: the store supplies the login
  clone with a helper program              0: the platform's shell runs it
  the serial log                           the password only where typed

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
    Console, EXIT_MARKERS, NETD_CONFIGURED, PROMPT, TYPE_BURST_MAX, before_prompt, _in_order,
    _lines, _listing, _ok,
)

HOST = "git.corp.test"
UNRESOLVABLE = "nxdomain.test"
FILES_PER_COMMAND = 4
DOC = "projects/deckard/docs/DESIGN.md"
GUEST_NAME = "Harland Guest"
GUEST_EMAIL = "guest@harland.example"
GUEST_IDENT = f"{GUEST_NAME} <{GUEST_EMAIL}>"
AUTH_USER = "boot"
AUTH_SECRET_ENV = "DECKARD_AUTH_SECRET"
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


def _batches(paths: list[str], guest_root: str) -> list[list[str]]:
    """`paths` in order, at most FILES_PER_COMMAND to a batch, each batch's
    `sha256sum` line short enough to type: with its "\\r", no longer than
    the guest's TYPE_BURST_MAX-byte line. A path too long for any line goes
    alone, and typing it fails loudly."""
    batches: list[list[str]] = []
    batch: list[str] = []
    length = len("sha256sum") + 1                    # the line's "\r"
    for p in paths:
        more = 1 + len(f"{guest_root}/{p}".encode())  # " " and the name
        if batch and (len(batch) == FILES_PER_COMMAND or length + more > TYPE_BURST_MAX):
            batches.append(batch)
            batch = []
            length = len("sha256sum") + 1
        batch.append(p)
        length += more
    if batch:
        batches.append(batch)
    return batches


def checkout_matches(run, want: dict[str, str], guest_root: str, what: str) -> None:
    """The guest's sha256sum of every file against git's checkout."""
    for batch in _batches(sorted(want), guest_root):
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


def pushed_as_committed(verdict, bare: str, head: str, diff: list[str], name: str,
                        branch: str = "main") -> None:
    """Host git's view of what the guest pushed: a sound repository whose
    `branch` is the guest's commit, with the guest's diff and modes."""
    fsck = git_status("-C", bare, "fsck", "--strict")
    verdict(fsck.returncode == 0, f"{name} push: host git fsck --strict passes on the served repository",
            fsck.stdout + fsck.stderr)
    ref = git_status("-C", bare, "rev-parse", "--verify", "-q", f"refs/heads/{branch}").stdout.strip()
    verdict(head != "" and ref == head, f"{name} push: the served {branch} is the guest's HEAD",
            f"{ref} != {head}")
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


def git_auth_refusal(url: str, auth_port: int) -> tuple[int, str]:
    """git's exit code and last word cloning `url` from the Basic server with
    no prompt, the host named as the guest names it."""
    env = {k: v for k, v in GIT_ENV.items() if k not in ("GIT_ASKPASS", "SSH_ASKPASS")}
    clone = subprocess.run(["git", "-c", "credential.helper=", "-c", "core.askPass=", "clone", url,
                            tempfile.mkdtemp(prefix="rz_deckard_denied_")],
                           env={**env, "GIT_TERMINAL_PROMPT": "0"}, capture_output=True, text=True)
    said = _shown(clone.stderr.replace(f"127.0.0.1:{auth_port}", f"{HOST}:{auth_port}"))
    return clone.returncode, said[-1] if said else ""


def git_stored_line_sha256(auth_port: int, secret: str, work: str) -> str:
    """The SHA-256 of the file `git credential-store` writes for boot's login
    to the Basic server, as the guest names it."""
    path = os.path.join(work, "git-credentials")
    subprocess.run(["git", "credential-store", f"--file={path}", "store"], env=GIT_ENV, check=True,
                   input=f"protocol=http\nhost={HOST}:{auth_port}\nusername={AUTH_USER}\npassword={secret}\n\n",
                   text=True, capture_output=True)
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def credential_checks(run, verdict, auth_port: int, ca_port: int, bare: str, work: str) -> None:
    """Clones from the server behind Basic auth: refused as git refuses them,
    then a login from the URL that the built-in store keeps and later
    supplies, then one a helper program supplies through the platform's
    shell."""
    secret = os.environ[AUTH_SECRET_ENV]
    head = git("-C", bare, "rev-parse", "--short=7", "refs/heads/main").strip()
    site = f"http://{HOST}:{auth_port}"

    def cloned(path: str, what: str) -> None:
        run(f"deckard -C {path} log --oneline --max-count=1; echo $?",
            f"{what}: the clone holds the served main",
            lambda ls: len(ls) >= 2 and ls[-2].startswith(head) and ls[-1] == "0")

    for userinfo, name, what in (("", "anonymous", "no credential"),
                                 (f"{AUTH_USER}:wrong@", "denied", "a wrong password")):
        rc, said = git_auth_refusal(f"http://{userinfo}127.0.0.1:{auth_port}/repo.git", auth_port)
        verdict(rc == 128 and said.startswith("fatal: "), f"basic auth, {what}: host git refuses it (128)", said)
        run(f"deckard clone http://{userinfo}{HOST}:{auth_port}/repo.git /tmp/{name}; echo $?",
            f"basic auth, {what}: deckard refuses it in git's words and exit code",
            lambda ls, said=said, rc=rc: _ends(ls, [said, str(rc)]))

    run("export HOME=/tmp; echo $?", "HOME set", lambda ls: _ends(ls, ["0"]))
    run("deckard config --file /tmp/gitconfig --set credential.helper store; echo $?",
        "credential.helper store set", lambda ls: _ends(ls, ["0"]))
    run(f"deckard clone http://{AUTH_USER}:{secret}@{HOST}:{auth_port}/repo.git /tmp/token; echo $?",
        "basic auth, the password in the URL: deckard clone exits 0", lambda ls: _ends(ls, ["0"]))
    cloned("/tmp/token", "basic auth, the password in the URL")
    stored = git_stored_line_sha256(auth_port, secret, work)
    run("sha256sum /tmp/.git-credentials",
        "credential.helper store: ~/.git-credentials is the line git credential-store writes",
        lambda ls: _ends(ls, [f"{stored}  /tmp/.git-credentials"]))
    run(f"deckard clone {site}/repo.git /tmp/stored; echo $?",
        "credential.helper store: a clone with no userinfo gets the stored login", lambda ls: _ends(ls, ["0"]))
    cloned("/tmp/stored", "credential.helper store")

    run(f"grab -s -o /tmp/credential-answer http://{HOST}:{ca_port}/credential-answer; echo $?",
        "a helper program's answer is fetched over http", lambda ls: _ends(ls, ["0"]))
    run('deckard config --file /tmp/gitconfig --set credential.helper "!cat /tmp/credential-answer; true"; echo $?',
        "credential.helper set to a shell command line", lambda ls: _ends(ls, ["0"]))
    run(f"deckard clone {site}/repo.git /tmp/program; echo $?",
        "a helper program run by the platform's shell supplies the login", lambda ls: _ends(ls, ["0"]))
    cloned("/tmp/program", "a helper program")
    run("deckard config --file /tmp/gitconfig --unset credential.helper; echo $?",
        "credential.helper unset", lambda ls: _ends(ls, ["0"]))


def secret_only_where_typed(verdict, log_path: str) -> None:
    """The password reaches the serial log only in the command typed with it."""
    secret = os.environ[AUTH_SECRET_ENV].encode()
    typed = f"deckard clone http://{AUTH_USER}:".encode()
    with open(log_path, "rb") as f:
        leaked = [ln for ln in f.read().split(b"\n") if secret in ln and typed not in ln]
    verdict(leaked == [], "the password is on the serial log only where it was typed",
            f"{len(leaked)} other line(s) carry it")


def deckard_checks(run, verdict, ports: tuple[int, ...], bare: str, src: str, work: str) -> None:
    http_port, tls_port, other_port, ca_port, auth_port = ports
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
    credential_checks(run, verdict, auth_port, ca_port, bare, work)
    run("stat -c %N /tmp/elsewhere /tmp/nowhere /tmp/anonymous /tmp/denied; echo $?",
        "the refused clones leave no directory",
        lambda ls: ls[-1] != "0" and not any(l.startswith("'/tmp/") for l in ls))


def main(argv: list[str]) -> int:
    if len(argv) < 11 or argv[9] != "--" or AUTH_SECRET_ENV not in os.environ:
        print("usage: DECKARD_AUTH_SECRET=... deckard_session.py LOG TIMEOUT HTTP_PORT TLS_PORT OTHER_PORT"
              " CA_PORT AUTH_PORT BARE SRC -- QEMU_ARGV...", file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    ports = tuple(int(port) for port in argv[2:7])
    bare, src = argv[7], argv[8]

    def checks(run, verdict, work: str) -> None:
        deckard_checks(run, verdict, ports, bare, src, work)
        secret_only_where_typed(verdict, log_path)

    return boot_and_check(log_path, timeout, argv[10:], checks)


def boot_and_check(log_path: str, timeout: float, qemu: list[str], checks,
                   console=Console) -> int:
    """Boot `qemu` with COM1 on a socket, wait for rzsh and netd's lease,
    then call `checks(run, verdict, work)`: `run` types a command and checks
    its output, `verdict` reports a host-side check, `work` is a scratch
    directory. `console(conn, log)` makes the Console on COM1. Ends with
    `exit` and the VM's power-off. 0 when every check passed, 1 otherwise, 3
    when QEMU could not be started."""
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
            con = console(conn, log)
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

            def run(command: str, what: str, check, wait: float | None = None) -> list[str]:
                """Type `command`, check what it printed; returns those lines.
                `wait` overrides the boot's timeout for a long command."""
                nonlocal rc
                limit = timeout if wait is None else wait
                con.type_line(command)
                out = con.expect(PROMPT, limit)
                if out is None:
                    print(f"FAIL: `{command}`: no prompt afterwards within {limit:.0f}s")
                    rc = 1
                    return []
                lines = _listing(_lines(before_prompt(out)))
                rc |= _ok(check(lines), what, out)
                return lines

            def verdict(cond: bool, what: str, detail: str = "") -> None:
                """A check made on the host, reported as a guest one is."""
                nonlocal rc
                rc |= _ok(cond, what, detail.encode())

            checks(run, verdict, work)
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
