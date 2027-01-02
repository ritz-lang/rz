# Indium Distribution Makefile
# Builds userspace, kernel, and creates bootable images

# ============================================================================
# Configuration
# ============================================================================

# Paths
HARLAND_DIR = ../harland
BUILD_DIR = build
# The kernel every image here boots: harland's build, copied and stamped
# with the Indium version (tools/indium_version.py). Harland's own build
# stays unstamped, so its cache never holds a version.
HARLAND_KERNEL = $(HARLAND_DIR)/build/debug/harland.elf
KERNEL_ELF = $(BUILD_DIR)/harland.elf
# The image version, rewritten only when it changes (a commit, an edit, a
# tag), so the image and the kernel repack exactly then.
INDIUM_VERSION_FILE = $(BUILD_DIR)/indium-version
BOOTLOADER = $(HARLAND_DIR)/build/debug/BOOTX64.EFI
ISO_FILE = $(BUILD_DIR)/indium.iso
UEFI_DISK = $(BUILD_DIR)/uefi-boot.img
SHELL_STORAGE ?= $(BUILD_DIR)/shell-storage.qcow2
# `make prism`'s storage disk: a qcow2 disk Harland keeps /home and /var on,
# the same pattern as SHELL_STORAGE. It lives in build/ beside it on purpose:
# rebuilding the image (prism-image, kernel, indium tar) never touches this
# file (the pattern rule below only creates it when missing), so only
# `make clean` or the explicit `make prism-reset-home` wipes it, same as
# SHELL_STORAGE's existing guarantee.
PRISM_STORAGE ?= $(BUILD_DIR)/prism-home.qcow2
# The size a storage disk is created at, unless it has its own below (sparse:
# qcow2 allocates as the guest writes). An existing disk keeps its size;
# README.md, "Sizes", grows one.
STORAGE_SIZE ?= 512M
# `make indium-desktop`'s storage disk: one Goliath pool holding /home and
# /var, as PRISM_STORAGE does, big enough to clone and build on. Its own
# file, so `make prism` and its tests never see it.
DESKTOP_STORAGE ?= $(BUILD_DIR)/desktop-home.qcow2
DESKTOP_STORAGE_SIZE ?= 20G
# `make shell`'s storage disk, which the dev-box session (tools/devbox_smoke.sh)
# copies the monorepo onto and builds ritzlib and prism in: STORAGE_SIZE's
# 512M fills before the ritzlib archive is written.
SHELL_STORAGE_SIZE ?= 2G
DESKTOP_RAM ?= 4G

# The Indium image (docs/DISTRIBUTION.md section 7): one system tree that
# `make shell` and `make prism` both boot. They differ only in the boot
# command line (section 7.4), which picks /bin/init's mode, and in their
# QEMU devices.
INDIUM_TAR = $(BUILD_DIR)/indium-initramfs.tar
# INDIUM_TAR's tree as the root pool, a read-only disk of its own the kernel
# finds by the id the command line names (../harland/docs/ROOT_POOL.md), so
# the system is read from the disk as it is used. BOOT_TAR is all the
# initramfs then holds: the rescue shell PID 1 runs when no disk has the pool.
SYSTEM_POOL = $(BUILD_DIR)/system.goliath
BOOT_TAR = $(BUILD_DIR)/boot-initramfs.tar
ROOT_POOL = python3 ./tools/root_pool.py
# The host tool that packs a pool.
GOLIATH2 = ../goliath/build/debug/goliath2
# The shipped image (section 7.2, `indium`): INDIUM_TAR without the test
# layer. `make release` and the EC2 disk pack it; every test boot keeps
# INDIUM_TAR (`indium-test`).
RELEASE_TAR = $(BUILD_DIR)/release-initramfs.tar
# Each mode's boot volume: a directory of links to the one loader, kernel and
# BOOT_TAR with its own harland/cmdline; <directory>.img, the FAT32 disk image
# of it that QEMU boots; and <directory>.goliath, a link to the root pool its
# cmdline names.
BOOT_VOLUMES = $(BUILD_DIR)/boot
SHELL_BOOT = $(BOOT_VOLUMES)/shell
PRISM_BOOT = $(BOOT_VOLUMES)/prism
# The FDE boot order: the unlock client, the mount, then the split Prism
# session (projects/harland/docs/FULL_DISK_ENCRYPTION.md, "Unlock, and why it
# comes before Prism").
UNLOCK_BOOT = $(BOOT_VOLUMES)/unlock
# The volume's own line also has root=<pool id>, which its rule adds.
CMDLINE_shell ?= -- mode=shell
# quiet is a kernel word (projects/harland/kernel/src/boot_options.ritz),
# so it comes before the `--`: it keeps the loader's splash, PRISM_SPLASH on
# the volume, on screen until prism draws: no console text unless the
# kernel panics. /home and /var both persist on every mode's storage disk.
# A PRISM_STORAGE disk last booted before they both did holds only /home:
# boot it once with `home-mount` before the `--` (docs/DISTRIBUTION.md 7.4)
# so its tree lands under /home, not /var.
# `make prism AGENT=on` is a desktop an agent can work (`iris-mcp --prism`,
# projects/iris/docs/DESIGN.md 14.7): a QMP socket at AGENT_QMP, sshd with
# SSH_PUBKEY's login forwarded from this host's AGENT_SSH_PORT, and the split
# session with its accessibility endpoint on. It prints the command to start
# iris-mcp with. Whoever can write to the socket has the machine's keyboard.
AGENT ?= off
AGENT_QMP ?= $(abspath $(BUILD_DIR)/agent.qmp)
AGENT_SSH_PORT ?= 2222
$(if $(filter-out on off,$(AGENT)),$(error AGENT=$(AGENT): use AGENT=on or AGENT=off (the default)))
ifeq ($(AGENT),on)
PRISM_SESSION = split
endif
ifeq ($(PRISM_SESSION),split)
CMDLINE_prism ?= quiet -- mode=prism-v2
else
CMDLINE_prism ?= quiet -- mode=prism
endif
CMDLINE_unlock ?= -- mode=unlock
# The release disk's boot line: the split Prism session with its greeter and
# logins, which the v1 acceptance walkthrough boots. EC2's serial shell is a
# line the AMI step writes, not another image. first-boot is the kernel's
# word: a blank data disk waits for setup (docs/FIRST_BOOT.md).
CMDLINE_release ?= quiet first-boot -- mode=prism-v2

# The dev-box layer: what a person at the rzsh prompt needs to
# build and run a program on the guest. The toolchain ELFs ship by the
# Indium plan (tools/indium_build.py) and are the only things in /bin. What a
# Harland link reads at fixed paths is under /lib (the runtime's start object and linker script,
# which the guest's `rz build` links with). The src layer is the whole
# monorepo at /src/rz, with /share/ritzlib as hard links into it
# (tools/src_layer.py, docs/DISTRIBUTION.md section 6): every fixture the
# guest builds is read from there. /home is the storage disk's and /tmp the
# kernel's (fs/route.ritz), so the image has neither.
REPO_ROOT = $(abspath $(HARLAND_DIR)/../..)
SRC_LAYER_DIR = $(BUILD_DIR)/src
SRC_LAYER_TAR = $(SRC_LAYER_DIR)/src.tar
# Steven's config, a starter file of the default account's home ($(SSH_USER),
# authd's DEFAULT_ACCOUNT): only when the developer asks with
# STEVEN_PACK_ACCOUNT=1, the oauth account copied from STEVEN_ACCOUNT_SRC.
# The token is never committed and never in an image a gate, CI or anyone
# else builds by default. The storage disk holds /home, so the image carries
# the file under /etc/skel/<account> and init copies it to
# /home/<account>/.steven, unless that home has one, then drops its own copy
# (src/home_seed.ritz). A home keeps the account it has: remove
# ~/.steven/account.env in the guest to take a new token.
# Steven's share directory, /share/steven, is what every mode sees: the
# system prompt and the skills (projects/steven/tools/stage_share.py).
STEVEN_SHARE = $(BUILD_DIR)/steven-share
STEVEN_SHARE_STAMP = $(BUILD_DIR)/steven-share.stamp
STEVEN_SHARE_SRC = $(REPO_ROOT)/projects/steven/share
STEVEN_STAGE_SHARE = $(REPO_ROOT)/projects/steven/tools/stage_share.py
STEVEN_HOME = $(BUILD_DIR)/steven-home
STEVEN_HOME_STAMP = $(BUILD_DIR)/steven-home.stamp
STEVEN_PACK_ACCOUNT ?= 0
STEVEN_PACK_FLAG = $(BUILD_DIR)/steven-pack-account.flag
STEVEN_ACCOUNT_SRC ?= $(HOME)/.config/rz/accounts/nevelis.env
RITZ_SKILL = $(REPO_ROOT)/.claude/skills/ritz
RUNTIME_SHIM = $(HARLAND_DIR)/../ritz/runtime/ritz_start.harland.x86_64.o
LINKER_PIE = ../ritz/runtime/harland/linker_pie.ld
# Freedoom's first map. /bin/doom opens this path.
DOOM_WAD = $(REPO_ROOT)/projects/doom/test/fixtures/e1m1.wad
# The GPU cube's two shaders, where /bin/vkcube and `vulkan-samples cube`
# read them (vulkan-samples run.ritz ROOTS): /share is in a session app's view.
CUBE_SHADERS = $(REPO_ROOT)/projects/vulkan-samples/shaders/hello_triangle
# Prism's splash and wallpaper, which the session reads from /share/indium,
# and imgview-sample.png, a picture for the image viewer to open.
# The splash ships pre-decoded (prism session/art.ritz's .xrgb), written from
# its PNG here, so the greeter's first frame has no PNG to decode.
INDIUM_ASSETS = $(REPO_ROOT)/projects/indium/assets
SPLASH_XRGB = $(BUILD_DIR)/art/indium.xrgb
# The loader's boot splash (harland boot_abi/src/splash.ritz): the same art,
# pre-decoded and scaled once for each screen height the loader tries.
BOOT_SPLASH_DIR = $(BUILD_DIR)/art/boot-splash
BOOT_SPLASH_STAMP = $(BOOT_SPLASH_DIR)/.stamp
# toolchain_check compares the guest razm's object with the host razm's, so
# the dev-box image must carry both the kernel .s and that reference object,
# in /lib with the other inputs a tool reads; the toolchain boot test stages
# them itself. Neither is a program's link input.
# The host razm is the toolchain's (projects/ritz/producers.py): the image
# builds only Harland bins, so nothing here builds razm's Linux [[bin]].
HOST_RAZM = python3 $(REPO_ROOT)/projects/ritz/producers.py path razm
KERNEL_S = $(REPO_ROOT)/projects/razm/tests/corpus/kernel/isr_stubs.s
DEVBOX_ISR_O = $(BUILD_DIR)/isr_stubs.linux.o
# mkinitramfs.py's dev-box extras. One list, so the image and
# tools/devbox_smoke.sh's build of it cannot drift.
DEVBOX_INITRAMFS = \
	--file $(RUNTIME_SHIM):/lib/ritz_start.o \
	--file $(LINKER_PIE):/lib/linker_pie.ld \
	--file $(KERNEL_S):/lib/isr_stubs.s \
	--file $(DEVBOX_ISR_O):/lib/isr_stubs.linux.o \
	$(if $(filter 1,$(STEVEN_PACK_ACCOUNT)),--dir $(STEVEN_HOME):/etc/skel/$(SSH_USER)/.steven) \
	--dir $(STEVEN_SHARE):/share/steven \
	--file $(DOOM_WAD):/share/doom/e1m1.wad \
	--dir $(CUBE_SHADERS):/share/vulkan-samples/shaders/hello_triangle \
	--file $(SPLASH_XRGB):/share/indium/indium.xrgb \
	--file $(INDIUM_ASSETS)/indium-wallpaper.png:/share/indium/indium-wallpaper.png \
	--file $(INDIUM_ASSETS)/imgview-sample.png:/share/indium/imgview-sample.png \
	$(LINUX_IMAGE_FILES) \
	--layer $(SRC_LAYER_TAR)

