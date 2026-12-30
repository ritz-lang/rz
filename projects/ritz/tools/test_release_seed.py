"""Release seeds: a fixed compiler that seeds the next release (AGAST #5074).

Pins the contract of the three pieces:

- `release/seeds`, the registry: `default <seed>` and one
  `release <name> <toolchain key> <sha256> <commit>` per cut compiler;
- `scripts/release-seed.sh`, which resolves `SEED=<release name>` to its
  toolchain key with no Python (a seeded build must not need it);
- `tools/release_cut.py`, which writes a registry entry only for an
  artifact that is what it claims: a fixed-point build whose bytes hash to
  the descriptor and whose key is the toolchain key of the tagged commit.

Mutation-check: each refusal has its own test, and each test's fixture
differs from a valid cut in exactly the one field the refusal reads.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
import release_cut  # noqa: E402

RITZ_DIR = TOOLS_DIR.parent
RESOLVER = RITZ_DIR / "scripts" / "release-seed.sh"
CHECKER = RITZ_DIR / "scripts" / "release-seed-check.sh"
REGISTRY = RITZ_DIR / "release" / "seeds"

pytestmark = pytest.mark.integration  # runs the bash resolver and checker

KEY = "0123456789abcdef"
COMMIT = "a" * 40
HEADER = "# test registry\n"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _resolver(registry: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(RESOLVER), *args],
        env={"PATH": "/usr/bin:/bin", "RZ_RELEASE_SEEDS": str(registry)},
        capture_output=True, text=True)


def _registry(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "seeds"
    path.write_text(HEADER + body)
    return path


def _released(tmp_path: Path, default: str = "auto") -> Path:
    sha = _sha(b"compiler")
    return _registry(tmp_path, f"default {default}\nrelease ritz1-v1 {KEY} {sha} {COMMIT}\n")


# --- the checked-in registry -------------------------------------------------


def test_checked_in_registry_is_valid():
    result = _resolver(REGISTRY, "check")
    assert result.returncode == 0, result.stderr


def test_main_tree_defaults_to_the_latest_published_seed():
    # Main seeds from the newest published toolchain (B5); only a release
    # branch (v1.1) pins its default to a named release.
    assert _resolver(REGISTRY, "default").stdout.strip() == "auto"


# --- release-seed.sh: resolving SEED -----------------------------------------


@pytest.mark.parametrize("seed", ["ritz0", "auto", KEY])
def test_resolve_passes_non_names_through(tmp_path, seed):
    result = _resolver(_released(tmp_path), "resolve", seed)
    assert (result.returncode, result.stdout.strip()) == (0, seed)


def test_resolve_maps_a_release_name_to_its_key(tmp_path):
    result = _resolver(_released(tmp_path), "resolve", "ritz1-v1")
    assert (result.returncode, result.stdout.strip()) == (0, KEY)


def test_resolve_with_no_seed_uses_the_default(tmp_path):
    result = _resolver(_released(tmp_path, default="ritz1-v1"), "resolve")
    assert (result.returncode, result.stdout.strip()) == (0, KEY)


def test_resolve_unknown_release_is_a_setup_error(tmp_path):
    result = _resolver(_released(tmp_path), "resolve", "ritz1-v2")
    assert result.returncode == 3
    assert "ritz1-v2" in result.stderr


def test_resolve_refuses_a_seed_that_is_neither_name_nor_key(tmp_path):
    result = _resolver(_released(tmp_path), "resolve", "../etc")
    assert result.returncode == 2


def test_pin_names_key_sha_and_commit(tmp_path):
    result = _resolver(_released(tmp_path), "pin", "ritz1-v1")
    assert result.stdout.split() == [KEY, _sha(b"compiler"), COMMIT]


def test_url_points_at_the_release_assets(tmp_path):
    result = _resolver(_released(tmp_path), "url", "ritz1-v1")
    assert result.stdout.strip() == (
        "https://github.com/ritz-lang/rz/releases/download/ritz1-v1/toolchain-{key}.json")


def test_is_release_answers_by_exit_status(tmp_path):
    registry = _released(tmp_path)
    assert _resolver(registry, "is-release", "ritz1-v1").returncode == 0
    assert _resolver(registry, "is-release", "auto").returncode == 1


# --- release-seed.sh check: what a malformed registry looks like ------------


@pytest.mark.parametrize("body,needle", [
    ("release ritz1-v1 %s %s %s\n" % (KEY, "b" * 64, COMMIT), "no default"),
    ("default auto\ndefault ritz0\n", "second default"),
    ("default ritz1-v9\n", "ritz1-v9"),
    ("default auto\nrelease ritz1-v1 %s %s %s\nrelease ritz1-v1 %s %s %s\n"
     % (KEY, "b" * 64, COMMIT, KEY, "c" * 64, COMMIT), "twice"),
    ("default auto\nrelease ritz1-v1 XYZ %s %s\n" % ("b" * 64, COMMIT), "key"),
    ("default auto\nrelease ritz1-v1 %s %s %s\n" % (KEY, "b" * 63, COMMIT), "sha256"),
    ("default auto\nrelease ritz1-v1 %s %s %s\n" % (KEY, "b" * 64, "a" * 12), "commit"),
    ("default auto\nrelease ritz1_v1 %s %s %s\n" % (KEY, "b" * 64, COMMIT), "name"),
    ("default auto\nseed ritz1-v1\n", "unknown record"),
])
def test_check_refuses(tmp_path, body, needle):
    result = _resolver(_registry(tmp_path, body), "check")
    assert result.returncode == 2
    assert needle in result.stderr


# --- release_cut.py ------------------------------------------------------------


def _artifact(tmp_path: Path, *, fixed_point: bool | None = True,
              key: str = KEY, payload: bytes = b"tarball bytes",
              claimed: bytes | None = None) -> Path:
    """toolchain-<key>.{json,tar.gz} as toolchain_tarball.py writes them."""
    out = tmp_path / "dist"
    out.mkdir()
    tarball = out / f"toolchain-{key}.tar.gz"
    tarball.write_bytes(payload)
    body = {"key": key, "sha256": _sha(claimed if claimed is not None else payload),
            "tarball": tarball.name, "layout": "build"}
    if fixed_point is not None:
        body["fixed_point"] = fixed_point
    descriptor = out / f"toolchain-{key}.json"
    descriptor.write_text(json.dumps(body))
    return descriptor


@pytest.fixture
def key_at_commit(monkeypatch):
    """The toolchain key every commit hashes to, unless a test moves it."""
    keys = {"key": KEY}
    monkeypatch.setattr(release_cut, "toolchain_key_of",
                        lambda commit, seed: keys["key"])
    return keys


def _cut(tmp_path: Path, descriptor: Path, *extra: str) -> int:
    registry = tmp_path / "seeds"
    if not registry.exists():
        registry.write_text(HEADER + "default auto\n")
    return release_cut.main(["cut", "ritz1-v1", "--commit", COMMIT,
                             "--descriptor", str(descriptor),
                             "--seeds", str(registry), *extra])


def test_cut_records_a_release_the_resolver_reads(tmp_path, key_at_commit):
    descriptor = _artifact(tmp_path)
    assert _cut(tmp_path, descriptor) == 0
    registry = tmp_path / "seeds"
    assert _resolver(registry, "check").returncode == 0
    assert _resolver(registry, "pin", "ritz1-v1").stdout.split() == [
        KEY, _sha(b"tarball bytes"), COMMIT]


def test_cut_refuses_a_build_without_the_fixed_point_check(tmp_path, key_at_commit):
    assert _cut(tmp_path, _artifact(tmp_path, fixed_point=None)) == 2


def test_cut_refuses_bytes_that_do_not_match_the_descriptor(tmp_path, key_at_commit):
    assert _cut(tmp_path, _artifact(tmp_path, claimed=b"other bytes")) == 2


def test_cut_refuses_a_key_that_is_not_the_commits(tmp_path, key_at_commit):
    key_at_commit["key"] = "fedcba9876543210"
    assert _cut(tmp_path, _artifact(tmp_path)) == 2


def test_cut_never_rebinds_a_released_name(tmp_path, key_at_commit):
    descriptor = _artifact(tmp_path)
    assert _cut(tmp_path, descriptor) == 0
    before = (tmp_path / "seeds").read_text()
    assert _cut(tmp_path, descriptor) == 2
    assert (tmp_path / "seeds").read_text() == before


def test_cut_refuses_a_malformed_name(tmp_path, key_at_commit):
    registry = tmp_path / "seeds"
    registry.write_text(HEADER + "default auto\n")
    rc = release_cut.main(["cut", "v1", "--commit", COMMIT,
                           "--descriptor", str(_artifact(tmp_path)),
                           "--seeds", str(registry)])
    assert rc == 2


def test_default_pins_the_tree_to_a_release(tmp_path):
    registry = _released(tmp_path)
    assert release_cut.main(["default", "ritz1-v1", "--seeds", str(registry)]) == 0
    assert _resolver(registry, "default").stdout.strip() == "ritz1-v1"
    assert _resolver(registry, "check").returncode == 0


def test_default_refuses_an_unreleased_name(tmp_path):
    registry = _released(tmp_path)
    before = registry.read_text()
    assert release_cut.main(["default", "ritz1-v2", "--seeds", str(registry)]) == 2
    assert registry.read_text() == before


# --- release-seed-check.sh: the release tier's seeded build -----------------


def _checker(registry: Path, tmp_path: Path) -> subprocess.CompletedProcess:
    """Run the check with `make` replaced by a recorder."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "make.log"
    fake = bindir / "make"
    fake.write_text(f'#!/bin/bash\nprintf "%s\\n" "$* $RZ_TOOLCHAIN_TARBALL $RZ_TOOLCHAIN_SHA256" >> {log}\n')
    fake.chmod(0o755)
    return subprocess.run(
        ["bash", str(CHECKER)],
        env={"PATH": f"{bindir}:/usr/bin:/bin", "RZ_RELEASE_SEEDS": str(registry),
             "HOME": str(tmp_path), "RZ_RELEASE_TARBALL": str(tmp_path / "t.tar.gz")},
        capture_output=True, text=True, cwd=RITZ_DIR.parents[1])


