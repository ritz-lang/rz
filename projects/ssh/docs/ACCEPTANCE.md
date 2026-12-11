# ssh: manual acceptance against public servers

The SM2 acceptance runs of the Linux `ssh` client (`build/debug/ssh`)
against public servers. They are never part of CI: the same scenarios run
hermetically against a throwaway OpenSSH sshd (DESIGN.md §5). Each run gives
the date, the host it ran from, and what the client printed. The password
was typed on a pseudo-terminal, as a person would type it, and each run used
a fresh, empty known_hosts.

## 2026-12-11, test.rebex.net (demo / password)

First contact under the default `StrictHostKeyChecking=ask`, answered `yes`.
The fingerprint matches the one Rebex publishes
(`SHA256:d7Te2DHmvBNSWJNBWik2KbDTjmWtYHe2bvXTMM9lVg4`):

```text
$ ssh demo@test.rebex.net 'uname -a'
The authenticity of host 'test.rebex.net' can't be established.
ED25519 key fingerprint is SHA256:d7Te2DHmvBNSWJNBWik2KbDTjmWtYHe2bvXTMM9lVg4.
This key is not known by any other names.
Are you sure you want to continue connecting (yes/no/[fingerprint])? yes
Warning: Permanently added 'test.rebex.net' (ED25519) to the list of known hosts.
Welcome to test.rebex.net! See https://test.rebex.net/ for more information.

Password:
Rebex Virtual Shell
exit 0
```

known_hosts afterwards:

```text
test.rebex.net ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOdXzF+Jx/wvEBun5fxi8FQK30miLZFND0rxkYwNcYlE
```

The remote exit status comes back:

```text
$ ssh demo@test.rebex.net nosuchcmd
Password:
-sh: Command 'nosuchcmd' not supported.
exit 127
```

The interactive shell under `-v`, which shows the negotiated algorithms. The
terminal is resized to 132 columns before the `echo`, and `~.` ends the
session:

```text
$ ssh -v demo@test.rebex.net
debug1: Connecting to test.rebex.net [194.108.117.16] port 22.
debug1: Connection established.
debug1: kex: algorithm: curve25519-sha256
debug1: kex: host key algorithm: ssh-ed25519
debug1: kex: server->client cipher: chacha20-poly1305@openssh.com
debug1: kex: client->server cipher: chacha20-poly1305@openssh.com
Password:
For a list of supported commands, type 'help'.
demo@test:/$ ls
readme.txt
report.md
pub
demo@test:/$ echo cols=$COLUMNS
cols=132
demo@test:/$ ~.
Connection to test.rebex.net closed.
exit 255
```

The client refuses a server that does not offer
`kex-strict-s-v00@openssh.com` (DESIGN.md §3), so a completed handshake
means strict kex was negotiated.

With a known_hosts entry whose key was altered by one character:

```text
$ ssh demo@test.rebex.net 'uname -a'
@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@
@    WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!     @
@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@
IT IS POSSIBLE THAT SOMEONE IS DOING SOMETHING NASTY!
Someone could be eavesdropping on you right now (man-in-the-middle attack)!
It is also possible that a host key has just been changed.
Offending key in known_hosts:1
Host key for test.rebex.net has changed and you have requested strict checking.
Host key verification failed.
exit 255
```

## 2026-12-11, git@github.com

The run host has no key registered with GitHub, so this run checks
everything up to the publickey answer. A login that succeeds needs a
registered key, and only its owner can run that (see "Still to run").

```text
$ ssh -v -T git@github.com
debug1: Connecting to github.com [140.82.112.4] port 22.
debug1: Connection established.
debug1: kex: algorithm: curve25519-sha256
debug1: kex: host key algorithm: ssh-ed25519
debug1: kex: server->client cipher: chacha20-poly1305@openssh.com
debug1: kex: client->server cipher: chacha20-poly1305@openssh.com
The authenticity of host 'github.com' can't be established.
ED25519 key fingerprint is SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU.
This key is not known by any other names.
Are you sure you want to continue connecting (yes/no/[fingerprint])? yes
Warning: Permanently added 'github.com' (ED25519) to the list of known hosts.
git@github.com: Permission denied (publickey).
exit 255
```

The fingerprint is the one GitHub publishes for its ed25519 host key.

## Still to run

The holder of a key registered with GitHub runs these and adds the output
here:

- `ssh -T -i ~/.ssh/id_ed25519 git@github.com` prints `Hi <user>! You've
  successfully authenticated, but GitHub does not provide shell access.` and
  exits 1.
- The same with the key in `ssh-agent` (`SSH_AUTH_SOCK` set) and no `-i`.

The hermetic tests already prove both login routes against OpenSSH:
`test_ssh_logs_in_with_an_identity_file` and
`test_ssh_logs_in_through_the_agent_without_an_identity_file`
(`test/test_ssh_sshd.ritz`).
