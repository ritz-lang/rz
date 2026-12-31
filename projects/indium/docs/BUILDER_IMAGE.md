# The Indium builder image

An Indium system to develop on: the Harland kernel, a console login, the
Ritz toolchain (`rz`, `ritz1`, `rllvm`, `razm`, `rld`), git (`deckard`),
Prism and its terminal, and the monorepo's source at `/src/rz`. It is
published in numbered **gold versions**, `1.0.0-builder.1`,
`1.0.0-builder.2` and so on. A host boots one under QEMU with no checkout of
the repository and nothing to build.

This page ships in each release as `INSTALL.md`, beside `indium-builder`,
which fetches and boots it.

## Boot it

An x86-64 Linux host with KVM, QEMU and its tools, OVMF, curl, zstd and
mtools (Debian, Ubuntu: `qemu-system-x86 qemu-utils ovmf curl zstd mtools`):

```bash
V=1.0.0-builder.1
curl -fsSLO "https://github.com/ritz-lang/rz/releases/download/indium-v$V/indium-builder" && sh indium-builder "$V"
```

The first boot asks for the machine's name, a user name and a password. Don't
pipe the script into `sh`: the guest's console is its standard input. With
`--answers FILE` nobody has to be at the console:

```
hostname = builder1
user     = ada
password = ...
```

The console's login prompt follows on the terminal; Ctrl-A x quits QEMU.
`indium-builder` keeps the release in `~/.cache/indium/builder/<version>/`,
fetched once and checked against its `SHA256SUMS` on every run. It names the
commit and the toolchain key the image was built from, and hands the rest to
the release's own `indium-run`.

| Option | What it does |
|---|---|
| (none) | makes the storage disk, `~/.local/share/indium/builder.qcow2`; refuses when it is already there |
| `--keep` | boots the storage disk an earlier run made |
| `--reset` | deletes the storage disk first, and everything on it |
| `--data PATH` | another storage disk: one for each machine on a host |
| `--mem 16G`, `--cpus 8`, `--data-size 64G` | the machine's size (default 4G, 4 and 16G) |
| `--ssh-port PORT` | the host port that reaches the guest's sshd (default 2222; each machine needs its own) |

The other options are `indium-run`'s (`indium-builder --help`).

On the guest, `cat /etc/os-release` names the version and `BUILD_ID`, the
first 12 digits of the commit, and `cat /sys/boot/version` shows that the
kernel agrees.

## Accounts, passwords and keys

The image is public, and holds none of its own. Each storage disk makes them
once, so two machines share nothing.

| | In the image | On each machine |
|---|---|---|
| Accounts | none: no account store | the first boot's setup makes one, an administrator who can also make virtual machines, from the answers file or the questions |
| Passwords | none, and no default | the account's, as answered; authd keeps an Argon2id hash |
| Home keys | none | made with the account, sealed under its password |
| ssh host key | none | sshd makes it on its first start, in `/var/lib/sshd` |
| ssh logins | no authorized key; sshd takes no password | `~/.ssh/authorized_keys`, which the account's owner writes |
| Package signing | no signing key and no trusted root | what its administrator adds |
| Public material | Mozilla's CA certificates; the tests' own fixture keys in `/src/rz`, as in the public repository, which nothing in the image trusts | the same |

The packer refuses a release that holds an account store, a home's starter
files or a development signing key (`tools/indium_build.py`,
`PRIVATE_PREFIXES`). The image `make builder` boots is another one: it has
the account `harland`, password `harland`, and is never published.

The storage disk is not encrypted. An answers file holds the password in the
clear: delete it once the machine is set up.

## Replace it

A version never changes once it is published. A newer one is another version
to name. The storage disk holds no part of the system, so the new version
boots an old disk with `--keep`.
