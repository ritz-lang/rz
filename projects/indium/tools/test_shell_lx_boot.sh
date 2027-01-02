#!/usr/bin/env bash
# lx on the machine `make shell` boots: the CPU it gets, the one it used to
# get, and an account's logins on it, where what the account is granted
# reaches every kind of session: the console's, ssh's and the desktop's.
#
# Five boots of `make print-shell-qemu`'s own argv, with the image carrying
# the pinned Alpine minirootfs (as test_linux_boot.sh packs it):
#
#   shell machine   KVM with the host's CPU where QEMU starts under it, else
#                   TCG on the Makefile's SVM CPU. /sys/vm/backend names
#                   the backend (vmx or svm), and `linux uname -a` prints
#                   the Alpine guest's `Linux ...` line.
#   Haswell-v1      the CPU `make shell` gave before, under TCG: no VMX and
#                   no SVM. /sys/vm/backend is `none`, and both `linux` and
#                   `lx` say the machine has no hardware virtualisation,
#                   with no hint to rebuild the image.
#   login           the shell machine in mode=login, with two accounts made
#                   by authd's adduser. harland is an administrator, which
#                   may capture packets, given HYPERVISOR by authd's grant.
#                   Its session captures a ping (/bin/capture_check, harland
#                   svc/src/capture_check.ritz), and reaches its own home
#                   and not /home. It is the store's second account, so its
#                   id is not the 1000 lx falls back on. `linux` makes the
#                   Alpine root in that home and opens ash as harland;
#                   `linux id` prints harland's own name and id, and a file
#                   each user makes is its own in the next guest. c6test's
#                   home pass (lx guest/c6test.c) links, renames, truncates
#                   and runs files in the home as harland, and mv takes a
#                   file and a directory out of the home and back. `linux
#                   --root apk add` installs a package from
#                   tools/alpine_mirror.py into the root, and the package
#                   runs, by its name and by a link's. With HOME elsewhere `linux` refuses. `lx run alpine:3.20` pulls
#                   from tools/oci_registry_fixture.py, which
#                   /etc/lx/mirror names, into the image store in the
#                   home, ~/.local/share/lx, and runs the container
#                   confined to its rootfs there; one run with
#                   `-p FORWARD:80` serves the host through its lx0 port.
#                   `lx images`, `lx ps -a`, `lx rm` and `lx rmi` keep
#                   that store, and with HOME where the login cannot write,
#                   `lx pull` names the store it cannot make.
#                   Then guest, which has no grant, logs in:
#                   `linux` and `lx` refuse, naming what the login lacks,
#                   and make no root, and netd refuses it a capture.
#   ssh             the same machine with sshd=on. harland, by its key, runs
#                   `capture_check --once`, `linux uname -a` and `linux id`,
#                   which prints its own name and id; guest is refused the
#                   capture and `linux`.
#   desktop         the same accounts and machine with a display, in the
#                   mode=prism-v2 the release image boots: harland logs in
#                   at the greeter and types the capture, `linux --root` and
#                   `apk add` in prismterm, then logs out, and guest logs in
#                   and is refused the capture and `linux`
#                   (prism_m1.py linux).
#
# The login boots run authd's host adduser, which the gate builds with
# every other package before its boots.
#
# Usage: tools/test_shell_lx_boot.sh
#        SKIP_BUILD=1     consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N   seconds to wait for each prompt (default 300; TCG: x4)
#        ACCEL=kvm|tcg    the shell machine's accelerator, not accel.sh's probe
#        KEEP_WORK=DIR    copy the serial transcripts (shell_lx_*.log) into DIR
#        OVMF_CODE=F      OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"
ADDUSER="$PROJECTS_DIR/authd/build/debug/adduser"
GRANT="$PROJECTS_DIR/authd/build/debug/grant"
ACCOUNT=harland
# The administrator that makes ACCOUNT, and so has the first id.
FIRST_ACCOUNT=operator
ACCOUNT_ID=1001
# An account with no grants.
UNGRANTED=guest
# What the login installs with apk.
PACKAGE=tree

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v make >/dev/null || setup_error "make not found"
command -v ssh >/dev/null || setup_error "ssh not found"
command -v ssh-keygen >/dev/null || setup_error "ssh-keygen not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

# The accelerator is the Makefile's (tools/qemu_accel.sh), so this script
# only puts QEMU's main loop on epoll.
. "$HARLAND_DIR/tools/qemu_epoll.sh"

