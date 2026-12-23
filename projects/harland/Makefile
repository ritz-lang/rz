# Harland Microkernel Makefile
# Builds the kernel and provides minimal testing
#
# For full distribution builds (userspace, ISO, disk images),
# use the indium project instead.

# ============================================================================
# Configuration
# ============================================================================

# QEMU
QEMU = qemu-system-x86_64 -audio none

# Output files
BUILD_DIR = build
KERNEL = $(BUILD_DIR)/harland.elf
BOOTLOADER = $(BUILD_DIR)/BOOTX64.EFI
ISO = $(BUILD_DIR)/harland.iso

# ============================================================================
# Phony targets
# ============================================================================

.PHONY: all build clean test test-smp test-tier1 test-entropy-absent test-entropy-both test-usb test-usb-kbd test-usb-msi test-usb-poll test-usb-hub test-usb-mouse test-hda test-jamz-play test-jamz-playlist test-crash-export test-crash-usb net-latency kernel iso help inventory-img test-inventory image-selfhost test-selfhost laptop-img test-laptop test-laptop-klog laptop-prism-img test-laptop-prism

all: kernel

# `build` is the conventional entry point every other project exposes, and
# what CI invokes. Harland's equivalent has always been `kernel`; this alias
# means the workspace-wide build loop no longer has to special-case it.
build: kernel

# ============================================================================
# Build targets
# ============================================================================

# Build kernel using rz workspace CLI. COMPILER=ritz0|ritz1_bootstrap|ritz1
# picks the compiler (indium's Makefile passes its own); unset,
# rz's default.
kernel:
	@echo "=== Building Harland Kernel ==="
	../../rz build harland $(if $(COMPILER),--compiler $(COMPILER))
	@# Copy to expected locations for test scripts. No `|| true`: a missing
	@# image is a build failure, not something to discover in a boot timeout.
	@mkdir -p $(BUILD_DIR)
	@cp build/debug/harland.elf $(KERNEL)
	@python3 -I tools/kernel_headroom.py build/debug/harland.elf
	@cp build/debug/BOOTX64.EFI $(BOOTLOADER)

# Build bootable ISO with GRUB (for kernel testing)
# NOTE: For distribution ISO, use indium project
iso: kernel
	@echo "=== Creating Test ISO ==="
	@mkdir -p $(BUILD_DIR)/isodir/boot/grub
	@cp $(KERNEL) $(BUILD_DIR)/isodir/boot/harland.elf
	@echo 'set timeout=0' > $(BUILD_DIR)/isodir/boot/grub/grub.cfg
	@echo 'set default=0' >> $(BUILD_DIR)/isodir/boot/grub/grub.cfg
	@echo 'insmod all_video' >> $(BUILD_DIR)/isodir/boot/grub/grub.cfg
	@echo 'menuentry "Harland" { multiboot2 /boot/harland.elf; boot; }' >> $(BUILD_DIR)/isodir/boot/grub/grub.cfg
	grub-mkrescue -o $(ISO) $(BUILD_DIR)/isodir -- -volid "HARLAND"

# ============================================================================
# Test targets
# ============================================================================

# One boot-test script: tools/test_tier1_boot.sh. It boots under OVMF, fails
# on a KERNEL PANIC or EXCEPTION, and requires init's Tier-1 suite to report
# ALL TESTS PASSED.
test: test-tier1

# Two CPUs in a ring-3 SYSCALL at once, each on its own per-CPU
# stack. The acceptance boot.
test-smp:
	@echo "=== Testing per-CPU syscall stacks (-smp 2) ==="
	QEMU_SMP=2 ./tools/test_tier1_boot.sh native

# Boot the kernel and the indium userspace (native loader and GRUB multiboot2)
# and check init's Tier-1 suite: the spawn -> exit -> parent resume path
test-tier1:
	./tools/test_tier1_boot.sh

# QEMU can hide the hardware RNG. Boot with both instructions
# off; the kernel must report no entropy, GetRandom must refuse, and the
# random boot self-test must pass through the error path, never weak bytes.
test-entropy-absent:
	QEMU_CPU='Haswell-v1,-rdrand,-rdseed' ./tools/test_tier1_boot.sh native

# QEMU's Haswell model exposes RDRAND but hides RDSEED. Enable
# RDSEED so the CPU has both instructions; the kernel must report them mixed,
# proving it reads and combines the two sources, not just one of them.
test-entropy-both:
	QEMU_CPU='Haswell-v1,+rdseed' ENTROPY_EXPECT=both ./tools/test_tier1_boot.sh native

# The xHCI bring-up boot (docs/USB.md "Tests"). Two of QEMU's
# qemu-xhci: two usb-kbd keyboards (high and full speed) on the first, each
# addressed and configured on MSI-X events; one on the second, which the
# fault-usb option fails and which must reset alone and come back.
# init's Tier-1 suite must pass.
test-usb:
	./tools/test_usb_boot.sh

