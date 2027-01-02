#!/usr/bin/env python3
"""CI must boot harland to an rzsh prompt and drive it over serial (AGAST #4252).

projects/harland/tools/test_shell_boot.sh boots the `make -C projects/indium
shell` userspace (indium's /bin/init, with `-- mode=shell` in the ESP's
harland/cmdline) under OVMF, and tools/shell_session.py types a scripted
session on COM1: echo, pwd, cd /bin, ls, cat /etc/motd, a command after cat
exits, then `exit`, which returns to init's shell mode ("[init] Shell
exited", #1882); init then exits and the VM powers off.

These tests pin, as test_ci_nvme_boot.py does for its boot:

  * the wiring: the step runs after the NVMe boots and before the log
    upload, gates for real and has a timeout; `make shell` boots the same
    image on the interactive COM1 (isa-serial baudbase 921600);
  * the verdicts: a missing tool is a SETUP ERROR (exit 3), a missing prompt
    or a wrong answer is exit 1. The script runs against a stub QEMU that
    plays a guest on the serial socket, so no QEMU, OVMF or kernel build is
    needed.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_shell_boot.py -q
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402
from case_table import assert_rows  # noqa: E402

REPO = ci_local.REPO_ROOT
SHELL_SCRIPT = "projects/harland/tools/test_shell_boot.sh"
SUITE_SCRIPT = "projects/harland/tools/session_suite.sh"
NVME_SCRIPT = "projects/harland/tools/test_nvme_boot.sh"

# A guest on the serial socket: connects to the -chardev socket path, prints
# $FAKE_BANNER, then answers each typed line from the JSON map $FAKE_REPLIES
# (missing: no output) followed by its prompt: the working directory `cd`
# last set, then "> ", as rzsh's, or $FAKE_PROMPT. `exit` sends $FAKE_EXIT and
# exits with $FAKE_EXIT_RC (0 = a guest power-off); `reboot` sends
# $FAKE_REBOOT and exits with $FAKE_REBOOT_RC (0 = a reset under
# -no-reboot). Every argv goes to $STUB_LOG.
#
# It is a terminal too: DEL rubs out a byte (BS SP BS), `cat` is
# blocked in a cooked read (each line it reads is echoed back), `spin` and
# the endless loops never prompt; Ctrl-C prints ^C and ends either one at a fresh prompt (or
# drops the line at the prompt). $FAKE_NO_RUBOUT=1 takes DEL as a byte and
# $FAKE_NO_INTR=PROGRAM has that one ignore Ctrl-C.
#
# With RZSH_DEBUG_TTY_WINDOW=1 set, an external command first prints
# "rzsh: tty window" and waits in a cooked read: Ctrl-C there is echoed and
# dropped, Enter runs the command. $FAKE_WINDOW_KILLS=1 is the bug: that
# Ctrl-C kills rzsh, and init's shell mode and the kernel shut down.
QEMU_STUB = r"""#!/usr/bin/env python3
import json, os, posixpath, socket, sys, time
open(os.environ["STUB_LOG"], "a").write(" ".join(sys.argv[1:]) + "\n")
args = sys.argv[1:]
path = [a for a in args if a.startswith("socket,id=con,")][0].split("path=")[1].split(",")[0]
s = socket.socket(socket.AF_UNIX)
s.connect(path)
cwd = "/"


def prompt():
    # rzsh's: the working directory, then "> "; $FAKE_PROMPT replaces it.
    return os.environ.get("FAKE_PROMPT", cwd + "> ").encode()


replies = json.loads(os.environ.get("FAKE_REPLIES", "{}"))
rubout = os.environ.get("FAKE_NO_RUBOUT") != "1"
deaf = os.environ.get("FAKE_NO_INTR")
window_kills = os.environ.get("FAKE_WINDOW_KILLS") == "1"
window = False


def reply(cmd):
    # A list answers a repeated command (pwd) in order; its last item repeats.
    r = replies.get(cmd, "")
    if isinstance(r, list):
        r = r.pop(0) if len(r) > 1 else r[0]
    return r.replace("\n", "\r\n").encode()


s.sendall(os.environ.get("FAKE_BANNER", "").encode())
if os.environ.get("FAKE_NO_PROMPT") == "1":
    time.sleep(30)
    sys.exit(1)
s.sendall(prompt())
line = b""
fg = None  # the running program that has not prompted: "cat" or "spin",
          # or ("window", cmd): rzsh held before spawning cmd