. "$HARLAND_DIR/tools/os_out.sh"
. "$SCRIPT_DIR/root_volume.sh"
. "$HARLAND_DIR/tools/server_ready.sh"
os_out_build
for f in init rzsh linux lx lxk.elf authd login session sshd; do
    [ -f "$INITRAMFS_BIN/$f.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/$f.elf"; exit 1; }
done
CAPTURE_CHECK="$INITRAMFS_TEST/capture_check.elf"
[ -f "$CAPTURE_CHECK" ] || { echo "FAIL: not built: $CAPTURE_CHECK"; exit 1; }
C6TEST="$PROJECTS_DIR/lx/guest/c6test"
TRANSCRIPT="$(python3 -I "$HARLAND_DIR/tools/oci_registry_fixture.py" fetch alpine-3.20)" \
    || setup_error "the alpine:3.20 transcript cannot be had"
for tool in "$ADDUSER" "$GRANT"; do
    [ -x "$tool" ] || { echo "FAIL: not built: $tool (./rz build authd)"; exit 1; }
done

SHELL_CMDLINE="$(make -s --no-print-directory -C "$INDIUM_DIR" print-shell-cmdline)"
[ -n "$SHELL_CMDLINE" ] || setup_error "make print-shell-cmdline gave no command line"
read -r -a ALPINE_FILE < <(make -s --no-print-directory -C "$INDIUM_DIR" print-alpine-file) \
    || { echo "FAIL: make print-alpine-file: the pinned minirootfs was not fetched or did not match"; exit 1; }

WORK="$(mktemp -d)"
MIRROR_PID=""
REGISTRY_PID=""
SSH_QEMU_PID=""
trap '[ -n "$MIRROR_PID" ] && kill "$MIRROR_PID" 2>/dev/null; [ -n "$REGISTRY_PID" ] && kill "$REGISTRY_PID" 2>/dev/null; [ -n "$SSH_QEMU_PID" ] && kill "$SSH_QEMU_PID" 2>/dev/null; [ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

# make_esp DIR CMDLINE [MKINITRAMFS_ARG...]: a boot volume in DIR, DIR.img and
# DIR.goliath, as print-shell-qemu's machine boots it.
make_esp() {
    local esp="$1" cmdline="$2"
    shift 2
    python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
        "${ALPINE_FILE[@]}" "$@" --output "$esp.tar" >/dev/null \
        || { echo "FAIL: mkinitramfs failed"; exit 1; }
    root_volume "$esp" "$cmdline" "$esp.tar" && root_volume_image "$esp" || exit 1
    rm -f "$esp.tar"
}

# free_port: a loopback port nothing listens on.
free_port() {
    python3 -I -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])'
}

ESP="$WORK/esp"
make_esp "$ESP" "$SHELL_CMDLINE"
LOGIN_ESP="$WORK/login-esp"
# An administrator granted HYPERVISOR, so its desktop session is seeded every
# capability a session can hold; with a phrase, which the greeter asks a first
# login without one for.
mkdir -p "$WORK/authd"
printf '%s\n' "$FIRST_ACCOUNT" | "$ADDUSER" --store "$WORK/authd" --admin "$FIRST_ACCOUNT" >/dev/null \
    || { echo "FAIL: adduser could not make the $FIRST_ACCOUNT account"; exit 1; }
printf '%s\n' "$ACCOUNT" "$FIRST_ACCOUNT" | "$ADDUSER" --store "$WORK/authd" --as "$FIRST_ACCOUNT" --admin \
    --phrase "harland was here" "$ACCOUNT" >/dev/null \
    || { echo "FAIL: adduser could not make the $ACCOUNT account"; exit 1; }
printf '%s\n' "$ACCOUNT" | "$GRANT" --store "$WORK/authd" --as "$ACCOUNT" --hypervisor "$ACCOUNT" >/dev/null \
    || { echo "FAIL: grant could not give $ACCOUNT HYPERVISOR"; exit 1; }
printf '%s\n' "$UNGRANTED" "$ACCOUNT" | "$ADDUSER" --store "$WORK/authd" --as "$ACCOUNT" --phrase "guest was here" "$UNGRANTED" >/dev/null \
    || { echo "FAIL: adduser could not make the $UNGRANTED account"; exit 1; }
