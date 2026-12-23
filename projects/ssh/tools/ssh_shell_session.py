#!/usr/bin/env python3
"""Drive /bin/ssh-keygen and /bin/ssh in rzsh on a booted Indium guest.

    ssh_shell_session.py LOG TIMEOUT SSH_PORT SSH_USER SSHD_DIR -- QEMU_ARGV...

test_ssh_shell_boot.sh starts a hermetic OpenSSH sshd on the host's loopback
(test/harness/harness.py) in SSHD_DIR; the guest reaches it at
10.0.2.2:SSH_PORT through QEMU's user network. The guest starts with no key
and no known_hosts. The checks, each one PASS or FAIL line:

  - `ssh-keygen -t ed25519 -N '' -f /tmp/k` exits 0, and the host's OpenSSH
    reads the same fingerprint from the public key the guest prints. The
    host then authorizes that key;
  - StrictHostKeyChecking=yes refuses the unknown host key and exits 255;
  - the default, `ask`, shows its fingerprint and takes no answer from a
    pipe, so `echo yes |` is refused too;
  - StrictHostKeyChecking=accept-new records the key, and `uname -a` prints
    the host's own uname and exits 0; ~/.ssh/known_hosts holds the server's
    key;
  - a second login under StrictHostKeyChecking=yes finds that entry, passes
    every word of the command, and returns the command's exit status;
  - `-n` ends the command's stdin at once;
  - under accept-new a known_hosts entry with another key for the host is
    refused, and exits 255.

Exit 0 when every check passed, 1 otherwise, 3 when QEMU could not be
started.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harland" / "tools"))
from deckard_session import _ends, boot_and_check  # noqa: E402

HOST = "10.0.2.2"
KEY = "/tmp/k"
KNOWN_HOSTS = "~/.ssh/known_hosts"
CHANGED = "/tmp/changed_hosts"
EXIT_REFUSED = "255"


def fingerprint(public_key: Path) -> str:
    """The SHA256 fingerprint the host's OpenSSH gives `public_key`."""
    printed = subprocess.run(["ssh-keygen", "-l", "-f", str(public_key)],
                             check=True, capture_output=True, text=True)
    return printed.stdout.split()[1]


def host_uname() -> str:
    return subprocess.run(["uname", "-a"], check=True, capture_output=True, text=True).stdout.strip()


def has(lines: list[str], text: str) -> bool:
    return any(text in line for line in lines)


def ssh_checks(run, port: int, user: str, sshd_dir: Path, work: Path) -> None:
    known_as = f"[{HOST}]:{port}"
    added = f"Permanently added '{known_as}' (ED25519)"

    def ssh(options: str, command: str) -> str:
        return f"ssh -i {KEY} {options} -p {port} {user}@{HOST} {command}; echo $?"

    run(f"ssh-keygen -t ed25519 -N '' -f {KEY}; echo $?", "ssh-keygen makes a key and exits 0",
        lambda ls: has(ls, f"Your identification has been saved in {KEY}") and _ends(ls, ["0"]))
    shown = run(f"cat {KEY}.pub", "the public key is one ssh-ed25519 line",
                lambda ls: len(ls) == 1 and ls[0].startswith("ssh-ed25519 "))
    if len(shown) != 1:
        return
    public_key = work / "k.pub"
    public_key.write_text(shown[0] + "\n")
    want = fingerprint(public_key)
    run(f"ssh-keygen -l -f {KEY}", "the host's ssh-keygen reads the same fingerprint",
        lambda ls: has(ls, want))
    with open(sshd_dir / "authorized_keys", "a") as authorized:
        authorized.write(shown[0] + "\n")

    run(ssh("-o StrictHostKeyChecking=yes", "'uname -a'"),
        "strict checking refuses an unknown host key",
        lambda ls: has(ls, f"No ED25519 host key is known for {known_as}")
        and _ends(ls, ["Host key verification failed.", EXIT_REFUSED]))

    server_key = " ".join((sshd_dir / "host_ed25519.pub").read_text().split()[:2])
    server_fingerprint = fingerprint(sshd_dir / "host_ed25519.pub")
    run(f"echo yes | {ssh('', 'true')}",
        "by default a pipe cannot answer for an unknown host key: refused",
        lambda ls: has(ls, server_fingerprint) and has(ls, "Host key verification failed.")
        and not has(ls, "Permanently added") and _ends(ls, [EXIT_REFUSED]))

    uname = host_uname()
    run(ssh("-o StrictHostKeyChecking=accept-new", "'uname -a'"),
        "accept-new records the key, and uname -a prints the host's and exits 0",
        lambda ls: has(ls, added) and _ends(ls, [uname, "0"]))
    run(f"cat {KNOWN_HOSTS}", "known_hosts holds the server's key",
        lambda ls: ls == [f"{known_as} {server_key}"])

    run(ssh("-o StrictHostKeyChecking=yes", "echo one two '; exit 7'"),
        "the recorded key passes strict checking; every word runs and the status comes back",
        lambda ls: not has(ls, "Permanently added") and _ends(ls, ["one two", "7"]))
    run(ssh("-n", "'cat; echo ended'"), "-n ends the command's stdin at once",
        lambda ls: _ends(ls, ["ended", "0"]))

    other_key = " ".join(shown[0].split()[:2])
    run(f"echo '{known_as} {other_key}' > {CHANGED}", "a known_hosts with another key",
        lambda ls: ls == [])
    run(ssh(f"-o StrictHostKeyChecking=accept-new -o UserKnownHostsFile={CHANGED}", "true"),
        "accept-new refuses a changed host key",
        lambda ls: has(ls, "REMOTE HOST IDENTIFICATION HAS CHANGED")
        and _ends(ls, ["Host key verification failed.", EXIT_REFUSED]))


def main(argv: list[str]) -> int:
    if len(argv) < 7 or argv[5] != "--":
        print("usage: ssh_shell_session.py LOG TIMEOUT SSH_PORT SSH_USER SSHD_DIR -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout, port, user, sshd_dir = argv[0], float(argv[1]), int(argv[2]), argv[3], argv[4]

    def checks(run, _verdict, work: str) -> None:
        ssh_checks(run, port, user, Path(sshd_dir), Path(work))

    return boot_and_check(log_path, timeout, argv[6:], checks)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
