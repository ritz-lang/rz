#!/usr/bin/env python3
"""CI must boot harland (AGAST #1845).

projects/harland/tools/test_tier1_boot.sh (#2132) boots the kernel under OVMF
twice -- harland's own BOOTX64.EFI, and GRUB-EFI via multiboot2 -- and needs
init's Tier-1 suite to report ALL TESTS PASSED with no KERNEL PANIC or
EXCEPTION. Until #1845 nothing ran it but a person, so nothing went red when
harland stopped booting.

It is a step in main.yml's build-all job, after `./rz build --all`. ci_local.py
parses main.yml, so every room's gate (build-all and the bootstrap jobs) boots
harland too. These tests pin two things:

  * the wiring: the step exists, gates for real, has a timeout, and its serial
    logs are uploaded whether it passes or fails;
  * the verdicts: a missing tool is a SETUP ERROR (ci_local's exit 3 -- no
    verdict, so neither a pass nor a regression), and a panic, an exception
    or a boot that never reports a verdict is a FAIL (exit 1). The script
    runs here against a stub QEMU that writes a canned serial log, so these
    checks need no QEMU, OVMF or kernel build.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_harland_boot.py -q
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402

REPO = ci_local.REPO_ROOT
BOOT_SCRIPT = "projects/harland/tools/test_tier1_boot.sh"
INSTALL_SCRIPT = ".github/scripts/install_boot_tools.sh"
# What test_tier1_boot.sh's setup checks need on ubuntu-latest:
# qemu-system-x86_64, qemu-img (qemu-utils), OVMF_CODE*.fd (ovmf),
# grub-mkstandalone + /usr/lib/grub/x86_64-efi (grub-efi-amd64-bin).
BOOT_PACKAGES = ("qemu-system-x86", "qemu-utils", "ovmf", "grub-efi-amd64-bin")


# --------------------------------------------------------------------------
# Wiring: main.yml
# --------------------------------------------------------------------------


def _raw_build_all() -> list[dict]:
    spec = yaml.safe_load(ci_local.WORKFLOW.read_text())
    return spec["jobs"]["build-all"]["steps"]


def _index(steps: list[dict], pred) -> list[int]:
    return [i for i, s in enumerate(steps) if pred(s)]


def _boot_index(steps: list[dict]) -> int:
    hits = _index(steps, lambda s: BOOT_SCRIPT in str(s.get("run", "")))
    assert len(hits) == 1, (
        f"want exactly one build-all step running {BOOT_SCRIPT}, got {len(hits)}"
    )
    return hits[0]


def test_boot_script_exists():
    assert (REPO / BOOT_SCRIPT).is_file()
    assert (REPO / INSTALL_SCRIPT).is_file()


def test_build_all_boots_harland_after_building_the_workspace():
    steps = _raw_build_all()
    boot = _boot_index(steps)
    builds = _index(steps, lambda s: "./rz build --all" in str(s.get("run", "")))
    assert builds and builds[0] < boot


def test_boot_step_is_a_real_gate():
    """No continue-on-error, no `|| true`, from the repo root, and the
    10-minute bound the ticket asks for (two boots take ~1 min locally)."""
    step = _raw_build_all()[_boot_index(_raw_build_all())]
    assert not step.get("continue-on-error", False)
    assert "|| true" not in step["run"]
    assert step.get("working-directory", ".") == "."
    assert 0 < int(step.get("timeout-minutes", 0)) <= 10
    # Both boots: native alone would let GRUB-EFI rot unseen.
    assert not re.search(r"test_tier1_boot\.sh\s+(native|grub)\b", step["run"])


def test_boot_step_is_not_a_setup_step():
    """ci_local skips setup steps by default; the boot must never be one."""
    boot = [
        s
        for s in ci_local.load_steps()
        if s.job == "build-all" and BOOT_SCRIPT in s.run
    ]
    assert len(boot) == 1 and not boot[0].is_setup


def _script_default_timeout() -> int:
    """test_tier1_boot.sh's own per-boot cap: TIMEOUT="${BOOT_TIMEOUT:-N}"."""
    src = (REPO / BOOT_SCRIPT).read_text()
    m = re.search(r'^TIMEOUT="\$\{BOOT_TIMEOUT:-(\d+)\}"', src, re.M)
    assert m, f"{BOOT_SCRIPT} has no BOOT_TIMEOUT default"
    return int(m.group(1))


def _tier1_steps() -> list[tuple[str, dict]]:
    """Every (job, step) in main.yml that runs the Tier-1 boot script."""
    spec = yaml.safe_load(ci_local.WORKFLOW.read_text())
    return [
        (job, s)
        for job, body in spec["jobs"].items()
        for s in body.get("steps", [])
        if BOOT_SCRIPT in str(s.get("run", ""))
    ]


def test_tier1_boot_steps_are_found():
    """The build-all boot and the ritz1_bootstrap/ritz1 ones (#1848)."""
    assert len(_tier1_steps()) == 3, [s.get("name") for _, s in _tier1_steps()]


@pytest.mark.parametrize(
    "job,step",
    [pytest.param(j, s, id=f"{j}:{s.get('name', '')}") for j, s in _tier1_steps()],
)
def test_tier1_boot_step_does_not_cut_a_loaded_boot_short(job, step):
    """AGAST #5030. BOOT_STALL (a serial log idle 90 s) is what fails a hung
    boot; BOOT_TIMEOUT only bounds one that keeps printing. A gate host under
    load ran the ritz1_bootstrap image's native boot past a 120 s cap at `persist` and
    went red, though the boot was still progressing: on 2 contended cores the
    native boot alone took 204-355 s, every run passing. A step may not cap a
    boot below the script's default, which is sized for a loaded host."""
    cap = (step.get("env") or {}).get("BOOT_TIMEOUT")
    if cap is None:
        return
    assert int(cap) >= _script_default_timeout(), (
        f"{job}/{step.get('name')}: BOOT_TIMEOUT={cap} cuts a loaded boot short"
    )


def test_boot_tools_are_installed_before_the_boot_as_a_setup_step():
    steps = _raw_build_all()
    boot = _boot_index(steps)
    installs = _index(steps, lambda s: INSTALL_SCRIPT in str(s.get("run", "")))
    assert len(installs) == 1 and installs[0] < boot
    # ci_local must classify it as setup: running it locally would apt-get
    # on the developer's machine.
    parsed = [
        s
        for s in ci_local.load_steps()
        if s.job == "build-all" and INSTALL_SCRIPT in s.run
    ]
    assert len(parsed) == 1 and parsed[0].is_setup
    src = (REPO / INSTALL_SCRIPT).read_text()
    for pkg in BOOT_PACKAGES:
        assert pkg in src, f"{INSTALL_SCRIPT} does not install {pkg}"


def test_serial_logs_are_uploaded_on_pass_and_fail():
    steps = _raw_build_all()
    boot = _boot_index(steps)
    run = steps[boot]["run"]
    assert "KEEP_WORK=" in run
    uploads = _index(
        steps, lambda s: "actions/upload-artifact" in str(s.get("uses", ""))
    )
    after = [i for i in uploads if i > boot]
    assert len(after) == 1, "want one upload-artifact step after the boot"
    up = steps[after[0]]
    assert up.get("if") == "always()", "logs matter most when the boot fails"
    assert "harland" in up["with"]["path"] and up["with"]["path"].rstrip("/").endswith(
        "boot-logs"
    )
    assert "boot-logs" in run


# --------------------------------------------------------------------------
# Verdicts: the script against a stub QEMU
# --------------------------------------------------------------------------