while True:
    b = s.recv(1)
    if not b:
        sys.exit(1)
    if b == b"\x03" and isinstance(fg, tuple):
        s.sendall(b"^C\r\n")
        line = b""
        if window_kills:
            s.sendall(b"[init] Shell exited\r\n[exit] init exited with code 0, powering off\r\n"
                      b"[keys] home keys wiped before poweroff: 0 held\r\n"
                      b"[fde] block keys wiped before poweroff: none installed\r\n")
            s.close()
            sys.exit(0)
        continue
    if b == b"\x03" and (fg is None or fg != deaf):
        s.sendall(b"^C\r\n" + prompt())
        line, fg = b"", None
        continue
    if b == b"\x7f" and rubout:
        if line:
            line = line[:-1]
            s.sendall(b"\x08 \x08")
        continue
    if b != b"\r":
        s.sendall(b)  # echo, as rzsh (and cooked mode) does
        line += b
        continue
    cmd, line = line.decode(), b""
    if isinstance(fg, tuple):  # the window's read ends; rzsh spawns
        s.sendall(b"\r\n" + reply(fg[1]) + prompt())
        fg = None
        continue
    if fg == "cat":  # cooked mode echoes CR as CR LF; cat writes the line
        s.sendall(b"\r\n" + cmd.encode() + b"\n")
        continue
    s.sendall(b"\r\r\n")
    if fg:
        continue
    if cmd == "exit":
        s.sendall(os.environ.get("FAKE_EXIT", "").encode())
        s.close()
        sys.exit(int(os.environ.get("FAKE_EXIT_RC", "0")))
    if cmd == "reboot":
        s.sendall(os.environ.get("FAKE_REBOOT", "").encode())
        s.close()
        sys.exit(int(os.environ.get("FAKE_REBOOT_RC", "0")))
    if cmd in ("cat", "cat 2> /tmp/ctrlc-err", "cat | cat"):  # each blocked in a read
        fg = "cat"
        continue
    if cmd in ("RZSH_DEBUG_TTY_WINDOW=1", "unset RZSH_DEBUG_TTY_WINDOW"):
        window = not cmd.startswith("unset")
        s.sendall(prompt())
        continue
    if window and cmd == "cat /etc/motd":
        fg = ("window", cmd)
        s.sendall(b"rzsh: tty window\r\n")
        continue
    if cmd in ("while true; do sleep 1; done", "while pwd; do pwd; done > /dev/null",
               "while echo; do echo turn; done"):
        fg = "loop"
        continue
    if cmd == "/test/spin":
        fg = "spin"
        s.sendall(b"spin: running\r\n")
        continue
    if cmd == "strace -p 2":  # the shell's: nothing to print until Ctrl-C
        fg = "strace"
        continue
    if cmd in ("/test/paste_check", "/test/paste_check overrun"):  # a 16 KiB queue, the rest an overrun
        s.sendall(b"paste_check: ready\r\n")
        got = b""
        s.settimeout(0.5)
        while True:
            try:
                chunk = s.recv(65536)
            except socket.timeout:
                # `overrun` waits out a stalled paste until the queue is full.
                if cmd.endswith("overrun") and len(got) <= 16384:
                    continue
                break
            if not chunk:
                break
            got += chunk
        s.settimeout(None)
        kept = got[:16384]
        s.sendall(b"paste_check: %d bytes sum %d overrun %d\r\n"
                  % (len(kept), sum(kept), len(got) - len(kept)) + prompt())
        continue
    if cmd.startswith("cd "):
        cwd = posixpath.normpath(posixpath.join(cwd, cmd[3:]))
    s.sendall(reply(cmd) + prompt())
