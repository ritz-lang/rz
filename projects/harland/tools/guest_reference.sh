# shellcheck shell=bash
# guest_reference.sh: the host's build of a [[bin]] the guest builds, and the
# verdict on the guest's hash of it. Sourced after PROJECTS_DIR, OS_COMPILER,
# setup_error and work_tree.sh are set.
#
# The reference is the monorepo layer the guest boots with, unpacked at the
# guest's path and built by the Linux rz with `build --image-root`, which runs
# the guest's own build plan (projects/rz/src/guest_build.ritz) with the Linux
# ritz1, rllvm and rld laid out as the image lays out its toolchain. The guest
# prints its ELF's sha256 as "SELFBUILD_SHA256 <hex>", and the two must be
# equal.

# The link inputs of a guest build, which the image carries in /lib.
SHIM="$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld"
# rz runs the guest's plan; the others are the image's /bin tools for Linux.
HOST_RZ="$PROJECTS_DIR/rz/build/debug/rz"
HOST_COMPILER="$PROJECTS_DIR/ritz/ritz1/build/ritz1"
HOST_RLLVM="$PROJECTS_DIR/rllvm/build/debug/rllvm"
HOST_RLD="$PROJECTS_DIR/rld/build/debug/rld"

# The running reference build; empty when there is none.
ref_pid=""

# guest_reference_need: a SETUP ERROR unless the link inputs and the host's
# toolchain are built.
guest_reference_need() {
    local f
    [ -f "$SHIM" ] || setup_error "runtime shim not built: $SHIM (build the ritz1 Harland ELF first)"
    [ -f "$LINK_SCRIPT" ] || setup_error "linker script not found: $LINK_SCRIPT"
    for f in "$HOST_RZ" "$HOST_COMPILER" "$HOST_RLLVM" "$HOST_RLD"; do
        [ -x "$f" ] || setup_error "the reference build's tool is not built: $f"
    done
}

# guest_reference_build LAYER ROOT PACKAGE PROFILE: build PACKAGE's BIN from
# LAYER, src_layer.py's src.tar, unpacked under ROOT, into REFERENCE.
guest_reference_build() {
    local layer="$1" root="$2" package="$3" profile="$4" began=$SECONDS
    local flags=()
    [ "$profile" = release ] && flags=(--release)
    mkdir -p "$root/bin" "$root/lib"
    tar -xf "$layer" -C "$root" || { echo "unpacking the /src/rz layer failed"; return 1; }
    work_tree_unpack "$layer" "$root" || { echo "unpacking $WORK_TREE failed"; return 1; }
    ln -s "$HOST_COMPILER" "$root/bin/ritz1"
    ln -s "$HOST_RLLVM" "$root/bin/rllvm"
    ln -s "$HOST_RLD" "$root/bin/rld"
    ln -s "$SHIM" "$root/lib/ritz_start.o"
    ln -s "$LINK_SCRIPT" "$root/lib/linker_pie.ld"
    (cd "$root$WORK_TREE" && "$HOST_RZ" build --image-root "$root" "$package" --bin "$BIN" "${flags[@]}") \
        || { echo "the host's reference build of $BIN failed"; return 1; }
    cp "$root$WORK_TREE/$package/build/$profile/$BIN" "$REFERENCE" || return 1
    rm -rf "$root"
    echo "built in $(( SECONDS - began )) s"
}

# guest_reference_start LAYER WORK PACKAGE BIN PROFILE: start building the
# reference beside the boot, into WORK/BIN.reference (REFERENCE), its output
# in WORK/ref.log.
guest_reference_start() {
    BIN="$4"
    REF_PROFILE="$5"
    REF_LOG="$2/ref.log"
    REFERENCE="$2/$BIN.reference"
    guest_reference_build "$1" "$2/ref" "$3" "$REF_PROFILE" > "$REF_LOG" 2>&1 &
    ref_pid=$!
}

# guest_reference_stop: end a reference build still running, before its
# directory goes.
guest_reference_stop() {
    [ -n "$ref_pid" ] || return 0
    kill "$ref_pid" 2>/dev/null && wait "$ref_pid" 2>/dev/null
    ref_pid=""
}

# guest_reference_wait: wait for the reference and print it; 1, with its log,
# when it did not build.
guest_reference_wait() {
    local rc
    wait "$ref_pid"
    rc=$?
    ref_pid=""
    if [ "$rc" -ne 0 ]; then
        cat "$REF_LOG"
        echo "FAIL: the host's reference build of $BIN failed"
        return 1
    fi
    echo "reference: $BIN ($REF_PROFILE) $(stat -c %s "$REFERENCE") bytes sha256 $(sha256sum "$REFERENCE" | cut -d' ' -f1) (host, the guest's plan, $(tail -1 "$REF_LOG"), beside the boot)"
}

# guest_reference_verdict UNIT LOG [GUEST_ELF]: 0 when the sha256 the guest
# printed in LOG is REFERENCE's, else 1 with both, and the first byte where
# GUEST_ELF, the guest's copy, differs. known-failures/ may excuse a mismatch
# under UNIT; a match while it is listed fails (strict xpass). IDENTICAL says
# which it was, for the PASS line.
guest_reference_verdict() {
    local unit="$1" log="$2" guest_elf="${3:-}" guest_sha ref_sha status=pass verdict rc=0
    # shellcheck disable=SC2034  # read by the sourcing script
    IDENTICAL="not yet byte-identical to the host's build (known failure)"
    guest_sha="$(grep -aoE "SELFBUILD_SHA256 [0-9a-f]{64}" "$log" | head -1 | cut -d' ' -f2)"
    if [ -z "$guest_sha" ]; then
        echo "FAIL: no \"SELFBUILD_SHA256 <hex>\" line on the serial console"
        return 1
    fi
    ref_sha="$(sha256sum "$REFERENCE" | cut -d' ' -f1)"
    [ "$guest_sha" = "$ref_sha" ] || status=fail
    verdict="$(python3 "$PROJECTS_DIR/ritz/tools/known_failures.py" verdict --gate boot \
        --compiler "$OS_COMPILER" "$unit" "$status")"
    case "$verdict" in
        pass)
            echo "byte-identical: guest sha256 $guest_sha = host sha256 $ref_sha"
            IDENTICAL="byte-identical to the host's build" ;;
        known*)
            echo "KNOWN: the guest's $BIN is not the host's: guest sha256 $guest_sha, host sha256 $ref_sha"
            echo "  excused by ${verdict#known	}" ;;
        xpass*)
            echo "FAIL: byte-identical (sha256 $guest_sha), but known-failures/ still excuses it: delete the entry"
            echo "  ${verdict#xpass	}"
            rc=1 ;;
        *)
            echo "FAIL: the guest's $BIN is not the host's: guest sha256 $guest_sha, host sha256 $ref_sha"
            rc=1 ;;
    esac
    if [ "$status" = fail ] && [ -f "$guest_elf" ]; then
        echo "first difference (byte offset, guest, host): $(cmp -l "$guest_elf" "$REFERENCE" 2>&1 | head -1)"
    fi
    return "$rc"
}
