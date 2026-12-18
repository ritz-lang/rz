#!/usr/bin/env python3
"""Package signing keys: the root -> release -> index chain of trust.

harland's packages are signed in two tiers (docs/SUPERVISOR.md §10, "The
chain's format"): an offline Ed25519 *root* key signs *release*
certificates, a release key signs a package index, and the verifier walks
index -> release cert -> a root record it already trusts (`/etc/keys/root/`
and the install media). This tool makes and checks every piece:

    gen-root        a root key and its self-signed root record
    issue-release   a release key and its certificate from the root
    rotate-release  the next release key: the old cert's sequence + 1
    sign-index      a package index, wrapped with its release cert
    verify          walk a signed index's chain to a trusted root
    show            decode any of the three records
    dev-root        the LOCAL, INSECURE development chain, into keys/dev/

Signing goes through a signer named by URI so the root can move off this
machine without changing the format: `file:<path>` is a local secret key
file; a KMS signer (the root's production custody) is a new scheme here.

Ed25519 is RFC 8032, written out below so the tool needs nothing outside
the standard library. It is not constant time: fine for test and dev keys,
which is all a `file:` signer may hold.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import struct
import sys
import time
from dataclasses import dataclass
from pathlib import Path

# --- Ed25519 (RFC 8032 §5.1) ----------------------------------------------------

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, P - 2, P) % P
_SQRT_M1 = pow(2, (P - 1) // 4, P)


def _add(p1, p2):
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = (y1 - x1) * (y2 - x2) % P
    b = (y1 + x1) * (y2 + x2) % P
    c = 2 * t1 * t2 * _D % P
    d = 2 * z1 * z2 % P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def _mul(s: int, point):
    acc = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            acc = _add(acc, point)
        point = _add(point, point)
        s >>= 1
    return acc


def _encode_point(point) -> bytes:
    x, y, z, _ = point
    zinv = pow(z, P - 2, P)
    x, y = x * zinv % P, y * zinv % P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _decode_point(data: bytes):
    """The point `data` encodes, or None if it is not exactly one."""
    if len(data) != 32:
        return None
    raw = int.from_bytes(data, "little")
    y, sign = raw & ((1 << 255) - 1), raw >> 255
    if y >= P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, P - 2, P) % P
    if x2 == 0:
        if sign:
            return None
        return (0, y, 1, 0)
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P != 0:
        x = x * _SQRT_M1 % P
    if (x * x - x2) % P != 0:
        return None
    if (x & 1) != sign:
        x = P - x
    return (x, y, 1, x * y % P)


_GY = 4 * pow(5, P - 2, P) % P
_B = _decode_point(_GY.to_bytes(32, "little"))
_IDENTITY = _encode_point((0, 1, 1, 0))


def _point_ok(data: bytes):
    """The point if it is canonical and not of small order, else None.

    The rule cryptosec's verifier applies to A and R (libsodium's, not
    ZIP-215's), so a chain this tool accepts the Ritz verifier accepts too.
    `_decode_point` already refuses the non-canonical encodings (y >= p,
    and x = 0 with its sign bit set).
    """
    point = _decode_point(data)
    if point is None:
        return None
    if _encode_point(_mul(8, point)) == _IDENTITY:
        return None
    return point


def _hash_scalar(*parts: bytes) -> int:
    return int.from_bytes(hashlib.sha512(b"".join(parts)).digest(), "little") % L


def _expand(seed: bytes) -> tuple[int, bytes]:
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def ed25519_public(seed: bytes) -> bytes:
    a, _ = _expand(seed)
    return _encode_point(_mul(a, _B))


def ed25519_sign(seed: bytes, msg: bytes) -> bytes:
    a, prefix = _expand(seed)
    pub = _encode_point(_mul(a, _B))
    r = _hash_scalar(prefix, msg)
    r_enc = _encode_point(_mul(r, _B))
    s = (r + _hash_scalar(r_enc, pub, msg) * a) % L
    return r_enc + s.to_bytes(32, "little")


def ed25519_verify(pub: bytes, msg: bytes, sig: bytes) -> bool:
    if len(sig) != 64:
        return False
    a_point = _point_ok(pub)
    r_point = _point_ok(sig[:32])
    if a_point is None or r_point is None:
        return False
    s = int.from_bytes(sig[32:], "little")
    if s >= L:
        return False
    k = _hash_scalar(sig[:32], pub, msg)
    lhs = _encode_point(_mul(s, _B))
    return lhs == _encode_point(_add(r_point, _mul(k, a_point)))


# --- the records ------------------------------------------------------------------
#
# Fixed layouts, little endian, each beginning with its own magic so no
# signature over one kind can be replayed as another. A signature covers
# every byte of its record before it.

VERSION = 1
FLAG_DEV = 0x0001  # an insecure development key: refused unless allowed
KNOWN_FLAGS = FLAG_DEV

ROOT_MAGIC = b"RZPKROOT"
CERT_MAGIC = b"RZPKRCRT"
INDEX_MAGIC = b"RZPKSIDX"

_HEAD = struct.Struct("<8sHHI")              # magic, version, flags, u32
_ROOT_BODY = struct.Struct("<8sHHIQ32s")      # + created, root key
_CERT_BODY = struct.Struct("<8sHHIQQQ32s32s")  # + sequence, not_before, not_after, root, release
ROOT_LEN = _ROOT_BODY.size + 64              # 120
CERT_LEN = _CERT_BODY.size + 64              # 168
INDEX_HEAD_LEN = _HEAD.size + CERT_LEN        # 184: header, then the cert
MAX_INDEX_LEN = 1 << 20

DEV_DIR_REL = "keys/dev"  # under projects/harland; gitignored


class ChainError(Exception):
    """A refusal. `reason` is a stable slug tests and callers match on."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason


