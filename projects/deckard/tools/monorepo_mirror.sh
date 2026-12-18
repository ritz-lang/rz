# projects/deckard/tools/monorepo_mirror.sh - serve this monorepo, hermetically.
#
# Sourced, not run. The two steps every monorepo-clone check shares: a bare
# mirror of one commit of this repository, and `git http-backend` serving it
# on 127.0.0.1 (test/http_backend_server.py). No network beyond localhost.
# Users: tools/monorepo_clone_check.sh (Linux) and
# projects/harland/tools/test_deckard_monorepo_boot.sh (the guest, DM6).
#
#   monorepo_mirror <served-root> <repo> <commit>
#       <served-root>/rz.git: a bare repository whose `main`, and HEAD, is
#       <commit> of <repo>, packed by upload-pack as a remote would serve it
#       (a fetch over the pack protocol, never hardlinked objects), with
#       every ancestor of <commit> and nothing else. <repo> needs the full
#       history (a CI checkout: fetch-depth 0).
#
#   monorepo_serve <served-root> <lifetime-seconds> [<server-args>...]
#       Starts the server on <served-root>; sets MIRROR_PORT and appends its
#       PID to MIRROR_PIDS. The server exits by itself after the lifetime;
#       a caller's EXIT trap runs `monorepo_stop` to end it sooner.
#       <server-args> pass through (--tls <cert> <key>, --basic <u>:<p>).
#       The server's stderr is <served-root>.server.log.
#
#   monorepo_stop
#       Kills the servers monorepo_serve started.

MIRROR_TOOLS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MIRROR_BACKEND="$MIRROR_TOOLS_DIR/../test/http_backend_server.py"
MIRROR_PIDS=()

monorepo_mirror() {
    local root="$1" repo="$2" commit="$3"
    local sha
    sha="$(git -C "$repo" rev-parse --verify "$commit^{commit}")" || return 1
    mkdir -p "$root" &&
    git init -q --bare -b main "$root/rz.git" &&
    git -C "$root/rz.git" fetch -q --no-tags "$repo" "$sha:refs/heads/main" &&
    git -C "$root/rz.git" config http.receivepack true
}

monorepo_serve() {
    local root="$1" lifetime="$2"; shift 2
    local fd port=""
    exec {fd}< <(exec python3 "$MIRROR_BACKEND" "$root" --lifetime "$lifetime" "$@" \
                 2>"$root.server.log")
    MIRROR_PIDS+=("$!")
    read -r -t 30 port <&"$fd"
    case "$port" in
        ''|*[!0-9]*)
            echo "monorepo_serve: the server did not print its port" >&2
            cat "$root.server.log" >&2 2>/dev/null
            return 1 ;;
    esac
    MIRROR_PORT="$port"
}

monorepo_stop() {
    local pid
    for pid in "${MIRROR_PIDS[@]}"; do
        kill "$pid" 2>/dev/null || true
    done
    MIRROR_PIDS=()
}
