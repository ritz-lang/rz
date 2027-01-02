# pattern_disk.sh: the patterned data disk the AHCI and NVMe boots attach as
# block device 1, and the checks on the Goliath 2 pool kfs formats over it.
# Sourced after PROJECTS_DIR and setup_error are set.
#
# Sector N holds "LBA" + N as u32 LE + "!", 64 times: every sector differs,
# and so does every 8-byte slot from its neighbours' slots. 64 MiB leaves a
# pool room for one 16 MiB chunk between its labels.

#
# A caller may set PATTERN_SECTORS: the stub-QEMU tests, whose pool is a few
# 4 KiB blocks, do not need the full disk.
PATTERN_SECTORS="${PATTERN_SECTORS:-131072}"
# The first 64 KiB of a device, which a pool never writes (goliath's LABEL_GAP).
PATTERN_GAP_SECTORS=128
# The host tool that reads a pool, built with the OS by build_os.sh.
GOLIATH2="$PROJECTS_DIR/goliath/build/debug/goliath2"

# pattern_need_goliath2: a SETUP ERROR unless goliath2 is built.
pattern_need_goliath2() {
    [ -x "$GOLIATH2" ] || setup_error "goliath2 not built: $GOLIATH2 (indium/tools/build_os.sh builds it)"
}

# pattern_disk_write IMG FIRST...: write the PATTERN_SECTORS-sector pattern
# disk to IMG and print the FNV-1a (32-bit) of the 200 sectors from each FIRST.
pattern_disk_write() {
    python3 - "$PATTERN_SECTORS" "$@" <<'EOF'
import struct, sys
sectors, path, firsts = int(sys.argv[1]), sys.argv[2], [int(a) for a in sys.argv[3:]]
def sector(n):
    return (b"LBA" + struct.pack("<I", n) + b"!") * 64
# sector(n) for every n, written from its eight bytes as one number, in which
# N is the 32 bits above "LBA".
slot, first, step = struct.Struct("<Q").pack, int.from_bytes(sector(0)[:8], "little"), 1 << 24
with open(path, "wb") as f:
    f.writelines(slot(v) * 64 for v in range(first, first + sectors * step, step))
def fnv(first):
    h = 0x811C9DC5
    for b in b"".join(sector(n) for n in range(first, first + 200)):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h
print(" ".join(str(fnv(n)) for n in firsts))
EOF
}

# pattern_tail_fnv IMG: the FNV-1a (32-bit) of IMG's last 200 sectors as
# they are now.
pattern_tail_fnv() {
    python3 - "$1" <<'EOF'
import sys
with open(sys.argv[1], "rb") as f:
    f.seek(-200 * 512, 2)
    data = f.read()
h = 0x811C9DC5
for b in data:
    h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
print(h)
EOF
}

# pattern_damage_labels IMG: flip one byte of each of the four labels of the
# pool on IMG (goliath's label_byte: two after the gap, two at the end) and
# zero the gap. Status 1, writing nothing, when a label is not a pool's.
pattern_damage_labels() {
    python3 - "$1" "$PATTERN_GAP_SECTORS" <<'EOF'
import sys
LABEL_SIZE = 262144
FLIPPED = 20    # in the feature words: past the magic, under the hash
gap = int(sys.argv[2]) * 512
with open(sys.argv[1], "r+b") as f:
    size = f.seek(0, 2)
    labels = [gap, gap + LABEL_SIZE, size - 2 * LABEL_SIZE, size - LABEL_SIZE]
    for at in labels:
        f.seek(at)
        if f.read(8) != b"GOLIATH2":
            sys.exit(f"no pool label at byte {at}")
    for at in labels:
        f.seek(at + FLIPPED)
        byte = f.read(1)[0]
        f.seek(at + FLIPPED)
        f.write(bytes([byte ^ 1]))
    f.seek(0)
    f.write(bytes(gap))
EOF
}

# pattern_pool_check IMG: print a PASS or FAIL line for each check of the
# pool kfs wrote over the pattern disk IMG; status 1 if any failed.
#   - goliath2 check finds nothing wrong: every state the boot committed
#     verifies;
#   - goliath2 ls lists /var/boots, the guest's boot counter;
#   - the label gap (sectors 0-127) still holds the pattern, and every
#     4 KiB block the boot changed changed whole: the pool writes only whole
#     aligned blocks, so a write that skipped read-modify-write, landed at
#     the wrong LBA or DMA'd past its buffer shows as a stray sector.
pattern_pool_check() {
    local img="$1" out status=0 layout
    if out="$("$GOLIATH2" check "$img" 2>&1)"; then
        echo "PASS: harland-data is a Goliath 2 pool that checks clean"
    else
        echo "$out" | sed 's/^/  /' | head -10
        echo "FAIL: goliath2 check of harland-data failed"
        status=1
    fi
    if out="$("$GOLIATH2" ls "$img" 2>&1)" && echo "$out" | grep -qx '  /var/boots'; then
        echo "PASS: the pool on harland-data holds the /var boot counter"
    else
        echo "$out" | sed 's/^/  /' | head -10
        echo "FAIL: goliath2 ls of harland-data lists no /var/boots"
        status=1
    fi
    layout=$(python3 - "$img" "$PATTERN_GAP_SECTORS" <<'EOF'
import struct, sys
data = open(sys.argv[1], "rb").read()
gap = int(sys.argv[2])
def sector(n):
    return (b"LBA" + struct.pack("<I", n) + b"!") * 64
changed = [data[n * 512:(n + 1) * 512] != sector(n) for n in range(len(data) // 512)]
clobbered = [n for n in range(gap) if changed[n]]
blocks = [changed[b:b + 8] for b in range(gap, len(changed), 8)]
partial = [gap + i * 8 + j for i, blk in enumerate(blocks) if any(blk) and not all(blk)
           for j in range(8) if blk[j]]
whole = sum(1 for blk in blocks if all(blk))
if clobbered:
    print("gap " + " ".join(str(n) for n in clobbered[:16]))
elif partial:
    print("partial " + " ".join(str(n) for n in partial[:16]))
else:
    print("ok %d" % whole)
EOF
    ) || layout="unreadable"
    case "$layout" in
        "ok "*) echo "PASS: the label gap kept the pattern; ${layout#ok } whole 4 KiB blocks changed, no stray sector" ;;
        "gap "*) echo "FAIL: label gap sectors were clobbered: ${layout#gap }"; status=1 ;;
        "partial "*) echo "FAIL: sectors changed outside whole 4 KiB blocks: ${layout#partial }"; status=1 ;;
        *) echo "FAIL: could not read harland-data ($layout)"; status=1 ;;
    esac
    return "$status"
}