# Alpine's minirootfs, which `linux` (projects/lx) unpacks into its root on
# the first run, at lx's MINIROOTFS path. Every image carries it: the
# release and its sha256 are pinned in harland's tools/alpine_tree.py, which
# fetches it once into ~/.cache/ritz/alpine and refuses any other bytes.
# ALPINE_IMAGE_FILE is its mkinitramfs argument.
ALPINE_MINIROOTFS = $(BUILD_DIR)/alpine-minirootfs.tar.gz
ALPINE_TREE = $(HARLAND_DIR)/tools/alpine_tree.py
ALPINE_IMAGE_FILE = --file $(abspath $(ALPINE_MINIROOTFS)):/share/linux/alpine-minirootfs.tar.gz
# ltpbench's files beside it (projects/lx/bench): the phase script it runs
# under `linux`, the recorded Linux run it compares with, and known.tsv, the
# known-failures/ entries excusing an lx test that ends otherwise. Until a
# Linux run is recorded (harland's tools/lx_ltp_bench.py linux) the image
# carries none, and ltpbench has nothing to compare with.
LTPBENCH_DIR = $(REPO_ROOT)/projects/lx/bench
LTPBENCH_LINUX = $(wildcard $(LTPBENCH_DIR)/ltp_linux.tsv)
LTPBENCH_KNOWN = $(BUILD_DIR)/ltpbench-known.tsv
LTPBENCH_TOOL = $(HARLAND_DIR)/tools/lx_ltp_bench.py
LTPBENCH_FILES = $(LTPBENCH_DIR)/ltpbench.sh $(LTPBENCH_LINUX) $(LTPBENCH_KNOWN)
LTPBENCH_IMAGE_FILE = --file $(LTPBENCH_DIR)/ltpbench.sh:/share/linux/ltpbench/ltpbench.sh \
	$(if $(LTPBENCH_LINUX),--file $(LTPBENCH_LINUX):/share/linux/ltpbench/ltp_linux.tsv) \
	--file $(abspath $(LTPBENCH_KNOWN)):/share/linux/ltpbench/known.tsv
# /share/linux whole, the mkinitramfs arguments: one definition that
# tools/test_linux_boot.sh and tools/test_shell_lx_boot.sh pack too (`make
# print-alpine-file`), the minirootfs first.
LINUX_IMAGE_FILES = $(ALPINE_IMAGE_FILE) $(LTPBENCH_IMAGE_FILE)

# The compiler, picked once for everything this Makefile builds: ritz1 when
# it is built, else ritz0, as tools/build_os.sh builds the image the gate
# boots. `make shell-image COMPILER=ritz0` overrides it. Every build gets it
# as `--compiler`: the kernel (harland's `kernel` target), indium's userspace
# and each package with a Harland [[bin]] (the stager's COMPILER). An
# `[indium] compiler` pin overrides ritz0 (Buddhafinger, deckard: ritz1).
RITZ1_BIN ?= ../ritz/ritz1/build/ritz1
COMPILER ?= $(if $(wildcard $(RITZ1_BIN)),ritz1,ritz0)
# How ritz1 (and ritz1_bootstrap, which builds it) is brought up to date
# before it builds anything: a no-op when it is current, a rebuild when its
# sources moved on, never a stale compiler.
RITZ1_MAKE ?= $(MAKE) -C ../ritz ritz1-bootstrap

# QEMU
QEMU = qemu-system-x86_64 -audio none
# User-net is libslirp. The distro 4.9.1 build leaves the TCP window
# unscaled, so a guest that offers scale is credited one 16-bit field and
# a download stays near 64 KiB in flight. tools/libslirp builds 4.9.1 with
# window scale and 4 MiB socket buffers, plus the urgent-data cap from
# CVE-2026-9539. Recipes search that library first; a missing directory
# leaves the system library in place. The command text stays
# qemu-system-x86_64 so the dry-run pins still match.
LIBSLIRP_PREFIX := $(abspath $(BUILD_DIR)/libslirp/install)
LIBSLIRP_LIBDIR := $(LIBSLIRP_PREFIX)/lib
LIBSLIRP_SO := $(LIBSLIRP_LIBDIR)/libslirp.so.0
export LD_LIBRARY_PATH := $(LIBSLIRP_LIBDIR)$(if $(LD_LIBRARY_PATH),:$(LD_LIBRARY_PATH))

$(LIBSLIRP_SO): tools/libslirp/build.sh tools/libslirp/window-scale.patch tools/libslirp/CVE-2026-9539.patch tools/libslirp/windowtest.c
	bash tools/libslirp/build.sh $(abspath $(BUILD_DIR)/libslirp)
# The CPU of a machine under TCG: harland's SVM CPU (../harland/tools/accel.sh
# HARLAND_SVM_CPU), so lx has a guest backend, plus BMI1 (bextr, which LLVM
# emits), RDRAND, AES-NI and PCLMULQDQ (cryptosec's AES-GCM takes them when
# CPUID reports them, and TCG runs them as helpers), and x2APIC, the LAPIC
# mode a KVM `-cpu host` machine boots in.
QEMU_TCG_CPU := $(shell bash -c '. "$$1" && echo "$$HARLAND_SVM_CPU"' _ $(CURDIR)/../harland/tools/accel.sh),+bmi1,+rdrand,+aes,+pclmulqdq,+x2apic
# The accelerator and CPU of the machines a person boots, chosen once:
# under KVM `-cpu host`, whose VMX or SVM lx runs its guests on, else TCG on
# QEMU_TCG_CPU (tools/qemu_accel.sh; ACCEL=kvm|tcg overrides the probe).
QEMU_ACCEL = $(eval QEMU_ACCEL := $(or $(shell bash $(CURDIR)/tools/qemu_accel.sh $(QEMU_TCG_CPU)),$(error tools/qemu_accel.sh chose no accelerator)))$(QEMU_ACCEL)
# The debug machines stay on TCG: `-d int` logs only there.
QEMU_DEBUG_ACCEL = -accel tcg -cpu $(QEMU_TCG_CPU)

# The translating machine: /bin/netd owns the NIC in its private DMA domain
# (../harland/docs/RING2_NET.md; ../harland/docs/RING1_DRIVER.md "DMA
# domain"). This is test_msix_boot.sh's vtd-shell machine. NET_DEV is the
# one NIC line: that boot script's virtio NIC is pinned to it by
# tools/test_ci_indium_run.py, so the two cannot drift.
#
# IOMMU=off is the same machine with no IOMMU, as an EC2 instance is:
# netd owns the NIC with trusted DMA (RING1_DRIVER.md "Trusted DMA"), and
# the NIC does not ask for translation it would not get.
IOMMU ?= on
QEMU_MACHINE = -machine q35,kernel-irqchip=split
NET_DEV_BASE = virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024
ifeq ($(IOMMU),off)
QEMU_IOMMU =
NET_DEV = $(NET_DEV_BASE)
else
QEMU_IOMMU = -device intel-iommu,intremap=on,eim=on
NET_DEV = $(NET_DEV_BASE),iommu_platform=on
endif
# The NIC's netdev options. print-shell-qemu with NETDEV set to
# "user,id=net0,hostfwd=udp:127.0.0.1:@PORT@-:@PORT@" drives the same machine
# through tools/shell_session.py --net (which fills in @PORT@).
NETDEV ?= user,id=net0

# `make prism NET=bridge [BRIDGE=br0]` (and so `make indium-desktop
# NET=bridge`) puts the NIC on a host bridge through qemu-bridge-helper, so
# the guest leases a LAN address and takes inbound ssh (docs/DESKTOP_BRIDGE.md
# sets the host up). Its MAC is fixed per storage disk, in NET_MAC_FILE next
# to it, made once, so the router's DHCP gives the same address every boot.
# NET=user, slirp, stays the default and adds no MAC.
NET ?= user
BRIDGE ?= br0
$(if $(filter-out user bridge,$(NET)),$(error NET=$(NET): use NET=user (slirp, the default) or NET=bridge [BRIDGE=br0]))
NET_MAC_FILE = $(PRISM_STORAGE).mac
ifeq ($(NET),bridge)
PRISM_NETDEV = bridge,id=net0,br=$(BRIDGE)
PRISM_NET_DEV = $(NET_DEV),mac=$(strip $(file <$(NET_MAC_FILE)))
PRISM_NET_PREREQ = $(NET_MAC_FILE)
# On a LAN the desktop takes ssh logins: sshd starts at boot.
CMDLINE_prism += sshd=on
SSH_LOGINS = on
else
PRISM_NETDEV = $(NETDEV)
PRISM_NET_DEV = $(NET_DEV)
PRISM_NET_PREREQ =
endif
AGENT_QEMU =
ifeq ($(AGENT),on)
AGENT_QEMU = -qmp unix:$(AGENT_QMP),server=on,wait=off
CMDLINE_prism += a11y=on
ifneq ($(NET),bridge)
PRISM_NETDEV = $(NETDEV),hostfwd=tcp:127.0.0.1:$(AGENT_SSH_PORT)-:22
CMDLINE_prism += sshd=on
SSH_LOGINS = on
endif
endif

# Sound. Both machines carry QEMU's ICH9 HD Audio controller and its codec,
# which the kernel's HDA driver claims and /bin/jamz plays through, on the
# audiodev snd0. The hand-run boots (`make shell`, `make prism`) give snd0
# the host's sound server, which tools/qemu_audio.sh picks once and prints:
# pipewire, then pa, then alsa, else none. AUDIO=<driver> overrides the
# pick; AUDIO=none silences the guest. print-shell-qemu, the gate's machine,
# is always silent. The devices themselves are harland/tools/hda_qemu.sh's,
# the one definition the HDA boot test shares.
AUDIO ?=
HDA_DEVICES := $(shell bash $(CURDIR)/../harland/tools/hda_qemu.sh snd0)
AUDIO_BACKEND = $(eval AUDIO_BACKEND := $(or $(shell bash $(CURDIR)/tools/qemu_audio.sh $(firstword $(QEMU)) $(AUDIO)),$(error tools/qemu_audio.sh chose no audio backend)))$(AUDIO_BACKEND)
audiodev = -audiodev $(1),id=snd0

# `make prism`'s console. No serial device by default: with no
# COM1 the kernel logs to its ring and the framebuffer console and every
# console write is a memory write, not the byte-at-a-time COM1 port writes
# (each a VM exit) that made the serial console slow in graphics mode. The
# 16550 has no baud limit under QEMU, so raising the divisor would change
# nothing; not driving COM1 is the fix. PRISM_LOG=1 keeps a transcript in
# build/prism-serial.log for debugging, still never on this terminal.
PRISM_LOG ?= 0
PRISM_SERIAL ?= $(if $(filter 1,$(PRISM_LOG)),file:$(BUILD_DIR)/prism-serial.log,none)

# Interactive COM1, the editor's serial console. The guest divisor latch
# stays 1; QEMU's isa-serial baudbase is what sets the rate (COM1_BAUD).
# Prism stays on PRISM_SERIAL and does not use this. Words hold no spaces.
COM1_BAUD := 921600
SERIAL_MON = -chardev stdio,mux=on,id=con,signal=off -mon chardev=con,mode=readline -serial none -device isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=$(COM1_BAUD)
# `make shell RDB_PIPE=BASE` (or RDB_PIPE in the environment) adds COM2 for
# rdb's debug stub (../rdb/DESIGN.md, "The transport"): the guest reads the
# FIFO BASE.in and writes BASE.out, made when missing, and `rdb --pipe BASE`
# opens them the other way round. Unset, the command line is unchanged.
RDB_PIPE ?=
RDB_SERIAL_ARGS = -chardev pipe,id=rdb,path=$(RDB_PIPE) -device isa-serial,chardev=rdb,iobase=0x2f8,irq=3
RDB_SERIAL = $(if $(RDB_PIPE),$(empty) $(RDB_SERIAL_ARGS))
RDB_FIFOS = $(if $(RDB_PIPE),for f in $(RDB_PIPE).in $(RDB_PIPE).out; do [ -p "$$f" ] || mkfifo "$$f" || exit 1; done)

# The Prism screen's mode, which QEMU advertises in the display's EDID:
# OVMF's virtio-gpu driver and the kernel's scanout take it, so the session
# gets a frame of at least 1400x900 instead of the firmware's 1280x800
# default. On GPU=vga the loader sets the largest GOP mode within 1920x1080.
# Raise it, for a larger host display, with GOP_WIDTH=1920 GOP_HEIGHT=1080.
GOP_WIDTH ?= 1600
GOP_HEIGHT ?= 900
# Guest RAM: PRISM_RAM for `make prism`, SHELL_RAM for `make shell` and the
# run-uefi and debug-uefi machines, ISO_RAM for the legacy BIOS ones.
PRISM_RAM ?= 2G
SHELL_RAM ?= 2G
ISO_RAM ?= 4G

