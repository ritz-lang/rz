#!/bin/bash
# Boot Harland under OVMF on a machine with a CPU whose APIC ID is 256 and
# check where device interrupts go, without and with VT-d or AMD-Vi
# interrupt remapping.
#
# An MSI address and an I/O APIC redirection entry carry an 8-bit APIC ID
# (0xFF is broadcast): an entry written as `lapic_id() & 0xFF` would send
# APIC ID 256's interrupts to APIC ID 0, 257's to 1, and so on, and the
# keyboard (IRQ 1) and COM1 (IRQ 4) go to the BSP's APIC ID, which needn't
# be 0. arch/x86_64/irq_dest.ritz picks a CPU an interrupt message can
# reach: the CPU itself if its ID is below 255 (or
# up to 0x7FFF with KVM's extended destination ID), else the BSP, else the
# first CPU that can be reached, and the kernel logs every CPU it reroutes.
#
# The machine: q35, -smp 1,sockets=2,cores=200,maxcpus=400 and one more CPU
# cold-plugged at socket 1, core 0: the BSP is APIC ID 0 and the AP APIC ID
# 256, which only x2APIC reaches. TCG advertises no extended
# destination ID, so APIC ID 256's device interrupts must go to the BSP.
# QEMU always gives CPU 0 APIC ID 0, so a BSP that isn't APIC ID 0 can't be
# booted; projects/ritz/ritz0/test_harland_irq_dest.py covers that in
# irq_dest's logic and pins ioapic_init to the BSP's ID.
#
# The second boot ("vtd") adds -device intel-iommu,intremap=on,eim=on:
# QEMU's DMAR table lists a remapping unit, the kernel turns interrupt
# remapping on in extended interrupt mode (drivers/iommu/vtd.ritz), and
# MSI-X entries and redirection entries carry IRT handles whose entries hold
# 32-bit destinations, so APIC ID 256 is no longer rerouted. Under KVM the
# IOMMU needs kernel-irqchip=split; TCG takes it as is.
# QEMU validates each IRTE's source ID (a wrong requester ID loses the NVMe
# interrupts), but passes compatibility-format MSIs through whatever CFI
# says, so "nothing bypasses the table" is pinned at source level only
# (projects/ritz/ritz0/test_harland_vtd.py).
#
# The third boot ("amdvi") adds -device amd-iommu,intremap=on,xtsup=on
# instead (QEMU >= 9.0 for xtsup): QEMU's IVRS table lists the IOMMU and
# the I/O APIC's device ID, the kernel builds a device table whose entries
# point at per-device interrupt remapping tables, turns on 128-bit (GA)
# IRTEs with x2APIC destinations (XT) (drivers/iommu/amdvi.ritz), and
# MSI-X data and redirection-entry vectors carry the IRTE index. Same
# verdicts as vtd, with "AMD-Vi on" (projects/ritz/ritz0/test_harland_amdvi.py
# pins the formats). QEMU's I/O APIC is ID 0, which hides a wrong ID lookup, so
# tools/set_ioapic_id.py renumbers it in this guest's MADT and IVRS to 33, the
# Acer A315-24PT's: more than 4 bits. The VT-d boot keeps ID 0.
#
# Each boot passes only if:
#   - the LAPIC runs in x2APIC mode and the AP started ("(1 APs started)");
#   - the I/O APIC's IRQ 1 and IRQ 4 read back as the BSP's APIC ID
#     ("I/O APIC: IRQ 1 -> APIC ID B, IRQ 4 -> APIC ID B", B from "BSP APIC
#     ID: B");
#   - with 8-bit destinations, APIC ID 256 is logged as rerouted to the BSP,
#     with the BSP's MSI address and the reason ("[irq] APIC ID 256: device
#     interrupts -> APIC ID B (MSI addr FEE0B000): beyond the 8-bit ...");
#     with the extended destination ID, it is not rerouted at all;
#   - vtd / amdvi boot: "Interrupt remapping: VT-d on ... (EIM)" or
#     "Interrupt remapping: AMD-Vi on ... (GA, XT)", destinations
#     "interrupt remapping (32-bit APIC IDs)", APIC ID 256 not rerouted, the
#     I/O APIC's IRQ 1 and 4 remapped (IRTE 1, 4) to the BSP, and the NVMe
#     vectors set through IRTEs aimed at the BSP;
#   - vtd / amdvi boot: the AP's own NVMe I/O vector set up through
#     an IRTE aimed at APIC ID 256, and the AP's read waited for it and took
#     it ("[msix] nvme AP 256: ... waited=W, interrupted=I, IRTE h -> APIC ID
#     256", W and I > 0): the 32-bit destination end to end. And a level-
#     triggered I/O APIC pin: under AMD-Vi its entry's vector field is the
#     IRTE handle, so it needs a directed EOI; under VT-d the broadcast does;
#   - every virtio-blk request that waited for its interrupt got one
#     ("[msix] virtio-blk interrupts: N, requests waited: W", N >= W > 0). The
#     disk's vector is set before remapping is on, and AMD-Vi blocks a vector
#     left in the plain format: each wait then ends at its watchdog;
#   - amdvi boot: the kernel read I/O APIC ID 33 from the MADT ("I/O APIC at:
#     A, ID 33") and the PS/2 keyboard got its interrupt ("[i8042] keyboard
#     on IRQ 1");
#   - plain boot: a pxb-pcie expander adds a second root bus at
#     0x40 with a root port and a pci-testdev behind it. No bridge on bus 0
#     leads there, so only the root-bus scan finds it ("[pci] root bus
#     0000:40: N functions", N >= 2: the root port and the device behind it);
#   - an NVMe controller still comes up on MSI-X and its interrupts arrive
#     ("[msix] nvme interrupts: N, ... completions without one: 0", N > 0);
#   - the kernel took no exception and init's Tier-1 suite reports ALL
#     TESTS PASSED.
#
# Usage: tools/test_irq_dest_boot.sh
#        IRQ_DEST_BOOTS="plain vtd amdvi"  which boots to run (default all)
#        IRQ_DEST_CPUS=N  the machine's CPUs, 2 to 256 (default 2). Every AP is
#                       past the 8-bit IDs: APIC IDs 256 to 455, then from
#                       512. The checks on one AP are on APIC ID 256's, CPU 1,
#                       which has an NVMe queue of its own
#        ACCEL=kvm|tcg  the accelerator (default: KVM where it works, else
#                       TCG; tools/accel.sh)
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N seconds for the boot (default 240; TCG: x4)
#        KEEP_WORK=DIR  copy the serial logs (irq-dest.log, irq-dest-vtd.log,
#                       irq-dest-amdvi.log) into DIR
#        QEMU_MEM=SIZE  guest RAM (default 2G)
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
# Same packages as test_tier1_boot.sh: init's suite spawns all of them.
CPUS="${IRQ_DEST_CPUS:-2}"
# The BSP has socket 0 to itself and the APs fill the next ones, so APIC ID =
# socket << 8 | core (core IDs take 8 bits).
CORES_PER_SOCKET=200
SOCKETS=$((1 + (CPUS - 1 + CORES_PER_SOCKET - 1) / CORES_PER_SOCKET))
AP_APIC_ID=256
# The I/O APIC ID the amdvi guest's firmware tables give.
AMDVI_IOAPIC_ID=33
BOOTS="${IRQ_DEST_BOOTS:-plain vtd amdvi}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
for b in $BOOTS; do
    case "$b" in plain|vtd|amdvi) ;; *) setup_error "unknown boot in IRQ_DEST_BOOTS: $b";; esac
