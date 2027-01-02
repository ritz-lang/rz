# Indium

Distribution built on the Harland microkernel - userspace programs, init system, and bootable image tooling.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Overview

Indium is the distribution layer that builds on top of the Harland microkernel. While Harland provides only the kernel and UEFI bootloader, Indium provides everything needed for a bootable, usable system: an init process, basic Unix utilities, shell, and the tooling to build bootable ISO and disk images.

This separation keeps the kernel repository clean and focused, allowing multiple distributions to potentially build on Harland in the future. Indium programs take Harland's syscalls from `ritzlib.sys`. All userspace binaries are position-independent executables (PIE) compiled as freestanding Ritz programs that link the Harland runtime.

Named after Indium, a soft malleable metal - the distribution that wraps around the hard kernel.

## Features

- Init process (PID 1) for system initialization
- Basic Unix utilities written in Ritz for Harland
- rzsh shell (cross-platform, runs on both Harland and Linux)
- Position-independent executable (PIE) userspace binaries
- Bootable ISO image builder (GRUB/BIOS mode)
- UEFI boot image builder with a QCOW2 data disk for QEMU
- QEMU launch targets for both UEFI and BIOS boot
- GPU framebuffer support with prism_demo
- EC2-compatible GPT disk image builder (`make ec2-disk`)

## Try it

`make -C projects/indium shell` boots Harland under OVMF to rzsh's prompt (`/> `: the working directory, then `> `) on your terminal. `make -C projects/indium shell-image` builds the Indium image, `build/indium-initramfs.tar`, packs it as the root pool `build/system.goliath`, builds the shell's boot volume, `build/boot/shell.img` (packed from the directory `build/boot/shell`), and creates `build/shell-storage.qcow2` if needed, without launching QEMU.

`make builder-image` builds a thinner image to develop on, the base tier's programs alone (the kernel, init and the login's services, rzsh, the toolchain, deckard, Prism and its terminal), the link inputs and `/src/rz`, booting to the console login (`docs/DISTRIBUTION.md` section 5.5; its gate is `tools/test_builder_boot.sh`). Its published form, which a host boots with no checkout, is the gold builder image (`docs/BUILDER_IMAGE.md`). `make native-build` boots the builder image, builds every other package on it with the guest's own toolchain, and brings the programs back to boot as a full image (section 5.6).

`make shell` and `make prism` boot the same image (`docs/DISTRIBUTION.md` section 7). Each mode's boot volume is a FAT32 disk image packed from a directory: links to the loader, the kernel and a small initramfs holding a rescue shell, and a `harland/cmdline` text file the loader hands the kernel. The system itself is read from the root pool, a second, read-only disk the command line names (`root=<pool id>`, added by the build; [`ROOT_POOL.md`](../harland/docs/ROOT_POOL.md)). The words after `--` choose what `/bin/init` becomes: `-- mode=shell` (rzsh on the console), `-- mode=prism` (the Prism desktop: the v1 session; `-- mode=prism-session` is the same), `-- mode=prism-v2` (the split Prism session, falling back to the v1 one), `-- mode=test` or no mode (the Tier-1 suite, then power off), or `-- run=/path/to/program ARG...` (one program, then power off). Before `--` are the kernel's words: the boot flags (`boot-test`, `klog-dump`, ...) and `init=PATH`. Boot another line with `make shell CMDLINE_shell="klog-dump -- mode=shell"`; the guest reads its line at `/sys/boot/cmdline`.