# The guest's GPU. GPU=virtio (the default) is a 2D virtio-gpu at the GOP
# mode above: the kernel's virtio-gpu driver scans the session's frame out,
# and resizing the window resizes the guest's display live
# (projects/prism/docs/DISPLAY_RESIZE.md; GTK's zoom-to-fit must stay off).
# hostmem gives the device the host-visible region the kernel reports.
# GPU=vga is the std VGA's linear framebuffer, the GOP-only machine real
# hardware is like: the boot-time mode, no live resize.
# GPU=venus is the Venus virtio-gpu test_prism_boot.sh's vulkan stage boots
# (projects/prism/docs/GPU.md), the one `vulkan-samples` needs: without a
# Venus device every submit is the kernel's ENODEV. It needs a GL display;
# QEMU_DISPLAY overrides the window. Guest RAM stays plain: with a memfd
# behind it, QEMU 10.2.1 crashes freeing a blob the kernel unmapped, as it
# does for every GPU process that exits (projects/prism/docs/GPU.md).
GPU ?= virtio
VGPU_HOSTMEM = 256M
VENUS_WIDTH = 1920
VENUS_HEIGHT = 1080
VENUS_HOSTMEM = 1024M
PRISM_VIDEO_virtio = -vga none \
	-device virtio-gpu-pci,edid=on,xres=$(GOP_WIDTH),yres=$(GOP_HEIGHT),hostmem=$(VGPU_HOSTMEM)
PRISM_VIDEO_vga = -device VGA,edid=on,xres=$(GOP_WIDTH),yres=$(GOP_HEIGHT)
PRISM_VIDEO_venus = -vga none \
	-device virtio-gpu-gl-pci,edid=on,xres=$(VENUS_WIDTH),yres=$(VENUS_HEIGHT),blob=on,hostmem=$(VENUS_HOSTMEM),venus=on
PRISM_DISPLAY_virtio =
PRISM_DISPLAY_vga =
PRISM_DISPLAY_venus = -display gtk,gl=on
PRISM_VIDEO = $(or $(PRISM_VIDEO_$(GPU)),$(error GPU=$(GPU): use GPU=virtio, GPU=vga or GPU=venus))
PRISM_DISPLAY = $(or $(QEMU_DISPLAY),$(PRISM_DISPLAY_$(GPU)))

# The keyboard Prism reads key events from, and the one the gate's Prism boot
# (tools/test_prism_boot.sh) types its login into. Without it QEMU gives the
# window only the PS/2 keyboard, a machine the gate never boots.
PRISM_KEYBOARD = virtio-keyboard-pci,romfile=
# The tablet Prism's pointer reads. A relative mouse would fight it, so the
# line has the tablet and not both.
PRISM_TABLET = virtio-tablet-pci
# The host Vulkan daemon and the guest share this file through ivshmem-plain.
PANDA_SHM = $(abspath $(BUILD_DIR)/panda-shm)
PANDA_QMP = $(abspath $(BUILD_DIR)/panda.qmp)
PANDA_RENDER = $(abspath $(BUILD_DIR)/vkrender)
PANDA_ASSETS = $(abspath ../panic-panda/assets)

# Find OVMF firmware
OVMF_CODE := $(shell for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do [ -f "$$p" ] && echo "$$p" && break; done)

# The initramfs ships every Harland [[bin]] of the workspace by rule
# (tools/indium_build.py; docs/DISTRIBUTION.md section 5), staged for this
# Makefile, tools/mkiso.sh and harland's boot scripts alike. Their ELFs are staged in
# INITRAMFS_BIN (/bin) and INITRAMFS_TEST (/test): the tools a person runs
# and the fixtures init's Tier-1 suite spawns, apart. Neither is indium's
# own build/debug, which lacked prism's hello_gfx.
INITRAMFS_BIN = $(BUILD_DIR)/initramfs-bin
INITRAMFS_TEST = $(BUILD_DIR)/initramfs-test
# OS_LAYER=DIR packs INDIUM_TAR from the binaries tools/build_os.sh staged in
# DIR (out/<compiler>/<profile>) and builds none, so harland's laptop stick
# holds what every boot test boots. Give it a BUILD_DIR of its own.
OS_LAYER ?=
ifneq ($(OS_LAYER),)
INITRAMFS_BIN = $(OS_LAYER)/initramfs
INITRAMFS_TEST = $(OS_LAYER)/initramfs-test
endif

# Headless runs: make run-uefi QEMU_DISPLAY="-display none"
QEMU_DISPLAY ?=

# VirtIO disks
INITRAMFS = $(BUILD_DIR)/initramfs.qcow2
STORAGE = $(BUILD_DIR)/storage.qcow2

# The encrypted data volume (FDE E3.3, ../harland/docs/FULL_DISK_ENCRYPTION.md,
# docs/FDE_IMAGE.md). It is a raw image with the FDE primary and backup
# headers at either end; Goliath's payload sits between them once the guest
# attaches the crypt layer. `make fde` and `make fde-test` run ONE recipe,
# FDE_BUILD, and differ only in where the passphrase comes from and in the
# test volume's fixed Argon2id cost.
#
# The formatter is cryptosec's hosted `fde_format` from E3.1,
# built by `./rz build cryptosec`; without it this target names the
# dependency. FDE_FORMAT overrides the path.
FDE_DIR = $(BUILD_DIR)/fde
FDE_STORAGE = $(FDE_DIR)/storage.raw
FDE_TEST_STORAGE = $(FDE_DIR)/storage-test.raw
FDE_TEST_PASSPHRASE ?= $(FDE_DIR)/test-passphrase
FDE_FORMAT ?= $(REPO_ROOT)/projects/cryptosec/build/debug/fde_format
FDE_SIZE ?= 512M
# The passphrase is a FILE supplied out of band, never a word in this
# recipe: it is read by tools/fde_image.py and handed to the formatter on
# stdin. A tracked file is refused.
FDE_PASSPHRASE_FILE ?=
# No --force here: a volume that already holds data is never silently
# reformatted (that would draw a new master key). To reformat on purpose,
# remove the volume or run the tool with --force.
FDE_BUILD = python3 tools/fde_image.py build --size $(FDE_SIZE) --formatter "$(FDE_FORMAT)"
# The known-key volume's Argon2id cost: TEST-ONLY, far below a real volume's.
# A fixed cost keeps the guest's unlock under QEMU (TCG in CI) independent
# of the host that built the image; `make fde` passes none, so the
# formatter calibrates. fde_image.py refuses a cost without --test-volume.
FDE_TEST_COST = --kdf-memory-kib 8192 --kdf-passes 1 --kdf-lanes 1 --test-volume

# The machine that boots an encrypted volume (`make fde-shell`,
# `make print-fde-qemu`): FDE_VOLUME is its storage disk, FDE_BOOT the boot
# volume: every disk-backed mode runs the unlock stage first, so SHELL_BOOT
# unlocks into rzsh where UNLOCK_BOOT goes on to Prism. FDE_QMP is the socket a test sends keys and takes
# screendumps through.
FDE_VOLUME ?= $(FDE_STORAGE)
FDE_BOOT ?= $(UNLOCK_BOOT)
FDE_QMP ?= $(abspath $(BUILD_DIR)/fde.qmp)

# ============================================================================
# Phony targets
# ============================================================================

# Every `===` phase line is stamped `[+S.mmms] ` on one timeline shared with
# tools/indium_build.py and each `rz build` (tools/phase.py): the origin
# is taken once, when make reads this file, unless a caller exported one.
# RZ_TIMING=0 prints the lines unstamped.
PHASE = python3 $(CURDIR)/tools/phase.py say
ifndef RZ_TIMING_ORIGIN
RZ_TIMING_ORIGIN := $(shell python3 $(CURDIR)/tools/phase.py origin)
endif
export RZ_TIMING_ORIGIN

.PHONY: all clean release builder-release release-ami compiler kernel userspace initramfs-bin goliath2 iso run run-iso run-uefi image alpine-rootfs print-alpine-file shell shell-image native-check devbox-smoke rdb-smoke prism prism-image unlock-image prism-reset-home indium-desktop indium-desktop-reset-home fde fde-test fde-shell fde-boot-test tpm-boot-test setup-boot-test print-fde-qemu debug test test-uefi test-uefi-gui ec2-disk ec2-boot print-net-dev print-shell-qemu print-shell-cmdline print-unlock-cmdline print-prism-cmdline print-prism-video print-release-qemu print-release-cmdline help print-ec2-cmdline

all: iso

# ============================================================================
# Build targets
# ============================================================================

# Say which compiler builds the image, once, and bring ritz1 up to date
# when it is the one.
compiler:
	@$(PHASE) "=== indium: building with $(COMPILER) (override: COMPILER=ritz0|ritz1_bootstrap|ritz1) ==="
ifneq ($(filter ritz1_bootstrap ritz1,$(COMPILER)),)
	$(RITZ1_MAKE)
endif

# Build the Harland kernel (delegates to harland project)
kernel: compiler $(INDIUM_VERSION_FILE)
	@$(PHASE) "=== Building Harland Kernel ==="
	$(MAKE) -C $(HARLAND_DIR) kernel COMPILER=$(COMPILER)
	python3 ./tools/indium_version.py stamp-kernel $(HARLAND_KERNEL) $(KERNEL_ELF)

$(INDIUM_VERSION_FILE): FORCE
	@mkdir -p $(@D)
	@python3 ./tools/indium_version.py version > $@.new
	@if cmp -s $@.new $@; then rm -f $@.new; else mv -f $@.new $@; fi

# Build userspace programs
userspace: compiler
	@$(PHASE) "=== Building Indium Userspace ==="
	../../rz build indium --compiler $(COMPILER)

# Build bootable ISO with kernel and userspace
iso: kernel
	@$(PHASE) "=== Creating Indium ISO ==="
	@mkdir -p $(BUILD_DIR)
	COMPILER=$(COMPILER) ./tools/mkiso.sh

# Create UEFI boot disk (uses mtools, no root required)
$(UEFI_DISK): kernel $(BUILD_DIR)/initramfs.tar
	@$(PHASE) "=== Creating UEFI Boot Disk ==="
	@mkdir -p $(BUILD_DIR)
	@# 64MB FAT32 image: BOOTX64.EFI, harland/kernel.elf, startup.nsh and
	@# harland/initramfs.tar, which BOOTX64.EFI hands the kernel in BootInfo
	@# (AGAST #4253), so the disk boots with no virtio-blk initramfs disk.
	@# tools/mkuefi.py logs and time-limits each step and never runs dd,
	@# which hung here (AGAST #2748).
	@echo '@echo -off' > $@.startup.nsh
	@echo 'FS0:\EFI\BOOT\BOOTX64.EFI' >> $@.startup.nsh
	python3 ./tools/mkuefi.py $@ $(BOOTLOADER) $(KERNEL_ELF) $@.startup.nsh $(BUILD_DIR)/initramfs.tar

# Create EC2-compatible UEFI boot disk with GPT partition table
# EC2 requires a proper GPT with EFI System Partition for UEFI boot
# Layout: one partition, the ESP (FAT32, sector 2048 to the end of a disk sized to its files):
#   /EFI/BOOT/BOOTX64.EFI, /harland/kernel.elf, /harland/initramfs.tar,
#   /harland/cmdline, /startup.nsh
# Nitro has NVMe, no virtio-blk, so the kernel can't read a raw TAR disk:
# BOOTX64.EFI reads harland/initramfs.tar with the UEFI file protocol and
# passes it in BootInfo.
EC2_DISK = $(BUILD_DIR)/ec2-boot.img
#
# The disk packs the shipped image, RELEASE_TAR: never the test layer.
#
# The EC2 disk's command line: init asks for a login on the serial console,
# which anybody the AWS account lets connect to it reaches, and starts
# /bin/sshd beside it (projects/ssh/etc/sshd.toml). setup=ec2 makes the
# instance's account from its metadata, once; nobody can log in on the console
# until that account is given a password over ssh (docs/FIRST_BOOT.md, "EC2").
CMDLINE_ec2 ?= -- mode=login sshd=on setup=ec2
#
# The release AMI's line alone adds ebs-data-format: the kernel formats the
# AMI's own data volume, whose unwritten blocks need not read as zeros, unless
# it holds something known (docs/FIRST_BOOT.md, "The data volume").
CMDLINE_ami ?= ebs-data-format $(CMDLINE_ec2)
#
# tools/mkec2disk.py builds the disk without root: no sudo, losetup, sgdisk
# or mkfs.vfat, none of which a task room has.
#
# EC2_NET_RESPONDER=1 also writes the \harland\net-responder marker: the
# acceptance boot then keeps polling for a peer instance's ping.
# The stamp file makes toggling the flag rebuild the image; a plain
# `make ec2-disk` never waits for a peer that is not there.
EC2_NET_RESPONDER ?= 0
EC2_RESPONDER_STAMP = $(BUILD_DIR)/.ec2-net-responder-$(EC2_NET_RESPONDER)
EC2_DISK_ARGS = $(if $(filter 1,$(EC2_NET_RESPONDER)),--net-responder,)
ec2-disk: $(EC2_DISK)

