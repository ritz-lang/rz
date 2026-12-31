#!/bin/bash
# goliath's CLI: put/get/ls over a store kept in a host file.
#
# Each command is a separate process, so every check after the first `put`
# also checks that the store file carries the data between runs. The CLI
# must also never report success for work it did not do.
set -u
cd "$(dirname "$0")"
BIN=$PWD/build/debug/goliath
[ -x "$BIN" ] || { echo "FAIL: $BIN not built"; exit 1; }
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
export GOLIATH_STORE=$TMP/store
fails=0
fail() { echo "FAIL: $*"; fails=$((fails+1)); }
# expect NAME WANT_EXIT(0|nonzero) PATTERN(or '') -- CMD...
expect() {
    local name=$1 want=$2 pat=$3; shift 4
    local out rc
    out=$("$@" 2>&1 </dev/null); rc=$?
    if [ "$want" = 0 ] && [ $rc -ne 0 ]; then
        fail "$name: exit $rc, want 0: $out"; return
    fi
    if [ "$want" = nonzero ] && [ $rc -eq 0 ]; then
        fail "$name: exit 0 for work not done: $out"; return
    fi
    if [ -n "$pat" ] && ! grep -qiE -- "$pat" <<<"$out"; then
        fail "$name: output lacks /$pat/: $out"; return
    fi
    echo "ok: $name"
}

expect help        0       'usage'           -- "$BIN" --help
expect no_args     nonzero 'usage'           -- "$BIN"
expect unknown     nonzero 'unknown command' -- "$BIN" no-such-command-2460
expect put_no_arg  nonzero 'usage'           -- "$BIN" put
expect get_no_arg  nonzero 'usage'           -- "$BIN" get
expect ls_no_arg   nonzero 'usage'           -- "$BIN" ls

# Nothing stored yet: get and ls fail cleanly and don't create the store
ZERO=0000000000000000000000000000000000000000000000000000000000000000
expect get_empty   nonzero 'not found'       -- "$BIN" get $ZERO
expect ls_empty    0       ''                -- "$BIN" ls /
[ -e "$GOLIATH_STORE" ] && fail "get/ls created $GOLIATH_STORE"

# put prints the blob id: the SHA-256 of the file
printf 'hello, goliath\n' > "$TMP/hello.txt"
head -c 3000 /dev/urandom > "$TMP/bin.dat"     # binary, NULs and all
printf '' > "$TMP/empty"
for f in hello.txt bin.dat empty; do
    want=$(sha256sum < "$TMP/$f" | cut -d' ' -f1)
    got=$("$BIN" put "$TMP/$f" 2>&1); rc=$?
    if [ $rc -ne 0 ] || [ "$got" != "$want" ]; then
        fail "put $f: exit $rc, printed '$got', want '$want'"; continue
    fi
    echo "ok: put $f"
    # get, in a later process, writes back exactly the bytes put stored
    if "$BIN" get "$got" > "$TMP/out" && cmp -s "$TMP/$f" "$TMP/out"; then
        echo "ok: get $f"
    else
        fail "get $f: bytes differ from what was put"
    fi
done
[ -s "$GOLIATH_STORE" ] || fail "put left no store file at $GOLIATH_STORE"

# put is content-addressed: the same bytes again give the same id and no
# new blob
HELLO=$(sha256sum < "$TMP/hello.txt" | cut -d' ' -f1)
size_before=$(stat -c %s "$GOLIATH_STORE")
expect put_dedup   0       "^$HELLO\$"       -- "$BIN" put "$TMP/hello.txt"
size_after=$(stat -c %s "$GOLIATH_STORE")
[ "$size_after" -le "$size_before" ] || fail "put_dedup grew the store: $size_before -> $size_after"
expect get_upper   0       'hello, goliath'  -- "$BIN" get "${HELLO^^}"

# ls / lists what put linked there: id, size, name
expect ls_root     0       "^$HELLO +15 +hello\.txt\$" -- "$BIN" ls /
expect ls_root_bin 0       ' 3000 +bin\.dat$' -- "$BIN" ls /
expect ls_root_emp 0       ' 0 +empty$'      -- "$BIN" ls /
n=$("$BIN" ls / | wc -l)
[ "$n" = 3 ] && echo "ok: ls_count" || fail "ls / printed $n lines, want 3"
expect ls_file     0       "^$HELLO +15 +hello\.txt\$" -- "$BIN" ls /hello.txt
expect ls_missing  nonzero 'not found'       -- "$BIN" ls /no-such-file
expect ls_relative nonzero 'absolute'           -- "$BIN" ls hello.txt