"""
QEMU_IMG_STUB = """#!/usr/bin/env bash
for a in "$@"; do last="$a"; done
: > "$last"
"""
MKINITRAMFS_STUB = """import sys
out = sys.argv[sys.argv.index("--output") + 1]
open(out, "wb").close()
"""

REPLIES = {
    "echo hi": "hi\n",
    # SESSION's pwd, then PATH_SESSION's and HOME_SESSION's, in the order they run.
    "pwd": ["/\n", "/etc\n", "/\n", "/\n", "/bin\n", "/etc\n", "/etc\n", "/x\n", "/x\n",
            "/home/harland\n"],
    "ls": "cat   init  rzsh\n",
    "ls -1": "cat\ninit\nrzsh\n",
    # The standalone /bin/ls: a long line for -l and a column
    # list with the dot entries for -a.
    "/bin/ls -l /bin": "-rwxr-xr-x  1234 Nov 30 00:00 rzsh\n",
    "/bin/ls -a /tmp": ".  tmpfile\n",
    "cat /etc/motd": "Welcome to Harland!\n",
    # The image's version: the kernel's line, uname on it, and os-release.
    "cat /sys/boot/version": "Harland 1.0.0-dev+0123456789ab (0123456789ab)\n",
    "uname -a": "Harland harland 1.0.0-dev+0123456789ab 0123456789ab x86_64\n",
    "cat /etc/os-release": 'NAME="Indium"\nID=indium\nVERSION_ID=1.0.0\n'
                           'VERSION="1.0.0-dev+0123456789ab"\nBUILD_ID=0123456789ab\n',
    # /sys, the kernel's read-only view.
    "cat /sys/proc/1/name": "init\n",
    "cat /sys/proc/1/forwards": "3\n",
    "cat /sys/proc/table": ("1\t0\t1\tBLOCKED\t900\t-\t272\t0\t62\t3\tinit\t\n"
                            "2\t1\t1\tRUNNING\t800\t4096\t0\t0\t90\t40\trzsh\t/bin/rzsh\n"),
    "ps": "PID\tPPID\tSTATE\tNAME\n1\t0\tRUNNING\tinit\n2\t1\tRUNNING\trzsh\n",
    "svc logs svcd": "+3.120 [svcd] supervising 2 service(s)\n+3.140 [svcd] started netd pid 4 job 3 from /bin/netd\n",
    "ls -1 /sys/pci": "0000:00:03.0\n0000:00:04.0\n",
    "ping --help": "Usage: ping [-6] [-c N] [-i secs] [-W secs] <addr|host>\n",
    "ping 1.1.1.1": "ping: NetAttach: Errno.NoDev (no network service) (-19)\n",
    "ls -1 /shell-fs-test": "child\n",
    "ls etc": "hostname  motd\n",
    "cat etc/hostname": "harland\n",
    "cat hostname": "harland\n",
    "cat ./motd": "Welcome to Harland!\n",
    "cat ../etc/hostname": "harland\n",
    "./cat ./../etc//hostname": "harland\n",
    "ls ..": "bin  etc\n",
    "cd nowhere": "cd: nowhere: cannot change directory\n",
    # The default account's environment, and the programs that find ~ by it.
    "echo $HOME $USER $LOGNAME $SHELL": "/home/harland harland harland /bin/rzsh\n",
    "ssh-keygen -l": "ssh-keygen: cannot read key file /home/harland/.ssh/id_ed25519: No such file or directory\n",
    "deckard init -q /tmp/home-repo; echo $?": "0\n",
    "deckard -C /tmp/home-repo status --short": "?? seen\n",
    "trace /test/hello; echo trace=$?": (
        "rzsh: trace: this machine has no COM2 port for a debugger\ntrace=126\n"),
    "echo after-cat": "after-cat\n",
    # A background sleep's job notice names its pid, the kernel keeps its argv
    # (cmdline_session reads it back, NUL-separated), and strace follows a
    # second background job to its exit.
    "sleep 60 &": "[1] 51\n",
    "cat /sys/proc/51/cmdline": "sleep\x0060\n",
    "pid": "PID: 2\n",
    "rzsh -c 'sleep 6; cd /tmp' &": "[2] 53\n",
    "strace -p 53; echo strace=$?": (
        "12.003118 cpu2>bsp WaitAny(0x7fff0010, 1) = 54 41.7us\n"
        "12.003201 cpu2>bsp Chdir(0x7fff0010, 4) = 0 3.0us\n"
        "12.003300 cpu2>bsp Exit(0) = ?\nstrace=0\n"),
    # strace -- CMD: CMD's own output among its calls, and its status.
    "strace -- cat /etc/motd; echo strace=$?": (
        "12.003118 cpu2>bsp Open(0x7fff0010, 9, 0x0, 0x0) = 3 41.7us\n"
        "12.003201 cpu2>bsp Read(3, 0x7fff0010, 4096) = 20 3.0us\n"
        "Welcome to Harland!\n"
        "12.003300 cpu2>bsp Exit(0) = ?\nstrace=0\n"),
    "strace -- cat /no/such; echo strace=$?": (
        "cat: /no/such: No such file or directory\n"
        "12.003300 cpu2>bsp Exit(1) = ?\nstrace=1\n"),
    "strace -- no-such-program; echo strace=$?": (
        "strace: no-such-program: command not found\nstrace=127\n"),
    "strace; echo strace=$?": (
        "usage: strace -p PID\n       strace -- CMD [ARGS...]\nstrace=2\n"),
    # The coreutils staged by the image, exercised by SESSION on a real
    # boot. Only the reads have a checked answer; the writes, cp and rm pass
    # on the absence of an error, so they need no reply (a wrong one would
    # still pass, and test_a_wrong_answer_fails needs each key to matter).
    # An exported variable in a spawned program's environment,
    # alone and as a pipeline stage; the shell-only one is absent. The
    # second `env` runs after `set -a ; . /tmp/src.env ; set +a`.
    "env": ["TMPDIR=/tmp\nRZSH_SEEN=exported\n",
            "TMPDIR=/tmp\nRZSH_SEEN=exported\nSRC_SEEN=sourced\n"],
    "env | cat": "TMPDIR=/tmp\nRZSH_SEEN=exported\n",
    # A script run with two arguments, the second holding a space.
    "rzsh /tmp/args.sh room-1 'two words'": "2 room-1\ntwo words\n",
    # The same script run by its name: its `#!/bin/rzsh` line picks rzsh.
    "/tmp/args.sh room-1 'two words'": "2 room-1\ntwo words\n",
    # A script whose `#!` program is itself a script: refused by name, 126.
    "echo '#!/tmp/args.sh' > /tmp/nested.sh ; /tmp/nested.sh ; echo nested=$?": (
        "rzsh: /tmp/nested.sh: no interpreter /tmp/args.sh on this system"
        " (a script with no #! line, or #!/bin/rzsh, runs in rzsh)\nnested=126\n"),
    # Loops and `if`, in the shell and in the child rzsh that runs a stage, a
    # redirected loop or `$(...)`.
    "set -- a b; until false; do echo $#; shift || break; done": (
        "2\n1\n0\nrzsh: shift: shift count out of range\n"),
    "if cat /no/such-rzsh; then echo yes; else echo no; fi 2> /dev/null": "no\n",
    "set -- a b; until false; do echo x$#; shift || break; done 2> /dev/null | tr x X": "X2\nX1\nX0\n",
    "echo in | while true; do cat; break; done": "in\n",
    "while true; do echo looped; break; done > /tmp/loop-check; cat /tmp/loop-check": "looped\n",
    "set -- a b; echo $(until false; do echo $2$1; break; done)": "ba\n",
    "cat /tmp/sortb": "b\n",
    "sort /tmp/sorta /tmp/sortb": "a\nb\n",
    "cat /tmp/sorted": "a\n",
    # stderr redirected: the `2>` write is silent, the file holds the error,
    # `>f 2>&1; echo after` prints only `after`, head -1 the first line.
    "cat /tmp/err-check": "cat: /no/such-rzsh: No such file or directory\n",
    "cat /no/such-rzsh > /tmp/both-check 2>&1; echo after": "after\n",
    "printf 'x\\ny\\n' >> /tmp/both-check; cat /tmp/both-check 2>&1 | head -1":
        "cat: /no/such-rzsh: No such file or directory\n",
    # ftruncate, utimensat, link, symlink and statfs through their coreutils: the
    # writes pass on the absence of an error, the reads and df have answers.
    "cat /tmp/trunc-check": "ab\n",
    "wc /tmp/trunc-check": "0 1 5 /tmp/trunc-check\n",
    "cat /tmp/link-dst": "linked\n",
    "cat /tmp/link-sym": "linked\n",
    "/bin/df": "Filesystem 1K-blocks Used Available Use% Mounted on\n"
               "goliath 1024 0 1024 0% /\n",
    # `rz` on Harland. The fixture workspace is staged
    # by the boot script; the cd into it needs no reply (an error would be
    # `cd:`). The guest builds and runs its hello package with the image's
    # own toolchain.
    "rz --version": "rz 0.1.0\n",
    # `>` and `>>` print nothing; cat shows the written line then the appended
    # one, which a close that replaced the file instead of appending would
    # report as the appended line alone.
    "echo b > /tmp/append-check": "",
    "echo a >> /tmp/append-check": "",
    "cat /tmp/append-check": "b\na\n",
    "rz --help": "Usage:\n",
    "rz list": "Workspace: harland-fixture 0.1.0\nProjects (3):\n\n"
               "alpha                0.1.0\nbeta                 0.1.0\n"
               "hello                0.1.0\n",
    "rz build hello": "[+0.000s] 📦 Building hello (debug)...\n"
                      "[+0.119s]   🔨 compile src.main\n"
                      "[+8.299s]   🔨 assemble src.main\n"
                      "[+9.449s]   🔨 link hello\n"
                      "[+10.423s]   ✓ projects/hello/build/debug/hello (10.422s)\n"
                      "[+10.484s] ⏱ hello: 1 target, 0 reused, 1 rebuilt in 10.422s\n",
    "rz run hello": "Hello, world!\n",
}
# tty_session()'s commands, kept apart so the wrong-answer cases above
# stay one per SESSION command. `echo $?` is a list because SESSION asks it
# three times (df, build and run, all 0) before tty_session asks it after
# each Ctrl-C (always 130: the last item repeats).
TTY_REPLIES = {
    "echo abc": "abc\n",
    "echo $?": ["0\n", "0\n", "0\n", "130\n"],
    "echo still-here": "still-here\n",
}
TTY_PASSES = (
    "PASS: rzsh's line editor",
    "PASS: cooked read(0)",
    "PASS: Ctrl-C kills cat blocked in read(0)",
    "PASS: a command killed by Ctrl-C exits 130",
    "PASS: Ctrl-C ends a loop of commands",
    "PASS: a loop of commands ended by Ctrl-C exits 130",
    "PASS: Ctrl-C ends a redirected loop",
    "PASS: a redirected loop ended by Ctrl-C exits 130",
    "PASS: Ctrl-C ends a loop of builtins",
    "PASS: a loop of builtins ended by Ctrl-C exits 130",
    "PASS: spin (a program that never ends) starts",
    "PASS: Ctrl-C during a long-running program",
    "PASS: spin killed by Ctrl-C exits 130",
    "PASS: Ctrl-C at the prompt",
    "PASS: rzsh survives Ctrl-C at its prompt",
    "PASS: rzsh stops between tty_setattr and spawn",
    "PASS: Ctrl-C between tty_setattr and spawn does not kill rzsh",
    # paste_session()
    "PASS: an 8192-byte paste into a busy reader arrives whole",
    "PASS: a 20000-byte paste: the queue keeps 16384",
)
# The kernel wipes the home keys and the cipher keys on its way to ACPI
# poweroff.
KEYS_WIPED = ("[keys] home keys wiped before poweroff: 0 held\r\n"
              "[fde] block keys wiped before poweroff: none installed\r\n")
EXIT = ("Goodbye!\r\n[init] Shell exited\r\n"
        "[exit] init exited with code 0, powering off\r\n" + KEYS_WIPED)
# The kernel takes rzsh's exit as init's: no "[init] Shell exited".
EXIT_AS_INIT = "Goodbye!\r\n[exit] init exited with code 0, powering off\r\n" + KEYS_WIPED
# The kernel takes `reboot`, wipes the keys and only then resets.
REBOOT_REQUESTED = "[syscall] reboot requested\r\n"
REBOOT_HOME_KEYS_WIPED = "[keys] home keys wiped before reboot: 0 held\r\n"
REBOOT_BLOCK_KEYS_WIPED = "[fde] block keys wiped before reboot: none installed\r\n"
REBOOT_KEYS_WIPED = REBOOT_HOME_KEYS_WIPED + REBOOT_BLOCK_KEYS_WIPED
REBOOT_RESET = "[reboot] resetting through the keyboard controller\r\n"
REBOOT = REBOOT_REQUESTED + REBOOT_KEYS_WIPED + REBOOT_RESET


# --------------------------------------------------------------------------
# Wiring: main.yml and indium's Makefile
# --------------------------------------------------------------------------


def _build_all() -> list[dict]:
    return ci_local.workflow_job_steps("build-all")


def _indices(steps: list[dict], script: str) -> list[int]:
    return [i for i, s in enumerate(steps) if script in str(s.get("run", ""))]


def test_the_session_suites_are_real_gates_after_the_nvme_boots():
    """The scripted session is the console suite's first test."""
    steps = _build_all()
    suites = _indices(steps, SUITE_SCRIPT)
    uploads = [i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))]
    assert suites and min(suites) > max(_indices(steps, NVME_SCRIPT))
    assert uploads and min(uploads) > max(suites), "the serial logs must be uploaded too"
    for step in (steps[i] for i in suites):
        assert "continue-on-error" not in step
        assert "|| true" not in step["run"]
        assert step.get("timeout-minutes")
        assert "boot-logs/" in step["run"], "each suite's results in a directory of its own"
        assert "SKIP_BUILD=1" in step["run"], "the step must consume the OS image, not build it"
    parsed = [s for s in ci_local.load_steps() if SUITE_SCRIPT in s.run]
    assert len(parsed) == len(suites) and not any(s.is_setup for s in parsed)