@dataclass(frozen=True)
class RootRecord:
    flags: int
    created: int
    key: bytes


@dataclass(frozen=True)
class ReleaseCert:
    flags: int
    sequence: int
    not_before: int
    not_after: int
    root_key: bytes
    release_key: bytes


@dataclass(frozen=True)
class Verified:
    index: bytes
    cert: ReleaseCert
    root: RootRecord

    @property
    def dev(self) -> bool:
        return bool(self.cert.flags & FLAG_DEV)


def _check_head(data: bytes, magic: bytes, length: int | None, what: str) -> tuple[int, int]:
    if len(data) < _HEAD.size:
        raise ChainError("truncated", f"{what}: {len(data)} bytes")
    got_magic, version, flags, word = _HEAD.unpack_from(data)
    if got_magic != magic:
        raise ChainError("bad-magic", f"{what}: {got_magic!r}, not {magic!r}")
    if version != VERSION:
        raise ChainError("bad-version", f"{what}: version {version}")
    if flags & ~KNOWN_FLAGS:
        raise ChainError("bad-flags", f"{what}: unknown flags {flags:#06x}")
    if length is not None:
        if len(data) < length:
            raise ChainError("truncated", f"{what}: {len(data)} of {length} bytes")
        if len(data) > length:
            raise ChainError("trailing-bytes", f"{what}: {len(data)} for {length}")
    return flags, word


def decode_root(data: bytes) -> RootRecord:
    """The root record in `data`, its self-signature checked."""
    flags, reserved = _check_head(data, ROOT_MAGIC, ROOT_LEN, "root record")
    if reserved != 0:
        raise ChainError("bad-flags", "root record: reserved word set")
    _, _, _, _, created, key = _ROOT_BODY.unpack_from(data)
    if not ed25519_verify(key, data[:_ROOT_BODY.size], data[_ROOT_BODY.size:]):
        raise ChainError("root-signature", "root record's self-signature")
    return RootRecord(flags, created, key)


def decode_cert(data: bytes) -> ReleaseCert:
    """The fields of a release cert. Its signature is checked by verify."""
    flags, reserved = _check_head(data, CERT_MAGIC, CERT_LEN, "release cert")
    if reserved != 0:
        raise ChainError("bad-flags", "release cert: reserved word set")
    _, _, _, _, seq, nbf, naf, root, release = _CERT_BODY.unpack_from(data)
    return ReleaseCert(flags, seq, nbf, naf, root, release)


# --- signers ------------------------------------------------------------------------

class LocalFileSigner:
    """A secret key in a local file: dev and test keys only."""

    def __init__(self, path: Path):
        self._seed = _read_key_file(path)
        self._pub = ed25519_public(self._seed)

    def public_key(self) -> bytes:
        return self._pub

    def sign(self, msg: bytes) -> bytes:
        return ed25519_sign(self._seed, msg)