# Bad input fails and names the problem
expect put_missing nonzero 'no-such-file'    -- "$BIN" put "$TMP/no-such-file"
expect put_dir     nonzero ''                -- "$BIN" put "$TMP"
expect get_bad_id  nonzero 'blob id'         -- "$BIN" get xyz
expect get_short   nonzero 'blob id'         -- "$BIN" get "${HELLO:1}"
expect get_unknown nonzero 'not found'       -- "$BIN" get $ZERO

# A store file that isn't one (or was damaged) is refused, not half-read,
# and put doesn't overwrite it
cp "$GOLIATH_STORE" "$TMP/good"
printf 'not a goliath store, just some text\n' > "$GOLIATH_STORE"
expect get_corrupt nonzero 'corrupt'         -- "$BIN" get "$HELLO"
expect put_corrupt nonzero 'corrupt'         -- "$BIN" put "$TMP/hello.txt"
grep -q 'not a goliath store' "$GOLIATH_STORE" || fail "put_corrupt overwrote the damaged store"
cp "$TMP/good" "$GOLIATH_STORE"
truncate -s -1 "$GOLIATH_STORE"
expect ls_truncated nonzero 'corrupt'        -- "$BIN" ls /

# Concurrent puts to one store all land. Each put is a whole-file
# read-modify-write, so without a lock the last rename drops the others'
# blobs and links while every put still exits 0.
export GOLIATH_STORE=$TMP/race/store
mkdir -p "$TMP/race"
N=12
for k in $(seq $N); do printf 'race file %s\n' "$k" > "$TMP/race/f$k"; done
pids=()
for k in $(seq $N); do "$BIN" put "$TMP/race/f$k" > "$TMP/race/out$k" 2>&1 & pids+=($!); done
for k in $(seq $N); do
    wait "${pids[$((k-1))]}" || fail "race put f$k: exit $?: $(cat "$TMP/race/out$k")"
done
n=$("$BIN" ls / 2>&1 | grep -cE ' f[0-9]+$')
[ "$n" = $N ] && echo "ok: race_ls" || fail "after $N concurrent puts ls / shows $n: $("$BIN" ls / 2>&1)"
for k in $(seq $N); do
    id=$(cat "$TMP/race/out$k")
    "$BIN" get "$id" 2>/dev/null | cmp -s - "$TMP/race/f$k" || { fail "race get f$k ($id)"; break; }
done
leftover=$(ls "$TMP/race" | grep -c '\.tmp')
[ "$leftover" = 0 ] && echo "ok: race_no_tmp" || fail "temp files left: $(ls "$TMP/race")"
# Each save writes its own temp file (<store>.tmp.<pid>), not a shared
# <store>.tmp that two writers could interleave into: a squatter there
# doesn't stop a put
mkdir "$GOLIATH_STORE.tmp"
printf 'after the squatter\n' > "$TMP/race/late"
expect put_tmp_taken 0     '^[0-9a-f]{64}$'  -- "$BIN" put "$TMP/race/late"
expect ls_tmp_taken  0     ' late$'          -- "$BIN" ls /late

