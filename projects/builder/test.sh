#!/usr/bin/env bash
# Build the builder image from a clean checkout of one commit and test it by
# running it.
#
#   bash projects/builder/test.sh [--keep] [--reproducible] [<commit>]
#
# <commit> defaults to HEAD.  The build context is `git archive <commit>`:
# no work-tree changes, no .git, no build products.  Two passes, as the
# Dockerfile's header describes: the bootstrap stage (which checks stage 2 ==
# stage 3 itself), then the runtime image labelled with the commit and
# ritz1's sha256.
#
# Then, in the image:
#   - the labels name the commit and the shipped binary's sha256;
#   - every native tool the survey found runs, and clang is CI's major;
#   - pytest runs (a package's test.sh may call it);
#   - ritz1 runs (usage) and compiles a file to IR;
#   - the entrypoint builds and tests a hello package mounted read-only,
#     writes /out, and the binary prints the expected line;
#   - with a cache mounted (RZ_BUILDER_CACHE), a second run of hello
#     compiles nothing and gives the same binary, and a changed compiler
#     misses into a store of its own; a read-only cache runs uncached;
#   - ritzlib and ritzunit are packed: hello's cold run links
#     their archives and compiles none of their modules; the changed
#     compiler refuses them, compiles both from source and links the same
#     binary;
#   - buddhafinger, mounted read-only, builds and tests cold against the
#     packed ritzlib, and again with a changed compiler (from source): same
#     binary, same test counts, both wall times printed;
#   - a package that does not compile exits non-zero, with summary.json ok false;
#   - with the commit's tree mounted as RZ_ROOT, an in-tree package outside
#     projects/ builds with the image's compiler and the mount is unchanged;
#   - `rz-builder os --tree <commit>` on that mounted tree writes
#     out/ritz1/debug/ with a MANIFEST naming the image's ritz1 sha256, the
#     commit, the kernel, the loader and the initramfs; the mount is
#     unchanged, and `os` without --tree exits 2;
#   - no package argument exits 2;
#   - `rz build --all --compiler ritz1` builds every package the
#     image ships, so the shipped sources are complete;
#   - the tree has no .git, no checkout, no test corpus the build ignores;
#   - the unpacked image size is within the budget in README.md.
#
# RITZ1_JOBS, when set, is the bootstrap's make -j (see ritz1-jobs.sh).
# Unset keeps that script's cap. It is not the image default.
#
#   --reproducible  rebuild the bootstrap stage with --no-cache and require
#                   the same ritz1 sha256
#   --keep          keep the images (default: remove them when done)
#
# Docker: DOCKER_CONFIG is honoured.  Exit 0 = every check passed.
set -euo pipefail

keep=0 repro=0 rev=HEAD
for a in "$@"; do
    case "$a" in
        --keep) keep=1 ;;
        --reproducible) repro=1 ;;
        -h|--help) sed -n '2,/^set -euo/p' "$0" | sed 's/^# \{0,1\}//;$d'; exit 0 ;;
        -*) echo "test.sh: unknown option $a" >&2; exit 2 ;;
        *) rev="$a" ;;
    esac
done

ROOT="$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"
commit="$(git -C "$ROOT" rev-parse --verify "$rev^{commit}")"
LLVM_MAJOR=21   # CI's CLANG_VERSION (.github/workflows/main.yml)
BUDGET_MIB=430  # unpacked; README.md, "Size"

fails=0
ok()  { echo "ok   - $1"; }
bad() { echo "FAIL - $1"; fails=$((fails + 1)); }
# The case running now. A command that stops the script under set -e names
# it, so no case ends the run in silence.
case_name="setup"
# ERR also fires under set +e, where a case reads the status itself.
on_err() {
    [[ $- == *e* ]] || return 0
    echo "FAIL - $case_name: '$2' exited $1 at line $3, ending the run"
}
trap 'on_err $? "$BASH_COMMAND" $LINENO' ERR