# Writes $FAKE_SERIAL to the `-serial file:PATH` it was given. With
# $FAKE_POWEROFF=1 it then exits 0, as QEMU does when the guest powers off
# through ACPI (init's exit, AGAST #2755); otherwise it idles until killed
# (the script stops QEMU once it has had POWEROFF_WAIT seconds after the
# verdict, and `timeout` kills it otherwise). Every argv goes to $STUB_LOG.
QEMU_STUB = r"""#!/usr/bin/env bash
echo "$@" >> "$STUB_LOG"
prev=""
for a in "$@"; do
    if [ "$prev" = "-serial" ]; then
        printf '%b' "$FAKE_SERIAL" > "${a#file:}"
        # The wall-clock check compares the kernel's CMOS RTC epoch with the
        # host time when this line appears, so stamp it as the boot starts.
        printf '[rtc] CMOS wall clock %s s since the epoch\n' "$(date +%s)" >> "${a#file:}"
    fi
    # The ESP's files, relative to it (boot options are marker files there).
    case "$a" in *fat:rw:*) d="${a#*fat:rw:}"; (cd "$d" && find . -type f | sed 's|^|ESP |') >> "$STUB_LOG" ;; esac
    prev="$a"
done
if [ "${FAKE_POWEROFF:-0}" = 1 ]; then sleep 1; exit 0; fi
sleep 30
"""
QEMU_IMG_STUB = """#!/usr/bin/env bash
for a in "$@"; do last="$a"; done
: > "$last"
"""
MKINITRAMFS_STUB = """import sys
out = sys.argv[sys.argv.index("--output") + 1]
open(out, "wb").close()
"""

# A boot whose virtio-keyboard-pci came up and whose injected `sendkey a`
# reached the kernel input queue and init (AGAST #3438).
KEY_OK = (
    r"  [OK] VirtIO input device\n"
    r"[test] input ... [virtio-input] event type=1 code=30 value=1\n"
    r"key event code=30 value=1\n"
)
SUITE_PASSED = r"[test] hello ... PASS (exit=0)\n  Results: 10 passed, 0 failed\n  ALL TESTS PASSED\n"
# init runs nettools' ping, udp-send and udp-recv with no ring-2 net service:
# each prints its NetAttach NoDev line between init's "[test] ..." and its
# verdict, and exits 19 (AGAST #4751).
NET_TOOLS = ("ping", "udp-send", "udp-recv")
NET_NODEV = "".join(
    rf"[test] {t} nodev ... {t}: NetAttach: Errno.NoDev (no network service) (-19)\nPASS (exit=19)\n"
    for t in NET_TOOLS
)
# indium's write_empty_test checked /var as well as /tmp (AGAST #4830).
WRITE_EMPTY_OK = r"[test] write_empty_test ... [write_empty_test] PASS: /tmp and /var\nPASS (exit=0)\n"
# indium's stat_test checked /var as well as /tmp (AGAST #4832).
STAT_OK = r"[test] stat_test ... [stat_test] PASS: /tmp and /var\nPASS (exit=0)\n"
# indium's dir_test listed /var as well as /tmp (AGAST #4947).
DIR_OK = r"[test] dir_test ... [dir_test] PASS: /tmp and /var\nPASS (exit=0)\n"
# indium's tmp_test: TMPDIR, the 01777 RAM-only /tmp, write/read/list/remove/rename
# there (AGAST #4957). A first boot of its disk; a reboot adds "empty after
# a reboot", which tools/test_tier1_boot.sh requires of grub-reboot and
# kvm-reboot.
TMP_OK = r"[test] tmp_test ... [tmp_test] PASS: /tmp write, read, list, remove, rename\nPASS (exit=0)\n"
# indium's sys_test read /sys's proc, klog, cpu, mem and pci and was refused a
# write, create, unlink and rename (AGAST #5096).
SYS_OK = r"[test] sys_test ... [sys_test] PASS: /sys proc, klog, stat, cpu, mem, pci, read-only\nPASS (exit=0)\n"
# indium's spread_test: six busy loops homed over every started CPU, each
# killed where it ran (harland docs/SMP_USER.md §5, AGAST #5941).
SPREAD_OK = r"[test] spread_test ... [spread_test] PASS: 6 loops on 4 CPUs\nPASS (exit=0)\n"
# The native boot's virtio-blk is modern-only and offers 1024-entry queues;
# the driver must take the MMIO transport and cap the queue (AGAST #3576).
BLK_MODERN = r"[virtio-blk] Device 0 initialized (64 MB, modern, queue 256)\n"
# The native boot's persistent store sits on a disk that answers every
# request 100 ms late; it must still come up (AGAST #4078).
PERSIST_OK = r"\r  [OK] Persistent storage (0 blobs)\n"
# init exits after the suite, and the kernel powers off (AGAST #2755).
INIT_EXIT = r"[exit] init exited with code 0, powering off\n"
# The kernel calibrated its LAPIC tick, and init's two /test/busy children
# (Tier-1 `preempt`) ran side by side: their lines interleave (AGAST #3629).
TIMER_OK = r"[timer] LAPIC timer 62500000 Hz (bus/16, TSC-calibrated), periodic 100 Hz tick, initial count 625000\n"
# A healthy pair alternates almost every step: eight steps each, 16 runs, and
# the scheduler preempts on most ticks (AGAST #4332 added the counter check).
# The run floor is 6, not 10 (AGAST #4438): a loaded host can pair the lines
# to 9 runs while preemption stays healthy, so the counter ratio is the real
# invariant and 6 only has to separate that from the 2..4-run failure shapes.
BUSY_OK = "".join(f"[busy A] {step}/8\n[busy B] {step}/8\n" for step in range(1, 9))
# The ratio is contended ticks (two or more runnable) to preemptions (#4832).
SCHED_OK = "[sched] 356 ticks, 285 switches, 233 preemptions, 250 contended ticks\n"
# The kernel's SMP syscall-stack self-test (AGAST #4192): all four CPUs were
# in a ring-3 SYSCALL at once, each on its own per-CPU stack.
SMP_OK = "[smp] syscall stacks OK: 4 CPUs in ring-3 SYSCALL at once, distinct per-CPU stacks and frames\n"
# The BSP pinged each of the three APs over its mailbox and every pong came
# back in order (AGAST #4879, SMP_USER.md §6).
MBOX_OK = "".join(f"[mbox] round trip OK: cpu {k} answered 64 pings\n" for k in (1, 2, 3))
# Each AP served the BSP's owner-side UNMAP, kept a tagged entry across its
# own drop and had it invalidated at the next load (PCID, AGAST #4878), and
# saw a KERNEL_INVLPG (AGAST #4880, SMP_USER.md §3, §6).
TLB_OK = "".join(f"[tlb] owner unmap OK: cpu {k} saw the unmap\n"
                 f"[tlb] lazy reload OK: cpu {k} saw the unmap\n"
                 f"[tlb] kernel invlpg OK: cpu {k} saw the unmap\n"
                 for k in (1, 2, 3))
TLB_NONE = "[tlb] no APs for the owner unmap\n"
# A process on the BSP and one pinned to the last AP (cpu 3) made forwarded
# and local syscalls at once, every count exact (AGAST #4881, SMP_USER.md
# §6); at one CPU the pinned spawn fell back to the BSP.
SMP_USER_OK = "[smp-user] concurrent syscalls OK: cpu0 100000 cpu3 100000, forwarded 100002\n"
SMP_USER_NONE = "[smp-user] single CPU: pinned spawn ran on the BSP\n"
# A process parked on the last AP was woken from the BSP and resumed on its
# AP, then the reverse (AGAST #4881, SMP_USER.md §4, §6).
SMP_WAKE_OK = "[smp-user] cross-CPU wake OK: woken on cpu 3 by cpu 0, on cpu 0 by cpu 3\n"
# A spinner kept the last AP over 90% busy for a second while a quiet AP
# stayed under 10% (/sys/cpu/<n>/busy_ns; SMP_USER.md §6, test (d)).
SMP_CPUTIME_OK = "[smp-user] cpu time OK: cpu 3 busy 100%, idle cpu 1 busy 0%\n"
# A thread pinned to the isolated cpu 1 took no tick in 10 s and was off its
# CPU far less than two sharing cpu 3 (docs/NETWORK_FASTPATH.md F5).
ISOLATED_OK = ("[isolated-core] OK: cpu 1 max gap 40 us, 0 long; shared cpu 3 max gap 10050 us,"
               " 998 long; cpu 1 ticks 0\n")