$(EC2_RESPONDER_STAMP):
	@mkdir -p $(BUILD_DIR)
	@rm -f $(BUILD_DIR)/.ec2-net-responder-*
	@touch $@

$(EC2_DISK): kernel $(RELEASE_TAR) $(EC2_RESPONDER_STAMP)
	@$(PHASE) "=== Creating EC2 Boot Disk (GPT + ESP) ==="
	@mkdir -p $(BUILD_DIR)
	python3 ./tools/mkec2disk.py $@ $(BOOTLOADER) $(KERNEL_ELF) $(RELEASE_TAR) $(EC2_DISK_ARGS) \
		--cmdline '$(CMDLINE_ec2)'

# One guarded boot on a real Nitro t3.micro: build, snapshot, apply, poll the
# serial console for rzsh, save the log to boot-logs/, destroy everything.
# Needs AWS credentials (the DEFAULT profile or AWS_*) for account
# 412381736149, or for the one EC2_BOOT_ARGS='--account <id>' names; any
# other is refused. Never from CI.
# EC2_BOOT_ARGS=--dry-run touches no AWS.
ec2-boot:
	./iac/run.sh $(EC2_BOOT_ARGS)

# ============================================================================
# Run targets
# ============================================================================

# Build every package with a Harland [[bin]] and stage its ELFs in
# INITRAMFS_BIN and INITRAMFS_TEST, with COMPILER, or a package's
# `[indium] compiler` pin under ritz0 (Buddhafinger, deckard: ritz1). A package that builds no ELF is an error, not a
# silently thinner initramfs.
ifeq ($(OS_LAYER),)
initramfs-bin: compiler
	COMPILER=$(COMPILER) python3 ./tools/indium_build.py stage $(INITRAMFS_BIN) $(INITRAMFS_TEST)
else
initramfs-bin:
	@test -d $(INITRAMFS_BIN) -a -d $(INITRAMFS_TEST) || { echo "error: no OS layer in $(OS_LAYER): run tools/build_os.sh" >&2; exit 1; }
endif

# Create initramfs TAR from the staged packages
$(BUILD_DIR)/initramfs.tar: initramfs-bin
	@$(PHASE) "=== Creating Initramfs TAR ==="
	python3 $(HARLAND_DIR)/tools/mkinitramfs.py \
		--bin-dir $(INITRAMFS_BIN) \
		--test-dir $(INITRAMFS_TEST) \
		--output $(BUILD_DIR)/initramfs.tar

# Create QCOW2 initramfs disk for QEMU
$(INITRAMFS): $(BUILD_DIR)/initramfs.tar
	@$(PHASE) "=== Creating Initramfs QCOW2 ==="
	python3 $(HARLAND_DIR)/tools/mkinitramfs.py \
		--bin-dir $(INITRAMFS_BIN) \
		--test-dir $(INITRAMFS_TEST) \
		--output $(INITRAMFS)

$(DESKTOP_STORAGE): STORAGE_SIZE = $(DESKTOP_STORAGE_SIZE)
$(SHELL_STORAGE): STORAGE_SIZE = $(SHELL_STORAGE_SIZE)
$(sort $(STORAGE) $(SHELL_STORAGE) $(PRISM_STORAGE) $(DESKTOP_STORAGE)):
	@mkdir -p "$(@D)"
	qemu-img create -f qcow2 "$@" $(STORAGE_SIZE)

# Default run: the translating UEFI machine, so ring-3 networking works.
# The legacy BIOS image (run-iso) cannot put the NIC behind an IOMMU.
run: run-uefi

# Run with ISO (BIOS/Multiboot2 boot). No IOMMU on this machine, so netd
# never starts and `ping` answers Errno.NoDev: say so, don't fall back
# silently.
run-iso: iso $(INITRAMFS) $(STORAGE) $(LIBSLIRP_SO)
	@echo "NOTE: legacy BIOS boot has no IOMMU: ring-3 networking (ping) needs run-uefi or shell" >&2
	$(QEMU) $(QEMU_ACCEL) \
		-cdrom $(ISO_FILE) \
		-device virtio-blk-pci,drive=initramfs \
		-drive file=$(INITRAMFS),format=qcow2,if=none,id=initramfs \
		-device virtio-blk-pci,drive=storage \
		-drive file=$(STORAGE),format=qcow2,if=none,id=storage \
		-device virtio-net-pci,netdev=net0 \
		-netdev $(NETDEV) \
		-device virtio-keyboard-pci \
		-device virtio-mouse-pci \
		-m $(ISO_RAM) \
		-smp 4 \
		$(SERIAL_MON) \
		-no-reboot

# Run with UEFI (uses mtools-based disk image) on the translating machine,
# so the guest can reach ring-3 networking.
run-uefi: $(UEFI_DISK) $(INITRAMFS) $(STORAGE) $(LIBSLIRP_SO)
	@if [ -z "$(OVMF_CODE)" ]; then echo "ERROR: OVMF not found. Install ovmf package."; exit 1; fi
	$(QEMU) $(QEMU_ACCEL) $(QEMU_MACHINE) $(QEMU_IOMMU) \
		-drive if=pflash,format=raw,readonly=on,file=$(OVMF_CODE) \
		-drive format=raw,file=$(UEFI_DISK) \
		-device virtio-blk-pci,drive=initramfs \
		-drive file=$(INITRAMFS),format=qcow2,if=none,id=initramfs \
		-device virtio-blk-pci,drive=storage \
		-drive file=$(STORAGE),format=qcow2,if=none,id=storage \
		-device $(NET_DEV) \
		-netdev $(NETDEV) \
		-device virtio-keyboard-pci \
		-device virtio-mouse-pci \
		-m $(SHELL_RAM) \
		-smp 4 \
		$(SERIAL_MON) $(QEMU_DISPLAY) \
		-no-reboot

# The Harland entry-object shim rld links into a guest program. Every
# Harland link the stager runs lowers it with rllvm first, so it is there
# once initramfs-bin is.
$(RUNTIME_SHIM): initramfs-bin
	@test -f $@ || { echo "error: $@ was not built by the stager" >&2; exit 1; }

# The Linux-built kernel object toolchain_check's guest razm must reproduce
# byte for byte. Assembled every build, by today's toolchain razm, and
# replaced only when its bytes change, so the image is not repacked.
$(DEVBOX_ISR_O): $(KERNEL_S) FORCE
	@mkdir -p $(BUILD_DIR)
	razm=$$($(HOST_RAZM)) && "$$razm" --64 -o $@.new $<
	@cmp -s $@.new $@ || cp $@.new $@

$(SPLASH_XRGB): $(INDIUM_ASSETS)/indium.png tools/prism_art.py
	@mkdir -p $(dir $@)
	python3 tools/prism_art.py xrgb $< $@

$(BOOT_SPLASH_STAMP): $(INDIUM_ASSETS)/indium.png tools/splash_art.py tools/prism_art.py $(HARLAND_DIR)/boot_abi/src/splash.ritz
	python3 tools/splash_art.py $< $(BOOT_SPLASH_DIR)
	touch $@

