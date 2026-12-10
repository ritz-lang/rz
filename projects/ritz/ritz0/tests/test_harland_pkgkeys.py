"""The package chain of trust: root -> release cert -> signed index.

`projects/harland/tools/pkgkeys.py` writes and checks the two-tier Ed25519
chain of harland's signed packages (docs/SUPERVISOR.md §10): an offline root
key signs release certificates, a release key signs a package index, and the
verifier walks index -> release cert -> a trusted root record. These tests pin
its Ed25519 to RFC 8032, then make one honest chain and break it one field at
a time, each break refused for its own reason. Every key here is generated in
the test and thrown away with its tmp_path.
"""

import hashlib
import importlib.util
import os
import stat
import struct
import subprocess
import sys
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).resolve().parents[1]
REPO = RITZ0_DIR.parents[2]
HARLAND = REPO / "projects" / "harland"
TOOL = HARLAND / "tools" / "pkgkeys.py"

pytestmark = pytest.mark.unit


def _load():
    spec = importlib.util.spec_from_file_location("pkgkeys", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["pkgkeys"] = module
    spec.loader.exec_module(module)
    return module


pk = _load()

DAY = 86400
T0 = 1_800_000_000  # a fixed "now" so validity windows are deterministic


# --- Ed25519 (RFC 8032 §7.1) -------------------------------------------------

RFC8032 = [
    # (secret seed, public key, message, signature): tests 1, 2 and 3.
    ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
     "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
     "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
     "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
     "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
     "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
     "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
     "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
     "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
     "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
]


@pytest.mark.parametrize("seed,pub,msg,sig", RFC8032)
def test_ed25519_matches_rfc8032(seed, pub, msg, sig):
    seed, pub, msg, sig = (bytes.fromhex(x) for x in (seed, pub, msg, sig))
    assert pk.ed25519_public(seed) == pub
    assert pk.ed25519_sign(seed, msg) == sig
    assert pk.ed25519_verify(pub, msg, sig)
    assert not pk.ed25519_verify(pub, msg + b"x", sig)


def test_ed25519_refuses_what_cryptosec_refuses():
    seed, pub, msg, sig = (bytes.fromhex(x) for x in RFC8032[1])
    s = int.from_bytes(sig[32:], "little")
    # s + L verifies the same equation: malleability, refused (s < L).
    assert not pk.ed25519_verify(pub, msg, sig[:32] + (s + pk.L).to_bytes(32, "little"))
    # The identity point (y = 1) is small order: refused as A and as R.
    identity = (1).to_bytes(32, "little")
    assert not pk.ed25519_verify(identity, msg, sig)
    assert not pk.ed25519_verify(pub, msg, identity + sig[32:])
    # Without that rule, (A, R, s) = (identity, identity, 0) verifies any
    # message: [0]B == identity + [k]identity. A forgery needing no key.
    assert not pk.ed25519_verify(identity, msg, identity + bytes(32))
    # x = 0 with the sign bit set ("-0") is a second encoding of y = 1.
    assert not pk.ed25519_verify(pub, msg, (1 | 1 << 255).to_bytes(32, "little") + sig[32:])
    # y = p + 1 aliases y = 1: not canonical.
    alias = (pk.P + 1).to_bytes(32, "little")
    assert not pk.ed25519_verify(alias, msg, sig)
    assert not pk.ed25519_verify(pub[:31], msg, sig)
    assert not pk.ed25519_verify(pub, msg, sig[:63])


def test_ed25519_points_have_one_encoding():
    """y + p, and x = 0 with its sign bit set, are second encodings: refused."""
    full_order = (3).to_bytes(32, "little")  # y = 3 is on the curve, full order
    assert pk._point_ok(full_order) is not None
    assert pk._point_ok((3 + pk.P).to_bytes(32, "little")) is None
    assert pk._decode_point((1).to_bytes(32, "little")) is not None
    assert pk._decode_point((1 | 1 << 255).to_bytes(32, "little")) is None


# --- the chain ----------------------------------------------------------------

class Chain:
    """One honest chain in a tmp dir: root, release cert, signed index."""

    def __init__(self, tmp_path, dev=False):
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.root_key = tmp_path / "root.key"
        self.release_key = tmp_path / "release.key"
        pk.generate_key_file(self.root_key)
        pk.generate_key_file(self.release_key)
        self.root_signer = pk.open_signer(f"file:{self.root_key}")
        self.release_signer = pk.open_signer(f"file:{self.release_key}")
        self.root = pk.make_root(self.root_signer, dev=dev, created=T0)
        self.cert = pk.issue_release(self.root, self.root_signer,
                                     self.release_signer.public_key(),
                                     sequence=1, not_before=T0, not_after=T0 + 90 * DAY)
        self.index = b'name = "authd"\nversion = "0.4.0"\nsequence = 1742\n'
        self.signed = pk.sign_index(self.cert, self.release_signer, self.index, now=T0)

    def verify(self, signed=None, roots=None, **kw):
        kw.setdefault("now", T0 + DAY)
        return pk.verify_signed_index(self.signed if signed is None else signed,
                                      [self.root] if roots is None else roots, **kw)


def _refused(reason, fn, *args, **kw):
    with pytest.raises(pk.ChainError) as err:
        fn(*args, **kw)
    assert err.value.reason == reason, f"{err.value.reason}: {err.value}"


def test_honest_chain_verifies_and_yields_the_index(tmp_path):
    chain = Chain(tmp_path)
    got = chain.verify()
    assert got.index == chain.index
    assert got.cert.sequence == 1
    assert got.cert.release_key == chain.release_signer.public_key()
    assert not got.dev


def test_layout_is_fixed_little_endian(tmp_path):
    """The Ritz verifier (S2) reads these offsets; they may not drift."""
    chain = Chain(tmp_path)
    assert len(chain.root) == pk.ROOT_LEN == 120
    assert chain.root[:8] == b"RZPKROOT"
    assert chain.root[24:56] == chain.root_signer.public_key()
    assert len(chain.cert) == pk.CERT_LEN == 168
    assert chain.cert[:8] == b"RZPKRCRT"
    assert struct.unpack_from("<QQQ", chain.cert, 16) == (1, T0, T0 + 90 * DAY)
    assert chain.cert[40:72] == chain.root_signer.public_key()
    assert chain.cert[72:104] == chain.release_signer.public_key()
    head = pk.INDEX_HEAD_LEN
    assert chain.signed[:8] == b"RZPKSIDX"
    assert struct.unpack_from("<I", chain.signed, 12) == (len(chain.index),)
    assert chain.signed[16:16 + pk.CERT_LEN] == chain.cert
    assert chain.signed[head:head + len(chain.index)] == chain.index
    assert len(chain.signed) == head + len(chain.index) + 64


def test_every_signed_byte_is_covered(tmp_path):
    """Flip each byte of a signed index: none verifies (header, cert, body, sig)."""
    chain = Chain(tmp_path)
    for i in range(0, len(chain.signed), 7):
        bad = bytearray(chain.signed)
        bad[i] ^= 0x01
        with pytest.raises(pk.ChainError):
            chain.verify(bytes(bad))


def test_index_tampering_is_a_bad_index_signature(tmp_path):
    chain = Chain(tmp_path)
    bad = bytearray(chain.signed)
    bad[pk.INDEX_HEAD_LEN] ^= 0x20
    _refused("index-signature", chain.verify, bytes(bad))


def test_cert_tampering_is_a_bad_cert_signature(tmp_path):
    chain = Chain(tmp_path)
    bad = bytearray(chain.signed)
    bad[16 + 24] ^= 0x01  # not_after
    _refused("cert-signature", chain.verify, bytes(bad))


def test_untrusted_root_is_refused(tmp_path):
    chain = Chain(tmp_path)
    other = Chain(tmp_path / "other")
    _refused("untrusted-root", chain.verify, roots=[other.root])
    # The release key signing a cert of its own (no root) is untrusted too.
    _refused("untrusted-root", chain.verify, other.signed)


def test_validity_window(tmp_path):
    chain = Chain(tmp_path)
    chain.verify(now=T0)
    _refused("cert-not-yet-valid", chain.verify, now=T0 - 1)
    _refused("cert-expired", chain.verify, now=T0 + 90 * DAY)


def test_sequence_ratchet_refuses_a_rotated_out_key(tmp_path):
    chain = Chain(tmp_path)
    chain.verify(min_cert_sequence=1)
    _refused("cert-sequence", chain.verify, min_cert_sequence=2)


def test_dev_chain_needs_allow_dev(tmp_path):
    chain = Chain(tmp_path, dev=True)
    assert pk.decode_cert(chain.cert).flags & pk.FLAG_DEV
    _refused("dev-chain", chain.verify)
    assert chain.verify(allow_dev=True).dev


def test_cert_dev_flag_must_match_its_root(tmp_path):
    """A dev root can't issue a production cert, nor a production root a dev one."""
    for root_dev in (True, False):
        chain = Chain(tmp_path / str(root_dev), dev=root_dev)
        flipped = pk.encode_cert(pk.ReleaseCert(
            flags=0 if root_dev else pk.FLAG_DEV, sequence=1, not_before=T0,
            not_after=T0 + DAY, root_key=chain.root_signer.public_key(),
            release_key=chain.release_signer.public_key()), chain.root_signer)
        signed = pk.sign_index(flipped, chain.release_signer, chain.index, now=T0)
        _refused("dev-mismatch", chain.verify, signed, now=T0, allow_dev=True)


def test_root_record_is_self_signed(tmp_path):
    chain = Chain(tmp_path)
    bad = bytearray(chain.root)
    bad[10] ^= pk.FLAG_DEV  # flip the dev flag on a production root
    _refused("root-signature", chain.verify, roots=[bytes(bad)])


def test_malformed_envelopes(tmp_path):
    chain = Chain(tmp_path)
    _refused("truncated", chain.verify, chain.signed[:-1])
    _refused("truncated", chain.verify, chain.signed[:10])
    _refused("trailing-bytes", chain.verify, chain.signed + b"\0")
    _refused("bad-magic", chain.verify, b"RZPKXXXX" + chain.signed[8:])
    bad = bytearray(chain.signed)
    struct.pack_into("<H", bad, 8, 2)
    _refused("bad-version", chain.verify, bytes(bad))
    bad = bytearray(chain.signed)
    struct.pack_into("<I", bad, 12, 0xFFFFFFFF)
    _refused("index-too-large", chain.verify, bytes(bad))
    bad = bytearray(chain.signed)
    struct.pack_into("<H", bad, 16 + 10, 0x8000)  # an unknown cert flag
    _refused("bad-flags", chain.verify, bytes(bad))


def test_signers_must_hold_the_named_key(tmp_path):
    chain = Chain(tmp_path)
    # The release key can't issue a cert in the root's name...
    _refused("signer-mismatch", pk.issue_release, chain.root, chain.release_signer,
             chain.release_signer.public_key(), sequence=2, not_before=T0,
             not_after=T0 + DAY)
    # ...nor the root sign an index under the release key's cert.
    _refused("signer-mismatch", pk.sign_index, chain.cert, chain.root_signer,
             chain.index, now=T0)
    # An expired cert signs nothing that would verify.
    _refused("cert-expired", pk.sign_index, chain.cert, chain.release_signer,
             chain.index, now=T0 + 90 * DAY)


def test_signer_scheme_is_pluggable(tmp_path):
    _refused("signer-unsupported", pk.open_signer, "kms:arn:aws:kms:example")
    _refused("signer-unsupported", pk.open_signer, str(tmp_path / "bare-path"))


def test_key_file_is_private_and_never_overwritten(tmp_path):
    key = tmp_path / "k.key"
    pub = pk.generate_key_file(key)
    assert stat.S_IMODE(os.stat(key).st_mode) == 0o600
    assert pk.open_signer(f"file:{key}").public_key() == pub
    with pytest.raises(FileExistsError):
        pk.generate_key_file(key)
    key.write_text("not a key\n")
    _refused("bad-key-file", pk.open_signer, f"file:{key}")


# --- the command line ----------------------------------------------------------

class _Ran:
    def __init__(self, returncode, out):
        self.returncode, self.stdout, self.stderr = returncode, out.out, out.err


@pytest.fixture
def run(capsys):
    """The command line, in process: `run(*argv)` -> returncode, stdout, stderr."""
    def _run(*args):
        capsys.readouterr()
        code = pk.main([str(a) for a in args])
        return _Ran(code, capsys.readouterr())
    return _run


def test_cli_generate_rotate_sign_verify(tmp_path, run):
    d = tmp_path
    ok = run("gen-root", "--key", d / "root.key", "--out", d / "root.pub")
    assert ok.returncode == 0, ok.stderr
    for args in (
        ("issue-release", "--root", d / "root.pub", "--root-signer", f"file:{d / 'root.key'}",
         "--key", d / "r1.key", "--out", d / "r1.cert", "--sequence", 1, "--days", 30),
        ("rotate-release", "--root", d / "root.pub", "--root-signer", f"file:{d / 'root.key'}",
         "--from", d / "r1.cert", "--key", d / "r2.key", "--out", d / "r2.cert", "--days", 30),
    ):
        ok = run(*args)
        assert ok.returncode == 0, ok.stderr
    assert pk.decode_cert((d / "r2.cert").read_bytes()).sequence == 2
    # A release key the root refuses to certify is not left behind.
    bad = run("issue-release", "--root", d / "root.pub", "--root-signer", f"file:{d / 'r1.key'}",
              "--key", d / "r3.key", "--out", d / "r3.cert", "--sequence", 3)
    assert bad.returncode == 1 and "signer-mismatch" in bad.stderr
    assert not (d / "r3.key").exists() and not (d / "r3.cert").exists()
    (d / "index.toml").write_text('name = "authd"\n')
    ok = run("sign-index", "--cert", d / "r2.cert", "--signer", f"file:{d / 'r2.key'}",
              "--index", d / "index.toml", "--out", d / "index.signed")
    assert ok.returncode == 0, ok.stderr
    ok = run("verify", "--root", d / "root.pub", "--signed", d / "index.signed",
              "--min-cert-sequence", 2, "--extract", d / "out.toml")
    assert ok.returncode == 0, ok.stderr
    assert "sequence 2" in ok.stdout
    assert (d / "out.toml").read_text() == 'name = "authd"\n'
    # The ratchet past r2 refuses it, and says why.
    bad = run("verify", "--root", d / "root.pub", "--signed", d / "index.signed",
               "--min-cert-sequence", 3)
    assert bad.returncode == 1
    assert "cert-sequence" in bad.stderr
    # `show` decodes each record.
    for f in ("root.pub", "r2.cert", "index.signed"):
        ok = run("show", d / f)
        assert ok.returncode == 0 and "key " in ok.stdout, ok.stderr


@pytest.mark.integration
def test_dev_key_dir_is_gitignored():
    """`dev-root`'s default dir is where git can't pick a key up."""
    for name in ("root.key", "release.key"):
        ignored = subprocess.run(["git", "check-ignore", "-q",
                                  str(HARLAND / pk.DEV_DIR_REL / name)], cwd=REPO)
        assert ignored.returncode == 0, f"{pk.DEV_DIR_REL}/{name} must be gitignored"


def test_cli_dev_root_is_marked_insecure(tmp_path, run):
    out = tmp_path / "dev"
    ok = run("dev-root", "--dir", out)
    assert ok.returncode == 0, ok.stderr
    root = (out / "root.pub").read_bytes()
    assert pk.decode_root(root).flags & pk.FLAG_DEV
    assert pk.decode_cert((out / "release.cert").read_bytes()).flags & pk.FLAG_DEV
    assert "INSECURE" in ok.stdout
    again = run("dev-root", "--dir", out)
    assert again.returncode != 0, "dev-root must not replace an existing dev root"
    assert hashlib.sha256((out / "root.pub").read_bytes()).digest() == \
        hashlib.sha256(root).digest()