work="$(mktemp -d)"
boot_tag="rz-builder-bootstrap:${commit:0:12}"
images=()
cleanup() {
    # A root container can leave root-owned files on a bind mount. Remove
    # what we can, then ask a root container to remove the rest. The trap
    # must not turn a green run into exit 1.
    if [[ -n ${work:-} && -d $work ]]; then
        rm -rf "$work" 2>/dev/null || true
        if [[ -d $work ]]; then
            local cleaner=${tag:-${boot_tag:-}}
            if [[ -n $cleaner ]]; then
                docker run --rm --network=none --user 0 --entrypoint rm \
                    -v "$work:/cleanup" "$cleaner" -rf /cleanup >/dev/null 2>&1 || true
            fi
            rm -rf "$work" 2>/dev/null || true
        fi
    fi
    if [[ $keep -eq 0 && ${#images[@]} -gt 0 ]]; then
        docker image rm "${images[@]}" >/dev/null 2>&1 || true
    fi
    return 0
}
trap cleanup EXIT

echo "=== context: git archive ${commit:0:12} ==="
git -C "$ROOT" archive --format=tar "$commit" > "$work/context.tar"

build() {
    local -a jobs=()
    # Only when the caller set it. An empty build-arg would still be the cap,
    # but leaving it off keeps the Dockerfile's own default in the cache key.
    if [[ -n ${RITZ1_JOBS:-} ]]; then
        jobs+=(--build-arg "RITZ1_JOBS=${RITZ1_JOBS}")
    fi
    docker build -f projects/builder/Dockerfile "${jobs[@]}" "$@" - < "$work/context.tar"
}

echo "=== pass 1: bootstrap stage ==="
case_name="pass 1: bootstrap stage"
build --target bootstrap -t "$boot_tag"
images+=("$boot_tag")
sha="$(docker run --rm "$boot_tag" sha256sum projects/ritz/ritz1/build/ritz1 | cut -d' ' -f1)"
echo "ritz1 sha256 $sha"

if [[ $repro -eq 1 ]]; then
    echo "=== reproducible: bootstrap again, no cache ==="
    build --no-cache --target bootstrap -t "$boot_tag-again"
    images+=("$boot_tag-again")
    sha2="$(docker run --rm "$boot_tag-again" sha256sum projects/ritz/ritz1/build/ritz1 | cut -d' ' -f1)"
    [[ "$sha2" == "$sha" ]] && ok "a no-cache rebuild makes the same ritz1 ($sha)" \
        || bad "a no-cache rebuild made ritz1 $sha2, the first $sha"
fi

tag="rz-builder:${commit:0:12}-${sha:0:12}"
echo "=== pass 2: runtime image $tag ==="
case_name="pass 2: runtime image"
build --build-arg "RZ_COMMIT=$commit" --build-arg "RITZ1_SHA256=$sha" -t "$tag"
images+=("$tag")

# The image ENTRYPOINT is rz-builder. These probes name the program.
# A relative path is resolved from WORKDIR /rz; a bare name is PATH.
run() { docker run --rm --network=none --entrypoint "$1" "$tag" "${@:2}"; }

echo "=== checks ==="
case_name="labels"
label() { docker image inspect "$tag" --format "{{ index .Config.Labels \"$1\" }}"; }
[[ "$(label dev.ritz.rz.commit)" == "$commit" ]] && ok "label dev.ritz.rz.commit is $commit" \
    || bad "label dev.ritz.rz.commit is '$(label dev.ritz.rz.commit)', want $commit"
[[ "$(label dev.ritz.ritz1.sha256)" == "$sha" ]] && ok "label dev.ritz.ritz1.sha256 is the shipped binary's" \
    || bad "label dev.ritz.ritz1.sha256 is '$(label dev.ritz.ritz1.sha256)', want $sha"

case_name="native tools"
# Every tool the survey found a build calling (README.md, "Native tools").
for t in clang ld.lld lld-link llvm-ar as ld readelf objcopy ar nm objdump python3 git; do
    if out="$(run "$t" --version 2>&1)"; then ok "$t runs: $(head -1 <<<"$out")"; else bad "$t --version: $out"; fi
done
# deckard's https test mints its certificates with the openssl CLI and
# checks them against the system trust store.
if out="$(run openssl version 2>&1)"; then ok "openssl runs: $out"; else bad "openssl version: $out"; fi
if run test -s /etc/ssl/certs/ca-certificates.crt; then ok "the system CA bundle is present"
else bad "no /etc/ssl/certs/ca-certificates.crt"; fi
# rllvm's and razm's test.sh run `python3 -m pytest`.
if out="$(run python3 -m pytest --version 2>&1)"; then ok "pytest runs: $(head -1 <<<"$out")"; else bad "python3 -m pytest --version: $out"; fi
major="$(run clang --version | sed -n 's/.*clang version \([0-9]*\).*/\1/p' | head -1)"
[[ "$major" == "$LLVM_MAJOR" ]] && ok "clang is LLVM $LLVM_MAJOR" || bad "clang is LLVM '$major', want $LLVM_MAJOR"

case_name="git"
# deckard's tests run real git beside deckard: init, commit,
# a local clone (git-upload-pack) and a push (git-receive-pack), with no
# stderr from init, so a missing template directory would show; git over
# http (git-remote-http reaches curl: the refused port is curl's message,
# not a missing helper's); http_backend_server.py's git-http-backend
# from `git --exec-path`; and support/daemon.ritz's `git daemon`, serving
# a fetch and a push over git:// on loopback.
git_probe='set -e
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null HOME=/tmp
command -v git >/dev/null || { echo "no git on PATH"; exit 1; }
git init -q -b main /tmp/g 2>/tmp/init.err
test ! -s /tmp/init.err || { cat /tmp/init.err; exit 1; }
cd /tmp/g && echo hi > a && git add a
git -c user.name=t -c user.email=t@t commit -qm one
git clone -q --bare /tmp/g /tmp/b.git
git clone -q /tmp/b.git /tmp/c && cd /tmp/c && echo two >> a
git -c user.name=t -c user.email=t@t commit -qam two && git push -q origin main
test "$(git -C /tmp/b.git rev-parse main)" = "$(git rev-parse HEAD)"
test -x "$(git --exec-path)/git-http-backend"
http=$(git ls-remote http://127.0.0.1:9/r.git 2>&1 || true)
case $http in *"Failed to connect"*) ;; *) echo "git over http: $http"; exit 1 ;; esac
git daemon --reuseaddr --listen=127.0.0.1 --port=9418 --base-path=/tmp \
    --export-all --enable=receive-pack --detach --pid-file=/tmp/daemon.pid
tries=0
until served=$(git ls-remote git://127.0.0.1/b.git main 2>/dev/null) && [ -n "$served" ]; do
    tries=$((tries + 1))
    [ "$tries" -lt 50 ] || { echo "git daemon serves nothing on 127.0.0.1:9418"; exit 1; }
    sleep 0.1
done
test "${served%%	*}" = "$(git rev-parse HEAD)"
echo three >> a && git -c user.name=t -c user.email=t@t commit -qam three
git push -q git://127.0.0.1/b.git main
test "$(git -C /tmp/b.git rev-parse main)" = "$(git rev-parse HEAD)"
kill "$(cat /tmp/daemon.pid)"
echo ok'
if out="$(run sh -c "$git_probe" 2>&1)" && [[ $out == ok ]]; then
    ok "git inits, clones and pushes locally and over git daemon, and git-http-backend is on its exec path"
else
    bad "git probe: $out"
fi

case_name="ritz1 runs"
# ritz1 has no --version: its usage line shows the loader and libc
# resolved, and compiling a file shows it works.
usage="$(run projects/ritz/ritz1/build/ritz1 2>&1 || true)"
grep -q '^Usage: ritz1 ' <<<"$usage" && ok "ritz1 runs (usage)" || bad "ritz1: $usage"
ir="$(run sh -c 'printf "fn main() -> i32\n    42\n" > /tmp/m.ritz && projects/ritz/ritz1/build/ritz1 /tmp/m.ritz -o /tmp/m.ll && grep -c "^define" /tmp/m.ll' 2>&1)" \
    && ok "ritz1 compiles a file to IR ($ir definitions)" || bad "ritz1 compile: $ir"

case_name="hello"
# hello: a package outside the image's tree, mounted read-only. The
# entrypoint builds and tests it and writes /out. The mount must not change.
mkdir -p "$work/hello/src" "$work/hello/test" "$work/hello-out"
cat > "$work/hello/ritz.toml" <<'EOF'
[package]
name = "hello"
version = "0.1.0"
sources = ["src"]

[[bin]]
name = "hello"
entry = "main::main"
EOF
cat > "$work/hello/src/main.ritz" <<'EOF'
import ritzlib.io

fn main() -> i32
    print("Hello from the Ritz builder\n")
    0
EOF
cat > "$work/hello/test/test_hello.ritz" <<'EOF'
[[test]]
fn test_arithmetic() -> i32
    assert 2 + 3 == 5
    0
EOF
hello_before=$(find "$work/hello" -type f -print0 | sort -z | xargs -0 sha256sum)
set +e
# seccomp=unconfined: the default profile rejects io_uring_* with EPERM.
docker run --rm --network=none --security-opt seccomp=unconfined \
    -v "$work/hello:/src/projects/hello:ro" \
    -v "$work/hello-out:/out" \
    "$tag" /src/projects/hello >"$work/hello-entry.log" 2>&1
hello_rc=$?
set -e
hello_after=$(find "$work/hello" -type f -print0 | sort -z | xargs -0 sha256sum)
hello_ok=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("ok"))' \
    "$work/hello-out/summary.json" 2>/dev/null || echo missing)
hello_passed=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["test"].get("passed"))' \
    "$work/hello-out/summary.json" 2>/dev/null || echo missing)
if [[ $hello_rc -eq 0 && $hello_ok == True && $hello_passed == 1 && $hello_before == "$hello_after" ]]; then
    ok "hello: entrypoint builds and tests a read-only mount, summary ok, 1 test"
else
    bad "hello entrypoint rc=$hello_rc ok=$hello_ok tests=$hello_passed mount-unchanged=$([[ $hello_before == "$hello_after" ]] && echo yes || echo no)"
    sed 's/^/     | /' "$work/hello-entry.log" | tail -30
fi
hello_bin=$(docker run --rm --network=none --security-opt seccomp=unconfined \
    --entrypoint /out/bin/hello \
    -v "$work/hello-out:/out:ro" "$tag" 2>"$work/hello-bin.log" || true)
if [[ $hello_bin == "Hello from the Ritz builder" ]]; then
    ok "hello binary from /out prints the expected line"
else
    bad "hello binary printed '$hello_bin'"; sed 's/^/     | /' "$work/hello-bin.log"
fi

case_name="cache"
# A persistent CAS (RZ_BUILDER_CACHE). Two runs of hello on one
# mounted cache: the first compiles ritzlib, the second compiles nothing and
# gives the same binary and test count. A different compiler (the image's
# plus one byte) gets a store of its own and compiles again; the first
# store is deleted. Mount unchanged throughout.
mkdir -p "$work/cas"
cached_hello() {  # <name> [command run in the container instead of the entrypoint]
    mkdir -p "$work/$1-out"
    local -a cmd=(/src/projects/hello) ep=()
    [[ -n ${2:-} ]] && { ep=(--entrypoint bash); cmd=(-c "$2"); }
    local t0=$SECONDS rc=0
    docker run --rm --network=none --security-opt seccomp=unconfined \
        -v "$work/hello:/src/projects/hello:ro" -v "$work/$1-out:/out" \
        -v "$work/cas:/cache" -e RZ_BUILDER_CACHE=/cache "${ep[@]}" \
        "$tag" "${cmd[@]}" >"$work/$1.log" 2>&1 || rc=$?
    echo "$rc $((SECONDS - t0))"
}
cas_field() {  # <name> <python expression over the summary `s`>
    python3 -c 'import json,sys; s=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))' \
        "$work/$1-out/summary.json" "$2" 2>/dev/null || echo missing
}
read -r cold_rc cold_s < <(cached_hello cold)
read -r warm_rc warm_s < <(cached_hello warm)
cold=$(cas_field cold '(s["cas"]["compiled"], s["test"]["passed"])')
warm=$(cas_field warm '(s["cas"]["compiled"], s["test"]["passed"], s["cas"]["hits"])')
same_bin=$(cmp -s "$work/cold-out/bin/hello" "$work/warm-out/bin/hello" && echo yes || echo no)
if [[ $cold_rc -eq 0 && $warm_rc -eq 0 && $cold =~ ^\([1-9][0-9]*,\ 1\)$ \
      && $warm =~ ^\(0,\ 1,\ [1-9][0-9]*\)$ && $same_bin == yes ]]; then
    ok "cache: cold run compiled $cold (modules, tests) in ${cold_s}s; warm run compiled nothing in ${warm_s}s, same binary"
else
    bad "cache: cold rc=$cold_rc $cold, warm rc=$warm_rc $warm (compiled, tests, hits), same binary: $same_bin"
    sed 's/^/     | /' "$work/warm.log" | tail -20
fi
# The cold run links the packed archives (pack_tree.py): ritzlib for the
# binary, ritzlib and ritzunit for the test, and compiles none of theirs.
# Nor does it build rllvm or razm: the image ships them (RITZ_RLLVM).
cold_pkgs=$(cas_field cold '(s["packages"].get("ritzlib", {}).get("linked"), s["cas"]["by_package"])')
if [[ $cold_pkgs == "('prebuilt', {})" ]] && ! grep -q '🔨 building \(rllvm\|razm\)' "$work/cold.log"; then
    ok "packages: hello's cold run links the prebuilt ritzlib, compiles no ritzlib or ritzunit module and builds no producer"
else
    bad "packages: hello's cold run (ritzlib linked, modules compiled per package) = $cold_pkgs"
    grep '📦\|🔨 building' "$work/cold.log" | sed 's/^/     | /'
fi
read -r other_rc _ < <(cached_hello other \
    'cp /rz/projects/ritz/ritz1/build/ritz1 /tmp/r1 && printf x >> /tmp/r1 && RITZ1=/tmp/r1 exec rz-builder /src/projects/hello')
other=$(cas_field other '(s["cas"]["compiled"] > 0, s["test"]["passed"])')
# A store is a directory; each keeps a <store>.lock beside it,
# and the old store's lock goes with it.
stores=$(find "$work/cas" -mindepth 1 -maxdepth 1 -type d -name 'ritz1-*' | wc -l)
locks=$(find "$work/cas" -mindepth 1 -maxdepth 1 -name 'ritz1-*.lock' | wc -l)
hello_now=$(find "$work/hello" -type f -print0 | sort -z | xargs -0 sha256sum)
if [[ $other_rc -eq 0 && $other == "(True, 1)" && $stores -eq 1 && $locks -eq 1 && $hello_now == "$hello_before" ]]; then
    ok "cache: a changed compiler misses, in a store of its own; the old store is gone"
else
    bad "cache: changed compiler rc=$other_rc $other (compiled any, tests), $stores store(s), $locks lock(s)"
    sed 's/^/     | /' "$work/other.log" | tail -20
fi
# The changed compiler refuses the archives (their compiler_fp is the
# image's) and compiles both packages from source; the binary is the same.
other_pkgs=$(cas_field other '(s["packages"]["ritzlib"]["linked"], "packed by ritz1" in s["packages"]["ritzlib"].get("reason", ""), sorted(s["cas"]["by_package"]))')
same_other=$(cmp -s "$work/cold-out/bin/hello" "$work/other-out/bin/hello" && echo yes || echo no)
if [[ $other_pkgs == "('source', True, ['ritzlib', 'ritzunit'])" && $same_other == yes ]]; then
    ok "packages: a changed compiler compiles ritzlib and ritzunit from source, and links the same hello"
else
    bad "packages: changed compiler (ritzlib linked, reason names the packer, packages compiled) = $other_pkgs, same binary: $same_other"
    grep '📦' "$work/other-out/build.log" | sed 's/^/     | /'
fi

case_name="cache: read-only"
# A cache it can't write (huburght's volume before the repo is trusted, or a
# misowned mount) runs uncached with a warning, never fails the package.
mkdir -p "$work/ro-out"
ro_rc=0
docker run --rm --network=none --security-opt seccomp=unconfined \
    -v "$work/hello:/src/projects/hello:ro" -v "$work/ro-out:/out" \
    -v "$work/cas:/cache:ro" -e RZ_BUILDER_CACHE=/cache \
    "$tag" /src/projects/hello >"$work/ro.log" 2>&1 || ro_rc=$?
ro=$(cas_field ro '(s["cas"]["compiled"] > 0, s["test"]["passed"])')
if [[ $ro_rc -eq 0 && $ro == "(True, 1)" ]] && grep -q 'running uncached' "$work/ro.log"; then
    ok "cache: a read-only cache runs uncached, with a warning"
else
    bad "cache: read-only cache rc=$ro_rc $ro (compiled any, tests)"
    sed 's/^/     | /' "$work/ro.log" | tail -20
fi

case_name="buddhafinger"
# buddhafinger (the packed archives' consumer), mounted read-only from
# the commit's tree, on a cold private CAS: against the packed ritzlib, then
# with a changed compiler, which refuses the archives and compiles ritzlib
# and ritzunit from source as every container did before. Same binary, same
# test counts. The two wall times are the before/after of a cold container.
mkdir -p "$work/bf"
tar -C "$work/bf" -xf "$work/context.tar" projects/buddhafinger
bf_run() {  # <name> [RITZ1 of a changed compiler]: prints "<rc> <seconds>"
    mkdir -p "$work/$1-out"
    local -a ep=() cmd=(/src/projects/buddhafinger)
    if [[ -n ${2:-} ]]; then
        ep=(--entrypoint bash)
        cmd=(-c 'cp /rz/projects/ritz/ritz1/build/ritz1 /tmp/r1 && printf x >> /tmp/r1 && RITZ1=/tmp/r1 exec rz-builder /src/projects/buddhafinger')
    fi
    local t0=$SECONDS rc=0
    docker run --rm --network=none --security-opt seccomp=unconfined \
        -v "$work/bf/projects/buddhafinger:/src/projects/buddhafinger:ro" \
        -v "$work/$1-out:/out" "${ep[@]}" "$tag" "${cmd[@]}" >"$work/$1.log" 2>&1 || rc=$?
    echo "$rc $((SECONDS - t0))"
}
read -r bf_rc bf_s < <(bf_run bf-prebuilt)
read -r bfsrc_rc bfsrc_s < <(bf_run bf-source changed)
bf=$(cas_field bf-prebuilt '(s["ok"], s["packages"]["ritzlib"]["linked"], s["cas"]["by_package"], s["test"]["passed"])')
bfsrc=$(cas_field bf-source '(s["ok"], s["packages"]["ritzlib"]["linked"], sorted(s["cas"]["by_package"]), s["test"]["passed"])')
bf_tests=$(cas_field bf-prebuilt 's["test"]["passed"]')
bfsrc_tests=$(cas_field bf-source 's["test"]["passed"]')
same_bf=$(cmp -s "$work/bf-prebuilt-out/bin/buddhafinger" "$work/bf-source-out/bin/buddhafinger" && echo yes || echo no)
echo "buddhafinger cold container: ${bf_s}s against the packed ritzlib, ${bfsrc_s}s compiling ritzlib and ritzunit from source"
if [[ $bf_rc -eq 0 && $bf == "(True, 'prebuilt', {}, $bf_tests)" && $bf_tests =~ ^[1-9] ]]; then
    ok "buddhafinger builds and tests ($bf_tests tests) against the packed ritzlib, compiling none of ritzlib or ritzunit, in ${bf_s}s cold"
else
    bad "buddhafinger against the packed ritzlib: rc=$bf_rc (ok, ritzlib linked, packages compiled, tests) = $bf"
    sed 's/^/     | /' "$work/bf-prebuilt.log" | tail -30
fi
if [[ $bfsrc_rc -eq 0 && $bfsrc == "(True, 'source', ['ritzlib', 'ritzunit'], $bf_tests)" && $same_bf == yes ]]; then
    ok "buddhafinger with a changed compiler compiles ritzlib and ritzunit from source (${bfsrc_s}s cold): same binary, same $bfsrc_tests tests"
else
    bad "buddhafinger with a changed compiler: rc=$bfsrc_rc (ok, ritzlib linked, packages compiled, tests) = $bfsrc, same binary: $same_bf"
    sed 's/^/     | /' "$work/bf-source.log" | tail -30
fi

case_name="a package that does not compile"
# A package that does not compile: non-zero exit, summary.json ok false.
mkdir -p "$work/bad/src" "$work/bad-out"
cat > "$work/bad/ritz.toml" <<'EOF'
[package]
name = "bad"
version = "0.1.0"
sources = ["src"]

[[bin]]
name = "bad"
entry = "main::main"
EOF
cat > "$work/bad/src/main.ritz" <<'EOF'
fn main() -> i32
    this is not ritz
EOF
set +e
docker run --rm --network=none --security-opt seccomp=unconfined \
    -v "$work/bad:/src/projects/bad:ro" \
    -v "$work/bad-out:/out" \
    "$tag" /src/projects/bad >"$work/bad-entry.log" 2>&1
bad_rc=$?
set -e
bad_ok=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("ok"))' \
    "$work/bad-out/summary.json" 2>/dev/null || echo missing)