# The Indium image: every staged binary, indium's /bin/init, and the dev-box
# layer (DEVBOX_INITRAMFS) that puts the toolchain's link inputs and the
# monorepo on it, so the shell can compile and run a program; INDIUM_TAR adds
# the test layer's fixtures, RELEASE_TAR does not. The src layer is keyed on
# its content: an unchanged tree reuses build/src/src.tar. The image is
# packed to a scratch file and moved in only when its bytes changed
# (mkinitramfs.py packs reproducibly), so a mode that finds the image current
# replaces nothing. An image holding anything these arguments did not ask for
# (build output, an untracked source file, a stray tree) is refused.
# $(1): mkinitramfs.py's arguments beyond /bin and the dev-box layer.
IMAGE_INPUTS = initramfs-bin $(wildcard services/*.toml) $(INDIUM_VERSION_FILE) $(RUNTIME_SHIM) $(DEVBOX_ISR_O) $(SPLASH_XRGB) $(INDIUM_ASSETS)/indium-wallpaper.png $(INDIUM_ASSETS)/imgview-sample.png $(STEVEN_HOME_STAMP) $(STEVEN_SHARE_STAMP) $(ALPINE_MINIROOTFS) $(LTPBENCH_FILES)
define PACK_IMAGE
	@$(PHASE) "=== Staging the monorepo for /src/rz ==="
	python3 tools/src_layer.py stage --root $(REPO_ROOT) --out $(SRC_LAYER_DIR)
	@$(PHASE) "=== Packing the Indium image: $@ ==="
	python3 $(HARLAND_DIR)/tools/mkinitramfs.py --bin-dir $(INITRAMFS_BIN) \
		$(1) $(DEVBOX_INITRAMFS) --output $@.new
	python3 $(ALPINE_TREE) check-image $@.new
	python3 ./tools/indium_build.py contents $@.new $(1) $(DEVBOX_INITRAMFS)
	python3 ./tools/indium_build.py size $@.new
	@if cmp -s $@.new $@; then rm -f $@.new; echo "indium image unchanged: $@"; else mv -f $@.new $@; fi
endef

# The image viewer's open gate pictures (projects/imgview/README.md): test
# fixtures, so INDIUM_TAR carries them and RELEASE_TAR does not.
IMGVIEW_GATE_DIR = $(REPO_ROOT)/projects/imgview/test/gate
IMGVIEW_GATE_FIXTURES = $(wildcard $(IMGVIEW_GATE_DIR)/*)
IMGVIEW_GATE_FILES = --dir $(IMGVIEW_GATE_DIR):/share/imgview

# The program that asks for the desktop windows' trees. init turns the
# endpoint on (a11y=on) only in an image that has it here, so no release
# image does.
A11Y_ASKER = --file $(INITRAMFS_TEST)/prism-a11y.elf:/bin/prism-a11y

# The developer image's signing chain (harland tools/pkgkeys.py dev-root):
# made once per build directory and reused, so the image stays reproducible.
# svcd trusts a binary signed with it, and /bin/pkgsign signs with it.
DEV_KEYS_DIR = $(BUILD_DIR)/dev-keys

# The split desktop keeps its local login across image and network changes.
# One that takes ssh logins (SSH_LOGINS: NET=bridge, AGENT=on) also seeds
# the SSH public key. Other images need neither.
# The name is authd's DEFAULT_ACCOUNT, whose environment init gives a shell
# started without a login.
SSH_USER := $(shell sed -n 's/^pub const DEFAULT_ACCOUNT: StrView = "\([^"]*\)"$$/\1/p' ../authd/lib/login_env.ritz)
ifeq ($(SSH_USER),)
$(error no DEFAULT_ACCOUNT in ../authd/lib/login_env.ritz)
endif
SSH_USER_PASSWORD = harland
SSH_PUBKEY ?= $(firstword $(wildcard $(HOME)/.ssh/id_ed25519.pub))
SSH_SEED = $(BUILD_DIR)/ssh-seed
SSH_SEED_STAMP = $(SSH_SEED).stamp
SSH_SEED_FLAG = $(SSH_SEED).flag
# authd's hosted adduser. The split session's image builds it; otherwise
# `./rz build authd` does, and an image with ssh logins and no such build
# names the dependency.
# SSH_ADDUSER overrides the path.
SSH_ADDUSER ?= $(REPO_ROOT)/projects/authd/build/debug/adduser
# authd's hosted grant, beside it.
AUTHD_GRANT ?= $(dir $(SSH_ADDUSER))grant
SSH_SEED_FILES = $(if $(SSH_LOGINS),--dir $(SSH_SEED)/authd:/etc/authd --dir $(SSH_SEED)/keys:/etc/sshd/authorized_keys)

ifeq ($(PRISM_SESSION),split)
DESKTOP_AUTH = $(BUILD_DIR)/desktop-authd
SSH_SEED_FILES = --dir $(DESKTOP_AUTH):/etc/authd $(if $(SSH_LOGINS),--dir $(SSH_SEED)/keys:/etc/sshd/authorized_keys)
# The account is made once and kept, with its keys, so a grant it lacks is
# added to it, not made with it.
DESKTOP_GRANTS = $(BUILD_DIR)/desktop-grants.stamp
$(INDIUM_TAR): $(DESKTOP_GRANTS)
$(DESKTOP_GRANTS): $(DESKTOP_AUTH)/accounts | $(AUTHD_GRANT)
	"$(AUTHD_GRANT)" --store $(DESKTOP_AUTH) --power --hypervisor $(SSH_USER) >/dev/null
	touch $@

$(DESKTOP_AUTH)/accounts: | $(SSH_ADDUSER)
	mkdir -p $(@D)
	printf '%s\n' "$(SSH_USER_PASSWORD)" | "$(SSH_ADDUSER)" --store $(@D) $(SSH_USER) >/dev/null

# After the stage, which builds authd's Harland bins in the same build/debug,
# and one after the other for the same reason.
$(SSH_ADDUSER) $(AUTHD_GRANT) &: ../authd/lib/cli.ritz ../authd/src/tool.ritz | initramfs-bin
	COMPILER=$(COMPILER) python3 ./tools/indium_build.py host authd adduser
	COMPILER=$(COMPILER) python3 ./tools/indium_build.py host authd grant
endif

$(INDIUM_TAR): $(IMAGE_INPUTS) $(IMGVIEW_GATE_FIXTURES) $(SSH_SEED_STAMP)
	$(call PACK_IMAGE,--test-dir $(INITRAMFS_TEST) $(IMGVIEW_GATE_FILES) $(A11Y_ASKER) --dev-keys $(DEV_KEYS_DIR) $(SSH_SEED_FILES))

# Changing sessions also changes whether the image needs a local account.
$(SSH_SEED_FLAG): FORCE
	@mkdir -p $(@D)
	@echo "$(SSH_LOGINS) $(SSH_PUBKEY) $(PRISM_SESSION)" | cmp -s - $@ || echo "$(SSH_LOGINS) $(SSH_PUBKEY) $(PRISM_SESSION)" > $@

$(SSH_SEED_STAMP): $(SSH_SEED_FLAG) $(if $(SSH_LOGINS),$(SSH_PUBKEY))
	rm -rf $(SSH_SEED)
	mkdir -p $(SSH_SEED)/authd $(SSH_SEED)/keys
	@if [ -n "$(SSH_LOGINS)" ]; then \
		grep -qE '^ssh-ed25519 [A-Za-z0-9+/=]+( |$$)' "$(SSH_PUBKEY)" 2>/dev/null || { \
			echo "error: an image that takes ssh logins needs SSH_PUBKEY, an ssh-ed25519 public key, to log in with: '$(SSH_PUBKEY)' is not one (ssh-keygen -t ed25519, or SSH_PUBKEY=<file>.pub)" >&2; exit 1; }; \
		grep -E '^ssh-ed25519 ' "$(SSH_PUBKEY)" > $(SSH_SEED)/keys/$(SSH_USER); \
	fi
	@if [ -n "$(SSH_LOGINS)" ] && [ "$(PRISM_SESSION)" != split ]; then \
		[ -x "$(SSH_ADDUSER)" ] || { \
			echo "error: Indium makes its login account with authd's adduser: build the authd package first, or set SSH_ADDUSER (not found: $(SSH_ADDUSER))" >&2; exit 1; }; \
		printf '%s\n' "$(SSH_USER_PASSWORD)" | "$(SSH_ADDUSER)" --store $(SSH_SEED)/authd --hypervisor $(SSH_USER) >/dev/null || exit 1; \
	fi
	touch $@

$(RELEASE_TAR): $(IMAGE_INPUTS)
	$(call PACK_IMAGE,)

# The release: from a clean tree on an indium-v* tag (RELEASE_DEV=1 allows
# an untagged commit), RELEASE_TAR and the kernel built with ritz1 and no
# Steven account, packed by tools/indium_build.py into DIST_DIR/indium-<ver>/:
# the boot disk and its zstd, the loose boot files, the QEMU launcher
# (dist/indium-run) and docs/INSTALL.md, manifest.json and SHA256SUMS. The tree is checked before the build, which is long, and again
# by `pack`.
DIST_DIR ?= $(CURDIR)/dist
RELEASE = python3 ./tools/indium_build.py release
RELEASE_PLAN = $(BUILD_DIR)/release-plan.json
TOOLCHAIN_KEY = python3 $(REPO_ROOT)/projects/ritz/tools/builder_src_key.py --toolchain HEAD

release:
	@$(RELEASE) check
	$(MAKE) COMPILER=ritz1 STEVEN_PACK_ACCOUNT=0 kernel $(RELEASE_TAR)
	python3 ./tools/indium_build.py plan --json > $(RELEASE_PLAN)
	$(RELEASE) pack --dist $(DIST_DIR) --efi $(BOOTLOADER) --kernel $(KERNEL_ELF) \
		--initramfs $(RELEASE_TAR) --cmdline '$(CMDLINE_release)' --plan $(RELEASE_PLAN) \
		--compiler ritz1 --compiler-bin $(RITZ1_BIN) --toolchain-key "$$($(TOOLCHAIN_KEY))" \
		--launcher dist/indium-run --install docs/INSTALL.md

# The gold builder image (docs/RELEASE.md): the builder image less its
# development account, packed as `release` packs the full one, from a commit
# tagged indium-v<ver>-builder.<n>. Its disk boots the serial line, as
# `indium-run --serial` boots any disk. A directory of its own: an untagged
# commit gives both images the same version.
builder-release:
	@$(RELEASE) check --image builder
	$(MAKE) COMPILER=ritz1 builder-kernel $(BUILDER_RELEASE_TAR)
	python3 ./tools/indium_build.py plan --tier base --json > $(RELEASE_PLAN)
	$(RELEASE) pack --dist $(DIST_DIR)/builder --efi $(BOOTLOADER) --kernel $(KERNEL_ELF) \
		--initramfs $(BUILDER_RELEASE_TAR) --image builder --cmdline '$(CMDLINE_release_serial)' \
		--plan $(RELEASE_PLAN) --compiler ritz1 --compiler-bin $(RITZ1_BIN) \
		--toolchain-key "$$($(TOOLCHAIN_KEY))" --launcher dist/indium-run \
		--install docs/BUILDER_IMAGE.md --fetcher dist/indium-builder

# The release's EC2 AMI, by hand on the release manager's host, never from
# CI (decision R-D2): tools/ec2_ami.py checks the disk of
# DIST_DIR/indium-$(VERSION)-published/ (downloaded from the GitHub release)
# or else DIST_DIR/indium-$(VERSION)/ against SHA256SUMS, uploads a copy
# whose command line is CMDLINE_ami, registers it (UEFI, ENA, an encrypted
# gp3 data volume), boots it once through iac/run.sh --ami, which walks it
# over ssh (iac/acceptance.sh), and makes a tagged version public in
# us-west-2. The AMI id goes to stdout and the release dir's ec2.json. EC2_AMI_ARGS adds options: --root
# root.pub once SHA256SUMS.sig is there, --visibility, --dry-run (no AWS),
# and --account and --region for another AWS account than 412381736149 or
# another region; credentials for any other account are refused.
RELEASE_AMI_DIR = $(firstword $(wildcard $(DIST_DIR)/indium-$(VERSION)-published) $(DIST_DIR)/indium-$(VERSION))
EC2_AMI_ARGS ?=

release-ami:
	$(if $(VERSION),,$(error release-ami: VERSION=<ver> names the release, DIST_DIR/indium-<ver>[-published]/))
	python3 ./tools/ec2_ami.py release $(RELEASE_AMI_DIR) --version '$(VERSION)' \
		--cmdline '$(CMDLINE_ami)' $(EC2_AMI_ARGS)

# The flag file changes only when STEVEN_PACK_ACCOUNT does, so turning it on
# or off restages harland's starter files.
$(STEVEN_PACK_FLAG): FORCE
	@mkdir -p $(@D)
	@echo "$(STEVEN_PACK_ACCOUNT)" | cmp -s - $@ || echo "$(STEVEN_PACK_ACCOUNT)" > $@

# Stage /etc/skel/harland/.steven. With STEVEN_PACK_ACCOUNT=1 the account file is
# a prerequisite (a changed token restages) and a missing one fails, naming
# the path, never the token; otherwise the image has no account and steven
# asks for $$STEVEN_ACCOUNT at run time.
$(STEVEN_HOME_STAMP): $(STEVEN_PACK_FLAG) $(if $(filter 1,$(STEVEN_PACK_ACCOUNT)),$(wildcard $(STEVEN_ACCOUNT_SRC)))
	rm -rf $(STEVEN_HOME)
	mkdir -p $(STEVEN_HOME)
	@if [ "$(STEVEN_PACK_ACCOUNT)" = 1 ]; then \
		test -f "$(STEVEN_ACCOUNT_SRC)" || { \
			echo "error: STEVEN_PACK_ACCOUNT=1 but $(STEVEN_ACCOUNT_SRC) is missing" >&2; exit 1; }; \
		cp "$(STEVEN_ACCOUNT_SRC)" $(STEVEN_HOME)/account.env; \
		chmod 600 $(STEVEN_HOME)/account.env; \
	fi
	touch $@

# Stage /share/steven: steven's system prompt, its skills and one skill
# per page of the Ritz rule book.
$(STEVEN_SHARE_STAMP): $(STEVEN_STAGE_SHARE) $(shell find $(STEVEN_SHARE_SRC) -type f) $(wildcard $(RITZ_SKILL)/*.md) $(REPO_ROOT)/.claude/rules/ritz.md $(REPO_ROOT)/.claude/rules/ritz-tests.md
	python3 $(STEVEN_STAGE_SHARE) --out $(STEVEN_SHARE)
	touch $@

image: $(SYSTEM_POOL)

# After the stage, which builds with the same compiler and object cache.
goliath2: initramfs-bin
	../../rz build goliath --compiler $(COMPILER)

# The root pool: INDIUM_TAR's tree, packed again only when the tree or
# goliath2 changed. root_pool.py decides that from their hashes, so the
# recipe always runs, and a mode that finds the pool current replaces nothing.
$(SYSTEM_POOL): $(INDIUM_TAR) goliath2 FORCE
	@$(PHASE) "=== The root pool: $@ ==="
	$(ROOT_POOL) pack --goliath2 $(GOLIATH2) $(INDIUM_TAR) $@

# The initramfs beside the pool. root_pool.py refuses one of 32 MiB or more.
$(BOOT_TAR): initramfs-bin FORCE
	@mkdir -p $(@D)
	$(ROOT_POOL) rescue --shell $(INITRAMFS_BIN)/rzsh.elf $@

# The pinned minirootfs, checked against its sha256. Remade when the pin
# moves; `make alpine-rootfs` names it. Two boots' makes can remake it at
# once in one tree, so the copy is named for its shell's pid and renamed in
# the same recipe line: neither renames the other's, nor finds it gone.
alpine-rootfs: $(ALPINE_MINIROOTFS)

$(ALPINE_MINIROOTFS): $(ALPINE_TREE)
	@mkdir -p $(@D)
	python3 $(ALPINE_TREE) minirootfs $@.$$$$.new >/dev/null && mv -f $@.$$$$.new $@ || { rm -f $@.$$$$.new; exit 1; }

# known.tsv from known-failures/ and the recorded Linux run. The directory
# is a prerequisite so that a ticket's file going remakes it.
$(LTPBENCH_KNOWN): $(LTPBENCH_TOOL) $(HARLAND_DIR)/tools/lx_gate.py $(REPO_ROOT)/projects/ritz/tools/known_failures.py \
		$(REPO_ROOT)/known-failures $(wildcard $(REPO_ROOT)/known-failures/*.toml) $(LTPBENCH_LINUX)
	@mkdir -p $(@D)
	python3 $(LTPBENCH_TOOL) known $@

# /share/linux, the minirootfs fetched and checked, as mkinitramfs arguments.
print-alpine-file: $(ALPINE_MINIROOTFS) $(LTPBENCH_KNOWN)
	@echo $(LINUX_IMAGE_FILES)

# A mode's boot volume (SHELL_BOOT, PRISM_BOOT, UNLOCK_BOOT): a directory
# holding links to the loader, the kernel and the boot initramfs, and the
# mode's command line, CMDLINE_<mode> naming the root pool, packed as $@.img
# for QEMU, with the pool beside it as $@.goliath. The rename leaves a
# running guest the disk it booted. Explicit targets, not a
# pattern under BOOT_VOLUMES, so a volume passed in at another path still builds.
$(SHELL_BOOT): MODE = shell
$(PRISM_BOOT): MODE = prism
$(UNLOCK_BOOT): MODE = unlock
# $(1): the root pool, $(2): the boot initramfs.
define BOOT_VOLUME
	@mkdir -p $@/EFI/BOOT $@/harland
	ln -sfr $(BOOTLOADER) $@/EFI/BOOT/BOOTX64.EFI
	ln -sfr $(KERNEL_ELF) $@/harland/kernel.elf
	ln -sfr $(2) $@/harland/initramfs.tar
	ln -sfr $(1) $@.goliath
	$(ROOT_POOL) cmdline $@.goliath '$(CMDLINE_$(MODE))' > $@/harland/cmdline
	printf '@echo -off\nFS0:\\EFI\\BOOT\\BOOTX64.EFI\n' > $@/startup.nsh
	$(if $(filter prism,$(MODE)),ln -sfr $(BOOT_SPLASH_DIR)/splash-*.xrgb $@/harland/)
	python3 $(HARLAND_DIR)/inventory/esp_image.py build $@.img.new --no-readme --label HARLAND --dir $@
	mv -f $@.img.new $@.img
	@echo "boot volume $@.img: $$(cat $@/harland/cmdline)"
endef

$(SHELL_BOOT) $(PRISM_BOOT) $(UNLOCK_BOOT): kernel $(SYSTEM_POOL) $(BOOT_TAR) FORCE
	$(call BOOT_VOLUME,$(SYSTEM_POOL),$(BOOT_TAR))

# Only prism's volume has the splash (linked above): the shell boots to the
# console as it always has, over the loader's gradient.
$(PRISM_BOOT): $(BOOT_SPLASH_STAMP)

FORCE:

shell-image: $(SHELL_BOOT) $(SHELL_STORAGE)

prism-image: $(PRISM_BOOT)

unlock-image: $(UNLOCK_BOOT)

# ============================================================================
# The builder image (docs/DISTRIBUTION.md section 5.5)
# ============================================================================

# The thin image: the base tier's programs (`[indium] tier = "base"`), the
# link inputs a guest build reads, the monorepo at /src/rz and a login. Only
# what it holds is compiled: the base packages' base bins, the kernel and the
# loader, and goliath2, all side by side in one pool. It shares no file with
# the full image but the kernel, so `make builder-image` never builds
# initramfs-bin. CMDLINE_builder boots the console login; '-- mode=shell'
# and '-- mode=prism-v2' boot the same image.
BUILDER_BIN = $(BUILD_DIR)/builder-bin
BUILDER_TEST = $(BUILD_DIR)/builder-test
BUILDER_TAR = $(BUILD_DIR)/builder-initramfs.tar
BUILDER_POOL = $(BUILD_DIR)/builder.goliath
BUILDER_BOOT_TAR = $(BUILD_DIR)/builder-boot-initramfs.tar
BUILDER_BOOT = $(BOOT_VOLUMES)/builder
BUILDER_STORAGE ?= $(BUILD_DIR)/builder-storage.qcow2
BUILDER_STORAGE_SIZE ?= 2G
BUILDER_RAM ?= 2G
CMDLINE_builder ?= -- mode=login
# authd's account store with the default account, password SSH_USER_PASSWORD,
# made once by its hosted adduser and kept.
BUILDER_AUTH = $(BUILD_DIR)/builder-authd
BUILDER_ADDUSER = $(REPO_ROOT)/projects/authd/build/debug/adduser
BUILDER_FILES = \
	--file $(RUNTIME_SHIM):/lib/ritz_start.o \
	--file $(LINKER_PIE):/lib/linker_pie.ld \
	--file $(SPLASH_XRGB):/share/indium/indium.xrgb \
	--file $(INDIUM_ASSETS)/indium-wallpaper.png:/share/indium/indium-wallpaper.png \
	--layer $(SRC_LAYER_TAR)
# BUILDER_TAR without the account store: a published image holds no account,
# so each machine makes its own at first boot (docs/FIRST_BOOT.md).
BUILDER_RELEASE_TAR = $(BUILD_DIR)/builder-release-initramfs.tar
BUILDER_INPUTS = builder-bin $(SPLASH_XRGB) $(INDIUM_ASSETS)/indium-wallpaper.png $(INDIUM_VERSION_FILE) $(wildcard services/*.toml)

.PHONY: builder-bin builder-kernel builder-image builder print-builder-qemu native-build

builder-bin: compiler
	COMPILER=$(COMPILER) python3 ./tools/indium_build.py stage --tier base \
		--with harland --with goliath:goliath2 $(BUILDER_BIN) $(BUILDER_TEST)

# The pool built the kernel: harland's make only copies and checks it.
builder-kernel: builder-bin $(INDIUM_VERSION_FILE)
	$(MAKE) -C $(HARLAND_DIR) kernel COMPILER=$(COMPILER)
	python3 ./tools/indium_version.py stamp-kernel $(HARLAND_KERNEL) $(KERNEL_ELF)

$(BUILDER_AUTH)/accounts: | builder-bin
	COMPILER=$(COMPILER) python3 ./tools/indium_build.py host authd adduser
	mkdir -p $(@D)
	printf '%s\n' "$(SSH_USER_PASSWORD)" | "$(BUILDER_ADDUSER)" --store $(@D) $(SSH_USER) >/dev/null

# $(1): mkinitramfs.py's arguments beyond /bin and BUILDER_FILES.
define PACK_BUILDER
	@test -f $(RUNTIME_SHIM) || { echo "error: $(RUNTIME_SHIM) was not built by the stager" >&2; exit 1; }
	@$(PHASE) "=== Staging the monorepo for /src/rz ==="
	python3 tools/src_layer.py stage --root $(REPO_ROOT) --out $(SRC_LAYER_DIR)
	@$(PHASE) "=== Packing the builder image: $@ ==="
	python3 $(HARLAND_DIR)/tools/mkinitramfs.py --bin-dir $(BUILDER_BIN) $(1) $(BUILDER_FILES) --output $@.new
	python3 ./tools/indium_build.py contents $@.new $(1) $(BUILDER_FILES)
	python3 ./tools/indium_build.py size $@.new
	@if cmp -s $@.new $@; then rm -f $@.new; echo "builder image unchanged: $@"; else mv -f $@.new $@; fi
endef

$(BUILDER_TAR): $(BUILDER_INPUTS) $(BUILDER_AUTH)/accounts
	$(call PACK_BUILDER,--dir $(BUILDER_AUTH):/etc/authd)

$(BUILDER_RELEASE_TAR): $(BUILDER_INPUTS)
	$(call PACK_BUILDER,)

$(BUILDER_POOL): $(BUILDER_TAR) FORCE
	@$(PHASE) "=== The builder's root pool: $@ ==="
	$(ROOT_POOL) pack --goliath2 $(GOLIATH2) $(BUILDER_TAR) $@

$(BUILDER_BOOT_TAR): builder-bin FORCE
	@mkdir -p $(@D)
	$(ROOT_POOL) rescue --shell $(BUILDER_BIN)/rzsh.elf $@

$(BUILDER_BOOT): MODE = builder
$(BUILDER_BOOT): builder-kernel $(BUILDER_POOL) $(BUILDER_BOOT_TAR) FORCE
	$(call BOOT_VOLUME,$(BUILDER_POOL),$(BUILDER_BOOT_TAR))

$(BUILDER_STORAGE): STORAGE_SIZE = $(BUILDER_STORAGE_SIZE)
$(BUILDER_STORAGE):
	@mkdir -p "$(@D)"
	qemu-img create -f qcow2 "$@" $(STORAGE_SIZE)

builder-image: $(BUILDER_BOOT) $(BUILDER_STORAGE)

# builder_machine VOLUME,STORAGE,FORMAT,CPUS,RAM
builder_machine = $(QEMU) $(QEMU_ACCEL) -smp $(4) -m $(5) $(QEMU_MACHINE) $(QEMU_IOMMU) \
	-drive if=pflash,format=raw,readonly=on,file=$(OVMF_CODE) \
	$(call volume_disks,$(1)) \
	-drive file=$(2),format=$(3),if=none,id=storage \
	-device virtio-blk-pci,drive=storage \
	-device $(NET_DEV) \
	-netdev $(NETDEV)
BUILDER_QEMU = $(call builder_machine,$(BUILDER_BOOT),$(BUILDER_STORAGE),qcow2,4,$(BUILDER_RAM))
NATIVE_QEMU = $(call builder_machine,$(NATIVE_BOOT),$(NATIVE_STORAGE),raw,$(NATIVE_SMP),$(NATIVE_RAM))

# Boot it to the console login on this terminal (Ctrl-A x quits QEMU).
builder: builder-image $(LIBSLIRP_SO)
	@if [ -z "$(OVMF_CODE)" ]; then echo "ERROR: OVMF not found. Install ovmf package."; exit 1; fi
	$(BUILDER_QEMU) $(SERIAL_MON) -display none -no-reboot

# The builder's machine, one word per line: tools/test_builder_boot.sh boots
# it, BUILDER_STORAGE being its own copy of the disk.
print-builder-qemu:
	@for a in $(BUILDER_QEMU); do echo "$$a"; done

# Build the rest of Indium on the builder image (docs/DISTRIBUTION.md section
# 5.6): the guest's rz builds every package outside the base tier, and
# NATIVE_OUT gets the whole image's programs, base and guest-built, for the
# boot tests (OS_PROFILE=native SKIP_BUILD=1). NATIVE_STORAGE keeps the
# guest's object cache between runs; NATIVE_ARGS=--fresh drops it.
NATIVE_BOOT = $(BOOT_VOLUMES)/native
NATIVE_STORAGE ?= $(BUILD_DIR)/native-storage.img
NATIVE_OUT ?= $(REPO_ROOT)/out/ritz1/native
NATIVE_SMP ?= $(shell n=$$(nproc); echo $$((n > 32 ? 32 : n)))
NATIVE_RAM ?= 16G
NATIVE_ARGS ?=
native-build: builder-image
	python3 ./tools/native_build.py run --storage $(NATIVE_STORAGE) --volume $(NATIVE_BOOT) \
		--bin-dir $(BUILDER_BIN) --boot-tar $(BUILDER_BOOT_TAR) --pool $(BUILDER_POOL) \
		--kernel $(KERNEL_ELF) --loader-dir $(dir $(BOOTLOADER)) --goliath2 $(GOLIATH2) \
		--out $(NATIVE_OUT) $(NATIVE_ARGS) -- $(NATIVE_QEMU)

# `make fde`: the encrypted data volume, with the passphrase supplied out of
# band. FDE_PASSPHRASE_FILE must name a file outside git; tools/fde_image.py
# refuses a tracked one and never puts the secret on the command line. The
# default developer image above is untouched, so existing boot tests still
# boot the plain Goliath disk.
fde: $(FDE_STORAGE)

$(FDE_STORAGE): tools/fde_image.py
	@test -n "$(FDE_PASSPHRASE_FILE)" || { \
		echo "error: set FDE_PASSPHRASE_FILE to a passphrase file outside the repository:" >&2; \
		echo "  make fde FDE_PASSPHRASE_FILE=/path/outside/the/repo" >&2; \
		exit 1; }
	@$(PHASE) "=== Building the encrypted data volume ==="
	$(FDE_BUILD) --output $@ --passphrase-file "$(FDE_PASSPHRASE_FILE)"

# `make fde-test`: the deterministic known-key volume a boot gate unlocks.
# The key is generated once into build/ (git-ignored) and reused, so it is
# known to the test and appears in no committed file. CI can point
# FDE_TEST_PASSPHRASE at a secret instead. Only the passphrase source and
# the fixed FDE_TEST_COST differ from `make fde` above.
fde-test: $(FDE_TEST_STORAGE)

$(FDE_TEST_PASSPHRASE):
	@mkdir -p $(@D)
	python3 tools/fde_image.py test-key --output $@

$(FDE_TEST_STORAGE): tools/fde_image.py $(FDE_TEST_PASSPHRASE)
	@$(PHASE) "=== Building the known-key test data volume ==="
	$(FDE_BUILD) --output $@ --passphrase-file "$(FDE_TEST_PASSPHRASE)" $(FDE_TEST_COST)

# The shell target's QEMU argv, without its serial port or display:
# `shell` puts COM1 on the terminal, and `make print-shell-qemu`
# hands the same machine to tools/shell_session.py --net, which plugs in a
# socket serial and a UDP hostfwd. One command line, so a hand-run shell and
# the scripted ping check boot the same machine. Words hold no spaces, so the
# argv survives the shell's word splitting (print-shell-qemu prints one word
# per line for a mapfile).
# The boot volume's disks: the ESP, then the root pool. The kernel finds the
# pool by its id, wherever it is, and takes the second of the disks that are
# not it for storage, so the boot disk goes before the storage disk.
# $(1): the boot volume.
volume_disks = -drive file=$(1).img,format=raw,if=none,id=boot,readonly=on \
	-device virtio-blk-pci,drive=boot,bootindex=1 \
	-drive file=$(1).goliath,format=raw,if=none,id=root,readonly=on \
	-device virtio-blk-pci,drive=root
SHELL_QEMU = $(QEMU) $(QEMU_ACCEL) -smp 4 -m $(SHELL_RAM) $(QEMU_MACHINE) $(QEMU_IOMMU) \
	-drive if=pflash,format=raw,readonly=on,file=$(OVMF_CODE) \
	$(call volume_disks,$(SHELL_BOOT)) \
	-drive file=$(SHELL_STORAGE),format=qcow2,if=none,id=storage \
	-device virtio-blk-pci,drive=storage \
	-device $(NET_DEV) \
	-netdev $(NETDEV) \
	$(HDA_DEVICES)

shell: QEMU_DISPLAY = -display none
shell: shell-image $(LIBSLIRP_SO)
	@if [ -z "$(OVMF_CODE)" ]; then echo "ERROR: OVMF not found. Install ovmf package."; exit 1; fi
	@$(PHASE) "=== Booting to rzsh on this terminal (Ctrl-A x quits QEMU) ==="
	$(RDB_FIFOS)
	$(SHELL_QEMU) $(call audiodev,$(AUDIO_BACKEND)) $(SERIAL_MON)$(RDB_SERIAL) $(QEMU_DISPLAY) -no-reboot

# After the bootstrap, the image builds with the native toolchain alone:
# prism-image under strace, with an empty object cache, runs no clang, no
# ritz0 and no hosted link (tools/native_build_check.py). Run it in a clean
# checkout: a package whose binary is current compiles nothing to check.
native-check:
	python3 tools/native_build_check.py run $(REPO_ROOT)

# Boot the same image under a scripted session and check, from its serial
# log, that /bin holds the tools and /lib the link inputs, `rz` runs, the
# guest compiles and runs the hello fixture under /src/rz with its own ritz1
# -> rllvm -> rld, and `rz new`, `rz build` and `rz run`
# scaffold, build and run a package.
devbox-smoke: shell-image
	SKIP_BUILD=1 SHELL_BOOT=$(abspath $(SHELL_BOOT)) \
		SHELL_STORAGE=$(abspath $(SHELL_STORAGE)) \
		INDIUM_TAR=$(abspath $(INDIUM_TAR)) bash ./tools/devbox_smoke.sh

# Boot the same image and debug /test/hello on it from the host with rdb over
# COM2 (tools/rdb_smoke.sh, ../rdb/DESIGN.md).
rdb-smoke: shell-image
	cd $(abspath ../..) && ./rz build rdb
	SKIP_BUILD=1 SHELL_BOOT=$(abspath $(SHELL_BOOT)) \
		SHELL_STORAGE=$(abspath $(SHELL_STORAGE)) bash ./tools/rdb_smoke.sh

# `make prism`: boot straight into Prism on a real QEMU display (gtk/sdl by
# default; QEMU_DISPLAY overrides it), at a 1600x900 mode (GOP_WIDTH /
# GOP_HEIGHT) on a virtio-gpu (GPU), with NO serial console.
# The session paints a splash, then a login, then a terminal. The translating
# machine keeps netd running; with no COM1 the kernel takes its
# framebuffer-console path until the session maps the frame, so there are no
# byte-at-a-time serial port writes on the graphics path. PRISM_LOG=1 keeps
# build/prism-serial.log for debugging, still not on this terminal. Close the
# window to quit: without mon:stdio there is no Ctrl-A x. QEMU runs under KVM
# where it starts under it, else TCG on QEMU_TCG_CPU (tools/prism_qemu.sh, by
# harland's tools/accel.sh; ACCEL=kvm|tcg overrides the probe).
# The disks are SHELL_QEMU's, with PRISM_STORAGE as the storage disk that
# keeps prism's /home and /var.
PRISM_QEMU = $(QEMU) -smp 4 -m $(PRISM_RAM) $(QEMU_MACHINE) $(QEMU_IOMMU) \
	$(PRISM_VIDEO) -device $(PRISM_KEYBOARD) -device $(PRISM_TABLET) \
	-object memory-backend-file,id=panda-mb,size=64M,mem-path=$(PANDA_SHM),share=on \
	-device ivshmem-plain,memdev=panda-mb \
	-qmp unix:$(PANDA_QMP),server,nowait \
	$(AGENT_QEMU) \
	-drive if=pflash,format=raw,readonly=on,file=$(OVMF_CODE) \
	$(call volume_disks,$(PRISM_BOOT)) \
	-drive file=$(PRISM_STORAGE),format=qcow2,if=none,id=storage \
	-device virtio-blk-pci,drive=storage \
	-device $(PRISM_NET_DEV) \
	-netdev $(PRISM_NETDEV) \
	$(HDA_DEVICES)

# The bridged NIC's MAC: made only when missing (order-only, so a newer disk
# never remakes it), as the disk itself is.
$(NET_MAC_FILE):
	@mkdir -p "$(@D)"
	bash ./tools/desktop_mac.sh > $@

prism: prism-image $(PRISM_STORAGE) $(LIBSLIRP_SO) | $(PRISM_NET_PREREQ)
	@if [ -z "$(OVMF_CODE)" ]; then echo "ERROR: OVMF not found. Install ovmf package."; exit 1; fi
	$(if $(filter bridge,$(NET)),bash ./tools/net_bridge_check.sh $(BRIDGE))
	@$(PHASE) "=== Booting straight into Prism (close the window to quit) ==="
	truncate -s 64M $(PANDA_SHM)
	rm -f $(PANDA_QMP) $(AGENT_QMP)
	$(if $(filter on,$(AGENT)),@echo "agent: iris-mcp --prism $(AGENT_QMP)$(if $(filter user,$(NET)), --guest \"ssh -o StrictHostKeyChecking=accept-new -p $(AGENT_SSH_PORT) $(SSH_USER)@127.0.0.1\")")
	cc -O2 -o $(PANDA_RENDER) ../panic-panda/tools/vkrender.c -lvulkan
	$(PANDA_RENDER) daemon $(PANDA_SHM) $(PANDA_ASSETS) > $(abspath $(BUILD_DIR)/panda-daemon.log) 2>&1 & pid=$$!; \
	bash ./tools/prism_qemu.sh $(QEMU_TCG_CPU) \
		$(PRISM_QEMU) $(call audiodev,$(AUDIO_BACKEND)) -serial $(PRISM_SERIAL) $(PRISM_DISPLAY) -no-reboot ; \
	ec=$$?; kill $$pid 2>/dev/null; wait $$pid 2>/dev/null; exit $$ec

# Wipe prism's persistent /home on purpose: the only other way is deleting
# PRISM_STORAGE (or `make clean`, which wipes all of build/). A rebuild of
# the image never does (the pattern rule above only creates it when missing).
prism-reset-home:
	rm -f $(PRISM_STORAGE)

# `make indium-desktop`: `make prism`'s session on a machine to work on, the
# Venus GPU (GPU=venus: 1920x1080 on a GL window, which needs a host GPU),
# DESKTOP_RAM of RAM and DESKTOP_STORAGE as its persistent /home and /var.
# Sound, keyboard, tablet and network are prism's. Size it with DESKTOP_RAM
# and DESKTOP_STORAGE_SIZE, not PRISM_RAM and STORAGE_SIZE, which it sets.
DESKTOP_VARS = GPU=venus PRISM_RAM=$(DESKTOP_RAM) PRISM_STORAGE=$(DESKTOP_STORAGE) \
	STORAGE_SIZE=$(DESKTOP_STORAGE_SIZE)

# Window clients need the split session's display broker.
indium-desktop:
	$(MAKE) prism $(DESKTOP_VARS) PRISM_SESSION=split

# Wipe the desktop's /home and /var, as prism-reset-home does prism's.
indium-desktop-reset-home:
	rm -f $(DESKTOP_STORAGE)

# The FDE machine: SHELL_QEMU's, with the encrypted volume as the storage
# disk, attached raw (docs/FDE_IMAGE.md, "Why a raw image"), and what the
# unlock client needs: the std VGA, whose GOP mode the loader sets and the
# prompt draws on, and the virtio keyboard it reads. The QMP socket lets a
# test type the passphrase (send-key) and read the prompt back (screendump);
# the passphrase is never a word of this line. Like SHELL_QEMU it carries no
# serial port or display: `fde-shell` adds them, and a script reading
# `print-fde-qemu` adds its own.
FDE_QEMU = $(QEMU) $(QEMU_ACCEL) -smp 4 -m 2G $(QEMU_MACHINE) $(QEMU_IOMMU) \
	$(PRISM_VIDEO_vga) -device $(PRISM_KEYBOARD) \
	-qmp unix:$(FDE_QMP),server=on,wait=off \
	-drive if=pflash,format=raw,readonly=on,file=$(OVMF_CODE) \
	$(call volume_disks,$(FDE_BOOT)) \
	-drive file=$(FDE_VOLUME),format=raw,if=none,id=storage \
	-device virtio-blk-pci,drive=storage \
	-device $(NET_DEV) \
	-netdev $(NETDEV) \
	$(HDA_DEVICES)

# The machine dist/indium-run boots a release disk on (docs/INSTALL.md),
# from this file's shared words: tools/test_indium_run.py in projects/ritz
# pins `indium-run --dry-run` to `make print-release-qemu`, word for word.
# RELEASE_DISK is the release disk, booted under a snapshot unless
# RELEASE_SNAPSHOT=0 (indium-run's edited copy of it); RELEASE_DATA the data
# disk. RELEASE_SERIAL=1 puts the console on the terminal instead of a
# window. RELEASE_SSH_PORT forwards 127.0.0.1:<port> to the guest's sshd.
RELEASE_DISK ?=
RELEASE_DATA ?=
RELEASE_RAM ?= 4G
RELEASE_CPUS ?= 4
RELEASE_SERIAL ?= 0
RELEASE_SNAPSHOT ?= 1
RELEASE_SSH_PORT ?=
# A serial console has no screen for the unlock prompt, so its boot keeps
# a plain data disk: no `first-boot`, and `setup=account` makes the first
# account on it (docs/FIRST_BOOT.md).
CMDLINE_release_serial ?= -- mode=login sshd=on setup=account
RELEASE_LINE = $(if $(filter 1,$(RELEASE_SERIAL)),$(CMDLINE_release_serial),$(CMDLINE_release)$(if $(RELEASE_SSH_PORT), sshd=on))
RELEASE_NETDEV = user,id=net0$(if $(RELEASE_SSH_PORT),$(comma)hostfwd=tcp:127.0.0.1:$(RELEASE_SSH_PORT)-:22)
comma := ,
RELEASE_QEMU = $(QEMU) $(QEMU_ACCEL) -smp $(RELEASE_CPUS) -m $(RELEASE_RAM) $(QEMU_MACHINE) $(QEMU_IOMMU) \
	-drive if=pflash,format=raw,readonly=on,file=$(OVMF_CODE) \
	-drive file=$(RELEASE_DISK),format=raw,if=none,id=boot$(if $(filter 1,$(RELEASE_SNAPSHOT)),$(comma)snapshot=on) \
	-device virtio-blk-pci,drive=boot,bootindex=1 \
	-drive file=$(RELEASE_DATA),format=qcow2,if=none,id=storage \
	-device virtio-blk-pci,drive=storage \
	-device $(NET_DEV) \
	-netdev $(RELEASE_NETDEV) \
	$(HDA_DEVICES) $(call audiodev,$(AUDIO_BACKEND)) \
	$(if $(filter 1,$(RELEASE_SERIAL)),-display none $(SERIAL_MON),$(PRISM_VIDEO_virtio) -device $(PRISM_KEYBOARD) -device $(PRISM_TABLET) -serial none)

# `make fde-shell FDE_VOLUME=build/fde/storage-test.raw`: boot the encrypted
# volume, COM1 on this terminal and a window to type the passphrase in
# (QEMU_DISPLAY overrides it). FDE_VOLUME's own recipe builds a missing
# `make fde` or `make fde-test` volume first. Ctrl-A x quits QEMU.
fde-shell: $(FDE_BOOT) $(FDE_VOLUME) $(LIBSLIRP_SO)
	@if [ -z "$(OVMF_CODE)" ]; then echo "ERROR: OVMF not found. Install ovmf package."; exit 1; fi
	@$(PHASE) "=== Booting the encrypted volume $(FDE_VOLUME) (Ctrl-A x quits QEMU) ==="
	rm -f $(FDE_QMP)
	$(FDE_QEMU) $(call audiodev,$(AUDIO_BACKEND)) $(SERIAL_MON) $(QEMU_DISPLAY) -no-reboot

# Boot the encrypted volume headless with its passphrase typed at the prompt,
# with three wrong ones, and a plain disk; then a pool sealed under a machine
# key, with its passphrase, three wrong ones and its recovery code
# (tools/test_fde_boot.sh). The script builds the OS image and the formatters;
# SKIP_BUILD=1 takes them as they are.
fde-boot-test:
	bash ./tools/test_fde_boot.sh

# Boot a pool whose TPM is turned on, with QEMU's swtpm as the TPM: enrolled
# with the passphrase, then to the greeter with nobody typing, then with a
# changed kernel, a changed system and another TPM, each of which asks
# (tools/test_tpm_boot.sh). A SKIP that says so without swtpm.
tpm-boot-test:
	bash ./tools/test_tpm_boot.sh

# First-boot setup from an answer file, by a person and on EC2, each on a
# blank disk and booted again (tools/test_setup_boot.sh).
setup-boot-test:
	bash ./tools/test_setup_boot.sh

# The FDE machine's argv, one word per line, silent, for a script's
# `mapfile -t qemu < <(make -s -C projects/indium print-fde-qemu ...)`.
print-fde-qemu:
	@for a in $(FDE_QEMU) $(call audiodev,none); do echo "$$a"; done

# `mapfile -t qemu < <(make -s -C projects/indium print-shell-qemu ...)`
# gives shell_session.py the shell machine's argv; NETDEV adds QEMU's UDP
# hostfwd, whose @PORT@ shell_session.py --net auto fills in.
print-shell-qemu:
	@for a in $(SHELL_QEMU) $(call audiodev,none); do echo "$$a"; done

print-net-dev:
	@echo $(NET_DEV)

# The release machine's argv, one word per line (indium-run --dry-run's).
print-release-qemu:
	@for a in $(RELEASE_QEMU); do echo "$$a"; done

# The boot line indium-run gives the release disk.
print-release-cmdline:
	@echo '$(RELEASE_LINE)'

# The command line `make prism` boots: tools/test_prism_boot.sh boots the
# desktop and its chords on this line, so the gate proves the mode a person
# gets.
print-prism-cmdline:
	@echo '$(CMDLINE_prism)'

# The display device line `make prism` boots with, for GPU and the GOP mode
# given: test_prism_boot.sh boots its machines on it.
print-prism-video:
	@echo '$(PRISM_VIDEO)'

print-unlock-cmdline:
	@echo '$(CMDLINE_unlock)'

# The EC2 disk's.
print-ec2-cmdline:
	@echo '$(CMDLINE_ec2)'

print-shell-cmdline:
	@echo '$(CMDLINE_shell)'

# Run with GDB server for debugging (BIOS mode). No IOMMU here either: ring-3
# networking needs run-uefi or shell.
debug: iso $(INITRAMFS) $(STORAGE) $(LIBSLIRP_SO)
	@echo "NOTE: legacy BIOS boot has no IOMMU: ring-3 networking (ping) needs run-uefi or shell" >&2
	$(QEMU) $(QEMU_DEBUG_ACCEL) \
		-cdrom $(ISO_FILE) \
		-device virtio-blk-pci,drive=initramfs \
		-drive file=$(INITRAMFS),format=qcow2,if=none,id=initramfs \
		-device virtio-blk-pci,drive=storage \
		-drive file=$(STORAGE),format=qcow2,if=none,id=storage \
		-device virtio-net-pci,netdev=net0 \
		-netdev $(NETDEV) \
		-m $(ISO_RAM) \
		-smp 4 \
		$(SERIAL_MON) \
		-no-reboot \
		-d int,cpu_reset \
		-S -s

# Debug with UEFI on the translating machine (ring-3 networking works)
debug-uefi: $(UEFI_DISK) $(INITRAMFS) $(STORAGE) $(LIBSLIRP_SO)
	@if [ -z "$(OVMF_CODE)" ]; then echo "ERROR: OVMF not found. Install ovmf package."; exit 1; fi
	$(QEMU) $(QEMU_DEBUG_ACCEL) $(QEMU_MACHINE) $(QEMU_IOMMU) \
		-drive if=pflash,format=raw,readonly=on,file=$(OVMF_CODE) \
		-drive format=raw,file=$(UEFI_DISK) \
		-device virtio-blk-pci,drive=initramfs \
		-drive file=$(INITRAMFS),format=qcow2,if=none,id=initramfs \
		-device virtio-blk-pci,drive=storage \
		-drive file=$(STORAGE),format=qcow2,if=none,id=storage \
		-device $(NET_DEV) \
		-netdev $(NETDEV) \
		-m $(SHELL_RAM) \
		-smp 4 \
		$(SERIAL_MON) \
		-no-reboot \
		-d int,cpu_reset \
		-S -s

# ============================================================================
# Test targets
# ============================================================================

# Test kernel boot (delegates to harland's test)
test: kernel
	$(MAKE) -C $(HARLAND_DIR) test-boot

# Test UEFI boot (delegates to harland's test)
test-uefi: kernel
	$(MAKE) -C $(HARLAND_DIR) test-uefi-boot

# Test UEFI boot with GUI display (shows framebuffer)
test-uefi-gui: kernel
	$(MAKE) -C $(HARLAND_DIR) test-uefi-gui

# ============================================================================
# Clean
# ============================================================================

clean:
	rm -rf $(BUILD_DIR)
	../../rz clean indium

# ============================================================================
# Help
# ============================================================================

help:
	@echo "Indium Distribution Build System"
	@echo ""
	@echo "Build Targets:"
	@echo "  all         - Build ISO (default)"
	@echo "  kernel      - Build Harland kernel"
	@echo "  userspace   - Build indium's own userspace programs"
	@echo "  initramfs-bin - Build and stage every Harland [[bin]] (tools/indium_build.py)"
	@echo "  iso         - Create bootable ISO with GRUB"
	@echo "  image       - Build the one Indium image every mode boots, as its root pool (build/system.goliath)"
	@echo "  alpine-rootfs - Fetch and check the pinned Alpine minirootfs every image carries for \`linux\`"
	@echo "  shell-image - Build the image, the shell's boot volume (-- mode=shell) and its Goliath disk"
	@echo "  prism-image - Build the image and Prism's boot volume (-- mode=prism)"
	@echo "  unlock-image - Build the image and the FDE boot order's volume (-- mode=unlock)"
	@echo "  builder-image - Build the thin builder image: the base tier's programs, the toolchain and /src/rz, booting to the login (-- mode=login)"
	@echo "  builder     - Boot the builder image to the console login on this terminal"
	@echo "  native-build - Build every other package on the builder image, and collect the programs in out/ritz1/native (needs KVM)"
	@echo "  fde         - Build the encrypted data volume (FDE_PASSPHRASE_FILE=... outside git)"
	@echo "  fde-test    - Build the deterministic known-key test data volume (key under build/)"
	@echo "  ec2-disk    - Create EC2-compatible UEFI disk (GPT + ESP), rootless"
	@echo "  release     - Release build into dist/indium-<ver>/ (tagged, clean tree; RELEASE_DEV=1)"
	@echo "  builder-release - The builder image's release into dist/builder/indium-<ver>/ (an indium-v<ver>-builder.<n> tag, clean tree; RELEASE_DEV=1)"
	@echo "  ec2-boot    - Boot it once on a t3.micro, save the serial log (iac/run.sh)"
	@echo "  release-ami - The release's AMI from its disk: VERSION=<ver> (by hand, never CI)"
	@echo ""
	@echo "Run Targets:"
	@echo "  run         - Boot in QEMU (UEFI, translating IOMMU; ring-3 networking)"
	@echo "  run-iso     - Boot in QEMU (BIOS/GRUB; no IOMMU, so no ring-3 networking)"
	@echo "  run-uefi    - Boot in QEMU (UEFI, translating IOMMU); headless: QEMU_DISPLAY=\"-display none\""
	@echo "  shell       - Boot to an rzsh prompt on this terminal (UEFI + IOMMU; Ctrl-A x quits); try ping 10.0.2.2; jamz plays on the host (AUDIO=pipewire|pa|alsa|none overrides the pick)"
	@echo "  fde-shell   - Boot the encrypted volume (FDE_VOLUME, default build/fde/storage.raw) to the unlock prompt: serial on this terminal, a window to type the passphrase; QMP socket FDE_QMP"
	@echo "  fde-boot-test - Boot the known-key encrypted volume headless with the right passphrase and with three wrong ones, then a plain disk and a sealed pool"
	@echo "  tpm-boot-test - Boot a sealed pool to the greeter with nobody typing, its key in an emulated TPM (needs swtpm), then with a changed kernel"
	@echo "  setup-boot-test - Boot a blank disk through first-boot setup: an answer file, a person, EC2 metadata"
	@echo "  native-check - Build prism-image under strace: no clang, no ritz0, no hosted link after the bootstrap (a clean checkout)"
	@echo "  devbox-smoke - Boot the same image headless and check /bin, rz, a guest hello build and rz new/build/run"
	@echo "  rdb-smoke    - Boot the same image and debug /test/hello from the host with rdb"
	@echo "  prism       - Boot straight into Indium on a display: splash, compositor login, then a terminal; 1600x900 (GOP_WIDTH/GOP_HEIGHT) on a virtio-gpu, so resizing the window resizes the guest; no serial console (close the window to quit); PRISM_LOG=1 keeps build/prism-serial.log; /home persists in PRISM_STORAGE across runs and image rebuilds; sound as for shell (AUDIO); GPU=vga boots the std VGA's GOP framebuffer instead; GPU=venus gives the guest the Venus virtio-gpu vulkan-samples needs, on a GL window; AGENT=on opens a QMP socket and ssh for iris-mcp --prism, and prints its command"
	@echo "  prism-reset-home - Wipe prism's persistent /home (deletes PRISM_STORAGE); a rebuild never does"
	@echo "  indium-desktop - prism on the Venus GPU with DESKTOP_RAM (4G) and one sparse DESKTOP_STORAGE_SIZE (20G) disk for /home and /var (DESKTOP_STORAGE)"
	@echo "  indium-desktop-reset-home - Wipe the desktop's /home and /var (deletes DESKTOP_STORAGE)"
	@echo "  Sizes: PRISM_RAM, SHELL_RAM, ISO_RAM, STORAGE_SIZE (a new disk's size; README.md \"Sizes\" grows one), SHELL_STORAGE_SIZE (make shell's, 2G)"
	@echo "  debug       - Boot with GDB server on :1234 (BIOS; no ring-3 networking)"
	@echo "  debug-uefi  - Boot with GDB server on :1234 (UEFI, translating IOMMU)"
	@echo ""
	@echo "Ring-3 networking (ping) needs the translating machine (AGAST #5086):"
	@echo "  make -C projects/indium shell, then ping 10.0.2.2"
	@echo "  (run-iso/debug boot legacy BIOS, which has no IOMMU and says so)."
	@echo ""
	@echo "Test Targets:"
	@echo "  test        - Run kernel boot test (BIOS)"
	@echo "  test-uefi   - Run kernel boot test (UEFI, headless)"
	@echo "  test-uefi-gui - Test UEFI with display (see framebuffer)"
	@echo ""
	@echo "Compiler: $(COMPILER), for every build above (ritz1 when"
	@echo "  ../ritz/ritz1/build/ritz1 is built, else ritz0); override with"
	@echo "  COMPILER=ritz0 or COMPILER=ritz1_bootstrap, e.g. make shell-image COMPILER=ritz0"
	@echo ""
	@echo "Other:"
	@echo "  clean       - Remove build artifacts"
	@echo "  help        - Show this help"
