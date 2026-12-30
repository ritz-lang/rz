"""alpine_mirror.py serves what `apk add` will fetch, versions included.

The mirror serves the packages named and the dependencies the minirootfs
does not already meet.  A dependency is met by an installed package only
when the installed VERSION satisfies the dependency's constraint: when
Alpine publishes musl 1.2.6-r9 and musl-dev pins `musl=1.2.6-r9`, `apk`
upgrades musl, and a mirror that only checked the name 404s it (#7573).
No test here touches the network: each builds a synthetic index and a
synthetic minirootfs.
"""

from __future__ import annotations

import importlib.util
import io
import tarfile
from pathlib import Path

import pytest
from case_table import assert_rows

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "harland" / "tools"


@pytest.fixture
def mirror(tmp_path, monkeypatch):
    """alpine_mirror, its cache under tmp_path."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    spec = importlib.util.spec_from_file_location("alpine_mirror_under_test", TOOLS / "alpine_mirror.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def minirootfs(tmp_path: Path, installed: str) -> Path:
    """A minirootfs of release 3.25.0 whose apk db is `installed`."""
    out = tmp_path / "minirootfs.tar.gz"
    with tarfile.open(out, "w:gz") as tar:
        for name, text in (("etc/alpine-release", "3.25.0\n"), ("lib/apk/db/installed", installed)):
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out


INSTALLED = (
    "P:musl\nV:1.2.6-r7\np:so:libc.musl-x86_64.so.1=1\n\n"
    "P:musl-utils\nV:1.2.6-r7\nD:musl=1.2.6-r7 so:libc.musl-x86_64.so.1\n\n"
    "P:busybox\nV:1.37.0-r30\nD:so:libc.musl-x86_64.so.1\n\n"
)


def index(musl_dev_deps: str) -> str:
    """Today's index: musl r9 and musl-utils r9 published, and musl-dev
    with dependencies `musl_dev_deps`."""
    return (
        "P:musl\nV:1.2.6-r9\np:so:libc.musl-x86_64.so.1=1\n\n"
        "P:musl-utils\nV:1.2.6-r9\nD:musl=1.2.6-r9 so:libc.musl-x86_64.so.1\n\n"
        "P:busybox\nV:1.37.0-r30\nD:so:libc.musl-x86_64.so.1\n\n"
        "P:musl-dev\nV:1.2.6-r9\nD:" + musl_dev_deps + "\n\n"
    )


def test_installed_versions_are_kept(mirror, tmp_path):
    """minirootfs_facts keeps each installed name's version, and the
    version of each versioned provide (none for an unversioned one)."""
    rootfs = minirootfs(tmp_path, INSTALLED + "P:alpine-baselayout\nV:3.7-r0\np:cmd:mkmntdirs\n\n")
    branch, provided = mirror.minirootfs_facts(str(rootfs))
    assert branch == "v3.25"
    assert provided["musl"] == "1.2.6-r7"
    assert provided["so:libc.musl-x86_64.so.1"] == "1"
    assert provided["cmd:mkmntdirs"] is None


def test_closure_serves_what_the_installed_versions_do_not_meet(mirror, tmp_path):
    """Each row: musl-dev's dependencies in today's index, then the names
    the mirror serves for `apk add musl-dev` on a minirootfs with musl r7
    and musl-utils r7 (which pins musl r7) installed."""
    _, provided = mirror.minirootfs_facts(str(minirootfs(tmp_path, INSTALLED)))

    def check(deps, want):
        entries = mirror.parse_index(index(deps))
        got = [e["P"][0] for e in mirror.closure(entries, provided, ["musl-dev"])]
        assert got == want, got

    assert_rows(check, [
        # The CI failure: musl r9 must be served, and musl-utils r9 with it,
        # since the installed musl-utils pins the musl being replaced.
        ("unmet-pin", ("musl=1.2.6-r9", ["musl-dev", "musl", "musl-utils"])),
        ("met-pin", ("musl=1.2.6-r7", ["musl-dev"])),
        ("unversioned", ("musl", ["musl-dev"])),
        ("met-at-least", ("musl>=1.2.6-r7", ["musl-dev"])),
        ("unmet-at-least", ("musl>=1.2.6-r8", ["musl-dev", "musl", "musl-utils"])),
        ("met-below", ("musl<1.2.7", ["musl-dev"])),
        ("met-fuzzy", ("musl~1.2.6", ["musl-dev"])),
        ("unmet-fuzzy", ("musl~1.2.7", ["musl-dev", "musl", "musl-utils"])),
        ("met-versioned-provide", ("so:libc.musl-x86_64.so.1", ["musl-dev"])),
        ("met-provide-pin", ("so:libc.musl-x86_64.so.1=1", ["musl-dev"])),
        ("unmet-provide-pin", ("so:libc.musl-x86_64.so.1>=2", ["musl-dev", "musl", "musl-utils"])),
        ("conflict-ignored", ("!musl", ["musl-dev"])),
    ])


def test_version_order(mirror):
    """Each row: two apk versions and the sign of their comparison."""

    def check(a, b, sign):
        got = mirror.version_cmp(a, b)
        assert (got > 0) - (got < 0) == sign, got
        assert (mirror.version_cmp(b, a) > 0) - (mirror.version_cmp(b, a) < 0) == -sign

    assert_rows(check, [
        ("revision", ("1.2.6-r9", "1.2.6-r7", 1)),
        ("revision-digits", ("2.0-r10", "2.0-r9", 1)),
        ("equal", ("1.2.6-r7", "1.2.6-r7", 0)),
        ("component", ("1.10", "1.9", 1)),
        ("longer", ("1.2.1", "1.2", 1)),
        ("letter", ("1.0a", "1.0", 1)),
        ("rc-before-release", ("1.0_rc1", "1.0", -1)),
        ("alpha-before-beta", ("1.0_alpha2", "1.0_beta1", -1)),
        ("patch-after-release", ("1.0_p1", "1.0", 1)),
        ("git-after-release", ("1.0_git20261201", "1.0", 1)),
        ("no-revision-is-r0", ("1.0", "1.0-r0", 0)),
    ])