# HD Audio on QEMU: ICH9 plus hda-output, jamz_boot as /init streaming ten
# seconds of the marked tone, and a captured wav that holds every frame of
# it, once and in order (docs/HDA.md).
test-hda:
	./tools/test_hda_boot.sh msi

# jamz plays an MP3 on the same machine: jamz_play_boot as /init plays the
# audio package's 48 kHz fixture through the player loop, and the captured
# wav holds its decode, every frame, each sample within one step.
test-jamz-play:
	./tools/test_jamz_play_boot.sh

# jamz plays a WAV then a FLAC, both 44.1 kHz, and the captured wav holds
# the two resampled to 48 kHz and joined with no gap, sample for sample.
test-jamz-playlist:
	./tools/test_jamz_play_boot.sh playlist

# The panic path exports the crash ring off the machine (docs/CRASH_EXPORT.md):
# a boot with a NIC raises a #UD once the stack is up, and a host fixture
# receives the ring as broadcast UDP and matches its tail against serial.
test-crash-export:
	./tools/test_crash_export_boot.sh

# A panic after the frame-seat handoff writes the ring to the boot stick's
# \harland\crash.log, read back from the image (docs/CRASH_EXPORT.md).
test-crash-usb:
	./tools/test_crash_usb_boot.sh

# The USB keyboard types into rzsh: no COM1, the screen read over QMP;
# it is on the second of two controllers, and is unplugged and replugged
# over QMP before typing again.
test-usb-kbd:
	./tools/test_usb_boot.sh keyboard

# The fallbacks: the keyboard boot with MSI-X off (each controller on
# plain MSI, as the X99's Intel xHCI) and with no vector at all (the BSP's
# tick polls each controller). Typing and Ctrl-C work on each.
test-usb-msi:
	./tools/test_usb_boot.sh keyboard-msi

test-usb-poll:
	./tools/test_usb_boot.sh keyboard-poll

# The hub: the keyboard boot with the keyboard behind QEMU's usb-hub.
# Typing and Ctrl-C work through it; the hub is unplugged with the keyboard
# on it and both are plugged back before typing again.
test-usb-hub:
	./tools/test_usb_boot.sh keyboard-hub

# A USB HID boot mouse beside the keyboard: its motion, buttons and wheel
# through the input syscalls, and its held button released at unplug.
test-usb-mouse:
	./tools/test_usb_mouse_boot.sh

# Hardware-inventory USB stick: HWINV.EFI on a GPT + FAT32
# image for `dd` or Etcher. See inventory/README.md.
INVENTORY_IMG ?= $(BUILD_DIR)/hwinv.img
INVENTORY_MIB ?= 64
inventory-img: kernel
	python3 inventory/esp_image.py build $(INVENTORY_IMG) --efi build/debug/HWINV.EFI --size-mib $(INVENTORY_MIB)

# Boot the stick image headless (q35 + OVMF, USB storage) and check the dump
test-inventory:
	./inventory/test.sh

# ============================================================================
# Laptop boot stick
# ============================================================================

# The Acer A315-24PT's first-boot stick: a GPT + FAT32 ESP with the UEFI
# loader, the kernel and the Indium image (projects/indium's `make image`)
# beside it. tools/build_laptop_image.sh packs the staged OS layer;
# dd/Etcher-ready.
# Sized to fit its files (LAPTOP_MIB to pad it).
LAPTOP_IMG ?= $(BUILD_DIR)/laptop.img
LAPTOP_MIB ?=
laptop-img:
	bash tools/build_laptop_image.sh $(LAPTOP_IMG) $(LAPTOP_MIB)

# Boot that exact image as the Acer will: q35, 8 vCPUs, amd-iommu, a
# qemu-xhci + usb-kbd with no PS/2, USB mass storage, no serial, no NIC, no
# storage disk; type `ls /src/rz` and `echo hi` into rzsh and check the
# framebuffer.
test-laptop:
	LAPTOP_IMG=$(LAPTOP_IMG) ./tools/test_laptop_boot.sh

# Boot a copy of that image with no keyboard at all, plug a USB mouse in, cut
# the power, and read the kernel's log back from \harland\kernel.log.
test-laptop-klog:
	LAPTOP_IMG=$(LAPTOP_IMG) ./tools/test_laptop_klog_boot.sh

# The Prism stick: the same ESP booting `-- mode=prism-session`, the v1
# desktop, with the loader's splash on the ESP.
# Sized to fit its files (LAPTOP_PRISM_MIB to pad it).
LAPTOP_PRISM_IMG ?= $(BUILD_DIR)/laptop-prism.img
LAPTOP_PRISM_MIB ?=
laptop-prism-img:
	LAPTOP_MODE=prism bash tools/build_laptop_image.sh $(LAPTOP_PRISM_IMG) $(LAPTOP_PRISM_MIB)

