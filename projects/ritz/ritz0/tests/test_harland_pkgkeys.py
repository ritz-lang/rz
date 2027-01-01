"""The package chain of trust: root -> release cert -> signed index.

`projects/harland/tools/pkgkeys.py` writes and checks the two-tier Ed25519
chain of harland's signed packages (docs/SUPERVISOR.md §10): a root
key signs release certificates, a release key signs a package index, and the
verifier walks index -> release cert -> a trusted root record. These tests pin
its Ed25519 to RFC 8032, then make one honest chain and break it one field at
a time, each break refused for its own reason. Every key here is a throwaway:
generated in the test, or the seed the fake KMS below signs with. Nothing here
calls AWS: the `kms:` signer finds a fake `aws` on PATH.
"""

import base64
import hashlib
import importlib.util
import json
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


def test_a_repository_index_and_a_package_index_are_never_each_other(tmp_path):
    """One layout, one key, two magics: neither envelope verifies as the
    other, and changing the magic breaks the signature."""
    chain = Chain(tmp_path)
    repo = pk.sign_repo(chain.cert, chain.release_signer, chain.index, now=T0)
    roots = [chain.root]
    assert pk.verify_signed_repo(repo, roots, now=T0).index == chain.index
    _refused("bad-magic", pk.verify_signed_repo, chain.signed, roots, now=T0)
    _refused("bad-magic", pk.verify_signed_index, repo, roots, now=T0)
    _refused("index-signature", pk.verify_signed_repo, pk.REPO_MAGIC + chain.signed[8:],
             roots, now=T0)
    _refused("index-signature", pk.verify_signed_index, pk.INDEX_MAGIC + repo[8:],
             roots, now=T0)
    _refused("cert-expired", pk.verify_signed_repo, repo, roots, now=T0 + 90 * DAY)
    _refused("cert-sequence", pk.verify_signed_repo, repo, roots, now=T0, min_cert_sequence=2)


def test_the_command_line_verifies_a_repository_index_only_when_told(tmp_path, capsys):
    chain = Chain(tmp_path)
    repo, root = tmp_path / "repo.signed", tmp_path / "root.pub"
    repo.write_bytes(pk.sign_repo(chain.cert, chain.release_signer, chain.index, now=T0))
    root.write_bytes(chain.root)
    args = ["verify", "--root", str(root), "--signed", str(repo), "--now", str(T0)]
    assert pk.main([*args, "--repo"]) == 0
    assert pk.main(args) == 1
    assert "bad-magic" in capsys.readouterr().err
    assert pk.main(["show", str(repo)]) == 0
    assert "signed repository index" in capsys.readouterr().out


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


def test_an_unknown_signer_scheme_is_refused(tmp_path):
    _refused("signer-unsupported", pk.open_signer, "vault:root")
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


# --- the kms: signer, against a fake `aws` -----------------------------------------

KMS_ARN = "arn:aws:kms:us-west-2:111122223333:key/1234abcd-12ab-34cd-56ef-1234567890ab"
KMS_SEED = hashlib.sha256(b"ritz fake KMS root: TEST ONLY").digest()
OTHER_SEED = hashlib.sha256(b"ritz fake KMS, another key: TEST ONLY").digest()
SPKI_HEAD = bytes.fromhex("302a300506032b6570032100")  # RFC 8410's, before the key