# goliath2: format, check and dump a pool image. check exits 0 for a clean
# pool, 1 when it finds a fault, 2 when it cannot run at all.
G2=$PWD/build/debug/goliath2
[ -x "$G2" ] || fail "$G2 not built"
expect g2_help       0       'usage'            -- "$G2" --help
expect g2_no_args    nonzero 'usage'            -- "$G2"
expect g2_unknown    nonzero 'unknown command'  -- "$G2" no-such-command
expect g2_bad_size   nonzero 'size'             -- "$G2" format "$TMP/pool.img" --size 12X
expect g2_bad_part   nonzero 'dump part'        -- "$G2" dump "$TMP/pool.img" --nodes
expect g2_format     0       ''                 -- "$G2" format "$TMP/pool.img" --size 20M
expect g2_check      0       ''                 -- "$G2" check "$TMP/pool.img"
expect g2_dump       0       '^  node 147 level 0' -- "$G2" dump "$TMP/pool.img" --tree
expect g2_no_image   nonzero 'image file'       -- "$G2" check "$TMP/no-such.img"
# ls, cat, export-g1 and import on an empty pool: it lists nothing, has no
# file to cat, exports as an empty Goliath 1 image, and imports that into
# another new pool (which then checks clean).
expect g2_ls_empty   0       '^$'               -- "$G2" ls "$TMP/pool.img"
expect g2_damage_none 0      '^$'               -- "$G2" damage "$TMP/pool.img"
expect g2_damage_args nonzero 'damage takes'    -- "$G2" damage
expect g2_cat_none   nonzero 'no such file' -- "$G2" cat "$TMP/pool.img" /nothing
expect g2_export_g1  0       'exported 0 files' -- "$G2" export-g1 "$TMP/pool.img" "$TMP/g1.img" --size 1M
expect g2_new_pool   0       ''                 -- "$G2" format "$TMP/pool2.img" --size 20M
expect g2_import     0       'imported 0 files' -- "$G2" import "$TMP/g1.img" "$TMP/pool2.img"
expect g2_import_chk 0       ''                 -- "$G2" check "$TMP/pool2.img"
expect g2_import_bad nonzero 'image file'       -- "$G2" import "$TMP/no-such.g1" "$TMP/pool2.img"
expect g2_import_use nonzero 'import takes'     -- "$G2" import "$TMP/g1.img"
# A 20 GiB disk is a pool of 78 large chunks and a table of eight blocks;
# a 512 MiB pool's 30 small chunks grow to 126 once its disk is 2 GiB and
# a read-write mount (import) commits.
expect g2_format_20g 0       ''                 -- "$G2" format "$TMP/big.img" --size 20G
expect g2_check_20g  0       ''                 -- "$G2" check "$TMP/big.img"
expect g2_chunks_20g 0       '^  chunk 77 use'  -- "$G2" dump "$TMP/big.img" --chunks
"$G2" dump "$TMP/big.img" --chunks | grep -q '^  chunk 78 ' && fail "g2_chunks_20g: past 78 chunks"
expect g2_format_512m 0      ''                 -- "$G2" format "$TMP/grow.img" --size 512M
"$G2" dump "$TMP/grow.img" --chunks | grep -q '^  chunk 30 ' && fail "g2_grow: 512M past 30 chunks"
truncate -s 2G "$TMP/grow.img"
expect g2_grow_mount 0       'imported 0 files' -- "$G2" import "$TMP/g1.img" "$TMP/grow.img"
expect g2_grow_chunks 0      '^  chunk 125 use' -- "$G2" dump "$TMP/grow.img" --chunks
expect g2_grow_check 0       ''                 -- "$G2" check "$TMP/grow.img"
rm -f "$TMP/big.img" "$TMP/grow.img"
expect g2_cat_use    nonzero 'cat takes'        -- "$G2" cat "$TMP/pool.img"
expect g2_rollback_rw nonzero 'nothing to roll back' -- "$G2" rollback "$TMP/pool2.img"
expect g2_rollback_use nonzero 'rollback takes'   -- "$G2" rollback
expect g2_export_use nonzero 'export-g1 takes'  -- "$G2" export-g1 "$TMP/pool.img" "$TMP/g1.img"
# One flipped byte in the root node (block 147, the body length): exit 1.
printf '\x01' | dd of="$TMP/pool.img" bs=1 seek=$((147 * 4096 + 8)) conv=notrunc status=none
"$G2" check "$TMP/pool.img" > "$TMP/g2.out" 2>&1; rc=$?
if [ $rc -eq 1 ] && grep -q '^copy 0: node 147: hash mismatch$' "$TMP/g2.out"; then
    echo "ok: g2_check_finds"
else
    fail "g2_check_finds: exit $rc, want 1: $(cat "$TMP/g2.out")"
fi
# A damaged first state has no earlier one to mount: nothing to roll back to.
expect g2_rollback_none nonzero 'damaged'        -- "$G2" rollback "$TMP/pool.img"