if [[ $bad_rc -ne 0 && $bad_ok == False ]]; then
    ok "a package that does not compile exits $bad_rc and summary ok is false"
else
    bad "bad package rc=$bad_rc summary ok=$bad_ok, want non-zero and false"
    sed 's/^/     | /' "$work/bad-entry.log" | tail -20
fi

case_name="mounted workspace"
# main.yml's builder-matrix form: the commit's whole tree
# mounted read-only as RZ_ROOT, an in-tree package outside projects/, built
# only (it has no tests), by the image's own compiler, which the checkout
# lacks. The mount must not change.
mkdir -p "$work/ws" "$work/ws-out"
tar -C "$work/ws" -xf "$work/context.tar"
ws_pkg=bench/regressions/2026-05-04/s2_module_init
ws_before=$(find "$work/ws" -type f -print0 | sort -z | xargs -0 sha256sum)
set +e
docker run --rm --network=none --security-opt seccomp=unconfined \
    -e RZ_ROOT=/ws -v "$work/ws:/ws:ro" -v "$work/ws-out:/out" \
    "$tag" --build-only "$ws_pkg" >"$work/ws-entry.log" 2>&1
ws_rc=$?
set -e
ws_after=$(find "$work/ws" -type f -print0 | sort -z | xargs -0 sha256sum)
ws_ritz1=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("ritz1_sha256"))' \
    "$work/ws-out/summary.json" 2>/dev/null || echo missing)
