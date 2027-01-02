#!/bin/bash
# Boot Harland under OVMF with a virtio-net NIC (and, on two more boots, an
# e1000e) and an NVMe controller and check that PCI devices interrupt the
# kernel through MSI-X.
#
# The kernel walks every PCI device's capability list at boot and logs each
# MSI-X table it finds ("[msix] BB:DD.F VVVV:DDDD: N vectors ..."). The
# virtio-net driver then takes vectors for its config and RX/TX queues,
# programs the MSI-X table and runs its DHCP window with interrupts enabled.
# After that window it logs how many MSI-X interrupts the NIC delivered:
#   [msix] virtio-net interrupts: N
#
# Passes only if:
#   - the NVMe controller (QEMU 1b36:0010) was found to have an MSI-X table;
#   - virtio-net came up over the modern (MMIO) transport: the NIC is
#     modern-only (disable-legacy=on), so MSI-X and the DHCP
#     traffic go through the virtio 1.x common config and notify regions;
#   - its RX queue, offered at 1024 entries (rx_queue_size=1024), was capped
#     to the 256 the driver's rings hold ("Queue 0: size=256 (device max
#     1024)");
#   - frames really crossed the modern NIC: DHCP got a lease ("[dhcp]
#     Configured!"), which needs the virtio 1.x 12-byte net header both ways;
#   - the NIC kept sending past its 256-entry TX ring: after DHCP the kernel
#     pings the gateway 300 times in back-to-back groups of 4 and logs
#     "[net] TX burst: sent=S/300 replies=R". S must be 300 (a driver that
#     never reclaims used TX descriptors fails every send after 256) and
#     R > 256 (R counts distinct reply seqs; one that reuses a TX buffer the
#     device is still reading loses a group's earlier requests);
#   - virtio-net came up in MSI-X mode ("[msix] virtio-net: MSI-X on");
#   - N > 0: interrupts were really delivered through the table, not polled;
#   - NVMe came up in MSI-X mode too ("[msix] nvme <serial>: MSI-X on"), its
#     admin and I/O completion queues on their own vectors;
#   - with interrupts on, it read the last 200 512-byte sectors of its disk,
#     which this script fills with a known pattern, and logged their FNV-1a
#     ("[msix] nvme <serial> nsid 1: LBA 32568-32767 fnv1a=H"), matching
#     the pattern's (100 KiB: two commands, one through a PRP list; the end
#     of the disk, as persistent storage formats its start during boot);
#   - "[msix] nvme interrupts: N, commands waited: W, completions without
#     one: M" has N > 0, W > 0 and M = 0: the driver waited for its MSI-X
#     vector on every command (W) and every one of them fired (M);
#   - "[msix] nvme idle wait halted: P" has 0 < P <= 64: with no command
#     outstanding, the kernel ran the commands' interrupt wait on the I/O
#     vector for one watchdog round (~0.27 s). The vector cannot fire, so a
#     wait that sleeps in hlt (cli/check/sti;hlt, so the wakeup cannot be
#     missed) halts at least once and wakes only for the few interrupts of
#     that window; one that spins on the vector's counter halts 0 times, or
#     a huge number if it still counts its rounds. The
#     commands' own "[msix] nvme waits halted: H" is only logged: QEMU often
#     raises the interrupt before the wait checks, so H = 0 is legal;
#   - virtio-blk and virtio-input are modern-only too (disable-legacy=on;
#     QEMU's virtio-keyboard-pci always is), so their MSI-X goes through
#     common_cfg msix_config and queue_msix_vector: both log
#     "[msix] virtio-blk: MSI-X on" / "[msix] virtio-input: MSI-X on";
#   - "[msix] virtio-blk interrupts: N, requests waited: W, halted: H,
#     data: D" has N > 0, W > 0 and D = same: with interrupts on, disk reads
#     slept on the disk's vector and returned what polled reads did (H is
#     only logged: QEMU often completes a request before its wait checks);
#   - "[virtio-blk] Device 0 caches writes; flushes them on request" and
#     "[virtio-blk] flush: ok": the disk's write-back cache is negotiated
#     and a flush request completes;
#   - every run's owner, /bin/netd, parks in DrvIrqWait (below);
#   - the kernel took no exception, and init's Tier-1 suite still reports
#     ALL TESTS PASSED with the NIC and NVMe attached;
#   - on every boot, vmm_free_pml4's lazy-CR3 assert ("[vmm] vmm_free_pml4:
#     ... still loaded") never fired: no page table was freed
#     while a CPU still had it loaded (an exit that slept came back on it).
#
# It boots twice, with the same devices and the same checks
# (docs/RING1_DRIVER.md "DMA domain", PR 5b):
#   - "pc": the pc machine, no IOMMU, as an EC2 instance has none. PCI
#     stays on port I/O ("[pci] no MCFG: segment 0 only, port I/O"), DMA is
#     not translated, and /bin/netd owns the NIC with trusted DMA
#     (RING1_DRIVER.md "Trusted DMA": "[nic-dma] ring-1 owner trusted"):
#     netd negotiates no ACCESS_PLATFORM ("[virtio-net] DMA trusted"), every
#     DrvDmaAlloc run is at its physical address ("[nic-dma] DrvDmaAlloc:
#     pid P, N page(s) trusted at phys 0xA") and the first frame lands in
#     one; netd parks, takes the seat and answers the busy-BSP window as
#     on the translating boots;
#   - "vtd", the translating boot: q35 with kernel-irqchip=split and
#     -device intel-iommu,intremap=on,eim=on, the NIC with iommu_platform=on so
#     QEMU puts its DMA behind the IOMMU. The kernel turns interrupt
#     remapping on ("Interrupt remapping: VT-d on"), gives every requester
#     an identity context and sets TE ("[vtd] translation on"), and
#     virtio-net negotiates VIRTIO_F_ACCESS_PLATFORM, bit 33 ("[virtio-net]
#     VIRTIO_F_ACCESS_PLATFORM negotiated"). Every storage, NVMe and NIC
#     check above must still pass with translation on: the disks and the
#     NIC were bus-mastering through identity contexts.
#   - the NIC's private DMA domain, on the vtd run only: TE
#     comes on with the NIC's requester held out of the identity domain
#     ("1 requester(s) held"), the NIC gets its own domain before its bus
#     master ("[nic-dma] private domain D for SID ... bus master on"), a
#     TX buffer at an unmapped IOVA faults with the NIC's source ID ("fault
#     probe: the NIC's DMA to unmapped IOVA ... faulted with its source ID
#     SID", and the unit's record for it), a received frame lands in a
#     granted IOVA of domain D above every RAM address ("device DMA"), and
#     net_ring1_allowed holds ("ring-1 owner allowed ... the owner is
#     /bin/netd"). The pc run must give the NIC no domain.
#   - "amdvi", the AMD machine: the vtd machine with
#     -device amd-iommu,intremap=on,xtsup=on,dma-remap=on instead. AMD-Vi
#     remaps interrupts ("Interrupt remapping: AMD-Vi on"), turns its event
#     log on and holds the NIC on an empty table while every other requester
#     passes through ("[amdvi] translation on ... 1 requester(s) held"),
#     and every check of the vtd run's NIC, domain, fault probe, netd,
#     seat and busy window must pass on it too.
#
# The cutover (docs/RING1_DRIVER.md sections 8-9 and
# PR 8, RING2_NET.md "Drivers inside netd (D9)"): the vtd boot translates
# DMA, so the NIC is owned by /bin/netd, whose virtio-net driver is a
# library, not by virtio_net_init. The kernel probe isolates the NIC (its
# domain and fault probe, above) and programs MSI-X at the BSP but sets up
# no virtqueue; netd negotiates bit 33, caps the RX queue, allocates its
# rings and pools with DrvDmaAlloc and parks in DrvIrqWait. So on the vtd
# run:
#   - the kernel spawned netd and it parked with generation 2 published
#     ("[net-ring1] /bin/netd pid P parked: generation 2 published"), no
#     /bin/virtio-net was spawned, netd's NIC library logged its banner
#     ("[virtio-net] up: MAC published"), and the in-kernel driver's
#     banners ("[netdev] Registered VirtIO-net device", "[virtio-net]
#     Initialization complete!") are absent: one owner per boot, never
#     both;
#   - DHCP, the TX burst and the MSI-X interrupt count hold through it;
#   - the driver parked: "[msix] virtio-net driver parks: P" has P > 0
#     instead of the in-kernel RX waits' halted > 0 (a park is not a hlt);
#   - the frame it received landed in a run DrvDmaAlloc mapped in the NIC's
#     private domain ("[nic-dma] DrvDmaAlloc: pid P, N page(s) at IOVA
#     0xI in domain D", and the driver's "[virtio-net] device DMA: B bytes
#     received into granted IOVA I" inside one of them);
#   - each of those runs that is whole 2 MiB leaves (netd's buffer pools)
#     is mapped one IOMMU entry per leaf ("..., E IOMMU entries").
# Then the frame-seat handoff: after the self-test window
# the kernel spawns nothing; it tries one DHCPRELEASE and hands the seat to
# the netd it spawned at step 2 ("[net] seat -> netd pid P", the same P as
# the "[net-ring1]" line); netd runs DHCP itself and logs "[netd]
# configured A" after that line.
# Before that, netd on a dedicated AP (docs/SMP_USER.md
# section 5, RING2_NET.md "Polling on a dedicated core"): at -smp 4 the
# kernel spawns netd held, grants it the NIC, aims the NIC's MSI-X entries
# at the last AP and starts it there ("[net-ring1] /bin/netd pid P on cpu
# 3", "[msix] NIC entries 0-2 aimed at cpu 3"), and netd polls there
# ("[netd] polling on cpu 3: parks after 75 us idle"; never spinning by
# default). The ESP carries \harland\netd-busy, and the NIC sits on a QEMU
# hub with slirp and a dgram netdev whose other end is
# tools/net_latency_wire.py: after the handoff the kernel opens the
# "netd-busy" window and spins the BSP with interrupts off for 3 s, and
# every one of the wire's 10 timed echoes must be answered. Only an echo
# path that never touches the BSP (no forwarded syscall, no kick, no
# BSP-aimed interrupt) can. The e1000e boot runs the same checks, and so
# do the e1000e-msi boots, their one MSI message re-aimed at
# netd's AP through its IRTE ("[msix] NIC MSI aimed at cpu 3").
#
# Then the ring-3 networking acceptance (M2.10; docs/
# RING2_NET.md "Ring-3 tools"): a third boot, "vtd-shell", is the same
# translating machine with init in shell mode (`-- mode=shell` in the
# boot volume's harland/cmdline) and no other boot options (no self-tests). Its NIC also forwards host UDP
# 127.0.0.1:P to the guest's P (hostfwd=udp), P claimed by
# tools/shell_session.py --net auto, which drives rzsh over
# its serial port: `ping -c 3 10.0.2.2` prints three replies and the
# 3-sent/3-received/0%-loss summary;
# `udp-send 10.0.2.2 <port> hello` reaches a host listener; `udp-recv P`
# prints a datagram the host sends through the hostfwd; with `udp-recv P &`
# holding the port, a second bind exits 17 with Errno.Exist; and six more
# `udp-recv P` runs from new processes each rebind it and get their
# datagram. The log also shows the seat handoff and netd's own lease
# (seat_checks), then svcd's netd taking the NIC, reset, from the kernel's
# (takeover_checks).
#
# Then the e1000e (docs/E1000E.md "Tests"): two more boots,
# "e1000e" and "e1000e-shell", are the vtd and vtd-shell machines with QEMU's
# 82574L (-device e1000e,netdev=net0,romfile=) in the virtio-net's place.
# One NIC a boot: the kernel probes the e1000e and no virtio-net, grants
# BAR0 as one 128 KiB window (never BAR3, the MSI-X table), and netd's
# e1000e library brings it up ("[e1000e] up: MAC published, 31 RX buffers
# posted"). Every NIC-neutral check above holds on it: MSI-X ("[msix]
# e1000e: MSI-X on", its interrupts and netd's parks), the private domain
# and the fault probe, DHCP, the TX burst and the seat handoff.
# The e1000e-shell boot runs the same rzsh session (ping and the UDP tools),
# its takeover's "[quiesce] pid P status 0" meaning GIO_MASTER_EN and
# CTRL.RST both read clear. There is no first-DMA
# line: E1000eNic keeps no record of its first frame, and the lease is the
# proof that its DMA lands in the domain. The virtio boots are unchanged.
#
# Then the e1000e on MSI (docs/E1000E.md section 1): the X99's
# I218-V has MSI and no MSI-X, and QEMU has no model of it, so two more
# boots, "e1000e-msi" and "e1000e-msi-shell", are the e1000e and
# e1000e-shell boots with the \harland\nic-msi marker on their ESP: the
# kernel drives QEMU's 82574L through its MSI capability with MSI-X left
# off ("[msix] e1000e: MSI on, MSI-X off, vector V ... routed to the BSP
# through IRTE N", and never "[msix] e1000e: MSI-X on"), netd raises the
# legacy causes on it, and the same checks hold: DHCP, the gateway pings
# and the TX burst, the interrupt count and netd's parks, and on the
# shell boot rzsh's ping and UDP tools and the takeover (the quiesce writes
# IMC, turns MSI off and resets the NIC; the new owner turns it on again). They also run the APIC mode the X99 runs: its DMAR sets
# X2APIC_OPT_OUT (flags 0x3), so the kernel keeps the LAPIC in xAPIC mode
# and the IRTEs hold 8-bit destinations (drivers/iommu/dmar.ritz
# dmar_lapic_mode, host-tested). QEMU sets no opt-out (its DMAR flags stay
# 1 with eim=off), so these machines reach the same mode with a CPU that
# has no x2APIC and an IOMMU with eim=off: "LAPIC mode: xAPIC", and
# "Interrupt remapping: VT-d on, ... 8-bit xAPIC destinations", with the
# NIC's MSI through an IRTE in that format.
#
# The NIC uses QEMU's user-mode network (slirp): its built-in DHCP server
# answers inside QEMU, so this needs no root and no host network.
#
# The kernel's pre-init network self-tests are a boot option:
# this ESP carries the empty \harland\net-selftest marker, so the kernel
# runs DHCP, the gateway ping and the TX burst before init. Without it the
# kernel leaves the NIC alone until init is up, so a misbehaving driver
# cannot keep rzsh from starting (EC2 Nitro's ENA path did).
#
# Usage: tools/test_msix_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_STALL=N   fail a Tier-1 boot whose serial log is idle N seconds
#                       (default 90; TCG: x4): a stuck guest
#        BOOT_CAP=N     cap on a Tier-1 boot, however busy its log (default
#                       600; TCG: x4): a guest that prints and never finishes
#        BOOT_TIMEOUT=N seconds a shell boot waits for each prompt (default
#                       120; TCG: x4)
#        ACCEL=kvm|tcg  the accelerator (default: KVM where it works, else
#                       TCG; tools/accel.sh)
#        KEEP_WORK=DIR  copy the serial logs (msix.log, msix-vtd.log,
#                       msix-vtd-shell.log, msix-amdvi.log, msix-e1000e.log,
#                       msix-e1000e-shell.log, msix-e1000e-msi.log,
#                       msix-e1000e-msi-shell.log) into DIR
#        BUSY_COUNT=N   timed echoes in the busy-BSP window (default 10, at
#                       most 28: 100 ms apart inside its 3 s)
#        BOOTS="..."    the boots to run, in order (default: pc vtd
#                       vtd-shell amdvi e1000e e1000e-shell e1000e-msi
#                       e1000e-msi-shell); a pass needs them all
#        OVMF_CODE=F    OVMF firmware to use (default: search the usual paths)
#
# Exit: 0 = pass; 1 = the boot or a check failed; 3 = a required tool is
#       missing: a SETUP ERROR (rz's and ci_local.py's EXIT_SETUP), not a
#       regression.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
BOOTS="${BOOTS:-pc vtd vtd-shell amdvi e1000e e1000e-shell e1000e-msi e1000e-msi-shell}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done

. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-120}")
# A Tier-1 boot is judged by its progress, not its total time: a loaded host
# runs the guest several times slower, and only silence tells a stuck guest
# from a slow one.
STALL=$(accel_timeout "${BOOT_STALL:-90}")
CAP=$(accel_timeout "${BOOT_CAP:-600}")

# Same packages as test_tier1_boot.sh, from the one list: init's suite
# spawns them, and harland/system builds /bin/netd, the vtd boot's NIC
# owner. The vtd-shell boot's rzsh comes from the same list.
# The OS image in out/<compiler>/<profile>/, built once per compiler per
# gate by indium/tools/build_os.sh and consumed read-only here.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$WORK"/*.json "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
# The vtd-shell boot: the same programs on a disk of its own, and an ESP
# whose one boot option is init's shell mode.
case " $BOOTS " in *-shell\ *)
    python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
        --output "$WORK/initramfs-shell.qcow2" >/dev/null || { echo "FAIL: mkinitramfs (shell boot) failed"; exit 1; }
esac
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
cp -r "$WORK/esp" "$WORK/esp-shell"
# services-log=console: the lines of svcd's netd on the serial log the
# netd checks read.
printf '%s\n' "-- mode=shell services-log=console" > "$WORK/esp-shell/harland/cmdline"
# The shell boots' busy-BSP window is on svcd's netd: the kernel opens
# "netd-busy-taken" once the netd that took the NIC over has a lease
# (taken_checks).
: > "$WORK/esp-shell/harland/netd-busy"
# This ESP asks for the kernel's pre-init network self-tests:
# the boot option is the presence of this marker on the boot volume. Every
# other boot script leaves it out, so a misbehaving NIC can't keep rzsh from
# starting there; here the NIC coverage below runs.
: > "$WORK/esp/harland/net-selftest"
# And the busy-BSP echo window.
: > "$WORK/esp/harland/netd-busy"
# The NVMe disk is block device 1 and holds a pattern: kfs formats it only
# with storage-format.
: > "$WORK/esp/harland/storage-format"
# The e1000e-on-MSI boots: each ESP as its e1000e boot's,
# with the nic-msi marker.
cp -r "$WORK/esp" "$WORK/esp-msi"
cp -r "$WORK/esp-shell" "$WORK/esp-msi-shell"
: > "$WORK/esp-msi/harland/nic-msi"
: > "$WORK/esp-msi-shell/harland/nic-msi"
# The NVMe disk (16 MiB, 32768 sectors): sector N holds the pattern
# test_nvme_boot.sh uses, ("LBA" + N as u32 LE + "!") * 64. Prints the
# FNV-1a (32-bit) of sectors 32568-32767, the bytes the kernel reads under
# MSI-X.
want_fnv=$(python3 - "$WORK/nvme.img" <<'EOF'
import struct, sys
def sector(n):
    return (b"LBA" + struct.pack("<I", n) + b"!") * 64
# sector(n) for every n, as pattern_disk.sh writes it.
slot, first, step = struct.Struct("<Q").pack, int.from_bytes(sector(0)[:8], "little"), 1 << 24
with open(sys.argv[1], "wb") as f:
    f.writelines(slot(v) * 64 for v in range(first, first + 32768 * step, step))
h = 0x811C9DC5
for b in b"".join(sector(n) for n in range(32568, 32768)):
    h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
print(h)
EOF
) || { echo "FAIL: could not write the NVMe disk"; exit 1; }

