# ssh test harness

A hermetic OpenSSH `sshd` and a transcript recorder, for the `ssh` client's
sans-IO layers. It starts a throwaway server on `127.0.0.1`, runs a real
OpenSSH `ssh` client through a loopback relay, and records the raw byte
stream into per-phase packet fixtures. Nothing leaves the host and nothing
is written outside a scratch directory.

## Running

```sh
make -C projects/ssh harness-test   # live record + checked-in validation
make -C projects/ssh harness-check  # checked-in fixtures only, no OpenSSH
make -C projects/ssh record         # regenerate test/fixtures/transcripts/
make -C projects/ssh boot-test      # /bin/ssh on Harland (boots Indium)
```

`harness-test` prints `SKIPPED` (and the harness exits 77) when `sshd`, `ssh`
or `ssh-keygen` is missing. It is never reported as a pass. A non-standard
install can be pointed at with `SSH_TEST_SSHD`, `SSH_TEST_SSH` and
`SSH_TEST_SSH_KEYGEN`.

## What a recording does

* Generates a fresh ed25519 host key and user key.
* Writes a minimal `sshd_config` (loopback only, no PAM, password and
  publickey enabled, TCP forwarding allowed) and starts `sshd -D` in its own
  process group under a timeout.
* Runs the client with `-F /dev/null`, `BatchMode=yes` and a scratch `HOME`,
  so the developer's ssh config and agent cannot change the session.
* Relays the connection through Python, capturing both directions, and splits
  the packets into phases using the client's `LogLevel=DEBUG3` packet log.

Scenarios: an `exec` command (channel data and exit-status), a `pty`
session, and a `-W` forwarding session against a loopback echo target.
Without root, `sshd` cannot write login records after allocating a pty, so
the `pty` scenario records the pty request but not a served shell; the
manifest says so. With root the shell runs and the phase carries data too.

## The guest boot test

`tools/test_ssh_boot.sh` (the `boot-test` target) reuses this server through
`harness.py serve --workdir DIR`: it starts the same loopback-only sshd,
prints `PORT`, `KEY`, `USER` and `READY`, and waits for `SIGTERM`. The test
packs the private key at `/keys/id_ed25519` in the Indium image and boots
Harland twice — once with init's `run=` mode executing the shipped
`/bin/ssh`, and once in Prism mode, where a prismterm runs the same command
and a wrong-password login is cancelled with Ctrl-C. The guest reaches the
server at QEMU's slirp gateway `10.0.2.2`. OpenSSH absent is exit 77, a skip
with its reason printed.

## Fixtures

`test/fixtures/transcripts/manifest.json` lists every file. Each `.hex` file
holds one packet per line (lowercase hex); a direction is `c2s` or `s2c`, and
the `version` phase is the RFC 4253 §4.2 identification line. A packet is the
binary packet protocol record: `uint32 packet_length`, the body, and -- after
that direction's `NEWKEYS` -- the 16-byte AES-GCM tag.

Every session forces `aes128-gcm@openssh.com`. AES-GCM leaves the length
field clear, so even the post-`NEWKEYS` packets remain self-delimiting and
the fixtures can be replayed through a plain length-prefix splitter without
the session keys. `harness.py selftest` does exactly that and also checks
that the plaintext `KEXINIT` and KEX packets carry the expected message
types.