if [[ $ws_rc -eq 0 && $ws_ritz1 == "$sha" && $ws_before == "$ws_after" ]]; then
    ok "a mounted workspace (RZ_ROOT): $ws_pkg builds with the image's ritz1, mount unchanged"
else
    bad "mounted workspace rc=$ws_rc ritz1=$ws_ritz1 (want $sha) mount-unchanged=$([[ $ws_before == "$ws_after" ]] && echo yes || echo no)"
    sed 's/^/     | /' "$work/ws-entry.log" | tail -30
fi

case_name="rz-builder os"
# `rz-builder os`: the same mounted tree's OS layer, built
# with the image's toolchain alone into /out/ritz1/debug/. Its MANIFEST
# names the image's ritz1 by sha256, the tree by --tree, and the kernel,
# the loader and the initramfs; the mount is still unchanged.
mkdir -p "$work/os-out"
set +e
docker run --rm --network=none --security-opt seccomp=unconfined \
    -e RZ_ROOT=/ws -v "$work/ws:/ws:ro" -v "$work/os-out:/out" \
    "$tag" os --tree "$commit" >"$work/os-entry.log" 2>&1
os_rc=$?
set -e
os_after=$(find "$work/ws" -type f -print0 | sort -z | xargs -0 sha256sum)
os_manifest=$(python3 - "$work/os-out/ritz1/debug/MANIFEST" <<'PY' 2>/dev/null || echo missing
import json, sys
m = json.load(open(sys.argv[1]))
files = m["files"]
staged = any(f.startswith("initramfs/") for f in files)
print(m["compiler"], m["compiler_sha256"], m["source_tree"],
      "harland.elf" in files and "BOOTX64.EFI" in files and staged)
PY
)
if [[ $os_rc -eq 0 && $os_manifest == "ritz1 $sha $commit True" && $ws_before == "$os_after" ]]; then
    ok "rz-builder os: out/ritz1/debug/MANIFEST names the image's ritz1 and $commit, mount unchanged"