# A pool sealed under a machine key: format, check, dump and ls take the
# key; without it check and ls say the pool is sealed, and another key
# does not open it.
head -c 32 /dev/urandom > "$TMP/machine.key"
head -c 32 /dev/urandom > "$TMP/other.key"
head -c 31 /dev/urandom > "$TMP/short.key"
expect g2_key_format 0       ''                 -- "$G2" format "$TMP/sealed.img" --size 20M --key "$TMP/machine.key"
expect g2_key_check  0       ''                 -- "$G2" check "$TMP/sealed.img" --key "$TMP/machine.key"
expect g2_key_dump   0       '^  node [0-9]+ level 0' -- "$G2" dump "$TMP/sealed.img" --tree --key "$TMP/machine.key"
expect g2_key_ls     0       '^$'               -- "$G2" --key "$TMP/machine.key" ls "$TMP/sealed.img"
expect g2_key_needed nonzero 'machine key'      -- "$G2" check "$TMP/sealed.img"
expect g2_key_ls_no  nonzero 'machine key'      -- "$G2" ls "$TMP/sealed.img"
expect g2_key_wrong  nonzero 'does not open'    -- "$G2" ls "$TMP/sealed.img" --key "$TMP/other.key"
expect g2_key_short  nonzero '31 bytes'         -- "$G2" check "$TMP/sealed.img" --key "$TMP/short.key"
expect g2_key_none   nonzero '--key takes'      -- "$G2" check "$TMP/sealed.img" --key
expect g2_key_plain  nonzero 'not sealed'       -- "$G2" check "$TMP/pool2.img" --key "$TMP/machine.key"
expect g2_key_damage 0       '^$'               -- "$G2" damage "$TMP/sealed.img" --key "$TMP/machine.key"
expect g2_key_rollback nonzero 'nothing to roll back' -- "$G2" rollback "$TMP/sealed.img" --key "$TMP/machine.key"
# A pool opened by a passphrase: format prints its recovery code once, both
# open it, and nothing else does. The image holds neither.
KDF="--kdf-memory-kib 64 --kdf-passes 1 --kdf-lanes 1"
printf 'correct horse\n' > "$TMP/pass"
printf 'incorrect horse\n' > "$TMP/badpass"
printf 'two\nlines\n' > "$TMP/twolines"
head -c 129 /dev/zero | tr '\0' a > "$TMP/longpass"
# shellcheck disable=SC2086  # the options are words
"$G2" format "$TMP/locked.img" --size 20M --passphrase-file "$TMP/pass" $KDF > "$TMP/code.out" \
    && echo "ok: g2_pass_format" || fail "g2_pass_format"
sed -n 's/^recovery code: //p' "$TMP/code.out" > "$TMP/code"
grep -Eq '^([0-9A-Z]{8}-){7}[0-9A-Z]{8}$' "$TMP/code" && echo "ok: g2_pass_code" \
    || fail "g2_pass_code: $(cat "$TMP/code.out")"