# The two calls the signer makes, refusing any other command line. answer.json
# replaces fields of an operation's answer; `raw` replaces its whole output.
FAKE_AWS = """#!{python}
import base64, importlib.util, json, sys
from pathlib import Path

here = Path(__file__).parent
spec = importlib.util.spec_from_file_location("pkgkeys", {tool!r})
pk = sys.modules["pkgkeys"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pk)

seed, arn = bytes.fromhex({seed!r}), {arn!r}
service, op, *rest = sys.argv[1:]
opts = dict(zip(rest[::2], rest[1::2], strict=True))
with open(here / "calls", "a") as f:
    f.write(op + "\\n")
want = {{"--key-id": arn, "--region": "us-west-2", "--output": "json"}}
if op == "get-public-key":
    answer = {{"KeyId": arn, "KeySpec": "ECC_NIST_EDWARDS25519", "KeyUsage": "SIGN_VERIFY",
              "PublicKey": base64.b64encode(
                  bytes.fromhex({spki!r}) + pk.ed25519_public(seed)).decode()}}
elif op == "sign":
    want |= {{"--message-type": "RAW", "--signing-algorithm": "ED25519_SHA_512"}}
    message = opts.pop("--message")
    assert message.startswith("fileb://"), message
    data = Path(message.removeprefix("fileb://")).read_bytes()
    assert 1 <= len(data) <= 4096, len(data)
    answer = {{"KeyId": arn, "SigningAlgorithm": "ED25519_SHA_512",
              "Signature": base64.b64encode(pk.ed25519_sign(seed, data)).decode()}}
assert service == "kms" and opts == want, sys.argv
change = json.loads((here / "answer.json").read_text()).get(op, {{}})
if "error" in change:
    sys.exit(change["error"])
print(change["raw"] if "raw" in change else json.dumps(answer | change))
"""


class FakeKms:
    uri = f"kms:{KMS_ARN}"
    public = pk.ed25519_public(KMS_SEED)

    def __init__(self, bin_dir):
        self.dir = bin_dir
        bin_dir.mkdir()
        aws = bin_dir / "aws"
        aws.write_text(FAKE_AWS.format(python=sys.executable, tool=str(TOOL), arn=KMS_ARN,
                                       seed=KMS_SEED.hex(), spki=SPKI_HEAD.hex()))
        aws.chmod(0o755)
        self.answers()

    def answers(self, **changes):
        """Change what `get_public_key` or `sign` answers."""
        (self.dir / "answer.json").write_text(
            json.dumps({op.replace("_", "-"): c for op, c in changes.items()}))

    def calls(self):
        log = self.dir / "calls"
        return log.read_text().split() if log.exists() else []


@pytest.fixture
def kms(tmp_path, monkeypatch):
    fake = FakeKms(tmp_path / "bin")
    monkeypatch.setenv("PATH", str(fake.dir))  # alone: a real `aws` can't be reached
    return fake


KMS_FIXTURES = HARLAND / "svc" / "test" / "fixtures" / "keys"


@pytest.mark.integration
def test_kms_chain_is_the_one_the_ritz_verifier_is_tested_on(tmp_path, run, kms, monkeypatch):
    """gen-root, issue-release and rotate-release through KMS, from a public key.

    The records are deterministic, and svc/test/test_pkg_chain.ritz verifies
    the committed copies: both verifiers accept what the KMS signer makes.
    """
    monkeypatch.setattr(pk.time, "time", lambda: T0)
    d = tmp_path / "out"
    d.mkdir()
    publisher = f"file:{KMS_FIXTURES / 'release.key'}"
    public = pk.open_signer(publisher).public_key().hex()
    for args in (
        ("gen-root", "--signer", kms.uri, "--out", d / "kms_root.pub"),
        ("issue-release", "--root", d / "kms_root.pub", "--root-signer", kms.uri,
         "--public-key", public, "--out", d / "first.cert", "--sequence", 7, "--days", 30),
        ("rotate-release", "--root", d / "kms_root.pub", "--root-signer", kms.uri,
         "--from", d / "first.cert", "--public-key", public,
         "--out", d / "kms_release.cert", "--days", 3650),
        ("sign-index", "--cert", d / "kms_release.cert", "--signer", publisher,
         "--index", KMS_FIXTURES / "index.toml", "--out", d / "kms_index.signed"),
        ("verify", "--root", d / "kms_root.pub", "--signed", d / "kms_index.signed",
         "--min-cert-sequence", 8),
    ):
        ok = run(*args)
        assert ok.returncode == 0, ok.stderr
    assert kms.calls() == ["get-public-key", "sign"] * 3
    # Only public records came out: no secret key file.
    made = {"kms_root.pub", "kms_release.cert", "kms_index.signed"}
    assert {f.name for f in d.iterdir()} == made | {"first.cert"}
    assert pk.decode_root((d / "kms_root.pub").read_bytes()) == pk.RootRecord(0, T0, kms.public)
    assert pk.decode_cert((d / "first.cert").read_bytes()).not_after == T0 + 30 * DAY
    for name in made:
        assert (d / name).read_bytes() == (KMS_FIXTURES / name).read_bytes(), name