else
    bad "rz-builder os rc=$os_rc MANIFEST='$os_manifest' (want 'ritz1 $sha $commit True')" \
        "mount-unchanged=$([[ $ws_before == "$os_after" ]] && echo yes || echo no)"
    sed 's/^/     | /' "$work/os-entry.log" | tail -30
fi
set +e
docker run --rm --network=none --security-opt seccomp=unconfined \
    -e RZ_ROOT=/ws -v "$work/ws:/ws:ro" -v "$work/os-out:/out" \
    "$tag" os >"$work/os-usage.log" 2>&1
os_usage_rc=$?
set -e
[[ $os_usage_rc -eq 2 ]] && ok "rz-builder os without --tree exits 2" \
    || bad "rz-builder os without --tree exited $os_usage_rc, want 2"

case_name="no package argument"
set +e
docker run --rm --network=none --security-opt seccomp=unconfined \
    "$tag" >"$work/usage.log" 2>&1
usage_rc=$?
set -e
[[ $usage_rc -eq 2 ]] && ok "no package argument exits 2" \
    || bad "no package argument exited $usage_rc, want 2"

case_name="rz0 build --all"
if run ./rz0 build --all --compiler ritz1 > "$work/all.log" 2>&1; then
    ok "rz0 build --all under ritz1: $(grep -c '^PKG PASS' "$work/all.log") packages, every one the image ships"
