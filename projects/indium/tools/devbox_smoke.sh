#!/usr/bin/env bash
# Boot the dev-box shell image and prove, from the serial log, that it is a
# working /bin: /bin holds the toolchain and rzsh/rz and /lib
# the link inputs, `rz` answers, the monorepo at /src/rz is whole, the guest
# compiles and runs programs from it with its own ritz1 -> rllvm -> rld, and
# `rz new`, `rz build` and `rz run` take a fresh package from scaffold to
# output. It is the `make shell` boot (Makefile: the one Indium image,
# INDIUM_TAR, carries DEVBOX_INITRAMFS, and SHELL_BOOT's command line chooses
# shell mode), so the checks run against exactly what a person boots.
#
# tools/shell_session.py drives RZSH over COM1; this script's session types
#   ls /bin                       -> ls, ritz1, rllvm, razm, rld, rz, rzsh,
#                                    ssh, ssh-keygen;
#                                    no link input
#   ls /lib                       -> ritz_start.o, linker_pie.ld, isr_stubs.s, isr_stubs.linux.o
#   jamz $SONG; echo $?           -> the track's status line, no error, 0: the
#                                    HD Audio driver plays an MP3 on this machine
#   echo jamz-left-it-up          -> the machine is still up: jamz does not
#                                    power it off
#   rz --version                  -> rz 0.1.0
#   cd /src/rz; rz list           -> Projects (N): every project the host lists
#   /test/src_check               -> every file matches MANIFEST.sha256
#   mkdir /src/rz/build           -> refused: the shipped sources are read-only.
#                                    What follows builds in the storage disk's
#                                    copy, /home/harland/rz
#   cd $FIXTURES/harland-workspace; rz list -> Projects (3): alpha, beta, hello
#   rz build hello; rz run hello -> the guest builds and runs the fixture
#   cd /home/harland/rz/projects/prism; rz build --target-os harland
#                                 -> prism and prism_vk skipped as host [[bin]]s,
#                                    every Harland [[bin]] built, exit 0, back at
#                                    the prompt within the prompt timeout
#   rz build --target-os harland --bin prism_vk
#                                 -> refused by name: a host [[bin]], exit 1
#   mkdir /home/devbox; ls /home  -> /home is writable and persists for the session
#   ritz1 $INDIUM/test/fixtures/hello.ritz ... ; echo $? -> 0
#   rllvm -c /tmp/hello.ll ... ; echo $?          -> 0
#   rld ... /lib/ritz_start.o /tmp/hello.o ; echo $? -> 0
#   /tmp/hello                    -> Hello, world!
#   ls /share/ritzlib             -> ritzlib's sources, linked into /src/rz
#   rz run $INDIUM/test/fixtures/devbox-pkg
#                                 -> package ok: 2 names, first ritz, and
#                                    math ok: sqrt 1500000 sin 500000 cos 500000
#   cd /home; rz new hello; cd hello; rz build; rz run; rz run -- ritz
#                                 -> Created hello (bin), the host build stream
#                                    (📦, 🔨, ✓ build/debug/hello, ⏱),
#                                    Hello, world!, Hello, ritz!
#   cd /home; rz new greet --lib; cd greet; rz build
#                                 -> Created greet (lib), and
#                                    ✓ build/debug/libgreet.a
#   cd /home/harland/rz/projects/ritz/ritzlib; rz build
#                                 -> ✓ build/debug/libritzlib.a: the guest's own
#                                    deterministic ar writer, and ♻ N of M: the
#                                    modules devbox-pkg's build (run from /)
#                                    compiled come from the shared store
#   ritz1 .../devbox-pkg/src/main.ritz; rllvm; rld with that archive
#   /tmp/pkg                      -> package ok: 2 names, first ritz, and the
#                                    math line, linked from libritzlib.a
#                                    rather than the sources (sqrt, sin and
#                                    cos: ritzlib.math's float tables and
#                                    sqrtsd through the guest's rllvm)
#   find / -name SOURCE_COMMIT; du /; /bin/ls -1 <big dir>
#                                 -> each prints its first result while it is
#                                    still running, proved on the serial: no
#                                    prompt behind the line, then Ctrl-C and
#                                    `$?` = 130
# then `exit`, which returns to init's shell mode and powers the machine off.
# Nothing is compiled on the host: the guest's own toolchain does the work.
# The package build is a real ritz.toml package with a ritzlib
# dependency, built by the guest's rz, so it fails if /share/ritzlib is
# missing or too old.
#
# Usage: tools/devbox_smoke.sh
#        SKIP_BUILD=1      consume build/boot/shell and its storage disk (the
#                          session boots a disk of its size that holds
#                          only the monorepo, at /home/harland/rz)
#        BOOT_TIMEOUT=N    seconds to wait for each prompt (default 300;
#                          TCG: x4)
#        KEEP_WORK=DIR     copy the serial transcript (devbox.log) into DIR
#        SHELL_BOOT=D      the boot volume: D.img is booted, packed from the
#                          directory D, with the root pool D.goliath
#                          (default build/boot/shell)
#        SHELL_STORAGE=F   the persistent disk (default build/shell-storage.qcow2)
#        OVMF_CODE=F       OVMF firmware (default: search the usual paths)
#
# Exit: 0 = every check passed; 1 = a check or the build failed; 3 = a
# required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
HARLAND_TOOLS="$PROJECTS_DIR/harland/tools"
TIMEOUT="${BOOT_TIMEOUT:-300}"
SHELL_BOOT="${SHELL_BOOT:-$INDIUM_DIR/build/boot/shell}"
SHELL_STORAGE="${SHELL_STORAGE:-$INDIUM_DIR/build/shell-storage.qcow2}"
INDIUM_TAR="${INDIUM_TAR:-$INDIUM_DIR/build/indium-initramfs.tar}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
. "$PROJECTS_DIR/harland/tools/qemu_epoll.sh"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

