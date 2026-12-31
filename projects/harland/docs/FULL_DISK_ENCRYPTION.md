# Full disk encryption

Status: design; decisions accepted 2026-12-03 and recorded at the end.
The milestones E0–E5 are tracked under AGAST epic #5592.

Full disk encryption (FDE) makes the storage volume unreadable without the
user's secret. It sits **below Goliath 1**, at the block layer, so the
filesystem is unchanged: it reads and writes plaintext sectors and never
knows they were encrypted. Everything Goliath 1 writes is encrypted,
including its slot headers and superblock. Nothing about files, names,
sizes or layout is visible on the device.

**A Goliath 2 pool never sits on the crypt layer.** Goliath 2 encrypts
each block once, under its owner's key: pool metadata and the system
dataset under a machine key, each home and shared dataset under its own
key (GOLIATH2_PROPOSAL.md §6.16; `USERS.md`, part 2b, U-D10). Stacking the
crypt layer below it would encrypt every block twice and still could not
keep a logged-out user's files from a running machine. The crypt layer
stays for Goliath 1 and for volumes that aren't Goliath. Its unlock client
(E2) and keyslots (E3) also serve Goliath 2: they wrap the machine key
instead of a block-device key, and the slots live in the pool labels
instead of a crypt header.

## Where it sits

```
virtio-blk / NVMe / AHCI          sectors
        │
   crypt block layer              ChaCha20 or AES-256-XTS, one key per
        │                         volume; header at the start, backup at the
        │                         end
   Goliath 1 (block_store)        plaintext sectors
        │
   namespace, files, Prism
```

`BlockDevice` is already the seam (`goliath.block_store`): an opaque
handle and `read`/`write`/`flush`. The crypt layer implements the same
three functions and wraps the driver's. The kernel's `kfs.ritz` builds one
`BlockDevice` over the storage virtio-blk device today; it builds one over
the crypt layer instead.

The volume's first and last 64 KiB are the primary and backup header and
are not encrypted. The payload is everything between them. The crypt
layer translates Goliath's sector 0 to the payload's first sector, so the
filesystem still sees a device that starts at zero and has
`device_sectors - 2 * header_sectors` sectors.

## Threat model

Protects against:

- **Reading the device at rest.** No file content, names, sizes,
  attributes, free-space layout or tree shape.
- **Tampering** is not detected on a Goliath 1 volume (see below). A
  Goliath 2 pool authenticates every block itself, with AEAD under its
  owner's key and a hash in its parent (GOLIATH2_PROPOSAL.md §6.16).

Does not protect against:

- **A running, unlocked system.** Malware holding the volume key reads
  everything. FDE is not a sandbox; capabilities are.
- **Cold boot and DMA.** The key is in RAM while the volume is unlocked.
  Keep the IOMMU on; do not offer suspend-to-disk without its own key
  handling.
- **A replaced boot image.** The loader, kernel and initramfs are on the
  unencrypted ESP. FDE cannot tell a modified kernel from the real one.
  That needs a signature or measured boot, not encryption. A Goliath 2
  pool opened by TPM has the second: a changed boot does not get the key
  ("Unlock by TPM"). Someone who types the passphrase into a changed boot
  has given it away.
- **Rollback.** Returning the whole device to an older valid state is not
  detected without an anchor outside the device (a TPM counter or a
  remembered root). Same limit as Goliath 2 §6.16.
- **Traffic analysis.** When and how much is written stays visible.
- **Goliath 1 integrity.** Goliath 1 saves images behind an
  FNV-1a header checksum, which an attacker can recompute. Goliath 1 plus
  FDE is confidentiality only. Goliath 2 has integrity, and its own
  encryption.

## Key hierarchy

```
passphrase ──Argon2id(salt, params)──► KEK (32 B, in the unlock client only)
                                        │
                          keyslot[i]: AEAD-wrapped master key
                                        │
                                  master key (32 B, random at format)
                                        │ HKDF-SHA256(volume uuid, "fde-v1")
                                  cipher key (32 B ChaCha20, 64 B XTS,
                                             in the crypt layer only)
```

