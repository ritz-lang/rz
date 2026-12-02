"""scripts/seed-compiler.sh: `SEED=<toolchain key>` without Python (AGAST #5073).

The seeded bootstrap's promise is that a published, already-built compiler
builds the next one -- no Python compiler on the path.  That makes the
resolver a shell script, so these tests exercise it as the Makefile does:
a key in, a compiler path out, from a publish directory or the cache, with
the artifact's sha256 checked before anything is written.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
import toolchain_tarball as tt  # noqa: E402

SCRIPT = TOOLS_DIR.parent / "scripts" / "seed-compiler.sh"

pytestmark = pytest.mark.integration  # spawns the resolver

KEY_A = "aa" * 8
KEY_B = "bb" * 8


def _pack(out: Path, key: str) -> Path:
    """A minimal build-tree toolchain: rz/.../build/ritz1 and toolchain/."""
    seed = out.parent / f"seed-{key}"
    build = seed / "rz" / "projects" / "ritz" / "ritz1" / "build"
    build.mkdir(parents=True)
    (seed / "toolchain").mkdir()
    compiler = build / "ritz1"
    compiler.write_text("#!/bin/sh\necho seeded ritz1\n")
    compiler.chmod(0o755)
    tt.pack(seed / "rz", seed / "toolchain", out, key)
    return compiler


def _run(args: list[str], **env) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items()
            if not k.startswith("RZ_TOOLCHAIN") and k != "RZ_SEED_COMPILER"}
    base.update(env)
    return subprocess.run(["bash", str(SCRIPT), *args], env=base,
                          capture_output=True, text=True)


def test_resolves_a_published_key_from_the_publish_dir(tmp_path):
    publish, cache = tmp_path / "publish", tmp_path / "cache"
    _pack(publish, KEY_A)
    result = _run([KEY_A], RZ_TOOLCHAIN_PUBLISH_DIR=str(publish),
                  RZ_TOOLCHAIN_CACHE=str(cache))
    assert result.returncode == 0, result.stderr
    compiler = cache / KEY_A / "rz/projects/ritz/ritz1/build/ritz1"
    assert result.stdout.strip() == str(compiler)
    assert os.access(compiler, os.X_OK)
    assert (cache / KEY_A / ".complete").is_file()


def test_a_second_call_is_a_cache_hit(tmp_path):
    publish, cache = tmp_path / "publish", tmp_path / "cache"
    _pack(publish, KEY_A)
    env = dict(RZ_TOOLCHAIN_PUBLISH_DIR=str(publish), RZ_TOOLCHAIN_CACHE=str(cache))
    first = _run([KEY_A], **env)
    # Remove the source: the cache alone must satisfy the second call.
    for path in publish.iterdir():
        path.unlink()
    second = _run([KEY_A], **env)
    assert second.returncode == 0, second.stderr
    assert second.stdout == first.stdout


def test_a_corrupt_tarball_is_refused_before_it_is_written(tmp_path):
    publish, cache = tmp_path / "publish", tmp_path / "cache"
    _pack(publish, KEY_A)
    tarball = publish / tt.tarball_name(KEY_A)
    tarball.write_bytes(tarball.read_bytes() + b"tampered")
    result = _run([KEY_A], RZ_TOOLCHAIN_PUBLISH_DIR=str(publish),
                  RZ_TOOLCHAIN_CACHE=str(cache))
    assert result.returncode == 2
    assert "does not match" in result.stderr
    assert not (cache / KEY_A / ".complete").exists()


def test_latest_key_is_the_newest_descriptor(tmp_path):
    publish, cache = tmp_path / "publish", tmp_path / "cache"
    _pack(publish, KEY_A)
    _pack(publish, KEY_B)
    old = publish / tt.descriptor_name(KEY_A)
    new = publish / tt.descriptor_name(KEY_B)
    os.utime(old, (1_000_000, 1_000_000))
    os.utime(new, (2_000_000, 2_000_000))
    result = _run(["--latest-key"], RZ_TOOLCHAIN_PUBLISH_DIR=str(publish),
                  RZ_TOOLCHAIN_CACHE=str(cache))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == KEY_B


def test_an_explicit_compiler_overrides_resolution(tmp_path):
    fake = tmp_path / "ritz1"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    result = _run([KEY_A], RZ_SEED_COMPILER=str(fake),
                  RZ_TOOLCHAIN_CACHE=str(tmp_path / "cache"))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(fake)


def test_nothing_published_is_a_setup_error(tmp_path):
    result = _run([KEY_A], RZ_TOOLCHAIN_CACHE=str(tmp_path / "cache"))
    assert result.returncode == 3
    assert "no published toolchain" in result.stderr


def test_a_key_that_is_not_hex_is_refused():
    result = _run(["RITZ0"], RZ_TOOLCHAIN_CACHE="/nonexistent")
    assert result.returncode == 2
    assert "not 1-64 lowercase hex" in result.stderr


def test_the_makefile_runs_the_seed_not_the_python_compiler(tmp_path):
    """`SEED=<key>` builds stage 1 with the compiled seed; ritz0.py must not
    appear in the compile recipe (its tree, cas.py and llvmlite are not even
    installed on the image's seeded path)."""
    fake = tmp_path / "ritz1"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("RZ_TOOLCHAIN")}
    env["RZ_SEED_COMPILER"] = str(fake)
    result = subprocess.run(
        ["make", "-C", str(TOOLS_DIR.parent / "ritz1"), "-n",
         "build/lexer.ll", f"SEED={KEY_A}"],
        env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert str(fake) in result.stdout
    assert "ritz0.py" not in result.stdout


# --- a release's pinned sha256 (AGAST #5074) ---------------------------------
#
# A release name resolves to a key *and* the sha256 the registry pins
# (release/seeds).  RZ_TOOLCHAIN_PIN_SHA256 carries it here: an artifact or
# a cached unpack whose sha256 is not the pin is never used, whatever the
# mirror's descriptor says.


def _published_sha(publish: Path, key: str) -> str:
    import hashlib
    return hashlib.sha256((publish / tt.tarball_name(key)).read_bytes()).hexdigest()


def test_a_pinned_release_resolves_when_the_bytes_match(tmp_path):
    publish, cache = tmp_path / "publish", tmp_path / "cache"
    _pack(publish, KEY_A)
    result = _run([KEY_A], RZ_TOOLCHAIN_PUBLISH_DIR=str(publish),
                  RZ_TOOLCHAIN_CACHE=str(cache),
                  RZ_TOOLCHAIN_PIN_SHA256=_published_sha(publish, KEY_A))
    assert result.returncode == 0, result.stderr


def test_a_mirror_whose_bytes_are_not_the_pin_is_refused(tmp_path):
    publish, cache = tmp_path / "publish", tmp_path / "cache"
    _pack(publish, KEY_A)
    result = _run([KEY_A], RZ_TOOLCHAIN_PUBLISH_DIR=str(publish),
                  RZ_TOOLCHAIN_CACHE=str(cache), RZ_TOOLCHAIN_PIN_SHA256="0" * 64)
    assert result.returncode == 2
    assert "pin" in result.stderr
    assert not (cache / KEY_A).exists()


def test_a_cached_unpack_that_is_not_the_pin_is_not_reused(tmp_path):
    publish, cache = tmp_path / "publish", tmp_path / "cache"
    _pack(publish, KEY_A)
    env = dict(RZ_TOOLCHAIN_PUBLISH_DIR=str(publish), RZ_TOOLCHAIN_CACHE=str(cache))
    assert _run([KEY_A], **env).returncode == 0
    for path in publish.iterdir():
        path.unlink()
    result = _run([KEY_A], **env, RZ_TOOLCHAIN_PIN_SHA256="0" * 64)
    assert result.returncode != 0
