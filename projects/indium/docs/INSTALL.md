# Installing Indium on QEMU

This file ships in every Indium release, beside the disk and `indium-run`,
the launcher that boots it. You need no checkout of the repository.

Indium is two disks:

- the **release disk**, `indium-<version>-x86_64.img`: the loader, the
  kernel and the system. It is never written: QEMU keeps a run's writes in
  a snapshot it drops.
- the **data disk**, `data.qcow2`: `/home` and `/var`, your accounts and
  files. It holds no part of the system, so the next release boots against
  the same one.

## What you need

- An x86-64 Linux host. KVM makes it fast: `indium-run` uses it when QEMU can
  start under it, and otherwise warns and runs under TCG, many times slower.
  To use KVM, your user must be able to open `/dev/kvm` (usually: be in the
  `kvm` group).
- QEMU with its tools, UEFI firmware (OVMF), zstd, and mtools for
  `--serial`, `--ssh-port` and `--answers`:

  | Distribution | Packages |
  |---|---|
  | Debian, Ubuntu | `qemu-system-x86 qemu-utils ovmf zstd mtools` |
  | Fedora | `qemu-system-x86-core qemu-img edk2-ovmf zstd mtools` |
  | Arch | `qemu-full edk2-ovmf zstd mtools` |

- 4 GiB of RAM to give the guest (`--mem`), and the data disk's room. It is
  made at 16 GiB but takes only what the guest writes.

## Download and verify

```bash
gh release download indium-v1.0.0 --repo ritz-lang/rz --dir indium-1.0.0
cd indium-1.0.0
sha256sum --ignore-missing -c SHA256SUMS
```