@pytest.mark.integration
def test_make_shell_boots_shell_mode_on_a_serial_stdio_console():
    """Boot the one Indium image in shell mode, from the shell's boot volume,
    with COM1 on the terminal."""
    r = subprocess.run(["make", "-n", "-C", str(REPO / "projects/indium"), "shell",
                        "OVMF_CODE=/x/OVMF_CODE.fd"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "--init" not in r.stdout
    assert "cmdline build/boot/shell.goliath '-- mode=shell' > build/boot/shell/harland/cmdline" in r.stdout
    assert "ln -sfr build/system.goliath build/boot/shell.goliath" in r.stdout
    assert "baudbase=921600" in r.stdout
    assert "isa-serial" in r.stdout
    assert "-serial none" in r.stdout
    assert "-display none" in r.stdout
    assert "file=build/boot/shell.img," in r.stdout
    assert "shell-storage.qcow2" in r.stdout


def test_shell_boot_script_boots_shell_mode_from_the_cmdline():
    text = (REPO / "projects/harland/tools/test_shell_boot.sh").read_text()
    assert 'SHELL_CMDLINE="${SHELL_CMDLINE:--- mode=shell}"' in text
    assert 'printf \'%s\\n\' "$SHELL_CMDLINE" > "$WORK/esp/harland/cmdline"' in text
    assert "--init" not in text


def test_readme_says_how_to_get_a_prompt():
    assert "make -C projects/indium shell" in (REPO / "projects/indium/README.md").read_text()


# --------------------------------------------------------------------------
# Verdicts: the script against a stub QEMU
# --------------------------------------------------------------------------


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "repo"
    tools = root / "projects" / "harland" / "tools"
    tools.mkdir(parents=True)
    shutil.copy(REPO / SHELL_SCRIPT, tools / "test_shell_boot.sh")
    shutil.copy(REPO / "projects/harland/tools/shell_session.py", tools / "shell_session.py")
    shutil.copy(REPO / "projects/harland/tools/kernel_complaints.sh", tools / "kernel_complaints.sh")
    (tools / "mkinitramfs.py").write_text(MKINITRAMFS_STUB)
    # The services GUEST's svcd says it supervises.
    services = root / "projects/indium/services"
    services.mkdir(parents=True)
    for name in ("netd", "resolvd"):
        (services / f"{name}.toml").write_text(f'name = "{name}"\n')
    # ...and stages the image through indium's planner, which ships every
    # Harland [[bin]] of the workspace.
    (root / "projects/indium/tools").mkdir(parents=True, exist_ok=True)
    for name in ("elf_strip.py", "indium_build.py", "indium_version.py", "package_pool.py", "src_layer.py",
                 "phase.py"):
        shutil.copy(REPO / "projects/indium/tools" / name, root / "projects/indium/tools" / name)
    (root / "projects/ritz/tools").mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "projects/ritz/tools/job_sizing.py", root / "projects/ritz/tools")
    (root / "rz.toml").write_text('[workspace]\nmembers = ["projects/*"]\n')
    (root / "projects/indium/ritz.toml").write_text(
        '[package]\nname = "indium"\n\n[[bin]]\nname = "init"\ntarget_os = "harland"\n')
    (root / "projects/rzsh").mkdir(parents=True)
    (root / "projects/rzsh/ritz.toml").write_text(
        '[package]\nname = "rzsh"\n\n[[bin]]\nname = "rzsh"\ntarget_os = "harland"\n')
    shutil.copy(REPO / "projects/harland/tools/os_out.sh", tools / "os_out.sh")
    for name in ("accel.sh", "qemu_epoll.sh"):
        shutil.copy(REPO / "projects/harland/tools" / name, tools / name)
    (root / "projects/indium/tools").mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "projects/indium/tools/os_build.py",
                root / "projects/indium/tools/os_build.py")
    shutil.copy(REPO / "projects/indium/tools/build_os.sh",
                root / "projects/indium/tools/build_os.sh")
    _plant_image(root)

    stubs = tmp_path / "stubs"
    stubs.mkdir()
    ovmf = tmp_path / "OVMF_CODE.fd"
    ovmf.write_bytes(b"")
    return {"root": root, "script": tools / "test_shell_boot.sh", "stubs": stubs,
            "ovmf": ovmf, "tmp": tmp_path}