def test_release_check_skips_a_tree_not_seeded_by_a_release(tmp_path):
    result = _checker(_released(tmp_path), tmp_path)
    assert result.returncode == 0
    assert "SKIP" in result.stdout
    assert not (tmp_path / "make.log").exists()


def test_release_check_builds_with_the_release_and_no_ritz0(tmp_path):
    result = _checker(_released(tmp_path, default="ritz1-v1"), tmp_path)
    assert result.returncode == 0, result.stderr
    make_args = (tmp_path / "make.log").read_text().split()
    assert f"SEED={KEY}" in make_args
    # A recipe that reaches for ritz0 runs `false` and fails the build.
    assert "RITZ0=false" in make_args
    assert "ritz1-bootstrap" in make_args
    # In a copy of the committed tree, never the checkout's own build/.
    tree = Path(make_args[make_args.index("-C") + 1])
    assert tree.name == "ritz" and RITZ_DIR not in (tree, *tree.parents)
    # The seed resolver verifies the pinned bytes, not a mirror's descriptor.
    assert make_args[-2:] == [str(tmp_path / "t.tar.gz"), _sha(b"compiler")]


# --- publish_release_seed.sh: the tag's upload --------------------------------

PUBLISHER = RITZ_DIR.parents[1] / ".github" / "scripts" / "publish_release_seed.sh"