# One key, which both accounts' homes start with.
ssh-keygen -q -t ed25519 -N "" -C shell-lx -f "$WORK/key" || setup_error "ssh-keygen failed"
mkdir -p "$WORK/keys"
cp "$WORK/key.pub" "$WORK/keys/$ACCOUNT"
cp "$WORK/key.pub" "$WORK/keys/$UNGRANTED"
# The greeter's splash ships pre-decoded, as the image build writes it.
# The registry lx pulls from, which QEMU's user network shows the guest at
# 10.0.2.2, named as lx's mirror in the image's /etc.
REGISTRY_PORT="$(free_port)"
printf 'http://10.0.2.2:%s\n' "$REGISTRY_PORT" > "$WORK/lx-mirror"
python3 "$SCRIPT_DIR/prism_art.py" xrgb "$INDIUM_DIR/assets/indium.png" "$WORK/indium.xrgb" \
    || { echo "FAIL: the splash art did not convert"; exit 1; }
make_esp "$LOGIN_ESP" "-- mode=login" --dir "$WORK/authd:/etc/authd" \
    --dir "$WORK/keys:/etc/sshd/authorized_keys" --file "$CAPTURE_CHECK:/bin/capture_check" \
    --file "$C6TEST:/bin/c6test" --file "$WORK/lx-mirror:/etc/lx/mirror" \
    --file "$WORK/indium.xrgb:/share/indium/indium.xrgb" \
    --file "$INDIUM_DIR/assets/indium-wallpaper.png:/share/indium/indium-wallpaper.png"
# login_volume DIR WORDS: the login volume's files and root pool as DIR,
# booting with WORDS.
login_volume() {
    cp -r "$LOGIN_ESP" "$1"
    ln -s "$LOGIN_ESP.goliath" "$1.goliath"
    root_volume_cmdline "$1" "$2" && root_volume_image "$1" || exit 1
}
DESKTOP_ESP="$WORK/desktop-esp"
login_volume "$DESKTOP_ESP" "-- mode=prism-v2"
SSH_ESP="$WORK/ssh-esp"
login_volume "$SSH_ESP" "-- mode=login sshd=on"

# shell_argv ACCEL STORAGE [ESP]: print-shell-qemu's words for a machine on
# ACCEL, booting ESP (default the shell's) with STORAGE as its disk, into
# SHELL_ARGV.
shell_argv() {
    qemu-img create -q -f qcow2 "$2" 512M || { echo "FAIL: qemu-img create failed"; exit 1; }
    mapfile -t SHELL_ARGV < <(ACCEL="$1" make -s --no-print-directory -C "$INDIUM_DIR" print-shell-qemu \
        OVMF_CODE="$OVMF_CODE" SHELL_BOOT="${3:-$ESP}" SHELL_STORAGE="$2") \
        || { echo "FAIL: make print-shell-qemu failed"; exit 1; }
    [ "${#SHELL_ARGV[@]}" -gt 0 ] || { echo "FAIL: make print-shell-qemu printed nothing"; exit 1; }
    SHELL_ARGV+=(-display none)
}

# The machine `make shell` boots, on the accelerator it picks.
shell_argv "${ACCEL:-}" "$WORK/shell.qcow2"
MODE=tcg
for word in "${SHELL_ARGV[@]}"; do
    if [ "$word" = kvm ]; then MODE=kvm; fi
done
# The backend harland picks: SVM first, so a KVM guest of an AMD host has
# SVM and one of an Intel host VMX; TCG's CPU has SVM.
EXPECT_BACKEND=svm
if [ "$MODE" = kvm ] && ! grep -qw svm /proc/cpuinfo; then
    EXPECT_BACKEND=vmx
fi
TIMEOUT="${BOOT_TIMEOUT:-300}"
if [ "$MODE" = tcg ]; then
    TIMEOUT=$((TIMEOUT * 4))
fi
printf '%s\n' "${SHELL_ARGV[@]}" > "$WORK/shell.argv"

# The same machine, booting to the console login, the guest's port 8080 at
# FORWARD_PORT.
FORWARD_PORT="$(free_port)"
shell_argv "${ACCEL:-}" "$WORK/login.qcow2" "$LOGIN_ESP"
LOGIN_ARGV=()
for word in "${SHELL_ARGV[@]}"; do
    if [ "$word" = "user,id=net0" ]; then word="$word,hostfwd=tcp:127.0.0.1:$FORWARD_PORT-:8080"; fi
    LOGIN_ARGV+=("$word")
done
[[ " ${LOGIN_ARGV[*]} " == *hostfwd=* ]] || setup_error "make print-shell-qemu's network is not user,id=net0"
printf '%s\n' "${LOGIN_ARGV[@]}" > "$WORK/login.argv"

# And with sshd beside the login, the guest's port 22 at SSH_PORT.
SSH_PORT="$(free_port)"
shell_argv "${ACCEL:-}" "$WORK/ssh.qcow2" "$SSH_ESP"
SSH_ARGV=()
for word in "${SHELL_ARGV[@]}"; do
    if [ "$word" = "user,id=net0" ]; then word="$word,hostfwd=tcp:127.0.0.1:$SSH_PORT-:22"; fi
    SSH_ARGV+=("$word")