# The image. The gate builds it once; a human `make shell` boot uses the one
# it built.
if [ "${SKIP_BUILD:-0}" != "1" ]; then
    command -v make >/dev/null || setup_error "make not found"
    make -C "$INDIUM_DIR" shell-image OVMF_CODE="$OVMF_CODE" \
        SHELL_BOOT="$SHELL_BOOT" SHELL_STORAGE="$SHELL_STORAGE" \
        || { echo "FAIL: building the shell image failed"; exit 1; }
fi
for f in "$SHELL_BOOT.img" "$SHELL_BOOT.goliath"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f (run make shell-image)"; exit 1; }
done
[ -f "$SHELL_STORAGE" ] || { echo "FAIL: not built: $SHELL_STORAGE (run make shell-image)"; exit 1; }
# shellcheck source=SCRIPTDIR/../../harland/tools/work_tree.sh
. "$HARLAND_TOOLS/work_tree.sh"
. "$SCRIPT_DIR/root_volume.sh"
work_tree_need_goliath2

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

# The session's persistent disk: one of SHELL_STORAGE's size holding only the
# monorepo's writable copy (harland's tools/work_tree.sh), so what the session
# makes under /home (persistent, like /var) starts from the same tree on every
# run and never reaches the disk `make shell` keeps.
command -v qemu-img >/dev/null || setup_error "qemu-img not found"
SESSION_STORAGE="$WORK/storage.qcow2"
STORAGE_BYTES=$(qemu-img info --output=json "$SHELL_STORAGE" | python3 -c 'import json, sys; print(json.load(sys.stdin)["virtual-size"])') \
    || { echo "FAIL: qemu-img info $SHELL_STORAGE failed"; exit 1; }
SRC_TAR="$INDIUM_DIR/build/src/src.tar"
[ -f "$SRC_TAR" ] || { echo "FAIL: not built: $SRC_TAR (run make shell-image)"; exit 1; }
work_tree_disk "$SRC_TAR" "$WORK/storage.raw" "$STORAGE_BYTES" || exit 1
qemu-img convert -q -f raw -O qcow2 "$WORK/storage.raw" "$SESSION_STORAGE" \
    || { echo "FAIL: qemu-img convert failed"; exit 1; }