Both build the kernel and every package with one compiler, printed once at the start (`=== indium: building with ritz1 ... ===`): ritz1 when `projects/ritz/ritz1/build/ritz1` is built (`make -C projects/ritz ritz1-bootstrap`; brought up to date before it builds anything), else ritz0. Override it with `COMPILER`, as in `make -C projects/indium shell-image COMPILER=ritz0`. Buddhafinger and deckard always build with ritz1 (their ritz.toml's `[indium] compiler` pins them).

At the prompt, try `ls /bin` and `cat /etc/motd`. To test Goliath persistence, run:

```sh
writefile /var/shell-note "hello from Harland"
exit
```

Run `make -C projects/indium shell` again and read the file with `cat /var/shell-note`. A clean `exit` powers the VM off and flushes pending writes. Keep the same QCOW2 disk between boots. To keep the data outside the build directory, pass the same `SHELL_STORAGE=/absolute/path/to/storage.qcow2` each time.

Pass `QEMU_DISPLAY=` to show the framebuffer in a QEMU window alongside the serial shell. The current `hello_gfx` demo uses an embedded bitmap font. An Angelo demo should load a packaged TrueType font and render its glyph outlines through Prism.

`make -C projects/indium prism` is the graphics boot: QEMU's display opens on Indium (the Indium art as a splash, a translucent progress bar filling across it while startup finishes, then one password field for `harland` under the wordmark, then a terminal on the Indium wallpaper; the art is `assets/indium.png` and `assets/indium-wallpaper.png`, shipped at `/share/indium`), with **no serial console**. It boots at a 1600x900 GOP mode by default: QEMU's VGA device advertises that mode in its EDID, and the loader walks the firmware's mode list and sets the largest direct-colour mode within 1920x1080 rather than the firmware's 1280x800 default. Indium draws its font 1:1 at that size, so the terminal grid is the frame's, not a doubled small grid. Raise it (or the boot test's mode) with `GOP_WIDTH=1920 GOP_HEIGHT=1080`; the boot test refuses a frame under 1400x900. Its boot volume's command line is `-- mode=prism`: `/bin/init` starts the v1 desktop, `/bin/prism_session` (the wallpaper, tiled terminals and the ALT chords), and stays alive. The split v2 session has no window manager yet (prism `ARCHITECTURE_V2.md`, M3), so it is `-- mode=prism-v2` until it reaches parity: `make -C projects/indium prism CMDLINE_prism='-- mode=prism-v2'` starts `/bin/prismd` with the display, input and a broker channel end, then `/bin/prism-session` with the other end, which runs the greeter, one fullscreen `/bin/prismterm` after a login, and the greeter again when the terminal exits, and falls back to `/bin/prism_session` when the v2 binaries or a grant are missing or either process exits. Close the QEMU window to quit. The machine is the same translating one as `shell` (q35 + Intel IOMMU + VirtIO NIC), so `/bin/netd` still starts. COM1 is absent (`-serial none`), which is the point: with no UART the kernel's console output goes to its ring buffer, and to the framebuffer until the session maps it, instead of a byte-at-a-time port write per character (each a VM exit) to a serial line nobody is reading in graphics mode. Under QEMU the 16550 is emulated with no baud limit, so a higher divisor would change nothing. Set `PRISM_LOG=1` to keep a transcript in `build/prism-serial.log` while debugging; it still never takes over the terminal. `QEMU_DISPLAY=` overrides the window target, e.g. `QEMU_DISPLAY="-display none"` for a headless run.

### The desktop VM

`make -C projects/indium indium-desktop` boots the split session (`mode=prism-v2`). Its terminal asks the session to launch `jamz-window` and `tempest` with their own display connections. The local development login uses `harland` for both name and password. Choose a personal phrase when prompted. Keep `build/desktop-authd/accounts` with your disk when backing it up. Use `CMDLINE_prism='quiet -- mode=prism'` to select the older session.

Run `poweroff` in the interactive desktop shell to stop the services, commit pending filesystem changes and request ACPI shutdown. The services have 10 seconds to stop. Save your work in applications first. A failed commit leaves the machine running and reports the error, with its services stopped. The development login has the POWER grant, and HYPERVISOR, which `linux` needs. Other accounts need those grants to use the commands. An account kept from an earlier build is given them when the image is next built.

The desktop machine has the Venus virtio-gpu (`GPU=venus`, 1920x1080 in a GL window, so it needs a host GPU), 4 GB of RAM, sound, the virtio keyboard and tablet, and slirp networking. Its `/home` and `/var` share one Goliath pool on one sparse 20 GB qcow2, `build/desktop-home.qcow2` (`DESKTOP_STORAGE`), separate from `make prism`'s disk; it takes host space only as the guest writes. Set the sizes with `DESKTOP_RAM` and `DESKTOP_STORAGE_SIZE` (`make indium-desktop DESKTOP_RAM=8G`). `PRISM_RAM` doesn't apply here because the target sets it. `make indium-desktop-reset-home` wipes the disk. `tools/test_desktop_storage_boot.sh` boots a guest on a new desktop disk and checks that `df` on `/home` and `/var` shows the pool's size, and that writing to `/home` and to `/tmp` moves the right row. A pool covers its whole disk but for its labels and the metadata's second copy: on the 20 GB disk `df` shows 19.5 GiB, which is what `/home` and `/var` can hold. `df /` shows memory: the runtime tree, `/tmp` included, lives in RAM.

