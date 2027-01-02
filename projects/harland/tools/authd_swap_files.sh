# Sourced, not run: what an image needs to swap authd while someone is
# logged in (docs/SUPERVISOR.md section 7.1). The caller has set INITRAMFS_BIN
# and INITRAMFS_TEST (os_out.sh).
#
# authd_swap_files DIR: write into DIR a dev signing root, the signatures of
# the next authd, which is the image's own under another name, and of the
# build that never becomes healthy, and authd_swap_check's manifest; and set
# AUTHD_SWAP_ARGS to mkinitramfs.py's arguments that ship them. Fails when a
# signature could not be made.

AUTHD_SWAP_PKGKEYS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/pkgkeys.py"

authd_swap_files() {
    local dir="$1"
    mkdir -p "$dir"
    python3 "$AUTHD_SWAP_PKGKEYS" dev-root --dir "$dir/keys" >/dev/null || return 1
    authd_swap_sign "$INITRAMFS_BIN/authd.elf" "$dir/authd_next" || return 1
    authd_swap_sign "$INITRAMFS_TEST/authd_swap_check.elf" "$dir/authd_swap_check" || return 1
    cat >"$dir/swap_check.toml" <<'TOML'
name = "authd_swap_check"
exec = "/test/authd_swap_check"
restart = "never"
spawns = true
console = true

[[cap]]
kind = "namespace"
path = "/"
rights = ["read", "write", "execute", "list"]

[[cap]]
kind = "connect"
service = "svcd.admin"
rights = ["swap"]

[[cap]]
kind = "job"
rights = ["kill"]
TOML
    AUTHD_SWAP_ARGS=(
        --dev-keys "$dir/keys"
        --file "$INITRAMFS_BIN/authd.elf:/test/authd_next"
        --file "$dir/authd_next.sig:/test/authd_next.sig"
        --file "$dir/authd_swap_check.sig:/test/authd_swap_check.sig"
        --file "$dir/swap_check.toml:/etc/services/swap_check.toml"
    )
}

# authd_swap_sign BINARY OUT: OUT.sig vouches for BINARY's bytes as authd's.
authd_swap_sign() {
    local keys
    keys="$(dirname "$2")/keys"
    printf 'service = "authd"\nsha256 = "%s"\n' "$(sha256sum "$1" | cut -d' ' -f1)" >"$2.index"
    python3 "$AUTHD_SWAP_PKGKEYS" sign-index --cert "$keys/release.cert" \
        --signer "file:$keys/release.key" --index "$2.index" --out "$2.sig" >/dev/null
}