# qemu_cmd NAME ESP INITRAMFS NETDEV [NIC [WIRE]]: set qemu=(...) to the
# machine with that ESP directory and initramfs, the NIC's netdev options
# NETDEV after "user,id=net0"; the serial port is the caller's. NAME "pc" has no
# IOMMU; every other is q35 with intel-iommu and the NIC behind it. NIC is
# virtio (the default: a modern-only virtio-net) or e1000e (QEMU's 82574L),
# on the same netdev. WIRE "QEMU_PORT:WIRE_PORT" puts the NIC
# on a QEMU hub with slirp and a dgram netdev to 127.0.0.1:WIRE_PORT from
# QEMU_PORT, net_latency_wire.py's end (the busy-BSP window).
# The e1000e-msi boots run the X99's APIC mode: xAPIC, with
# 8-bit IRTE destinations.
qemu_cmd() {
    local name="$1" esp="$2" initramfs="$3" netdev="$4" nic="${5:-virtio}" wire="${6:-}" machine=(-machine pc) iommu=() platform="" vars=() nic_dev net accel=("${ACCEL_ARGS[@]}")
    if [ "$name" != pc ]; then
        # intremap=on wants the split irqchip; eim=on because the kernel
        # runs the LAPIC in x2APIC mode (32-bit IRTE destinations). The
        # IOMMU goes before the PCI devices it translates.
        machine=(-machine q35,kernel-irqchip=split)
        iommu=(-device intel-iommu,intremap=on,eim=on)
        # ... except on the X99's APIC mode: no x2APIC on the CPU (QEMU's
        # DMAR has no opt-out to ask for xAPIC) and 8-bit destinations. The
        # CPU model is ACCEL_ARGS' last word.
        case "$name" in e1000e-msi*) iommu=(-device intel-iommu,intremap=on,eim=off); accel[-1]+=,-x2apic ;; esac
        # The AMD machine: AMD-Vi instead, xtsup for 32-bit destinations.
        # dma-remap=on puts QEMU's own devices behind its translation: off,
        # a translated DTE changes nothing and no fault is ever logged.
        case "$name" in amdvi*) iommu=(-device amd-iommu,intremap=on,xtsup=on,dma-remap=on) ;; esac
        platform=",iommu_platform=on"
    fi
    if [ -n "$OVMF_VARS" ]; then
        cp "$OVMF_VARS" "$WORK/vars-$name.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars-$name.fd")
    fi
    # romfile= drops the NIC's iPXE option ROM, so OVMF never tries a network
    # boot before the ESP. The legacy virtio-net path is covered by
    # tools/test_tier1_boot.sh's grub boot, whose NIC is QEMU's transitional
    # default. The e1000e's DMA always goes through the IOMMU (pci_dma_*):
    # it has no iommu_platform to ask for.
    nic_dev="virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024$platform"
    [ "$nic" = e1000e ] && nic_dev="e1000e,netdev=net0,romfile="
    net=(-netdev "user,id=net0$netdev")
    if [ -n "$wire" ]; then
        net=(-netdev hubport,id=net0,hubid=0
            -netdev "user,id=slirp0$netdev" -netdev hubport,id=hp1,hubid=0,netdev=slirp0
            -netdev "dgram,id=wire0,local.type=inet,local.host=127.0.0.1,local.port=${wire%%:*},remote.type=inet,remote.host=127.0.0.1,remote.port=${wire##*:}"
            -netdev hubport,id=hp2,hubid=0,netdev=wire0)
    fi
    qemu=(qemu-system-x86_64 -audio none "${machine[@]}" "${accel[@]}" -smp 4 -m 2G
        "${iommu[@]}"
        -display none -no-reboot -monitor none
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}"
        -drive "format=raw,file=fat:rw:$esp"
        -device virtio-blk-pci,drive=initramfs,disable-legacy=on
        -device virtio-keyboard-pci
        -drive "file=$initramfs,format=qcow2,if=none,id=initramfs"
        -device "$nic_dev"
        "${net[@]}"
        -device nvme,serial=harland-msix,drive=nvme0
        -drive "file=$WORK/nvme.img,format=raw,if=none,id=nvme0")
}

# boot NAME SERIAL [NIC] [ESP]: boot the Tier-1 suite on the machine NAME
# with NIC (qemu_cmd) and ESP (default: the boot-option ESP), its serial
# port written to SERIAL.
#
# Every boot also runs the busy-BSP echo window: the
# NIC is on a hub with net_latency_wire.py's dgram end, which waits for the
# "[net-latency] ready owner=netd-busy" line and pings netd through the
# window; its JSON verdict goes to $WORK/busy-NAME.json (busy_checks).
boot() {
    local name="$1" serial="$2" nic="${3:-virtio}" esp="${4:-$WORK/esp}" wire wire_pid ports
    : > "$serial"
    ports=$(python3 -I -c '
import socket
s = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2)]
for x in s: x.bind(("127.0.0.1", 0))
print(*(x.getsockname()[1] for x in s))')
    wire="${ports% *}:${ports#* }"
    python3 -I "$SCRIPT_DIR/net_latency_wire.py" --serial "$serial" --owner netd-busy \
        --listen "${ports#* }" --qemu "${ports% *}" --count "$BUSY_COUNT" --warmup 2 \
        --interval-ms 100 --ready-timeout "$CAP" > "$WORK/busy-$name.json" 2>&1 &
    wire_pid=$!
    qemu_cmd "$name" "$esp" "$WORK/initramfs.qcow2" "" "$nic" "$wire"
    # The loop below enforces $CAP; this only backs it up.
    timeout "$((CAP + 30))" "${qemu[@]}" -serial "file:$serial" >/dev/null 2>&1 &
    local pid=$! start=$SECONDS last_change=$SECONDS size last_size=-1
    # How the boot ended, for check: verdict, exited (QEMU stopped first:
    # the checks report what is missing), stall or cap.
    boot_end=cap
    # $SECONDS, not a count of passes: each takes over 1 s on a loaded host.
    while [ $((SECONDS - start)) -lt "$CAP" ]; do
        sleep 1
        grep -aqE "ALL TESTS PASSED|TESTS FAILED|KERNEL PANIC" "$serial" && { sleep 1; boot_end=verdict; break; }
        kill -0 "$pid" 2>/dev/null || { boot_end=exited; break; }
        size=$(stat -c %s "$serial")
        if [ "$size" != "$last_size" ]; then
            last_size=$size
            last_change=$SECONDS
        elif [ $((SECONDS - last_change)) -ge "$STALL" ]; then
            boot_end=stall
            break
        fi
    done
    boot_secs=$((SECONDS - start))
    kill "$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
    if [ -n "$wire_pid" ]; then
        kill "$wire_pid" 2>/dev/null
        wait "$wire_pid" 2>/dev/null
    fi
    return 0
}

# last_words SERIAL: the Tier-1 tests that failed, the one running at the
# end of the serial log SERIAL (init prints "[test] NAME ... ", then its PASS
# or FAIL result on that line or a later one), a panic if there was one, and
# the log's last lines: the job log keeps them once $WORK is gone.
last_words() {
    python3 -I - "$1" <<'EOF'
import re, sys
text = open(sys.argv[1], errors="replace").read().replace("\r", "")
starts = list(re.finditer(r"\[test\] (.+?) \.\.\.", text))
failed = []
for i, start in enumerate(starts):
    end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
    verdict = re.search(r"(^|\.\.\. )FAIL\b[^\n]*", text[start.end() - 3:end], re.M)
    if verdict:
        failed.append(f"{start.group(1)}: {verdict.group(0).lstrip('. ')}")
print(f"--- failed Tier-1 tests: {', '.join(failed) if failed else 'none reported'}")
for line in text.splitlines():
    if re.search(r"TESTS FAILED|KERNEL PANIC|\[boot-test\] FAIL", line):
        print(f"  | {line}")
if not starts:
    where = "no Tier-1 test had started"
else:
    last = starts[-1]
    done = re.search(r"(^|\.\.\. )(PASS|FAIL)( \(|$)", text[last.end() - 3:], re.M)
    name = last.group(1)
    where = f"between Tier-1 tests, after {name}" if done else f"running Tier-1 test {name}"
tail = text.splitlines()[-40:]
print(f"--- {where}; the last {len(tail)} serial lines:")
print("\n".join(f"  | {line}" for line in tail))
EOF
}

# How many timed echoes the busy-BSP window's wire sends (after 2 warm-up
# ones), 100 ms apart: well inside the kernel's 3 s window.
BUSY_COUNT=${BUSY_COUNT:-10}

# busy_checks NAME SERIAL: netd on its own AP (docs/SMP_USER.md
# section 5): the kernel spawned it on a CPU other than the BSP and aimed
# the NIC's MSI-X (or, e1000e-msi, its MSI) there, netd polls there, and every echo the wire sent in
# the busy-BSP window (the BSP spinning with interrupts off) was answered.
# Sets rc=1 on any failure.
busy_checks() {
    local name="$1" SERIAL="$2" cpu json
    cpu=$(grep -aoE "\[net-ring1\] /bin/netd pid [0-9]+ on cpu [0-9]+" "$SERIAL" | head -1 | sed -nE 's/.* on cpu ([0-9]+)$/\1/p')
    if [ -z "$cpu" ] || [ "$cpu" = 0 ]; then
        grep -a "\[net-ring1\] /bin/netd" "$SERIAL" | head -2
        echo "FAIL: netd was not pinned to an AP (\"[net-ring1] /bin/netd pid P on cpu K\", K > 0)"
        rc=1
        return
    fi
    echo "PASS: the kernel pinned netd to cpu $cpu, an AP"
    # The e1000e on MSI has one message, aimed through its IRTE.
    local what="entries 0-2" are="MSI-X entries are" irq="MSI-X"
    case "$name" in e1000e-msi*) what="MSI" are="MSI is" irq="MSI" ;; esac
    if grep -aqF "[msix] NIC $what aimed at cpu $cpu " "$SERIAL"; then
        echo "PASS: the NIC's $are aimed at netd's cpu $cpu"
    else
        grep -a "\[msix\] NIC " "$SERIAL" | head -2
        echo "FAIL: the NIC's $irq was not aimed at netd's cpu $cpu"
        rc=1
    fi
    if grep -aqF "[netd] polling on cpu $cpu: parks after " "$SERIAL"; then
        echo "PASS: netd polls on cpu $cpu and parks when idle (no netd-spin)"
    else
        grep -a "\[netd\] polling\|\[netd\] on cpu" "$SERIAL" | head -2
        echo "FAIL: netd did not report polling on cpu $cpu"
        rc=1
    fi
    json=$(grep -a '^{' "$WORK/busy-$name.json" 2>/dev/null | tail -1)
    if ! grep -aqE "\[net-latency\] done owner=netd-busy " "$SERIAL"; then
        grep -a "net-busy\|netd-busy" "$SERIAL" | head -3
        echo "FAIL: the busy-BSP window did not open and close (\\harland\\netd-busy)"
        rc=1
    elif echo "$json" | grep -qE "\"sent\": $BUSY_COUNT, \"received\": $BUSY_COUNT,"; then
        echo "PASS: netd on cpu $cpu answered $BUSY_COUNT/$BUSY_COUNT echoes while the BSP spun with interrupts off"
        echo "  wire: $json"
    else
        echo "  wire: ${json:-$(tail -c 300 "$WORK/busy-$name.json" 2>/dev/null)}"
        echo "FAIL: netd did not answer every echo while the BSP was busy"
        rc=1
    fi
}