def _publish(tmp_path: Path, descriptor: Path, key: str = KEY):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "gh.log"
    fake = bindir / "gh"
    fake.write_text(f'#!/bin/bash\nprintf "%s\\n" "$@" >> {log}\n')
    fake.chmod(0o755)
    result = subprocess.run(
        ["bash", str(PUBLISHER), "ritz1-v1", key, str(descriptor.parent)],
        env={"PATH": f"{bindir}:/usr/bin:/bin"}, capture_output=True, text=True)
    return result, (log.read_text().splitlines() if log.exists() else [])


def test_publish_uploads_a_checked_artifact_to_the_tag(tmp_path):
    descriptor = _artifact(tmp_path)
    result, gh = _publish(tmp_path, descriptor)
    assert result.returncode == 0, result.stderr
    assert gh[:4] == ["release", "create", "ritz1-v1", str(descriptor)]
    assert str(descriptor.with_suffix(".tar.gz")) in gh
    assert "--verify-tag" in gh


def _mislabelled(tmp_path: Path) -> Path:
    """toolchain-<KEY>.json whose body names another key."""
    descriptor = _artifact(tmp_path)
    body = json.loads(descriptor.read_text())
    body["key"] = "fedcba9876543210"
    descriptor.write_text(json.dumps(body))
    return descriptor


@pytest.mark.parametrize("make", [
    lambda tmp_path: _artifact(tmp_path, fixed_point=None),
    lambda tmp_path: _artifact(tmp_path, claimed=b"other bytes"),
    _mislabelled,
], ids=["no-fixed-point", "sha256", "key"])
def test_publish_refuses_and_uploads_nothing(tmp_path, make):
    result, gh = _publish(tmp_path, make(tmp_path))
    assert result.returncode == 2
    assert gh == []