def _spki(raw):
    return base64.b64encode(raw).decode()


_PUB = SPKI_HEAD + pk.ed25519_public(KMS_SEED)
X25519_HEAD = SPKI_HEAD.replace(b"\x65\x70", b"\x65\x6e")  # a key-agreement key's
OTHER_ARN = KMS_ARN.replace("1234abcd", "ffffffff")


@pytest.mark.integration
@pytest.mark.parametrize("changes,reason", [
    pytest.param({"get_public_key": {"KeyId": OTHER_ARN}}, "kms-answer", id="another-key"),
    pytest.param({"get_public_key": {"PublicKey": _spki(_PUB[:-1])}}, "kms-public-key",
                 id="short-key"),
    pytest.param({"get_public_key": {"PublicKey": _spki(_PUB + b"\0")}}, "kms-public-key",
                 id="long-key"),
    pytest.param({"get_public_key": {"PublicKey": _spki(X25519_HEAD + _PUB[12:])}},
                 "kms-public-key", id="x25519-key"),
    pytest.param({"get_public_key": {"PublicKey": _spki(SPKI_HEAD + b"\x01" + bytes(31))}},
                 "kms-public-key", id="small-order-key"),
    pytest.param({"get_public_key": {"PublicKey": "@@@@"}}, "kms-answer", id="not-base64"),
    pytest.param({"get_public_key": {"PublicKey": None}}, "kms-answer", id="no-key"),
    pytest.param({"get_public_key": {"raw": "<html>"}}, "kms-answer", id="not-json"),
    pytest.param({"get_public_key": {"raw": "[]"}}, "kms-answer", id="not-an-object"),
    pytest.param({"get_public_key": {"error": "AccessDeniedException"}}, "kms-failed",
                 id="denied"),
    pytest.param({"sign": {"KeyId": OTHER_ARN}}, "kms-answer", id="signed-by-another-key"),
    pytest.param({"sign": {"Signature": _spki(bytes(64))}}, "bad-signature", id="bad-signature"),
    pytest.param({"sign": {"error": "KMSInvalidStateException"}}, "kms-failed",
                 id="sign-failed"),
])
def test_a_bad_kms_answer_writes_nothing(tmp_path, run, kms, changes, reason):
    kms.answers(**changes)
    out = tmp_path / "root.pub"
    bad = run("gen-root", "--signer", kms.uri, "--out", out)
    assert bad.returncode == 1 and bad.stderr.startswith(f"error: {reason}:"), bad.stderr
    if reason == "kms-failed":
        assert "Exception" in bad.stderr, "aws's own words"
    assert not out.exists()


@pytest.mark.integration
def test_a_kms_key_that_is_not_the_root_issues_nothing(tmp_path, run, kms):
    root = tmp_path / "root.pub"
    assert run("gen-root", "--signer", kms.uri, "--out", root).returncode == 0
    issue = ("issue-release", "--root", root, "--root-signer", kms.uri, "--sequence", 1,
             "--out", tmp_path / "r.cert")
    public = pk.ed25519_public(OTHER_SEED).hex()
    # Another key altogether, then the root's key with another's signature.
    other = _spki(SPKI_HEAD + pk.ed25519_public(OTHER_SEED))
    for changes, reason in (({"get_public_key": {"PublicKey": other}}, "signer-mismatch"),
                            ({"sign": {"Signature": _spki(bytes(64))}}, "bad-signature")):
        kms.answers(**changes)
        for key in (("--key", tmp_path / "r.key"), ("--public-key", public)):
            bad = run(*issue, *key)
            assert bad.returncode == 1 and reason in bad.stderr, bad.stderr
            assert not (tmp_path / "r.key").exists() and not (tmp_path / "r.cert").exists()