rm -f "$WORK/storage.raw"

# The machine: `make print-shell-qemu` is one command line, so a hand-run
# `make shell` and this script boot the same guest. It has no display or
# serial; shell_session.py adds the serial socket, and this adds headless
# display. KVM when it works (the /bin toolchain is slow under TCG).
mapfile -t QEMU_ARGV < <(make -s -C "$INDIUM_DIR" print-shell-qemu \
    OVMF_CODE="$OVMF_CODE" SHELL_BOOT="$SHELL_BOOT" SHELL_STORAGE="$SESSION_STORAGE") \
    || { echo "FAIL: make print-shell-qemu failed"; exit 1; }
# The machine chose its accelerator (tools/qemu_accel.sh): KVM where it
# works, else TCG.
MODE=TCG
for word in "${QEMU_ARGV[@]}"; do
    if [ "$word" = kvm ]; then MODE=KVM; fi
done
if [ "$MODE" = TCG ]; then
    if [ "${REQUIRE_KVM:-0}" = "1" ]; then
        echo "SKIP: KVM unavailable (REQUIRE_KVM=1)"
        exit 0
    fi
    TIMEOUT=$((TIMEOUT * 4))
fi
QEMU_ARGV+=("-display" "none")
echo "boot: $MODE"

LOG="$WORK/devbox.log"
ARGV_FILE="$WORK/qemu.argv"
printf '%s\n' "${QEMU_ARGV[@]}" > "$ARGV_FILE"

# What the guest's `rz list` must count in /src/rz: what the host's rz0
# counts for this checkout (src_layer.py refuses a layer whose staged tree
# lists anything else).
REPO_ROOT="$(dirname "$PROJECTS_DIR")"
PROJECTS="$(RZ_ROOT="$REPO_ROOT" python3 "$REPO_ROOT/rz0" list \
    | sed -n 's/^Projects (\([0-9]*\)):.*/\1/p')"
[ -n "$PROJECTS" ] || { echo "FAIL: rz0 list on $REPO_ROOT printed no project count"; exit 1; }
# How many of prism's [[bin]]s the guest's `rz build --target-os harland`
# builds: those whose target_os is harland.
PRISM_HARLAND_BINS="$(grep -c '^target_os = "harland"' "$PROJECTS_DIR/prism/ritz.toml")"
[ "$PRISM_HARLAND_BINS" -gt 0 ] || { echo "FAIL: prism's ritz.toml names no Harland [[bin]]"; exit 1; }

echo "--- boot: dev-box shell (timeout ${TIMEOUT}s per prompt)"
SHELL_TYPE_DELAY="${SHELL_TYPE_DELAY:-0.01}" python3 - "$LOG" "$TIMEOUT" "$ARGV_FILE" "$HARLAND_TOOLS" "$PROJECTS" "$PRISM_HARLAND_BINS" "$WORK_TREE" <<'PY'
import re
import sys

log, timeout, argv_file, tools_dir = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4]
projects = int(sys.argv[5])
prism_harland_bins = int(sys.argv[6])
sys.path.insert(0, tools_dir)
import shell_session as ss

qemu = open(argv_file).read().splitlines()

BIN_TOOLS = ("ls", "ritz1", "rllvm", "razm", "rld", "rz", "rzsh", "ssh", "ssh-keygen")
# What a tool reads at a fixed path: /lib's, never /bin's.
LIB_INPUTS = ("ritz_start.o", "linker_pie.ld", "isr_stubs.s", "isr_stubs.linux.o")
# Programs that belong to init's Tier-1 suite or the shell's tty checks: a
# clean /bin must not list any of them.
FIXTURES = ("args_test", "fault_child", "cat_motd", "spin", "sys_test", "hello_tier1")


