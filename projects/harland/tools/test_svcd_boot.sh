#!/bin/bash
# Boot Harland in mode=services: init starts svcd, the service supervisor
# (docs/SUPERVISOR.md), which reads the manifests in /etc/services
# (projects/harland/svc/test/fixtures/services) and starts each service in a job
# of its own with exactly the capabilities its manifest lists.
#
# The supervised service is /test/svc_probe, whose manifest grants the
# filesystem and nothing else. It prints its job and its capabilities,
# tries to make a channel, reach the resolver, start a program and submit a
# GPU command, and prints each refusal; its first run then crashes. The
# checks:
#
#   - each run of the probe holds exactly the manifest's one capability
#     (NAMESPACE, read/write/create/list plus the seed's GRANT), and both
#     runs hold the same, each in a different job;
#   - each run is refused all four things its manifest does not grant: a
#     service holds no GPU, which only a user session inherits;
#   - each run is a marked service, as the manifest's `cpu = "service"` asks,
#     and homed off the boot CPU;
#   - svcd saw the crash and restarted the probe after 250 ms;
#   - a manifest asking for a device capability (IRQ) is refused, by name.
#
# Beside it run the order_probe services, a chain by `requires` whose
# manifests are read in the wrong order: order_top, order_mid, order_base.
#
#   - they start base, mid, top, and the base's crash restarts it alone;
#   - `svc stop order_base` stops top, mid, base, and leaves order_check,
#     which only comes after them, running;
#   - `svc restart order_top` then starts base, mid, top again;
#   - a cycle, a missing service and a service requiring one that can't
#     start are each named, and never started.
#
# And the health_probe services, each with a control page:
#
#   - health_well says Ready, so svcd makes it ready, and answers every
#     Ping, so it is never ended;
#   - health_mute never says Ready: each run is ended after its 500 ms
#     health_ms as a crash and restarted, until the sixth crash fails it;
#   - health_deaf says Ready and then stops answering Pings: three
#     unanswered in a row end each run the same way, until it is failed.
#
# And verb_check asks for the other verbs, reading back what each did:
#
#   - verb_off and verb_off_want are disabled, so the boot starts neither; a
#     start of verb_off starts both and is answered once it is ready;
#   - `svc disable --now` stops it and leaves a record in /var/etc, which
#     `svc list`, `svc status` and `svc enable` each see or change;
#   - a stop of health_drain waits for its Drained, and one of health_stuck,
#     which never drains, for its drain_ms;
#   - a verb without its right is refused, naming the right.
#
# And the log_probe services, each with a log of its own that log_check reads
# with svc, in two boots of one storage disk:
#
#   - log_alpha's and log_beta's logs have their own stdout and stderr and
#     nothing of the other's; `-n 1` gives one line; `-f` gives new ones;
#   - `svc logs svcd` has svcd's own lines;
#   - log_crasher's status has its crash, how it exited and its last words,
#     after the restart;
#   - svcstore moves the logs to the disk, and the second boot reads both
#     boots' lines.
#
#   bash projects/harland/tools/test_svcd_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial log there
#   COMPILER=ritz1 ...        which OS image (default ritz1_bootstrap)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$HARLAND_DIR/svc/test/fixtures/services"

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
. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_TEST/svc_probe.elf" \
         "$INITRAMFS_BIN/svc.elf" "$INITRAMFS_TEST/order_probe.elf" \
         "$INITRAMFS_TEST/health_probe.elf" "$INITRAMFS_TEST/log_probe.elf" \
         "$INITRAMFS_BIN/svclog.elf" "$INITRAMFS_BIN/svcstore.elf" \
         "$INITRAMFS_TEST/hello.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --services "$MANIFESTS" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "-- mode=services" > "$WORK/esp/harland/cmdline"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

qemu-img create -q -f raw "$WORK/storage.raw" 256M || { echo "FAIL: qemu-img create failed"; exit 1; }