done

[ "$CPUS" -ge 2 ] 2>/dev/null && [ "$CPUS" -le 256 ] || setup_error "IRQ_DEST_CPUS=$CPUS: not 2 to 256 (MAX_CPUS)"
command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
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

# x2APIC on the CPU: APIC ID 256 is out of xAPIC's reach. The cold-plugged
# AP is the same model as the BSP (ACCEL_ARGS' last word, without flags).
. "$SCRIPT_DIR/accel.sh"
accel_setup Haswell-v1,+x2apic
AP_CPU="${ACCEL_ARGS[-1]%%,*}-x86_64-cpu"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-240}")

# The OS image in out/<compiler>/<profile>/, built once per
# compiler per gate by indium/tools/build_os.sh and consumed read-only here.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build


for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# A blank 16 MiB NVMe disk: the driver's MSI-X reads only need sectors.
python3 -c 'import sys; open(sys.argv[1], "wb").truncate(16 << 20)' "$WORK/nvme.img" \
    || { echo "FAIL: could not write the NVMe disk"; exit 1; }

# boot NAME SERIAL: boot the machine, NAME "vtd" / "amdvi" with that IOMMU.
# Fails, with the reason printed, if the guest never got to run.
boot() {
    local name="$1" serial="$2" machine="q35" iommu=() vars=() pxb=() gdb=() aps=() i
    for ((i = 0; i < CPUS - 1; i++)); do
        aps+=(-device "$AP_CPU,socket-id=$((1 + i / CORES_PER_SOCKET)),core-id=$((i % CORES_PER_SOCKET)),thread-id=0")
    done
    [ "$ACCEL" = kvm ] && [ "$name" != plain ] && machine="q35,kernel-irqchip=split"
    # The IOMMU first: it must exist before the PCI devices it remaps.
    [ "$name" = vtd ] && iommu=(-device intel-iommu,intremap=on,eim=on)
    [ "$name" = amdvi ] && iommu=(-device amd-iommu,intremap=on,xtsup=on)
    # Started stopped: set_ioapic_id.py runs it to the kernel's entry.
    [ "$name" = amdvi ] && gdb=(-S -gdb "unix:$WORK/gdb.sock,server=on,wait=off")
    # A second host bridge whose root bus no bridge on bus 0 leads to.
    # Last on the command line: a device without bus= goes on the newest bus.
    [ "$name" = plain ] && pxb=(-device pxb-pcie,id=pxb40,bus_nr=0x40,bus=pcie.0
        -device pcie-root-port,id=rp40,bus=pxb40,chassis=40,slot=0 -device pci-testdev,bus=rp40)
    if [ -n "$OVMF_VARS" ]; then
        cp "$OVMF_VARS" "$WORK/vars-$name.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars-$name.fd")
    fi
    : > "$serial"
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none -machine "$machine" "${ACCEL_ARGS[@]}" \
        -smp "1,sockets=$SOCKETS,cores=$CORES_PER_SOCKET,maxcpus=$((SOCKETS * CORES_PER_SOCKET))" \
        "${aps[@]}" \
        "${iommu[@]}" \
        -m "${QEMU_MEM:-2G}" -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs \
        -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        -device nvme,serial=harland-irq,drive=nvme0 \
        -drive "file=$WORK/nvme.img,format=raw,if=none,id=nvme0" \
        "${pxb[@]}" "${gdb[@]}" \
        -serial "file:$serial" >/dev/null 2>&1 &
    local pid=$!
    timed_out=1
    if [ "$name" = amdvi ] && ! python3 "$SCRIPT_DIR/set_ioapic_id.py" --gdb "$WORK/gdb.sock" \
            --kernel "$KERNEL_ELF" --id "$AMDVI_IOAPIC_ID" --timeout "$TIMEOUT"; then
        echo "FAIL: [$name] could not renumber the guest's I/O APIC"
        kill "$pid" 2>/dev/null
        wait "$pid" 2>/dev/null
        return 1
    fi
    for _ in $(seq 1 "$TIMEOUT"); do
        sleep 1
        grep -aqE "ALL TESTS PASSED|TESTS FAILED|KERNEL PANIC" "$serial" && { sleep 1; timed_out=0; break; }
        kill -0 "$pid" 2>/dev/null || { timed_out=0; break; }
    done
    kill "$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
    return 0
}

