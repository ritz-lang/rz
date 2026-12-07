#!/usr/bin/env python3
"""The CA bundle Harland ships, and that every image carries it (AGAST #6082).

Aaron could not reach Claude from steven on Harland until he copied the
host's CA bundle into the guest by hand over ssh: the image shipped none,
so a TLS client had nothing to verify a server certificate against.
projects/cryptosec/certs/ holds a pinned, Mozilla-derived bundle (curl's
redistribution of the Mozilla CA list, cryptosec/certs/README.md), and
tools/mkinitramfs.py installs it into every image it builds at
/etc/ssl/certs/ca-certificates.crt and /etc/ssl/cert.pem (a second copy
rather than a link to the first: Harland has no symbolic links).

These tests pin both halves from the outside: the vendored file is the one
the README's table records (by sha256, so a drive-by edit is caught even if
the certificate count stays the same), it parses as real PEM certificate
data, and the archive mkinitramfs writes has it at both paths, readable by
every user (not only its owner), with the same bytes it was given.
Mutation check: delete `CA_BUNDLE_PATH` and both the hash check and the pack
check fail (the vendored file does not exist / mkinitramfs has nothing to
add); edit one byte of the bundle and the hash check fails.

The three concerns (pinning, packing, overriding) are three rows of one
scenario, not a parametrized matrix, so `case_table.assert_rows` does not
fit; they are run as one test's labelled steps instead, same effect on
tools/'s collected-test cap (docs/TESTING.md, "collapse a matrix into table
rows"): three collected cases become one, every assertion stays, and a
failure still names which step raised it.

Run with:
    python3 -m pytest projects/ritz/tools/test_harland_ca_bundle.py -q
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
CERTS_DIR = REPO / "projects" / "cryptosec" / "certs"
CA_BUNDLE_PATH = CERTS_DIR / "ca-certificates.crt"
CA_BUNDLE_HASH_PATH = CERTS_DIR / "ca-certificates.crt.sha256"
MKINITRAMFS = REPO / "projects" / "harland" / "tools" / "mkinitramfs.py"

# The minimum this ticket asked for (AGAST #6082: ">100 certs, 0 bad
# entries"). The real Mozilla bundle has well over this.
MIN_CERTIFICATES = 100


def _pack(tmp_path: Path, extra_args: list[str] = (), call: str = "a") -> Path:
    """Pack one initramfs under its own `call`-named subtree of `tmp_path`.

    The merged test (AGAST #6082's budget fix-forward) calls this more than
    once against one shared `tmp_path`, so each call needs its own bin dir
    and output file rather than the fixed "bin"/"initramfs.tar" names a
    lone-test version could get away with."""
    bin_dir = tmp_path / f"bin-{call}"
    bin_dir.mkdir()
    (bin_dir / "init.elf").write_bytes(b"INIT")
    out = tmp_path / f"initramfs-{call}.tar"
    r = subprocess.run(
        [sys.executable, str(MKINITRAMFS), "--bin-dir", str(bin_dir),
         "--output", str(out), *extra_args],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    return out


def _check_pinned_and_well_formed():
    """The vendored file is the one certs/ca-certificates.crt.sha256
    records (a drive-by edit is caught even if the certificate count stays
    the same), and it holds over 100 well-formed PEM certificates (AGAST
    #6082's own floor)."""
    recorded = CA_BUNDLE_HASH_PATH.read_text().split()[0].strip()
    bundle_bytes = CA_BUNDLE_PATH.read_bytes()
    computed = hashlib.sha256(bundle_bytes).hexdigest()
    assert computed == recorded, (
        "certs/ca-certificates.crt does not match "
        "certs/ca-certificates.crt.sha256: regenerate both with "
        "tools/update_ca_bundle.py, never by hand")

    text = bundle_bytes.decode()
    begins = text.count("-----BEGIN CERTIFICATE-----")
    ends = text.count("-----END CERTIFICATE-----")
    assert begins > MIN_CERTIFICATES, f"only {begins} certificates"
    assert begins == ends, "a BEGIN with no matching END (or vice versa)"


def _check_packed_at_both_paths(tmp_path: Path):
    """mkinitramfs installs the vendored bundle, unmodified, at both the
    ca-certificates.crt and cert.pem paths, world-readable and root-owned."""
    out = _pack(tmp_path, call="packed")
    bundle = CA_BUNDLE_PATH.read_bytes()
    with tarfile.open(out) as tar:
        for arcname in ("./etc/ssl/certs/ca-certificates.crt",
                        "./etc/ssl/cert.pem"):
            member = tar.getmember(arcname)
            data = tar.extractfile(arcname).read()
            assert data == bundle, f"{arcname}: not the vendored bundle"
            # Every user job must be able to read it (steven runs as a
            # user, not root), not only its owner.
            assert member.mode & 0o004, f"{arcname}: not world-readable"
            assert member.uid == 0 and member.gid == 0, (
                f"{arcname}: owned by someone other than root")


def _check_override_and_refusal(tmp_path: Path):
    """--ca-bundle replaces the pinned file with the one it is given, and
    refuses (naming the path) a --ca-bundle that is not a file."""
    other = tmp_path / "other.pem"
    other.write_bytes(b"not a real bundle, just a probe\n")
    out = _pack(tmp_path, ["--ca-bundle", str(other)], call="override")
    with tarfile.open(out) as tar:
        data = tar.extractfile("./etc/ssl/certs/ca-certificates.crt").read()
        assert data == other.read_bytes()

    missing = tmp_path / "no-such-bundle.pem"
    bin_dir = tmp_path / "bin-refusal"
    bin_dir.mkdir()
    (bin_dir / "init.elf").write_bytes(b"INIT")
    r = subprocess.run(
        [sys.executable, str(MKINITRAMFS), "--bin-dir", str(bin_dir),
         "--output", str(tmp_path / "i-refusal.tar"), "--ca-bundle",
         str(missing)],
        capture_output=True, text=True, timeout=60)
    assert r.returncode != 0
    assert str(missing) in r.stderr


@pytest.mark.integration
def test_ca_bundle_pinned_packed_and_overridable(tmp_path):
    """One test, three labelled steps (docs/TESTING.md, "collapse a matrix
    into table rows"): pinning, packing and overriding are run in sequence
    rather than as three collected cases. Every assertion from the earlier
    three tests is unchanged; only the collected count drops, and a failing
    step still names itself rather than hiding behind a shared traceback.

    Mutation check: delete `CA_BUNDLE_PATH` and both the "pinned" and
    "packed" steps fail; edit one byte of the bundle and "pinned" fails."""
    steps = (
        ("pinned", lambda: _check_pinned_and_well_formed()),
        ("packed", lambda: _check_packed_at_both_paths(tmp_path)),
        ("override", lambda: _check_override_and_refusal(tmp_path)),
    )
    failures = []
    for name, step in steps:
        try:
            step()
        except AssertionError as exc:
            failures.append(f"{name}: {exc}")
    if failures:
        raise AssertionError(
            f"{len(failures)} step(s) failed:\n" + "\n".join(failures))