def _stub(stubs: Path, name: str, body: str) -> None:
    p = stubs / name
    p.write_text(body)
    p.chmod(0o755)


# For a session whose Ctrl-C never lands: every prompt after it waits out
# BOOT_TIMEOUT unanswered, while the stub answers the ones before it at once.
# There are dozens of them, so 2 s, not 5.
FAILS_EARLY = {"BOOT_TIMEOUT": "2"}


def _run(tree, *, replies=None, tty_replies=None, qemu=True,
         env_extra=None) -> subprocess.CompletedProcess:
    stubs = tree["stubs"]
    _stub(stubs, "qemu-img", QEMU_IMG_STUB)
    if qemu:
        _stub(stubs, "qemu-system-x86_64", QEMU_STUB)
        path = f"{stubs}{os.pathsep}{os.environ['PATH']}"
    else:
        for tool in ("dirname", "python3"):
            os.symlink(shutil.which(tool), stubs / tool)
        path = str(stubs)
    env = {
        "PATH": path,
        "HOME": str(tree["tmp"]),
        "SKIP_BUILD": "1",
        "ACCEL": "kvm",
        "BOOT_TIMEOUT": "5",
        "OVMF_CODE": str(tree["ovmf"]),
        "STUB_LOG": str(tree["tmp"] / "stub.log"),
        "FAKE_REPLIES": json.dumps({**(REPLIES if replies is None else replies), **(tty_replies or TTY_REPLIES)}),
        "FAKE_EXIT": EXIT,
        "FAKE_REBOOT": REBOOT,
        **(env_extra or {}),
    }
    # A session that fails early waits out BOOT_TIMEOUT (5 s) at every later
    # prompt: test_ctrl_c_ignored_fails took 90.9 s against a 90 s cap once
    # the paste steps landed, so it went red or green by
    # noise. 180 s holds every step timing out, with room for load.
    return subprocess.run(["/bin/bash", str(tree["script"])], env=env,
                          capture_output=True, text=True, timeout=180, errors="backslashreplace")


@pytest.mark.integration
def test_missing_qemu_is_a_setup_error(tree):
    r = _run(tree, qemu=False)
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "qemu-system-x86_64" in r.stderr


@pytest.mark.integration
def test_a_scripted_session_passes(tree):
    keep = tree["tmp"] / "logs"
    keep.mkdir()
    r = _run(tree, env_extra={"KEEP_WORK": str(keep)})
    assert r.returncode == 0, r.stdout + r.stderr
    for cmd in (*REPLIES, "exit"):
        assert f"PASS: `{cmd}`" in r.stdout
    for check in TTY_PASSES:
        assert check in r.stdout, check
    assert "FAIL" not in r.stdout
    transcript = (keep / "shell.log").read_text()
    assert "Welcome to Harland!" in transcript and "Goodbye!" in transcript
    assert "PASS: `reboot`" in r.stdout
    assert "block keys wiped before reboot" in (keep / "reboot.log").read_text()
    argv = (tree["tmp"] / "stub.log").read_text()
    assert "baudbase=921600" in argv and "isa-serial" in argv and "-display none" in argv
    # The chardev's id, not a bare "rdb": mkdtemp's random socket directory
    # can spell it.
    assert "id=rdb" not in argv and "chardev=rdb" not in argv and "0x2f8" not in argv, \
        "no COM2 unless RDB_PIPE asks"


