"""The Alpine minirootfs an Indium image carries is pinned and digest-checked.

`projects/harland/tools/alpine_tree.py` names one Alpine release and the
sha256 of its minirootfs.  `minirootfs DEST` copies that file out of the
cache (fetching it once) and refuses any bytes whose digest is not the pin;
`check-image IMAGE` refuses an image tar that does not carry it, with the
pinned digest, at the path `linux` (projects/lx) unpacks it from.  No test
here touches the network: each seeds the cache and refuses a fetch.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import re
import sys
import tarfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "harland" / "tools"
LINUXCMD = HERE.parents[1] / "lx" / "lib" / "linuxcmd.ritz"


@pytest.fixture
def alpine(tmp_path, monkeypatch):
    """alpine_tree, its cache under tmp_path, the network refused."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    spec = importlib.util.spec_from_file_location("alpine_tree_under_test", TOOLS / "alpine_tree.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def no_network(url, *args, **kwargs):
        raise AssertionError("fetched " + url)

    monkeypatch.setattr(mod.urllib.request, "urlopen", no_network)
    return mod


def seed(mod, monkeypatch, data: bytes, pinned: bytes) -> None:
    """The cache holds `data` under the pinned name; the pin is `pinned`'s digest."""
    monkeypatch.setattr(mod, "MINIROOTFS_SHA256", hashlib.sha256(pinned).hexdigest())
    (Path(mod.cache_dir()) / mod.MINIROOTFS_NAME).write_bytes(data)


def image_with(members: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def test_the_pin_is_one_release_at_lx_s_path(alpine):
    lx_path = re.search(r'pub const MINIROOTFS: StrView = "([^"]+)"', LINUXCMD.read_text()).group(1)
    assert "/" + alpine.IMAGE_PATH == lx_path
    assert re.fullmatch(r"[0-9a-f]{64}", alpine.MINIROOTFS_SHA256)
    assert alpine.MINIROOTFS_NAME == f"alpine-minirootfs-{alpine.MINIROOTFS_VERSION}-{alpine.ARCH}.tar.gz"
    branch = "v" + ".".join(alpine.MINIROOTFS_VERSION.split(".")[:2])
    assert alpine.MINIROOTFS_URL.endswith(f"/{branch}/releases/{alpine.ARCH}/{alpine.MINIROOTFS_NAME}")


def test_minirootfs_copies_the_pinned_file_from_the_cache(alpine, monkeypatch, tmp_path):
    seed(alpine, monkeypatch, b"pinned bytes", b"pinned bytes")
    dest = tmp_path / "out.tar.gz"
    assert alpine.minirootfs(str(dest)) == str(dest)
    assert dest.read_bytes() == b"pinned bytes"


def test_minirootfs_refuses_bytes_that_are_not_the_pin(alpine, monkeypatch, tmp_path):
    seed(alpine, monkeypatch, b"some other release", b"pinned bytes")
    dest = tmp_path / "out.tar.gz"
    with pytest.raises(SystemExit, match="sha256"):
        alpine.minirootfs(str(dest))
    assert not dest.exists()


def test_check_image_passes_the_pinned_rootfs_at_lx_s_path(alpine, monkeypatch, tmp_path):
    seed(alpine, monkeypatch, b"", b"pinned bytes")
    image = tmp_path / "image.tar"
    for name in (alpine.IMAGE_PATH, "./" + alpine.IMAGE_PATH):
        image.write_bytes(image_with({"bin/linux.elf": b"elf", name: b"pinned bytes"}))
        alpine.check_image(str(image))


@pytest.mark.parametrize("members, why", [
    ({"bin/linux.elf": b"elf"}, "no Alpine minirootfs"),
    ({"share/linux/alpine-minirootfs.tar.gz": b"another release"}, "sha256"),
])
def test_check_image_refuses_an_image_without_the_pinned_rootfs(alpine, monkeypatch, tmp_path, members, why):
    seed(alpine, monkeypatch, b"", b"pinned bytes")
    image = tmp_path / "image.tar"
    image.write_bytes(image_with(members))
    with pytest.raises(SystemExit, match=why):
        alpine.check_image(str(image))


def test_cli_check_image_exits_1_on_a_missing_rootfs(alpine, tmp_path):
    image = tmp_path / "image.tar"
    image.write_bytes(image_with({"bin/linux.elf": b"elf"}))
    with pytest.raises(SystemExit) as stop:
        alpine.main(["alpine_tree.py", "check-image", str(image)])
    assert "no Alpine minirootfs" in str(stop.value.code)


def seed_static_release(mod, monkeypatch, binary: bytes) -> bytes:
    """The cache holds a Docker static release whose CLI is `binary`; returns the archive."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in {"docker/dockerd": b"daemon", "docker/docker": binary}.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    (Path(mod.cache_dir()) / mod.DOCKER_STATIC_NAME).write_bytes(out.getvalue())
    return out.getvalue()


def test_docker_static_writes_the_cli_of_the_pinned_release(alpine, monkeypatch, tmp_path):
    archive = seed_static_release(alpine, monkeypatch, b"cli")
    monkeypatch.setattr(alpine, "DOCKER_STATIC_SHA256", hashlib.sha256(archive).hexdigest())
    dest = tmp_path / "docker"
    assert alpine.main(["alpine_tree.py", "docker-static", str(dest)]) == 0
    assert dest.read_bytes() == b"cli"
    assert dest.stat().st_mode & 0o777 == 0o755


def test_docker_static_refuses_a_release_that_is_not_the_pin(alpine, monkeypatch, tmp_path):
    seed_static_release(alpine, monkeypatch, b"another cli")
    dest = tmp_path / "docker"
    with pytest.raises(SystemExit, match="sha256"):
        alpine.main(["alpine_tree.py", "docker-static", str(dest)])
    assert not dest.exists()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
