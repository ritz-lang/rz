"""harland's test_tier1_boot.sh binds its QEMU monitor socket under /tmp (#4177).

A unix socket path must fit sun_path: 108 bytes with the NUL, so 107 usable.
The gate sets TMPDIR deep in its worktree, and the script made the monitor
socket `$(mktemp -d)/<name>-mon.sock`; past the limit QEMU fails to bind it
and never starts, which reads as a boot with no verdict.  #4100 and #4135
fixed the other harnesses the same way: the socket dir is `mktemp -d /tmp/...`.

The script runs from a copy in a scratch tree (it finds everything relative to
itself) with stand-in build outputs, a fake qemu-img, and a fake
qemu-system-x86_64 that really bind()s its -monitor path, accepts the
script's sendkey, and writes a passing serial log.  Native mode only: grub
adds nothing the socket path depends on.
"""

import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
TIER1_SH = REPO / "projects" / "harland" / "tools" / "test_tier1_boot.sh"
SOCK_DIR_SH = REPO / "projects" / "ritz" / "tools" / "sock_dir.sh"
SUN_PATH_MAX = 107  # sizeof(sun_path) - 1 for the NUL

FAKE_QEMU = textwrap.dedent("""\
    #!/usr/bin/env python3
    # Bind -monitor the way QEMU does (failing past sun_path), take one
    # sendkey on it, then log a passing native boot and power off; or, with
    # FAKE_QEMU_HANG, go quiet and answer the script's vCPU dump instead.
    import os, socket, sys, time
    args = sys.argv[1:]
    mon = args[args.index("-monitor") + 1].removeprefix("unix:").split(",")[0]
    serial = args[args.index("-serial") + 1].removeprefix("file:")
    open(os.environ["FAKE_QEMU_MON"], "w").write(mon)
    s = socket.socket(socket.AF_UNIX)
    try:
        s.bind(mon)
    except OSError as e:
        sys.exit(f"qemu-system-x86_64: -monitor {mon}: {e}")
    s.listen(1)
    # the kernel's banner and boot-test self-tests (\\harland\\boot-test,
    # #1887), then its ring dump repeating both (\\harland\\klog-dump, #1885)
    names = ("boot-stack cmdline vmm random crypto fde-layout fde-xts aes-ni higher-half heap ipc channel-close ipc-cap channel-wipe channel-debug-print munmap "
             "mmap-failure pmm-above-4g mmap-overlap mmap-cursor mmap-driver-window mmap-demand elf-loader clock-realtime sysret cpu-state user-guard nmi-gs ist-nest nmi-nest cap-device cap-revoke shm-map shm-create block-key virtio-blk-read virtio-blk-burst proc-create-init channel-charge proc-pty-stress kfs-reopen driver-enter driver-fault umip event-user driver-preempt prof-sample simd-preempt simd-trap driver-reap drv-irq-wait drv-mmio-map drv-dma-alloc drv-dma-free console-poll sleep-wake shm-wait net-attach net-info shm-retire net-addr frame-ring spawn-pages spawn-share drv-quiesce disk-move smp-user isolated-core").split()
    log = ("\\n========================================\\n    Harland 1.0.0-dev+0123456789ab (0123456789ab)\\n========================================\\n"
           + "\\r  [OK] Entropy source: RDRAND\\n"
           + "".join(f"[boot-test] PASS {n}\\n" for n in names)
           + f"[boot-test] {len(names)} passed, 0 failed\\n"
           # the wall clock must be the host's; stamp it as this boot starts
           + f"[rtc] CMOS wall clock {int(time.time())} s since the epoch\\n")
    with open(serial, "a") as f:
        f.write(log + "\\n=== RING BUFFER DUMP (kernel log) ===\\n" + log
                + "\\n=== END RING BUFFER ===\\n"
                "[OK] VirtIO input device\\n")
    s.settimeout(20)
    c, _ = s.accept()
    c.sendall(b"QEMU monitor\\n(qemu) ")
    if b"sendkey a" not in c.recv(4096):
        sys.exit("no sendkey")
    if os.environ.get("FAKE_QEMU_HANG"):
        c.close()
        c, _ = s.accept()
        if b"info registers -a" not in c.recv(4096):
            sys.exit("no vCPU dump")
        c.sendall(b"CPU#0\\nRIP=ffffffff80fa4e01 RFL=00000246\\n")
        c.close()
        time.sleep(600)  # hung guest: the script kills us
    with open(serial, "a") as f:
        f.write("[virtio-blk] Device 0 initialized (64 MB, modern, queue 256)\\n"
                "[virtio-input] event type=1 code=30 value=1\\n"
                "key event code=30 value=1\\n"
                "[OK] Persistent storage\\n"
                "[timer] LAPIC timer 62500000 Hz (bus/16, TSC-calibrated), periodic 100 Hz tick, initial count 625000\\n"
                "[busy A] 1/8\\n[busy B] 1/8\\n[busy A] 2/8\\n[busy B] 2/8\\n"
                "[busy A] 3/8\\n[busy B] 3/8\\n[busy A] 4/8\\n[busy B] 4/8\\n"
                "[busy A] 5/8\\n[busy B] 5/8\\n[busy A] 6/8\\n[busy B] 6/8\\n"
                "[busy A] 7/8\\n[busy B] 7/8\\n[busy A] 8/8\\n[busy B] 8/8\\n"
                "[sched] 350 ticks, 280 switches, 230 preemptions, 240 contended ticks\\n"
                "[cpu-state] guards on: SMEP SMAP UMIP; 4 CPUs\\n"
                "[smp] syscall stacks OK: 4 CPUs in ring-3 SYSCALL at once, distinct per-CPU stacks and frames\\n"
                "[mbox] round trip OK: cpu 1 answered 64 pings\\n"
                "[mbox] round trip OK: cpu 2 answered 64 pings\\n"
                "[mbox] round trip OK: cpu 3 answered 64 pings\\n"
                "[tlb] owner unmap OK: cpu 1 saw the unmap\\n[tlb] lazy reload OK: cpu 1 saw the unmap\\n[tlb] kernel invlpg OK: cpu 1 saw the unmap\\n"
                "[tlb] owner unmap OK: cpu 2 saw the unmap\\n[tlb] lazy reload OK: cpu 2 saw the unmap\\n[tlb] kernel invlpg OK: cpu 2 saw the unmap\\n"
                "[tlb] owner unmap OK: cpu 3 saw the unmap\\n[tlb] lazy reload OK: cpu 3 saw the unmap\\n[tlb] kernel invlpg OK: cpu 3 saw the unmap\\n"
                "[smp-user] concurrent syscalls OK: cpu0 100000 cpu3 100000, forwarded 100001\\n"
                "[smp-user] forwarding counters OK: pid 175 forwards 100001, cpu3 forwards 100001,"
                " SmpUser forwarded 100001, SmpUserLocal forwarded 0 of 200070\\n"
                "[smp-user] cross-CPU wake OK: woken on cpu 3 by cpu 0, on cpu 0 by cpu 3\\n"
                "[smp-user] cpu time OK: cpu 3 busy 100%, idle cpu 1 busy 0%\\n"
                "[smp-user] clock OK: cpu 3 monotonic forwarded 0, realtime forwarded 0\\n"
                "[smp-user] display OK: cpu 3 FbEpoch, FbPresent, InputPoll and InputRead forwarded 0\\n"
                "[smp-user] queues OK: cpu 3 and cpu 2 pipe, pty, channel and shm forwarded 0\\n"
                "[smp-user] fs OK: cpu 3 lstat forwarded 0, read forwarded 0, close forwarded 0\\n"
                "[smp-user] pool fs OK: cpu 3 lstat forwarded 2 of 8, read forwarded 1 of 5, fstat forwarded 1 of 5, close forwarded 0, first_link forwarded 4 of 10, open forwarded 2 of 7\\n"
                "[smp-user] home lock OK: an open file's copy wiped\\n"
                "[smp-user] owed home lock OK: made at the pool's thread's turn\\n"
                "[isolated-core] OK: cpu 1 max gap 40 us, 0 long; shared cpu 3 max gap 10050 us, 998 long; cpu 1 ticks 0\\n"
                "[test] ping nodev ... ping: NetAttach: Errno.NoDev (no network service) (-19)\\nPASS (exit=19)\\n"
                "[test] udp-send nodev ... udp-send: NetAttach: Errno.NoDev (no network service) (-19)\\nPASS (exit=19)\\n"
                "[test] udp-recv nodev ... udp-recv: NetAttach: Errno.NoDev (no network service) (-19)\\nPASS (exit=19)\\n"
                "[test] write_empty_test ... [write_empty_test] PASS: /tmp and /var\\nPASS (exit=0)\\n"
                "[test] stat_test ... [stat_test] PASS: /tmp and /var\\nPASS (exit=0)\\n"
                "[test] fsync_test ... [fsync_test] PASS: /tmp and /var\\nPASS (exit=0)\\n"
                "[test] dir_test ... [dir_test] PASS: /tmp and /var\\nPASS (exit=0)\\n"
                "[test] seek_test ... [seek_test] PASS: /tmp and /var\\nPASS (exit=0)\\n"
                "[test] tmp_test ... [tmp_test] PASS: /tmp write, read, list, remove, rename\\nPASS (exit=0)\\n"
                "[test] persist_test ... [persist_test] PASS: /var and /home write, read, rename\\nPASS (exit=0)\\n"
                "[test] sys_test ... [sys_test] PASS: /sys proc, klog, stat, cpu, mem, pci, read-only\\nPASS (exit=0)\\n"
                "[test] spread_test ... [spread_test] PASS: 6 loops on 4 CPUs\\nPASS (exit=0)\\n"
                "[test] batch_spread_test ... [batch_spread_test] PASS: 6 loops from 1 to 3 CPUs in 20 ms\\nPASS (exit=0)\\n"
                "[test] spawn_storm_test ... [spawn_storm_test] PASS: 4 spawners, 400 children each in 900 ms, 9 forwards\\nPASS (exit=0)\\n"
                "[test] pty_poll_test ... [pty_poll_test] PASS: 400 writes on pty A, the pty B poller slept on its home\\nPASS (exit=0)\\n"
                "[test] deep_stack ... [deep_stack_child] PASS: 6144 frames, 6459392 bytes of stack, sum 18877440\\nPASS (exit=0)\\n"
                "[test] stack_overflow ... [fault] PID 61: stack overflow, Page Fault (vector 14) at RIP 0x401A2C, killing the process\\nPASS (exit=142)\\n"
                "ALL TESTS PASSED\\n"
                "[exit] init exited with code 0\\n")
    """)