done
[[ " ${SSH_ARGV[*]} " == *hostfwd=* ]] || setup_error "make print-shell-qemu's network is not user,id=net0"

# And to the desktop's greeter, on `make prism`'s display and keyboard.
shell_argv "${ACCEL:-}" "$WORK/desktop.qcow2" "$DESKTOP_ESP"
read -r -a VIDEO < <(make -s --no-print-directory -C "$INDIUM_DIR" print-prism-video GOP_WIDTH=1600 GOP_HEIGHT=900)
[ "${#VIDEO[@]}" -gt 0 ] || setup_error "make print-prism-video gave no display device"
DESKTOP_ARGV=("${SHELL_ARGV[@]}" "${VIDEO[@]}" -device "virtio-keyboard-pci,romfile=" -device virtio-tablet-pci -no-reboot)

# The same machine on the CPU `make shell` gave before: TCG's Haswell-v1.
shell_argv tcg "$WORK/haswell.qcow2"
for i in "${!SHELL_ARGV[@]}"; do
    if [ "${SHELL_ARGV[$i]}" = "-cpu" ]; then
        SHELL_ARGV[$((i + 1))]=Haswell-v1
    fi
done
printf '%s\n' "${SHELL_ARGV[@]}" > "$WORK/haswell.argv"

CAPTURED="[capture_check] captured one ping"
NO_CAPTURE="[capture_check] this login may not capture packets"
NOT_GRANTED="this login may not make virtual machines, which Linux runs in"
NO_VIRT="this machine has no hardware virtualisation (VMX or SVM); lx needs one"

# session LOG TIMEOUT ARGV_FILE CASE: one boot under shell_session.py.
session() {
    python3 - "$@" "$HARLAND_DIR/tools" "$EXPECT_BACKEND" "$NO_VIRT" <<'PY'
import re
import sys

log, timeout, argv_file, case, tools_dir, backend, no_virt = sys.argv[1:8]
sys.path.insert(0, tools_dir)
import shell_session as ss


# `linux` tints the terminal with an OSC sequence around the guest's output.
OSC = re.compile("\x1b\\][^\x07]*\x07")


def says(ls, text):
    return any(text in line for line in ls)


def plain(ls):
    return [OSC.sub("", line) for line in ls]


if case == "shell":
    ss.SESSION = [
        ("cat /sys/vm/backend", f"/sys/vm/backend is {backend}",
         lambda ls: any(line.strip() == backend for line in ls)),
        ("linux uname -a", "linux runs Alpine's uname under lx",
         lambda ls: any(line.startswith("Linux ") for line in plain(ls))
         and not any(line.startswith(("linux:", "lx:")) and "making" not in line for line in ls)),
    ]
else:
    ss.SESSION = [
        ("cat /sys/vm/backend", "/sys/vm/backend is none",
         lambda ls: any(line.strip() == "none" for line in ls)),
        ("linux uname -a", "linux names the missing VMX or SVM",
         lambda ls: says(ls, f"linux: {no_virt}") and not says(ls, "rebuild")
         and not says(ls, "Cannot allocate memory")),
        ("lx /home/harland/.linux/alpine/bin/busybox true", "lx names it too",
         lambda ls: says(ls, f"lx: {no_virt}") and not says(ls, "rebuild")),
    ]
ss.cmdline_session = lambda con, t: 0
ss.tty_session = lambda con, t: 0
ss.paste_session = lambda con, t: 0
sys.exit(ss.main([log, timeout, "--", *open(argv_file).read().splitlines()]))
PY
}

# start_mirror: alpine_mirror.py serving PACKAGE on MIRROR_PORT, a free port
# it is given; returns once it listens.
start_mirror() {
    MIRROR_PORT="$(free_port)"
    exec 4< <(exec python3 -I "$HARLAND_DIR/tools/alpine_mirror.py" serve --port "$MIRROR_PORT" \
        --log "$WORK/shell_lx_mirror.log" --minirootfs "${ALPINE_FILE[1]%%:*}" \
        --lifetime "$((TIMEOUT * 10))" "$PACKAGE" 2>"$WORK/shell_lx_mirror_err.log")
    MIRROR_PID=$!
    await_ready "$MIRROR_PID" 4 300 && { exec 4<&-; return 0; }
    exec 4<&-
    MIRROR_PID=""
    cat "$WORK/shell_lx_mirror_err.log" >&2
    echo "FAIL: the package mirror did not start"
    exit 1
}

