# suite_machine.sh: the QEMU machine a boot suite runs on.
#
# Sourced by boot_suite.sh. One boot is one machine, so every suite of a
# step has the same one:
#
#   default   KVM where it works, 2 CPUs, 2 GiB, and a COM2 with nobody on
#             it: any suite not named below
#   lx        TCG on a CPU with SVM and rdrand, 6 CPUs, 2 GiB, and a
#             storage disk of 100 requests a second: lx's guests on
#             harland's SVM backend. Suites lx and lx-alpine. With
#             LX_BACKEND=svm-kvm or vmx: KVM on the host's CPU, so the
#             guests run on real SVM or VMX; SKIP without KVM or that
#   prismd    q35 with the desktop's devices (VGA, virtio keyboard and
#             tablet, HD Audio), 4 CPUs, 2 GiB, and the QMP socket,
#             sound file and trace suite_drivers.py works by. Suite prismd
#
# suite_machine SUITES     name the machine of SUITES (A,B) in MACHINE; exit
#                          1 when they do not share one
# suite_machine_setup      set ACCEL and ACCEL_ARGS (accel.sh) and
#                          MACHINE_WORDS (kernel words) for MACHINE
# suite_machine_args WORK  set MACHINE_ARGS, QEMU's arguments but the
#                          accelerator's and the disks'; what suite_drivers.py needs goes in WORK
# suite_image SUITES WORK  set IMAGE_ARGS, the mkinitramfs.py arguments that
#                          put the files SUITES need in the image; what has
#                          to be made is made in WORK. Exit 1 on failure
#
# Needs accel.sh and os_out.sh sourced first.

LX_GUEST_DIR="$ROOT_DIR/projects/lx/guest"

machine_of() {
    case "$1" in
        lx|lx-alpine) echo lx ;;
        prismd) echo prismd ;;
        *) echo default ;;
    esac
}

suite_machine() {
    local suite one
    MACHINE=""
    for suite in ${1//,/ }; do
        one="$(machine_of "$suite")"
        if [ -n "$MACHINE" ] && [ "$one" != "$MACHINE" ]; then
            echo "FAIL: $1 are suites of two machines ($MACHINE and $one): boot them apart" >&2
            exit 1
        fi
        MACHINE="$one"
    done
}

suite_machine_setup() {
    MACHINE_WORDS=""
    case "$MACHINE" in
        lx)
            accel_lx "${LX_BACKEND:-svm}" +rdrand
            MACHINE_WORDS=vm-test
            ;;
        *) accel_setup ;;
    esac
}

suite_machine_args() {
    case "$MACHINE" in
        # smptest wants four vCPUs on four CPUs, and lx's own two more. The
        # slow storage disk's slot puts it after the disk the kernel boots from.
        lx)
            qemu-img create -q -f qcow2 "$1/storage.qcow2" 2G \
                || { echo "FAIL: the storage disk" >&2; exit 1; }
            MACHINE_ARGS=(
                -smp 6 -m 2G -device virtio-blk-pci,drive=storage,addr=0x10
                -drive "file=$1/storage.qcow2,format=qcow2,if=none,id=storage,throttling.iops-total=50"
            )
            ;;
        prismd)
            local hda
            mapfile -t hda < <(bash "$HARLAND_DIR/tools/hda_qemu.sh" a)
            [ "${#hda[@]}" -gt 0 ] || { echo "FAIL: hda_qemu.sh printed no devices" >&2; exit 1; }
            : > "$1/trace.log"
            # The GOP mode as EDID offers it: prismd draws on a 1600x900 frame.
            MACHINE_ARGS=(
                -machine q35 -smp 4 -m 2G
                -device VGA,edid=on,xres=1600,yres=900
                -device virtio-keyboard-pci,romfile= -device virtio-tablet-pci
                -audiodev "wav,id=a,path=$1/sound.wav,out.frequency=48000" "${hda[@]}"
                -trace hda_audio_overrun -D "$1/trace.log"
                -qmp "unix:$1/keys.qmp,server=on,wait=off"
            )
            ;;
        *)
            MACHINE_ARGS=(
                -smp 2 -m 2G
                -chardev null,id=debugger
                -device isa-serial,chardev=debugger,iobase=0x2f8,irq=3
            )
            ;;
    esac
}

suite_image() {
    local suite
    IMAGE_ARGS=()
    for suite in ${1//,/ }; do
        case "$suite" in
            lx) lx_image "$2" ;;
            lx-alpine) lx_alpine_image "$2" ;;
            prismd) prismd_image "$2" ;;
        esac
    done
}

# The clip, tracks, picture and note suite prismd's clients open.
prismd_image() {
    local words
    words="$(python3 "$HARLAND_DIR/tools/suite_drivers.py" prismd-image "$1")" \
        || { echo "FAIL: suite prismd's fixtures" >&2; exit 1; }
    mapfile -t -O "${#IMAGE_ARGS[@]}" IMAGE_ARGS <<<"$words"
}

# The Linux programs suite lx runs, all static and checked in, the rootfs
# archive islandinit unpacks, and the root of the hosted Ritz tests.
lx_image() {
    local g="$LX_GUEST_DIR"
    python3 "$HARLAND_DIR/tools/lx_fixtures.py" island "$g/busybox-job" "$1/island.tar.gz" \
        && python3 "$HARLAND_DIR/tools/lx_fixtures.py" hosted "$g/busybox-job" "$1/hosted" \
        || { echo "FAIL: suite lx's fixtures" >&2; exit 1; }
    IMAGE_ARGS+=(
        --file "$g/hello-musl:/test/hello-musl"
        --file "$g/busybox-musl:/test/busybox"
        --file "$g/busybox-job:/test/busybox-job"
        --file "$g/msg:/test/msg"
        --file "$g/l4test:/bin/l4test"
        --file "$g/c6test:/bin/c6test"
        --file "$g/captest:/bin/captest"
        --file "$g/smptest:/bin/smptest"
        --file "$g/ptracetest:/bin/ptracetest"
        --file "$g/gdbtest:/bin/gdbtest"
        --file "$g/avxtest:/bin/avxtest"
        --file "$1/island.tar.gz:/island.tar.gz"
        --dir "$1/hosted:/hosted"
    )
}

# Alpine's packages at /, with what l5init, l6init and l8init feed them,
# the Go programs strace follows (Docker's static CLI, terraform) and the programs gdb
# debugs, and part of Ubuntu's image at /ubuntu.
lx_alpine_image() {
    local tree="$1/alpine"
    python3 "$HARLAND_DIR/tools/alpine_tree.py" packages "$tree" \
        busybox musl python3 apk-tools zlib tcc musl-dev strace gdb >/dev/null \
        && python3 "$HARLAND_DIR/tools/alpine_tree.py" docker-static "$tree/usr/bin/docker" >/dev/null \
        && python3 "$HARLAND_DIR/tools/alpine_tree.py" terraform "$tree/usr/bin/terraform" >/dev/null \
        && python3 "$HARLAND_DIR/tools/lx_fixtures.py" alpine "$tree" "$LX_GUEST_DIR/hello-musl" "$LX_GUEST_DIR/gdbprog" \
        && python3 "$HARLAND_DIR/tools/lx_fixtures.py" ubuntu "$1/ubuntu" \
        || { echo "FAIL: the Alpine and Ubuntu trees" >&2; exit 1; }
    IMAGE_ARGS+=(--dir "$tree:/" --dir "$1/ubuntu:/ubuntu")
}