#### Sizes

Every machine's size is a make variable the environment or the command line overrides: `PRISM_RAM` (2G, `make prism`), `SHELL_RAM` (2G, `make shell`, `run-uefi`, `debug-uefi`), `ISO_RAM` (4G, `run-iso`, `debug`), `STORAGE_SIZE` (512M, the size a storage disk is created at), `make shell`'s `SHELL_STORAGE_SIZE` (2G: the dev-box session builds ritzlib and prism on it), and the desktop's `DESKTOP_RAM` (4G) and `DESKTOP_STORAGE_SIZE` (20G).

`STORAGE_SIZE` applies only when the disk is created. Growing an existing disk while the guest is off keeps `/home` and `/var` and their files, and the next boot grows the pool onto the new room; `df` reports the larger pool:

```sh
qemu-img resize projects/indium/build/prism-home.qcow2 20G
```

A pool grown this way keeps the chunk size it was formatted with: a disk created small has 16 MiB chunks, and a disk created at its full size has fewer, larger ones. Don't shrink a disk, and don't resize an encrypted volume (`make fde`): its backup header sits in the last region of the device. To start from an empty disk, run `make prism-reset-home` or `make indium-desktop-reset-home`.

The shell VM boots the translating machine (q35 with an Intel IOMMU, and the VirtIO NIC behind it). Ring-3 networking then works: at the prompt,

```sh
ping 10.0.2.2
```