expect g2_pass_check  0       ''                 -- "$G2" check "$TMP/locked.img" --passphrase-file "$TMP/pass"
expect g2_pass_recovery 0     '^$'               -- "$G2" ls "$TMP/locked.img" --passphrase-file "$TMP/code"
expect g2_pass_wrong  nonzero 'wrong passphrase' -- "$G2" ls "$TMP/locked.img" --passphrase-file "$TMP/badpass"
expect g2_pass_needed nonzero 'machine key'      -- "$G2" ls "$TMP/locked.img"
expect g2_pass_nokey  nonzero 'no keyslot'       -- "$G2" ls "$TMP/sealed.img" --passphrase-file "$TMP/pass"
expect g2_pass_plain  nonzero 'not sealed'       -- "$G2" ls "$TMP/pool2.img" --passphrase-file "$TMP/pass"
expect g2_pass_lines  nonzero 'not one line'     -- "$G2" ls "$TMP/locked.img" --passphrase-file "$TMP/twolines"
expect g2_pass_long   nonzero 'not one line'     -- "$G2" format "$TMP/no.img" --size 20M --passphrase-file "$TMP/longpass"
expect g2_pass_empty  nonzero 'not one line'     -- "$G2" format "$TMP/no.img" --size 20M --passphrase-file /dev/null
printf 'carriage\r\n' > "$TMP/crlfpass"
expect g2_pass_untypable nonzero 'not one line'  -- "$G2" format "$TMP/no.img" --size 20M --passphrase-file "$TMP/crlfpass"
expect g2_pass_both   nonzero 'give one of'      -- "$G2" ls "$TMP/locked.img" --passphrase-file "$TMP/pass" --key "$TMP/machine.key"
expect g2_pass_pack   nonzero 'takes no --passphrase' -- "$G2" pack "$TMP/p.img" --size 40M "$TMP" --passphrase-file "$TMP/pass"
expect g2_pass_import 0       'imported 0 files' -- "$G2" import "$TMP/g1.img" "$TMP/locked.img" --passphrase-file "$TMP/pass"
expect g2_kdf_alone   nonzero 'kdf options'      -- "$G2" format "$TMP/no.img" --size 20M --kdf-passes 1
expect g2_kdf_ls      nonzero 'kdf options'      -- "$G2" ls "$TMP/locked.img" --passphrase-file "$TMP/pass" --kdf-passes 1
expect g2_kdf_zero    nonzero 'kdf cost'         -- "$G2" format "$TMP/no.img" --size 20M --passphrase-file "$TMP/pass" --kdf-passes 0
expect g2_kdf_word    nonzero 'is a number'      -- "$G2" format "$TMP/no.img" --size 20M --passphrase-file "$TMP/pass" --kdf-lanes x
[ ! -e "$TMP/no.img" ] && echo "ok: g2_pass_refused_early" || fail "g2_pass_refused_early: an image was made"
if grep -aFq -e 'correct horse' -f "$TMP/code" "$TMP/locked.img"; then fail "g2_pass_no_leak: a credential is in the image"
else echo "ok: g2_pass_no_leak"; fi
# The TPM choice needs the pool's key, and leaves the passphrase working.
expect g2_tpm_wrong   nonzero 'wrong passphrase' -- "$G2" tpm on "$TMP/locked.img" --passphrase-file "$TMP/badpass"
expect g2_tpm_nokey   nonzero 'needs --pass'     -- "$G2" tpm on "$TMP/locked.img"
expect g2_tpm_word    nonzero 'on or off'        -- "$G2" tpm maybe "$TMP/locked.img" --passphrase-file "$TMP/pass"
expect g2_tpm_on      0       '^$'               -- "$G2" tpm on "$TMP/locked.img" --passphrase-file "$TMP/pass"
expect g2_tpm_label   0       'tpm waiting'      -- "$G2" dump "$TMP/locked.img" --labels --passphrase-file "$TMP/pass"
expect g2_tpm_check   0       ''                 -- "$G2" check "$TMP/locked.img" --passphrase-file "$TMP/pass"
expect g2_tpm_off     0       '^$'               -- "$G2" tpm off "$TMP/locked.img" --passphrase-file "$TMP/pass"
expect g2_tpm_slotless nonzero 'fall back on'    -- "$G2" tpm on "$TMP/sealed.img" --key "$TMP/machine.key"
rm -f "$TMP/locked.img"

# A Mirror(2) pool of two images: clean, then one flipped byte in the second
# image's root node is named on device 1.
expect g2_mirror_format 0    ''                 -- "$G2" format "$TMP/m0.img" "$TMP/m1.img" --size 20M
expect g2_mirror_check  0    ''                 -- "$G2" check "$TMP/m0.img" "$TMP/m1.img"
expect g2_mirror_dump   0    '^  node 147 level 0' -- "$G2" dump "$TMP/m0.img" "$TMP/m1.img" --tree
printf '\x01' | dd of="$TMP/m1.img" bs=1 seek=$((147 * 4096 + 8)) conv=notrunc status=none
"$G2" check "$TMP/m0.img" "$TMP/m1.img" > "$TMP/g2m.out" 2>&1; rc=$?
if [ $rc -eq 1 ] && grep -q '^copy 1: node 147: hash mismatch$' "$TMP/g2m.out"; then
    echo "ok: g2_mirror_check_finds"
else
    fail "g2_mirror_check_finds: exit $rc, want 1: $(cat "$TMP/g2m.out")"
fi
# scrub rewrites the flipped copy from device 0, and the pool checks clean.
expect g2_mirror_scrub  0    'repaired: device 1: 1 copies' -- "$G2" scrub "$TMP/m0.img" "$TMP/m1.img"
expect g2_mirror_healed 0    ''                 -- "$G2" check "$TMP/m0.img" "$TMP/m1.img"
expect g2_scrub_clean   0    '^scrub: [0-9]+ blocks' -- "$G2" scrub "$TMP/m0.img" "$TMP/m1.img"
expect g2_scrub_sealed  0    '^scrub: [0-9]+ blocks' -- "$G2" scrub "$TMP/sealed.img" --key "$TMP/machine.key"
expect g2_scrub_use     nonzero 'scrub takes' -- "$G2" scrub