- The **master key** is random at format time and never changes. Every
  keyslot wraps the same master key under a different credential:
  passphrase, key file, printed recovery code. A Goliath 2 pool may also
  leave its key with the TPM ("Unlock by TPM"), beside its keyslots.
  Removing a credential removes its slot; it does not re-encrypt data.
- **Argon2id** derives the KEK in userspace, where there is a heap for
  its 64 MiB working set and time to calibrate. Parameters are stored in
  the slot; a faster machine must still honour the stored cost.
- The **cipher key** is derived from the master key and the volume UUID,
  so the header's identity is bound into the key. The length follows the
  header's cipher id: 32 bytes for ChaCha20, 64 for AES-256-XTS (the data
  key followed by the tweak key). The crypt layer holds only this key. It
  never sees the passphrase, the KEK or the master key.
- The unlock client hands the cipher key to the kernel with
  `BlockKeyInstall(key_ptr, key_len)`; `key_len` is 32 or 64 and any other
  length is `EINVAL` before the buffer is read. The kernel's store
  (`fs/block_key.ritz`) holds up to 64 bytes and the key's length, wipes
  all 64 on every replace and `BlockKeyWipe`, and lends the crypt layer a
  `BlockKey` copy that zeroes itself when dropped.
- The unlock client reads the header itself, with
  `BlockHeaderRead(region, buf, len)` (`0xB12`): region 0 is the primary,
  1 the backup, and `len` is 1 to 64 KiB, copied from the region's first
  sector, so no read reaches a payload sector. It returns the device's
  size in 512-byte sectors, which the header's geometry check needs.
  `EINVAL` for another region or length, `ENODEV` with no volume or one too
  small for both regions, `EIO` when the device refuses. The client
  attaches both copies (`headers_attach`), so a torn primary falls back to
  the backup, and opens the lowest live keyslot, where the formatter puts
  the passphrase. A line that reads as a recovery code is tried on every
  live slot first.
- Regions 2 to 5 are a Goliath pool's four labels, 4 KiB each. A volume
  with neither header whose label says the pool is sealed under a machine
  key keeps the same keyslot record there ([`USERS.md`](USERS.md) part 2b).
  The client opens it the same way and installs the master key itself, which
  is the pool's machine key.
- **Zeroization**: the unlock client wipes the passphrase and KEK before
  exit (a wipe the optimizer cannot elide); the kernel wipes the cipher
  key on lock or shutdown.

## On-disk header and keyslots

The header contains no secret in the clear. A keyslot holds the KDF salt
and parameters, a random nonce, and the wrapped master key with a
ChaCha20-Poly1305 tag. The tag's AAD binds the slot index, the volume
UUID, the cipher id, the KDF id and the payload geometry, so an attacker
who edits the header cannot redirect a successful unwrap to a different
cipher or volume — the unwrap fails instead.

```
primary header (sector 0)            backup header (last sector)
  magic, version, header size          same bytes
  cipher id, KDF id                    same generation
  payload first sector, length         written after the primary
  volume uuid, generation
  keyslot count, flags
  master-key check
  keyslot[0..n]
```

Header writes are double-buffered with a generation counter: the new
header is written to the spare copy, flushed, and only then is the other
copy updated. A torn header fails its slot tags and the other copy is
used. Both copies are compared at attach; a newer generation wins.

The cipher id is a number, not a string, so the reader rejects an unknown
one rather than guessing. Every length and count read from the header is
checked against the device size before it is used.

The v2 layout is big-endian, and the one codec for it is
`cryptosec.lib.fde_header`, which the unlock client, a format tool and the
kernel all link. v1, the same layout without the master-key check, is
refused. The fixed header is 92 bytes, followed by
`keyslot_count` records of 90:

| Offset | Size | Field |
|---|---|---|
| 0 | 8 | magic `RZFDE001` |
| 8 | 2 | version (2) |
| 10 | 2 | header size, `92 + 90 * keyslot_count` |
| 12 | 2 | cipher id (1 = ChaCha20, 2 = AES-256-XTS) |
| 14 | 2 | KDF id (1 = Argon2id) |
| 16 | 8 | payload first sector |
| 24 | 8 | payload sector count |
| 32 | 16 | volume UUID |
| 48 | 8 | generation |
| 56 | 2 | keyslot count (at most 8) |
| 58 | 2 | flags (0) |
| 60 | 32 | master-key check, HKDF-SHA256(volume UUID, master key, `fde-check`) |