ISOLATED_SKIP = "[isolated-core] skipped: no started AP is isolated\n"
SMP_OK = SMP_OK + MBOX_OK + TLB_OK + SMP_USER_OK + SMP_WAKE_OK + SMP_CPUTIME_OK + ISOLATED_OK
PREEMPT_OK = TIMER_OK + BUSY_OK + SCHED_OK
# The native ESP carries \\harland\\klog-dump, so the kernel dumps its crash
# ring before init: the dump must be exactly the kernel's serial output up to
# it, from the banner on (AGAST #1885).
# The boot-test mode (AGAST #1887): the ESP's \\harland\\boot-test marker (GRUB:
# the `boot-test` cmdline word) makes the kernel run its self-tests, one
# "[boot-test] PASS|FAIL <name>" line each and a summary. The gate requires
# every name in BOOT_TESTS to pass, among them channel-close and
# channel-debug-print, which the kernel used to skip as page faults.
BOOT_TESTS = (
    "cmdline", "vmm", "random", "crypto", "fde-layout", "fde-xts", "aes-ni", "higher-half", "heap", "ipc", "channel-close",
    "ipc-cap", "channel-debug-print",
    "munmap", "mmap-failure", "pmm-above-4g", "mmap-overlap", "mmap-cursor",
    "mmap-driver-window", "mmap-demand",
    "elf-loader", "clock-realtime", "sysret", "nmi-gs", "ist-nest", "nmi-nest", "cap-device", "shm-map", "shm-create", "block-key", "virtio-blk-read",
    "proc-create-init", "proc-pty-stress", "driver-enter", "driver-fault", "driver-preempt", "prof-sample", "simd-preempt", "simd-trap", "driver-reap", "drv-irq-wait", "drv-mmio-map", "drv-dma-alloc", "drv-dma-free", "console-poll", "shm-wait", "net-attach", "net-info", "shm-retire", "net-addr", "frame-ring", "spawn-pages", "drv-quiesce", "smp-user", "isolated-core",
)
BOOT_TEST_OK = "".join(f"[boot-test] PASS {t}\n" for t in BOOT_TESTS) + (
    f"[boot-test] {len(BOOT_TESTS)} passed, 0 failed\n"
)
KERNEL_BANNER = r"\n========================================\n    Hello from Harland!\n========================================\n"
# The entropy verdict random_init_and_report logs before the self-tests
# (AGAST #5596). The boot gate checks it against the CPU QEMU exposed.
ENTROPY_OK = r"\r  [OK] Entropy source: RDRAND\n"
ENTROPY_MIXED = r"\r  [OK] Entropy source: RDSEED+RDRAND (mixed)\n"
ENTROPY_NONE = r"\r  [!!] Entropy source: none (GetRandom fails)\n"
RING_DUMP_START = r"\n=== RING BUFFER DUMP (kernel log) ===\n"
RING_DUMP_END = r"\n=== END RING BUFFER ===\n"
# The kernel's log up to the dump (its boot-test lines included), then the
# dump repeating it.
RING_OK = (KERNEL_BANNER + ENTROPY_OK + BOOT_TEST_OK + RING_DUMP_START
           + KERNEL_BANNER + ENTROPY_OK + BOOT_TEST_OK + RING_DUMP_END)
PASSED = RING_OK + BLK_MODERN + PERSIST_OK + KEY_OK + PREEMPT_OK + SMP_OK + NET_NODEV + WRITE_EMPTY_OK + STAT_OK + DIR_OK + TMP_OK + SYS_OK + SPREAD_OK + SUITE_PASSED + INIT_EXIT


@pytest.fixture
def tree(tmp_path):
    """A copy of the script in a fake repo with a fake OS image in out/."""
    root = tmp_path / "repo"
    tools = root / "projects" / "harland" / "tools"
    tools.mkdir(parents=True)
    shutil.copy(REPO / BOOT_SCRIPT, tools / "test_tier1_boot.sh")
    # ...which sources the OS-image helper (AGAST #5062) and the shared
    # socket-dir picker (AGAST #4282).
    shutil.copy(REPO / "projects/harland/tools/os_out.sh", tools / "os_out.sh")
    shutil.copy(REPO / "projects/harland/tools/accel.sh", tools / "accel.sh")
    (root / "projects/ritz/tools").mkdir(parents=True)
    shutil.copy(REPO / "projects/ritz/tools/sock_dir.sh", root / "projects/ritz/tools/sock_dir.sh")
    (tools / "mkinitramfs.py").write_text(MKINITRAMFS_STUB)
    # The fake harland.elf is not a real binary: the red-zone check (AGAST
    # #4308) passes unless a test says otherwise.
    (tools / "check_no_red_zone.py").write_text("import sys\nsys.exit(0)\n")
    # The OS build tool and the MANIFEST checker it and the boot use.
    (root / "projects/indium/tools").mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "projects/indium/tools/os_build.py",
                root / "projects/indium/tools/os_build.py")
    shutil.copy(REPO / "projects/indium/tools/build_os.sh",
                root / "projects/indium/tools/build_os.sh")
    for name in ("indium_build.py", "phase.py"):
        shutil.copy(REPO / "projects/indium/tools" / name, root / "projects/indium/tools" / name)
    # The workspace the planner scans: indium's init is the image.
    (root / "rz.toml").write_text('[workspace]\nmembers = ["projects/*"]\n')
    (root / "projects/indium/ritz.toml").write_text(
        '[package]\nname = "indium"\n\n'
        '[[bin]]\nname = "init"\ntarget_os = "harland"\n')
    _plant_image(root, "ritz1_bootstrap")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    ovmf = tmp_path / "OVMF_CODE.fd"
    ovmf.write_bytes(b"")
    return {
        "root": root,
        "script": tools / "test_tier1_boot.sh",
        "stubs": stubs,
        "ovmf": ovmf,
        "tmp": tmp_path,
    }


def _plant_image(root: Path, compiler: str, *, tree_key: str = "") -> None:
    """The OS image the boot consumes: out/<compiler>/<profile>/ + MANIFEST."""
    out = root / "out" / compiler / "debug"
    (out / "initramfs").mkdir(parents=True, exist_ok=True)
    files = {}
    for rel, content in (
        ("harland.elf", b"\x7fELF-kernel"),
        ("BOOTX64.EFI", b"\x7fELF-loader"),
        ("initramfs/init.elf", b"\x7fELF-init"),
    ):
        p = out / rel
        p.write_bytes(content)
        files[rel] = hashlib.sha256(content).hexdigest()
    (out / "MANIFEST").write_text(json.dumps({
        "version": 1, "compiler": compiler, "profile": "debug",
        "source_tree": tree_key, "files": files,
    }))


def _stub(stubs: Path, name: str, body: str) -> None:
    p = stubs / name
    p.write_text(body)
    p.chmod(0o755)