FAKE_MKINITRAMFS = textwrap.dedent("""\
    import sys
    open(sys.argv[sys.argv.index("--output") + 1], "w").close()
    """)


def _tree(root: Path) -> Path:
    """A projects/ tree the copied script takes for a built checkout."""
    tools = root / "projects" / "harland" / "tools"
    tools.mkdir(parents=True)
    shutil.copy(TIER1_SH, tools / TIER1_SH.name)
    # ...which sources the OS-image helper and the shared
    # socket-dir picker.
    shutil.copy(REPO / "projects/harland/tools/os_out.sh", tools / "os_out.sh")
    shutil.copy(REPO / "projects/harland/tools/accel.sh", tools / "accel.sh")
    shutil.copy(REPO / "projects/harland/tools/guest_fit.sh", tools / "guest_fit.sh")
    shutil.copy(REPO / "projects/harland/tools/kernel_complaints.sh", tools / "kernel_complaints.sh")
    sock_dir_sh = root / "projects" / "ritz" / "tools" / SOCK_DIR_SH.name
    sock_dir_sh.parent.mkdir(parents=True)
    shutil.copy(SOCK_DIR_SH, sock_dir_sh)
    (tools / "mkinitramfs.py").write_text(FAKE_MKINITRAMFS)
    # Its fake kernel passes the red-zone check.
    (tools / "check_no_red_zone.py").write_text("import sys\nsys.exit(0)\n")
    (root / "projects/indium/tools").mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "projects/indium/tools/os_build.py",
                root / "projects/indium/tools/os_build.py")
    _plant_image(root)
    (root / "rz.toml").write_text('[workspace]\nmembers = ["projects/*"]\n')
    (root / "projects/indium/ritz.toml").write_text(
        '[package]\nname = "indium"\n\n[[bin]]\nname = "init"\ntarget_os = "harland"\n')
    return tools / TIER1_SH.name