# salvage: list every state a label slot holds; export one read-only to a
# new directory, with or without the scan, leaving the images as they were.
expect g2_salvage_use   nonzero 'salvage takes'   -- "$G2" salvage
expect g2_salvage_bad   nonzero 'salvage takes'   -- "$G2" salvage fix "$TMP/pool2.img"
expect g2_salvage_luse  nonzero 'salvage list takes' -- "$G2" salvage list
expect g2_salvage_euse  nonzero 'salvage export takes' -- "$G2" salvage export "$TMP/pool2.img" "$TMP/salvaged"
expect g2_salvage_etxg  nonzero 'salvage export takes' -- "$G2" salvage export "$TMP/pool2.img" --txg 0 "$TMP/salvaged"
expect g2_salvage_list  0 '^group [0-9]+ lineage [0-9]+ root [0-9]+ copies( 0:[0-3]){4}$' -- "$G2" salvage list "$TMP/pool2.img"
txg=$("$G2" salvage list "$TMP/pool2.img" | head -1 | cut -d' ' -f2)
sum_before=$(sha256sum "$TMP/pool2.img")
expect g2_salvage_none  nonzero 'no label slot holds' -- "$G2" salvage export "$TMP/pool2.img" --txg 999999 "$TMP/none"
expect g2_salvage_export 0 'exported 0 files' -- "$G2" salvage export "$TMP/pool2.img" --txg "$txg" "$TMP/salvaged"
expect g2_salvage_scan  0 'exported 0 files' -- "$G2" salvage export "$TMP/pool2.img" --txg "$txg" "$TMP/salvaged2" --scan
expect g2_salvage_huse  nonzero 'salvage export takes' -- "$G2" salvage export "$TMP/pool2.img" --txg "$txg" "$TMP/none" --home ann
head -c 32 /dev/zero > "$TMP/home.key"
head -c 31 /dev/zero > "$TMP/short.key"
expect g2_salvage_htwice nonzero 'salvage export takes' -- "$G2" salvage export "$TMP/pool2.img" --txg "$txg" "$TMP/none" --home "ann=$TMP/home.key" --home "ann=$TMP/home.key"
expect g2_salvage_hshort nonzero 'home ann: the key file holds 31 bytes' -- "$G2" salvage export "$TMP/pool2.img" --txg "$txg" "$TMP/none" --home "ann=$TMP/short.key"
expect g2_salvage_hnone nonzero 'home ann: the state has no such home' -- "$G2" salvage export "$TMP/pool2.img" --txg "$txg" "$TMP/none" --home "ann=$TMP/home.key"
[ -e "$TMP/none" ] && fail "g2_salvage_hnone: a refused export made its directory"
expect g2_salvage_taken nonzero 'export directory' -- "$G2" salvage export "$TMP/pool2.img" --txg "$txg" "$TMP/salvaged"
[ "$(sha256sum "$TMP/pool2.img")" = "$sum_before" ] && echo "ok: g2_salvage_read_only" \
    || fail "g2_salvage_read_only: salvage changed the image"

