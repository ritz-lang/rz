#!/bin/bash
# The acceptance rule of powercut_ring.py, on real images: each state a power
# cut can leave in the uberblock ring is built on purpose with goliath2, and
# each verdict is checked. test_g2_powercut_boot.sh runs this before its lanes,
# so the rule a gate applies is the rule proved here.
#
#   accept   the newest txg in 3, 2 or 1 of 4 labels, the rest still the
#            slot's older txg (or zeroes, before the ring has turned once); a
#            scrub of a copy then checks clean; the disk is not written
#   refuse   a slot whose bytes do not verify, with one or two copies short;
#            a zeroed slot; a second finding beside the copies line; a scrub
#            that leaves the copy damaged; a scrub that fails
#
# Usage: tools/test_powercut_ring.sh [GOLIATH2]   (default: goliath's debug build)
# Exit: 0 = every verdict as expected; 1 = one is not.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECTS_DIR="$(dirname "$(dirname "$SCRIPT_DIR")")"
GOLIATH2="${1:-$PROJECTS_DIR/goliath/build/debug/goliath2}"
RING="$SCRIPT_DIR/powercut_ring.py"
BLOCK=4096
RING_IN_LABEL=4096
SLOTS=32

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
failed=0

die() { echo "FAIL (powercut ring): $*"; exit 1; }

# label_at IMAGE L: the byte offset of label L of device 0.
label_at() { "$GOLIATH2" dump "$1" --labels | sed -n "s/^ *device 0 label $2 at \([0-9]*\):.*/\1/p"; }

# newest IMAGE: the newest txg that verifies.
newest() { "$GOLIATH2" dump "$1" --uberblocks | sed -n 's/.* txg \([0-9]*\) .*/\1/p' | sort -n | tail -1; }

# put_slot FROM TO L S: copy slot S of label L from image FROM into image TO.
put_slot() {
    local at block
    at="$(label_at "$2" "$3")"
    block=$(( (at + RING_IN_LABEL + $4 * BLOCK) / BLOCK ))
    dd if="$1" of="$2" bs=$BLOCK skip=$block seek=$block count=1 conv=notrunc status=none
}

# poke IMAGE BYTE TEXT: write TEXT over IMAGE at BYTE.
poke() { printf '%s' "$3" | dd of="$1" bs=1 seek="$2" conv=notrunc status=none; }

# expect accept|refuse NAME IMAGE [GOLIATH2] [WHY]: the judge's verdict on IMAGE
# is the first word, its output names WHY, and IMAGE is not written.
expect() {
    local want="$1" case="$2" image="$3" g2="${4:-$GOLIATH2}" why="${5:-}" out rc got before
    before="$(sha256sum < "$image")"
    out="$(python3 "$RING" judge "$g2" "$image" 2>&1)"
    rc=$?
    got=refuse
    [ "$rc" -eq 0 ] && got=accept
    if [ "$got" != "$want" ]; then
        echo "$out" | sed "s/^/  ($case) /"
        echo "FAIL (powercut ring, $case): the judge would $got, want $want"
        failed=1
    elif [ -n "$why" ] && ! grep -qF "$why" <<<"$out"; then
        echo "$out" | sed "s/^/  ($case) /"
        echo "FAIL (powercut ring, $case): the verdict does not say: $why"
        failed=1
    elif ! grep -q "newest txg .*, slot" <<<"$out"; then
        echo "$out" | sed "s/^/  ($case) /"
        echo "FAIL (powercut ring, $case): no per-label txgs printed"
        failed=1
    elif [ "$(sha256sum < "$image")" != "$before" ]; then
        echo "FAIL (powercut ring, $case): the judge wrote the disk"
        failed=1
    else
        echo "PASS (powercut ring, $case): $want"
    fi
}

[ -x "$GOLIATH2" ] || die "goliath2 not built: $GOLIATH2"
"$GOLIATH2" format "$WORK/a.raw" --size 36M >/dev/null || die "goliath2 format failed"
# A cut in a young pool's commit: label 3's slot has never been written.
cp "$WORK/a.raw" "$WORK/young.raw"
"$GOLIATH2" scrub "$WORK/young.raw" >/dev/null || die "goliath2 scrub of a fresh pool failed"
dd if=/dev/zero of="$WORK/young.raw" bs=$BLOCK count=1 conv=notrunc status=none \
    seek=$(( ($(label_at "$WORK/young.raw" 3) + RING_IN_LABEL + $(newest "$WORK/young.raw") % SLOTS * BLOCK) / BLOCK ))
expect accept "3 of 4 copies before the ring wraps" "$WORK/young.raw" "$GOLIATH2" "uberblock copies short"