# ls colours its names on a terminal, and COM1 is one: compare the text.
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def nonempty(lines):
    return [plain for plain in (ANSI.sub("", line) for line in lines) if plain]


def words(lines):
    return [w.rstrip("/") for w in " ".join(nonempty(lines)).split()]


def ls_bin(ls):
    names = set(words(ls))
    return (all(t in names for t in BIN_TOOLS)
            and not any(f in names for f in FIXTURES + LIB_INPUTS))


def ls_lib(ls):
    names = set(words(ls))
    return all(f in names for f in LIB_INPUTS)


def only(want):
    return lambda ls: nonempty(ls) == [want]


def no_error(prefix):
    return lambda ls: not any(line.startswith(prefix) for line in nonempty(ls))


def contains(want):
    return lambda ls: any(want in line for line in nonempty(ls))


def contains_all(*wants):
    return lambda ls: all(contains(want)(ls) for want in wants)


def made(path):
    """The ✓ line rz build prints for `path`, which it shows relative to the
    working directory, as the host rz does."""
    return lambda ls: any("  ✓ " in line and path in line for line in nonempty(ls))


def clean_build(ls):
    """No failed step, and no line from rld, which prints only what is wrong
    with a link, even one that exits 0."""
    return not any("Error:" in line or "  ✗" in line or "rld:" in line for line in ls)


def built(package, *outputs, steps=()):
    """rz build's host-shaped stream: the 📦 line, each 🔨 step named, a ✓
    line per output and the ⏱ summary."""
    def check(ls):
        return (contains(f"📦 Building {package} (debug)...")(ls)
                and all(contains(f"  🔨 {step}")(ls) for step in steps)
                and all(made(out)(ls) for out in outputs)
                and contains(f"⏱ {package}: ")(ls)
                and contains("⏱ slowest: ")(ls)
                and clean_build(ls))
    return check


SHARED_CACHE = re.compile(r"♻ ([0-9]+) of [0-9]+ module object\(s\) from the shared cache")


def from_shared_cache(ls):
    """rz build copied at least one module's object from the shared store."""
    return any(int(m.group(1)) > 0 for m in map(SHARED_CACHE.search, nonempty(ls)) if m)


# devbox-pkg's ritzlib.math line: sqrt(2.25), sin(pi/6), cos(pi/3) in
# millionths.
PKG_MATH = "math ok: sqrt 1500000 sin 500000 cos 500000"


def du_nested(ls):
    paths = {line.split("\t", 1)[1] for line in nonempty(ls) if "\t" in line}
    return ("/src/rz/projects/indium/test/fixtures/devbox-pkg" in paths
            and "/src/rz/projects/indium/test/fixtures/devbox-pkg/src" in paths
            and "/src/rz/projects/indium/test/fixtures/devbox-pkg/src/main.ritz" in paths)


# The storage disk's writable copy of the monorepo (harland's work_tree.sh).
WORK_TREE = sys.argv[7]
INDIUM = f"{WORK_TREE}/projects/indium"
# How the guest names a [[bin]] with no target_os.
HOST_BIN = "no target_os (a host [[bin]]), not harland"
RZ_FIXTURE = f"{WORK_TREE}/projects/rz/testdata/fixtures/harland-workspace"
# A quarter second of LAME-encoded audio from the decoder's own fixtures.
JAMZ_SONG = "/src/rz/projects/audio/test/fixtures/l3_48k_320.mp3"