# pack: a staged tree, as a directory and as tars, becomes a new pool that
# checks clean and lists the tree; a later source's entry wins; the same
# sources and pool id make the same bytes.
ID=00112233445566778899aabbccddeeff
mkdir -p "$TMP/stage/bin" "$TMP/stage/usr/share" "$TMP/top/bin"
head -c 200000 /dev/urandom > "$TMP/stage/bin/sh"; chmod 755 "$TMP/stage/bin/sh"
ln "$TMP/stage/bin/sh" "$TMP/stage/bin/ls"
ln -s sh "$TMP/stage/bin/link"
printf 'doc' > "$TMP/stage/usr/share/doc"
printf 'new sh' > "$TMP/top/bin/sh"
tar -C "$TMP/stage" -cf "$TMP/stage.tar" .
tar -C "$TMP/top" -cf "$TMP/top.tar" bin/sh
expect g2_pack_use   nonzero 'pack takes'        -- "$G2" pack "$TMP/p.img" --size 40M "$TMP/stage"
expect g2_pack_id    nonzero 'pack takes'        -- "$G2" pack "$TMP/p.img" --size 40M --pool-id 0011 "$TMP/stage"
expect g2_pack_key   nonzero 'takes no --key'    -- "$G2" pack "$TMP/p.img" --size 40M --pool-id $ID "$TMP/stage" --key "$TMP/machine.key"
expect g2_pack_none  nonzero 'cannot read'       -- "$G2" pack "$TMP/p.img" --size 40M --pool-id $ID "$TMP/no-such-dir"
expect g2_pack_dir   0  'packed 3 files, 3 directories, 1 links' -- "$G2" pack "$TMP/p.img" --size 40M --pool-id $ID "$TMP/stage"
expect g2_pack_check 0       ''                  -- "$G2" check "$TMP/p.img"
expect g2_pack_ls    0       '^  /bin/link$'     -- "$G2" ls "$TMP/p.img"
# locate names both copies of a file's inode node and of each record; bytes
# zeroed at a copy's address (random data, so not zero already) are what
# check then reports.
expect g2_locate_use  nonzero 'locate takes'     -- "$G2" locate "$TMP/p.img"
expect g2_locate_none nonzero 'no such file'     -- "$G2" locate "$TMP/p.img" /bin/nope
expect g2_locate_ino  0 '^inode copy 1 device 0 byte [0-9]+$' -- "$G2" locate "$TMP/p.img" /bin/sh
expect g2_locate_rec  0 '^record 1 copy 0 device 0 byte [0-9]+$' -- "$G2" locate "$TMP/p.img" /bin/sh
byte=$("$G2" locate "$TMP/p.img" /bin/sh | sed -n 's/^record 0 copy 0 .* byte //p')
cp "$TMP/p.img" "$TMP/rot.img"
dd if=/dev/zero of="$TMP/rot.img" bs=1 count=16 seek="$byte" conv=notrunc status=none
expect g2_locate_hits nonzero '^copy 0: record'  -- "$G2" check "$TMP/rot.img"
rm -f "$TMP/rot.img"
expect g2_pack_tar   0       'packed 3 files'    -- "$G2" pack "$TMP/t.img" --size 40M --pool-id $ID "$TMP/stage.tar"
expect g2_pack_tchk  0       ''                  -- "$G2" check "$TMP/t.img"
if "$G2" cat "$TMP/t.img" /bin/ls | cmp -s - "$TMP/stage/bin/sh"; then echo "ok: g2_pack_tar_bytes"
else fail "g2_pack_tar_bytes: /bin/ls is not the staged sh"; fi
expect g2_pack_over  0       ''                  -- "$G2" pack "$TMP/o.img" --size 40M --pool-id $ID "$TMP/stage.tar" "$TMP/top.tar"
[ "$("$G2" cat "$TMP/o.img" /bin/sh)" = "new sh" ] && echo "ok: g2_pack_over_wins" \
    || fail "g2_pack_over_wins: the later tar's /bin/sh did not win"
if "$G2" cat "$TMP/o.img" /bin/ls | cmp -s - "$TMP/stage/bin/sh"; then echo "ok: g2_pack_over_keeps_link"
else fail "g2_pack_over_keeps_link: replacing /bin/sh changed /bin/ls"; fi
expect g2_pack_again 0       ''                  -- "$G2" pack "$TMP/t2.img" --size 40M --pool-id $ID "$TMP/stage.tar"
cmp -s "$TMP/t.img" "$TMP/t2.img" && echo "ok: g2_pack_reproducible" \
    || fail "g2_pack_reproducible: two packs of one tar differ"
head -c 30000000 /dev/zero > "$TMP/top/big"
expect g2_pack_full  nonzero '/big: the pool is full' -- "$G2" pack "$TMP/f.img" --size 20M --pool-id $ID "$TMP/top"
rm -f "$TMP/top/big" "$TMP/f.img"
printf 'not a tar at all' > "$TMP/bad.tar"
expect g2_pack_bad   nonzero 'bad.tar'           -- "$G2" pack "$TMP/b.img" --size 40M --pool-id $ID "$TMP/bad.tar"
rm -f "$TMP"/p.img "$TMP"/t.img "$TMP"/t2.img "$TMP"/o.img "$TMP"/b.img