# start_registry: oci_registry_fixture.py serving the alpine:3.20 transcript
# on REGISTRY_PORT; returns once it listens.
start_registry() {
    exec 4< <(exec python3 -I "$HARLAND_DIR/tools/oci_registry_fixture.py" serve --port "$REGISTRY_PORT" \
        --log "$WORK/shell_lx_registry.log" --transcript "$TRANSCRIPT" \
        --lifetime "$((TIMEOUT * 10))" 2>"$WORK/shell_lx_registry_err.log")
    REGISTRY_PID=$!
    await_ready "$REGISTRY_PID" 4 60 && { exec 4<&-; return 0; }
    exec 4<&-
    REGISTRY_PID=""
    cat "$WORK/shell_lx_registry_err.log" >&2
    echo "FAIL: the registry did not start"
    exit 1
}

# login_boot: the login boot, driven as login_session.py drives its own.
login_boot() {
    python3 - "$WORK/shell_lx_login.log" "$TIMEOUT" "$WORK/login.argv" "$HARLAND_DIR/tools" \
        "$ACCOUNT" "$MIRROR_PORT" "$PACKAGE" "$UNGRANTED" "$CAPTURED" "$NO_CAPTURE" "$NOT_GRANTED" \
        "$FORWARD_PORT" "$ACCOUNT_ID" <<'PY'
import re
import socket
import sys
import time

log, timeout, argv_file, tools_dir, account, mirror_port, package, ungranted = sys.argv[1:9]
CAPTURED, NO_CAPTURE, NOT_GRANTED, forward_port, account_id = sys.argv[9:14]
sys.path.insert(0, tools_dir)
import login_session as login
from shell_session import PROMPT

HOME = f"/home/{account}"
ROOT = f"{HOME}/.linux/alpine"
REPOSITORY = f"http://10.0.2.2:{mirror_port}/alpine/main"
# ash's prompt; the directory and `#` that follow vary.
ALPINE = b"alpine:"
OSC = re.compile("\x1b\\][^\x07]*\x07")
# lx's image store for a login: in its home, which the session may write.
STORE = f"{HOME}/.local/share/lx"
IMAGE = "alpine:3.20"
RELEASE = 'PRETTY_NAME="Alpine Linux v3.20"'
SERVED = "served from a container of a login"
# How long the host tries the published port while the container listens.
SERVE_WAIT_S = 600
# Fewer checks than this and c6test's home pass stopped short of its list.
HOME_CHECKS_MIN = 40


def refuses(home):
    """`linux` said HOME is `home`, made no root and ran nothing."""
    return lambda ls: (any(line.startswith("linux: ") and home in line for line in ls)
                       and "ran" not in ls and not any("making" in line for line in ls))


def names_hold(ls):
    """c6test's home pass finished and every check passed."""
    done = [re.fullmatch(r"c6: home done (\d+)/(\d+)", line) for line in ls]
    return (any(m and m[1] == m[2] and int(m[2]) >= HOME_CHECKS_MIN for m in done)
            and not any(" FAIL " in line for line in ls))


class LinuxLogin(login.Session):
    def check_mv(self):
        """The home is a mount of its own, so rename(2) out of it is EXDEV:
        mv copies the file or the directory, then removes it."""
        def moved(names, gone_from):
            read = f"cat {names}/out {names}/tree/link; stat -c %u:%a {names}/out {names}/tree/sub/f"
            self.run_line(f"linux sh -c '{read}; ls {gone_from}'",
                          lambda ls: ls[:4] == ["one", "two", f"{account_id}:600", f"{account_id}:640"]
                          and not {"out", "tree"} & set(" ".join(ls[4:]).split()),
                          "both are there, the account's, and gone from where they were")

        self.run_line("linux sh -c 'mkdir -p tree/sub; echo one > out; echo two > tree/sub/f; "
                      "ln -s sub/f tree/link; chmod 600 out; chmod 640 tree/sub/f'",
                      lambda ls: ls == [], "a file and a directory to move")
        self.run_line("linux mv out tree /tmp", lambda ls: ls == [], "mv takes them out of the home")
        moved("/tmp", HOME)
        self.run_line(f"linux mv /tmp/out /tmp/tree {HOME}", lambda ls: ls == [], "and back into it")
        moved(HOME, "/tmp")
        self.run_line("linux --root mv out tree /tmp", lambda ls: ls == [], "and out again as root")
        moved("/tmp", HOME)
        self.run_line("linux rm -r /tmp/out /tmp/tree", lambda ls: ls == [], "removes them")

    def run_line(self, line, ok, what, prompt=PROMPT):
        self.con.type_line(line)
        out = self.expect(prompt)
        text = OSC.sub("", (out or b"").decode(errors="replace"))
        printed = login._printed(text.encode())
        return self.check(out is not None and ok(printed), f"`{line}`: {what}", out)

    def run(self):
        if not self.check(self.expect(login.LOGIN_PROMPT) is not None, "`login: `", self.con.buf):
            return 1
        self.answer(account, account)
        if not self.check(self.expect(PROMPT) is not None, f"{account} logs in", self.con.buf):
            return 1
        # resolvd's line: netd's own is in its log once svcd has started it.
        if login.LEASED not in self.con.seen:
            self.expect(login.LEASED)
        self.check(login.LEASED in self.con.seen, "netd has a lease", self.con.buf)

        self.run_line("capture_check --once", lambda ls: ls[-1:] == [CAPTURED],
                      "an administrator captures packets")
        self.run_line("mkdir /home/.linux", lambda ls: any("mkdir: /home/.linux: " in line for line in ls),
                      "the login cannot make a directory in /home")
        opened = self.run_line(
            "linux", lambda ls: any(line.endswith(f"making the Alpine root in {ROOT}") for line in ls),
            "opens ash in a root under the login's home", ALPINE)
        if not opened:
            return 1
        self.run_line("echo shell-$((6 * 7)); id -u",
                      lambda ls: "shell-42" in ls and account_id in ls,
                      "the shell runs commands as the account", ALPINE)
        self.run_line("exit", lambda ls: not any("linux:" in line for line in ls), "back to rzsh")
        self.run_line("linux id", lambda ls: any(
            line.startswith(f"uid={account_id}({account}) gid={account_id}({account})") for line in ls),
                      "the user's own name and id")
        self.run_line("linux --root id", lambda ls: any(line.startswith("uid=0(root)") for line in ls),
                      "root when asked")
        self.run_line("linux sh -c ': > /etc/mine'",
                      lambda ls: any("Permission denied" in line for line in ls),
                      "the user may not write root's /etc")
        self.run_line("linux --root sh -c ': > /etc/roots; : > ~/roots'", lambda ls: ls == [],
                      "root makes a file in /etc and one in the home")
        self.run_line(f"linux stat -c %u:%n /etc/roots {HOME}/roots {HOME}",
                      lambda ls: ls == ["0:/etc/roots", f"0:{HOME}/roots", f"{account_id}:{HOME}"],
                      "each is root's in the next guest, and the home is the user's")
        self.run_line("cp /bin/c6test c6test", lambda ls: ls == [], "takes c6test into the home")
        self.run_line("linux chmod 755 c6test", lambda ls: ls == [], "as a program")
        self.run_line(f"linux {HOME}/c6test home {HOME}", names_hold,
                      "a file of the home is one file by each of its names, the account's, and stays in it")
        self.check_mv()
        self.run_line(f"linux --root sh -c 'echo {REPOSITORY} > /etc/apk/repositories'",
                      lambda ls: ls == [], "names the mirror")
        self.run_line(f"linux --root apk add --no-progress {package}",
                      lambda ls: any(f"Installing {package} " in line for line in ls)
                      and not any("ERROR" in line for line in ls), "installs the package")
        self.run_line(f"linux {package} /etc/apk",
                      lambda ls: any("directories" in line for line in ls), "the package runs")
        self.run_line(f"linux --root sh -c 'cd /usr/bin; ln -s {package} beside; ln -s /usr/bin/beside linked'",
                      lambda ls: ls == [], "links to it")
        self.run_line("linux linked /etc/apk",
                      lambda ls: any("directories" in line for line in ls),
                      "a command that is an absolute link to a relative one runs")
        self.run_line(f"ls {ROOT}/usr/bin/{package}",
                      lambda ls: ls == [f"{ROOT}/usr/bin/{package}"], "it is in the login's home")
        self.containers()

        self.run_line("export HOME=/tmp", lambda ls: ls == [], "a HOME outside /home")
        self.run_line("linux echo ran", refuses("/tmp"), "refused, naming HOME")
        self.run_line("export HOME=", lambda ls: ls == [], "no HOME")
        self.run_line("linux echo ran", refuses("HOME"), "refused, naming HOME")
        self.con.type_line("exit")
        if not self.check(self.expect(login.LOGIN_PROMPT) is not None, "`exit` logs out", self.con.buf):
            return 1
        self.refused_without_the_grant()
        return 1 if self.failed else 0

    def containers(self):
        """lx's container commands from the login, against its own store."""
        self.run_line(f"lx run --name release {IMAGE} -- cat /etc/os-release",
                      lambda ls: RELEASE in ls and not any(line.startswith("lx: pull:") for line in ls),
                      "pulls, unpacks and runs Alpine from the login")
        self.run_line(f"ls {STORE}",
                      lambda ls: sorted(name.rstrip("/") for name in " ".join(ls).split())
                      == ["blobs", "containers", "layers", "repositories"],
                      "the store is in the login's home")
        self.run_line(f"lx run --rm {IMAGE} -- ls /home /var/lib",
                      lambda ls: not any(account in line or "lx" == line.strip() for line in ls)
                      and not any(line.startswith("lx:") for line in ls),
                      "the container sees its own rootfs, not the login's home or the store")
        self.serve_published()
        self.run_line("lx images",
                      lambda ls: any(line.split()[:2] == ["alpine", "3.20"] for line in ls),
                      "lists the image")
        self.run_line("lx ps -a",
                      lambda ls: sum(1 for line in ls if "alpine:3.20" in line and "Exited (0)" in line) == 1,
                      "lists the one kept container, exited 0")
        self.run_line("lx rm release", lambda ls: ls == ["release"], "removes it")
        self.run_line(f"lx rmi {IMAGE}", lambda ls: f"Untagged: {IMAGE}" in ls, "untags the image")
        self.run_line("lx images", lambda ls: len(ls) == 1 and ls[0].startswith("REPOSITORY"),
                      "lists nothing")
        self.run_line("export HOME=/bin", lambda ls: ls == [], "a HOME the login cannot write")
        self.run_line(f"lx pull {IMAGE}",
                      lambda ls: any(line.startswith("lx: ") and "/bin/.local/share/lx" in line
                                     and "HOME" in line for line in ls),
                      "names the store it cannot make, and what to do")
        self.run_line(f"export HOME={HOME}", lambda ls: ls == [], "HOME back")

    def serve_published(self):
        """`-p FORWARD:80`: the container's port 80, through netd's lx0 port
        and the guest's 8080, answers the host."""
        line = f"lx run --rm -p 8080:80 {IMAGE} -- sh -c 'echo {SERVED} | nc -l -p 80'"
        self.con.type_line(line)
        got = b""
        deadline = time.monotonic() + SERVE_WAIT_S
        while not got and time.monotonic() < deadline:
            # Read the console as it goes: one nobody reads fills up and stops lx.
            self.con._recv()
            try:
                with socket.create_connection(("127.0.0.1", int(forward_port)), timeout=5) as s:
                    s.settimeout(10)
                    got = s.recv(256)
            except OSError:
                time.sleep(2)
        out = self.expect(PROMPT)
        printed = login._printed(OSC.sub("", (out or b"").decode(errors="replace")).encode())
        self.check(SERVED.encode() in got and out is not None
                   and not any(row.startswith("lx:") for row in printed),
                   f"`{line}`: the host reads the container's port 80 through -p", out)

    def refused_without_the_grant(self):
        self.answer(ungranted, ungranted)
        if not self.check(self.expect(PROMPT) is not None, f"{ungranted} logs in", self.con.buf):
            return
        for line, name in (("linux", "linux"), ("linux --root apk add tree", "linux"),
                           ("lx /bin/busybox true", "lx")):
            self.run_line(line, lambda ls, name=name: f"{name}: {NOT_GRANTED}" in ls
                          and not any("making" in row for row in ls), "refused, naming the grant")
        self.run_line("capture_check --once", lambda ls: ls[-1:] == [NO_CAPTURE], "refused by netd")
        self.run_line(f"ls /home/{ungranted}/.linux",
                      lambda ls: any("cannot access" in row for row in ls), "made no root")


login.Session = LinuxLogin
# BOOT is login_session.py's boot number; LinuxLogin's run() reads none of its
# storage checks, so this login is its first boot.
sys.exit(login.main([log, timeout, "1", "--", *open(argv_file).read().splitlines()]))
PY
}