SIGNER_SCHEMES = {"file": lambda rest: LocalFileSigner(Path(rest))}


def open_signer(uri: str):
    """The signer `uri` names: `<scheme>:<where>`, a scheme in SIGNER_SCHEMES."""
    scheme, sep, rest = uri.partition(":")
    if not sep or scheme not in SIGNER_SCHEMES:
        raise ChainError("signer-unsupported",
                         f"{uri!r}: known schemes are {sorted(SIGNER_SCHEMES)}")
    return SIGNER_SCHEMES[scheme](rest)


KEY_FILE_TAG = "ritz-pkgkey-ed25519-seed-v1"


def generate_key_file(path: Path) -> bytes:
    """A fresh secret key at `path` (mode 0600, never replacing a file); its public key."""
    seed = secrets.token_bytes(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"{KEY_FILE_TAG}\n{seed.hex()}\n")
    return ed25519_public(seed)


def _read_key_file(path: Path) -> bytes:
    lines = path.read_text().split()
    if len(lines) != 2 or lines[0] != KEY_FILE_TAG or len(lines[1]) != 64:
        raise ChainError("bad-key-file", f"{path}: not a {KEY_FILE_TAG} file")
    try:
        return bytes.fromhex(lines[1])
    except ValueError:
        raise ChainError("bad-key-file", f"{path}: seed is not hex") from None


def _require_signer(signer, key: bytes, role: str):
    if signer.public_key() != key:
        raise ChainError("signer-mismatch",
                         f"the signer holds {key_id(signer.public_key())}, "
                         f"not the {role} key {key_id(key)}")


def key_id(key: bytes) -> str:
    """A short, printable name for a public key."""
    return hashlib.sha256(key).hexdigest()[:16]


# --- making a chain -----------------------------------------------------------

def make_root(signer, dev: bool, created: int) -> bytes:
    """The self-signed root record for the key `signer` holds."""
    body = _ROOT_BODY.pack(ROOT_MAGIC, VERSION, FLAG_DEV if dev else 0, 0,
                           created, signer.public_key())
    return body + signer.sign(body)


def encode_cert(cert: ReleaseCert, root_signer) -> bytes:
    _require_signer(root_signer, cert.root_key, "root")
    body = _CERT_BODY.pack(CERT_MAGIC, VERSION, cert.flags, 0, cert.sequence,
                           cert.not_before, cert.not_after, cert.root_key,
                           cert.release_key)
    return body + root_signer.sign(body)


def issue_release(root: bytes, root_signer, release_key: bytes, sequence: int,
                  not_before: int, not_after: int) -> bytes:
    """A release cert for `release_key`, signed by the root `root` records.

    The cert inherits the root's dev flag: a dev root issues only dev certs.
    """
    record = decode_root(root)
    if not_after <= not_before:
        raise ChainError("cert-expired", "the validity window is empty")
    return encode_cert(ReleaseCert(record.flags & FLAG_DEV, sequence, not_before,
                                   not_after, record.key, release_key), root_signer)


def sign_index(cert: bytes, release_signer, index: bytes, now: int) -> bytes:
    """`index` wrapped with `cert` and signed by the cert's release key."""
    fields = decode_cert(cert)
    _require_signer(release_signer, fields.release_key, "release")
    _check_window(fields, now)
    if len(index) > MAX_INDEX_LEN:
        raise ChainError("index-too-large", f"{len(index)} bytes")
    body = _HEAD.pack(INDEX_MAGIC, VERSION, 0, len(index)) + cert + index
    return body + release_signer.sign(body)


# --- checking a chain ------------------------------------------------------------

def _check_window(cert: ReleaseCert, now: int):
    if now < cert.not_before:
        raise ChainError("cert-not-yet-valid", f"valid from {cert.not_before}, now {now}")
    if now >= cert.not_after:
        raise ChainError("cert-expired", f"valid until {cert.not_after}, now {now}")