# Boot that image on test-laptop's Acer machine, shown on the std VGA (the
# GOP alone, as on the Acer), and log in to the desktop over the USB
# keyboard: one terminal tile on the wallpaper, where `echo hi` prints hi.
test-laptop-prism:
	LAPTOP_IMG=$(LAPTOP_PRISM_IMG) ./tools/test_laptop_prism_boot.sh

# ============================================================================
# Self-host image
# ============================================================================

# An opt-in image variant: the OS image plus the compiler sources a build on
# Harland reads, at /src/rz with their MANIFEST.sha256. Nothing in the
# default targets changes. tools/build_selfhost_image.sh describes the tree.
SELFHOST_IMAGE ?= $(BUILD_DIR)/selfhost-initramfs.tar
image-selfhost:
	@echo "=== Building the self-host image (compiler sources at /src/rz) ==="
	bash tools/build_selfhost_image.sh $(SELFHOST_IMAGE)

# Boot it and have the guest verify every file against the manifest.
test-selfhost:
	./tools/test_selfhost_boot.sh

# The network latency gate (docs/RING2_NET.md "Rollout"): boots
# QEMU and measures ICMP and UDP round-trip latency, plus the per-echo
# switch, CR3 and syscall counts, on each owner of the guest's network stack.
# Local only, not a CI step. NIC, SMP, SPIN, BURST and CPU pass through to
# the script; its header lists the values.
net-latency:
	@echo "=== Network latency (NIC=$(NIC) SMP=$(SMP) SPIN=$(SPIN) BURST=$(BURST) CPU=$(CPU)) ==="
	NIC="$(NIC)" SMP="$(SMP)" SPIN="$(SPIN)" BURST="$(BURST)" CPU="$(CPU)" ./tools/net_latency.sh

# ============================================================================
# Clean
# ============================================================================

clean:
	../../rz clean harland 2>/dev/null || true
	rm -rf $(BUILD_DIR)

# ============================================================================
# Help
# ============================================================================

help:
	@echo "Harland Microkernel Build System"
	@echo ""
	@echo "This builds the kernel only. For full distribution builds,"
	@echo "including userspace and disk images, use the indium project."
	@echo ""
	@echo "Targets:"
	@echo "  kernel       - Build the kernel (default)"
	@echo "  iso          - Create a GRUB test ISO"
	@echo "  test         - Run the boot test (= test-tier1)"
	@echo "  test-smp     - Boot with -smp 2 and check two CPUs in SYSCALL at once (#4192)"
	@echo "  test-tier1   - Boot with indium under OVMF, check init Tier-1 suite"
	@echo "  test-entropy-absent - Boot with RDRAND/RDSEED hidden; GetRandom must fail (#5596)"
	@echo "  test-entropy-both - Boot with both RDRAND and RDSEED on; the seed must be mixed (#5596)"
	@echo "  test-usb     - Boot with qemu-xhci + usb-kbd, check enumeration (#4887)"
	@echo "  test-usb-kbd - Type into rzsh on a usb-kbd, no COM1 (#4888)"
	@echo "  test-usb-hub - Type into rzsh on a usb-kbd behind a usb-hub (#4890)"
	@echo "  test-crash-export - Panic with a NIC up; receive the exported ring (docs/CRASH_EXPORT.md)"
	@echo "  test-crash-usb - Panic after the seat handoff; read the ring back from the boot stick"
	@echo "  inventory-img  - Build the hardware-inventory USB stick image (build/hwinv.img)"
	@echo "  test-inventory - Boot the inventory stick in QEMU and check its dump"
	@echo "  laptop-img   - Build the Acer laptop boot stick image (build/laptop.img, #5294)"
	@echo "  test-laptop  - Boot that exact image in QEMU as the Acer will, and type into rzsh"
	@echo "  test-laptop-klog - Boot it with no keyboard and read the kernel log back from the stick"
	@echo "  laptop-prism-img  - Build the Acer stick that boots the Prism desktop (build/laptop-prism.img)"
	@echo "  test-laptop-prism - Boot that image as the Acer will, log in and run echo hi in a terminal"
	@echo "  image-selfhost - Build the image with the compiler sources at /src/rz (#5233)"
	@echo "  test-selfhost  - Boot it and verify /src/rz against its MANIFEST.sha256"
	@echo "  net-latency    - Run the network latency gate (#4768; local only, not CI)"
	@echo "  clean        - Remove build artifacts"
	@echo "  help         - Show this help"
	@echo ""
	@echo "For full distribution builds:"
	@echo "  cd ../indium && make run"
