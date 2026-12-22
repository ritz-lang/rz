#!/bin/bash
# Venus smoke with a Linux guest: boots the host's own kernel under QEMU with
# virtio-gpu-gl-pci (venus=on, blob=on, hostmem=1G) and egl-headless on one
# host render node. It runs `vulkaninfo --summary` and `vkcube --c 300` in the
# guest through Mesa's Venus ICD, once per host Vulkan driver. docs/GPU.md,
# "Venus Linux-guest smoke", has the results and what they mean for Harland.
#
# The guest is a busybox initramfs. It loads 9p and virtio-gpu from the host's
# modules, mounts the host's /usr and /etc read-only over virtio-9p, and runs
# the host's binaries in a chroot on a tmpfs. vkcube presents through XCB to
# an Xorg (modesetting, glamor on virgl) on the guest's virtio-gpu, and ffmpeg
# grabs one frame of the X screen 2 s into the run.
#
# Each host runs vkcube twice: with Mesa's defaults, then with
# VN_PERF=no_fence_feedback. Under NVIDIA 580 the guest never sees the fence
# feedback the host writes into host-visible memory, so the first run hangs
# until its timeout.
#
# With MODE=features the guest skips Xorg and vkcube and writes
# `vulkaninfo --json` for the Venus device to OUT_DIR/venus-<host>.json, and
# the host's own profile of the same driver goes to OUT_DIR/host-<host>.json:
# the input of tools/venus_gaps.py (harland/docs/VENUS_FEATURES.md).
#
# Usage: tools/venus_linux_smoke.sh [OUT_DIR]
#        OUT_DIR   serial logs, guest logs and screenshots
#                  (default: out/venus-linux-smoke)
#        MODE=smoke|features  what the guest runs (default smoke)
#        HOSTS="anv nvidia"   the host drivers to run on: anv pins
#                  renderD128 (Intel), nvidia renderD129; set RENDER_anv /
#                  RENDER_nvidia to override a node
#        CUBE_TIMEOUT=N  seconds one vkcube run may take (default 60)
#
# Host needs: KVM, a readable /boot/vmlinuz-$(uname -r) and its modules,
# /dev/udmabuf, virgl-server, QEMU 10.2 or later with the OpenGL modules,
# mesa-vulkan-drivers (the guest's virtio_icd.json), vulkan-tools, Xorg and
# ffmpeg. Guest RAM is 2G plus the 1G hostmem window. The RAM is not
# memfd-backed: QEMU 10.2.1 segfaults with memfd RAM when a blob is freed.
#
# Exit: 0 every host passed vulkaninfo and a vkcube run (the default run, or
# the no_fence_feedback one), or under MODE=features wrote its profile; 1 a
# host failed; 3 SETUP ERROR.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$(dirname "$(dirname "$SCRIPT_DIR")")")"
# The workspace QEMU wrappers (the qemu_epoll shim); the launch stays on KVM.
. "$ROOT_DIR/projects/harland/tools/accel.sh"
OUT="$(realpath -m "${1:-$ROOT_DIR/out/venus-linux-smoke}")"
HOSTS="${HOSTS:-anv nvidia}"
CUBE_TIMEOUT="${CUBE_TIMEOUT:-60}"
MODE="${MODE:-smoke}"
case "$MODE" in smoke|features) ;; *) echo "SETUP ERROR: MODE=$MODE (smoke, features)" >&2; exit 3;; esac
KREL="$(uname -r)"
KERNEL="/boot/vmlinuz-$KREL"
MODS="/lib/modules/$KREL/kernel"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

for tool in qemu-system-x86_64 zstd cpio gzip busybox; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
[ -r "$KERNEL" ] || setup_error "$KERNEL is not readable"
[ -w /dev/kvm ] || setup_error "/dev/kvm is not writable"
[ -e /dev/udmabuf ] || setup_error "/dev/udmabuf missing"
[ -x /usr/libexec/virgl_render_server ] || setup_error "virgl_render_server missing (virgl-server)"
for f in /usr/share/vulkan/icd.d/virtio_icd.json /usr/bin/vulkaninfo /usr/bin/vkcube \
         /usr/lib/xorg/Xorg /usr/bin/xdpyinfo /usr/bin/ffmpeg; do
    [ -e "$f" ] || setup_error "$f missing"
