# The encrypted Indium data volume

The image-build half of full disk encryption (FDE E3.3): how an Indium build
turns a passphrase known only to its operator into an encrypted data volume,
and how the boot gate gets a volume whose key it knows. The design is
[`../../harland/docs/FULL_DISK_ENCRYPTION.md`](../../harland/docs/FULL_DISK_ENCRYPTION.md);
this page is the recipe and the formatter contract.

The default developer image is unchanged. `make shell-image`, `make
prism-image`, `make run` and every existing boot test still boot the plain
Goliath qcow2 disk (`SHELL_STORAGE`). Only the two targets below produce an
encrypted volume.

## Two targets, one recipe

```sh
# The real thing: the passphrase comes from an out-of-band file.
make -C projects/indium fde FDE_PASSPHRASE_FILE=$HOME/.config/indium/fde

# The gate: a key generated once under build/, known to the test.
make -C projects/indium fde-test
```

| Target | Volume | Passphrase source |
|---|---|---|
| `fde` | `build/fde/storage.raw` | `FDE_PASSPHRASE_FILE`, outside git |
| `fde-test` | `build/fde/storage-test.raw` | `build/fde/test-passphrase` (generated, git-ignored) |

Both run `tools/fde_image.py build` through the one Make variable
`FDE_BUILD`; the only differences are `--output`, `--passphrase-file` and
the test volume's fixed Argon2id cost below.
`projects/ritz/tools/test_ci_indium_fde.py` pins that sameness.

## The test volume's Argon2id cost

Without a cost, the formatter calibrates its pass count on the build host
(`fde_format -t`, 500 ms at 64 MiB). The guest re-derives the key with that
cost under QEMU, where TCG is far slower than the host, so a calibrated
known-key volume would make the boot gate's timing depend on whichever
machine built it. `make fde-test` therefore passes `FDE_TEST_COST`:

```text
--kdf-memory-kib 8192 --kdf-passes 1 --kdf-lanes 1 --test-volume
```

which `fde_image.py` forwards as the formatter's `--memory-kib`, `--passes`
and `--lanes`; the build prints `argon2id: 8192 KiB, 1 passes, 1 lanes`.
**This cost is for the test volume only**, far below what a real volume
needs to resist guessing. `make fde` passes no cost and keeps calibration.

`fde_image.py` refuses any `--kdf-*` option without `--test-volume`, and
`--test-volume` without all three, so a real volume cannot take the weak
cost by accident and a test volume cannot fall back to a host-calibrated
one.

`FDE_SIZE` (default `512M`), `FDE_FORMAT` (the formatter path) and
`FDE_TEST_PASSPHRASE` (an out-of-band key for CI) are Make variables.