# over_ssh ACCOUNT STATUS TEXT COMMAND...: ACCOUNT runs COMMAND over ssh,
# which exits STATUS and prints a line holding TEXT.
over_ssh() {
    local account="$1" want="$2" text="$3" got
    shift 3
    timeout "$TIMEOUT" ssh -F /dev/null -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
        -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=60 -o LogLevel=ERROR \
        -p "$SSH_PORT" -i "$WORK/key" "$account@127.0.0.1" "$@" </dev/null >"$WORK/ssh.out" 2>&1
    got=$?
    if [ "$got" -eq "$want" ] && grep -aqF -- "$text" "$WORK/ssh.out"; then
        echo "PASS: ssh $account@ $*: exit $got, \"$text\""
        return 0
    fi
    echo "FAIL: ssh $account@ $*: exit $got (want $want), wanted \"$text\", got:"
    tail -n 20 "$WORK/ssh.out"
    return 1
}

# ssh_boot: both accounts' sessions over ssh.
ssh_boot() {
    local log="$WORK/shell_lx_ssh.log" ok=0
    "${SSH_ARGV[@]}" -monitor none -serial "file:$log" </dev/null >"$WORK/ssh_qemu.log" 2>&1 &
    SSH_QEMU_PID=$!
    for _ in $(seq 1 "$TIMEOUT"); do
        grep -aqF "sshd: listening on port 22" "$log" 2>/dev/null && { ok=1; break; }
        kill -0 "$SSH_QEMU_PID" 2>/dev/null || break
        sleep 1
    done
    if [ "$ok" -eq 1 ]; then
        over_ssh "$ACCOUNT" 0 "$CAPTURED" capture_check --once || ok=0
        over_ssh "$ACCOUNT" 0 "Linux " linux uname -a || ok=0
        over_ssh "$ACCOUNT" 0 "uid=$ACCOUNT_ID($ACCOUNT) gid=$ACCOUNT_ID($ACCOUNT)" linux id || ok=0
        over_ssh "$UNGRANTED" 1 "$NO_CAPTURE" capture_check --once || ok=0
        over_ssh "$UNGRANTED" 125 "linux: $NOT_GRANTED" linux uname -a || ok=0
    else
        echo "FAIL: sshd did not listen within ${TIMEOUT}s"
    fi
    kill "$SSH_QEMU_PID" 2>/dev/null
    wait "$SSH_QEMU_PID" 2>/dev/null
    SSH_QEMU_PID=""
    [ "$ok" -eq 1 ]
}