# boot NAME PATTERN...: boot until a line of the serial log matches each
# PATTERN, for QEMU to exit early, or for the boot cap: mode=services never
# powers off. The log is left in $WORK/NAME.clean.log.
boot() {
    local name="$1" serial="$WORK/$1.log" waited=0 pattern left
    shift
    : >"$serial"
    qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs \
        -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        -device virtio-blk-pci,drive=storage \
        -drive "file=$WORK/storage.raw,format=raw,if=none,id=storage" \
        -serial "file:$serial" >"$WORK/qemu-$name.log" 2>&1 &
    QEMU_PID=$!
    while kill -0 "$QEMU_PID" 2>/dev/null; do
        left=0
        for pattern in "$@"; do grep -aqE "$pattern" "$serial" || left=1; done
        [ "$left" -eq 0 ] && break
        grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$serial" && break
        [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: the probes did not finish within ${TIMEOUT}s"; break; }
        sleep 1
        waited=$((waited + 1))
    done
    # One more poll interval, so the steady run's refusals are on the log, and
    # svcstore's sync is done.
    sleep 6
    kill "$QEMU_PID" 2>/dev/null
    wait "$QEMU_PID" 2>/dev/null
    QEMU_PID=""
    tr -d '\r' <"$serial" >"$WORK/$name.clean.log"
}

echo "=== Boot 1: mode=services, svcd supervising the probes"
boot serial '^\[svc_probe\] steady' '^\[order_probe\] checked' '^\[order_probe\] verbs checked' \
    '^\[log_probe\] checked' \
    '^\[svcd\] health_mute failed' '^\[svcd\] health_deaf failed'
echo "=== Boot 2: the same storage disk"
boot again '^\[log_probe\] checked'
LOG="$WORK/serial.clean.log"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0

has "[init] svcd started" || fail "init did not start svcd"
has '[svcd] refused bad_irq.toml: kind `irq` is never grantable' \
    || fail "the IRQ manifest was not refused by name"
has "[svcd] started bad_irq" && fail "the IRQ manifest's service was started"

# Each probe run: "[svc_probe] job J caps T:R ...".
mapfile -t runs < <(grep -a "^\[svc_probe\] job " "$LOG")
if [ "${#runs[@]}" -lt 2 ]; then
    fail "the probe ran ${#runs[@]} time(s), not twice"
else
    first_job=$(sed -n 's/^\[svc_probe\] job \([0-9]*\) caps.*/\1/p' <<<"${runs[0]}")
    second_job=$(sed -n 's/^\[svc_probe\] job \([0-9]*\) caps.*/\1/p' <<<"${runs[1]}")
    first_caps="${runs[0]#*caps}"
    second_caps="${runs[1]#*caps}"
    # NAMESPACE (7) with read 1 + write 2 + create 512 + list 2048, and the
    # GRANT (8) every seed carries: 2571. Nothing ambient.
    [ "$first_caps" = " 7:2571" ] || fail "the first run holds '$first_caps', not exactly the manifest's NAMESPACE (' 7:2571')"
    [ "$first_caps" = "$second_caps" ] || fail "the restart holds '$second_caps', not the first run's '$first_caps'"
    [ -n "$first_job" ] && [ "$first_job" != "0" ] || fail "the first run named no job"
    [ "$first_job" != "$second_job" ] || fail "the restart ran in the same job ($first_job)"
fi

marked=$(grep -acE "^\[svc_probe\] class service home [1-9]" "$LOG")
[ "$marked" -ge 2 ] || fail "$marked of the two runs were a marked service off the boot CPU"

for what in channel resolver spawn gpu; do
    n=$(grep -ac "^\[svc_probe\] refused $what: EPERM" "$LOG")
    [ "$n" -ge 2 ] || fail "$what was refused EPERM in $n of the two runs"
done
has "[svc_probe] LEAK" && fail "the probe got something its manifest does not grant"
has "[svc_probe] crashing" || fail "the probe's first run did not crash"
has "[svcd] svc_probe exited 3" || fail "svcd did not see the probe's crash"
has "[svcd] restarting svc_probe in 250 ms" || fail "svcd did not restart the probe after 250 ms"
has "[svc_probe] steady" || fail "the restarted probe did not settle"

# Every start and stop of the chain, in the order svcd made them.
moves=$(sed -n 's/^\[svcd\] \(started\|stopped\) order_\(top\|mid\|base\) pid .*/\1 \2/p' "$LOG" | paste -sd, -)
want="started base,started mid,started top"
want+=",started base"
want+=",stopped top,stopped mid,stopped base"
want+=",started base,started mid,started top"
[ "$moves" = "$want" ] || fail "the chain moved '$moves', not '$want'"
has "[svcd] order_base exited 3" || fail "svcd did not see order_base crash"
also=$(grep -aE "^stopped order_" "$LOG" | paste -sd, -)
[ "$also" = "stopped order_top,stopped order_mid" ] || fail "svc stop listed '$also' as stopped with order_base"
has "[svcd] passed: stopped order_base" || fail "svcd did not answer the stop once order_base had ended"
has "[order_probe] stop order_base exited 0" || fail "svc stop did not pass"
has "[order_probe] restart order_top exited 0" || fail "svc restart did not pass"
[ "$(grep -ac "^\[svcd\] started order_check " "$LOG")" -eq 1 ] || fail "order_check did not run exactly once"
has "[svcd] stopped order_check" && fail "a stop reached a service that only comes after it"

has '[svcd] order_top wants `order_ghost`, which no manifest names' || fail "the missing want was not named"
has "[svcd] order_cycle_x not started: in a dependency cycle: order_cycle_x -> order_cycle_y -> order_cycle_x" \
    || fail "order_cycle_x's cycle was not named"
has "[svcd] order_cycle_y not started: in a dependency cycle: order_cycle_y -> order_cycle_x -> order_cycle_y" \
    || fail "order_cycle_y's cycle was not named"
has '[svcd] order_lost not started: requires `order_ghost`, which no manifest names' \
    || fail "order_lost's missing requirement was not named"
has "[svcd] order_heir failed: requires order_lost, which failed" || fail "order_heir did not fail with order_lost"
has "[order_probe] restart order_lost exited 1" || fail "a restart of order_lost was not refused"
grep -aqE "^\[svcd\] started order_(cycle_x|cycle_y|lost|heir) " "$LOG" && fail "a service that can't start was started"

# order_check may swap and control, verb_check may do anything but swap.
has "[svcd] refused: the caller has no view right on order_top" || fail "a status without the view right was not refused by its name"
has "[order_probe] status order_top exited 1" || fail "a refused status did not exit 1"
has "[svcd] refused: the caller has no swap right on verb_off" || fail "a handover without the swap right was not refused by its name"
has "[order_probe] handover verb_off exited 1" || fail "a refused handover did not exit 1"
has "[order_probe] start exited 2" || fail "a start of nothing did not exit 2"

# What verb_check read back, from one of its requests to the next.
between() { sed -n "/^\[order_probe\] $1 exited/,/^\[order_probe\] $2 exited/p" "$LOG"; }
listed() { grep -aE "^$1 " <<<"$2" | sed 's/ [0-9]*s$//'; }
has "[svcd] verb_off is disabled" || fail "svcd did not say verb_off is disabled"
before=$(sed '/^\[order_probe\] list exited/q' "$LOG")
grep -aq "^\[svcd\] started verb_off" <<<"$before" && fail "a disabled service was started at boot"
[ "$(listed verb_off "$before")" = "verb_off inactive disabled" ] || fail "svc list did not show verb_off inactive and disabled"
[ "$(listed health_well "$before")" = "health_well ready enabled" ] || fail "svc list did not show health_well ready and enabled"
[ "$(listed order_cycle_x "$before")" = "order_cycle_x failed enabled" ] || fail "svc list did not show order_cycle_x failed"

started=$(between list "start verb_off")
grep -aqx "started verb_off_want" <<<"$started" || fail "svc start did not list verb_off_want as started with verb_off"
grep -aqE "^passed: started verb_off pid [0-9]+ from /test/order_probe$" <<<"$started" || fail "svc start verb_off did not pass"
status=$(between "start verb_off" "status verb_off")
for line in 'state = "ready"' 'enabled = false' 'enabled_by = "manifest"' 'manifest = "/etc"' 'restarts = 0'; do
    grep -aqxF -- "$line" <<<"$status" || fail "svc status verb_off, started, did not say $line"
done
grep -aqE "^pid = [1-9][0-9]*$" <<<"$status" || fail "svc status verb_off named no pid"

has "[svcd] passed: verb_off is disabled; stopped verb_off" || fail "svc disable --now did not disable and stop verb_off"
records=$(grep -a "^\[order_probe\] verb_off's record: " "$LOG" | sed 's/.*: //' | paste -sd, -)
[ "$records" = "enabled = false,enabled = true" ] || fail "verb_off's records were '$records'"
again=$(between "disable --now verb_off" list)
[ "$(listed verb_off "$again")" = "verb_off inactive disabled" ] || fail "svc list did not show verb_off stopped and disabled"
status=$(between "enable --until-reboot verb_off" "status verb_off")
for line in 'state = "inactive"' 'enabled = true' 'enabled_by = "/run/etc"'; do
    grep -aqxF -- "$line" <<<"$status" || fail "svc status verb_off, enabled until reboot, did not say $line"
done
[ "$(grep -ac "^\[svcd\] started verb_off " "$LOG")" -eq 1 ] || fail "enabling verb_off started it"

# A stop waits for Drained, or for drain_ms.
drain=$(sed -n 's/^\[\(svcd\|health_probe\)\] \(draining\|nothing in flight\|health_drain drained\|stopped health_drain\).*/\2/p' "$LOG" | paste -sd, -)
want="draining,nothing in flight,health_drain drained,stopped health_drain"
[ "$drain" = "$want,$want" ] || fail "the stop and the restart of health_drain went '$drain', not '$want' twice"
has "[svcd] passed: health_drain was not running" || fail "a second stop of health_drain did not say it was not running"
for verb in started restarted; do
    grep -aqE "^\[svcd\] passed: $verb health_drain pid [0-9]+ from" "$LOG" || fail "health_drain was not $verb"
done
has "[svcd] health_stuck did not drain in time" || fail "health_stuck was not ended at its drain_ms"
has "[svcd] passed: stopped health_stuck" || fail "the stop of health_stuck did not pass"
has "[svcd] failed: order_heir did not start: requires order_lost: failed" || fail "a start that can't succeed did not say why"

# A run svcd ends for its health is a crash like an exit: five restarts,
# then failed.
has "[svcd] health_well is ready" || fail "health_well said Ready and was not made ready"
has "[svcd] health_well hung" && fail "health_well answered every Ping and was ended"
for probe in mute deaf; do
    runs=$(grep -ac "^\[health_probe\] $probe run" "$LOG")
    [ "$runs" -eq 6 ] || fail "health_$probe ran $runs time(s), not six: five restarts and the crash that fails it"
    has "[svcd] health_$probe failed: too many crashes in ten minutes" \
        || fail "health_$probe was not failed past the crash budget"
done
hung=$(grep -ac "^\[svcd\] health_mute hung: not ready in 500 ms" "$LOG")
[ "$hung" -eq 6 ] || fail "health_mute was ended $hung time(s) for not saying Ready in 500 ms, not six"
has "[svcd] health_mute is ready" && fail "health_mute never said Ready and was made ready"
hung=$(grep -ac "^\[svcd\] health_deaf hung: 3 pings in a row without a pong" "$LOG")
[ "$hung" -eq 6 ] || fail "health_deaf was ended $hung time(s) for three unanswered Pings, not six"
[ "$(grep -ac "^\[health_probe\] deaf from now on" "$LOG")" -eq 6 ] \
    || fail "health_deaf did not answer its first Ping in each run"
has "[svcd] restarting health_mute in 250 ms" || fail "health_mute's first crash was not restarted after 250 ms"

# log_check's word on each log, in both boots.
for name in serial again; do
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$WORK/$name.clean.log" && fail "$name: kernel exception or panic"
    for what in alpha beta last-line svcd crash crash-exit follow on-disk; do
        grep -aqxF "[log_probe] $what holds" "$WORK/$name.clean.log" || fail "$name: log_check's check of $what does not hold"
    done
done
bash "$SCRIPT_DIR/kernel_complaints.sh" "$WORK/again.clean.log" || ok=0
has "[log_probe] log_alpha has 1 boot(s)" || fail "log_alpha's log did not start with the first boot"
grep -aqF "[log_probe] log_alpha has 2 boot(s)" "$WORK/again.clean.log" || fail "the second boot did not read the first's lines"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, the probes, init) ---"
    grep -aE "^\[(svcd|svc_probe|order_probe|health_probe|log_probe|init)\]" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- the second boot (log_probe) ---"
    grep -aE "^\[(log_probe|svcstore)\]" "$WORK/again.clean.log"
    exit 1
fi
echo "PASS: svcd started svc_probe from its manifest with exactly its capabilities, in a job of its own"
echo "PASS: the crashed probe came back after 250 ms in a new job with the same capabilities"
echo "PASS: what the manifest does not grant (channel, resolver, spawn, gpu) was refused; an IRQ manifest was refused"
echo "PASS: a chain by requires started base first, stopped base last and outlived the base's crash"
echo "PASS: a cycle, a missing service and what requires one were named and not started"
echo "PASS: svc listed, started, stopped, enabled and disabled a service, and each refusal named the missing right"
echo "PASS: a stop waited for Drained, and ended a service that never drained at its drain_ms"
echo "PASS: a service that said Ready and answered Pings was ready; one silent past health_ms and one deaf to three Pings were each restarted five times, then failed"
echo "PASS: two services' logs held their own lines alone; svc logs gave one line, new lines and svcd's own; a crash and its last words outlived the restart"
echo "PASS: the logs reached the disk, and the next boot read both boots' lines"
exit 0