DEVBOX_SESSION = [
    ("ls /bin", "lists the toolchain, rzsh and rz, no Tier-1 fixture and no link input", ls_bin),
    ("ls /lib", "holds the start object, the linker script and the razm reference", ls_lib),
    # The machine's HD Audio (print-shell-qemu's, on a silent audiodev): the
    # kernel's driver claims the controller behind the IOMMU and the stream
    # completes, so `make shell` plays the tone on the host.
    (f"jamz {JAMZ_SONG}", "jamz plays an MP3 on the shell machine's HD Audio",
     lambda ls: contains("[1/1] l3_48k_320  0:00")(ls) and not contains("jamz:")(ls)),
    ("echo $?", "jamz exits 0", only("0")),
    # jamz never powers the machine off: only the HDA boot test's init does.
    ("echo jamz-left-it-up", "the machine is still up after jamz", only("jamz-left-it-up")),
    ("cat /sys/mem/free_bytes", "the guest reports its free RAM",
     lambda ls: any(line.strip().isdigit() for line in nonempty(ls))),
    ("rz --version", "the Harland rz prints its version", only("rz 0.1.0")),
    ("cat /src/rz/SOURCE_COMMIT", "the image names the commit its sources came from",
     lambda ls: any(line.startswith("commit ") for line in ls)),
    ("cd /src/rz", "enters the monorepo", no_error("cd:")),
    ("rz list", "the Harland rz lists every project of the monorepo",
     contains(f"Projects ({projects}):")),
    ("/test/src_check", "every file under /src/rz matches its MANIFEST.sha256",
     contains("[src_check] OK ")),
    ("echo $?", "src_check exits 0", only("0")),
    ("mkdir /src/rz/build", "the shipped sources are read-only",
     contains("Read-only file system")),
    (f"cd {RZ_FIXTURE}", "enters the rz fixture workspace in /home",
     no_error("cd:")),
    ("rz list", "the Harland rz lists the fixture's three projects",
     lambda ls: "Projects (3):" in ls
     and any(line.startswith("alpha") for line in ls)
     and any(line.startswith("beta") for line in ls)
     and any(line.startswith("hello") for line in ls)),
    ("rz build hello", "the guest builds the fixture's hello package",
     lambda ls: made("projects/hello/build/debug/hello")(ls)
     and clean_build(ls)),
    ("echo $?", "the guest build exits 0", only("0")),
    ("rz run hello", "the guest runs the program it built",
     contains("Hello, world!")),
    ("echo $?", "the guest run exits 0", only("0")),
    # A workspace package with host [[bin]]s beside its Harland ones: the
    # guest skips the host ones by name, builds the rest, and comes back to
    # the prompt (a hang fails as no prompt within the timeout).
    (f"cd {WORK_TREE}/projects/prism", "enters prism", no_error("cd:")),
    ("rz build --target-os harland", "the guest builds every Harland [[bin]] of prism",
     lambda ls: contains_all(f"⏭ prism skipped: {HOST_BIN}", f"⏭ prism_vk skipped: {HOST_BIN}",
                             f"⏱ prism: {prism_harland_bins} targets, ")(ls)
     and clean_build(ls)),
    ("echo $?", "the prism build exits 0", only("0")),
    ("rz build --target-os harland --bin prism_vk", "a host [[bin]] is refused by name",
     contains(f"Error: prism: [[bin]] prism_vk has {HOST_BIN}")),
    ("echo $?", "the refusal exits 1", only("1")),
    ("cd /", "returns to the root directory", no_error("cd:")),
    ("mkdir /home/devbox", "/home is writable", no_error("mkdir:")),
    ("mkdir /tmp/devbox", "/tmp is writable", no_error("mkdir:")),
    ("ls /home", "the directory survives to the next command",
     lambda ls: "devbox" in words(ls)),
    (f"ritz1 {INDIUM}/test/fixtures/hello.ritz -o /tmp/hello.ll "
     "--target x86_64-unknown-none --target-os harland -I /share",
     "the shipped compiler compiles hello.ritz",
     lambda ls: not any("error:" in line for line in ls)),
    ("echo $?", "the compile exits 0", only("0")),
    ("rllvm -c /tmp/hello.ll -o /tmp/hello.o", "rllvm turns the .ll into an object",
     lambda ls: not any("error" in line.lower() for line in ls)),
    ("echo $?", "rllvm exits 0", only("0")),
    ("rld --pie --no-dynamic-linker -T /lib/linker_pie.ld -o /tmp/hello "
     "/lib/ritz_start.o /tmp/hello.o", "rld links it against the image's shim",
     lambda ls: not any("error" in line.lower() or "rld:" in line for line in ls)),
    ("echo $?", "rld exits 0", only("0")),
    ("/tmp/hello", "the linked program runs and prints", contains("Hello, world!")),
    # A real package: rz builds its ritz.toml [[bin]] and every
    # module it imports from the image's /share/ritzlib, so a missing or
    # stale ritzlib fails the build, and the run pins what it built.
    ("ls /share/ritzlib", "the image ships ritzlib's sources",
     lambda ls: "gvec.ritz" in words(ls) and "strview.ritz" in words(ls)),
    (f"rz run {INDIUM}/test/fixtures/devbox-pkg",
     "rz builds the package against /share/ritzlib and runs it",
     contains_all("package ok: 2 names, first ritz", PKG_MATH)),
    ("echo $?", "the package exits 0", only("0")),
    ("ls /home", "the session's /home directory is still there after the build",
     lambda ls: "devbox" in words(ls)),
    # rz end to end: a fresh package scaffolded, built with the
    # image's toolchain and run, by rz alone.
    ("cd /home", "enters /home", no_error("cd:")),
    ("rz new hello", "rz new scaffolds ./hello", contains("Created hello (bin)")),
    ("cd hello", "enters the new package", no_error("cd:")),
    ("rz build", "rz build compiles, assembles and links it",
     lambda ls: built("hello", "build/debug/hello", steps=("compile src.main", "link hello"))(ls)
     and contains("⏱ hello: 1 target, 0 reused, 1 rebuilt in ")(ls)),
    ("echo $?", "rz build exits 0", only("0")),
    ("rz run", "rz run builds and runs it", contains("Hello, world!")),
    ("rz run -- ritz", "rz run passes the arguments after --", contains("Hello, ritz!")),
    ("cd /home", "returns to /home", no_error("cd:")),
    ("rz new greet --lib", "rz new --lib scaffolds a library", contains("Created greet (lib)")),
    ("cd greet", "enters the library", no_error("cd:")),
    ("rz build", "rz build writes the library's archive",
     built("greet", "build/debug/libgreet.a", steps=("archive libgreet.a",))),
    ("echo $?", "rz build exits 0", only("0")),
    ("cd /", "returns to the root directory", no_error("cd:")),
    # The archiver end to end: the guest builds ritzlib as a
    # [[lib]] (libritzlib.a, written by rz itself since the image has no ar),
    # then links a program against that archive instead of the module
    # sources, so rld has to pull the members the program uses out of it.
    (f"cd {WORK_TREE}/projects/ritz/ritzlib", "enters the ritzlib package", no_error("cd:")),
    # devbox-pkg's build above, run from /, compiled the ritzlib modules it
    # imports: this build, run from inside the workspace, copies those
    # objects from the machine's shared store instead of compiling them again.
    ("rz build", "the guest archives every ritzlib module, reusing devbox-pkg's objects",
     lambda ls: built("ritzlib", "build/debug/libritzlib.a")(ls) and from_shared_cache(ls)),
    ("echo $?", "the ritzlib archive build exits 0", only("0")),
    (f"ritz1 {INDIUM}/test/fixtures/devbox-pkg/src/main.ritz -o /tmp/pkg.ll "
     "--target x86_64-unknown-none --target-os harland -I /share",
     "the shipped compiler emits the package's undefined symbols",
     lambda ls: not any("error:" in line for line in ls)),
    ("echo $?", "the package compile exits 0", only("0")),
    ("rllvm -c /tmp/pkg.ll -o /tmp/pkg.o", "rllvm makes its object",
     lambda ls: not any("error" in line.lower() for line in ls)),
    ("echo $?", "rllvm exits 0", only("0")),
    ("rld --pie --no-dynamic-linker -T /lib/linker_pie.ld -o /tmp/pkg "
     f"/lib/ritz_start.o /tmp/pkg.o {WORK_TREE}/projects/ritz/ritzlib/build/debug/libritzlib.a",
     "rld resolves the program from libritzlib.a",
     lambda ls: not any("error" in line.lower() or "rld:" in line for line in ls)),
    ("echo $?", "the archive link exits 0", only("0")),
    ("/tmp/pkg", "the program linked from the archive runs",
     contains_all("package ok: 2 names, first ritz", PKG_MATH)),
    # Harland's stat zeroes st_ino, so du's seen set must not collapse every
    # directory onto one key: the nested devbox-pkg and its
    # src/ each get a line, as they do on Linux.
    ("du -a /src/rz/projects/indium/test/fixtures",
     "du walks into a nested directory", du_nested),
]

