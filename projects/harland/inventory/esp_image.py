#!/usr/bin/env python3
"""Build and read a UEFI-bootable GPT/ESP USB-stick image.

The image is what `dd` or Etcher writes to a stick: a protective MBR, a GPT
with one EFI System Partition (1 MiB aligned), and that partition formatted
FAT32. By default it holds \\EFI\\BOOT\\BOOTX64.EFI (the removable-media
default path, so any UEFI machine boots it from its boot menu with no NVRAM
entry) and the inventory stick's README.TXT (AGAST #3406). `--file DEST=SRC`
puts more files on the ESP (the laptop boot stick's kernel and initramfs,
AGAST #5294), `--dir` a whole directory tree, and `extract` copies everything
back out on any host.

Pure Python on purpose: no mtools, dosfstools (/usr/sbin, off a room's
PATH), losetup or root. The writer takes long names: each is stored with a
long-file-name (LFN) entry over a generated, collision-free upper-case 8.3
alias, so callers keep mixed case and names longer than 8.3. The reader
follows LFN entries and the NT lower-case flags, since the firmware's FAT
driver writes both.

Without --size-mib, `build` sizes the image to its files: the smallest whole
MiB, and at least MIN_SIZE_MIB, that leaves FREE_MIB free on the ESP for what
the firmware writes there (the harland loader's \\harland-boot.log).

Usage:
    esp_image.py build OUT.img --efi HWINV.EFI [--size-mib N] [--label NAME]
    esp_image.py build OUT.img --file DEST=SRC ... [--no-readme]
    esp_image.py build OUT.img --dir TREE [--no-readme]
    esp_image.py extract IMG DESTDIR
    esp_image.py read IMG PATH          (print one file's bytes)
    esp_image.py put IMG DEST SRC       (add or replace one file)
"""

import argparse
import hashlib
import struct
import sys
import uuid
import zlib
from pathlib import Path

SECTOR = 512
PART_START = 2048                    # LBA: 1 MiB alignment
GPT_ENTRIES = 128
GPT_ENTRY_SIZE = 128
GPT_ENTRY_SECTORS = GPT_ENTRIES * GPT_ENTRY_SIZE // SECTOR   # 32
ESP_TYPE = uuid.UUID("C12A7328-F81F-11D2-BA4B-00A0C93EC93B")
# Fixed GUIDs and timestamps: the same inputs build the same image bytes.
DISK_GUID = uuid.UUID("52495a54-4857-494e-5600-000000003406")
PART_GUID = uuid.UUID("52495a54-4857-494e-5601-000000003406")
VOLUME_ID = 0x34060001
VOLUME_LABEL = b"HWINV      "
DOS_DATE = ((2026 - 1980) << 9) | (1 << 5) | 1     # 2026-01-01
DOS_TIME = 0
EOC = 0x0FFFFFFF
MIN_SIZE_MIB = 64                    # the smallest image `build` makes by itself
FREE_MIB = 8                         # room left for files the firmware writes

README = (b"Ritz hardware inventory stick (AGAST #3406)\r\n"
          b"\r\n"
          b"Boot this stick from the firmware boot menu (UEFI, Secure Boot off).\r\n"
          b"It writes ACPI, SMBIOS, the memory map, PCI config space, GOP/EDID\r\n"
          b"and firmware facts to \\INVENTORY\\<timestamp>\\ on this partition,\r\n"
          b"then powers off. Read the files on any machine.\r\n")


# --- writer -------------------------------------------------------------------

def _sectors_per_cluster(part_sectors):
    """Microsoft's FAT32 table: 512 B clusters to 260 MiB, then 4/8/16/32 KiB."""
    mib = part_sectors * SECTOR // (1024 * 1024)
    if mib < 260:
        return 1
    if mib < 8 * 1024:
        return 8
    if mib < 16 * 1024:
        return 16
    if mib < 32 * 1024:
        return 32
    return 64


_SHORT_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-~")
_BAD_NAME_CHARS = frozenset('"*/:<>?\\|') | {chr(c) for c in range(32)}


def _valid_name(name):
    """One path component: a FAT long name, without separators or controls."""
    if not name or name in (".", ".."):
        raise ValueError(f"bad file name: {name!r}")
    if name != name.strip() or name.endswith("."):
        raise ValueError(f"leading or trailing space, or trailing dot: {name!r}")
    if len(name) > 255:
        raise ValueError(f"name longer than FAT's 255 characters: {name!r}")
    if any(c in _BAD_NAME_CHARS for c in name):
        raise ValueError(f"character not allowed in a FAT name: {name!r}")


