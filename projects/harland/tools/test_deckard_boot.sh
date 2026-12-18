#!/bin/bash
# Boot Harland with a slirp user network and run /bin/deckard in rzsh: clone,
# fetch, commit and push a repository over smart HTTP and over verified HTTPS,
# then check the checkout against the one git makes from the same server and
# what the guest pushed against what host git reads back.
#
# The repository is a slice of this monorepo (deckard's object layer and
# docs, grab's library) served
# by `git http-backend` behind projects/deckard/test/http_backend_server.py,
# plain and with TLS, on the host's loopback; QEMU's user network maps the
# guest's 10.0.2.2 to it, so no internet is needed. The guest reaches the
# servers by name: projects/dns's hermetic fixture (tools/dns_fixture.sh)
# answers every *.corp.test A with 10.0.2.2, and the image's
# /etc/resolve.toml makes it resolvd's only server, so git.corp.test
# resolves only through the guest's resolver. Before the boot this script
# makes a throwaway CA with openssl, a leaf whose only name is git.corp.test
# (no IP SAN), and a leaf naming another host for a second TLS server; a
# fourth server hands out the CA's bundle. tools/deckard_session.py then types
# the deckard commands and checks each one's output, exit code and the files
# it wrote: a clone over http, the same files' SHA-256 against git's own
# clone, every symlink's target against git's, deckard's status, fsck and
# log; a commit (an edit, an executable, a new directory, the author from the
# guest's gitconfig) pushed over http,
# which host git fscks and reads back as the guest's HEAD, diff and modes; a
# fetch of a commit made after the clone; a non-fast-forward push refused
# with git's message and exit code; a clone over https refused for an
# untrusted certificate, then accepted with http.sslCAInfo set to the CA grab
# fetched, and a commit pushed over it, checked as the http one; a clone
# from the server whose leaf names another host, refused naming the host
# dialled; a clone from a name the fixture says does not exist, refused
# naming it, exiting 128 as git does. A fifth server serves the same
# repository behind Basic auth for a password made per run: clones with no
# credential and with a wrong password are refused as git refuses them, one
# with the password in the URL succeeds and `credential.helper store` keeps
# it in git's format, a clone with no userinfo then gets it from the store,
# and one gets it from a helper program the guest's shell runs; the password
# reaches the serial log only in the command typed with it. The served
# repository accepts pushes (http.receivepack).
#
#   bash projects/harland/tools/test_deckard_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial and server logs there
#   NIC=virtio|e1000e         the NIC (default virtio)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"
NIC="${NIC:-virtio}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v openssl >/dev/null || setup_error "openssl not found (the servers' CA and leaf)"
command -v git >/dev/null || setup_error "git not found (the served repository and the reference clone)"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done
. "$SCRIPT_DIR/accel.sh"
. "$SCRIPT_DIR/dns_fixture.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

# The kernel, loader and staged initramfs are the gate's one OS build,
# consumed read-only.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
BACKEND="$PROJECTS_DIR/deckard/test/http_backend_server.py"
FIXTURE="$PROJECTS_DIR/dns/build/debug/fixture"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/deckard.elf" "$INITRAMFS_BIN/grab.elf" "$INITRAMFS_BIN/resolvd.elf" "$FIXTURE" \
         "$INITRAMFS_BIN/sha256sum.elf" "$INITRAMFS_BIN/stat.elf" "$INITRAMFS_BIN/rzsh.elf" "$BACKEND"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
SERVER_PIDS=()
cleanup() {
    for pid in "${SERVER_PIDS[@]}"; do kill "$pid" 2>/dev/null; done
    [ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland" "$WORK/served" "$WORK/ca"

# The guest's only DNS server: the fixture, which answers *.corp.test with
# the host as slirp shows it. The image names its port, so it starts first.
fixture_start "$WORK/dns.log" 10.0.2.2 || { echo "FAIL: the DNS fixture did not start"; exit 1; }
SERVER_PIDS+=("$FIXTURE_PID")
printf '[default]\nservers = ["10.0.2.2:%s"]\n' "$FIXTURE_PORT" > "$WORK/resolve.toml"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$WORK/resolve.toml:/etc/resolve.toml" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# services-log=console: svcd's netd's lines on the serial log, where the
# session waits for its `[netd] configured` lease line.
printf '%s\n' "-- mode=shell services-log=console" > "$WORK/esp/harland/cmdline"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# The served repository: two commits over a slice of this tree, the second
# editing a file and adding an executable one, so the pack carries deltas
# and the checkout carries a mode. The first also carries the monorepo's
# kinds of symlink: CLAUDE.md -> AGENTS.md beside it, and a link to a
# directory (grablib -> projects/grab/lib), so the checkout makes them
# through ritzlib.confined's symlinkat.
make_repo() {
    export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
    export GIT_AUTHOR_NAME=Boot GIT_AUTHOR_EMAIL=boot@example.com
    export GIT_COMMITTER_NAME=Boot GIT_COMMITTER_EMAIL=boot@example.com
    local src="$WORK/src"
    mkdir -p "$src" &&
    git -C "$ROOT_DIR" archive HEAD projects/deckard/lib/object projects/deckard/docs projects/grab/lib \
        | tar -x -C "$src" &&
    printf '# Agents\n\nThe file CLAUDE.md links to.\n' > "$src/AGENTS.md" &&
    ln -s AGENTS.md "$src/CLAUDE.md" &&
    ln -s projects/grab/lib "$src/grablib" &&
    git -C "$src" init -q -b main &&
    git -C "$src" add -A && git -C "$src" commit -q -m "slice of the monorepo" &&
    printf '\n# edited by the second commit\n' >> "$src/projects/deckard/docs/DESIGN.md" &&
    printf '#!/bin/sh\necho hello\n' > "$src/run.sh" && chmod 755 "$src/run.sh" &&
    git -C "$src" add -A && git -C "$src" commit -q -m "edit a file, add a script" &&
    git clone -q --bare "$src" "$WORK/served/repo.git" &&
    git -C "$WORK/served/repo.git" config http.receivepack true
}
make_repo >"$WORK/repo.log" 2>&1 || { echo "FAIL: could not build the served repository"; cat "$WORK/repo.log"; exit 1; }

# A throwaway CA; a leaf whose only name is the one the guest dials (a DNS
# SAN, no IP SAN); a leaf for another host under the same CA.
make_leaf() {   # make_leaf STEM NAME SERIAL: $WORK/STEM.pem and .key
    printf 'subjectAltName = DNS:%s\n' "$2" > "$WORK/$1.ext" &&
    openssl genpkey -algorithm ed25519 -out "$WORK/$1.key" &&
    openssl req -new -key "$WORK/$1.key" -out "$WORK/$1.csr" -subj "/CN=$2" &&
    openssl x509 -req -in "$WORK/$1.csr" -CA "$WORK/ca/ca.pem" -CAkey "$WORK/ca.key" \
        -set_serial "$3" -extfile "$WORK/$1.ext" -out "$WORK/$1.pem" -days 2
}
make_pki() {
    openssl genpkey -algorithm ed25519 -out "$WORK/ca.key" &&
    openssl req -new -x509 -key "$WORK/ca.key" -out "$WORK/ca/ca.pem" \
        -days 2 -subj "/CN=Ritz Deckard Boot CA" &&
    make_leaf leaf git.corp.test 1 &&
    make_leaf other elsewhere.corp.test 2
}
make_pki >"$WORK/openssl.log" 2>&1 \
    || { echo "FAIL: openssl could not make the CA and leaf"; cat "$WORK/openssl.log"; exit 1; }

LIFETIME=$((TIMEOUT + 60))
start_server() {   # start_server NAME ARGS... : sets PORT_<NAME>
    local name="$1"; shift
    exec {fd}< <("$@" 2>"$WORK/$name.log")
    SERVER_PIDS+=("$!")
    local port=""
    read -r -t 30 port <&$fd
    case "$port" in ''|*[!0-9]*) echo "FAIL: the $name server did not print its port"
                                 cat "$WORK/$name.log" 2>/dev/null; exit 1 ;; esac
    printf -v "PORT_$name" '%s' "$port"
}
start_server http python3 "$BACKEND" "$WORK/served" --lifetime "$LIFETIME"
start_server tls python3 "$BACKEND" "$WORK/served" --lifetime "$LIFETIME" \
    --tls "$WORK/leaf.pem" "$WORK/leaf.key"
start_server other python3 "$BACKEND" "$WORK/served" --lifetime "$LIFETIME" \
    --tls "$WORK/other.pem" "$WORK/other.key"
# The Basic server's password, and a credential helper's answer naming it
# for the guest to fetch, so it is never typed.
DECKARD_AUTH_SECRET="$(openssl rand -hex 16)" || setup_error "openssl could not make the Basic password"
export DECKARD_AUTH_SECRET
printf 'username=boot\npassword=%s\n' "$DECKARD_AUTH_SECRET" > "$WORK/ca/credential-answer"
start_server auth python3 "$BACKEND" "$WORK/served" --lifetime "$LIFETIME" \
    --basic "boot:$DECKARD_AUTH_SECRET"
start_server ca python3 "$PROJECTS_DIR/harland/tools/static_server.py" "$WORK/ca" "$LIFETIME"

case "$NIC" in
    virtio) NIC_DEV="virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" ;;
    e1000e) NIC_DEV="e1000e,netdev=net0,romfile=" ;;
    *) setup_error "NIC must be virtio or e1000e, not '$NIC'" ;;
