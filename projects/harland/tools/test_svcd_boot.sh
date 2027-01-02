#!/bin/bash
# Boot Harland in mode=services: init starts svcd, the service supervisor
# (docs/SUPERVISOR.md), which reads the manifests in /etc/services
# (projects/harland/svc/test/fixtures/services) and starts each service in a job
# of its own with exactly the capabilities its manifest lists.
#
# The supervised service is /test/svc_probe, whose manifest grants the
# filesystem and nothing else. It prints its job and its capabilities,
# tries to make a channel, reach the resolver, attach to the network, start
# a program, submit a GPU command and restart the machine, and prints each
# refusal; its first run then crashes. The checks:
#
#   - each run of the probe holds exactly the manifest's one capability
#     (NAMESPACE, read/write/create/list plus the seed's GRANT), and both
#     runs hold the same, each in a different job;
#   - each run is refused all six things its manifest does not grant: a
#     service holds no GPU, which only a user session inherits, and no POWER,
#     which svcd holds and lends to no service but sshd;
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
#   - a verb without its right is refused, naming the right;
#   - tick_off, a disabled 1 s timer, runs only when it is started, from
#     `svc enable --now` on by its timer, and not after `svc disable --now`;
#   - tick_hang, a job that never ends, is stopped while its start waits.
#
# And the tick services, one-shots that leave marks (docs/SUPERVISOR.md 19):
#
#   - tick_setup runs once, at boot, before tick_every, which requires it;
#   - tick_every leaves three marks and more, 2 s apart, each run in a job
#     of its own;
#   - tick_boot leaves one mark, 3 s after svcd's start, and no other;
#   - tick_slow is still running when its next run is due, which is skipped;
#   - tick_prep and tick_needed, not due for a week, run once each because
#     tick_setup at boot and tick_boot at its time want them, and first;
#   - tick_missed, whose planted record says it last ran long ago, runs once
#     when the boot has settled;
#   - tick_stuck is ended at its 500 ms health_ms, a failure not retried.
#
# And the log_probe services, each with a log of its own that log_check reads
# with svc, in two more boots, of one storage disk:
#
#   - log_alpha's and log_beta's logs have their own stdout and stderr and
#     nothing of the other's; `-n 1` gives one line; `-f` gives new ones;
#   - `svc logs svcd` has svcd's own lines;
#   - log_crasher's status has its crash, how it exited and its last words,
#     after the restart;
#   - svcstore moves the logs to the disk, and the second boot reads both
#     boots' lines.
#
# And the room_probe services, in the same two boots: room_maker, whose one
# right at svcd is `instances` on the template `room@`, and room_watch, which
# has every other (docs/SUPERVISOR.md 26):
#
#   - room_maker makes room@porch and room@den; each has its name, its
#     parameters and its environment, writes in its own directory and is
#     refused the other's, the one above, and a project it was not made for;
#   - a parameter that is no path component, one left out, another
#     template's and a second room@porch are each refused, and why is said;
#   - `svc status` and room_watch's `svc list` show both, and room_watch may
#     neither make nor remove one;
#   - `svc instance remove room@porch` ends its child with it, and no
#     directory of it;
#   - room@den, enabled, runs again after the reboot, and room@porch does not.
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
         "$INITRAMFS_TEST/room_probe.elf" \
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
printf 'due_ms 1000\nstarted_ms 1000\nended_ms 1500\n' > "$WORK/missed.record"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --services "$MANIFESTS" --file "$WORK/missed.record:var/lib/svcd/timers/tick_missed" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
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

# boot NAME PATTERN...: boot, with the drives in `storage`, until a line of the
# serial log matches each PATTERN, for QEMU to exit early, or for the boot cap:
# mode=services never powers off. The log is left in $WORK/NAME.clean.log.
storage=()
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
        "${storage[@]}" \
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

# The planted record of tick_missed is in the image's /var, which a storage
# disk's would hide.
echo "=== Boot 1: mode=services, no storage disk, svcd supervising the probes"
boot serial '^\[svc_probe\] steady' '^\[order_probe\] checked' '^\[order_probe\] verbs checked' \
    '^\[svcd\] health_mute failed' '^\[svcd\] health_deaf failed' \
    '^\[order_probe\] every mark 3 ' '^\[order_probe\] boot mark 1 ' \
    '^\[order_probe\] missed mark 1 ' '^\[order_probe\] slow mark 2 '
storage=(-device virtio-blk-pci,drive=storage
         -drive "file=$WORK/storage.raw,format=raw,if=none,id=storage")