def _short_alias(name, used):
    """An unused upper-case 8.3 alias (11 bytes) for the long name `name`."""
    base, _, ext = name.rpartition(".") if "." in name else (name, "", "")

    def clean(s):
        return "".join(c if c in _SHORT_CHARS else "_" for c in s.upper())

    base, ext = clean(base) or "FILE", clean(ext)
    plain = (base[:8].ljust(8) + ext[:3].ljust(3)).encode("ascii")
    if len(base) <= 8 and len(ext) <= 3 and plain not in used:
        return plain
    for n in range(1, 1000):
        tag = f"~{n}"
        alias = (base[:8 - len(tag)] + tag).ljust(8) + ext[:3].ljust(3)
        alias = alias.encode("ascii")
        if alias not in used:
            return alias
    raise ValueError(f"too many colliding 8.3 aliases for {name!r}")


def _decode_short(name11):
    """The name an 8.3 entry spells when read without its LFN entries."""
    base = name11[:8].decode("latin-1").rstrip(" ")
    ext = name11[8:].decode("latin-1").rstrip(" ")
    return base + ("." + ext if ext else "")


def _lfn_count(name):
    """How many 32-byte LFN entries `name` needs (13 UTF-16 units each)."""
    units = len(name.encode("utf-16-le")) // 2
    return -(-units // 13)


def _lfn_checksum(name11):
    s = 0
    for b in name11:
        s = (((s & 1) << 7) | (s >> 1)) + b
        s &= 0xFF
    return s


def _lfn_entries(name, name11):
    """`name`'s LFN entries, highest sequence number first (on-disk order)."""
    data = name.encode("utf-16-le")
    chars = [data[i:i + 2] for i in range(0, len(data), 2)]
    chunks = [chars[i:i + 13] for i in range(0, len(chars), 13)]
    checksum = _lfn_checksum(name11)
    out = []
    for seq in range(len(chunks), 0, -1):
        part = chunks[seq - 1]
        slots = list(part)
        if seq == len(chunks) and len(part) < 13:
            slots.append(b"\x00\x00")          # the name's terminator
        slots += [b"\xff\xff"] * (13 - len(slots))
        raw = b"".join(slots)                  # 13 units, 26 bytes
        e = bytearray(32)
        e[0] = seq | (0x40 if seq == len(chunks) else 0)
        e[1:11] = raw[0:10]
        e[11] = 0x0F                           # ATTR_LONG_NAME
        e[13] = checksum
        e[14:26] = raw[10:22]
        e[28:32] = raw[22:26]
        out.append(bytes(e))
    return out


class EspIds:
    """The disk's GPT GUID, the ESP's partition GUID and the FAT volume id."""

    def __init__(self, disk_guid=DISK_GUID, part_guid=PART_GUID, volume_id=VOLUME_ID):
        self.disk_guid = disk_guid
        self.part_guid = part_guid
        self.volume_id = volume_id

    @classmethod
    def derived(cls, seed):
        """Ids that follow `seed` (a release's version): the same seed gives
        the same ids, another seed other ids, and nothing is random."""
        digest = hashlib.sha256(f"esp-ids:{seed}".encode()).digest()
        return cls(uuid.UUID(bytes=digest[0:16], version=4),
                   uuid.UUID(bytes=digest[16:32], version=4),
                   int.from_bytes(digest[0:4], "little"))


DEFAULT_IDS = EspIds()


def _dirent(name11, attr, cluster, size):
    return struct.pack("<11sBBBHHHHHHHI", name11, attr, 0, 0, DOS_TIME, DOS_DATE, DOS_DATE,
                       cluster >> 16, DOS_TIME, DOS_DATE, cluster & 0xFFFF, size)


class _Fat32:
    def __init__(self, part_sectors):
        self.spc = _sectors_per_cluster(part_sectors)
        self.rsvd = 32
        self.total = part_sectors
        fatsz = 1
        while True:
            clusters = (self.total - self.rsvd - 2 * fatsz) // self.spc
            need = -(-((clusters + 2) * 4) // SECTOR)
            if need <= fatsz:
                break
            fatsz = need
        self.fatsz = fatsz
        self.clusters = clusters
        if clusters < 65525:
            raise ValueError("partition too small for FAT32: make the image at least 34 MiB")
        self.csize = self.spc * SECTOR
        self.fat = [0x0FFFFFF8, 0x0FFFFFFF] + [0] * clusters
        self.data = []                # (first cluster, payload) per extent
        self.next = 2

    def alloc(self, nbytes):
        n = max(1, -(-nbytes // self.csize))
        first = self.next
        if first + n - 2 > self.clusters:
            raise ValueError("image full")
        for c in range(first, first + n):
            self.fat[c] = c + 1
        self.fat[first + n - 1] = EOC
        self.next += n
        return first, n

    def put(self, first, payload):
        """Place payload at cluster `first`, on the clusters alloc() chained
        after it: alloc hands out consecutive clusters."""
        self.data.append((first, payload))

    def write(self, f, base, label=VOLUME_LABEL, volume_id=VOLUME_ID):
        """Write the file system into f at byte offset `base`, over sectors
        that read as zero: the payloads go straight from the caller's bytes,
        so building an image holds no image-sized buffer."""
        data_start = self.rsvd + 2 * self.fatsz

        def put_at(sector, data):
            f.seek(base + sector * SECTOR)
            f.write(data)

        bpb = bytearray(SECTOR)
        bpb[0:3] = b"\xEB\x58\x90"
        bpb[3:11] = b"RITZINV "
        struct.pack_into("<HBHBHHBHHHII", bpb, 11, SECTOR, self.spc, self.rsvd, 2, 0, 0,
                         0xF8, 0, 63, 255, PART_START, self.total)
        struct.pack_into("<IHHIHH", bpb, 36, self.fatsz, 0, 0, 2, 1, 6)
        struct.pack_into("<BBBI11s8s", bpb, 64, 0x80, 0, 0x29, volume_id, label, b"FAT32   ")
        bpb[510:512] = b"\x55\xAA"
        free = self.clusters - (self.next - 2)
        fsinfo = bytearray(SECTOR)
        struct.pack_into("<I", fsinfo, 0, 0x41615252)
        struct.pack_into("<III", fsinfo, 484, 0x61417272, free, self.next)
        struct.pack_into("<I", fsinfo, 508, 0xAA550000)
        third = bytes(510) + b"\x55\xAA"
        for at in (0, 6):             # boot sector + FSInfo, and their backups
            put_at(at, bytes(bpb) + bytes(fsinfo) + third)
        fat = struct.pack(f"<{len(self.fat)}I", *self.fat)
        for i in range(2):
            put_at(self.rsvd + i * self.fatsz, fat)
        for c, payload in self.data:
            put_at(data_start + (c - 2) * self.spc, payload)


def _tree(files):
    """{"A/B/C.EFI": data} -> nested dicts (dict = directory, bytes = file)."""
    root = {}
    for path, data in files.items():
        parts = path.strip("/").split("/")
        for p in parts:
            _valid_name(p)
        node = root
        for p in parts[:-1]:
            node = node.setdefault(p, {})
            if not isinstance(node, dict):
                raise ValueError(f"{path}: a file is in the way")
        if parts[-1] in node:
            raise ValueError(f"{path}: duplicate name")
        node[parts[-1]] = bytes(data)
    return root


def _dir_bytes(node, root):
    """Room for node's own entry plus the most LFN ones any child needs.

    Every child is budgeted as 1 + its LFN entries even when an 8.3 name
    needs none, so a collision-bumped alias can never overrun the cluster.
    """
    count = 1 if root else 2              # the volume label, or "." and ".."
    for name in node:
        count += 1 + _lfn_count(name)
    return count * 32


def _write_dir(fs, node, cluster, parent, label):
    """Lay out node's children and write node's directory at `cluster`."""
    entries = []
    if parent is None:
        entries.append(struct.pack("<11sB20s", label, 0x08, bytes(20)))
    else:
        entries.append(_dirent(b".          ", 0x10, cluster, 0))
        entries.append(_dirent(b"..         ", 0x10, 0 if parent == 2 else parent, 0))
    used = set()
    for name in sorted(node):
        child = node[name]
        name11 = _short_alias(name, used)
        used.add(name11)
        if _decode_short(name11) != name:
            entries.extend(_lfn_entries(name, name11))
        if isinstance(child, dict):
            first, _ = fs.alloc(_dir_bytes(child, root=False))
            entries.append(_dirent(name11, 0x10, first, 0))
            _write_dir(fs, child, first, cluster, label)
        else:
            first = fs.alloc(len(child))[0] if child else 0
            if child:
                fs.put(first, child)
            entries.append(_dirent(name11, 0x20, first, len(child)))
    fs.put(cluster, b"".join(entries))


def _layout(part_sectors, files, label):
    """A FAT32 of part_sectors with `files` allocated and written, unrendered."""
    fs = _Fat32(part_sectors)
    tree = _tree(files)
    fs.alloc(_dir_bytes(tree, root=True))  # the root directory: cluster 2
    _write_dir(fs, tree, 2, None, label)
    return fs


def _part_sectors(size_mib):
    """The ESP's first-to-last sector count in a size_mib image (MiB aligned)."""
    total = size_mib * 1024 * 1024 // SECTOR
    last_usable = total - 1 - 1 - GPT_ENTRY_SECTORS
    part_end = (last_usable + 1) // PART_START * PART_START - 1
    return part_end - PART_START + 1


def free_bytes(size_mib, files):
    """Bytes left free on the ESP of a size_mib image holding `files`, or -1
    if they do not fit."""
    try:
        fs = _layout(_part_sectors(size_mib), files, VOLUME_LABEL)
    except ValueError as e:
        if str(e) != "image full":
            raise
        return -1
    return (fs.clusters - (fs.next - 2)) * fs.csize


def fit_size_mib(files):
    """The smallest image size, at least MIN_SIZE_MIB, whose ESP holds `files`
    with FREE_MIB to spare."""
    mib = 1024 * 1024
    payload = sum(len(data) for data in files.values())
    # Nothing smaller can fit: the 1 MiB before the ESP, the files and the room.
    size = max(MIN_SIZE_MIB, 1 + FREE_MIB + -(-payload // mib))
    while free_bytes(size, files) < FREE_MIB * mib:
        size += 1
    return size


def _gpt_header(my_lba, alt_lba, entries_lba, last_usable, entries_crc, disk_guid):
    hdr = bytearray(92)
    struct.pack_into("<8sIII", hdr, 0, b"EFI PART", 0x00010000, 92, 0)
    struct.pack_into("<QQQQ", hdr, 24, my_lba, alt_lba, 34, last_usable)
    hdr[56:72] = disk_guid.bytes_le
    struct.pack_into("<QIII", hdr, 72, entries_lba, GPT_ENTRIES, GPT_ENTRY_SIZE, entries_crc)
    struct.pack_into("<I", hdr, 16, zlib.crc32(bytes(hdr)))
    return bytes(hdr).ljust(SECTOR, b"\0")


def build_image(out, files, size_mib=64, label=VOLUME_LABEL, ids=DEFAULT_IDS):
    """Write a GPT + FAT32 ESP image of size_mib MiB holding `files`
    ({"EFI/BOOT/BOOTX64.EFI": bytes, ...}; long names get LFN entries).
    `label` is the FAT volume label, 11 bytes (padded); `ids` are the
    disk's GUIDs and volume id (EspIds)."""
    total = size_mib * 1024 * 1024 // SECTOR
    last_lba = total - 1
    last_usable = last_lba - 1 - GPT_ENTRY_SECTORS
    part_sectors = _part_sectors(size_mib)
    part_end = PART_START + part_sectors - 1
    fs = _layout(part_sectors, files, label)

    entry = bytearray(GPT_ENTRY_SIZE)
    entry[0:16] = ESP_TYPE.bytes_le
    entry[16:32] = ids.part_guid.bytes_le
    struct.pack_into("<QQQ", entry, 32, PART_START, part_end, 0)
    entry[56:56 + 2 * len("EFI System")] = "EFI System".encode("utf-16-le")
    table = bytes(entry).ljust(GPT_ENTRIES * GPT_ENTRY_SIZE, b"\0")
    crc = zlib.crc32(table)

    mbr = bytearray(SECTOR)
    struct.pack_into("<B3sB3sII", mbr, 446, 0, b"\x00\x02\x00", 0xEE, b"\xFF\xFF\xFF",
                     1, min(total - 1, 0xFFFFFFFF))
    mbr[510:512] = b"\x55\xAA"

    back_entries = last_lba - GPT_ENTRY_SECTORS
    # A zero-filled file of the image's size (sparse where the file system
    # allows), then each structure written at its offset.
    with open(out, "wb") as f:
        f.truncate(total * SECTOR)
        f.write(bytes(mbr))
        f.write(_gpt_header(1, last_lba, 2, last_usable, crc, ids.disk_guid))
        f.write(table)
        f.seek(back_entries * SECTOR)
        f.write(table)
        f.seek(last_lba * SECTOR)
        f.write(_gpt_header(last_lba, 1, back_entries, last_usable, crc, ids.disk_guid))
        fs.write(f, PART_START * SECTOR, label, ids.volume_id)


# --- reader -------------------------------------------------------------------

def _esp_extent(data):
    if data[SECTOR:SECTOR + 8] != b"EFI PART":
        raise ValueError("no GPT header at LBA 1")
    entries_lba, count, size = struct.unpack_from("<QII", data, SECTOR + 72)
    for i in range(count):
        e = data[entries_lba * SECTOR + i * size:entries_lba * SECTOR + (i + 1) * size]
        if e[0:16] == ESP_TYPE.bytes_le:
            first, last = struct.unpack_from("<QQ", e, 32)
            return first, last
    raise ValueError("no EFI System Partition in the GPT")


def partition_bytes(img):
    """The ESP's bytes (the FAT32 file system) from a GPT image."""
    data = Path(img).read_bytes()
    first, last = _esp_extent(data)
    return data[first * SECTOR:(last + 1) * SECTOR]


class _FatReader:
    def __init__(self, part):
        self.p = part
        bps, self.spc, rsvd, nfats = struct.unpack_from("<HBHB", part, 11)
        if bps != SECTOR or part[82:87] != b"FAT32":
            raise ValueError("ESP is not FAT32 with 512-byte sectors")
        fatsz = struct.unpack_from("<I", part, 36)[0]
        self.root = struct.unpack_from("<I", part, 44)[0]
        self.fat_at = rsvd * SECTOR
        self.data_at = (rsvd + nfats * fatsz) * SECTOR
        self.csize = self.spc * SECTOR

    def chain(self, c):
        seen = set()
        while 2 <= c < 0x0FFFFFF8 and c not in seen:
            seen.add(c)
            yield c
            c = struct.unpack_from("<I", self.p, self.fat_at + 4 * c)[0] & 0x0FFFFFFF

    def read(self, c, size=None):
        buf = b"".join(self.p[self.data_at + (x - 2) * self.csize:
                              self.data_at + (x - 1) * self.csize] for x in self.chain(c))
        return buf if size is None else buf[:size]

    def entries(self, c):
        raw = self.read(c)
        lfn = {}
        for off in range(0, len(raw), 32):
            e = raw[off:off + 32]
            if e[0] == 0:
                break
            if e[0] == 0xE5:
                lfn = {}
                continue
            attr = e[11]
            if attr == 0x0F:
                seq = e[0] & 0x1F
                chars = e[1:11] + e[14:26] + e[28:32]
                lfn[seq] = chars.decode("utf-16-le")
                continue
            if attr & 0x08:
                lfn = {}
                continue
            if lfn:
                name = "".join(lfn[k] for k in sorted(lfn)).split("\0")[0]
            else:
                base = e[0:8].decode("latin-1").rstrip()
                ext = e[8:11].decode("latin-1").rstrip()
                if e[12] & 0x08:
                    base = base.lower()
                if e[12] & 0x10:
                    ext = ext.lower()
                name = base + ("." + ext if ext else "")
            lfn = {}
            if name in (".", ".."):
                continue
            first = (struct.unpack_from("<H", e, 20)[0] << 16) | struct.unpack_from("<H", e, 26)[0]
            yield name, bool(attr & 0x10), first, struct.unpack_from("<I", e, 28)[0]

    def walk(self, c=None, prefix=""):
        for name, is_dir, first, size in self.entries(self.root if c is None else c):
            path = prefix + name
            if is_dir:
                yield from self.walk(first, path + "/")
            else:
                yield path, (self.read(first, size) if first else b"")


def read_files(img):
    """Every file on the image's ESP: {"DIR/NAME": bytes}."""
    return dict(_FatReader(partition_bytes(img)).walk())


def read_ids(img):
    """The EspIds an image was built with."""
    data = Path(img).read_bytes()
    part = partition_bytes(img)
    return EspIds(uuid.UUID(bytes_le=data[SECTOR + 56:SECTOR + 72]),
                  uuid.UUID(bytes_le=data[2 * SECTOR + 16:2 * SECTOR + 32]),
                  struct.unpack_from("<I", part, 67)[0])


def put_file(img, dest, src):
    """Add or replace one file on img's ESP, rebuilding the same image.

    The other files, the FAT volume label, the ids and the image size are kept, so the
    caller (the laptop boot test, adding a fault marker) updates the stick it
    just built rather than describing a new one.
    """
    dest = dest.strip("/")
    files = read_files(img)
    data = Path(src).read_bytes()
    files[dest] = data
    part = partition_bytes(img)
    label = part[71:82]                       # the boot sector's volume label
    total = Path(img).stat().st_size
    if total % (1024 * 1024):
        raise ValueError(f"{img}: size is not a whole number of MiB")
    build_image(img, files, size_mib=total // (1024 * 1024), label=label, ids=read_ids(img))
    return data


# --- CLI ----------------------------------------------------------------------

def _label_bytes(name):
    """An 11-byte FAT volume label: upper case, space padded, truncated."""
    text = name.upper()
    if any(c in _BAD_NAME_CHARS or c == "." for c in text):
        raise ValueError(f"bad volume label: {name!r}")
    return text[:11].ljust(11).encode("ascii")


def _parse_file_spec(spec):
    """`DEST=SRC` -> (DEST, SRC bytes)."""
    dest, sep, src = spec.partition("=")
    if not sep or not dest or not src:
        raise ValueError(f"expected DEST=SRC, got {spec!r}")
    return dest, Path(src).read_bytes()


def _read_tree(root):
    """{path below root: bytes} for every file under the directory `root`,
    links followed. Raises OSError if root or a link's target is missing."""
    root = Path(root)
    if not root.is_dir():
        raise NotADirectoryError(f"{root} is not a directory")
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in sorted(root.rglob("*")) if not p.is_dir()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build a raw .img for dd/Etcher")
    b.add_argument("out")
    b.add_argument("--efi", help="the UEFI app, installed as \\EFI\\BOOT\\BOOTX64.EFI")
    b.add_argument("--file", action="append", default=[], metavar="DEST=SRC",
                   help="add one host file at ESP path DEST (repeatable)")
    b.add_argument("--dir", metavar="TREE",
                   help="add every file under the host directory TREE, links followed")
    b.add_argument("--no-readme", action="store_true",
                   help="omit the inventory stick's README.TXT")
    b.add_argument("--label", default="HWINV", help="FAT volume label (default HWINV)")
    b.add_argument("--size-mib", type=int,
                   help=f"image size (default: fit the files, at least {MIN_SIZE_MIB})")
    x = sub.add_parser("extract", help="copy every file off an image's ESP")
    x.add_argument("img")
    x.add_argument("dest")
    r = sub.add_parser("read", help="print one file from an image's ESP")
    r.add_argument("img")
    r.add_argument("path")
    put = sub.add_parser("put", help="add or replace one file on an image's ESP")
    put.add_argument("img")
    put.add_argument("dest")
    put.add_argument("src")
    args = ap.parse_args(argv)
    if args.cmd == "build":
        files = {}
        if args.dir:
            try:
                files = _read_tree(args.dir)
            except OSError as e:
                ap.error(f"--dir {args.dir}: {e}")
        if args.efi:
            files["EFI/BOOT/BOOTX64.EFI"] = Path(args.efi).read_bytes()
        for spec in args.file:
            dest, data = _parse_file_spec(spec)
            if dest in files:
                ap.error(f"duplicate ESP path: {dest}")
            files[dest] = data
        if not files:
            ap.error("nothing to add: give --efi, --file and/or --dir")
        if not args.no_readme:
            files["README.TXT"] = README
        size_mib = args.size_mib or fit_size_mib(files)
        try:
            build_image(args.out, files, size_mib=size_mib, label=_label_bytes(args.label))
        except ValueError as e:
            if str(e) != "image full":
                raise
            ap.error(f"the files do not fit in {size_mib} MiB: give --size-mib "
                     f"{fit_size_mib(files)} or more, or omit it to fit them")
        payload = sum(1 for name in files if name != "README.TXT")
        print(f"{args.out}: {size_mib} MiB, GPT + FAT32 ESP with {payload} file(s)")
        return 0
    if args.cmd == "read":
        key = args.path.strip("/")
        files = read_files(args.img)
        if key not in files:
            print(f"{args.img}: no {args.path} on the ESP", file=sys.stderr)
            return 1
        out = getattr(sys.stdout, "buffer", None)
        if out is None:
            sys.stdout.write(files[key].decode("latin-1"))
        else:
            out.write(files[key])
            out.flush()
        return 0
    if args.cmd == "put":
        try:
            put_file(args.img, args.dest, args.src)
        except ValueError as e:
            ap.error(str(e))
        print(f"{args.img}: put {args.dest.strip('/')}")
        return 0
    dest = Path(args.dest)
    n = 0
    for path, data in read_files(args.img).items():
        out = dest / path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        n += 1
    print(f"{args.img}: extracted {n} file(s) to {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