# Freestanding core: the kernel builds goliath, so only the
# hosted glue (hosted.ritz: the default allocator; host_entropy.ritz:
# getrandom for share keys; file_store.ritz,
# image_device.ritz and g1_disk.ritz: a host file; pool_image.ritz: the pool tools over
# images; pool_keyslots.ritz: Argon2id and recovery codes, which the kernel leaves to
# the unlock client; pool_pack.ritz: a pool from host trees; salvage.ritz: the export to a host directory; main.ritz and
# goliath2_main.ritz: the CLIs) may use the hosted
# ritzlib. The rest takes its
# memory from an Allocator (ritzlib.memory's type, imported alone) and its disk
# from a BlockDevice.
HOSTED_OK="main.ritz hosted.ritz host_entropy.ritz file_store.ritz image_device.ritz g1_disk.ritz pool_image.ritz pool_keyslots.ritz pool_pack.ritz salvage.ritz goliath2_main.ritz"
core=0
declare -A seen=() via=()
# closure_walk MODULE IMPORTER marks MODULE and everything it imports as
# reachable from the core, remembering the importer that pulled each one in so
# a violation can print the path.
closure_walk() {
    local mod=$1 from=$2 rel dir file dep
    # Inside cryptosec a sibling is imported by its bare name (`import blake2`).
    case $from in cryptosec.*) [[ $mod != *.* ]] && mod=cryptosec.$mod ;; esac
    [ -n "${seen[$mod]+x}" ] && return 0
    seen[$mod]=1; via[$mod]=$from
    case $mod in
        goliath.*)   rel=${mod#goliath.};   dir=src ;;
        ritzlib.*)   rel=${mod#ritzlib.};   dir=../ritz/ritzlib ;;
        cryptosec.*) rel=${mod#cryptosec.}; dir=../cryptosec/lib ;;
        # An unknown package could hide a path to ritzlib.sys, so it is a
        # failure: teach this function the package, don't assume it is safe.
        *) fail "core import closure: cannot resolve $mod (imported by ${from:-?})"; return 0 ;;
    esac
    file="$dir/${rel//.//}.ritz"
    if [ ! -f "$file" ]; then
        fail "core import closure: $mod has no file at $file (imported by ${from:-?})"
        return 0
    fi
    while read -r dep; do
        # cryptosec names its siblings bare (`import blake2`)
        case $mod:$dep in cryptosec.*:*.*) ;; cryptosec.*:?*) dep=cryptosec.$dep ;; esac
        [ -n "$dep" ] && closure_walk "$dep" "$mod"
    done < <(sed -nE 's/^[[:space:]]*(pub[[:space:]]+)?import[[:space:]]+([A-Za-z_][A-Za-z0-9_.]*).*/\2/p' "$file")
}
for f in src/*.ritz; do
    case " $HOSTED_OK " in *" $(basename "$f") "*) continue;; esac
    core=$((core+1))
    # The Allocator type is ritzlib.memory's; importing it alone
    # takes no memory from the global heap.
    hits=$(grep -nE '^import ritzlib\.(sys|memory|io|fs|process)\b|\bsys_[a-z]' "$f" \
        | grep -vE '^[0-9]+:import ritzlib\.memory \{ Allocator \}$')
    [ -z "$hits" ] || fail "$f is goliath core but uses the hosted ritzlib: $hits"
    closure_walk "goliath.$(basename "$f" .ritz)" ""
done
[ "$core" -ge 8 ] && echo "ok: freestanding_core ($core modules)" || fail "freestanding check saw only $core core modules"
# The whole closure, not just direct imports: a kernel that links
# goliath links every module the core reaches, e.g. blob_id -> ritzlib.sha256
# -> ritzlib.strview -> ritzlib.memory -> ritzlib.str. The ritzlib core is
# freestanding, so none of those paths may reach ritzlib.sys, or the kernel
# links syscall wrappers it never calls.
if [ -n "${seen[ritzlib.sys]+x}" ]; then
    chain=ritzlib.sys p=${via[ritzlib.sys]:-}
    while [ -n "$p" ]; do
        chain="$p -> $chain"
        p=${via[$p]:-}
    done
    fail "core import closure reaches ritzlib.sys: $chain"
elif [ -z "${seen[ritzlib.strview]+x}" ] || [ -z "${seen[ritzlib.memory]+x}" ]; then
    # A vacuous pass would hide a broken walk (a moved ritzlib, a new import
    # spelling) rather than a clean tree: the core is known to reach both.
    fail "core import closure is broken, not clean: reached only ${#seen[@]} modules, no ritzlib.strview/ritzlib.memory"
else
    echo "ok: freestanding_closure (${#seen[@]} modules, no ritzlib.sys)"
fi
# ritzlib's SHA-256 (BlobIds) is part of that core
grep -qE '^import ritzlib\.sys\b' ../ritz/ritzlib/sha256.ritz && fail "ritzlib/sha256.ritz imports ritzlib.sys"

[ $fails -eq 0 ] || { echo "$fails goliath CLI check(s) failed"; exit 1; }