# The dev-box checks replace the shell boot's session; the tty and paste
# checks belong to the shell boot, not this one.
ss.SESSION = DEVBOX_SESSION
ss.tty_session = lambda con, t: 0
ss.paste_session = lambda con, t: 0

# Progress on the serial console. The needle is the first output
# line, chosen so it cannot occur in the echoed command. find and du walk
# thousands of files after printing it; ls reads and sorts one large
# directory, then writes a line per entry. Each is killed while it is still
# running, so a tool that buffered its whole output would time out with no
# line at all.
LS_BIG = "/src/rz/projects/ritz/ritz0/tests"
ss.PROGRESS = [
    ("find / -name SOURCE_COMMIT", f"\n{WORK_TREE}/SOURCE_COMMIT".encode(),
     "find -name prints its first match while the walk goes on"),
    ("du /", b"\t/",
     "du prints its first finished directory while the walk goes on"),
    (f"/bin/ls -1 --color=never {LS_BIG}", b"\ntest_aggregate_eq_refused.py",
     "ls -1 prints its first entry while the listing goes on"),
]
sys.exit(ss.main([log, str(timeout), "--", *qemu]))
PY
rc=$?

# The transcript is the evidence: name the numbers even on a failure.
if [ -f "$SESSION_STORAGE" ]; then
    echo "dev-box: storage $(stat -c %s "$SESSION_STORAGE") bytes"