# Past one turn of the ring, so every slot has held a txg before.
for _ in $(seq 1 $((SLOTS + 2))); do
    "$GOLIATH2" scrub "$WORK/a.raw" >/dev/null || die "goliath2 scrub of a fresh pool failed"
done
cp "$WORK/a.raw" "$WORK/before.raw"
"$GOLIATH2" scrub "$WORK/a.raw" >/dev/null || die "goliath2 scrub failed"
n="$(newest "$WORK/a.raw")"
slot=$((n % SLOTS))
[ "$(newest "$WORK/before.raw")" -eq $((n - 1)) ] || die "a scrub does not commit one txg"

# The cut after three copies: label 3 still has slot's txg from a turn ago.
cp "$WORK/a.raw" "$WORK/torn.raw"
put_slot "$WORK/before.raw" "$WORK/torn.raw" 3 "$slot"
expect accept "3 of 4 copies" "$WORK/torn.raw" "$GOLIATH2" "uberblock copies short"
"$GOLIATH2" check "$WORK/torn.raw" | grep -qx "uberblock: 3 of 4 copies verify" ||
    die "the torn image is not the gate's finding"

# The cut after two copies, and after one.
cp "$WORK/torn.raw" "$WORK/two.raw"
put_slot "$WORK/before.raw" "$WORK/two.raw" 2 "$slot"
expect accept "2 of 4 copies" "$WORK/two.raw" "$GOLIATH2" "uberblock copies short"
cp "$WORK/two.raw" "$WORK/one.raw"
put_slot "$WORK/before.raw" "$WORK/one.raw" 1 "$slot"
expect accept "1 of 4 copies" "$WORK/one.raw" "$GOLIATH2" "uberblock copies short"

# Two copies short, and one of the short slots garbage.
cp "$WORK/two.raw" "$WORK/two-garbage.raw"
poke "$WORK/two-garbage.raw" $(( $(label_at "$WORK/a.raw" 2) + RING_IN_LABEL + slot * BLOCK + 100 )) "garbage"
expect refuse "2 of 4 copies, one short slot garbage" "$WORK/two-garbage.raw" "$GOLIATH2" "holds bytes that do not verify"

# Label 3's slot holds bytes that are no uberblock.
cp "$WORK/a.raw" "$WORK/garbage.raw"
poke "$WORK/garbage.raw" $(( $(label_at "$WORK/a.raw" 3) + RING_IN_LABEL + slot * BLOCK + 100 )) "garbage"
expect refuse "a slot that does not verify" "$WORK/garbage.raw" "$GOLIATH2" "holds bytes that do not verify"
if python3 "$RING" judge "$GOLIATH2" "$WORK/garbage.raw" | grep -q "wrapped past it"; then
    echo "FAIL (powercut ring, a slot that does not verify): the verdict calls the slot empty"
    failed=1
fi

# The torn copy and a label header that does not verify.
cp "$WORK/torn.raw" "$WORK/header.raw"
poke "$WORK/header.raw" $(( $(label_at "$WORK/a.raw" 0) + 40 )) "X"
expect refuse "a second finding" "$WORK/header.raw" "$GOLIATH2" "more than torn copies"

# Label 3's slot zeroed: once the ring has wrapped, no cut leaves that.
cp "$WORK/a.raw" "$WORK/zeroed.raw"
dd if=/dev/zero of="$WORK/zeroed.raw" bs=$BLOCK count=1 conv=notrunc status=none \
    seek=$(( ($(label_at "$WORK/a.raw" 3) + RING_IN_LABEL + slot * BLOCK) / BLOCK ))
expect refuse "an empty slot the ring wrapped past" "$WORK/zeroed.raw" "$GOLIATH2" "the ring wrapped past it"

# goliath2 whose scrub leaves the disk as it was, and one whose scrub fails.
cat > "$WORK/idle-scrub" <<EOF
#!/bin/bash
[ "\$1" = scrub ] && exit 0
exec "$GOLIATH2" "\$@"
EOF
sed 's/exit 0/exit 1/' "$WORK/idle-scrub" > "$WORK/failing-scrub"
chmod +x "$WORK/idle-scrub" "$WORK/failing-scrub"
expect refuse "not clean after the scrub" "$WORK/torn.raw" "$WORK/idle-scrub" "check after the scrub is not clean"
expect refuse "a scrub that fails" "$WORK/torn.raw" "$WORK/failing-scrub" "the scrub of a copy fails"

[ "$failed" -eq 0 ] || exit 1
echo "PASS: powercut_ring.py accepts a commit cut between its uberblock copies and refuses every other state"
