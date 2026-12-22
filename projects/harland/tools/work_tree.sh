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