@pytest.mark.integration
def test_rdb_pipe_adds_com2_on_two_fifos(tree):
    """RDB_PIPE=BASE: COM2 (0x2f8) reads BASE.in and writes BASE.out (rdb's transport)."""
    base = tree["tmp"] / "rdb"
    r = _run(tree, env_extra={"RDB_PIPE": str(base)})
    assert r.returncode == 0, r.stdout + r.stderr
    argv = (tree["tmp"] / "stub.log").read_text()
    assert f"-chardev pipe,id=rdb,path={base} " in argv
    assert "-device isa-serial,chardev=rdb,iobase=0x2f8,irq=3" in argv
    for end in ("rdb.in", "rdb.out"):
        assert (tree["tmp"] / end).is_fifo(), end


@pytest.mark.integration
def test_a_step_killed_at_its_timeout_keeps_its_serial_log(tree):
    """The gate SIGKILLs a boot's process group at timeout-minutes, so no
    trap runs: the transcript must already be in KEEP_WORK, line by line."""
    import signal
    import time

    keep = tree["tmp"] / "logs"
    keep.mkdir()
    stubs = tree["stubs"]
    _stub(stubs, "qemu-img", QEMU_IMG_STUB)
    _stub(stubs, "qemu-system-x86_64", QEMU_STUB)
    env = {
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tree["tmp"]),
        "SKIP_BUILD": "1",
        "ACCEL": "kvm",
        "BOOT_TIMEOUT": "120",
        "OVMF_CODE": str(tree["ovmf"]),
        "STUB_LOG": str(tree["tmp"] / "stub.log"),
        "FAKE_REPLIES": json.dumps({}),
        "FAKE_EXIT": EXIT,
        "FAKE_NO_PROMPT": "1",
        "FAKE_BANNER": "last words before the hang\r\n",
        "KEEP_WORK": str(keep),
    }
    proc = subprocess.Popen(["/bin/bash", str(tree["script"])], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    log = keep / "shell.log"
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if log.exists() and "last words" in log.read_text(errors="replace"):
                break
            time.sleep(0.2)
    finally:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
    assert log.exists(), "a killed step left no serial log in KEEP_WORK"
    assert "last words before the hang" in log.read_text(errors="replace")


@pytest.mark.integration
def test_no_prompt_fails(tree):
    """The Tier-1 init (or a renamed prompt) never prompts: main before #4252."""
    r = _run(tree, env_extra={"FAKE_NO_PROMPT": "1", "FAKE_BANNER": "ALL TESTS PASSED\r\n"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: no rzsh prompt" in r.stdout


@pytest.mark.integration
def test_a_different_prompt_fails(tree):
    r = _run(tree, env_extra={"FAKE_PROMPT": "rzsh$ "})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: no rzsh prompt" in r.stdout


# Answers a later check reads: cmdline_session takes the pid for its
# `cat /sys/proc/<pid>/cmdline` from `sleep 60 &`'s job notice, and
# strace_session its `strace -p <pid>` from the traced job's and `pid`, so
# they are checked only when the answer is right.
FEEDS = ("sleep 60 &", "rzsh -c 'sleep 6; cd /tmp' &", "pid")


@pytest.mark.integration
def test_a_wrong_answer_fails(tree):
    """Every scripted command's answer is checked.  Four sessions, not one per
    command: one gets every answer wrong but FEEDS, and one each a single
    FEEDS answer wrong, and each command must be named FAIL in the session
    that got its answer wrong.  It was a 42-row matrix, 42 boots and ~240 s;
    this is four boots and one collected test (test_tools_budget.py's cap)."""
    sessions = {}
    for wrong in ([c for c in REPLIES if c not in FEEDS], *([c] for c in FEEDS)):
        r = _run(tree, replies=dict(REPLIES, **{c: "nope\n" for c in wrong}))
        assert r.returncode == 1, r.stdout + r.stderr
        sessions.update(dict.fromkeys(wrong, r.stdout))

    def check(cmd):
        fails = [ln for ln in sessions[cmd].splitlines() if ln.startswith("FAIL")]
        assert f"FAIL: `{cmd}`" in sessions[cmd], f"not named among {fails}"

    assert_rows(check, [(cmd, (cmd,)) for cmd in REPLIES])


@pytest.mark.integration
def test_a_linker_line_in_a_guest_build_that_succeeds_fails(tree):
    """rld prints `rld: ...` for what it had to guess at and still exits 0,
    so the build's own lines are all there: only the check for one tells."""
    build = REPLIES["rz build hello"]
    warned = build.replace(
        "[+10.423s]", "rld: orphan section .dynsym made by the linker\n[+10.423s]")
    assert warned != build
    r = _run(tree, replies={**REPLIES, "rz build hello": warned})
    assert r.returncode == 1, r.stdout + r.stderr
    fails = [ln for ln in r.stdout.splitlines() if ln.startswith("FAIL")]
    assert len(fails) == 1 and "`rz build hello`" in fails[0], fails


@pytest.mark.integration
def test_a_process_table_whose_forwards_are_another_count_fails(tree):
    """The table's tenth column must be what init's own forwards file reads:
    here it holds the syscall total."""
    table = REPLIES["cat /sys/proc/table"]
    wrong = table.replace("\t62\t3\t", "\t62\t62\t")
    assert wrong != table
    r = _run(tree, replies={**REPLIES, "cat /sys/proc/table": wrong})
    assert r.returncode == 1, r.stdout + r.stderr
    fails = [ln for ln in r.stdout.splitlines() if ln.startswith("FAIL")]
    assert len(fails) == 1 and "`cat /sys/proc/table`" in fails[0], fails


@pytest.mark.integration
def test_exit_without_a_power_off_fails(tree):
    r = _run(tree, env_extra={"FAKE_EXIT_RC": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: `exit`" in r.stdout


@pytest.mark.integration
def test_exit_that_skips_init_shell_mode_fails(tree):
    """rzsh's exit must return to its parent (#1882), not end init itself."""
    r = _run(tree, env_extra={"FAKE_EXIT": EXIT_AS_INIT})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: `exit`" in r.stdout


@pytest.mark.integration
def test_init_exit_before_shell_exited_fails(tree):
    """The order matters: init's shell mode reports the shell, then init exits."""
    r = _run(tree, env_extra={"FAKE_EXIT": "Goodbye!\r\n[exit] init exited with code 0, "
                              "powering off\r\n" + KEYS_WIPED + "[init] Shell exited\r\n"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: `exit`" in r.stdout


@pytest.mark.integration
def test_poweroff_without_the_key_wipe_fails(tree):
    """A poweroff that does not wipe the block keys first fails the exit check."""
    r = _run(tree, env_extra={"FAKE_EXIT": EXIT[: -len(KEYS_WIPED)]})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: `exit`" in r.stdout


# Serial tails of a `reboot` that must fail, each with why: one test, not one
# per case, as the tools suite collects under a cap (test_tools_budget.py).
BAD_REBOOTS = (
    ("no key wipe", REBOOT_REQUESTED + REBOOT_RESET),
    ("no home-key wipe", REBOOT_REQUESTED + REBOOT_BLOCK_KEYS_WIPED + REBOOT_RESET),
    ("wiped after the reset", REBOOT_REQUESTED + REBOOT_RESET + REBOOT_KEYS_WIPED),
    ("powered off instead", REBOOT_REQUESTED + REBOOT_KEYS_WIPED
     + "[exit] init exited with code 0, powering off\r\n"),
    ("refused: rzsh holds no POWER", "rzsh: reboot: Operation not permitted\r\n"),
)


@pytest.mark.integration
def test_a_reboot_that_does_not_wipe_then_reset_fails(tree):
    for why, tail in BAD_REBOOTS:
        r = _run(tree, env_extra={"FAKE_REBOOT": tail})
        assert r.returncode == 1, why + ": " + r.stdout + r.stderr
        assert "FAIL: `reboot`" in r.stdout, why
        assert "PASS: scripted rzsh session" in r.stdout, why + ": the first boot still passes"


@pytest.mark.integration
def test_no_rubout_fails(tree):
    """DEL taken as a byte: rzsh's editor and cooked mode both fail."""
    r = _run(tree, env_extra={"FAKE_NO_RUBOUT": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: rzsh's line editor" in r.stdout
    assert "FAIL: cooked read(0)" in r.stdout
    assert "PASS: Ctrl-C during a long-running program" in r.stdout


@pytest.mark.integration
def test_ctrl_c_ignored_fails(tree):
    """Ctrl-C that never reaches the foreground program: no prompt comes back."""
    r = _run(tree, env_extra={**FAILS_EARLY, "FAKE_NO_INTR": "cat"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "PASS: cooked read(0)" in r.stdout
    assert "FAIL: Ctrl-C kills cat blocked in read(0)" in r.stdout
    r = _run(tree, env_extra={**FAILS_EARLY, "FAKE_NO_INTR": "strace"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: `strace -p 2`: attaches, and Ctrl-C ends it" in r.stdout


@pytest.mark.integration
def test_ctrl_c_that_kills_rzsh_before_spawn_fails(tree):
    """#4276: a Ctrl-C between rzsh's tty_setattr and spawn killed rzsh."""
    r = _run(tree, env_extra={"FAKE_WINDOW_KILLS": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "PASS: rzsh stops between tty_setattr and spawn" in r.stdout
    assert "FAIL: Ctrl-C between tty_setattr and spawn does not kill rzsh" in r.stdout


@pytest.mark.integration
def test_wrong_status_after_ctrl_c_fails(tree):
    r = _run(tree, tty_replies=dict(TTY_REPLIES, **{"echo $?": "0\n"}))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: a command killed by Ctrl-C exits 130" in r.stdout
    assert "FAIL: a loop of builtins ended by Ctrl-C exits 130" in r.stdout
    assert "FAIL: spin killed by Ctrl-C exits 130" in r.stdout


@pytest.mark.integration
def test_a_kernel_exception_fails(tree):
    r = _run(tree, env_extra={"FAKE_EXIT": EXIT + "!!! EXCEPTION !!! #GP\r\n"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "kernel exception" in r.stdout


# Kernel complaints a passing session must not print: a program built for
# another syscall table, and a process table filled by children that die.
KERNEL_COMPLAINTS = (
    ("unknown syscall", "[syscall] unknown: 2817\r\n"),
    ("child slots exhausted", "[spawn_args] No child process slot\r\n"),
)


@pytest.mark.integration
def test_a_kernel_complaint_fails(tree):
    for why, line in KERNEL_COMPLAINTS:
        r = _run(tree, env_extra={"FAKE_BANNER": line})
        assert r.returncode == 1, why + ": " + r.stdout + r.stderr
        assert "FAIL: the kernel complained on the serial console" in r.stdout, why
        assert line.strip() in r.stdout, why + ": the line is quoted"


COMPLAINTS = REPO / "projects/harland/tools/kernel_complaints.sh"


# (log text or None for no log, exit status, lines the scanner must print).
COMPLAINT_SCANS = (
    ("[init] Starting rzsh...\r\n/> [syscall] known\r\n", 0, ()),
    (None, 0, ()),
    ("[syscall] unknown: 2817\r\n" * 3 + "[spawn_args] No child process slot\r\n", 1,
     ("3 [syscall] unknown: 2817", "1 No child process slot")),
    ("[exit] PID 7 closes its files with interrupts off\r\n", 1,
     ("1 [exit] PID 7 closes its files with interrupts off",)),
)


@pytest.mark.integration
def test_kernel_complaints_fails_only_on_a_complaint_and_counts_each_once(tmp_path):
    for i, (text, status, want) in enumerate(COMPLAINT_SCANS):
        log = tmp_path / f"serial{i}.log"
        if text is not None:
            log.write_text(text)
        r = subprocess.run(["bash", str(COMPLAINTS), str(log)], capture_output=True, text=True, timeout=30)
        assert r.returncode == status, f"row {i}: {r.stdout}"
        for line in want:
            assert line in r.stdout, f"row {i}: {r.stdout}"
        if status == 0:
            assert r.stdout == "", f"row {i}: a clean log prints nothing"


@pytest.mark.unit
def test_indium_boots_scan_their_serial_log_for_kernel_complaints():
    """The Indium image's boots fail on the same lines as the shell boot."""
    for script in ("projects/indium/tools/devbox_smoke.sh", "projects/indium/tools/test_prism_boot.sh"):
        assert '/kernel_complaints.sh" "$' in (REPO / script).read_text(), script


def _mkinitramfs(tmp_path, *extra) -> subprocess.CompletedProcess:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "init.elf").write_bytes(b"TIER1")
    (bin_dir / "ritz_check.elf").write_bytes(b"CHECK")
    return subprocess.run([sys.executable, str(REPO / "projects/harland/tools/mkinitramfs.py"),
                           "--bin-dir", str(bin_dir), "--output", str(tmp_path / "i.tar"), *extra],
                          capture_output=True, text=True, timeout=60)


@pytest.mark.integration
@pytest.mark.parametrize("extra, want", [((), b"TIER1"), (("--init", "ritz_check"), b"CHECK")])
def test_mkinitramfs_init_picks_bin_init(tmp_path, extra, want):
    import tarfile
    r = _mkinitramfs(tmp_path, *extra)
    assert r.returncode == 0, r.stdout + r.stderr
    with tarfile.open(tmp_path / "i.tar") as t:
        assert t.extractfile("./bin/init").read() == want
        assert t.extractfile("./bin/ritz_check").read() == b"CHECK"
        assert b"Welcome to Harland!" in t.extractfile("./etc/motd").read()


@pytest.mark.integration
def test_mkinitramfs_packs_the_same_files_to_the_same_bytes(tmp_path):
    """Two packs of unchanged inputs are byte-identical, so the Makefile can
    keep an image that is already current and two boots can be shown to
    load one image."""
    import time
    first = _mkinitramfs(tmp_path)
    assert first.returncode == 0, first.stdout + first.stderr
    before = (tmp_path / "i.tar").read_bytes()
    time.sleep(1.1)
    os.utime(tmp_path / "bin" / "init.elf")
    second = _mkinitramfs(tmp_path)
    assert second.returncode == 0, second.stdout + second.stderr
    assert (tmp_path / "i.tar").read_bytes() == before


@pytest.mark.integration
def test_mkinitramfs_unknown_init_is_an_error(tmp_path):
    r = _mkinitramfs(tmp_path, "--init", "nosuch")
    assert r.returncode != 0
    assert "nosuch" in r.stderr


@pytest.mark.integration
def test_mkinitramfs_file_and_dir_add_fixed_image_paths(tmp_path):
    """AGAST #5094: --file SRC:DEST and --dir SRC:DEST put the Harland
    link's runtime shim, linker script and ritzlib sources at fixed paths,
    creating the parent directories the kernel's TAR loader needs."""
    import tarfile
    src = tmp_path / "ritz_start.o"
    src.write_bytes(b"SHIM")
    tree = tmp_path / "sources"
    (tree / "fmt").mkdir(parents=True)
    (tree / "sys.ritz").write_text("pub fn f()\n")
    (tree / "fmt" / "digits.ritz").write_text("pub fn g()\n")
    r = _mkinitramfs(tmp_path, "--file", f"{src}:/lib/ritz_start.o",
                     "--dir", f"{tree}:/share/ritzlib")
    assert r.returncode == 0, r.stdout + r.stderr
    with tarfile.open(tmp_path / "i.tar") as t:
        names = t.getnames()
        assert "./share" in names, names
        assert "./lib/ritz_start.o" in names
        assert t.extractfile("./lib/ritz_start.o").read() == b"SHIM"
        assert t.extractfile("./share/ritzlib/sys.ritz").read() == b"pub fn f()\n"
        assert t.extractfile("./share/ritzlib/fmt/digits.ritz").read() == b"pub fn g()\n"


def _plant_image(root: Path) -> None:
    """The OS image the boot consumes: out/ritz1/debug/ + MANIFEST (AGAST #5062)."""
    import hashlib
    import json as _json
    out = root / "out" / "ritz1" / "debug"
    (out / "initramfs").mkdir(parents=True, exist_ok=True)
    files = {}
    for rel in ("harland.elf", "BOOTX64.EFI", "HWINV.EFI",
                "initramfs/init.elf", "initramfs/rzsh.elf", "initramfs/rz.elf",
                "initramfs/ritz1_bootstrap.elf", "initramfs/ritz-lsp.elf",
                "initramfs/ritz_check.elf"):
        p = out / rel
        p.write_bytes(b"\x7fELF")
        files[rel] = hashlib.sha256(b"\x7fELF").hexdigest()
    (out / "MANIFEST").write_text(_json.dumps({
        "version": 1, "compiler": "ritz1", "profile": "debug",
        "source_tree": "", "files": files,
    }))
    # The guest build's fixed-path inputs: the runtime
    # shim, the PIE linker script and ritzlib's sources.
    shim = root / "projects/ritz/runtime/ritz_start.harland.x86_64.o"
    shim.parent.mkdir(parents=True, exist_ok=True)
    shim.write_bytes(b"\x7fELF")
    script = root / "projects/ritz/runtime/harland/linker_pie.ld"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("SECTIONS {}\n")
    ritzlib = root / "projects/ritz/ritzlib"
    ritzlib.mkdir(parents=True, exist_ok=True)
    (ritzlib / "gvec.ritz").write_text("# ritzlib\n")