echo "=== Boot 2: a new storage disk"
boot first '^\[log_probe\] checked' '^\[order_probe\] verbs checked' '^\[room_probe\] made'
echo "=== Boot 3: the same storage disk"
boot again '^\[log_probe\] checked' '^\[room_probe\] looked again' '^\[room_probe\] den child at '
LOG="$WORK/serial.clean.log"

# Each program's lines reach the console through a collector of their own, so
# they keep their order among themselves only: what two programs did is
# compared by the times in their lines.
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

for what in channel resolver net spawn gpu reboot; do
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
# room_watch lists them too, and its list may come before verb_check's own.
listed() { grep -aE "^$1 " <<<"$2" | tail -n 1 | sed 's/ [0-9]*s$//'; }
has "[svcd] verb_off is disabled" || fail "svcd did not say verb_off is disabled"
before=$(sed '/^\[order_probe\] list exited/q' "$LOG")
for name in verb_off verb_off_want; do
    [ "$(listed "$name" "$before")" = "$name inactive disabled" ] || fail "svc list did not show $name inactive and disabled"
done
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

has "[svcd] passed: verb_off is disabled until reboot; stopped verb_off" \
    || fail "svc disable --now did not disable and stop verb_off, for want of a disk until reboot"
grep -aqF "[svcd] passed: verb_off is disabled; stopped verb_off" "$WORK/first.clean.log" \
    || fail "svc disable --now did not disable verb_off for good with a storage disk"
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
said() { sed -n "s/^\[$1\] \($2\).*/\1/p" "$LOG" | paste -sd, -; }
drain=$(said health_probe 'draining\|nothing in flight')
want="draining,nothing in flight"
[ "$drain" = "$want,$want" ] || fail "health_drain's two drains went '$drain', not '$want' twice"
drain=$(said svcd 'health_drain drained\|stopped health_drain')
want="health_drain drained,stopped health_drain"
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

# The marks each tick service left, and the jobs it ran in.
marks() { grep -ac "^\[order_probe\] $1 mark " "$LOG"; }
jobs_of() { sed -n "s/^\[svcd\] started $1 pid [0-9]* job \([0-9]*\) .*/\1/p" "$LOG"; }
every=$(marks every)
[ "$every" -ge 3 ] || fail "tick_every left $every mark(s), not three"
[ "$(jobs_of tick_every | sort -u | wc -l)" -eq "$(jobs_of tick_every | wc -l)" ] \
    || fail "two runs of tick_every shared a job"
# From one mark to the next: 2 s from the start of a run, and what a loaded
# host adds; never less than the interval by more than the start's own jitter.
gap=$(sed -n 's/^\[order_probe\] every mark [0-9]* at \([0-9]*\) ms/\1/p' "$LOG" \
    | awk 'NR > 1 { d = $1 - last; if (min == "" || d < min) min = d } { last = $1 } END { print min }')
[ -n "$gap" ] && [ "$gap" -ge 1500 ] || fail "tick_every's marks are as close as '$gap' ms, not 2000"
[ "$(marks boot)" -eq 1 ] || fail "tick_boot left $(marks boot) mark(s), not one"
[ "$(marks prep)" -eq 1 ] || fail "tick_prep, which tick_setup wants, left $(marks prep) mark(s), not one"
[ "$(marks needed)" -eq 1 ] || fail "tick_needed, which tick_boot wants, left $(marks needed) mark(s), not one"
[ "$(marks missed)" -eq 1 ] || fail "tick_missed left $(marks missed) mark(s), not one"
# The names of the marks $1 matches, by the time each was left.
in_order() { sed -n "s/^\[order_probe\] \($1\) mark [0-9]* at \([0-9]*\) ms/\2 \1/p" "$LOG" | sort -sn | cut -d' ' -f2; }
order=$(in_order 'prep\|setup\|needed\|boot' | tr '\n' ' ')
[ "$order" = "prep setup needed boot " ] || fail "what tick_setup and tick_boot want did not run before each: $order"
has "[svcd] tick_missed missed a run while the machine was off" || fail "svcd did not say that tick_missed missed a run"
grep -aq "its run was not recorded\|the record of its last run" "$LOG" && fail "a record was not read or not written"
[ "$(marks setup)" -eq 1 ] || fail "tick_setup left $(marks setup) mark(s), not one"
first_tick=$(in_order 'setup\|every' | head -n 1)
[ "$first_tick" = "setup" ] || fail "tick_every ran before tick_setup, which it requires"
has "[svcd] tick_setup finished in " || fail "svcd did not say that tick_setup finished"
has "[svcd] tick_slow hung" && fail "svcd ended a one-shot for answering no pings"
has "[svcd] tick_slow is still starting: skipped the run now due" || fail "no run of tick_slow was skipped"
has "[svcd] tick_stuck ran past its 500 ms: ended" || fail "tick_stuck was not ended at its limit"
[ "$(grep -ac "^\[svcd\] started tick_stuck " "$LOG")" -eq 1 ] || fail "tick_stuck did not run exactly once"