def _plant_image(root: Path) -> None:
    """out/ritz1/debug/ with the ELFs the boot needs + a matching MANIFEST."""
    import hashlib
    import json as _json
    out = root / "out" / "ritz1" / "debug"
    (out / "initramfs").mkdir(parents=True, exist_ok=True)
    files = {}
    for rel in ("harland.elf", "BOOTX64.EFI", "initramfs/init.elf"):
        p = out / rel
        p.touch()
        files[rel] = hashlib.sha256(b"").hexdigest()
    (out / "MANIFEST").write_text(_json.dumps({
        "version": 1, "compiler": "ritz1", "profile": "debug",
        "source_tree": "", "files": files,
    }))


# (FAKE_QEMU_HANG, exit status, stdout line): the monitor socket carries both
# the sendkey of a passing boot and the vCPU dump of a hung one.
CASES = [
    ("", 0, "PASS (native): sendkey a reached the kernel input queue"),
    ("1", 1, "CPU#0 RIP=ffffffff80fa4e01 RFL=00000246"),
]


@pytest.mark.integration
def test_tier1_monitor_socket_fits_sun_path_under_long_tmpdir(tmp_path):
    script = _tree(tmp_path / "repo")
    tmpdir = tmp_path / ("t" * 50) / ("m" * 50)
    tmpdir.mkdir(parents=True)
    assert len(os.fsencode(tmpdir)) > SUN_PATH_MAX  # any socket under it is over
    bins = tmp_path / "bin"
    bins.mkdir()
    (bins / "qemu-system-x86_64").write_text(FAKE_QEMU)
    (bins / "qemu-img").write_text('#!/bin/sh\nexec touch "$(eval echo \\${$#})"\n')
    for b in bins.iterdir():
        b.chmod(0o755)
    ovmf = tmp_path / "OVMF_CODE.fd"
    ovmf.touch()
    mon_file = tmp_path / "mon.path"
    for hang, rc, line in CASES:
        env = dict(os.environ, TMPDIR=str(tmpdir), PATH=f"{bins}:{os.environ['PATH']}",
                   SKIP_BUILD="1", ACCEL="kvm", OVMF_CODE=str(ovmf), BOOT_TIMEOUT="20",
                   BOOT_STALL="2", POWEROFF_WAIT="5", FAKE_QEMU_MON=str(mon_file),
                   FAKE_QEMU_HANG=hang)
        r = subprocess.run(["bash", str(script), "native"], capture_output=True,
                           text=True, timeout=60, env=env)
        mon = mon_file.read_text()
        assert len(os.fsencode(mon)) <= SUN_PATH_MAX, mon
        assert not mon.startswith(str(tmpdir)), mon
        assert r.returncode == rc, r.stdout + r.stderr
        assert line in r.stdout, r.stdout + r.stderr
        # The EXIT trap removed the socket dir too.
        assert not Path(mon).parent.exists(), f"{mon} left behind"