# desktop_boot: the desktop logins' boot. Its timeout covers the whole run.
desktop_boot() {
    python3 "$SCRIPT_DIR/prism_m1.py" linux --package "$PACKAGE" --ungranted "$UNGRANTED" \
        --repository "http://10.0.2.2:$MIRROR_PORT/alpine/main" --qmp "$WORK/qmp.sock" \
        --serial "$WORK/shell_lx_desktop.log" --shots "$WORK/desktop-shots" --timeout "$TIMEOUT" \
        -- "${DESKTOP_ARGV[@]}"
}

rc=0
echo "--- boot: make shell's machine ($MODE, backend $EXPECT_BACKEND; timeout ${TIMEOUT}s per prompt)"
if ! session "$WORK/shell_lx_shell.log" "$TIMEOUT" "$WORK/shell.argv" shell; then
    echo "----- serial (tail) -----"
    tail -n 60 "$WORK/shell_lx_shell.log" 2>/dev/null
    rc=1
fi
start_mirror
start_registry
echo "--- boot: an account's login on make shell's machine ($MODE; timeout ${TIMEOUT}s per prompt)"
if ! login_boot; then
    echo "----- serial (tail) -----"
    tail -n 60 "$WORK/shell_lx_login.log" 2>/dev/null
    rc=1