# nic_dma_checks SERIAL NIC NAME: the NIC's private DMA domain on the
# translating boot NAME; sets rc=1 on any failure.
nic_dma_checks() {
    local SERIAL="$1" nic="${2:-virtio-net}" name="${3:-vtd}" line sid dom hole dma iova ddom rec
    line=$(grep -aoE "\[nic-dma\] private domain [0-9]+ for [0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7] and [0-9]+ alias\(es\), never in the identity map; bus master on" "$SERIAL" | head -1)
    dom=$(echo "$line" | sed -nE 's/.*private domain ([0-9]+) for.*/\1/p')
    sid=$(echo "$line" | sed -nE 's/.* for ([0-9a-f:.]+) and .*/\1/p')
    if [ -z "$line" ]; then
        grep -a "\[nic-dma\]" "$SERIAL" | head -3
        echo "FAIL: the NIC got no private DMA domain before its bus master"
        rc=1
        return
    fi
    echo "PASS: the NIC ($sid) is in private DMA domain $dom, held out of the identity map, bus master set after"
    if grep -aqF "1 requester(s) held for a private domain" "$SERIAL"; then
        echo "PASS: TE came on with the NIC's requester held out of the identity domain"
    else
        echo "FAIL: the NIC's requester was not held out of the identity domain when TE came on"
        rc=1
    fi
    hole=$(grep -aoE "\[nic-dma\] fault probe: the NIC's DMA to unmapped IOVA 0x[0-9A-Fa-f]+ faulted with its source ID $sid" "$SERIAL" | head -1 | sed -nE 's/.*IOVA 0x([0-9A-Fa-f]+) faulted.*/\1/p')
    if [ -z "$hole" ]; then
        grep -a "\[nic-dma\] fault" "$SERIAL" | head -3
        echo "FAIL: no fault record with the NIC's source ID ($sid) for an unmapped IOVA"
        rc=1
    fi
    # QEMU's amd-iommu writes 0 in every event's address field: the kernel
    # says so on its verdict, and the record it logged is at IOVA 0.
    rec="$hole"
    grep -aqE "faulted with its source ID $sid \(the record carries no address\)" "$SERIAL" && rec=0
    if [ -z "$hole" ]; then
        :
    elif ! grep -aqE "\[nic-dma\] fault record: source $sid IOVA 0x$rec reason [0-9]+" "$SERIAL"; then
        echo "FAIL: the fault probe's record (IOVA 0x$rec) was not logged from the unit"
        rc=1
    else
        echo "PASS: the NIC's DMA to unmapped IOVA 0x$hole faulted with its source ID $sid"
    fi
    # The frame the driver received (decimal IOVA) inside a run DrvDmaAlloc
    # mapped in the NIC's domain for it (hex IOVA, pages). VirtioNic records
    # its first frame; E1000eNic does not, and its DHCP lease is the proof
    # that its frames landed in the domain's runs: the NIC's requester has
    # no other mapping.
    dma=""
    [ "$nic" = virtio-net ] && dma=$(grep -aoE "\[virtio-net\] device DMA: [0-9]+ bytes received into granted IOVA [0-9]+" "$SERIAL" | head -1)
    iova=$(echo "$dma" | sed -nE 's/.*granted IOVA ([0-9]+)$/\1/p')
    if [ "$nic" != virtio-net ]; then
        :
    elif [ -z "$dma" ]; then
        grep -a "device DMA" "$SERIAL" | head -3
        echo "FAIL: no device DMA into a granted page of the NIC's domain"
        rc=1
    elif [ "$iova" -lt $((16#1000000000)) ]; then
        echo "FAIL: the NIC was given IOVA $(printf '0x%X' "$iova"), below the private IOVA base 0x1000000000 (a RAM address)"
        rc=1
    else
        local run base pages rdom inside="" other=""
        while read -r run; do
            base=$(echo "$run" | sed -nE 's/.* at IOVA 0x([0-9A-Fa-f]+) in domain.*/\1/p')
            pages=$(echo "$run" | sed -nE 's/.*, ([0-9]+) page\(s\) at IOVA.*/\1/p')
            rdom=$(echo "$run" | sed -nE 's/.*in domain ([0-9]+)$/\1/p')
            [ -n "$base" ] && [ -n "$pages" ] || continue
            if [ "$iova" -ge $((16#$base)) ] && [ "$iova" -lt $((16#$base + pages * 4096)) ]; then
                if [ "$rdom" = "$dom" ]; then inside="$base"; else other="$rdom"; fi
            fi
        done < <(grep -aoE "\[nic-dma\] DrvDmaAlloc: pid [0-9]+, [0-9]+ page\(s\) at IOVA 0x[0-9A-Fa-f]+ in domain [0-9]+" "$SERIAL")
        if [ -n "$inside" ]; then
            echo "PASS: the NIC DMA'd a frame into granted IOVA $(printf '0x%X' "$iova") (domain $dom, the driver's DrvDmaAlloc run at 0x$inside), above every RAM address"
        elif [ -n "$other" ]; then
            echo "FAIL: the NIC's DMA went through domain $other, not its private domain $dom"
            rc=1
        else
            echo "FAIL: the NIC's DMA at IOVA $(printf '0x%X' "$iova") is in no run DrvDmaAlloc granted the driver"
            rc=1
        fi
    fi
    # A run of whole 2 MiB leaves is 2 MiB aligned (mm/dma.ritz
    # dma_alloc_aligned_2m), so the domain maps it with one IOMMU entry per
    # leaf, not one per page. netd's buffer pools are such runs. AMD-Vi maps
    # 4 KiB leaves only (drivers/iommu/amdvi.ritz): one entry per page.
    if [ "$nic" = virtio-net ]; then
        local lrun lpages lentries leaf_runs=0 leaf_pages=0 leaf_entries=0 bad="" per=512 what="2 MiB leaf"
        [ "$name" = amdvi ] && per=1 what="page"
        while read -r lrun; do
            lpages=$(echo "$lrun" | sed -nE 's/.*, ([0-9]+) page\(s\) at IOVA.*/\1/p')
            lentries=$(echo "$lrun" | sed -nE 's/.*, ([0-9]+) IOMMU entries$/\1/p')
            [ -n "$lpages" ] && [ -n "$lentries" ] || continue
            [ $((lpages % 512)) -eq 0 ] || continue
            leaf_runs=$((leaf_runs + 1))
            leaf_pages=$((leaf_pages + lpages))
            leaf_entries=$((leaf_entries + lentries))
            [ "$lentries" -eq $((lpages / per)) ] || bad="$lpages page(s) in $lentries IOMMU entries"
        done < <(grep -aoE "\[nic-dma\] DrvDmaAlloc: pid [0-9]+, [0-9]+ page\(s\) at IOVA 0x[0-9A-Fa-f]+ in domain [0-9]+ phys 0x[0-9A-Fa-f]+, [0-9]+ IOMMU entries" "$SERIAL")
        if [ -n "$bad" ]; then
            echo "FAIL: a DrvDmaAlloc run of whole 2 MiB leaves is not one IOMMU entry per $what: $bad"
            rc=1
        elif [ "$leaf_runs" -eq 0 ]; then
            grep -a "\[nic-dma\] DrvDmaAlloc" "$SERIAL" | head -3
            echo "FAIL: no DrvDmaAlloc run of whole 2 MiB leaves with its IOMMU entry count: netd's pools are not 2 MiB leaves"
            rc=1
        else
            echo "PASS: $leaf_runs DrvDmaAlloc run(s) of whole 2 MiB leaves: $leaf_pages pages in $leaf_entries IOMMU entries"
        fi
    fi
    if grep -aqF "[nic-dma] ring-1 owner allowed: translation on, remapping on, compatibility format blocked (read from the unit), NIC isolated; the owner is /bin/netd" "$SERIAL"; then
        echo "PASS: net_ring1_allowed: translation, remapping and blocked compatibility format read from the unit"
    else
        grep -a "\[nic-dma\] ring-1" "$SERIAL" | head -3
        echo "FAIL: net_ring1_allowed is false on the translating boot"
        rc=1
    fi
}

# ring1_checks SERIAL: netd owns the NIC on the translating boot, with the
# driver inside it, and neither /bin/virtio-net nor the in-kernel driver
# runs; sets rc=1 on any failure and ring1_pid to
# netd's pid.
ring1_checks() {
    local SERIAL="$1" nic="${2:-virtio-net}" parks line
    ring1_pid=""
    line=$(grep -aoE "\[net-ring1\] /bin/netd pid [0-9]+ parked: generation 2 published" "$SERIAL" | head -1)
    if [ -n "$line" ]; then
        ring1_pid=$(echo "$line" | sed -nE 's/.*pid ([0-9]+) parked.*/\1/p')
        echo "PASS: the kernel spawned /bin/netd (pid $ring1_pid) and it parked with generation 2 published"
    else
        grep -a "\[net-ring1\]" "$SERIAL" | head -3
        echo "FAIL: /bin/netd was not spawned, or did not park with generation 2 published"
        rc=1
    fi
    if grep -aqF "/bin/virtio-net" "$SERIAL"; then
        grep -aF "/bin/virtio-net" "$SERIAL" | head -3
        echo "FAIL: the log names /bin/virtio-net: under D9 the driver is a library in netd"
        rc=1
    else
        echo "PASS: no /bin/virtio-net: the driver is netd's library"
    fi
    if grep -aqF "[$nic] up: MAC published" "$SERIAL"; then
        echo "PASS: netd's $nic library brought the NIC up"
    else
        grep -a "\[$nic\]" "$SERIAL" | head -3
        echo "FAIL: no \"[$nic] up: MAC published\" from netd's NIC library"
        rc=1
    fi
    if grep -aqE "\[netdev\] Registered VirtIO-net device|\[virtio-net\] Initialization complete!" "$SERIAL"; then
        echo "FAIL: the in-kernel virtio-net driver ran beside netd: one owner per boot"
        rc=1
    else
        echo "PASS: virtio_net_init did not run: netd is the NIC's only owner"
    fi
    parks=$(grep -aoE "\[msix\] $nic driver parks: [0-9]+" "$SERIAL" | tail -1 | sed -nE 's/.*parks: ([0-9]+)$/\1/p')
    if [ -z "$parks" ]; then
        echo "FAIL: no NIC owner park count logged ([msix] $nic driver parks: P)"
        rc=1
    elif [ "$parks" -eq 0 ]; then
        echo "FAIL: netd never parked in DrvIrqWait: it spins"
        rc=1
    else
        echo "PASS: netd parked $parks times in DrvIrqWait"
    fi
}

# seat_checks SERIAL: the frame-seat handoff on the translating boot
# (docs/RING2_NET.md "Frame seat"): after the self-test window the
# kernel spawned /bin/netd and handed it the seat ("[net] seat -> netd pid
# P"), and netd then ran DHCP itself and logged its own lease ("[netd]
# configured A") after that line. The kernel's DHCPRELEASE is best effort
# and not checked. Sets rc=1 on any failure.
# The lazy-CR3 assert (above) on the boot logged in $1.
pml4_free_check() {
    if grep -aq '\[vmm\] vmm_free_pml4: .* still loaded' "$1"; then
        grep -a '\[vmm\] vmm_free_pml4' "$1" | head -5
        echo "FAIL: a PML4 was freed while a CPU still had it loaded"
        rc=1
    fi
}

seat_checks() {
    local SERIAL="$1" seat_line seat_pid addr
    seat_line=$(grep -anE "\[net\] seat -> netd pid [0-9]+" "$SERIAL" | head -1)
    if [ -z "$seat_line" ]; then
        grep -a "\[net\] seat\|\[net\] /bin/netd\|\[netd\]" "$SERIAL" | head -3
        echo "FAIL: the kernel did not hand the frame seat to /bin/netd ([net] seat -> netd pid P)"
        rc=1
        return
    fi
    seat_pid=$(echo "$seat_line" | sed -nE 's/.*netd pid ([0-9]+).*/\1/p')
    echo "PASS: the kernel handed the frame seat to /bin/netd (pid $seat_pid)"
    # D9: the handoff spawns nothing; the seat goes to the netd of step 2.
    if [ -n "${ring1_pid:-}" ]; then
        if [ "$seat_pid" = "$ring1_pid" ]; then
            echo "PASS: the seat went to the netd the kernel spawned at boot (pid $seat_pid): no second spawn"
        else
            echo "FAIL: the seat went to pid $seat_pid, not the netd spawned at boot (pid $ring1_pid)"
            rc=1
        fi
    fi
    addr=$(tail -n +"${seat_line%%:*}" "$SERIAL" | grep -aoE "\[netd\] configured [0-9]+\.[0-9]+\.[0-9]+\.[0-9]+" | head -1 | sed -nE 's/.*configured //p')
    if [ -n "$addr" ]; then
        echo "PASS: netd configured $addr itself, after the handoff"
    else
        grep -a "\[netd\]" "$SERIAL" | head -3
        echo "FAIL: netd logged no lease of its own after the handoff ([netd] configured A)"
        rc=1
    fi
}

# takeover_checks SERIAL: on a shell boot svcd starts its own netd, which
# takes the NIC from the kernel's (docs/SUPERVISOR.md section 4.3): the old
# netd's death reset the NIC ("[quiesce] pid P status 0", read back), only
# then was the device given to the new one, and that one configured a lease,
# so the reset NIC came back. This is the path a crashed netd's NIC takes to
# the netd that replaces it (tools/test_netd_crash_boot.sh), here on every
# NIC kind and interrupt mode. Sets rc=1 on any failure.
takeover_checks() {
    local SERIAL="$1" old quiesce taken lease
    old=$(grep -aoE "\[net\] seat -> netd pid [0-9]+" "$SERIAL" | head -1 | grep -oE "[0-9]+$")
    quiesce=$(grep -anE "\[quiesce\] pid ${old:-none} status " "$SERIAL" | head -1 | tr -d '\r')
    taken=$(grep -anE "\[device\] nic -> pid [0-9]+: a new owner, its reset checked" "$SERIAL" | head -1 | cut -d: -f1)
    if [ -z "$quiesce" ]; then
        echo "FAIL: the kernel's netd (pid ${old:-none}) left without quiescing the NIC"
        rc=1
    elif [[ "$quiesce" != *"status 0" ]]; then
        echo "FAIL: the kernel's netd's NIC reset did not read back 0 (${quiesce#*:})"
        rc=1
    elif [ -z "$taken" ] || [ "$taken" -lt "${quiesce%%:*}" ]; then
        echo "FAIL: svcd's netd was not given the NIC after its reset was checked"
        rc=1
    else
        echo "PASS: svcd's netd took the NIC once the kernel's netd (pid $old) was gone and its reset read back 0"
        lease=$(tail -n +"$taken" "$SERIAL" | grep -acE "\[netd\] configured [0-9.]+")
        if [ "$lease" -gt 0 ]; then
            echo "PASS: svcd's netd configured a lease: the reset NIC came back"
        else
            echo "FAIL: svcd's netd logged no lease on the NIC it took"
            rc=1
        fi
    fi
}

# taken_checks NAME SERIAL: svcd's netd, which took the NIC over from the
# kernel's, kept the CPU the kernel pinned the NIC to (RING2_NET.md
# "Polling on a dedicated core"): svcd's log names that CPU as its home,
# the netd polls there, and in the "netd-busy-taken" window, the BSP
# spinning with interrupts off, it answered every echo the wire sent. Sets
# rc=1 on any failure.
taken_checks() {
    local name="$1" SERIAL="$2" cpu pid home json
    cpu=$(grep -aoE "\[net-ring1\] /bin/netd pid [0-9]+ on cpu [0-9]+" "$SERIAL" | head -1 | sed -nE 's/.* on cpu ([0-9]+)$/\1/p')
    pid=$(grep -aoE "\[svcd\] started netd pid [0-9]+" "$SERIAL" | head -1 | grep -oE "[0-9]+$")
    home=$(grep -aoE "\[svcd\] netd pid ${pid:-none} is homed on cpu [0-9]+" "$SERIAL" | head -1 | grep -oE "[0-9]+$")
    if [ -z "$cpu" ] || [ -z "$pid" ] || [ "$home" != "$cpu" ]; then
        grep -a "\[svcd\] netd pid\|\[net-ring1\] /bin/netd pid" "$SERIAL" | head -3
        echo "FAIL: $name: svcd's netd (pid ${pid:-none}) is homed on cpu ${home:-none}, not the NIC's cpu ${cpu:-none}"
        rc=1
        return
    fi
    echo "PASS: $name: svcd's netd pid $pid is homed on cpu $cpu, the CPU the kernel pinned the NIC to"
    if [ "$(grep -acF "[netd] polling on cpu $cpu: parks after " "$SERIAL")" -ge 2 ]; then
        echo "PASS: $name: svcd's netd polls on cpu $cpu, as the kernel's did"
    else
        grep -a "\[netd\] polling\|\[netd\] on cpu" "$SERIAL" | head -3
        echo "FAIL: $name: svcd's netd did not report polling on cpu $cpu"
        rc=1
    fi
    json=$(grep -a '^{' "$WORK/busy-taken-$name.json" 2>/dev/null | tail -1)
    if ! grep -aqF "[net-busy] netd pid $pid on cpu $cpu: " "$SERIAL"; then
        grep -a "net-busy\|netd-busy-taken" "$SERIAL" | head -3
        echo "FAIL: $name: the netd-busy-taken window did not open on svcd's netd pid $pid on cpu $cpu"
        rc=1
    elif ! grep -aqE "\[net-latency\] done owner=netd-busy-taken " "$SERIAL"; then
        echo "FAIL: $name: the netd-busy-taken window did not close"
        rc=1
    elif echo "$json" | grep -qE "\"sent\": $BUSY_COUNT, \"received\": $BUSY_COUNT,"; then
        echo "PASS: $name: svcd's netd on cpu $cpu answered $BUSY_COUNT/$BUSY_COUNT echoes while the BSP spun with interrupts off"
        echo "  wire: $json"
    else
        echo "  wire: ${json:-$(tail -c 300 "$WORK/busy-taken-$name.json" 2>/dev/null)}"
        echo "FAIL: $name: svcd's netd missed echoes in the netd-busy-taken window"
        rc=1
    fi
}

# e1000e_checks SERIAL: the e1000e boot's own lines
# (docs/E1000E.md "Kernel side"): the kernel probed QEMU's 82574L, not a
# virtio-net (one NIC a boot), named the DMAR unit it is behind, granted
# BAR0 as one 128 KiB window and kept the MSI-X table; netd's e1000e
# library came up with the ring's 31 RX buffers and logged the link's
# speed and duplex (the lines an X99 boot log is read by).
# Sets rc=1 on any failure.
e1000e_checks() {
    local SERIAL="$1"
    if grep -aqE "\[e1000e\] Probing 8086:10D3 at [0-9]+:[0-9]+\.[0-7] for the ring-1 driver" "$SERIAL"; then
        echo "PASS: the kernel probed the 82574L (8086:10d3) for netd"
    else
        grep -a "\[e1000e\]" "$SERIAL" | head -3
        echo "FAIL: the kernel did not probe the e1000e for the ring-1 driver"
        rc=1
    fi
    if grep -aqF "[virtio-net] Probing" "$SERIAL"; then
        echo "FAIL: the e1000e boot probed a virtio-net too: one NIC a boot"
        rc=1
    fi
    if grep -aqE "\[nic-dma\] e1000e is behind the DMAR unit at 0x[0-9A-F]+( \(INCLUDE_PCI_ALL\))?" "$SERIAL"; then
        echo "PASS: the kernel named the DMAR unit the e1000e is behind"
    else
        grep -a "\[nic-dma\]" "$SERIAL" | head -3
        echo "FAIL: the kernel did not name the DMAR unit the e1000e is behind"
        rc=1
    fi
    if grep -aqE "\[e1000e\] BAR0 0x[0-9A-Fa-f]+ granted as one window of 128 KiB; the MSI-X table stays the kernel's" "$SERIAL"; then
        echo "PASS: BAR0 is netd's one 128 KiB window; the MSI-X table (BAR3) is not granted"
    else
        echo "FAIL: the e1000e's BAR0 was not granted as one 128 KiB window"
        rc=1
    fi
    if grep -aqF "[e1000e] up: MAC published, 31 RX buffers posted" "$SERIAL"; then
        echo "PASS: netd's e1000e library posted the ring's 31 RX buffers"
    else
        grep -a "\[e1000e\] up\|\[netd\] bring-up" "$SERIAL" | head -3
        echo "FAIL: netd's e1000e did not come up with 31 RX buffers posted"
        rc=1
    fi
    if grep -aqF "[e1000e] link up, 1000 Mb/s full duplex" "$SERIAL"; then
        echo "PASS: netd logged the 82574L's link: 1000 Mb/s, full duplex"
    else
        grep -a "\[e1000e\] link" "$SERIAL" | head -3
        echo "FAIL: netd did not log the e1000e's link speed and duplex"
        rc=1
    fi
}

# msi_checks SERIAL: the e1000e-msi boots' own lines: the
# 82574L on its one MSI message at the BSP through an IRTE, MSI-X never on,
# and the X99's APIC mode: the LAPIC in xAPIC mode, remapping on with 8-bit
# destinations. Sets rc=1 on any failure.
msi_checks() {
    local SERIAL="$1"
    if grep -aqE "\[msix\] e1000e: MSI on, MSI-X off, vector [0-9]+ for rx, tx and link \(one message, 64-bit, no per-vector masking\), routed to the BSP through IRTE [0-9]+" "$SERIAL"; then
        echo "PASS: the e1000e is on MSI (one 64-bit message, no per-vector masking: the I218-V's shape), MSI-X off, routed to the BSP through an IRTE"
    else
        grep -a "\[msix\] e1000e" "$SERIAL" | head -3
        echo "FAIL: the e1000e did not come up on MSI at the BSP through an IRTE"
        rc=1
    fi
    if grep -aqF "[msix] e1000e: MSI-X on" "$SERIAL"; then
        echo "FAIL: the e1000e's MSI-X came on under nic-msi"
        rc=1
    else
        echo "PASS: the e1000e's MSI-X stayed off"
    fi
    if grep -aqE "LAPIC mode: xAPIC" "$SERIAL"; then
        echo "PASS: the LAPIC is in xAPIC mode, as the X99's DMAR asks"
    else
        grep -a "LAPIC mode" "$SERIAL" | head -3
        echo "FAIL: the LAPIC is not in xAPIC mode"
        rc=1
    fi
    if grep -aqE "Interrupt remapping: VT-d on, .*8-bit xAPIC destinations" "$SERIAL"; then
        echo "PASS: remapping is on with 8-bit xAPIC IRTE destinations, the LAPIC's mode"
    else
        grep -a "Interrupt remapping" "$SERIAL" | head -3
        echo "FAIL: remapping is not on in the xAPIC destination format"
        rc=1
    fi
}

# nic_of NAME: the NIC kind boot NAME attaches (qemu_cmd's NIC argument).
nic_of() {
    case "$1" in e1000e*) echo e1000e ;; *) echo virtio-net ;; esac
}

# translated_checks NAME SERIAL NIC: what every translating boot (VT-d or
# AMD-Vi) must show once its IOMMU is on: the NIC's DMA through its private
# domain, netd owning it, the seat, the busy-BSP window and
# /sys/pci. Sets rc=1 on any failure.
translated_checks() {
    local name="$1" SERIAL="$2" nic="$3"
    # QEMU's e1000e always DMAs through the IOMMU: no bit to negotiate.
    if [ "$nic" = e1000e ]; then
        :
    elif grep -aqF "[virtio-net] VIRTIO_F_ACCESS_PLATFORM negotiated" "$SERIAL"; then
        echo "PASS: virtio-net negotiated VIRTIO_F_ACCESS_PLATFORM: its DMA goes through the IOMMU"
    else
        echo "FAIL: virtio-net did not negotiate VIRTIO_F_ACCESS_PLATFORM (bit 33) on the translating boot"
        rc=1
    fi
    nic_dma_checks "$SERIAL" "$nic" "$name"
    ring1_checks "$SERIAL" "$nic"
    seat_checks "$SERIAL"
    busy_checks "$name" "$SERIAL"
    # /sys/pci names the device's bound driver: on a
    # translating boot the ring NIC is netd's, so `cat
    # /sys/pci/<addr>/driver` reads netd. sys_test prints it with the
    # vendor ID, which separates virtio-net (0x1af4) from e1000e
    # (0x8086).
    local want
    if [ "$nic" = e1000e ]; then
        want="\\[sys_test\\] pci .* driver netd vendor 0x8086"
    else
        want="\\[sys_test\\] pci .* driver netd vendor 0x1af4"
    fi
    if grep -aqE "$want" "$SERIAL"; then
        echo "PASS: /sys/pci reports the ring NIC's driver as netd"
    else
        grep -a "\[sys_test\]" "$SERIAL" | head -3
        echo "FAIL: /sys/pci did not report the ring NIC's driver as netd"
        rc=1
    fi
}

# trusted_checks NAME SERIAL: the boot with no IOMMU: /bin/netd owns the
# virtio-net with trusted DMA (RING1_DRIVER.md "Trusted DMA"), every run
# it is given is at its physical address and the first frame lands in one,
# and it parks, takes the seat and answers the busy-BSP window as on a
# translating boot. Sets rc=1 on any failure.
trusted_checks() {
    local name="$1" SERIAL="$2" dma addr run base pages inside=""
    if grep -aqF "[nic-dma] ring-1 owner trusted: no DMA translation on this machine; the owner is /bin/netd" "$SERIAL"; then
        echo "PASS: no translation: the NIC goes to /bin/netd with trusted DMA"
    else
        grep -a "\[nic-dma\] ring-1" "$SERIAL" | head -3
        echo "FAIL: no \"[nic-dma] ring-1 owner trusted\" on the machine without an IOMMU"
        rc=1
    fi
    if grep -aqF "[virtio-net] DMA trusted: no translation, the rings hold physical addresses" "$SERIAL"; then
        echo "PASS: netd brought the NIC up trusted, without ACCESS_PLATFORM"
    else
        grep -a "ACCESS_PLATFORM\|DMA trusted" "$SERIAL" | head -3
        echo "FAIL: netd did not bring the NIC up trusted"
        rc=1
    fi
    dma=$(grep -aoE "\[virtio-net\] device DMA: [0-9]+ bytes received into granted IOVA [0-9]+" "$SERIAL" | head -1)
    addr=$(echo "$dma" | sed -nE 's/.*granted IOVA ([0-9]+)$/\1/p')
    if [ -z "$addr" ]; then
        grep -a "device DMA" "$SERIAL" | head -3
        echo "FAIL: no device DMA into a trusted run"
        rc=1
    else
        while read -r run; do
            base=$(echo "$run" | sed -nE 's/.* trusted at phys 0x([0-9A-Fa-f]+)$/\1/p')
            pages=$(echo "$run" | sed -nE 's/.*, ([0-9]+) page\(s\) trusted.*/\1/p')
            [ -n "$base" ] && [ -n "$pages" ] || continue
            if [ "$addr" -ge $((16#$base)) ] && [ "$addr" -lt $((16#$base + pages * 4096)) ]; then
                inside="$base"
            fi
        done < <(grep -aoE "\[nic-dma\] DrvDmaAlloc: pid [0-9]+, [0-9]+ page\(s\) trusted at phys 0x[0-9A-Fa-f]+" "$SERIAL")
        if [ -n "$inside" ]; then
            echo "PASS: the NIC DMA'd a frame to physical $(printf '0x%X' "$addr"), inside netd's trusted run at 0x$inside"
        else
            echo "FAIL: the NIC's DMA at $(printf '0x%X' "$addr") is in no trusted run DrvDmaAlloc gave netd"
            rc=1
        fi
    fi
    ring1_checks "$SERIAL" virtio-net
    seat_checks "$SERIAL"
    busy_checks "$name" "$SERIAL"
}

# check NAME SERIAL: the verdicts for one boot; sets rc=1 on any failure.
# The NIC's own lines are its kind's: virtio-net's transport and queue cap,
# or the e1000e probe's BAR0 grant; every NIC-neutral check
# (DHCP, the TX burst, MSI-X, the domain, netd) holds on both.
check() {
    local name="$1" SERIAL="$2" nic
    nic=$(nic_of "$name")
    python3 "$SCRIPT_DIR/lines_whole.py" "$SERIAL" || rc=1
    echo "===== msix boot ($name) ====="
    echo "----- msix boot ($name): MSI-X and IOMMU lines -----"
    grep -aE "\[msix\]|Interrupt remapping|\[vtd\]|\[amdvi\]|ACCESS_PLATFORM|\[nic-dma\]" "$SERIAL" | head -42
    echo "----------------------------------"

    if grep -aqE "EXCEPTION|KERNEL PANIC" "$SERIAL"; then
        sed -n '/EXCEPTION/,/CR2/p' "$SERIAL" | head -20
        echo "FAIL: kernel exception during boot"
        rc=1
    fi
    pml4_free_check "$SERIAL"
    # QEMU's NVMe controller is PCI 1b36:0010.
    if grep -aiqE "\[msix\] [0-9a-f:.]+ 1b36:0010: [1-9][0-9]* vectors" "$SERIAL"; then
        echo "PASS: NVMe controller's MSI-X table found"
    else
        echo "FAIL: no MSI-X table found on the NVMe controller (1b36:0010)"
        rc=1
    fi
    if [ "$nic" = e1000e ]; then
        e1000e_checks "$SERIAL"
    else
        if grep -aq "\[virtio-net\] Transport: modern (MMIO)" "$SERIAL"; then
            echo "PASS: virtio-net is driven over the modern (MMIO) transport"
        else
            grep -a "\[virtio-net\]" "$SERIAL" | head -5
            echo "FAIL: virtio-net was not driven over the modern (MMIO) transport"
            rc=1
        fi
        if grep -aqF "[virtio-net] Queue 0: size=256 (device max 1024)" "$SERIAL"; then
            echo "PASS: virtio-net's 1024-entry RX queue was capped to 256"
        else
            echo "FAIL: virtio-net's RX queue was not capped from 1024 to 256"
            rc=1
        fi
    fi
    if grep -aqF "[dhcp] Configured!" "$SERIAL"; then
        echo "PASS: DHCP got a lease over the $nic NIC"
    else
        grep -a "\[dhcp\]\|DHCP" "$SERIAL" | head -5
        echo "FAIL: DHCP got no lease over the $nic NIC"
        rc=1
    fi
    burst=$(grep -aoE "\[net\] TX burst: sent=[0-9]+/[0-9]+ replies=[0-9]+" "$SERIAL" | tail -1)
    b_sent=$(echo "$burst" | sed -nE 's/.*sent=([0-9]+)\/.*/\1/p')
    b_total=$(echo "$burst" | sed -nE 's/.*sent=[0-9]+\/([0-9]+) .*/\1/p')
    b_replies=$(echo "$burst" | sed -nE 's/.*replies=([0-9]+)$/\1/p')
    if [ -z "$burst" ]; then
        grep -a "\[net\] TX burst" "$SERIAL" | head -3
        echo "FAIL: no TX burst result ([net] TX burst: sent=S/N replies=R)"
        rc=1
    elif [ "$b_total" -le 256 ] || [ "$b_sent" -ne "$b_total" ]; then
        echo "FAIL: TX burst sent $b_sent of $b_total frames, want all of more than 256"
        rc=1
    elif [ "$b_replies" -le 256 ]; then
        echo "FAIL: TX burst got $b_replies distinct replies to $b_sent pings, want > 256"
        rc=1
    else
        echo "PASS: TX burst sent $b_sent/$b_total frames, $b_replies distinct replies"
    fi
    case "$name" in
        e1000e-msi*) msi_checks "$SERIAL" ;;
        *)
            if grep -aq "\[msix\] $nic: MSI-X on" "$SERIAL"; then
                echo "PASS: $nic is in MSI-X mode"
            else
                echo "FAIL: $nic did not come up in MSI-X mode"
                rc=1
            fi ;;
    esac
    count=$(grep -aoE "\[msix\] $nic interrupts: [0-9]+" "$SERIAL" | tail -1 | grep -oE "[0-9]+$")
    if [ -n "$count" ] && [ "$count" -gt 0 ]; then
        echo "PASS: $nic delivered $count interrupts on its vector"
    else
        echo "FAIL: $nic MSI-X interrupt counter is ${count:-missing}, want > 0"
        rc=1
    fi
    if grep -aqE "\[msix\] nvme [^ ]+: MSI-X on" "$SERIAL"; then
        echo "PASS: NVMe is in MSI-X mode"
    else
        grep -a "\[msix\] nvme\|\[nvme\]" "$SERIAL" | head -5
        echo "FAIL: NVMe did not come up in MSI-X mode"
        rc=1
    fi
    nread=$(grep -aoE "\[msix\] nvme [^ ]+ nsid 1: LBA 32568-32767 fnv1a=[0-9]+" "$SERIAL" | head -1 | sed -nE 's/.*fnv1a=([0-9]+)$/\1/p')
    if [ -z "$nread" ]; then
        grep -a "\[msix\] nvme .* nsid" "$SERIAL" | head -3
        echo "FAIL: no NVMe read under MSI-X ([msix] nvme <serial> nsid 1: LBA 32568-32767 fnv1a=H)"
        rc=1
    elif [ "$nread" != "$want_fnv" ]; then
        echo "FAIL: NVMe read under MSI-X returned fnv1a=$nread, want fnv1a=$want_fnv"
        rc=1
    else
        echo "PASS: NVMe read LBAs 32568-32767 under MSI-X (fnv1a=$want_fnv)"
    fi
    nirq=$(grep -aoE "\[msix\] nvme interrupts: [0-9]+, commands waited: [0-9]+, completions without one: [0-9]+" "$SERIAL" | tail -1)
    n_count=$(echo "$nirq" | sed -nE 's/.*interrupts: ([0-9]+),.*/\1/p')
    n_waited=$(echo "$nirq" | sed -nE 's/.*commands waited: ([0-9]+),.*/\1/p')
    n_missed=$(echo "$nirq" | sed -nE 's/.*without one: ([0-9]+)$/\1/p')
    if [ -z "$n_count" ] || [ "$n_count" -eq 0 ]; then
        echo "FAIL: NVMe MSI-X interrupt counter is ${n_count:-missing}, want > 0"
        rc=1
    elif [ "$n_waited" -eq 0 ]; then
        echo "FAIL: no NVMe command waited for its MSI-X interrupt (polled with $n_count delivered)"
        rc=1
    elif [ "$n_missed" -ne 0 ]; then
        echo "FAIL: $n_missed NVMe completions arrived without an interrupt ($n_count delivered)"
        rc=1
    else
        echo "PASS: NVMe delivered $n_count MSI-X interrupts, $n_waited commands waited for theirs, none missed"
    fi
    # An idle sleeping wait wakes only for the watchdog and the odd other
    # interrupt; a spinning one that counts its rounds runs thousands of them.
    IDLE_HALTS_MAX=64
    n_idle=$(grep -aoE "\[msix\] nvme idle wait halted: [0-9]+" "$SERIAL" | tail -1 | sed -nE 's/.*halted: ([0-9]+)$/\1/p')
    if [ -z "$n_idle" ]; then
        echo "FAIL: no NVMe idle interrupt wait logged ([msix] nvme idle wait halted: P)"
        rc=1
    elif [ "$n_idle" -eq 0 ]; then
        echo "FAIL: NVMe idle interrupt wait never halted: it spins instead of sleeping"
        rc=1
    elif [ "$n_idle" -gt "$IDLE_HALTS_MAX" ]; then
        echo "FAIL: NVMe idle interrupt wait halted $n_idle times (> $IDLE_HALTS_MAX): it spins instead of sleeping"
        rc=1
    else
        echo "PASS: NVMe idle interrupt wait slept: halted $n_idle times in one watchdog round"
    fi
    if grep -aqE "\[virtio-blk\] Device 0 initialized \([0-9]+ MB, modern" "$SERIAL"; then
        echo "PASS: virtio-blk is driven over the modern (MMIO) transport"
    else
        grep -a "\[virtio-blk\]" "$SERIAL" | head -5
        echo "FAIL: virtio-blk was not driven over the modern (MMIO) transport"
        rc=1
    fi
    if grep -aq "\[msix\] virtio-blk: MSI-X on" "$SERIAL"; then
        echo "PASS: virtio-blk is in MSI-X mode"
    else
        grep -a "\[msix\] virtio-blk" "$SERIAL" | head -3
        echo "FAIL: virtio-blk did not come up in MSI-X mode"
        rc=1
    fi
    birq=$(grep -aoE "\[msix\] virtio-blk interrupts: [0-9]+, requests waited: [0-9]+, halted: [0-9]+, data: [A-Za-z]+" "$SERIAL" | tail -1)
    bk_count=$(echo "$birq" | sed -nE 's/.*interrupts: ([0-9]+),.*/\1/p')
    bk_waited=$(echo "$birq" | sed -nE 's/.*requests waited: ([0-9]+),.*/\1/p')
    bk_data=$(echo "$birq" | sed -nE 's/.*data: ([A-Za-z]+)$/\1/p')
    if [ -z "$birq" ]; then
        echo "FAIL: no virtio-blk MSI-X read check logged ([msix] virtio-blk interrupts: N, requests waited: W, ...)"
        rc=1
    elif [ "$bk_count" -eq 0 ]; then
        echo "FAIL: virtio-blk MSI-X interrupt counter is 0, want > 0"
        rc=1
    elif [ "$bk_waited" -eq 0 ]; then
        echo "FAIL: no virtio-blk request waited for its MSI-X interrupt (polled with $bk_count delivered)"
        rc=1
    elif [ "$bk_data" != "same" ]; then
        echo "FAIL: virtio-blk reads under MSI-X returned data: $bk_data, want the polled reads' (same)"
        rc=1
    else
        echo "PASS: virtio-blk delivered $bk_count MSI-X interrupts, $bk_waited requests waited for theirs, same data as polled"
    fi
    # QEMU's default write-back disk offers VIRTIO_BLK_F_FLUSH: the driver
    # takes it, and a VIRTIO_BLK_T_FLUSH request completes.
    if ! grep -aq "\[virtio-blk\] Device 0 caches writes; flushes them on request" "$SERIAL"; then
        grep -a "\[virtio-blk\]" "$SERIAL" | head -5
        echo "FAIL: virtio-blk did not negotiate VIRTIO_BLK_F_FLUSH"
        rc=1
    elif ! grep -aq "\[virtio-blk\] flush: ok" "$SERIAL"; then
        grep -a "\[virtio-blk\] flush" "$SERIAL" | head -3
        echo "FAIL: virtio-blk's flush request did not complete ok"
        rc=1
    else
        echo "PASS: virtio-blk negotiated VIRTIO_BLK_F_FLUSH and a flush request completed"
    fi
    if grep -aq "\[msix\] virtio-input: MSI-X on" "$SERIAL"; then
        echo "PASS: virtio-input is in MSI-X mode"
    else
        grep -a "\[msix\] virtio-input\|\[virtio-input\]" "$SERIAL" | head -3
        echo "FAIL: virtio-input did not come up in MSI-X mode"
        rc=1
    fi
    if [ "$name" = pc ]; then
        # QEMU's pc machine has no MCFG: PCI stays on port I/O, segment 0 only
        # (tools/test_irq_dest_boot.sh boots q35 through ECAM).
        if grep -aqF "[pci] no MCFG: segment 0 only, port I/O" "$SERIAL"; then
            echo "PASS: no MCFG on pc: PCI config access stays on port I/O"
        else
            grep -a "\[pci\]" "$SERIAL" | head -5
            echo "FAIL: no \"[pci] no MCFG: segment 0 only, port I/O\" on the pc machine"
            rc=1
        fi
        # No IOMMU on pc: nothing may claim DMA is translated
        if grep -aqE "\[(vtd|amdvi)\] translation on" "$SERIAL"; then
            echo "FAIL: DMA translation on on the pc machine, which has no IOMMU"
            rc=1
        fi
        # ... nor give the NIC a domain
        if grep -aqF "[nic-dma] private domain" "$SERIAL"; then
            echo "FAIL: a private NIC DMA domain on the pc machine, which has no IOMMU"
            rc=1
        fi
        trusted_checks "$name" "$SERIAL"
    elif [ "$name" = amdvi ]; then
        # The AMD machine: AMD-Vi remaps interrupts and the NIC's DMA goes
        # through its private domain; every other requester passes through
        if grep -aq "Interrupt remapping: AMD-Vi on" "$SERIAL"; then
            echo "PASS: AMD-Vi interrupt remapping is on"
        else
            grep -a "Interrupt remapping\|IVRS" "$SERIAL" | head -3
            echo "FAIL: AMD-Vi interrupt remapping did not come on"
            rc=1
        fi
        if grep -aqF "[amdvi] translation on" "$SERIAL"; then
            echo "PASS: AMD-Vi private domains are on: event log on, the NIC held"
        else
            grep -a "\[amdvi\]" "$SERIAL" | head -3
            echo "FAIL: no \"[amdvi] translation on\": the NIC's DMA was not translated"
            rc=1
        fi
        translated_checks "$name" "$SERIAL" "$nic"
    else
        # The translating boot: interrupt remapping, then TE
        # with an identity context for every requester, and the NIC's DMA
        # through it
        if grep -aq "Interrupt remapping: VT-d on" "$SERIAL"; then
            echo "PASS: VT-d interrupt remapping is on"
        else
            grep -a "Interrupt remapping\|DMAR" "$SERIAL" | head -3
            echo "FAIL: VT-d interrupt remapping did not come on"
            rc=1
        fi
        if grep -aqF "[vtd] translation on" "$SERIAL"; then
            echo "PASS: VT-d DMA translation is on: identity contexts, TE set"
        else
            grep -a "\[vtd\]" "$SERIAL" | head -3
            echo "FAIL: no \"[vtd] translation on\": DMA was not translated"
            rc=1
        fi
        translated_checks "$name" "$SERIAL" "$nic"
    fi
    if grep -aq "ALL TESTS PASSED" "$SERIAL"; then
        echo "PASS: init Tier-1 suite: ALL TESTS PASSED"
    else
        case "$boot_end" in
            stall)
                echo "FAIL: hung: serial output stopped for ${STALL}s (BOOT_STALL), ${boot_secs}s into the boot"
                last_words "$SERIAL" ;;
            cap)
                echo "FAIL: no verdict within ${CAP}s (BOOT_CAP), serial output still growing"
                last_words "$SERIAL" ;;
            verdict)
                echo "FAIL: the suite's verdict was not ALL TESTS PASSED, ${boot_secs}s into the boot"
                last_words "$SERIAL" ;;
            exited)
                echo "FAIL: QEMU exited before the suite's verdict, ${boot_secs}s into the boot"
                last_words "$SERIAL" ;;
        esac
        echo "FAIL: init's Tier-1 suite did not report ALL TESTS PASSED"
        rc=1
    fi
}

# net_shell_boot: the vtd-shell boot; rzsh drives ping,
# udp-send and udp-recv against /bin/netd (shell_session.py --net, which
# prints each check). The NIC is also on net_latency_wire.py's hub, which
# pings svcd's netd through the "netd-busy-taken" window
# ($WORK/busy-taken-NAME.json, taken_checks). Sets rc=1 on any failure.
net_shell_boot() {
    local name="$1" nic="${2:-virtio}" esp="${3:-$WORK/esp-shell}" log src ports wire wire_pid
    log="$WORK/msix-$name.log"
    echo "===== msix boot ($name): ring-3 networking ====="
    : > "$log"
    ports=$(python3 -I -c '
import socket
s = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2)]
for x in s: x.bind(("127.0.0.1", 0))
print(*(x.getsockname()[1] for x in s))')
    wire="${ports% *}:${ports#* }"
    python3 -I "$SCRIPT_DIR/net_latency_wire.py" --serial "$log" --owner netd-busy-taken \
        --listen "${ports#* }" --qemu "${ports% *}" --count "$BUSY_COUNT" --warmup 2 \
        --interval-ms 100 --ready-timeout "$TIMEOUT" > "$WORK/busy-taken-$name.json" 2>&1 &
    wire_pid=$!
    # The hostfwd's port is shell_session.py's to claim: it puts the port in
    # place of @PORT@ and holds it until the session ends. A port probed
    # here and released before QEMU bound it could go to another session's
    # bind(0) in between. The guest binds the same number.
    qemu_cmd "$name" "$esp" "$WORK/initramfs-shell.qcow2" ",hostfwd=udp:127.0.0.1:@PORT@-:@PORT@" "$nic" "$wire"
    python3 "$SCRIPT_DIR/shell_session.py" --net auto "$log" "$TIMEOUT" -- "${qemu[@]}"
    src=$?
    kill "$wire_pid" 2>/dev/null
    wait "$wire_pid" 2>/dev/null
    [ "$src" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started ($name)"
    if [ "$src" -ne 0 ]; then
        echo "----- $name serial tail -----"
        tail -c 1500 "$log" 2>/dev/null | tr -d '\r'
        echo
        echo "---------------------------------"
        rc=1
    fi
    python3 "$SCRIPT_DIR/lines_whole.py" "$log" || rc=1
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$log" 2>/dev/null; then
        sed -n '/EXCEPTION/,/CR2/p' "$log" | head -20
        echo "FAIL: kernel exception or panic on the $name boot"
        rc=1
    fi
    pml4_free_check "$log"
    # The e1000e boot's netd ran its e1000e library.
    if [ "$nic" = e1000e ]; then
        if grep -aqF "[e1000e] up: MAC published" "$log"; then
            echo "PASS: $name: netd's e1000e library drove the NIC"
        else
            echo "FAIL: $name: no \"[e1000e] up: MAC published\" from netd"
            rc=1
        fi
    fi
    # The e1000e-msi-shell boot's NIC is on MSI in the X99's APIC mode.
    case "$name" in e1000e-msi*) msi_checks "$log" ;; esac
    # This boot's own netd: the vtd boot's pid is not this one's.
    ring1_pid=$(grep -aoE "\[net-ring1\] /bin/netd pid [0-9]+ parked" "$log" | head -1 | sed -nE 's/.*pid ([0-9]+) parked.*/\1/p')
    seat_checks "$log"
    takeover_checks "$log"
    taken_checks "$name" "$log"
}

rc=0
for b in $BOOTS; do
    case "$b" in
        pc) boot pc "$WORK/msix.log"; check pc "$WORK/msix.log" ;;
        vtd) boot vtd "$WORK/msix-vtd.log"; check vtd "$WORK/msix-vtd.log" ;;
        vtd-shell) net_shell_boot vtd-shell ;;
        amdvi) boot amdvi "$WORK/msix-amdvi.log"; check amdvi "$WORK/msix-amdvi.log" ;;
        e1000e) boot e1000e "$WORK/msix-e1000e.log" e1000e; check e1000e "$WORK/msix-e1000e.log" ;;
        e1000e-shell) net_shell_boot e1000e-shell e1000e ;;
        e1000e-msi) boot e1000e-msi "$WORK/msix-e1000e-msi.log" e1000e "$WORK/esp-msi"; check e1000e-msi "$WORK/msix-e1000e-msi.log" ;;
        e1000e-msi-shell) net_shell_boot e1000e-msi-shell e1000e "$WORK/esp-msi-shell" ;;
        *) echo "FAIL: BOOTS names no boot \"$b\""; rc=1 ;;
    esac
done
exit $rc