A keyslot is its KDF id (2; 0 marks an empty slot), 16-byte Argon2id
salt, memory in KiB, passes and lanes (4 each), a 12-byte
ChaCha20-Poly1305 nonce, the 32-byte wrapped master key and its 16-byte
tag. The tag's associated data is the slot index, cipher id, KDF id,
payload first sector and sector count, and the volume UUID, in that order,
so an edited field makes the unwrap fail rather than producing a key.

The tag binds no secret, so it cannot say which master key a slot wraps:
a slot sealed to another master key, under the volume's UUID, verifies
like the volume's own. The master-key check closes that. A slot is sealed
only with the key the check names, and a slot that unwraps any other key
is refused, so a forged slot spliced into the header opens nothing. A
header restored from a backup must carry the device header's check as
well as its UUID, or `header-restore` refuses it without `--force`: the
backup store may be less trusted than the device. The check is a one-way
function of a random 256-bit key and reveals nothing about it.

Because the tag binds the slot index, a live slot never moves. Removing a
credential empties its slot instead of shifting the ones after it, and a
later credential reuses the free index; trailing empty slots are dropped
from the count so the header keeps its smallest size. Removing the last
remaining credential is refused: a volume with no credential cannot be
unlocked, and the data would be lost.

## Cipher

The header names the payload cipher; `cryptosec.lib.fde_cipher` dispatches
on that id and holds the prepared key. v1 has two.

**ChaCha20** (id 1) is the portable fallback, for a CPU without AES-NI.