done

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT" "$WORK"/ir/{bin,mods,proc,sys,dev}

# The modules the guest loads before its root exists, in load order.
GUEST_MODS="fs/netfs/netfs net/9p/9pnet net/9p/9pnet_virtio fs/9p/9p
            drivers/virtio/virtio_dma_buf drivers/gpu/drm/virtio/virtio-gpu"
for m in $GUEST_MODS; do
    zstd -qdf "$MODS/$m.ko.zst" -o "$WORK/ir/mods/$(basename "$m").ko" \
        || setup_error "module $m not found under $MODS"
done
cp "$(command -v busybox)" "$WORK/ir/bin/busybox"

cat > "$WORK/ir/init" <<'EOF'
#!/bin/busybox sh
/bin/busybox --install -s /bin
mount -t proc proc /proc; mount -t sysfs sys /sys; mount -t devtmpfs dev /dev
for m in netfs 9pnet 9pnet_virtio 9p virtio_dma_buf virtio-gpu; do
    insmod /mods/$m.ko || echo "insmod $m failed"
done
R=/newroot
mkdir -p $R; mount -t tmpfs -o size=512m root $R
mkdir -p $R/usr $R/etc $R/out $R/proc $R/sys $R/dev $R/tmp $R/run $R/root
for d in bin sbin lib lib64; do ln -s usr/$d $R/$d; done
O=trans=virtio,version=9p2000.L,msize=512000,cache=loose
mount -t 9p -o ro,$O usr $R/usr
mount -t 9p -o ro,$O etc $R/etc
mount -t 9p -o $O out $R/out
mount -t proc proc $R/proc; mount -t sysfs sys $R/sys; mount -o bind /dev $R/dev
chroot $R /bin/bash /out/guest.sh
echo "GUEST-DONE rc=$?"
sync; poweroff -f
EOF
chmod +x "$WORK/ir/init"
(cd "$WORK/ir" && find . | cpio -o -H newc --quiet | gzip -1) > "$WORK/initramfs.gz"

# The guest's half, run in the chroot; the out share carries it in and the
# results back.
cat > "$OUT/guest.sh" <<EOF
CUBE_TIMEOUT=$CUBE_TIMEOUT
MODE=$MODE
EOF
cat >> "$OUT/guest.sh" <<'EOF'
export HOME=/root XDG_RUNTIME_DIR=/tmp PATH=/usr/bin:/usr/sbin
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/virtio_icd.json
TAG=$(sed -n 's/.*venus_host=\([a-z0-9]*\).*/\1/p' /proc/cmdline)
exec > "/out/guest-$TAG.log" 2>&1
mkdir -p /var/log /var/lib/xkb /tmp/.X11-unix; chmod 1777 /tmp /tmp/.X11-unix
echo "== virtio-gpu"
dmesg | grep -E '\[drm\] (features|cap set|Host memory)'
echo "== vulkaninfo --summary"
vulkaninfo --summary 2>&1 | sed -n '/^Devices:/,$p'
echo "RESULT vulkaninfo rc=${PIPESTATUS[0]}"
if [ "$MODE" = features ]; then
    rm -f "/out/venus-$TAG.json"
    vulkaninfo --json=0 -o "/out/venus-$TAG.json" >/dev/null
    echo "RESULT features rc=$?"
    exit 0
fi
/usr/lib/xorg/Xorg :0 -nolisten tcp -noreset -novtswitch -sharevts \
    -logfile /var/log/Xorg.0.log >/var/log/xorg.out 2>&1 &