# --- ritz1/Makefile: SEED=<release name> --------------------------------------


def _make_seed(tmp_path: Path, registry: Path, *args: str) -> list[str]:
    """What the ritz1 Makefile resolves SEED to, and the env it hands the
    seed resolver, with a stand-in resolver that records its environment.
    `make -n` parses (running the seed's `$(shell ...)`) and builds nothing:
    it prints the recipe `echo <mode> <seed>`."""
    fake = tmp_path / "seed-compiler"
    fake.write_text('#!/bin/bash\necho "$RZ_TOOLCHAIN_PIN_SHA256|$RZ_TOOLCHAIN_URL" '
                    f'> {tmp_path}/resolver.env\necho /bin/true\n')
    fake.chmod(0o755)
    result = subprocess.run(
        ["make", "-n", "-s", "-C", str(RITZ_DIR / "ritz1"),
         "--eval", "show-seed: ; @echo $(SEED_MODE) $(SEED)", "show-seed",
         # The checkout's own build may hold a pinned seed, which a
         # make given no SEED would take.
         f"SEED_COMPILER_SH={fake}", f"SEED_PIN_DIR={tmp_path}/no-pin", *args],
        env={"PATH": "/usr/bin:/bin", "RZ_RELEASE_SEEDS": str(registry),
             "HOME": str(tmp_path)},
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    env = tmp_path / "resolver.env"
    assert result.stdout.startswith("echo "), result.stdout
    return result.stdout.split()[1:] + (env.read_text().strip().split("|") if env.exists() else [])


def test_make_resolves_a_release_name_to_its_pinned_key(tmp_path):
    out = _make_seed(tmp_path, _released(tmp_path), "SEED=ritz1-v1")
    assert out == ["seed", KEY, _sha(b"compiler"),
                   "https://github.com/ritz-lang/rz/releases/download/ritz1-v1/"
                   "toolchain-{key}.json"]


def test_make_with_no_seed_uses_the_trees_default_release(tmp_path):
    out = _make_seed(tmp_path, _released(tmp_path, default="ritz1-v1"))
    assert out[:3] == ["seed", KEY, _sha(b"compiler")]


def test_make_passes_a_key_through_unpinned(tmp_path):
    out = _make_seed(tmp_path, _released(tmp_path), f"SEED={KEY}")
    assert out == ["seed", KEY, "", ""]


# --- scripts/toolchain-build.sh: CI's build step ------------------------------


def test_toolchain_build_seeds_a_release_tree_from_its_release(tmp_path):
    """A tree whose default seed is a release builds from that release, not
    from whatever toolchain was published last."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "make.log"
    (bindir / "make").write_text(f'#!/bin/bash\nprintf "%s\\n" "$*" >> {log}\n')
    (bindir / "make").chmod(0o755)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("RZ_TOOLCHAIN") and k != "SEED"}
    env.update(PATH=f"{bindir}:{env['PATH']}", RZ_RELEASE_SEEDS=str(
        _released(tmp_path, default="ritz1-v1")),
        RZ_TOOLCHAIN_CACHE=str(tmp_path / "cache"))
    result = subprocess.run(["bash", str(RITZ_DIR / "scripts" / "toolchain-build.sh")],
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "SEED=ritz1-v1" in log.read_text().split()
    assert "seed ritz1-v1" in result.stdout


# --- the seed a build asks for, and the base seed ----------------------------
#
# CI seeds its bootstrap from the newest published toolchain.  A gate host
# with nothing published seeds from ritz0, which cannot tell whether ritz1's
# source still compiles under the ritz1 before it; RZ_TOOLCHAIN_SEED_BASE
# makes it build the base's ritz1 and seed from that, as CI will.

FAKE_MAKE = """#!/bin/bash
printf '%s|%s\\n' "$*" "${RZ_SEED_COMPILER:-}" >> "$FAKE_MAKE_LOG"
[[ -n "${FAKE_MAKE_FAIL:-}" && "$*" == *SEED=ritz0* ]] && exit 7
[[ "$*" == *ritz1-bootstrap* ]] && echo "=== Linking self-hosted ritz1 ==="
if [[ "$1" == -C && "$2" == "$TMPDIR"/* && "$*" == *SEED=ritz0* ]]; then
    mkdir -p "$2/ritz1/build"
    printf 'base ritz1\\n' > "$2/ritz1/build/ritz1"
    chmod +x "$2/ritz1/build/ritz1"
fi
exit 0
"""


def _fake_make(tmp_path: Path) -> Path:
    """A bin dir whose `make` only logs `args|RZ_SEED_COMPILER` to $FAKE_MAKE_LOG."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    (bindir / "make").write_text(FAKE_MAKE)
    (bindir / "make").chmod(0o755)
    return bindir


def _toolchain_build(tmp_path: Path, **extra: str) -> tuple[subprocess.CompletedProcess, list[str]]:
    """Run toolchain-build.sh with a make that only logs `args|RZ_SEED_COMPILER`."""
    bindir = _fake_make(tmp_path)
    log = tmp_path / "make.log"
    log.unlink(missing_ok=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("RZ_TOOLCHAIN") and k not in ("SEED", "RZ_SEED_COMPILER")}
    env.update(PATH=f"{bindir}:{env['PATH']}", FAKE_MAKE_LOG=str(log),
               RZ_RELEASE_SEEDS=str(_released(tmp_path)),
               RZ_TOOLCHAIN_CACHE=str(tmp_path / "cache"),
               RZ_BASE_SEED_CACHE=str(tmp_path / "base-seeds"), TMPDIR=str(tmp_path))
    env.update(extra)
    result = subprocess.run(["bash", str(RITZ_DIR / "scripts" / "toolchain-build.sh")],
                            env=env, capture_output=True, text=True)
    calls = log.read_text().splitlines() if log.exists() else []
    return result, calls


def _published_toolchain(tmp_path: Path, key: str) -> None:
    """A toolchain-<key> as seed-compiler.sh finds it in the cache."""
    compiler = tmp_path / "cache" / key / "rz" / "projects" / "ritz" / "ritz1" / "build" / "ritz1"
    compiler.parent.mkdir(parents=True)
    compiler.write_text("published ritz1\n")
    compiler.chmod(0o755)


def _base_key() -> str:
    return subprocess.run(
        [sys.executable, str(TOOLS_DIR / "builder_src_key.py"), "--toolchain", "HEAD"],
        capture_output=True, text=True, check=True, cwd=RITZ_DIR).stdout.strip()


def test_toolchain_build_takes_rz_toolchain_seed_ritz0_over_a_published_one(tmp_path):
    """TOOLCHAIN.md's recovery: RZ_TOOLCHAIN_SEED=ritz0 ignores what is published."""
    _published_toolchain(tmp_path, KEY)
    result, calls = _toolchain_build(tmp_path, RZ_TOOLCHAIN_SEED="ritz0")
    assert result.returncode == 0, result.stderr
    assert "seed ritz0" in result.stdout
    assert calls == ["-C projects/ritz ritz1-bootstrap SEED=ritz0|"]


def test_toolchain_build_takes_rz_toolchain_seed_key(tmp_path):
    _published_toolchain(tmp_path, "fedcba9876543210")
    _published_toolchain(tmp_path, KEY)
    result, calls = _toolchain_build(tmp_path, RZ_TOOLCHAIN_SEED="fedcba9876543210")
    assert result.returncode == 0, result.stderr
    # A job handed the build has no cache to resolve the key from: the
    # build keeps its seed, or that job's make rebuilds ritz1 with ritz0.
    assert calls == ["-C projects/ritz ritz1-bootstrap SEED=fedcba9876543210|",
                     "-s -C projects/ritz/ritz1 pin-seed SEED=fedcba9876543210|"]


def test_toolchain_build_seeds_from_the_base_when_nothing_is_published(tmp_path):
    result, calls = _toolchain_build(tmp_path, RZ_TOOLCHAIN_SEED_BASE="HEAD")
    assert result.returncode == 0, result.stderr
    key = _base_key()
    compiler = tmp_path / "base-seeds" / key / "ritz1"
    assert compiler.read_text() == "base ritz1\n"
    assert len(calls) == 3, calls
    base_args, _ = calls[0].split("|")
    assert base_args.endswith("/projects/ritz ritz1-bootstrap SEED=ritz0")
    assert calls[1] == f"-C projects/ritz ritz1-bootstrap SEED={key}|{compiler}"
    # No other checkout resolves a base seed: the build keeps it.
    assert calls[2] == f"-s -C projects/ritz/ritz1 pin-seed SEED={key}|{compiler}"
    assert f"seed {key}" in result.stdout
    # Its own ritz1 is offered as HEAD's base seed: HEAD is the base here,
    # so the one built from ritz0 stays; a tree with edits offers none.
    assert (f"base-seed: {key} is already kept" in result.stderr
            or "the tree has edits; HEAD's ritz1 is not kept" in result.stderr), result.stderr
    worktrees = subprocess.run(["git", "worktree", "list"], capture_output=True,
                               text=True, cwd=RITZ_DIR).stdout
    assert base_args.split()[1].removesuffix("/projects/ritz") not in worktrees


def test_toolchain_build_base_seed_is_not_a_second_gate_build(tmp_path):
    """ci_local counts ritz1 links in the toolchain job's log; the base seed's
    build is labelled, so only this commit's own link counts."""
    import ci_local
    result, _ = _toolchain_build(tmp_path, RZ_TOOLCHAIN_SEED_BASE="HEAD")
    assert result.returncode == 0, result.stderr
    log = result.stdout + result.stderr
    assert "[base seed] === Linking self-hosted ritz1 ===" in log
    assert ci_local.compiler_builds(ci_local.TOOLCHAIN_JOB, log) == []


def test_toolchain_build_reuses_a_built_base_seed(tmp_path):
    _toolchain_build(tmp_path, RZ_TOOLCHAIN_SEED_BASE="HEAD")
    result, calls = _toolchain_build(tmp_path, RZ_TOOLCHAIN_SEED_BASE="HEAD")
    assert result.returncode == 0, result.stderr
    assert [c.split("|")[0] for c in calls] == [
        f"-C projects/ritz ritz1-bootstrap SEED={_base_key()}",
        f"-s -C projects/ritz/ritz1 pin-seed SEED={_base_key()}"]


def test_toolchain_build_prefers_a_published_seed_to_the_base(tmp_path):
    """CI's order: what is published seeds; the base is only for a host with none."""
    _published_toolchain(tmp_path, KEY)
    result, calls = _toolchain_build(tmp_path, RZ_TOOLCHAIN_SEED_BASE="HEAD")
    assert result.returncode == 0, result.stderr
    assert [c.split("|")[0] for c in calls] == [
        f"-C projects/ritz ritz1-bootstrap SEED={KEY}",
        f"-s -C projects/ritz/ritz1 pin-seed SEED={KEY}"]


def test_base_seed_keeps_a_gates_ritz1_for_the_next_train(tmp_path):
    """A gate's ritz1 is kept as its commit's base seed, so the gate whose
    base that commit becomes finds it built.  A kept seed is never replaced,
    and one that is there needs no build."""
    script = RITZ_DIR / "scripts" / "base-seed.sh"
    built = tmp_path / "ritz1"
    built.write_text("gate ritz1\n")
    built.chmod(0o755)
    log = tmp_path / "make.log"
    env = {**os.environ, "PATH": f"{_fake_make(tmp_path)}:{os.environ['PATH']}",
           "FAKE_MAKE_LOG": str(log), "TMPDIR": str(tmp_path),
           "RZ_BASE_SEED_CACHE": str(tmp_path / "base-seeds")}
    keep = subprocess.run(["bash", str(script), "--keep", "HEAD", str(built)],
                          env=env, capture_output=True, text=True, cwd=RITZ_DIR, check=False)
    assert keep.returncode == 0, keep.stderr
    kept = tmp_path / "base-seeds" / _base_key() / "ritz1"
    assert kept.read_text() == "gate ritz1\n"
    built.write_text("another ritz1\n")
    again = subprocess.run(["bash", str(script), "--keep", "HEAD", str(built)],
                           env=env, capture_output=True, text=True, cwd=RITZ_DIR, check=False)
    assert again.returncode == 0, again.stderr
    assert kept.read_text() == "gate ritz1\n"
    found = subprocess.run(["bash", str(script), "HEAD"],
                           env=env, capture_output=True, text=True, cwd=RITZ_DIR, check=False)
    assert found.stdout.split() == [_base_key(), str(kept)], found.stderr
    assert not log.exists(), log.read_text()


def test_toolchain_build_fails_when_the_base_seed_does_not_build(tmp_path):
    """No quiet ritz0 fallback: that is the path that hid #6700."""
    result, calls = _toolchain_build(tmp_path, RZ_TOOLCHAIN_SEED_BASE="HEAD", FAKE_MAKE_FAIL="1")
    assert result.returncode != 0
    assert len(calls) == 1, calls
    assert not (tmp_path / "base-seeds" / _base_key() / "ritz1").exists()
