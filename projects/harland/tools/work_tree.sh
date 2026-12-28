# shellcheck shell=bash
# work_tree.sh: the monorepo on a boot's storage disk, where the guest builds.
# Sourced after PROJECTS_DIR and setup_error are set.
#
# /src/rz, the sources an image ships, is read-only. A boot that builds in
# the guest gives it a writable copy at WORK_TREE, as a user's clone would
# be, in the Goliath 2 pool on the storage disk (virtio-blk device 1).

WORK_TREE=/home/harland/rz
# The host tool that packs and reads a pool, built with the OS by build_os.sh.
GOLIATH2="$PROJECTS_DIR/goliath/build/debug/goliath2"
# A pool's id only has to differ from another pool's on the same machine.
WORK_TREE_POOL_ID=776f726b2d747265652d2d2d2d2d2d2d

# work_tree_need_goliath2: a SETUP ERROR unless goliath2 is built.
work_tree_need_goliath2() {
    [ -x "$GOLIATH2" ] || setup_error "goliath2 not built: $GOLIATH2 (indium/tools/build_os.sh builds it)"
}

# work_tree_unpack LAYER ROOT: the /src/rz of LAYER, src_layer.py's src.tar,
# as ROOT$WORK_TREE.
work_tree_unpack() {
    mkdir -p "$2$WORK_TREE" \
        && tar -xf "$1" -C "$2$WORK_TREE" --strip-components=3 ./src/rz
}

# work_tree_disk LAYER DISK SIZE: a raw image DISK of SIZE (256M) whose pool
# holds LAYER's /src/rz at WORK_TREE.
work_tree_disk() {
    local root="$2.root" rc=0
    { work_tree_unpack "$1" "$root" \
        && "$GOLIATH2" pack "$2" --size "$3" --pool-id "$WORK_TREE_POOL_ID" "$root" >/dev/null; } || rc=1
    rm -rf "$root"
    [ "$rc" -eq 0 ] || echo "FAIL: packing the monorepo into the storage disk at $WORK_TREE failed"
    return "$rc"
}

# work_tree_disk_copies LAYER DISK SIZE N: as work_tree_disk, with N
# copies of LAYER's /src/rz at WORK_TREE-1 .. WORK_TREE-N: the load mode's
# one copy a job (tier1/src/build_load.ritz). The pool stores a content
# once however many paths hold it, so each copy's .ritz sources end in a
# comment naming the copy: no two copies share a source blob, and the
# guest reads each copy's sources from the disk, as separate clones would.
work_tree_disk_copies() {
    local root="$2.root" rc=0 k
    for k in $(seq 1 "$4"); do
        mkdir -p "$root$WORK_TREE-$k" \
            && tar -xf "$1" -C "$root$WORK_TREE-$k" --strip-components=3 ./src/rz \
            && find "$root$WORK_TREE-$k" -type f -name '*.ritz' -print0 \
                | xargs -0 -r -n 256 bash -c 'for f; do [ -z "$(tail -c 1 "$f")" ] || echo >> "$f"; printf "# load copy %s\n" "$0" >> "$f"; done' "$k" \
            || { rc=1; break; }
    done
    [ "$rc" -eq 0 ] && { "$GOLIATH2" pack "$2" --size "$3" --pool-id "$WORK_TREE_POOL_ID" "$root" >/dev/null || rc=1; }
    rm -rf "$root"
    [ "$rc" -eq 0 ] || echo "FAIL: packing $4 copies of the monorepo into the storage disk failed"
    return "$rc"
}