def verify_signed_index(signed: bytes, roots: list[bytes], now: int,
                        min_cert_sequence: int = 0, allow_dev: bool = False) -> Verified:
    """The index inside `signed`, once its whole chain checks out.

    In order, before any byte of the index is looked at: the envelope's
    shape; the cert's shape; its root among `roots`; the root's signature
    on the cert; the dev flags; the validity window at `now`; the cert's
    sequence against `min_cert_sequence` (the highest the caller has
    installed, so a rotated-out release key stops working); and last the
    release key's signature over the envelope.
    """
    _, index_len = _check_head(signed, INDEX_MAGIC, None, "signed index")
    if index_len > MAX_INDEX_LEN:
        raise ChainError("index-too-large", f"{index_len} bytes")
    _check_head(signed, INDEX_MAGIC, INDEX_HEAD_LEN + index_len + 64, "signed index")
    cert_bytes = signed[_HEAD.size:INDEX_HEAD_LEN]
    cert = decode_cert(cert_bytes)

    trusted = {}
    for data in roots:
        record = decode_root(data)
        trusted[record.key] = record
    root = trusted.get(cert.root_key)
    if root is None:
        raise ChainError("untrusted-root", f"cert names root {key_id(cert.root_key)}")
    if not ed25519_verify(root.key, cert_bytes[:_CERT_BODY.size], cert_bytes[_CERT_BODY.size:]):
        raise ChainError("cert-signature", f"release cert {cert.sequence}")
    if (cert.flags & FLAG_DEV) != (root.flags & FLAG_DEV):
        raise ChainError("dev-mismatch", "a cert's dev flag must match its root's")
    if cert.flags & FLAG_DEV and not allow_dev:
        raise ChainError("dev-chain", "signed by the insecure development root")
    _check_window(cert, now)
    if cert.sequence < min_cert_sequence:
        raise ChainError("cert-sequence",
                         f"release cert {cert.sequence} is below {min_cert_sequence}")
    body_end = INDEX_HEAD_LEN + index_len
    if not ed25519_verify(cert.release_key, signed[:body_end], signed[body_end:]):
        raise ChainError("index-signature", f"release key {key_id(cert.release_key)}")
    return Verified(signed[INDEX_HEAD_LEN:body_end], cert, root)


# --- the command line --------------------------------------------------------------

def _write_new(path: Path, data: bytes):
    with open(path, "xb") as f:
        f.write(data)


def _flags_text(flags: int) -> str:
    return "DEV (insecure)" if flags & FLAG_DEV else "production"


def _issue(args, sequence: int) -> int:
    root = args.root.read_bytes()
    signer = open_signer(args.root_signer)
    release_key = generate_key_file(args.key)
    now = int(time.time())
    try:
        cert = issue_release(root, signer, release_key, sequence, now, now + args.days * 86400)
        _write_new(args.out, cert)
    except BaseException:
        args.key.unlink()  # a key with no cert is litter, and a secret
        raise
    print(f"release key {key_id(release_key)} sequence {sequence} -> {args.out}")
    return 0


def cmd_gen_root(args) -> int:
    generate_key_file(args.key)
    signer = open_signer(f"file:{args.key}")
    _write_new(args.out, make_root(signer, args.dev, int(time.time())))
    print(f"root key {key_id(signer.public_key())} "
          f"({_flags_text(FLAG_DEV if args.dev else 0)}) -> {args.out}")
    return 0


def cmd_issue_release(args) -> int:
    return _issue(args, args.sequence)


def cmd_rotate_release(args) -> int:
    old = decode_cert(args.from_cert.read_bytes())
    if old.root_key != decode_root(args.root.read_bytes()).key:
        raise ChainError("untrusted-root", f"{args.from_cert} is from another root")
    return _issue(args, old.sequence + 1)


def cmd_sign_index(args) -> int:
    signed = sign_index(args.cert.read_bytes(), open_signer(args.signer),
                        args.index.read_bytes(), int(time.time()))
    _write_new(args.out, signed)
    print(f"signed {args.index} -> {args.out}")
    return 0


def cmd_verify(args) -> int:
    now = args.now if args.now is not None else int(time.time())
    got = verify_signed_index(args.signed.read_bytes(), [p.read_bytes() for p in args.root],
                              now, args.min_cert_sequence, args.allow_dev)
    print(f"OK: root {key_id(got.root.key)} -> release {key_id(got.cert.release_key)} "
          f"sequence {got.cert.sequence} ({_flags_text(got.cert.flags)}), "
          f"index {len(got.index)} bytes")
    if args.extract:
        _write_new(args.extract, got.index)
    return 0