Every file of the release is in `SHA256SUMS`, `indium-run` and this file
included. `SHA256SUMS.sig` is that list signed by the release key, and the
release key is signed by the Indium root (decision R-D2). The root public
key's fingerprint is in the release notes. To check the signature, use
`pkgkeys.py`, which needs only Python's standard library and is in the
repository at
[`projects/harland/tools/pkgkeys.py`](https://github.com/ritz-lang/rz/blob/main/projects/harland/tools/pkgkeys.py):

```bash
python3 pkgkeys.py verify --root indium-root.pub --signed SHA256SUMS.sig --extract sums
cmp sums SHA256SUMS
```

If `cmp` prints nothing, the list is the signed one, and `sha256sum -c`
above showed every file is on it.

## Run

```bash
./indium-run
```

With no image named, `indium-run` boots the newest
`indium-*-x86_64.img(.zst)` beside it, or else in the current directory. A
`.img.zst` is unpacked once, beside it (or under `$XDG_CACHE_HOME/indium/`
when its directory is read-only), and that copy is used from then on. Name
the image to choose: `./indium-run indium-1.0.0-x86_64.img.zst`.

The desktop opens in a QEMU window. Close the window to power the machine
off. Shut down from the desktop first if anything is unsaved.

| Option | What it does |
|---|---|
| `--data PATH` | the data disk (default `$XDG_DATA_HOME/indium/data.qcow2`, i.e. `~/.local/share/indium/data.qcow2`) |
| `--data-size SIZE` | the size a new data disk is made at (default `16G`) |
| `--mem SIZE` | guest memory (default `4G`) |
| `--cpus N` | guest CPUs (default `4`) |
| `--serial` | no window: the console's login prompt on this terminal (below) |
| `--ssh-port PORT` | start sshd in the guest, and forward `127.0.0.1:PORT` to it |
| `--answers FILE` | answer first-boot setup from a file (below) |
| `--ovmf FILE` | the OVMF firmware, when it is not where your distribution puts it |
| `--reset` | delete the data disk first: this boot is a first boot |
| `--dry-run` | print the QEMU command, a word a line, and change nothing |

`ACCEL=tcg ./indium-run` forces TCG, and `ACCEL=kvm` skips the probe.
`AUDIO=none` silences the guest. Otherwise its sound goes to PipeWire,
PulseAudio or ALSA, whichever the host is running.

## First boot

The first boot on a new data disk sets the machine up, once: its name, your
account and password, and a passphrase that encrypts the data disk. Then it
shows two recovery codes, and waits until you type `saved`. Keep them: the
disk's code opens the disk when the passphrase is lost, and the account's
resets its password. Every later boot asks for the passphrase before the
desktop starts.
[`FIRST_BOOT.md`](https://github.com/ritz-lang/rz/blob/main/projects/indium/docs/FIRST_BOOT.md)
has the whole procedure, including what happens when the power goes half way.

### An answer file

`--answers FILE` answers the questions from FILE, for an unattended setup:

```
hostname   = lab1
user       = ada
password   = ...
passphrase = ...
recovery   = console
```

`indium-run` boots a copy of the release disk with the file on it. The
loader reads the file, overwrites it and deletes it from the copy, and
`indium-run` deletes the copy when QEMU exits. Your FILE is left as it was:
it holds both secrets in the clear, so delete it yourself. Without
`recovery = console`, no recovery code is made for the disk.

## Serial console and ssh

```bash
./indium-run --serial
```

`--serial` opens no window. The kernel's log and a login prompt appear on
this terminal (Ctrl-A x quits QEMU, Ctrl-A c opens its monitor), and sshd
listens on `127.0.0.1:2222`:

```bash
ssh -p 2222 ada@127.0.0.1
```

The unlock prompt needs a screen and a keyboard. So a serial boot keeps its
data disk **unencrypted**: setup asks only for the machine's name, your
account and your password. A data disk set up in a window is encrypted, and
cannot be unlocked from `--serial`: use separate data disks (`--data`) for
the two.

`--ssh-port PORT` without `--serial` starts sshd beside the desktop.
sshd takes only `ssh-ed25519` keys, from `~/.ssh/authorized_keys` in your
guest home.

## Where your data lives

Everything you make is on the data disk:
`$XDG_DATA_HOME/indium/data.qcow2`, or the `--data` path. Back it up with
the machine off:

```bash
cp --sparse=always ~/.local/share/indium/data.qcow2 data-backup.qcow2
```

## Reset

```bash
./indium-run --reset
```

This deletes the data disk, every account and file on it, and boots a new
one through first-boot setup. Nothing asks you to confirm. To start fresh
but keep the old data, use a new `--data` path instead.

## Upgrading

A new release is a new release disk. Its data disk is the one you have:

```bash
gh release download indium-v1.1.0 --repo ritz-lang/rz --dir indium-1.1.0
cd indium-1.1.0 && sha256sum --ignore-missing -c SHA256SUMS
./indium-run
```

Your accounts and files are there, under the new system. A release that
changes what is on the data disk is a major version, and its release notes
say what to do.

**To go back**, boot the old release's disk against the same data disk. A
newer release may have changed what is on the data disk in a way an older
release cannot read, so take a snapshot of the data disk before the first
boot of a new release:

```bash
qemu-img snapshot -c before-1.1.0 ~/.local/share/indium/data.qcow2   # before upgrading
qemu-img snapshot -a before-1.1.0 ~/.local/share/indium/data.qcow2   # to go back
qemu-img snapshot -l ~/.local/share/indium/data.qcow2                # list them
```

Applying a snapshot (`-a`) discards everything written after it, so run the
old release on that disk only if you mean to lose that.

## EC2

Indium also ships as a public AMI in `us-west-2`, named in the release
notes. Launch it on a t3 (Nitro) instance with your key pair and a data
volume. The first boot takes your key from the instance metadata, and you
log in as `indium`:

```bash
ssh indium@<instance address>
```

The serial console asks for a password, which `indium` does not have until you
give it one. Do it once, while ssh works, so that you have a way back in when
it does not:

```bash
ssh -A -t indium@<instance address> sudo --password -- first-password
```

The data volume is not encrypted by Indium, since nobody is at an EC2
console to type a passphrase. Our AMI maps it with EBS encryption on, so leave
that mapping as it is. If you map a data volume of your own, turn EBS
encryption on for it. The EC2 section of
[`FIRST_BOOT.md`](https://github.com/ritz-lang/rz/blob/main/projects/indium/docs/FIRST_BOOT.md#ec2)
has the details.

## When it does not start

| It says | What to do |
|---|---|
| `qemu-system-x86_64 not found` | install QEMU (the table above) |
| `OVMF firmware not found` | install OVMF, or name its `OVMF_CODE` file with `--ovmf` |
| `warning: no KVM` | add yourself to the `kvm` group and log in again, or accept TCG |
| `Could not set up host forwarding rule` | the ssh port is in use: pick another with `--ssh-port` |
| `Failed to get "write" lock` | another QEMU has the data disk open: one machine per data disk |