for i in $(seq 50); do xdpyinfo -display :0 >/dev/null 2>&1 && break; sleep 0.2; done
export DISPLAY=:0
# cube LABEL [VAR=VALUE...]: 300 frames, and one screenshot 2 s in.
cube() {
    local label=$1; shift
    local t0=$(date +%s%N)
    env "$@" timeout "$CUBE_TIMEOUT" vkcube --wsi xcb --c 300 &
    local pid=$!
    sleep 2
    ffmpeg -loglevel error -y -f x11grab -video_size 1280x800 -i :0 -frames:v 1 \
        "/out/cube-$TAG-$label.png"
    wait $pid; local rc=$?
    echo "RESULT vkcube-$label rc=$rc ms=$(( ($(date +%s%N) - t0) / 1000000 ))"
}
echo "== vkcube --c 300"
cube default
cube no-fence-feedback VN_PERF=no_fence_feedback
EOF

FAIL=0
for host in $HOSTS; do
    case "$host" in
        anv)    rn_default=/dev/dri/renderD128; select='*intel*';;
        nvidia) rn_default=/dev/dri/renderD129; select='*nvidia*';;
        *) setup_error "unknown host driver '$host' (anv, nvidia)";;
    esac
    rn_var="RENDER_$host"; rn="${!rn_var:-$rn_default}"
    [ -r "$rn" ] || setup_error "$rn is not readable"
    rm -f "$OUT/guest-$host.log" "$OUT"/cube-"$host"-*.png "$OUT/venus-$host.json"
    if [ "$MODE" = features ]; then
        # The host driver behind the device, for venus_gaps.py's blame.
        VK_LOADER_DRIVERS_SELECT="$select" vulkaninfo --json=0 -o "$OUT/host-$host.json" >/dev/null 2>&1 \
            || setup_error "host vulkaninfo --json failed for $host"
    fi
    echo "== $host: $rn, VK_LOADER_DRIVERS_SELECT=$select"
    # VK_LOADER_DRIVERS_SELECT reaches virgl_render_server, which QEMU starts.
    VK_LOADER_DRIVERS_SELECT="$select" timeout $((CUBE_TIMEOUT * 2 + 180)) \
    qemu-system-x86_64 -audio none -machine q35,accel=kvm -cpu host -smp 4 -m 2G \
        -display egl-headless,rendernode="$rn" \
        -device virtio-gpu-gl-pci,blob=on,hostmem=1G,venus=on \
        -kernel "$KERNEL" -initrd "$WORK/initramfs.gz" \
        -append "console=ttyS0 quiet loglevel=4 venus_host=$host" \
        -fsdev local,id=usr,path=/usr,readonly=on,security_model=none \
        -device virtio-9p-pci,fsdev=usr,mount_tag=usr \
        -fsdev local,id=etc,path=/etc,readonly=on,security_model=none \
        -device virtio-9p-pci,fsdev=etc,mount_tag=etc \
        -fsdev local,id=out,path="$OUT",security_model=none \
        -device virtio-9p-pci,fsdev=out,mount_tag=out \
        -serial stdio -monitor none -nodefaults -no-reboot \
        > "$OUT/serial-$host.log" 2>&1
    qemu_rc=$?
    log="$OUT/guest-$host.log"
    grep -E 'deviceName|^RESULT' "$log" 2>/dev/null | sed 's/^/   /'
    if [ "$qemu_rc" -ne 0 ]; then
        echo "FAIL $host: qemu exited $qemu_rc ($OUT/serial-$host.log)"; FAIL=1
    elif ! grep -q 'RESULT vulkaninfo rc=0' "$log"; then
        echo "FAIL $host: vulkaninfo"; FAIL=1
    elif [ "$MODE" = features ]; then
        if grep -q 'RESULT features rc=0' "$log" && [ -s "$OUT/venus-$host.json" ]; then
            echo "PASS $host: $OUT/venus-$host.json"
        else
            echo "FAIL $host: vulkaninfo --json"; FAIL=1
        fi
    elif ! grep -qE 'RESULT vkcube-[a-z-]+ rc=0 ' "$log"; then
        echo "FAIL $host: vkcube, with and without fence feedback"; FAIL=1
    else
        echo "PASS $host"
    fi
done
exit "$FAIL"