def cmd_show(args) -> int:
    data = args.file.read_bytes()
    magic = data[:8]
    if magic == ROOT_MAGIC:
        r = decode_root(data)
        print(f"root record: key {key_id(r.key)} {_flags_text(r.flags)} created {r.created}")
    elif magic == CERT_MAGIC:
        c = decode_cert(data)
        print(f"release cert: key {key_id(c.release_key)} sequence {c.sequence} "
              f"{_flags_text(c.flags)} valid {c.not_before}..{c.not_after} "
              f"root {key_id(c.root_key)}")
    elif magic == INDEX_MAGIC:
        c = decode_cert(data[_HEAD.size:INDEX_HEAD_LEN])
        print(f"signed index: {_HEAD.unpack_from(data)[3]} bytes, release key "
              f"{key_id(c.release_key)} sequence {c.sequence} root {key_id(c.root_key)}")
    else:
        raise ChainError("bad-magic", f"{args.file}: {magic!r}")
    return 0


def make_dev_root(out: Path) -> str:
    """The development chain in `out`, which holds none yet: root.key,
    root.pub, release.key and release.cert. Returns what was made, for the
    log."""
    out.mkdir(parents=True, exist_ok=True)
    generate_key_file(out / "root.key")
    root_signer = open_signer(f"file:{out / 'root.key'}")
    now = int(time.time())
    root = make_root(root_signer, dev=True, created=now)
    _write_new(out / "root.pub", root)
    release_key = generate_key_file(out / "release.key")
    cert = issue_release(root, root_signer, release_key, 1, now, now + 365 * 86400)
    _write_new(out / "release.cert", cert)
    return (f"INSECURE development root {key_id(root_signer.public_key())} and release "
            f"key {key_id(release_key)} in {out}")


def cmd_dev_root(args) -> int:
    out: Path = args.dir
    if (out / "root.key").exists():
        print(f"error: {out} already holds a dev root; remove it to make another",
              file=sys.stderr)
        return 1
    made = make_dev_root(out)
    print(f"{made}. Nothing is released on them; verify with --allow-dev.")
    return 0


def _parser() -> argparse.ArgumentParser:
    harland = Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("gen-root", help="a root key and its self-signed record")
    p.add_argument("--key", type=Path, required=True, help="secret key file to create")
    p.add_argument("--out", type=Path, required=True, help="root record to write")
    p.add_argument("--dev", action="store_true", help="mark it an insecure dev root")
    p.set_defaults(fn=cmd_gen_root)

    for name, fn, help_ in (("issue-release", cmd_issue_release, "a release key and cert"),
                            ("rotate-release", cmd_rotate_release, "the next release key")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--root", type=Path, required=True, help="the root record")
        p.add_argument("--root-signer", required=True, help="e.g. file:keys/dev/root.key")
        p.add_argument("--key", type=Path, required=True, help="release key file to create")
        p.add_argument("--out", type=Path, required=True, help="release cert to write")
        p.add_argument("--days", type=int, default=365, help="validity from now")
        if name == "issue-release":
            p.add_argument("--sequence", type=int, required=True)
        else:
            p.add_argument("--from", dest="from_cert", type=Path, required=True,
                           help="the release cert being replaced")
        p.set_defaults(fn=fn)

    p = sub.add_parser("sign-index", help="sign a package index")
    p.add_argument("--cert", type=Path, required=True)
    p.add_argument("--signer", required=True, help="the release key, e.g. file:release.key")
    p.add_argument("--index", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(fn=cmd_sign_index)

    p = sub.add_parser("verify", help="check a signed index's chain")
    p.add_argument("--root", type=Path, action="append", required=True,
                   help="a trusted root record (repeatable)")
    p.add_argument("--signed", type=Path, required=True)
    p.add_argument("--min-cert-sequence", type=int, default=0)
    p.add_argument("--allow-dev", action="store_true")
    p.add_argument("--now", type=int, help="unix time to check validity at")
    p.add_argument("--extract", type=Path, help="write the verified index here")
    p.set_defaults(fn=cmd_verify)

    p = sub.add_parser("show", help="decode a root record, cert or signed index")
    p.add_argument("file", type=Path)
    p.set_defaults(fn=cmd_show)

    p = sub.add_parser("dev-root", help="the local, insecure development chain")
    p.add_argument("--dir", type=Path, default=harland / DEV_DIR_REL)
    p.set_defaults(fn=cmd_dev_root)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.fn(args)
    except ChainError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    except FileExistsError as err:
        print(f"error: {err.filename} exists; refusing to replace it", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