def _run(
    tree,
    serial: str = "",
    *,
    qemu=True,
    qemu_img=True,
    full_path=True,
    env_extra=None,
    mode="native",
    poweroff=True,
) -> subprocess.CompletedProcess:
    stubs = tree["stubs"]
    if qemu:
        _stub(stubs, "qemu-system-x86_64", QEMU_STUB)
    if qemu_img:
        _stub(stubs, "qemu-img", QEMU_IMG_STUB)
    if full_path:
        path = f"{stubs}{os.pathsep}{os.environ['PATH']}"
    else:
        # Only what the script needs before its first tool check, so a real
        # qemu on this host can't satisfy it.
        os.symlink(shutil.which("dirname"), stubs / "dirname")
        path = str(stubs)
    env = {
        "PATH": path,
        "HOME": str(tree["tmp"]),
        "SKIP_BUILD": "1",
        "ACCEL": "kvm",
        "BOOT_TIMEOUT": "3",
        "OVMF_CODE": str(tree["ovmf"]),
        "STUB_LOG": str(tree["tmp"] / "stub.log"),
        "FAKE_SERIAL": serial,
        "FAKE_POWEROFF": "1" if poweroff else "0",
        "POWEROFF_WAIT": "2",
        **(env_extra or {}),
    }
    return subprocess.run(
        ["/bin/bash", str(tree["script"]), mode],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_setup_exit_code_is_ci_locals():
    """The script's 'missing tool' code must be the one ci_local reads as
    SETUP ERROR, or a runner without QEMU reads as a regression (exit 2 was
    a plain failure to ci_local)."""
    assert ci_local.EXIT_SETUP == 3


@pytest.mark.integration
def test_missing_qemu_is_a_setup_error(tree):
    r = _run(tree, qemu=False, qemu_img=False, full_path=False)
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "qemu-system-x86_64" in r.stderr


@pytest.mark.integration
def test_missing_qemu_img_is_a_setup_error(tree):
    """The boot needs qemu-img for its per-boot overlay. Unchecked, its
    absence surfaced as a boot that never reported a verdict: a FAIL."""
    r = _run(tree, qemu_img=False, full_path=False)
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "qemu-img" in r.stderr


@pytest.mark.integration
def test_missing_ovmf_is_a_setup_error(tree):
    r = _run(tree, PASSED, env_extra={"OVMF_CODE": str(tree["tmp"] / "nope.fd")})
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "OVMF" in r.stderr


@pytest.mark.integration
def test_all_tests_passed_passes_and_keeps_the_serial_log(tree):
    keep = tree["tmp"] / "logs"
    keep.mkdir()
    r = _run(tree, PASSED, env_extra={"KEEP_WORK": str(keep)})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS (native)" in r.stdout
    assert "ALL TESTS PASSED" in (keep / "native.log").read_text()


@pytest.mark.integration
def test_boot_attaches_a_keyboard_and_a_monitor_socket(tree):
    """The sendkey check needs a modern-only virtio-keyboard-pci and a
    monitor socket to inject the key through (AGAST #3438)."""
    r = _run(tree, PASSED)
    assert r.returncode == 0, r.stdout + r.stderr
    argv = (tree["tmp"] / "stub.log").read_text()
    assert "virtio-keyboard-pci" in argv
    assert "-monitor unix:" in argv


@pytest.mark.integration
def test_native_boot_attaches_a_modern_only_blk_with_1024_entry_queues(tree):
    """Without disable-legacy=on QEMU's virtio-blk is transitional and the
    driver takes the legacy I/O-port path; queue-size=1024 is what makes the
    256-entry cap matter (AGAST #3576)."""
    r = _run(tree, PASSED)
    assert r.returncode == 0, r.stdout + r.stderr
    argv = (tree["tmp"] / "stub.log").read_text()
    assert "virtio-blk-pci,drive=initramfs,disable-legacy=on,queue-size=1024" in argv


@pytest.mark.integration
@pytest.mark.parametrize(
    "blk_line",
    [
        r"[virtio-blk] Device 0 initialized (64 MB, legacy, queue 256)\n",
        r"[virtio-blk] Device 0 initialized (64 MB, modern, queue 1024)\n",
    ],
    ids=["legacy-transport", "queue-not-capped"],
)
def test_native_blk_not_modern_with_a_256_entry_queue_fails(tree, blk_line):
    r = _run(tree, blk_line + PERSIST_OK + KEY_OK + SUITE_PASSED + INIT_EXIT)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "virtio-blk did not come up over the modern transport" in r.stdout


@pytest.mark.integration
def test_all_tests_passed_reports_the_power_off(tree):
    r = _run(tree, PASSED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS (native): init exited and QEMU powered off" in r.stdout


@pytest.mark.integration
def test_qemu_that_never_powers_off_fails(tree):
    """init exited, but the machine hung instead of powering off: QEMU had to
    be stopped (AGAST #2755)."""
    r = _run(tree, PASSED, poweroff=False)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "PASS (native): init Tier-1 suite" in r.stdout
    assert "QEMU did not power off after init exited" in r.stdout


@pytest.mark.integration
def test_init_that_never_exits_fails(tree):
    """QEMU exiting is not enough: init itself must have exited."""
    r = _run(tree, BLK_MODERN + PERSIST_OK + KEY_OK + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (native): init did not exit" in r.stdout


@pytest.mark.integration
def test_native_boot_attaches_a_slow_persist_disk(tree):
    """A spin-count poll in virtio-blk timed out under host load (AGAST
    #4078); a second disk 100 ms slow per request pins that it waits on time,
    not on polls."""
    r = _run(tree, PASSED)
    assert r.returncode == 0, r.stdout + r.stderr
    argv = (tree["tmp"] / "stub.log").read_text()
    assert "latency-ns=100000000" in argv and "drive=persist" in argv


@pytest.mark.integration
def test_persistent_storage_that_never_came_up_fails(tree):
    r = _run(
        tree,
        BLK_MODERN
        + r"[virtio-blk] Read timeout\n  [!!] Persistent storage (persist_init failed)\n"
        + KEY_OK
        + SUITE_PASSED
        + INIT_EXIT,
    )
    assert r.returncode == 1, r.stdout + r.stderr
    assert "PASS (native): init Tier-1 suite" in r.stdout
    assert "persistent storage did not come up" in r.stdout


@pytest.mark.integration
def test_busy_children_that_ran_one_after_the_other_fail(tree):
    """ALL TESTS PASSED is not enough: init only sees both children exit 0.
    Without preemption the first runs to its end before the second starts
    (AGAST #3629)."""
    serial = (BLK_MODERN + PERSIST_OK + KEY_OK + TIMER_OK
              + r"[busy A] 1/2\n[busy A] 2/2\n[busy B] 1/2\n[busy B] 2/2\n"
              + SUITE_PASSED + INIT_EXIT)
    r = _run(tree, serial)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "PASS (native): init Tier-1 suite" in r.stdout
    assert "busy children barely interleaved, not preempted each step (AABB, 2 runs)" in r.stdout


def _busy(seq: str) -> str:
    """Serial lines for busy children that print one step each in seq order."""
    step = {"A": 0, "B": 0}
    out = []
    for tag in seq:
        step[tag] += 1
        out.append(f"[busy {tag}] {step[tag]}/8\n")
    return "".join(out)


# The Main Branch Validation failure of AGAST #4438: the two children were
# preempted (the [sched] counters are healthy) but each timeslice covered two
# steps, so the lines paired ABBAABBA... for 9 runs instead of alternating for
# 16. The interleave count is a relative-speed measure, not a preemption one.
BUSY_PAIRED_9 = _busy("ABBAABBAABBAABBA")
assert BUSY_PAIRED_9.count("[busy A]") == 8 and BUSY_PAIRED_9.count("[busy B]") == 8


@pytest.mark.integration
def test_busy_children_coarsely_paired_by_load_pass(tree):
    """The #4438 CI failure: healthy preemption, but the host gave each child
    two steps per timeslice, so the lines paired (ABBAABBA..., 9 runs). The
    run count must tolerate that; only the [sched] ratio proves the scheduler
    kept preempting."""
    serial = (RING_OK + BLK_MODERN + PERSIST_OK + KEY_OK + TIMER_OK
              + BUSY_PAIRED_9
              + SCHED_OK
              + SMP_OK + NET_NODEV + WRITE_EMPTY_OK + STAT_OK + DIR_OK + TMP_OK + SYS_OK + SPREAD_OK
              + SUITE_PASSED + INIT_EXIT)
    r = _run(tree, serial)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "two busy children preempted each other: ABBAABBAABBAABBA (9 runs" in r.stdout


@pytest.mark.integration
def test_busy_children_interleaved_but_one_ran_alone_fail(tree):
    """Interleave alone is timing-sensitive (AGAST #4332): the scheduler's own
    counters must also show it kept preempting. The #4332 regression gave one
    child 735 user ticks to the other's 98 (911 ticks, 195 preemptions), so the
    lines still interleaved in spurts but one child ploughed through alone:
    the other was runnable all along, so those ticks were contended."""
    serial = (BLK_MODERN + PERSIST_OK + KEY_OK + TIMER_OK
              + BUSY_OK
              + "[sched] 911 ticks, 246 switches, 195 preemptions, 840 contended ticks\n"
              + SUITE_PASSED + INIT_EXIT)
    r = _run(tree, serial)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "PASS (native): init Tier-1 suite" in r.stdout
    assert "one child ran alone: 840 contended ticks but only 195 preemptions" in r.stdout


@pytest.mark.integration
def test_ticks_spent_alone_do_not_count_against_preemption(tree):
    """A boot's total ticks include every tick a Tier-1 program runs alone
    (waiting on the 100 ms storage disk, say), where no preemption is
    possible. Those don't fail the #4332 check: only contended ticks, with
    two or more processes runnable, are held against the preemptions
    (AGAST #4832; #4830's /var test took the all-ticks ratio to 2.96)."""
    serial = (BLK_MODERN + PERSIST_OK + KEY_OK + TIMER_OK
              + BUSY_OK
              + "[sched] 810 ticks, 300 switches, 237 preemptions, 255 contended ticks\n"
              + SUITE_PASSED + INIT_EXIT)
    r = _run(tree, serial)
    assert "two busy children preempted each other" in r.stdout, r.stdout + r.stderr
    assert "ran alone" not in r.stdout


@pytest.mark.integration
def test_sched_counters_without_contended_ticks_fail(tree):
    """The kernel reports contended ticks; a log without them (an older
    kernel) has nothing to hold the preemptions against."""
    serial = (BLK_MODERN + PERSIST_OK + KEY_OK + TIMER_OK
              + BUSY_OK
              + "[sched] 356 ticks, 285 switches, 233 preemptions\n"
              + SUITE_PASSED + INIT_EXIT)
    r = _run(tree, serial)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "no [sched] tick/preemption counters" in r.stdout


@pytest.mark.integration
def test_busy_child_that_never_finished_fails(tree):
    serial = (BLK_MODERN + PERSIST_OK + KEY_OK + TIMER_OK
              + r"[busy A] 1/2\n[busy B] 1/2\n[busy A] 2/2\n"
              + SUITE_PASSED + INIT_EXIT)
    r = _run(tree, serial)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "busy children did not both finish" in r.stdout


@pytest.mark.integration
def test_no_calibrated_timer_fails(tree):
    serial = (BLK_MODERN + PERSIST_OK + KEY_OK
              + r"[busy A] 1/2\n[busy B] 1/2\n[busy A] 2/2\n[busy B] 2/2\n"
              + SMP_OK + SUITE_PASSED + INIT_EXIT)
    r = _run(tree, serial)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "no calibrated LAPIC timer tick" in r.stdout


@pytest.mark.integration
def test_missing_per_cpu_syscall_stack_verdict_fails(tree):
    """A boot must prove the per-CPU syscall stacks (AGAST #4192): without the
    self-test's verdict the boot fails, so an AP that never entered ring 3
    cannot pass silently."""
    serial = BLK_MODERN + PERSIST_OK + KEY_OK + PREEMPT_OK + SUITE_PASSED + INIT_EXIT
    r = _run(tree, serial)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "no per-CPU syscall stack verdict" in r.stdout


@pytest.mark.integration
@pytest.mark.parametrize(
    "mbox, verdict",
    [
        (MBOX_OK.replace("[mbox] round trip OK: cpu 3 answered 64 pings\n", ""),
         "2 of 3 APs answered the mailbox round trip"),
        (MBOX_OK.replace("[mbox] round trip OK: cpu 3 answered 64 pings\n",
                         "[mbox] round trip FAIL: cpu 3 answered 17 of 64 pings\n"),
         "an AP did not answer the BSP's pings over its mailbox"),
        (MBOX_OK.replace("cpu 3", "cpu 2"), "2 of 3 APs answered the mailbox round trip"),
    ],
    ids=["missing-ap", "ap-failed", "same-ap-twice"],
)
def test_every_ap_must_answer_the_mailbox_round_trip(tree, mbox, verdict):
    """Every AP -smp starts must answer the BSP's pings over its mailbox
    (AGAST #4879): one OK line per distinct AP, and no FAIL line."""
    r = _run(tree, PASSED.replace(MBOX_OK, mbox))
    assert r.returncode == 1, r.stdout + r.stderr
    assert verdict in r.stdout


@pytest.mark.integration
@pytest.mark.parametrize(
    "tlb, verdict",
    [
        (TLB_OK.replace("[tlb] owner unmap OK: cpu 3 saw the unmap\n", ""),
         "2 (owner), 3 (kernel) and 3 (lazy) of 3 APs passed"),
        (TLB_OK.replace("[tlb] lazy reload OK: cpu 3 saw the unmap\n", ""),
         "3 (owner), 3 (kernel) and 2 (lazy) of 3 APs passed"),
        (TLB_OK.replace("[tlb] owner unmap OK: cpu 2 saw the unmap\n",
                        "[tlb] owner unmap FAIL: cpu 2 read the stale frame\n"),
         "an AP missed an unmap"),
        (TLB_OK.replace("[tlb] lazy reload OK: cpu 2 saw the unmap\n",
                        "[tlb] lazy reload FAIL: cpu 2 read the stale frame\n"),
         "an AP missed an unmap"),
        (TLB_OK + "[vmm] vmm_free_pml4: PML4 0x7FE4F000 is still loaded on cpu 1: not freed\n",
         "a PML4 was freed while a CPU still had it loaded"),
    ],
    ids=["missing-ap", "missing-lazy", "stale-read", "stale-lazy-read",
         "freed-while-loaded"],
)
def test_every_ap_must_see_the_unmap(tree, tlb, verdict):
    """Every AP -smp starts must serve the owner-side unmap, invalidate its
    tagged entry at the next load (PCID, AGAST #4878), and see the kernel-half
    one (AGAST #4880): one OK line each per distinct AP, no FAIL, and
    vmm_free_pml4's lazy-CR3 assert never fires."""
    r = _run(tree, PASSED.replace(TLB_OK, tlb))
    assert r.returncode == 1, r.stdout + r.stderr
    assert verdict in r.stdout


@pytest.mark.integration
@pytest.mark.parametrize("line, rc", [("[mbox] no APs to ping\n" + TLB_NONE + SMP_USER_NONE, 0),
                                      ("[mbox] no APs to ping\n" + SMP_USER_NONE, 1),
                                      ("[mbox] no APs to ping\n" + TLB_NONE, 1), ("", 1)],
                         ids=["said", "tlb-silent", "smp-user-silent", "silent"])
def test_one_cpu_must_say_it_has_no_ap_to_ping(tree, line, rc):
    """At -smp 1 there is no AP: the kernel says so, and silence fails. Nor
    does it run the SMP syscall-stack self-test (init_smp needs an AP)."""
    r = _run(tree, PASSED.replace(SMP_OK, line), env_extra={"QEMU_SMP": "1"})
    assert r.returncode == rc, r.stdout + r.stderr
    assert "PASS (native): one CPU, no SMP syscall-stack self-test to run" in r.stdout
    if rc == 0:
        assert "PASS (native): one CPU, no AP to ping over the mailbox" in r.stdout
        assert "PASS (native): one CPU, no AP for the owner unmap" in r.stdout
        assert "PASS (native): one CPU, the pinned spawn ran on the BSP" in r.stdout


@pytest.mark.integration
@pytest.mark.parametrize(
    "line, verdict",
    [
        ("", "no concurrent-syscalls verdict for a process on cpu 3 (got: none)"),
        (SMP_USER_OK.replace("cpu3", "cpu2"), "no concurrent-syscalls verdict for a process on cpu 3"),
        (SMP_USER_OK.replace("cpu0 100000", "cpu0 99999"), "no concurrent-syscalls verdict for a process on cpu 3"),
        (SMP_USER_OK + "[smp-user] FAIL: forwarded bumps were lost: two CPUs ran a BSP-owned row at once\n",
         "the smp-user boot test failed"),
    ],
    ids=["silent", "not-the-last-ap", "inexact", "failed"],
)
def test_a_process_pinned_to_the_last_ap_must_make_its_syscalls(tree, line, verdict):
    """The smp-user boot test (AGAST #4881): a process pinned to the last AP
    and one on the BSP each made 100000 forwarded and 100000 local syscalls
    at once, every count exact, and no FAIL line."""
    r = _run(tree, PASSED.replace(SMP_USER_OK, line))
    assert r.returncode == 1, r.stdout + r.stderr
    assert verdict in r.stdout


@pytest.mark.integration
@pytest.mark.parametrize(
    "line, verdict",
    [
        ("", "no cross-CPU wake verdict for a process on cpu 3 (got: none)"),
        (SMP_WAKE_OK.replace("cpu 3 by", "cpu 2 by"), "no cross-CPU wake verdict for a process on cpu 3"),
        (SMP_WAKE_OK.replace("by cpu 3", "by cpu 2"), "no cross-CPU wake verdict for a process on cpu 3"),
        ("[smp-user] FAIL: the BSP waiter was not woken from cpu 3\n", "the smp-user boot test failed"),
    ],
    ids=["silent", "woken-elsewhere", "woken-by-another", "failed"],
)
def test_a_wake_must_cross_cpus_both_ways(tree, line, verdict):
    """Test (b) of the smp-user boot test (AGAST #4881): a process parked on
    the last AP is woken by one on the BSP and resumes on its AP, and a
    process parked on the BSP is woken from that AP."""
    r = _run(tree, PASSED.replace(SMP_WAKE_OK, line))
    assert r.returncode == 1, r.stdout + r.stderr
    assert verdict in r.stdout


@pytest.mark.integration
@pytest.mark.parametrize(
    "line, verdict",
    [
        ("", "no busy/idle verdict for cpu 3 (got: none)"),
        (SMP_CPUTIME_OK.replace("cpu 3 busy", "cpu 2 busy"), "no busy/idle verdict for cpu 3"),
        ("[smp-user] cpu time OK: cpu 3 busy 100%\n", "no busy/idle verdict for cpu 3"),
        ("[smp-user] FAIL: a quiet AP did not read idle\n", "the smp-user boot test failed"),
    ],
    ids=["silent", "another-cpu", "no-idle-half", "failed"],
)
def test_a_spinning_ap_must_read_busy_and_a_quiet_one_idle(tree, line, verdict):
    """Test (d) of the smp-user boot test: the spinner's AP read busy and,
    with a third CPU, a quiet AP read idle."""
    r = _run(tree, PASSED.replace(SMP_CPUTIME_OK, line))
    assert r.returncode == 1, r.stdout + r.stderr
    assert verdict in r.stdout


@pytest.mark.integration
@pytest.mark.parametrize(
    "line",
    [
        "",
        ISOLATED_OK.replace("ticks 0", "ticks 12"),
        ISOLATED_OK.replace("OK: cpu 1", "OK: cpu 2"),
        ISOLATED_OK.replace("shared cpu 3", "shared cpu 2"),
        ISOLATED_SKIP,
    ],
    ids=["silent", "ticked", "another-cpu", "another-shared-cpu", "skipped"],
)
def test_an_isolated_core_must_take_no_tick(tree, line):
    """The isolated-core boot test (docs/NETWORK_FASTPATH.md F5): at four
    CPUs the boot isolates cpu 1, and a thread pinned there took no timer
    tick while it was compared with two sharing the last AP."""
    r = _run(tree, PASSED.replace(ISOLATED_OK, line))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "no isolated-core verdict for cpu 1 against cpu 3" in r.stdout


@pytest.mark.integration
def test_one_cpu_with_an_smp_verdict_fails(tree):
    """At one CPU the kernel runs no SMP self-test, so a verdict is news."""
    r = _run(tree, PASSED.replace(MBOX_OK, "[mbox] no APs to ping\n"), env_extra={"QEMU_SMP": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "one CPU, but the SMP self-test said something" in r.stdout


@pytest.mark.integration
def test_ring_ok_passes(tree):
    r = _run(tree, PASSED)
    assert "PASS (native): the crash ring holds all" in r.stdout, r.stdout + r.stderr


@pytest.mark.integration
def test_entropy_verdict_missing_fails(tree):
    """A boot on a CPU with an instruction must log which source seeded the
    CSPRNG (AGAST #5596); a boot that logs no verdict fails."""
    r = _run(tree, PASSED.replace(ENTROPY_OK, ""))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "no single entropy-source verdict" in r.stdout


@pytest.mark.integration
def test_entropy_absent_verdict_passes_only_with_both_hidden(tree):
    """With RDRAND and RDSEED hidden the kernel logs none and GetRandom
    refuses; the gate accepts that, and only when both flags are off."""
    serial = PASSED.replace(ENTROPY_OK, ENTROPY_NONE)
    r = _run(tree, serial, env_extra={"QEMU_CPU": "Haswell-v1,-rdrand,-rdseed"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "no RDRAND/RDSEED; GetRandom refuses" in r.stdout
    r = _run(tree, serial)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "kernel reports no entropy but QEMU exposes RDRAND/RDSEED" in r.stdout


@pytest.mark.integration
def test_entropy_mixed_verdict_required_when_both_are_on(tree):
    """The both-present gate: ENTROPY_EXPECT=both accepts only the log line
    saying the two instructions were mixed, not one of them alone."""
    env = {"QEMU_CPU": "Haswell-v1,+rdseed", "ENTROPY_EXPECT": "both"}
    r = _run(tree, PASSED.replace(ENTROPY_OK, ENTROPY_MIXED), env_extra=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "RDSEED and RDRAND both present and mixed" in r.stdout
    r = _run(tree, PASSED, env_extra=env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "expected RDRAND+RDSEED mixed" in r.stdout


@pytest.mark.integration
def test_no_ring_dump_fails(tree):
    """Without the \\harland\\klog-dump ring dump the boot fails (AGAST #1885)."""
    r = _run(tree, PASSED.replace(RING_OK, KERNEL_BANNER))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "no ring buffer dump" in r.stdout + r.stderr


@pytest.mark.integration
def test_message_missing_from_the_ring_fails(tree):
    """A kernel line that reached serial but not the ring (the old prints())
    makes the dump disagree with the log before it."""
    serial = PASSED.replace(
        RING_OK,
        KERNEL_BANNER + r"Total pages: 523926\n" + RING_DUMP_START + KERNEL_BANNER + RING_DUMP_END,
    )
    r = _run(tree, serial)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "serial and ring disagree" in r.stdout + r.stderr


@pytest.mark.integration
def test_suite_passed_but_key_never_arrived_fails(tree):
    """ALL TESTS PASSED is not enough: init's input check skips without a
    key, so the script itself must see the key reach the kernel and init."""
    r = _run(tree, BLK_MODERN + r"  [OK] VirtIO input device\n" + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "PASS (native): init Tier-1 suite" in r.stdout
    assert "injected key A never reached the kernel input queue" in r.stdout


@pytest.mark.integration
@pytest.mark.parametrize("tool", NET_TOOLS)
def test_net_tool_that_did_not_answer_nodev_fails(tree, tool):
    """A net tool that exits 19 without NetAttach's NoDev line (or that
    reached the kernel undeclared) fails the gate, though the suite passed."""
    bad = rf"[test] {tool} nodev ... PASS (exit=19)\n"
    good = rf"[test] {tool} nodev ... {tool}: NetAttach: Errno.NoDev (no network service) (-19)\nPASS (exit=19)\n"
    r = _run(tree, PASSED.replace(good, bad))
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"FAIL (native): {tool} did not exit 19 (Errno.NoDev)" in r.stdout


@pytest.mark.integration
def test_write_empty_on_tmp_alone_fails(tree):
    """write_empty_test passes with only /tmp when /var/boots is missing; a
    boot whose storage disk came up must not pass that way (AGAST #4830)."""
    tmp_only = r"[test] write_empty_test ... [write_empty_test] PASS: /tmp (no storage disk, /var skipped)\nPASS (exit=0)\n"
    r = _run(tree, PASSED.replace(WRITE_EMPTY_OK, tmp_only))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (native): write_empty_test did not pass on both /tmp and /var" in r.stdout


@pytest.mark.integration
def test_stat_on_tmp_alone_fails(tree):
    """stat_test passes with only /tmp when /var/boots is missing; a boot
    whose storage disk came up must not pass that way (AGAST #4832)."""
    tmp_only = r"[test] stat_test ... [stat_test] PASS: /tmp (no storage disk, /var skipped)\nPASS (exit=0)\n"
    r = _run(tree, PASSED.replace(STAT_OK, tmp_only))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (native): stat_test did not pass on both /tmp and /var" in r.stdout


@pytest.mark.integration
def test_dir_on_tmp_alone_fails(tree):
    """dir_test passes with only /tmp when /var/boots is missing; a boot
    whose storage disk came up must not pass that way (AGAST #4947)."""
    tmp_only = r"[test] dir_test ... [dir_test] PASS: /tmp (no storage disk, /var skipped)\nPASS (exit=0)\n"
    r = _run(tree, PASSED.replace(DIR_OK, tmp_only))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (native): dir_test did not pass on both /tmp and /var" in r.stdout


@pytest.mark.integration
def test_no_tmp_test_pass_fails(tree):
    """A boot whose tmp_test didn't pass fails on it by name, not just by the
    suite's count (AGAST #4957)."""
    failed = r"[test] tmp_test ... [tmp_test] FAIL step 1: no TMPDIR in the environment\nFAIL (expected 0, got 1)\n"
    r = _run(tree, PASSED.replace(TMP_OK, failed))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (native): no '[tmp_test] PASS: /tmp write, read, list, remove, rename'" in r.stdout


@pytest.mark.integration
def test_net_call_reaching_the_kernel_undeclared_fails(tree):
    r = _run(tree, r"[syscall] unknown: 228\n" + PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "a net call reached the kernel undeclared" in r.stdout


@pytest.mark.integration
def test_keyboard_that_never_came_up_fails(tree):
    r = _run(tree, BLK_MODERN + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "virtio-keyboard-pci did not come up" in r.stdout


@pytest.mark.integration
def test_kernel_panic_fails(tree):
    r = _run(tree, r"[kmain] start\nKERNEL PANIC: planted\n")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (native)" in r.stdout


def _dump(stdout: str, verdict: str) -> str:
    """What no_exception printed: its header line through its verdict."""
    head = "around the first EXCEPTION or KERNEL PANIC -----\n"
    assert head in stdout and verdict in stdout, stdout
    return stdout.split(head, 1)[1].split(verdict, 1)[0]


@pytest.mark.integration
def test_kernel_panic_prints_the_panic_and_the_boot_lines_before_it(tree):
    """AGAST #4856: a grub-reboot boot panicked before init, and the step
    printed only "kernel exception during boot": the tail starts at init's
    suite and the dump at an EXCEPTION line, so a KERNEL PANIC showed
    neither its message nor the boot lines that led to it."""
    r = _run(
        tree,
        r"  [..] Physical memory[pmm] no room below 1 GiB for a 4 KiB bitmap\r\n"
        r"\r  [!!] Physical memory (no bitmap)\n"
        r"  [..] Kernel heap\r  [!!] Kernel heap (init failed)\n"
        r"\n*** KERNEL PANIC ***\nkernel heap corrupt after vfs_init\n",
        poweroff=False,
    )
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (native): kernel panic during boot" in r.stdout
    out = _dump(r.stdout, "FAIL (native): kernel panic")
    for line in ("[pmm] no room below 1 GiB", "[!!] Kernel heap (init failed)",
                 "*** KERNEL PANIC ***", "kernel heap corrupt after vfs_init"):
        assert line in out, r.stdout


@pytest.mark.integration
def test_exception_prints_its_register_dump(tree):
    """An exception other than a page fault has no CR2 line: its dump runs
    to the registers, and so must what the step prints (AGAST #4856)."""
    r = _run(
        tree,
        r"[kmain] start\n\n!!! EXCEPTION !!!\nVector: 13 (General Protection)\n"
        r"RIP: 0xFFFFFFFF80101234\n\nRegisters:\nRAX: 0x0\n",
        poweroff=False,
    )
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (native): kernel exception during boot" in r.stdout
    out = _dump(r.stdout, "FAIL (native): kernel exception")
    for line in ("[kmain] start", "Vector: 13 (General Protection)",
                 "RIP: 0xFFFFFFFF80101234", "RAX: 0x0"):
        assert line in out, r.stdout


@pytest.mark.integration
def test_exception_fails_even_if_the_suite_passed(tree):
    r = _run(tree, r"EXCEPTION: #GP\nRIP=0x1\nCR2=0\n" + PASSED)
    assert r.returncode == 1, r.stdout + r.stderr


@pytest.mark.integration
def test_no_verdict_before_the_timeout_fails(tree):
    r = _run(tree, r"[kmain] start\n", poweroff=False)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "did not report ALL TESTS PASSED" in r.stdout
    assert "no verdict within 3s (BOOT_TIMEOUT)" in r.stdout


@pytest.mark.integration
def test_serial_log_that_stops_growing_is_a_hang(tree):
    """A hang is a log that stops growing for BOOT_STALL seconds, however
    long the cap: a fixed 60 s cap failed live boots on a loaded host (AGAST
    #4078), so the cap went up and this is what catches a real hang."""
    r = _run(
        tree,
        r"[kmain] start\n",
        poweroff=False,
        env_extra={"BOOT_STALL": "2", "BOOT_TIMEOUT": "20"},
    )
    assert r.returncode == 1, r.stdout + r.stderr
    assert "hung: serial output stopped for 2s (BOOT_STALL)" in r.stdout
    assert "serial tail: [kmain] start" in r.stdout


@pytest.mark.integration
def test_failed_suite_fails(tree):
    r = _run(tree, r"  Results: 9 passed, 1 failed\n  TESTS FAILED\n")
    assert r.returncode == 1, r.stdout + r.stderr


def _stub_rz(tree, rc: int) -> None:
    _stub(tree["root"], "rz", f"#!/usr/bin/env bash\nexit {rc}\n")


@pytest.mark.integration
def test_build_missing_a_toolchain_binary_is_a_setup_error(tree):
    """`rz build` exits EXIT_SETUP when e.g. lld-link is absent; the script
    used to turn that into a FAIL. No pre-built image: build_os.sh builds."""
    shutil.rmtree(tree["root"] / "out")
    _stub_rz(tree, ci_local.EXIT_SETUP)
    r = _run(tree, PASSED, env_extra={"SKIP_BUILD": "0"})
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr


@pytest.mark.integration
def test_build_failure_is_a_failure(tree):
    shutil.rmtree(tree["root"] / "out")
    _stub_rz(tree, 1)
    r = _run(tree, PASSED, env_extra={"SKIP_BUILD": "0"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: build of harland failed" in r.stdout


@pytest.mark.integration
def test_red_zone_use_fails_before_booting(tree):
    """AGAST #4308: the kernel is checked for red-zone use, and a kernel
    that uses it fails the boot test."""
    (tree["root"] / "projects/harland/tools/check_no_red_zone.py").write_text(
        "import sys\nprint('FAIL: uses the red zone')\nsys.exit(1)\n")
    r = _run(tree, PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: uses the red zone" in r.stdout
    assert "ALL TESTS PASSED" not in r.stdout


@pytest.mark.integration
def test_missing_build_output_is_a_failure_not_a_setup_error(tree):
    (tree["root"] / "out" / "ritz1_bootstrap" / "debug" / "harland.elf").unlink()
    r = _run(tree, PASSED)
    assert r.returncode == 1, r.stdout + r.stderr


# --------------------------------------------------------------------------
# AGAST #1848 (M2.2): the boot again, on the image ritz1_bootstrap builds
# --------------------------------------------------------------------------
#
# main.yml's bootstrap job builds ritz1_bootstrap and ritz1, so it builds the
# OS image once per compiler (build_os.sh) and boots each with COMPILER=<name>.
# COMPILER makes the boot consume out/<compiler>/<profile>/ read-only and
# refuse (os_build.py check) an image whose MANIFEST names another compiler or
# a different source tree. Without that check, a stale image would boot and
# pass as "<name>'s image" while <name> had built nothing.

COMPILERS = ("ritz1_bootstrap", "ritz1")
BUILD_STEP = "Build ritz1_bootstrap + ritz1"


# --------------------------------------------------------------------------
# Wiring: main.yml's bootstrap jobs (AGAST #5901: the toolchain job, then
# selfhosted-os, which needs it and boots the images)
# --------------------------------------------------------------------------


def _bootstrap() -> list[dict]:
    spec = yaml.safe_load(ci_local.WORKFLOW.read_text())
    return [s for j in ci_local.BOOTSTRAP_JOBS for s in spec["jobs"][j]["steps"]]


def _boot_steps(steps: list[dict]) -> dict[str, int]:
    """{compiler: index} of the bootstrap steps that boot a ritz1-family image."""
    found: dict[str, int] = {}
    for i, s in enumerate(steps):
        run = str(s.get("run", ""))
        if BOOT_SCRIPT not in run:
            continue
        for c in COMPILERS:
            if f"COMPILER={c} " in run:
                assert c not in found, f"two bootstrap steps boot the {c} image"
                found[c] = i
    return found


def test_bootstrap_boots_each_self_hosted_image_once():
    found = _boot_steps(_bootstrap())
    assert sorted(found) == sorted(COMPILERS), found


def test_boots_come_after_the_compilers_are_built():
    steps = _bootstrap()
    build = [i for i, s in enumerate(steps) if s.get("name") == BUILD_STEP]
    assert len(build) == 1
    assert all(i > build[0] for i in _boot_steps(steps).values())


def test_boot_step_is_a_real_gate():
    """Both boots (native and GRUB), no escape hatch, a bound, and not a step
    ci_local would skip as setup, for each compiler."""
    steps = _bootstrap()
    for compiler in COMPILERS:
        _assert_real_boot_gate(steps[_boot_steps(steps)[compiler]])


def _assert_real_boot_gate(step: dict) -> None:
    assert not step.get("continue-on-error", False)
    assert "|| true" not in step["run"]
    assert "SKIP_BUILD=1" in step["run"], "the step must consume the OS image, not build it"
    assert step.get("working-directory", ".") == "."
    assert 0 < int(step.get("timeout-minutes", 0)) <= 10
    assert "test_tier1_boot.sh native" not in step["run"]
    assert "test_tier1_boot.sh grub" not in step["run"]
    parsed = [
        s for s in ci_local.load_steps()
        if s.job in ci_local.BOOTSTRAP_JOBS and s.name == step["name"]
    ]
    assert len(parsed) == 1 and not parsed[0].is_setup


def test_boot_tools_installed_in_bootstrap_as_a_setup_step():
    steps = _bootstrap()
    installs = [i for i, s in enumerate(steps) if INSTALL_SCRIPT in str(s.get("run", ""))]
    assert len(installs) == 1
    assert installs[0] < min(_boot_steps(steps).values())
    parsed = [
        s for s in ci_local.load_steps()
        if s.job in ci_local.BOOTSTRAP_JOBS and INSTALL_SCRIPT in s.run
    ]
    assert len(parsed) == 1 and parsed[0].is_setup


def test_each_boot_keeps_its_own_serial_logs_and_they_are_uploaded():
    """native.log/grub.log per compiler: one shared KEEP_WORK would let the
    second boot overwrite the first's logs."""
    steps = _bootstrap()
    dirs = set()
    for c, i in _boot_steps(steps).items():
        run = steps[i]["run"]
        assert f"boot-logs/{c}" in run and "KEEP_WORK=" in run
        dirs.add(c)
    assert len(dirs) == len(COMPILERS)
    last = max(_boot_steps(steps).values())
    uploads = [
        s for s in steps[last + 1:]
        if "actions/upload-artifact" in str(s.get("uses", ""))
        and "boot-logs" in str(s.get("with", {}).get("path", ""))
    ]
    assert len(uploads) == 1 and uploads[0].get("if") == "always()"


# --------------------------------------------------------------------------
# Verdicts: COMPILER in the script, against the stub QEMU
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_a_bare_boot_refuses_a_ritz0_image(tree):
    """Naming no compiler boots ritz1_bootstrap's image: ritz0's alone is
    not enough."""
    shutil.rmtree(tree["root"] / "out" / "ritz1_bootstrap")
    _plant_image(tree["root"], "ritz0")
    r = _run(tree, PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "build_os.sh ritz1_bootstrap" in r.stdout + r.stderr


@pytest.mark.integration
@pytest.mark.parametrize("var", ["COMPILER", "RZ_OS_COMPILER"])
def test_ritz0_boots_only_when_named(tree, var):
    shutil.rmtree(tree["root"] / "out" / "ritz1_bootstrap")
    _plant_image(tree["root"], "ritz0")
    r = _run(tree, PASSED, env_extra={var: "ritz0"})
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.integration
def test_image_built_by_the_compiler_passes(tree):
    _plant_image(tree["root"], "ritz1_bootstrap")
    r = _run(tree, PASSED, env_extra={"COMPILER": "ritz1_bootstrap"})
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.integration
def test_image_built_by_another_compiler_fails(tree):
    """A boot under COMPILER refuses an image whose MANIFEST names another
    compiler (AGAST #5062's out/ directory is the compiler)."""
    _plant_image(tree["root"], "ritz1_bootstrap")
    out = tree["root"] / "out" / "ritz1_bootstrap" / "debug" / "MANIFEST"
    record = json.loads(out.read_text())
    record["compiler"] = "ritz0"
    out.write_text(json.dumps(record))
    r = _run(tree, PASSED, env_extra={"COMPILER": "ritz1_bootstrap"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "was built by ritz0, not ritz1_bootstrap" in r.stdout + r.stderr


@pytest.mark.integration
def test_image_without_a_manifest_fails(tree):
    _plant_image(tree["root"], "ritz1_bootstrap")
    (tree["root"] / "out" / "ritz1_bootstrap" / "debug" / "MANIFEST").unlink()
    r = _run(tree, PASSED, env_extra={"COMPILER": "ritz1_bootstrap"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "no MANIFEST" in r.stdout + r.stderr


@pytest.mark.integration
def test_unknown_compiler_is_bad_usage(tree):
    r = _run(tree, PASSED, env_extra={"COMPILER": "gcc"})
    assert r.returncode == 2, r.stdout + r.stderr


@pytest.mark.integration
def test_build_passes_the_compiler_to_the_os_build(tree):
    """COMPILER names the image: os_out_build runs build_os.sh with it."""
    _plant_image(tree["root"], "ritz1")
    log = tree["tmp"] / "build-os.log"
    _stub(tree["root"] / "projects" / "indium" / "tools", "build_os.sh",
          f'#!/usr/bin/env bash\necho "$@" >> {log}\n')
    r = _run(tree, PASSED, env_extra={"SKIP_BUILD": "0", "COMPILER": "ritz1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert log.read_text().splitlines() == ["ritz1"]


# --------------------------------------------------------------------------
# Boot-test mode (AGAST #1887): the kernel's self-tests are asserted
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_native_esp_carries_the_boot_test_marker(tree):
    r = _run(tree, PASSED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ESP ./harland/boot-test" in (tree["tmp"] / "stub.log").read_text()
    # ...and \\harland\\smp-user, the boot test of processes on APs (#4881).
    assert "ESP ./harland/smp-user" in (tree["tmp"] / "stub.log").read_text()
    # ...and \\harland\\cmdline, which isolates cpu 1 at four CPUs (F5).
    assert "ESP ./harland/cmdline" in (tree["tmp"] / "stub.log").read_text()
    assert f"PASS (native): {len(BOOT_TESTS)} kernel boot self-tests passed" in r.stdout


def test_grub_boots_pass_boot_test_on_the_cmdline():
    """GRUB has no ESP marker for the kernel to see: the multiboot2 cmdline
    carries the same option."""
    text = (REPO / BOOT_SCRIPT).read_text()
    assert "multiboot2 /boot/harland.elf boot-test smp-user $ISOLATE_WORD;" in text


@pytest.mark.integration
def test_no_boot_test_summary_fails(tree):
    """A kernel that ran no self-tests (or never reached the summary) fails."""
    r = _run(tree, PASSED.replace(BOOT_TEST_OK, ""))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (native): no boot-test summary" in r.stdout


@pytest.mark.integration
def test_a_failed_boot_test_fails(tree):
    serial = PASSED.replace("PASS heap\n", "FAIL heap\n").replace(
        f"{len(BOOT_TESTS)} passed, 0 failed", f"{len(BOOT_TESTS) - 1} passed, 1 failed"
    )
    r = _run(tree, serial)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (native): boot self-tests failed: heap" in r.stdout


@pytest.mark.integration
@pytest.mark.parametrize("name", ["channel-close", "channel-debug-print"])
def test_a_skipped_boot_test_fails(tree, name):
    """The two IPC calls the kernel skipped as page faults must run: a boot
    that leaves one out fails even with a clean summary."""
    serial = PASSED.replace(f"[boot-test] PASS {name}\n", "").replace(
        f"{len(BOOT_TESTS)} passed", f"{len(BOOT_TESTS) - 1} passed"
    )
    r = _run(tree, serial)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"FAIL (native): boot self-tests missing: {name}" in r.stdout


@pytest.mark.integration
def test_boot_test_lines_repeated_by_the_ring_dump_count_once(tree):
    """The \\harland\\klog-dump ring dump repeats the kernel's log, its
    [boot-test] lines included: the gate reads them only before the dump."""
    assert PASSED.count("[boot-test] PASS heap") == 2
    r = _run(tree, PASSED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"PASS (native): {len(BOOT_TESTS)} kernel boot self-tests passed" in r.stdout


@pytest.mark.integration
def test_no_spread_line_fails(tree):
    """Every suite test passed, but spread_test never said its loops reached
    every started CPU: the boot fails, naming it."""
    r = _run(tree, PASSED.replace(SPREAD_OK, ""))
    assert r.returncode != 0, r.stdout + r.stderr
    assert "spread_test did not report PASS" in r.stdout