# check NAME SERIAL: the verdicts for one boot; sets rc=1 on any failure.
check() {
    local name="$1" SERIAL="$2"
    echo "----- irq-dest boot ($name): APIC and interrupt routing lines -----"
    grep -aE "LAPIC mode|Device interrupt destinations|Interrupt remapping|DMAR at|IVRS at|\[vtd\]|\[amdvi\]|I/O APIC:|BSP APIC ID|APs started|\[irq\]|\[msix\] (nvme|vector|no CPU)" "$SERIAL" | head -24
    echo "-----------------------------------------------------------"
    local P="[$name]"

    if grep -aqE "EXCEPTION|KERNEL PANIC" "$SERIAL"; then
        sed -n '/EXCEPTION/,/CR2/p' "$SERIAL" | head -20
        echo "FAIL: $P kernel exception during boot"
        rc=1
    fi
    if grep -aqF "LAPIC mode: x2APIC" "$SERIAL"; then
        echo "PASS: $P LAPIC in x2APIC mode"
    else
        echo "FAIL: $P LAPIC not in x2APIC mode (APIC ID $AP_APIC_ID needs it)"
        rc=1
    fi
    if grep -aqF "($((CPUS - 1)) APs started)" "$SERIAL"; then
        echo "PASS: $P every AP started ($((CPUS - 1)), from APIC ID $AP_APIC_ID)"
    else
        grep -aE "Boot APs|TIMEOUT|skipped" "$SERIAL" | head -5
        echo "FAIL: $P an AP did not start: no \"($((CPUS - 1)) APs started)\""
        rc=1
    fi
    local vio vio_n vio_w
    vio=$(grep -aoE "\[msix\] virtio-blk interrupts: [0-9]+, requests waited: [0-9]+" "$SERIAL" | tail -1)
    vio_n=$(echo "$vio" | sed -nE 's/.*interrupts: ([0-9]+),.*/\1/p')
    vio_w=$(echo "$vio" | sed -nE 's/.*waited: ([0-9]+)$/\1/p')
    if [ "${vio_w:-0}" -gt 0 ] && [ "$vio_n" -ge "$vio_w" ]; then
        echo "PASS: $P virtio-blk's interrupts arrive ($vio_n for $vio_w requests that waited)"
    else
        echo "FAIL: $P virtio-blk lost interrupts: ${vio:-no \"[msix] virtio-blk interrupts: N, requests waited: W\"}"
        rc=1
    fi
    local bsp route irq1 irq4 want want_addr nirq n_count n_missed
    bsp=$(grep -aoE "BSP APIC ID: [0-9]+" "$SERIAL" | head -1 | grep -oE "[0-9]+$")
    route=$(grep -aoE "I/O APIC: IRQ 1 -> APIC ID [0-9]+, IRQ 4 -> APIC ID [0-9]+" "$SERIAL" | head -1)
    irq1=$(echo "$route" | sed -nE 's/.*IRQ 1 -> APIC ID ([0-9]+),.*/\1/p')
    irq4=$(echo "$route" | sed -nE 's/.*IRQ 4 -> APIC ID ([0-9]+)$/\1/p')
    if [ -z "$bsp" ]; then
        echo "FAIL: $P no \"BSP APIC ID: N\" in the log"
        rc=1
    elif [ -z "$route" ]; then
        echo "FAIL: $P no I/O APIC routing read back (I/O APIC: IRQ 1 -> APIC ID N, IRQ 4 -> APIC ID N)"
        rc=1
    elif [ "$irq1" != "$bsp" ] || [ "$irq4" != "$bsp" ]; then
        echo "FAIL: $P I/O APIC sends IRQ 1 to APIC ID $irq1 and IRQ 4 to $irq4, not to the BSP ($bsp)"
        rc=1
    else
        echo "PASS: $P I/O APIC sends IRQ 1 and IRQ 4 to the BSP (APIC ID $bsp)"
    fi
    if [ "$name" != plain ]; then
        local ir_on ir_what
        if [ "$name" = vtd ]; then
            ir_on="Interrupt remapping: VT-d on, [0-9]+ unit\(s\), table at [0-9A-Fa-fx]+, 32-bit x2APIC destinations \(EIM\)"
            ir_what="VT-d interrupt remapping on with 32-bit destinations (EIM)"
        else
            ir_on="Interrupt remapping: AMD-Vi on, [0-9]+ unit\(s\), device table at [0-9A-Fa-fx]+, 32-bit x2APIC destinations \(GA, XT\)"
            ir_what="AMD-Vi interrupt remapping on with 32-bit destinations (GA, XT)"
        fi
        if grep -aqE "$ir_on" "$SERIAL"; then
            echo "PASS: $P $ir_what"
        else
            grep -aE "Interrupt remapping|DMAR|IVRS|\[vtd\]|\[amdvi\]" "$SERIAL" | head -5
            echo "FAIL: $P interrupt remapping is not on with 32-bit destinations"
            rc=1
        fi
        if ! grep -aqF "Device interrupt destinations: interrupt remapping (32-bit APIC IDs)" "$SERIAL"; then
            echo "FAIL: $P device interrupt destinations are not 32-bit through remapping"
            rc=1
        elif grep -aqF "[irq] APIC ID $AP_APIC_ID:" "$SERIAL"; then
            echo "FAIL: $P APIC ID $AP_APIC_ID was rerouted though interrupt remapping reaches it"
            rc=1
        else
            echo "PASS: $P APIC ID $AP_APIC_ID takes its own device interrupts (interrupt remapping)"
        fi
        if [ -n "$route" ] && grep -aqF "$route (remapped: IRTE 1, 4)" "$SERIAL"; then
            echo "PASS: $P I/O APIC IRQ 1 and IRQ 4 go through IRTEs 1 and 4"
        else
            echo "FAIL: $P I/O APIC IRQ 1 and IRQ 4 are not in the remappable format (no \"(remapped: IRTE 1, 4)\")"
            rc=1
        fi
        # "MSI-X on, vectors admin=A io=I (IRTE a, i -> APIC ID d, d)":
        # the table entries read back as remappable, IRTEs 128 + vector,
        # each aimed at the BSP.
        local m want_irte
        m=$(grep -aoE "\[msix\] nvme [^ ]+: MSI-X on, vectors admin=[0-9]+ io=[0-9]+ \(IRTE [0-9]+, [0-9]+ -> APIC ID [0-9]+, [0-9]+\)" "$SERIAL" | head -1)
        local va vi
        va=$(echo "$m" | sed -nE 's/.*admin=([0-9]+) io=.*/\1/p')
        vi=$(echo "$m" | sed -nE 's/.* io=([0-9]+) .*/\1/p')
        want_irte="(IRTE $((128 + (${va:-0} & 127))), $((128 + (${vi:-0} & 127))) -> APIC ID $bsp, $bsp)"
        if [ -z "$m" ]; then
            echo "FAIL: $P NVMe MSI-X entries are not in the remappable format (no \"(IRTE a, i -> APIC ID ...)\")"
            rc=1
        elif [ "${m##*vectors admin=$va io=$vi }" != "$want_irte" ]; then
            echo "FAIL: $P NVMe MSI-X entries: \"${m##*io=$vi }\", want \"$want_irte\""
            rc=1
        else
            echo "PASS: $P NVMe MSI-X vectors $va and $vi go through IRTEs to the BSP $want_irte"
        fi
        # The AP's own I/O vector goes through an IRTE aimed at APIC
        # ID 256 (the 32-bit destination), and the AP's read waited for and
        # took that interrupt (nvme_ap_probe):
        # "[msix] nvme AP 256: ... waited=W, interrupted=I, IRTE h -> APIC ID d".
        local ap ap_w ap_i ap_d
        ap=$(grep -aoE "\[msix\] nvme AP $AP_APIC_ID: nsid [0-9]+: LBA [0-9]+-[0-9]+ fnv1a=[0-9]+, waited=[0-9]+, interrupted=[0-9]+(, IRTE [0-9]+ -> APIC ID [0-9]+)?" "$SERIAL" | tail -1)
        ap_w=$(echo "$ap" | sed -nE 's/.*waited=([0-9]+),.*/\1/p')
        ap_i=$(echo "$ap" | sed -nE 's/.*interrupted=([0-9]+).*/\1/p')
        ap_d=$(echo "$ap" | sed -nE 's/.*, IRTE [0-9]+ -> APIC ID ([0-9]+)$/\1/p')
        if [ -z "$ap" ]; then
            grep -a "nvme AP\|\[apcall\]" "$SERIAL" | head -3
            echo "FAIL: $P no NVMe read on APIC ID $AP_APIC_ID ([msix] nvme AP $AP_APIC_ID: ... waited=W, interrupted=I, IRTE h -> APIC ID d)"
            rc=1
        elif [ -z "$ap_d" ]; then
            echo "FAIL: $P APIC ID $AP_APIC_ID's NVMe vector was not set up through an IRTE: \"$ap\""
            rc=1
        elif [ "$ap_d" != "$AP_APIC_ID" ]; then
            echo "FAIL: $P APIC ID $AP_APIC_ID's NVMe vector: IRTE aimed at APIC ID $ap_d, want $AP_APIC_ID"
            rc=1
        elif [ "$ap_w" -eq 0 ] || [ "$ap_i" -eq 0 ]; then
            echo "FAIL: $P APIC ID $AP_APIC_ID's NVMe read did not take its interrupt (waited=$ap_w, interrupted=$ap_i)"
            rc=1
        else
            echo "PASS: $P APIC ID $AP_APIC_ID's NVMe vector goes through an IRTE aimed at it, and fired there ($ap_i interrupt(s))"
        fi
        # A level-triggered pin. Under AMD-Vi the entry's vector field
        # is the IRTE handle, so the LAPIC's EOI broadcast can't match it
        # and the I/O APIC's EOI register must be written ("directed"); VT-d
        # keeps the vector there ("broadcast").
        local lvl want_eoi=broadcast
        [ "$name" = amdvi ] && want_eoi=directed
        lvl=$(grep -aoE "I/O APIC: level pin [0-9]+: entry vector [0-9]+ for vector [0-9]+, (directed|broadcast) EOI" "$SERIAL" | head -1)
        if [ -z "$lvl" ]; then
            grep -a "I/O APIC" "$SERIAL" | head -4
            echo "FAIL: $P no level pin set up (I/O APIC: level pin P: entry vector E for vector V, ... EOI)"
            rc=1
        elif [ "${lvl% EOI}" = "${lvl%, *}, $want_eoi" ]; then
            echo "PASS: $P level-triggered pin: ${lvl#I/O APIC: }"
        else
            echo "FAIL: $P level-triggered pin: \"$lvl\", want $want_eoi EOI"
            rc=1
        fi
        if [ "$name" = amdvi ]; then
            if grep -aqE "I/O APIC at: [0-9A-F]+, ID $AMDVI_IOAPIC_ID\b" "$SERIAL"; then
                echo "PASS: $P the kernel took I/O APIC ID $AMDVI_IOAPIC_ID from the MADT"
            else
                grep -a "I/O APIC at:" "$SERIAL" | head -1
                echo "FAIL: $P the kernel did not read I/O APIC ID $AMDVI_IOAPIC_ID (no \"I/O APIC at: A, ID $AMDVI_IOAPIC_ID\")"
                rc=1
            fi
            if grep -aqF "[i8042] keyboard on IRQ 1 " "$SERIAL"; then
                echo "PASS: $P the PS/2 keyboard's IRQ 1 is routed"
            else
                grep -aF "[i8042]" "$SERIAL" | head -3
                echo "FAIL: $P the PS/2 keyboard has no interrupt (no \"[i8042] keyboard on IRQ 1\")"
                rc=1
            fi
        fi
    elif grep -aqF "Device interrupt destinations: extended destination ID" "$SERIAL"; then
        if grep -aqF "[irq] APIC ID $AP_APIC_ID:" "$SERIAL"; then
            echo "FAIL: $P APIC ID $AP_APIC_ID was rerouted though the extended destination ID reaches it"
            rc=1
        else
            echo "PASS: $P APIC ID $AP_APIC_ID takes its own device interrupts (extended destination ID)"
        fi
    elif [ -n "$bsp" ]; then
        want_addr=$(printf '%X' $((0xFEE00000 | ((bsp & 0xFF) << 12))))
        want="[irq] APIC ID $AP_APIC_ID: device interrupts -> APIC ID $bsp (MSI addr $want_addr): beyond the 8-bit"
        if grep -aqF "$want" "$SERIAL"; then
            echo "PASS: $P APIC ID $AP_APIC_ID's device interrupts go to the BSP (APIC ID $bsp, MSI addr $want_addr)"
        else
            grep -a "\[irq\]" "$SERIAL" | head -5
            echo "FAIL: $P no \"$want ...\" in the log"
            rc=1
        fi
    fi
    nirq=$(grep -aoE "\[msix\] nvme interrupts: [0-9]+, commands waited: [0-9]+, completions without one: [0-9]+" "$SERIAL" | tail -1)
    n_count=$(echo "$nirq" | sed -nE 's/.*interrupts: ([0-9]+),.*/\1/p')
    n_missed=$(echo "$nirq" | sed -nE 's/.*without one: ([0-9]+)$/\1/p')
    if ! grep -aqE "\[msix\] nvme [^ ]+: MSI-X on" "$SERIAL"; then
        echo "FAIL: $P NVMe did not come up in MSI-X mode"
        rc=1
    elif [ -z "$n_count" ] || [ "$n_count" -eq 0 ]; then
        echo "FAIL: $P NVMe MSI-X interrupt counter is ${n_count:-missing}, want > 0"
        rc=1
    elif [ "$n_missed" -ne 0 ]; then
        echo "FAIL: $P $n_missed NVMe completions arrived without an interrupt ($n_count delivered)"
        rc=1
    else
        echo "PASS: $P NVMe delivered $n_count MSI-X interrupts, none missed"
    fi
    # q35 has an MCFG: config access moves to ECAM once segment 0 reads the
    # same through it as through port I/O; the MSI-X set-up
    # above then ran over ECAM.
    local ecam
    ecam=$(grep -aoE "\[pci\] ECAM matches port I/O on segment 0 \([0-9]+ functions\)" "$SERIAL" | head -1 | grep -oE "[0-9]+ functions")
    if ! grep -aiqE "\[pci\] MCFG segment 0000 buses 00-ff ECAM" "$SERIAL"; then
        grep -a "\[pci\]" "$SERIAL" | head -5
        echo "FAIL: $P no MCFG entry for segment 0 logged ([pci] MCFG segment 0000 buses 00-ff ECAM ...)"
        rc=1
    elif [ -z "$ecam" ] || [ "${ecam%% *}" -eq 0 ]; then
        grep -a "\[pci\]" "$SERIAL" | head -5
        echo "FAIL: $P ECAM not checked against port I/O on segment 0 (want \"[pci] ECAM matches port I/O on segment 0 (N functions)\", N > 0)"
        rc=1
    else
        echo "PASS: $P PCI config access through ECAM, matching port I/O on segment 0 ($ecam)"
    fi
    if [ "$name" = plain ]; then
        local root
        root=$(grep -aoE "\[pci\] root bus 0000:40: [0-9]+ functions" "$SERIAL" | head -1 | grep -oE "[0-9]+ functions")
        if [ -z "$root" ] || [ "${root%% *}" -lt 2 ]; then
            grep -a "\[pci\]" "$SERIAL" | head -8
            echo "FAIL: $P pxb-pcie root bus not enumerated (want \"[pci] root bus 0000:40: N functions\", N >= 2)"
            rc=1
        else
            echo "PASS: $P second host bridge's root bus 0000:40 enumerated ($root)"
        fi
    fi
    if grep -aq "ALL TESTS PASSED" "$SERIAL"; then
        echo "PASS: $P init Tier-1 suite: ALL TESTS PASSED"
    else
        [ "$timed_out" = 1 ] && echo "FAIL: $P no verdict within ${TIMEOUT}s (BOOT_TIMEOUT)"
        echo "FAIL: $P init's Tier-1 suite did not report ALL TESTS PASSED"
        rc=1
    fi
}

rc=0
for b in $BOOTS; do
    log="$WORK/irq-dest.log"
    [ "$b" != plain ] && log="$WORK/irq-dest-$b.log"
    if boot "$b" "$log"; then
        check "$b" "$log"
    else
        rc=1
    fi
done
exit $rc
