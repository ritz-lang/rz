"""mkinitramfs.py ships the image's service manifests and, on request, the
development signing chain.

Every image carries projects/indium/services/*.toml at /etc/services: the
svcd init keeps running in every mode that stays up (indium's
src/init_svcd.ritz) supervises them. A boot test that brings its own
services replaces the set with `--services DIR`. `--dev-keys DIR` stages
pkgkeys.py's development chain (made in DIR once, then reused) at
/etc/keys/dev/ and /etc/keys/dev-signer/: the developer image's, which a
release refuses (indium_build.py).
"""

from __future__ import annotations

import sys
from pathlib import Path
import tarfile
import tomllib

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects" / "harland" / "tools"))
sys.path.insert(0, str(REPO / "projects" / "indium" / "tools"))

import indium_version as iv  # noqa: E402
import mkinitramfs  # noqa: E402

SHIPPED = REPO / "projects" / "indium" / "services"
VERSION = iv.Version("1.0.0", "1.0.0", "0123456789ab")
DEV_KEY_FILES = ("./etc/keys/dev/root.pub", "./etc/keys/dev-signer/release.cert",
                 "./etc/keys/dev-signer/release.key")


def _pack(tmp_path: Path, **kw) -> dict[str, bytes]:
    bins = tmp_path / "bin"
    bins.mkdir(exist_ok=True)
    (bins / "init.elf").write_bytes(b"\x7fELF")
    out = tmp_path / "out.tar"
    mkinitramfs.create_initramfs(bins, out, version=VERSION, **kw)
    with tarfile.open(out) as tar:
        return {m.name: (tar.extractfile(m).read() if m.isreg() else b"") for m in tar}


def _under(entries: dict[str, bytes], prefix: str) -> dict[str, bytes]:
    return {n: d for n, d in entries.items() if n.startswith(prefix)}


@pytest.mark.integration
def test_the_image_ships_its_services_and_a_test_may_replace_them(tmp_path):
    shipped = sorted(SHIPPED.glob("*.toml"))
    assert [p.name for p in shipped] == [
        "authd.toml", "netd.toml", "resolvd.toml", "sshd.toml", "update-check.toml",
        "updated.toml", "updatefetch.toml", "wifid.toml"]
    # netd is homed on an AP of its own: on the BSP, a live swap's Freeze
    # waits behind everything CPU 0 runs (svcd honours the mark only here).
    assert tomllib.loads((SHIPPED / "netd.toml").read_text())["cpu"] == "service"
    got = _under(_pack(tmp_path), "./etc/services/")
    assert got == {f"./etc/services/{p.name}": p.read_bytes() for p in shipped}

    fixture = tmp_path / "fixture"
    fixture.mkdir()
    (fixture / "probe.toml").write_text('name = "probe"\n')
    (fixture / "notes.txt").write_text("not a manifest\n")
    got = _under(_pack(tmp_path, services=fixture), "./etc/services/")
    assert got == {"./etc/services/probe.toml": b'name = "probe"\n'}

    with pytest.raises(SystemExit, match="not a directory"):
        _pack(tmp_path, services=tmp_path / "missing")


@pytest.mark.integration
def test_dev_keys_are_made_once_and_shipped_only_on_request(tmp_path):
    assert not _under(_pack(tmp_path), "./etc/keys/"), "no image has dev keys unasked"

    keys = tmp_path / "keys"
    first = _under(_pack(tmp_path, dev_keys=keys), "./etc/keys/")
    assert sorted(n for n in first if n in DEV_KEY_FILES) == sorted(DEV_KEY_FILES)
    assert first["./etc/keys/dev/root.pub"] == (keys / "root.pub").read_bytes()
    assert first["./etc/keys/dev-signer/release.key"] == (keys / "release.key").read_bytes()
    assert "./etc/keys/dev/root.key" not in first, "the root's secret stays on the host"

    again = _under(_pack(tmp_path, dev_keys=keys), "./etc/keys/")
    assert again == first, "a second pack reuses the chain, so the image is reproducible"