fi
if [ -f "$INDIUM_TAR" ]; then
    echo "dev-box: system tree $(stat -c %s "$INDIUM_TAR") bytes"
fi
if [ -f "$SRC_TAR" ]; then
    echo "dev-box: /src/rz $(tar tvf "$SRC_TAR" ./src/rz | awk '$1 ~ /^-/ {n++; b += $3} END {print n " files, " b " bytes"}'); src layer $(stat -c %s "$SRC_TAR") bytes"
fi
# The guest's own headroom report: free RAM after
# boot, which is also /tmp's capacity (it is the RAM runtime tree).
if [ -f "$LOG" ]; then
    FREE="$(tr -d '\r' < "$LOG" | grep -A1 -F 'cat /sys/mem/free_bytes' | sed -n '2p' | tr -cd '0-9')"
    [ -n "$FREE" ] && echo "dev-box: guest free RAM $FREE bytes"
fi

if [ "$rc" -eq "$EXIT_SETUP" ]; then
    echo "SETUP ERROR: QEMU could not be started" >&2
    exit "$EXIT_SETUP"
fi
bash "$HARLAND_TOOLS/kernel_complaints.sh" "$LOG" || rc=1
root_volume_booted "$LOG" || rc=1
# The session is the deepest the gate boots: a syscall path past half the
# stack fails here, while it still fits.
if [ -f "$LOG" ]; then
    bash "$HARLAND_TOOLS/stack_budget.sh" "$LOG" 50 || rc=1
fi
if [ "$rc" -ne 0 ]; then
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" 2>/dev/null; then
        echo "FAIL: kernel exception or panic on the serial console"
    fi
    echo "----- serial tail -----"
    tail -c 2000 "$LOG" 2>/dev/null | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: dev-box shell image boots to a working /bin and builds hello on the guest ($MODE)"
exit 0