esac

SERIAL="$WORK/serial.log"
: > "$SERIAL"
echo "=== Boot ($NIC): /bin/deckard against git.corp.test (DNS on 127.0.0.1:$FIXTURE_PORT): :$PORT_http (http), :$PORT_tls (https), :$PORT_other (https, another name), :$PORT_auth (http, Basic auth), CA on :$PORT_ca"
timeout "$TIMEOUT" python3 "$SCRIPT_DIR/deckard_session.py" \
    "$SERIAL" "$TIMEOUT" "$PORT_http" "$PORT_tls" "$PORT_other" "$PORT_ca" "$PORT_auth" "$WORK/served/repo.git" "$WORK/src" -- \
    qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device "$NIC_DEV" \
    -netdev "user,id=net0"
rc=$?

[ "$rc" -eq 3 ] && setup_error "QEMU could not be started"
grep -aq "KERNEL PANIC\|EXCEPTION" "$SERIAL" && rc=1
# The names reached the fixture: the guest resolved them, not a literal.
for want in "query git.corp.test type 1 -> A" "query nxdomain.test type 1 -> NXDOMAIN"; do
    grep -aqF "$want" "$WORK/dns.log" || { echo "FAIL: the DNS fixture saw no '$want'"; rc=1; }
done
if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 100 "$SERIAL" 2>/dev/null
    for log in http tls other auth ca dns; do
        echo "--- $log server ---"
        cat "$WORK/$log.log" 2>/dev/null
    done
    exit 1
fi
echo "PASS: /bin/deckard reaches git.corp.test through resolvd and clones, fetches, commits and pushes over http and https verified against that name on Harland, logs in from a URL, the credential store and a helper program; host git agrees with every result"
exit 0