# A disabled timer, and what the verbs make of it.
# off_marks TEST REQUEST: how many of tick_off's marks were left at a time
# that is TEST (-le, -gt) when REQUEST exited.
off_marks() {
    local at mark n=0
    at=$(sed -n "s/^\[order_probe\] $2 exited [0-9]* at \([0-9]*\) ms/\1/p" "$LOG" | head -n 1)
    [ -n "$at" ] || { echo "no '$2'"; return; }
    for mark in $(sed -n 's/^\[order_probe\] off mark [0-9]* at \([0-9]*\) ms/\1/p' "$LOG"); do
        [ "$mark" "$1" "$at" ] && n=$((n + 1))
    done
    echo "$n"
}
[ "$(off_marks -le start)" = 0 ] || fail "tick_off, disabled, ran before it was started"
has "[svcd] passed: started tick_off, which ran and exited 0" || fail "svc start tick_off did not pass at its exit 0"
has "[order_probe] start tick_off exited 0" || fail "svc start tick_off did not exit 0"
status=$(between "start tick_off" "status tick_off")
grep -aqx 'last_run_end = "ended"' <<<"$status" || fail "svc status tick_off did not say its run ended"
grep -aq "^next_run" <<<"$status" && fail "svc status gave tick_off, disabled, a next run"
[ "$(off_marks -le "enable --now tick_off")" = 2 ] || fail "a start and an enable --now did not run tick_off once each"
grep -aqE "^next_run_in_ms = [0-9]+$" <<<"$(sed -n '/^\[order_probe\] enable --now tick_off exited/,$p' "$LOG")" || fail "svc status gave tick_off, enabled, no next run"
[ "$(marks off)" -ge 3 ] || fail "tick_off's timer did not run it once it was enabled"
[ "$(off_marks -gt "disable --now tick_off")" = 0 ] || fail "tick_off ran after svc disable --now"
has "[order_probe] stop tick_hang exited 0" || fail "tick_hang could not be stopped while its start waited"
has "[svcd] failed: tick_hang did not start: it stopped before it was ready" || fail "the start of tick_hang was not told of the stop"
has "[order_probe] start tick_hang exited 1" || fail "the start of tick_hang, stopped, did not exit 1"

# log_check's word on each log, in both boots of the storage disk.
for name in first again; do
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$WORK/$name.clean.log" && fail "$name: kernel exception or panic"
    bash "$SCRIPT_DIR/kernel_complaints.sh" "$WORK/$name.clean.log" || ok=0
    for what in alpha beta last-line svcd crash crash-exit follow on-disk; do
        grep -aqxF "[log_probe] $what holds" "$WORK/$name.clean.log" || fail "$name: log_check's check of $what does not hold"
    done
done
grep -aqF "[log_probe] log_alpha has 1 boot(s)" "$WORK/first.clean.log" || fail "log_alpha's log did not start with the first boot"
grep -aqF "[log_probe] log_alpha has 2 boot(s)" "$WORK/again.clean.log" || fail "the second boot did not read the first's lines"

# The instances of room@, as the first boot of the disk made them and as the
# next one found them.
ROOMS="$WORK/first.clean.log"
AGAIN="$WORK/again.clean.log"
said_in() { grep -aqxF -- "$2" "$1" || fail "no line '$2' in $(basename "$1" .clean.log)"; }
for room in porch den; do
    other=$([ "$room" = porch ] && echo den || echo porch)
    said_in "$ROOMS" "[room_probe] $room has model=opus 5 project=ritz home=/var/rooms/$room/home"
    said_in "$ROOMS" "[room_probe] $room wrote in /var/rooms/$room"
    said_in "$ROOMS" "[room_probe] $room may not write in /var/rooms/$other: EPERM"
    said_in "$ROOMS" "[room_probe] $room sees in /var/rooms: $room"
    said_in "$ROOMS" "[room_probe] $room read /var/mirrors/ritz/head"
    said_in "$ROOMS" "[room_probe] $room may not read /var/mirrors/shed/head: EPERM"
    said_in "$ROOMS" "[room_probe] $room may not read /etc/services/room@.toml: EPERM"
    said_in "$ROOMS" "[room_probe] $room may use the network: ENODEV"
    said_in "$ROOMS" "[svcd] passed: room@$room is made: inactive, disabled"
    grep -aqE "^room@$room +ready +enabled" "$ROOMS" || fail "svc list did not show room@$room ready and enabled"