- Key: 32 bytes. Nonce: 12 bytes, a 4-byte random volume id from the
  header (the volume UUID's first four bytes, `Header.cipher_volume_id`)
  followed by the 8-byte big-endian sector number. Counter starts
  at zero for each sector, so every sector is independently addressable
  and a torn multi-sector write cannot corrupt its neighbours.
- No padding and no per-sector tag: a 512-byte sector is exactly 32
  ChaCha20 blocks. 4 KiB sectors are 256.
- Caveat, the same one dm-crypt's CTR mode carries: rewriting a sector
  with the same key and nonce leaks the XOR of the old and new plaintext
  to anyone holding both ciphertexts. Goliath 1's alternating whole-image
  save does rewrite the same sectors.

**AES-256-XTS** (id 2) is the default when the CPU has AES-NI, because it
removes that caveat. It is IEEE 1619: the 64-byte key is a 32-byte data
key then a 32-byte tweak key; the tweak is `AES(tweak key, LE128(sector))`,
and each 16-byte block is `AES-256(data key, P xor T) xor T`, with T
advanced by multiplication in GF(2^128). Encryption is length-preserving,
so the sector layout is unchanged.

`cryptosec.lib.aes_xts` implements it with AES-NI instructions only,
including the key schedule, so no table-based AES exists to fall back to.
Without AES-NI it refuses with `InstructionUnavailable`; the format layer
then chooses ChaCha20. The kernel saves a process's SIMD state on every
entry and runs AES-NI with interrupts disabled (`arch/x86_64/simd.ritz`).

Either way the header's cipher id lets an existing volume move to XTS
without a format.

Integrity is the filesystem's job (see the threat model). The header and
keyslots are authenticated with ChaCha20-Poly1305. When the storage stack
moves to a ring-2 service, the same construction moves with it and the
key never enters the kernel.

## Unlock, and why it comes before Prism

The storage volume is mounted **after** userspace has unlocked it, which
changes the kernel's boot order. A plain build still mounts at kernel boot,
before init runs; with FDE it becomes two phases:

```
loader (ESP, plaintext) → kernel + initramfs (plaintext) → init
  1. unlock       raw framebuffer + keyboard; passphrase; Argon2id;
                  unwrap; install cipher key; wipe; exit
  2. kfs_mount    attach the crypt layer, load the Goliath image
  3. prismd       compositor starts, now with a filesystem behind it
  4. prism-session → greeter → session
```

In the kernel (`fs/kfs.ritz`), `kfs_init` is phase 1: it makes the runtime
namespace, the initramfs loads into it, and no image is read. `kfs_mount` is
phase 2: it attaches the block device, loads the persistent `/var` subtree,
counts the boot and saves. An encrypted volume's mount refuses with `EPERM`
until `BlockKeyInstall` has installed the key; the plain volume mounts at
boot.

`BlockKeyInstall` mounts the encrypted volume before it returns
(`fs/crypt_volume.ritz`): the header is read from the primary region, or the
backup when the primary does not parse, with the same codec the client uses;
the crypt layer is attached over the storage driver with the header's cipher
and volume id and the installed key; and the pool is claimed on the crypt
layer's device. Once it mounts, the key lives only in the crypt layer: the
block-key store is wiped. The call returns the mount's errno when it fails
(`EACCES` when the payload holds no pool under that key, `EIO` for an
unusable header or a damaged pool, `EINVAL` for a key of the wrong length),
and then the key is wiped and the volume stays locked, so the client can try
again. An install on a mounted volume is `EBUSY`: a live mount is never
re-keyed. `storage-format` never formats an encrypted volume.

Until Goliath 2's per-owner encryption lands, the pool sits on the crypt
layer like a Goliath 1 image would.

### Unlock by TPM

A Goliath 2 pool may be opened by the computer's TPM 2.0 with nobody typing.
Its owner turns that on with the passphrase or the key:

```
goliath2 tpm on DISK --passphrase-file FILE     # and `tpm off` to undo it
```

The next boot still asks for the passphrase, and seals the machine key to
itself. Every later boot *like that one* opens the pool; any other asks for
the passphrase, says why, and seals the key again. The keyslots are not
touched, so the passphrase and the recovery code always work.

**What a boot is.** The key is sealed with a TPM policy over five registers
(PCRs) of the SHA-256 bank. A PCR can only be extended: its new value is the
hash of the old one and a measurement, and nothing but a reset takes it back.

| PCR | Extended by | With |
|---:|---|---|
| 0, 2 | firmware | itself; the drivers it loaded from devices |
| 4, 7 | firmware | Harland's loader; Secure Boot's keys and state |
| 9 | the loader | the kernel, the initramfs, the command line, and a manifest of their sizes and the boot flags (`boot_abi/src/measure.ritz`) |
| 9 | the kernel | the hash the running system's tree is under in the root pool, which every block the boot reads from it is checked against, or that no root pool mounted (`kernel/src/drivers/tpm/gate.ritz`) |

The loader measures each file from the memory it read it into, before using it,
through the firmware's `EFI_TCG2_PROTOCOL`, and tells the kernel only when all
of them were measured. A PCR that nobody extended is refused at sealing, so a
firmware that does not measure cannot be sealed to.

**Who may ask.** The PCRs hold the right values for as long as the machine
runs, so a program that took it over later could ask for the key. The kernel
therefore opens the TPM only on a measured boot whose storage pool waits for
its key, only to the unlock client (`CAP_TYPE_BLOCK` with WRITE), and extends
PCR 9 once more when the pool mounts, before the client's call returns: from
then on the TPM itself refuses, whoever asks. A boot where nothing waits
extends it at once.

**The record.** The sealed key lies in each of the pool's labels
([`GOLIATH2_FORMAT.md`](../../goliath/docs/GOLIATH2_FORMAT.md) section 12.1),
with its owner's *consent*: HKDF-SHA256 over the pool id and the machine key.
A label can be rewritten by anyone who holds the disk, who could set the TPM's
bit on a pool whose owner wants the passphrase asked, and wait for it to be
typed once. Without the machine key they cannot make the consent, and no key
is sealed into a record without it.

**The parts.** `cryptosec/lib/tpm_wire.ritz` and `tpm_seal.ritz` are the
commands and the record; `kernel/src/drivers/tpm/` finds the TPM through
ACPI's `TPM2` table and drives its Command Response Buffer (start method 7,
QEMU's `tpm-crb` and the firmware TPMs of PCs); `TpmTransact` (`0xB1A`)
carries one command, and `PoolTpmStore` (`0xB1B`) stores the record;
`prism/src/fde_tpm.ritz` is the unlock client's half. The boot test is
`make -C projects/indium tpm-boot-test`.

**What it does not protect against:**

- **A machine that boots as it should.** Whoever has it whole gets as far as
  the login. Homes stay locked under their users' keys ([`USERS.md`](USERS.md)).
- **A probe on the bus** of a TPM that is a chip of its own: the key crosses
  it in the clear. A firmware TPM has no such bus.
- **An old disk put back.** A record still opens on the boot it was sealed
  to: after `tpm off`, or beside the older kernel and root pool it was made
  with. To take a key back from the TPM for good, clear the TPM in the
  firmware's setup.
- **A pool swapped for another.** The attacker's pool opens with the
  attacker's key; the owner's key is not in it.

**Limits.** An update of the kernel, the initramfs, the root pool or the
firmware is a changed boot, so the reboot after it asks for the passphrase
once. A TPM on the older FIFO interface is not driven, and the pool asks. An
encrypted Goliath 1 volume, which first-boot setup makes, has no TPM record.

### First mount

`fde_format` writes only the two header regions, so a new volume's payload
is zeros on disk, which would decrypt to noise and be claimed as a foreign
disk. Instead the crypt layer reads a payload sector whose ciphertext is all
zero as zeros: it has never been written. A written sector is all-zero
ciphertext with probability 2^-4096, and a sector of zeros written through
the layer is ciphertext on disk like any other.

So a new volume looks blank, and its first mount formats a pool there. The
blank test is a plain disk's (`fs/storage_claim.ritz`): the slot-header area
*and* the pool's four labels must read as zero. Under a wrong key a used
pool's labels decrypt to noise, so it is foreign, never blank, and is not
formatted over. What this reveals to an attacker at rest is which sectors
were never written, which the zeros on disk already show. An attacker who
zeros a written sector makes it read as zeros instead of noise; Goliath 2's
block hashes refuse either. Which one the device holds is read
from it at boot (`kernel/src/fs/storage_detect.ritz`): the header magic at
the start of the primary or the backup header region makes the volume
encrypted, even when the header behind it does not parse, so a damaged
header reaches the unlock client's error and is never claimed as a foreign
disk or formatted by `storage-format`. A disk with no such magic whose pool
labels say the pool is sealed waits for its machine key the same way, and is
never formatted either. `/sys/storage/state` reads `locked`
while the key is awaited and `mounted` once the pool is attached.

The unlock prompt is a userspace program, not the compositor, for one
reason: `prismd` will own the input device and route every keystroke to
clients. If the passphrase were typed into `prismd`, a compromised
compositor could read it. The unlock client is short-lived, holds only
DISPLAY, INPUT and BLOCK (seeded explicitly by init and revoked when it
exits),
and its memory is freed at exit. It is the first real user of the
capability model and can be built before Prism M1.

Indium runs this stage before every disk-backed mode (`mode=shell`,
`login`, `prism` and `prism-v2`; `mode=unlock`, `make unlock-image`, is
`prism-v2`'s alias), in `projects/indium/src/init_unlock.ritz`. Init reads
`/sys/storage/state`. On `locked` it seeds `/bin/fde_unlock` with narrowed
DISPLAY, INPUT and BLOCK (READ and WRITE) copies and revokes them when it
exits, checks that the state now reads `mounted` or `read-only`, and only then starts the
mode. `setup`, a disk setup did not finish, halts. `none`, `plain`, `mounted`,
`read-only` and `unusable` start the mode with no
stage: `unusable` is reported only after the mount ran and refused the
device, never for a locked volume, and the mode runs without persistent
storage. A state init cannot read halts with a line naming it, since an
unread state may hide a locked volume. The suite, `run=`,
`prismd` and `services` boots never run the stage. Three
wrong passphrases (`MAX_ATTEMPTS`, cryptsetup's default; prism
`src/fde_attempts.ritz`) end the client with `fde_unlock: wrong passphrase
3 times; halting` and a non-zero exit, and init powers off with no key
installed. The kernel logs no key typed at the prompt; only the `log-input`
boot word, which tests use, makes it. `make -C projects/indium
fde-boot-test` boots all of this in QEMU
([`FDE_IMAGE.md`](../../indium/docs/FDE_IMAGE.md), "The boot gate").

### First-boot setup

With the kernel word `first-boot`, a blank storage disk is not formatted: it
is held, `/sys/storage/state` reads `setup`, and Indium's `/bin/indium-setup`
encrypts it with a passphrase the person chooses
([`FIRST_BOOT.md`](../../indium/docs/FIRST_BOOT.md)). Three calls, all for a
BLOCK capability with WRITE, serve it:

- `BlockHeaderWrite(region, buf, len)` (`0xB15`) writes a header region of a
  held disk and flushes it. The first one of a boot marks the disk
  (`RZSETUP1` at LBA 127, `fs/storage_setup.ritz`) and zeroes what an earlier
  attempt left: both headers and the pool's labels, whole. On any other disk it is
  refused, so no program can overwrite the header of a volume in use.
- `BlockSetupFinish()` (`0xB16`) removes the mark: the volume is an ordinary
  encrypted one from then on.
- `SetupAnswers(buf, len)` (`0xB17`) gives the boot volume's answer file
  once, and wipes the kernel's copy.

A marked disk is held at every boot, whatever the command line, so a setup
that lost power starts over and never leaves a half-made volume in use.

The alternative is a prompt in the UEFI loader with the derived key
handed through the boot ABI. It keeps the kernel's boot order unchanged,
but puts Argon2id in the loader and the key in a boot page, and it buys
little: an attacker who can replace the loader can replace the kernel
too. The decision is userspace unlock with deferred mount.

### One secret or two

Two independent secrets in v1 — a disk passphrase typed
at boot and a login password typed at the greeter. They have different
lifetimes and different consequences if captured, and the session model
stays honest: unlocking the disk does not silently authenticate a
session.

A later option is one secret with two HKDF labels (`fde-v1` and
`session-v1`), typed once. It is nicer and perfectly safe, but it makes
boot unlock a login, so logout must re-prompt and the greeter must hold a
verifier derived from the same secret. Keep it as a setting, not the
default.

### Lock, logout and shutdown

Logout returns to the greeter and **keeps** the volume unlocked: it is
the same machine, still on. Locking (a future lock screen) and shutdown
wipe the cipher key; the next unlock re-derives it. Suspend-to-RAM keeps
the key in RAM, as every FDE system does. Never write the key to disk or
to a crash dump.

The kernel side is `fs/key_end.ritz`: ACPI poweroff, the reboot
(`power/reboot.ritz`) and every runtime kernel panic wipe the block-key
store and the mounted volume's crypt layer (its key schedules zeroed, every
later transfer refused) first, after the owed save; a panic wipes before
its report reaches the crash ring. Each logs
`[fde] block keys wiped before <end>`. The session suites
(`tools/session_suite.py`) check the line on poweroff (`net/exit`) and on
reboot, before the reset (`console/reboot`);
`tools/test_crash_export_boot.sh` panics holding a marker key and checks
that the wipe ran before the report and that no byte of the key reached
serial or the export.

## Performance

The crypt layer runs on every block read and write, in the caller's
context, with no allocation and a 16 KiB stack.

- Process a whole transfer with one key setup. Generate 64-byte ChaCha
  blocks, XOR in place over the DMA buffer (after a read completes,
  before a write starts), and never call a per-byte helper.
- Target: at least 300 MB/s sequential on the laptop CPU, and under
  20 µs added latency per 4 KiB random I/O. The desktop's real workload
  is small random I/O, so latency matters more than the sequential rate.
- A Goliath 1 save encrypts every blob it changed, and periodically the
  whole tree. That is a cost of Goliath 1, not of encryption.
- Bench it (`./rz bench cryptosec`), and put the numbers in CI so a slower
  cipher path is caught. Measure both 512-byte and 4 KiB sectors. A CI
  runner is rarely the laptop, so `tools/check_fde_bench.py` translates
  both targets to the runner's CPU by a one-copy calibration, less 20%
  for how loosely that tracks a cipher. Each bench run is calibrated
  before and after and judged against the slower reading, and a run that
  misses is measured again (three attempts), so load that starts beside
  the check does not fail it, but a slower cipher path misses every
  attempt. On the
  reference x86-64 host AES-256-XTS encrypts a 512-byte sector in about
  0.9 µs against ChaCha20's 2.1 µs (the bench reports both medians), which
  is the second reason it is the default where AES-NI exists.

## What must exist first

| Where | What | Why |
|---|---|---|
| `cryptosec` | Argon2id | Passphrase KDF; only `bcrypt_pbkdf` exists today |
| `cryptosec` | ChaCha20, Poly1305 and HKDF-SHA256 built freestanding | The kernel crypt layer; linked, and boot-test mode runs the RFC 8439 and RFC 5869 vectors |
| `cryptosec` | AES-256-XTS with AES-NI (IEEE 1619) | The second cipher id; hosted tests against the published vector and a bench against ChaCha20 |
| Harland kernel | `GetRandom` from RDRAND/RDSEED, and a refusal when neither exists | Salts, keys and volume ids must never fall back |
| Harland kernel | A block layer with the crypt wrapper and deferred mount | FDE below Goliath; `kfs_mount` after unlock |
| Harland sys/ABI | `CAP_TYPE_BLOCK` plus `BlockHeaderRead`, `BlockKeyInstall` / `BlockKeyWipe` | The header reaches the client and the key moves by syscall, never on a channel or argv; READ gates the read, WRITE the key |
| Harland kernel | Zeroization that survives the optimizer | Key hygiene |
| Indium | An unlock mode between kernel and `prismd`, with explicit DISPLAY/INPUT grants | Pre-desktop prompt |
| Indium | A formatter and a known-key test image | QEMU boot gate |

## Milestones

| Milestone | Goal | Gate |
|---|---|---|
| **E0** | Argon2id, freestanding ChaCha20/Poly1305/HKDF, kernel entropy | Vectors pass; the freestanding build links in the kernel; `GetRandom` refuses without the instruction |
| **E1** | The crypt block layer, header and keyslots, key install/wipe, deferred mount | A RAM disk and a host file encrypt and read back; a wrong key, torn header, corrupt slot and truncated device each fail with a named error |
| **E2** | The unlock client and the boot order | `make fde` boots an encrypted volume to `rzsh`; a wrong passphrase halts cleanly |
| **E3** | Format and keyslot management | Create with a passphrase, add a key file and a recovery code, change and remove them |
| **E4** | Performance and the XTS path | The bench meets its budget in CI; SIMD state is saved (E4.3); XTS is measured against ChaCha20 |
| **E5** | Lifecycle | Lock wipes the key and re-unlock recovers. Tamper detection is Goliath 2's own (K8, #5615) |

E0 is first because nothing below it compiles into the kernel today.

## Decisions (accepted 2026-12-03)

1. **Scope:** encrypt the data volume only; the ESP keeps the loader,
   kernel and initramfs, which are public artifacts protected by a
   signature, not by secrecy. Encrypting the boot image needs a loader
   prompt and a decrypt of `kernel.elf` before handoff, and is out of
   scope.
2. **Unlock placement:** userspace unlock before `prismd`; the loader
   alternative is rejected.
3. **Secrets:** two secrets in v1 (disk and login), with one-secret
   unification as a later setting.
4. **Cipher:** AES-256-XTS where AES-NI exists, with ChaCha20 as the
   portable fallback. The kernel saves SIMD state (E4.3) and its crypt
   layer runs either cipher by the header's id. Adiantum is the third option if we want tweakable encryption
   without AES.
5. **Integrity:** no per-sector AEAD. Per-sector AEAD is independent of
   the filesystem but costs 0.4% (4 KiB) to 3% (512 B) of space and a
   second authentication pass. Goliath 2 authenticates its own blocks and
   does not use this layer.
6. **Recovery:** a recovery-key slot at format time. The alternative to a
   recovery code is permanent data loss when the passphrase is forgotten;
   there is no key escrow.
7. **Goliath 2 (U-D10):** a Goliath 2 pool does not sit on the crypt
   layer. It encrypts per owner, with the machine key in the pool labels'
   keyslots, unlocked by this design's client (E2) and keyslot code (E3).