fi
echo "--- boot: the same accounts' logins over ssh ($MODE; timeout ${TIMEOUT}s per command)"
if ! ssh_boot; then
    echo "----- serial (tail) -----"
    tail -n 60 "$WORK/shell_lx_ssh.log" 2>/dev/null
    rc=1
fi
echo "--- boot: the same accounts' desktop logins ($MODE; timeout ${TIMEOUT}s)"
if ! desktop_boot; then
    echo "----- serial, without prismd's lines for each frame -----"
    grep -avE '^prismd: (frame|sample) ' "$WORK/shell_lx_desktop.log"
    rc=1
fi
HASWELL_TIMEOUT=$((${BOOT_TIMEOUT:-300} * 4))
echo "--- boot: make shell's machine on Haswell-v1 (TCG; timeout ${HASWELL_TIMEOUT}s per prompt)"
if ! session "$WORK/shell_lx_haswell.log" "$HASWELL_TIMEOUT" "$WORK/haswell.argv" haswell; then
    echo "----- serial (tail) -----"
    tail -n 60 "$WORK/shell_lx_haswell.log" 2>/dev/null
    rc=1
fi
for boot in shell login ssh desktop haswell; do
    root_volume_booted "$WORK/shell_lx_$boot.log" || rc=1
done
exit "$rc"