prints one reply (`reply from 10.0.2.2: 9 bytes: ritz ping`). `/bin/netd` owns the NIC and drives it from userspace; without the IOMMU the kernel keeps the in-kernel stack and `ping` answers `NetAttach: Errno.NoDev (no network service) (-19)`, so the legacy-BIOS `run-iso` and `debug` targets say out loud that ring-3 networking needs `run-uefi` or `shell` (`make help`, AGAST #5086). Use `10.0.2.2`, the QEMU guest gateway, as the first acceptance target.

The shell's ping is outbound only. Slirp gives the guest its private `10.0.2.15`, and its `hostfwd` carries TCP, UDP and unix sockets but not ICMP, so the host cannot ping the guest (`../harland/docs/RING2_NET.md`, "Reaching the guest from the host"). To reach a guest service from the host, give `NETDEV` a forward, e.g. `make -C projects/indium shell NETDEV=user,id=net0,hostfwd=udp:127.0.0.1:10000-:10000` for `udp-recv 10000`; for ICMP, boot with a tap or a hub wire instead of the user network.

Both machines have sound: QEMU's ICH9 HD Audio controller and its `hda-output` codec, which the kernel's HDA driver claims (`../harland/docs/HDA.md`). Type `jamz FILE...` at the shell prompt or in a Prism terminal to hear a WAV, FLAC, MP3 or Ogg Vorbis file on the host, e.g. `jamz /src/rz/projects/audio/test/fixtures/l3_44k_joint.mp3`. When make starts, it prints the host backend it picked (`audio: pipewire (...)`): pipewire, then pa, then alsa, each only if QEMU has the driver and the host is running that server (`tools/qemu_audio.sh`), else `none`. Pick one yourself with `AUDIO=`, e.g. `make -C projects/indium prism AUDIO=pa`; `AUDIO=none` keeps the device but makes no sound, and `AUDIO=wav` writes it to `projects/indium/qemu.wav`. The gate boots the same devices with no sound (`print-shell-qemu`, `tools/test_prism_boot.sh`).

The toolchain milestone starts with a stable Ritz 1 baseline that rebuilds the system. Use that compiler to bootstrap a Ritz 1.1 development tree. The native toolchain work should produce a Ritz-written LLVM IR assembler and ELF linker that run on both Harland and Linux. A first acceptance test should build and run the same small Ritz program on both hosts using those tools. A later gate can rebuild the system with the native toolchain.

## Installation

```bash
# Prerequisites. `lld` is required: indium builds harland, whose UEFI
# bootloader target links with lld-link. Without it the build fails at
# exit 1 with "Cannot link UEFI target 'bootx64': lld-link not found".
sudo apt install qemu-system-x86 qemu-utils ovmf grub-efi mtools dosfstools clang lld

cd projects/indium

# Build everything and create bootable ISO
make

# Boot in QEMU (BIOS/GRUB mode)
make run-iso

# Boot in QEMU (UEFI mode)
make run

# Boot with GUI display (shows framebuffer)
make test-uefi-gui

# Build with GDB debug server
make debug
# Then: gdb -ex "target remote :1234" ../harland/build/debug/harland.elf
```

## Usage

```bash
# Available make targets
make              # Build ISO (default)
make kernel       # Build Harland kernel only
make userspace    # Build all userspace programs
make iso          # Create bootable ISO with GRUB
make ec2-disk     # Create EC2-compatible GPT disk image
make release      # The release build into dist/indium-<ver>/ (see Release below)
make run          # Boot in QEMU (UEFI, translating IOMMU: ring-3 networking)
make run-iso      # Boot in QEMU (BIOS/GRUB; no IOMMU, no ring-3 networking)
make shell        # Boot to an rzsh prompt (UEFI + IOMMU); try: ping 10.0.2.2
make image        # Build the one Indium image every mode boots
make shell-image  # Build the image, the shell's boot volume and its Goliath disk
make builder-image # The thin builder image: only the base tier's programs, the toolchain and /src/rz (docs/DISTRIBUTION.md 5.5)
make builder      # Boot it to the console login (harland, password harland) on this terminal
make native-build  # Build the rest of Indium on the builder image, into out/ritz1/native (needs KVM; docs/DISTRIBUTION.md 5.6)
make prism        # Boot straight into Indium: splash, compositor login, terminal; virtio keyboard, no serial console; on a virtio-gpu, so resizing the window resizes the desktop
make prism GPU=vga    # The same on the std VGA's GOP framebuffer, the fallback real hardware is like: no live resize
make prism GPU=venus  # The same on a Venus virtio-gpu (a GL window), so `vulkan-samples` runs in its terminal
make prism-image  # Build the image and Prism's boot volume (-- mode=prism)
make indium-desktop # The dev desktop: Venus GPU, sound, 4 GB RAM, one 20 GB disk for /home and /var
make indium-desktop-reset-home # Wipe the desktop's /home and /var
make test-uefi-gui # Boot with display (shows graphics)
make debug        # Boot with GDB server on :1234 (BIOS; no ring-3 networking)
make debug-uefi   # Boot with GDB server on :1234 (UEFI + IOMMU)
make clean        # Remove build artifacts
```

## Release

```bash
make release                 # on a commit tagged indium-vX.Y.Z, in a clean tree
RELEASE_DEV=1 make release   # an untagged commit: version X.Y.Z-dev+<sha12>
tools/test_release_boot.sh   # boot the newest dist/indium-<ver>/ under OVMF
```

`make release` refuses a dirty tree, an `INDIUM_VERSION` override and,
without `RELEASE_DEV=1`, a commit with no `indium-v*` tag. It builds the
shipped image (no `/test` layer, no Steven account) and the kernel with
ritz1, refuses an image holding anything its recipe did not ask for, such
as build output (`docs/IMAGE_SIZE.md`, What the image may hold), then writes
`dist/indium-<ver>/`:

| File | What it is |
|---|---|
| `indium-<ver>-x86_64.img` | the boot disk: GPT + FAT32 ESP holding `EFI/BOOT/BOOTX64.EFI`, `harland/kernel.elf`, `harland/initramfs.tar` and `harland/cmdline` (`quiet first-boot -- mode=prism-v2`), nothing else |
| `indium-<ver>-x86_64.img.zst` | the same, zstd level 19 |
| `BOOTX64.EFI`, `kernel.elf`, `initramfs.tar` | the boot files, loose |
| `manifest.json` | version, commit, compiler and its sha256, toolchain key, the ritz1 release cut from the commit (if any), the command line, every file's sha256 and size, each initramfs layer's size and sha256, and the image plan |
| `SHA256SUMS` | every file above |

Two builds of one commit write the same bytes: the disk's GUIDs and FAT
volume id come from the version, and nothing carries a timestamp.
`tools/indium_build.py`'s `release_artifacts(version)` names the files.

## AWS EC2 Deployment — NOT IMPLEMENTED

**There is no deployment tooling in this project.** `projects/indium/deploy/`
does not exist, so neither does `deploy/terraform`. Every `terraform init`,
`terraform apply`, `terraform output` and `terraform destroy` command this
section used to document would fail immediately on a missing directory. (The
only `deploy/` directory in the monorepo belongs to `projects/nexus`, and it is
unrelated.)

What does exist is the disk image itself:

```bash
make ec2-disk        # builds build/ec2-boot.img
```

### Disk Image Format

`build/ec2-boot.img` is shaped for UEFI boot on EC2:

- **GPT partition table** (required for UEFI boot)
- **EFI System Partition (ESP)** — FAT32, type code `EF00`
- One partition, the ESP: sector 2048 to the end of a disk sized to its
  files, containing `/EFI/BOOT/BOOTX64.EFI` (bootloader), `/harland/kernel.elf`
  (kernel) and `/harland/initramfs.tar`, the shipped image (the release's,
  never the test layer). Nitro has no virtio-blk,
  so BOOTX64.EFI reads the TAR from the ESP and passes it to the kernel in
  BootInfo (AGAST #4253); a virtio-blk TAR disk is only the fallback.
  `make run-uefi`'s disk carries the same file.

### Hardware Support (Nitro Instances)

EC2 Nitro instances (t3, c5, m5, etc.) use NVMe for storage (EBS appears as
`/dev/nvme*`), ENA for networking, and UEFI firmware. Driver status in the
harland kernel:

- **NVMe** — implemented
- **ENA** — in progress
- **Serial console** — implemented (readable via `aws ec2 get-console-output`)

None of the above has been re-validated against live EC2 hardware recently; treat
it as a design target. Actually deploying would mean writing the Terraform (or
equivalent) that this section previously described as already present: a builder
instance to `dd` the image onto an EBS volume, a snapshot registered as a
UEFI-bootable AMI with `ena_support`, and an instance booted from it.

## Userspace Programs

| Program | Description |
|---------|-------------|
| `init` | Init process - PID 1, starts the system |
| `rzsh` | Interactive shell |
| `hello` | Print "Hello from Harland!" |
| `true` | Exit with status 0 |
| `false` | Exit with status 1 |
| `exitcode` | Exit with a specific code |
| `echo` | Print command-line arguments |
| `wc` | Count words, lines, and bytes |
| `seq10` | Print numbers 1 through 10 |
| `cat_motd` | Display the message of the day |
| `ping` | Send one ICMP echo through harland's libnet (`NoDev` without a net service) |
| `udp-send` | Send one UDP datagram through harland's libnet |
| `udp-recv` | Receive and print one UDP datagram through harland's libnet |
| `writefile` | Write a line to a file and flush Goliath storage |
| `mkdir` | Create directories using absolute paths or the current working directory |
| `args_test` | Test argument passing |
| `mmap_test` | Test mmap syscall |
| `cwd_test` | Test working-directory syscalls |
| `hello_tier1` | Minimal hello (tier-1 language subset) |
| `minimal_syscall` | Smallest possible syscall program |
| `portable_getpid` | getpid through `ritzlib.sys` |

The test programs above (`hello`, `true`, `false`, `exitcode`, `seq10`,
`cat_motd`, `writefile`, `args_test`, `mmap_test`, `cwd_test`,
`hello_tier1`, `minimal_syscall`, `portable_getpid`) are Harland's Tier-1
fixtures: `projects/harland/tier1` builds them, and the image stages them
under `/test`. The rest build to `projects/indium/build/debug/` with
`./rz build indium`.

Two entries that are **not** built by indium, despite earlier revisions of this
table listing them here:

| Program | Where it actually comes from |
|---------|------------------------------|
| `rzsh` | `projects/rzsh` → `build/debug/rzsh.elf` |
| `prism_demo` | `projects/prism` → `build/debug/prism_demo.elf` |
| `hello_gfx` | `projects/prism` → `build/debug/hello_gfx.elf` |

The initramfs ships every Harland `[[bin]]` of the workspace by rule
(`tools/indium_build.py`; `docs/DISTRIBUTION.md` section 5): a `[[bin]]`
with `target_os = "harland"` in a package the workspace `rz.toml`'s
`members` match ships at `/bin/<name>`, its name minus a trailing
`.harland`. Adding such a bin puts it in the next image; there is no list
to edit. The Makefile's `build/initramfs.tar` and `run-uefi`,
`tools/mkiso.sh`, harland's boot tests and Buddhafinger's console
acceptance test all stage through it. `python3 tools/indium_build.py plan`
prints each image path and the package and bin behind it.

Exceptions sit in the package's own `ritz.toml`:

    [indium]                        # package level
    dir = "/test"                   # default directory for its bins
    compiler = "ritz1"              # needs ritz1

    [bin.NAME.indium]               # per bin
    install = "/bin/other"          # an image path other than the default
    aliases = ["x"]                 # more names for the same ELF
    ship = false                    # not packaged; `reason` is then required
    reason = "why"

A package under `[workspace.exclude]` is scanned only if it has an
`[indium]` table (ritz/ritz1, which ships as `/bin/ritz1`).

Buddhafinger builds with a ritz1 compiler only (#4813): its
`[indium] compiler = "ritz1"` builds it with ritz1 when `COMPILER` is
ritz0 or unset, on this host like every other package; any ritz1 compiler
builds it as itself. The stager brings ritz1 up to date first (`make -C
projects/ritz ritz1-bootstrap`, a no-op when it is current), and the staged ELFs' manifests must name the
compiler that built them. Only its Harland bins ship: the editor as
`/bin/buddhafinger` and `/bin/bf`, and its save contract (#4835) as
`/bin/bf-save-contract`.

The stager fills two directories (AGAST #5092): `<bin-dir>` is the image's
`/bin`, the programs a person runs (the coreutils, the net tools, `init`),
and `<test-dir>` its `/test`, the fixtures init's Tier-1 suite and the boot
scripts spawn. A fixture says `install = "/test/NAME"`, or its package
`dir = "/test"` (indium's own, whose programs then say
`install = "/bin/NAME"`). `init` spawns its suite from `/test` (for example
`/test/hello`, `/test/fd_table_test`), and `make shell`'s `ls /bin` does
not list them. `projects/ritz/tools/test_indium_initramfs_pkgs.py` fails
if init spawns a `/test/NAME` nothing stages there, or if a fixture is
staged in `/bin`.

## Dependencies

- `harland` - Microkernel (kernel must be built first)

## Status

**Active development.** `./rz build indium` is green (exit 0, measured
2026-09-12) and produces all 17 userspace `.elf` binaries. Init, the basic
utilities (hello, true, false, echo, wc, seq10) and the rzsh shell run on
Harland; mmap and argument passing work; UEFI and BIOS bootable images are
buildable. Multi-process support and more utilities are in progress.

Two caveats this README previously omitted:

- Booting requires `lld` for harland's `bootx64` target — see Installation.
- There is no AWS deployment tooling; `make ec2-disk` builds an image, nothing
  ships it. See the EC2 section above.

QEMU boot targets (`make run`, `make run-iso`, `make test-uefi-gui`,
`make debug`) all resolve as real Make targets, but none of them were executed
as part of this documentation pass — they need QEMU and a display/serial session.
Treat their behaviour as unverified here.

## Releases

Indium is released as one versioned image, tagged `indium-v<ver>` and
published as a GitHub release with a QEMU boot disk and an EC2 AMI.
[`docs/RELEASE.md`](docs/RELEASE.md) is the process: what a release is,
the checklist to cut one, verifying a download, and what to do about a bad
one. Each release's notes are in [`release-notes/`](release-notes/), the
first [`v1.0.0.md`](release-notes/v1.0.0.md); `tools/release_notes.py`
generates their changes, ticket and known-issue sections from the tag
range.

## License

MIT License - see LICENSE file