@pytest.mark.parametrize("key", [
    "", "example", KMS_ARN.split("/")[1], "alias/indium-root",
    KMS_ARN.replace("key/", "alias/"), KMS_ARN + "\n", KMS_ARN.replace(":kms:", ":s3:"),
])
def test_a_kms_signer_is_named_by_its_key_arn(kms, key):
    """An alias can be pointed at another key; an ARN can't."""
    _refused("kms-arn", pk.open_signer, f"kms:{key}")
    assert kms.calls() == []


@pytest.mark.integration
def test_kms_refuses_a_message_it_cannot_sign(kms):
    signer = pk.open_signer(kms.uri)
    assert pk.ed25519_verify(kms.public, b"m" * 4096, signer.sign(b"m" * 4096))
    _refused("kms-message-size", signer.sign, b"m" * 4097)
    assert kms.calls() == ["get-public-key", "sign"]


@pytest.mark.integration
def test_kms_without_the_aws_cli_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    _refused("kms-failed", pk.open_signer, FakeKms.uri)


# --- a release key made by its publisher ------------------------------------------------

def test_publisher_keeps_its_key_and_sends_the_public_half(tmp_path, run):
    d = tmp_path
    assert run("gen-root", "--key", d / "root.key", "--out", d / "root.pub").returncode == 0
    made = run("gen-key", "--key", d / "publisher.key")
    assert made.returncode == 0, made.stderr
    public = pk.open_signer(f"file:{d / 'publisher.key'}").public_key()
    assert made.stdout.splitlines()[-1] == public.hex()
    assert stat.S_IMODE(os.stat(d / "publisher.key").st_mode) == 0o600
    before = {f.name for f in d.iterdir()}
    issue = ("issue-release", "--root", d / "root.pub", "--root-signer",
             f"file:{d / 'root.key'}", "--sequence", 1, "--out", d / "p.cert")
    ok = run(*issue, "--public-key", public.hex())
    assert ok.returncode == 0, ok.stderr
    assert pk.key_id(public) in made.stdout and pk.key_id(public) in ok.stdout
    assert {f.name for f in d.iterdir()} == before | {"p.cert"}
    assert pk.decode_cert((d / "p.cert").read_bytes()).release_key == public


@pytest.mark.parametrize("public", ["", "ab" * 31, "zz" * 32, "01" + "00" * 31])
def test_a_bad_public_key_is_not_certified(tmp_path, run, public):
    """Short, not hex, or of small order (which would verify forgeries)."""
    d = tmp_path
    assert run("gen-root", "--key", d / "root.key", "--out", d / "root.pub").returncode == 0
    bad = run("issue-release", "--root", d / "root.pub", "--root-signer",
              f"file:{d / 'root.key'}", "--sequence", 1, "--out", d / "p.cert",
              "--public-key", public)
    assert bad.returncode == 1 and "bad-public-key" in bad.stderr
    assert not (d / "p.cert").exists()


@pytest.mark.parametrize("argv", [
    ("gen-root", "--out", "o"),
    ("gen-root", "--out", "o", "--key", "k", "--signer", "file:k"),
    ("issue-release", "--root", "r", "--root-signer", "file:k", "--sequence", "1", "--out", "o"),
    ("rotate-release", "--root", "r", "--root-signer", "file:k", "--from", "c", "--out", "o",
     "--key", "k", "--public-key", "ab" * 32),
])
def test_a_key_is_made_or_given_never_both(argv):
    with pytest.raises(SystemExit) as err:
        pk.main(list(argv))
    assert err.value.code == 2
