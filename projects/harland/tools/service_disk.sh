# Sourced by test_blk_assign_boot.sh and test_blockdrv_boot.sh: the disk they
# leave for a service, by what drives it.
#
#   DISK=virtio   a virtio-blk disk (the default)
#   DISK=nvme     QEMU's NVMe controller, one namespace
#   DISK=ahci     QEMU's ICH9 AHCI HBA, a disk on its port 0
#
# service_disk_args DRIVE [VIRTIO_OPTIONS]: SERVICE_DISK_ARGS, the QEMU
# options that put drive DRIVE at 00:09.0.

DISK="${DISK:-virtio}"
# Where QEMU puts the disk: the service manifests name it.
DISK_ADDRESS="00:09.0"
# drivers/service_disk.ritz DiskKind.name, and the requests the driver has in
# flight at once.
case "$DISK" in
    virtio) DISK_KIND=virtio-blk DISK_DEPTH=60 ;;
    nvme) DISK_KIND=nvme DISK_DEPTH=60 ;;
    ahci) DISK_KIND=ahci DISK_DEPTH=32 ;;
    *) echo "SETUP ERROR: DISK=$DISK is none of virtio, nvme and ahci" >&2; exit 3 ;;
esac

service_disk_args() {
    case "$DISK" in
        virtio) SERVICE_DISK_ARGS=(
            -device "virtio-blk-pci,drive=$1,addr=09.0,disable-legacy=on${2:+,$2}") ;;
        nvme) SERVICE_DISK_ARGS=(-device "nvme,drive=$1,serial=service,addr=09.0") ;;
        ahci) SERVICE_DISK_ARGS=(
            -device "ich9-ahci,id=service_hba,addr=09.0"
            -device "ide-hd,drive=$1,bus=service_hba.0") ;;
    esac
}