done
# What room_maker asked that is refused, and why, in the order it asked.
refusals=$(grep -aE "^\[svcd\] (refused|failed):.*(room@|attic@|project|no template)" "$ROOMS" | sed 's/^\[svcd\] //')
for why in '`project` is not 1 to 32 of a-z 0-9 -' 'no parameter `project`' 'there is one already'; do
    grep -qF -- "$why" <<<"$refusals" || fail "no refusal said: $why"
done
[ "$(grep -c '`project` is not 1 to 32' <<<"$refusals")" -eq 2 ] || fail "the two parameters that climb were not both refused"
grep -aqE "^\[room_probe\] instance create room@attic .* exited 0" "$ROOMS" && fail "room@attic was made"
grep -aqE "^\[room_probe\] instance create attic@room .* exited 1 " "$ROOMS" || fail "an instance of another template was not refused"
said_in "$ROOMS" "[svcd] refused: the caller has no instances right on room@shed"
said_in "$ROOMS" "[svcd] refused: the caller has no instances right on room@den"
said_in "$ROOMS" "[svcd] refused: the caller has no view right on verb_off"
for asked in "status room@porch" "status room@den" "instance remove room@porch"; do
    grep -aqE "^\[room_probe\] $asked exited 0 " "$ROOMS" || fail "svc $asked did not pass"
done
removed=$(sed -n 's/^\[room_probe\] instance remove room@porch exited 0 at \([0-9]*\) ms/\1/p' "$ROOMS")
last=$(sed -n 's/^\[room_probe\] porch child at \([0-9]*\) ms/\1/p' "$ROOMS" | tail -n 1)
[ -n "$removed" ] && [ -n "$last" ] && [ "$last" -le "$removed" ] \
    || fail "the child of room@porch ran on ('$last' ms) after its removal ('$removed' ms)"
[ "$(grep -acE '^\[room_probe\] status room@porch exited 1 ' "$ROOMS")" -eq 1 ] || fail "room@porch was there after its removal"
said_in "$AGAIN" "[room_probe] den wrote in /var/rooms/den"
grep -aqE "^\[svcd\] started room@den pid " "$AGAIN" || fail "room@den did not start after the reboot"
grep -aqE "^\[room_probe\] status room@den exited 0 " "$AGAIN" || fail "svc status room@den did not pass after the reboot"
grep -aqE "^\[room_probe\] status room@porch exited 1 " "$AGAIN" || fail "room@porch was there after the reboot"
grep -aqE "^\[svcd\] started room@porch" "$AGAIN" && fail "room@porch, removed, started after the reboot"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, the probes, init) ---"
    grep -aE "^\[(svcd|svc_probe|order_probe|health_probe|log_probe|init)\]" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- the second boot (log_probe) ---"
    grep -aE "^\[(log_probe|svcstore)\]" "$WORK/again.clean.log"
    echo "--- the instances ---"
    grep -aE "room" "$ROOMS" | grep -av " child at " | tail -n 80
    grep -aE "room" "$AGAIN" | grep -av " child at " | tail -n 20
    exit 1
fi
echo "PASS: svcd started svc_probe from its manifest with exactly its capabilities, in a job of its own"
echo "PASS: the crashed probe came back after 250 ms in a new job with the same capabilities"
echo "PASS: what the manifest does not grant (channel, resolver, net, spawn, gpu) was refused; an IRQ manifest was refused"
echo "PASS: a chain by requires started base first, stopped base last and outlived the base's crash"
echo "PASS: a cycle, a missing service and what requires one were named and not started"
echo "PASS: svc listed, started, stopped, enabled and disabled a service, and each refusal named the missing right"
echo "PASS: a disabled timer ran when it was started, by its timer once enabled, and not once disabled again"
echo "PASS: a stop waited for Drained, and ended a service that never drained at its drain_ms"
echo "PASS: a service that said Ready and answered Pings was ready; one silent past health_ms and one deaf to three Pings were each restarted five times, then failed"
echo "PASS: a 2 s timer left $every marks 2 s apart, a timer after boot left one, a run still going was not stacked, one past its limit was ended, what a run wants ran first, and a missed run ran once"
echo "PASS: two services' logs held their own lines alone; svc logs gave one line, new lines and svcd's own; a crash and its last words outlived the restart"
echo "PASS: two instances of one template each had its own directory alone, were listed and had their status; what would widen one was refused"
echo "PASS: removing an instance ended its whole job, and the enabled one came back after a reboot"
echo "PASS: the logs reached the disk, and the next boot read both boots' lines"
exit 0