The recipe never reformats a volume that already exists: doing so would draw
a new master key and lose the payload. To reformat on purpose, remove the
image (or run `tools/fde_image.py build --force`). Changing a passphrase is
a keyslot operation (E3.2, AGAST #5609), not a reformat.

## The passphrase never lives in the repository

`tools/fde_image.py` is the only place the secret is read:

* it comes from a file (`--passphrase-file`) supplied out of band. There is
  deliberately no `--passphrase` argument and no `FDE_PASSPHRASE` variable:
  an argument is visible in `ps`, in a build log and in a crash dump's argv,
  and an environment variable leaks to every child;
* a file git tracks is refused before anything is read. The same check
  refuses a git-tracked output, so a rebuild cannot overwrite a committed
  file;
* the passphrase is handed to the formatter on **stdin**, never in the
  formatter's argv or environment;
* a file readable beyond its owner gets a warning (it should be `0600`).

The test key is generated with `secrets.token_bytes(32)`, written `0600`
under `build/` (which `.gitignore` excludes), and reused: the known-key
volume is deterministic in this workspace until `build/` is cleaned. No
committed file contains it. `make clean` removes it with the rest of
`build/`, and the next `make fde-test` makes a fresh one.

## Formatter contract

The formatter is E3.1 (AGAST **#5608**), cryptosec's hosted `fde_format`,
built by `./rz build cryptosec`. Without that binary, `make fde` fails with
a message naming #5608 and the formatter path. The recipe's pin test drives
a stub that implements the same contract; the formatter's own tests
(`cryptosec/test/test_fde_format.ritz`) run this exact line and mount the
result with the unlock client's code.

```text
fde_format format --volume PATH --size BYTES --passphrase-stdin
           [--memory-kib KIB --passes N --lanes N]
```

* Reads the passphrase from stdin as one line. The trailing newline is a
  terminator, not part of the secret; the passphrase may contain no newline
  and may be at most 128 bytes, the most the unlock prompt takes.
* `PATH` is a raw image the recipe already created at exactly `BYTES`, with
  `BYTES` a multiple of 512 and at least 128 KiB + one sector.
* Draws a random master key and volume uuid, derives the KEK with Argon2id
  (the given cost, else a pass count calibrated on the host), and writes
  the primary header at offset 0
  and the backup at `BYTES - 65536` (`HEADER_REGION_BYTES` in
  `cryptosec/lib/fde_header.ritz`).
* Refuses a volume that already holds a valid header unless given
  `--force`, and one whose header it cannot read even then.
* Prints nothing secret, so `fde_image.py` passes its report through
  (the `argon2id:` line names the cost). Exits 0 on success. `--recovery` adds a second
  keyslot and prints its code, once; the recipe never passes it.

After it returns, `fde_image.py` reads `RZFDE001` at both offsets. A
formatter that wrote nothing, or only the primary copy, fails the build then
rather than at boot.

## Why a raw image

The volume is a raw file because the headers are plain bytes at absolute
offsets, and `qemu-img`/`qemu-nbd` are not needed to write them. A QEMU
machine attaches it with `format=raw`. The payload between the headers is
what the guest's crypt block layer encrypts; Goliath still sees a device
that starts at zero.

## Booting it

```sh
make -C projects/indium fde-test
make -C projects/indium fde-shell FDE_VOLUME=build/fde/storage-test.raw
```

`make fde-shell` boots a machine whose storage disk is the encrypted volume:
COM1 on the terminal (Ctrl-A x quits QEMU) and a window showing the unlock
prompt, where the passphrase is typed. It builds a missing `FDE_VOLUME`
(default `build/fde/storage.raw`) by that volume's own recipe above, so the
passphrase still only ever comes from a file.

| Variable | Default | What it is |
|---|---|---|
| `FDE_VOLUME` | `build/fde/storage.raw` | the storage disk, attached `format=raw` |
| `FDE_BOOT` | `build/boot/unlock` | the boot volume (`mode=unlock`, `make unlock-image`); QEMU boots `$(FDE_BOOT).img`, packed from that directory, with the root pool `$(FDE_BOOT).goliath` |
| `FDE_QMP` | `build/fde.qmp` | the QMP socket |
| `QEMU_DISPLAY` | a window | `-display none` for a headless run |

The machine is `make shell`'s, with three differences: the storage disk
(the second virtio-blk device that is not the root pool) is `FDE_VOLUME`,
raw, not the qcow2 `SHELL_STORAGE`; the display is the std VGA, whose GOP mode the
loader sets and the unlock client draws on, with the virtio keyboard it
reads; and a QMP socket at `FDE_QMP`, through which a test types the
passphrase (`send-key`) and reads the prompt back (`screendump`), as
`tools/test_prism_boot.sh` does. The passphrase is never a word of the
QEMU command line.

## The boot gate

```sh
make -C projects/indium fde-boot-test
```

`tools/test_fde_boot.sh` (a step of the gate) makes a known-key volume in a
scratch directory and boots `print-fde-qemu`'s machine headless in shell
mode, typing at the unlock prompt over QMP (`tools/fde_session.py`):

| Boot | Passphrase | Must happen |
|---|---|---|
| `write` | the right one | rzsh with `/sys/storage/state` `mounted`; a file written to `/home` whose text is nowhere on the raw volume; `exit` wipes the key and powers off |
| `refuse` | three wrong ones | `fde_unlock: wrong passphrase 3 times; halting`, no rzsh, `[fde] block keys wiped before poweroff`, a power-off (QMP's `guest-shutdown`, never a reset), and an unchanged volume |
| `read` | the right one | the file reads back |
| `plain` | none | `make shell`'s disk reaches rzsh with no unlock stage |

The same script then boots a pool sealed under a machine key, which
`goliath2 format --passphrase-file` makes with the same passphrase and which
the same prompt unlocks (harland [`USERS.md`](../../harland/docs/USERS.md)
part 2b):

| Boot | Typed | Must happen |
|---|---|---|
| `sealed-write` | the passphrase | as `write` |
| `sealed-refuse` | three wrong ones | as `refuse` |
| `sealed-greeter` | the passphrase | `mode=unlock` goes on to Prism and the greeter's login is drawn |
| `sealed-recovery` | the recovery code `format` printed | the same |
| `sealed-read` | the recovery code | the file `sealed-write` wrote reads back |

## The machine's argv

`make -s print-fde-qemu` prints the same argv one word per line, silent
and with no serial port or display, for a boot script's
`mapfile -t qemu < <(...)`; `print-shell-qemu` is its plain-disk twin.
`projects/ritz/tools/test_ci_indium_fde.py` pins both.

## The TPM boot test

```sh
make -C projects/indium tpm-boot-test
```

`tools/test_tpm_boot.sh` (a step of the gate) boots a sealed pool whose TPM is
turned on (`goliath2 tpm on`) into Prism, on the same machine with QEMU's
`tpm-crb` and `swtpm` as the TPM. It prints `SKIP (tpm)` and exits 0 on a
machine with no `swtpm`.

| Boot | Must happen |
|---|---|
| `enrol` | nothing is sealed yet: the passphrase is typed, and the key is sealed |
| `unattended` | the greeter's login with no prompt and nobody typing |
| `changed-kernel` | `kernel.elf` with one byte changed, its size the same: the TPM keeps the key, and the passphrase opens the pool |
| `updated-kernel` | that kernel again: unattended |
| `changed-system` | the first kernel and a root pool with one file more under the same id: the TPM keeps the key |
| `other-tpm` | the first disks beside another TPM: it refuses, and the passphrase opens the pool |