else
    bad "rz0 build --all under ritz1"; grep -E 'PKG FAIL|✗' "$work/all.log" | sed 's/^/     | /'
fi

case_name="what must not ship"
# What must not ship.  test/ ships only where a manifest lists it as sources
# (stage_tree.py); a corpus no manifest builds would be in one of these.
# (Debian's own __pycache__ under /usr is its precompiled stdlib: fine.)
stray="$(run sh -c 'find / -xdev \( -name .git -o -path /src -o -path /opt/venv \) -print 2>/dev/null; find /rz \( -name .ritz-cache\* -o -name __pycache__ -o -path "*/ritzlib/tests" -o -path "*/examples/tier*" \) -print 2>/dev/null' || true)"
[[ -z "$stray" ]] && ok "no .git, checkout, caches or ritzlib/example test corpora in the image" \
    || { bad "the image ships what it must not:"; sed 's/^/     | /' <<<"$stray"; }

case_name="image size"
# The budget is on the unpacked filesystem, measured inside the image:
# `docker image inspect .Size` is the compressed content size under the
# containerd image store and the unpacked size under overlay2, so it would
# mean different things on different hosts.
mib=$(( ($(run du -sxk / | cut -f1) + 1023) / 1024 ))
echo "image $tag: $mib MiB unpacked (budget $BUDGET_MIB MiB); docker reports $(docker image inspect "$tag" --format '{{.Size}}') bytes"
[[ $mib -le $BUDGET_MIB ]] && ok "image size $mib MiB is within the $BUDGET_MIB MiB budget" \
    || bad "image size $mib MiB is over the $BUDGET_MIB MiB budget"

echo
if [[ $fails -eq 0 ]]; then echo "builder image $tag: all checks passed"; exit 0; fi
echo "builder image $tag: $fails check(s) failed"; exit 1
