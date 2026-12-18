#!/usr/bin/env python3
"""Drive /bin/deckard on a booted Harland guest against git over ssh.

    deckard_ssh_session.py LOG TIMEOUT SSH_PORT SSH_USER BARE SRC -- QEMU_ARGV...

test_deckard_ssh_boot.sh starts a hermetic OpenSSH sshd on the host's
loopback (projects/ssh/test/harness/harness.py) whose user's shell runs
git-upload-pack and git-receive-pack on BARE, a bare repository built from
SRC; the guest reaches it at 10.0.2.2:SSH_PORT through QEMU's user network.
The image carries the key sshd authorizes at /keys/id_ed25519 and the
server's host key in /home/guest/.ssh/known_hosts. The guest's
core.sshCommand names the key with -i, as git's users do.

The checks, each one PASS or FAIL line:
  - `deckard clone ssh://USER@10.0.2.2:PORT/BARE`: every file's SHA-256 and
    every symlink's target match git's own clone, status is clean, fsck
    passes;
  - a commit (an edit, an executable, a new directory) pushed over ssh:
    host git fsck --strict passes and reads back the guest's HEAD, diff,
    modes and author;
  - a fetch over ssh brings the commit the host made after the clone;
  - an scp-like `USER@10.0.2.2:BARE` clone (the port from core.sshCommand's
    -p) matches git's clone of the served repository byte for byte;
  - with no known_hosts entry for the server, strict checking refuses the
    clone in ssh's words, deckard exits 128 as git does and leaves no
    directory.

Exit 0 when every check passed, 1 otherwise, 3 when QEMU could not be
started.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deckard_session import (  # noqa: E402
    GUEST_EMAIL, GUEST_NAME, _ends, boot_and_check, checkout_matches, git,
    guest_commit, links, links_match, manifest, pushed_as_committed,
)

HOST = "10.0.2.2"
HOME = "/home/guest"
KEY = "/keys/id_ed25519"
NO_KNOWN_HOSTS = f"{HOME}/.ssh/known_hosts_none"
HOST_KEY_REFUSAL = "Host key verification failed."
GIT_HANGUP_LAST = "and the repository exists."
EXIT_FATAL = "128"


def ssh_checks(run, verdict, port: int, user: str, bare: str, src: str, work: str) -> None:
    reference = os.path.join(work, "reference")
    git("clone", "-q", bare, reference)
    want = manifest(reference)
    want_links = links(reference)
    assert "run.sh" in want and len(want) > 10
    assert want_links == {"CLAUDE.md": "AGENTS.md", "grablib": "projects/grab/lib"}, want_links

    def ok(command: str, what: str) -> list[str]:
        return run(f"{command}; echo $?", what, lambda ls: _ends(ls, ["0"]))

    def ssh_command(extra: str) -> None:
        ok(f'deckard config --file /tmp/gitconfig --set core.sshCommand "ssh -i {KEY}{extra}"',
           f"core.sshCommand names the key{extra}")

    # ssh.harland.exec reads ~/.ssh under HOME; identity and the ssh command
    # come from the guest's global gitconfig.
    ok(f"export HOME={HOME}", "HOME set")
    ok("export GIT_CONFIG_GLOBAL=/tmp/gitconfig", "GIT_CONFIG_GLOBAL set")
    ok(f'deckard config --file /tmp/gitconfig --set user.name "{GUEST_NAME}"', "user.name set")
    ok(f"deckard config --file /tmp/gitconfig --set user.email {GUEST_EMAIL}", "user.email set")
    ssh_command("")

    url = f"ssh://{user}@{HOST}:{port}{bare}"
    ok(f"deckard clone {url} /tmp/sshurl", "deckard clone over ssh:// exits 0")
    checkout_matches(run, want, "/tmp/sshurl", "ssh:// clone")
    links_match(run, want_links, "/tmp/sshurl", "ssh:// clone")
    run("deckard -C /tmp/sshurl status --short; echo $?",
        "ssh:// clone: status --short is clean", lambda ls: _ends(ls, ["0"]) and len(ls) == 1)
    ok("deckard -C /tmp/sshurl fsck", "ssh:// clone: fsck finds nothing wrong")

    head, diff = guest_commit(run, "/tmp/sshurl", "ssh")
    ok("deckard -C /tmp/sshurl push", "deckard push over ssh exits 0")
    pushed_as_committed(verdict, bare, head, diff, "ssh")

    # The host commits on top of what the guest pushed.
    git("pull", "-q", "--ff-only", bare, "main", cwd=src)
    with open(os.path.join(src, "added_later.txt"), "w") as f:
        f.write("committed after the clone\n")
    git("add", "-A", cwd=src)
    git("commit", "-q", "-m", "after the clone", cwd=src)
    git("push", "-q", bare, "main", cwd=src)
    newest = git("rev-parse", "HEAD", cwd=src).strip()
    ok("deckard -C /tmp/sshurl fetch", "deckard fetch over ssh exits 0")
    run("deckard -C /tmp/sshurl log --oneline --max-count=1 origin/main; echo $?",
        "fetch over ssh: origin/main is the commit made after the clone",
        lambda ls: len(ls) >= 2 and newest[:7] in ls[-2] and ls[-1] == "0")

    # scp-like: no port in the URL, so the ssh command carries it.
    served = os.path.join(work, "served-now")
    git("clone", "-q", bare, served)
    ssh_command(f" -p {port}")
    ok(f"deckard clone {user}@{HOST}:{bare} /tmp/scplike", "deckard clone over an scp-like URL exits 0")
    checkout_matches(run, manifest(served), "/tmp/scplike", "scp-like clone")
    links_match(run, want_links, "/tmp/scplike", "scp-like clone")

    # A server whose key the guest has never seen.
    ssh_command(f" -o UserKnownHostsFile={NO_KNOWN_HOSTS} -o StrictHostKeyChecking=yes")
    run(f"deckard clone {url} /tmp/unknown; echo $?",
        "an unknown host key is refused in ssh's words, and deckard exits 128 as git does",
        lambda ls: HOST_KEY_REFUSAL in ls and _ends(ls, [GIT_HANGUP_LAST, EXIT_FATAL]))
    run("stat -c %N /tmp/unknown; echo $?", "the refused clone leaves no directory",
        lambda ls: ls[-1] != "0" and not any(line.startswith("'/tmp/") for line in ls))


def main(argv: list[str]) -> int:
    if len(argv) < 8 or argv[6] != "--":
        print("usage: deckard_ssh_session.py LOG TIMEOUT SSH_PORT SSH_USER BARE SRC -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    port, user, bare, src = int(argv[2]), argv[3], argv[4], argv[5]

    def checks(run, verdict, work: str) -> None:
        ssh_checks(run, verdict, port, user, bare, src, work)

    return boot_and_check(log_path, timeout, argv[7:], checks)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
