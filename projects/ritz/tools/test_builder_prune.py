"""Gate hosts must not leak builder images or Docker volumes (AGAST #5035).

Each gate's build-all and bootstrap jobs run projects/builder/resolve_image.sh,
which pulls or builds `rz-builder:src-<key>`: one ~500 MB image per compiler
key, about one an hour on a busy host, and nothing removed them (bangerang
filled up with 17).  resolve_image.sh now stamps the key it resolved and runs
projects/builder/prune_images.py, which keeps the newest RZ_BUILDER_KEEP (2)
by last use and removes only other `rz-builder:src-<16 hex>` tags.

The second half is static: every `docker run` the gate reaches carries `--rm`
and mounts only host paths, so no container or anonymous volume outlives a
run, and the builder Dockerfile declares no VOLUME.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BUILDER = ROOT / "projects" / "builder"
PRUNE = BUILDER / "prune_images.py"
RESOLVE = BUILDER / "resolve_image.sh"


def _prune_module():
    spec = importlib.util.spec_from_file_location("prune_images", PRUNE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


KEY = "{:016x}"
HOUR = 3600.0
NOW = 1_000_000.0


def _img(n: int, age_h: float) -> tuple[str, float]:
    return (f"rz-builder:src-{KEY.format(n)}", NOW - age_h * HOUR)


# --- the plan: a pure function over a `docker image ls` listing -------------


@pytest.mark.unit
def test_plan_keeps_newest_two_and_removes_the_rest():
    m = _prune_module()
    images = [_img(1, 9), _img(2, 1), _img(3, 5), _img(4, 3)]
    got = m.plan(images, used={}, keep=2, protect=set(), now=NOW, grace=0)
    assert sorted(got) == [
        f"rz-builder:src-{KEY.format(1)}",
        f"rz-builder:src-{KEY.format(3)}",
    ]


@pytest.mark.unit
def test_plan_ranks_by_last_use_over_creation():
    """An old image a gate resolved a minute ago is the newest in use."""
    m = _prune_module()
    old, mid, new = _img(1, 9), _img(2, 5), _img(3, 1)
    used = {old[0]: NOW - 60}
    got = m.plan([old, mid, new], used=used, keep=2, protect=set(), now=NOW, grace=0)
    assert got == [mid[0]]


@pytest.mark.unit
def test_plan_never_removes_the_protected_image():
    """It counts toward the two kept: the host ends with at most two."""
    m = _prune_module()
    images = [_img(1, 9), _img(2, 1), _img(3, 2)]
    got = m.plan(images, used={}, keep=2, protect={images[0][0]}, now=NOW, grace=0)
    assert got == [images[2][0]]


@pytest.mark.unit
def test_plan_keeps_the_protected_image_even_at_keep_zero():
    m = _prune_module()
    images = [_img(1, 9), _img(2, 1)]
    assert m.plan(
        images, used={}, keep=0, protect={images[0][0]}, now=NOW, grace=0
    ) == [images[1][0]]


@pytest.mark.unit
def test_plan_spares_images_used_within_the_grace():
    """A concurrent gate on another key resolved its image minutes ago and
    has not run it yet: removing it would fail that gate."""
    m = _prune_module()
    images = [_img(1, 9), _img(2, 1), _img(3, 2), _img(4, 0.5)]
    got = m.plan(images, used={}, keep=1, protect=set(), now=NOW, grace=1.5 * HOUR)
    assert sorted(got) == [images[0][0], images[2][0]]


@pytest.mark.unit
@pytest.mark.parametrize(
    "ref",
    [
        "rz-builder:ci",
        "rz-builder:0123456789ab-0123456789ab",  # test.sh's tag
        "rz-builder-bootstrap:src-0123456789abcdef",
        "ghcr.io/ritz-lang/rz-builder:src-0123456789abcdef",
        "someone/rz-builder:src-0123456789abcdef",
        "rz-builder:src-0123456789abcdeg",
        "rz-builder:src-0123456789abcdef0",
        "debian:trixie-slim",
        "<none>:<none>",
    ],
)
def test_plan_touches_only_rz_builder_src_tags(ref):
    m = _prune_module()
    images = [(ref, NOW - 99 * HOUR), _img(1, 1), _img(2, 2)]
    assert m.plan(images, used={}, keep=2, protect=set(), now=NOW, grace=0) == []


@pytest.mark.unit
def test_parse_listing_reads_docker_image_ls_format():
    """`docker image ls --format '{{.Repository}}:{{.Tag}}\\t{{.CreatedAt}}'`."""
    m = _prune_module()
    text = (
        "rz-builder:src-d3a9fef572de9fcf\t2026-11-28 14:39:00 -0800 PST\n"
        "debian:trixie-slim\t2026-11-23 01:00:00 +0000 UTC\n"
        "\n"
    )
    got = m.parse_listing(text)
    assert got[0][0] == "rz-builder:src-d3a9fef572de9fcf"
    assert got[0][1] - got[1][1] == pytest.approx(5 * 24 * HOUR + 21 * HOUR + 39 * 60)
    assert len(got) == 2


# --- end to end: resolve_image.sh against a fake docker ---------------------

FAKE_DOCKER = r"""#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_DOCKER_LOG"
case "$1" in
    info) exit 0 ;;
    image)
        case "$2" in
            inspect) grep -qxF "$3" "$FAKE_DOCKER_HAVE" && exit 0; exit 1 ;;
            ls) cat "$FAKE_DOCKER_LS" || exit 1; exit 0 ;;
            rm) exit 0 ;;
        esac ;;
    pull) [[ ${FAKE_DOCKER_PULL:-0} == 1 ]] && exit 0; exit 1 ;;
    run) echo "0000  projects/ritz/ritz1/build/ritz1_selfhosted" ;;
    build) cat >/dev/null; [[ " $* " == *" --target bootstrap "* ]] || exit "${FAKE_DOCKER_BUILD_RC:-0}" ;;
esac
exit 0
"""

LISTING = (
    "rz-builder:src-00000000000000a1\t2026-11-28 01:00:00 +0000 UTC\n"
    "rz-builder:src-00000000000000a2\t2026-11-28 02:00:00 +0000 UTC\n"
    "rz-builder:src-00000000000000a3\t2026-11-28 03:00:00 +0000 UTC\n"
    "rz-builder:ci\t2026-11-27 01:00:00 +0000 UTC\n"
    "debian:trixie-slim\t2026-11-20 01:00:00 +0000 UTC\n"
)


def _resolve(
    tmp_path: Path, have_key: bool, **extra: str
) -> tuple[subprocess.CompletedProcess, list[str], str]:
    k = subprocess.run(
        ["python3", str(HERE / "builder_src_key.py"), "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert k.returncode == 0, k.stderr
    key = k.stdout.strip()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(FAKE_DOCKER)
    (bin_dir / "docker").chmod(0o755)
    have = tmp_path / "have"
    have.write_text(f"rz-builder:src-{key}\n" if have_key else "")
    ls = tmp_path / "ls"
    ls.write_text(LISTING + f"rz-builder:src-{key}\t2026-11-20 00:00:00 +0000 UTC\n")
    log = tmp_path / "docker.log"
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("RZ_BUILDER", "RITZ1_JOBS"))
    }
    env.update(
        PATH=f"{bin_dir}:{env['PATH']}",
        FAKE_DOCKER_LOG=str(log),
        FAKE_DOCKER_HAVE=str(have),
        FAKE_DOCKER_LS=str(ls),
        RZ_BUILDER_STATE=str(tmp_path / "state"),
        RZ_BUILDER_NO_PULL="1",
        RZ_BUILDER_PRUNE_GRACE="0",
    )
    env.update(extra)
    r = subprocess.run(
        ["bash", str(RESOLVE)],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        cwd=ROOT,
    )
    lines = log.read_text().splitlines() if log.exists() else []
    return r, lines, key


def _removed(lines: list[str]) -> list[str]:
    return [ln.split()[-1] for ln in lines if ln.startswith("docker image rm ")]


@pytest.mark.integration
def test_resolve_hit_prunes_to_the_newest_two_and_keeps_its_own(tmp_path):
    """The resolved key's image is the oldest by creation, but it was just
    used, so it and the newest other (a3) stay."""
    r, lines, key = _resolve(tmp_path, have_key=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"rz-builder:src-{key}"
    assert sorted(_removed(lines)) == [
        "rz-builder:src-00000000000000a1",
        "rz-builder:src-00000000000000a2",
    ]
    assert (tmp_path / "state" / "used" / key).is_file()


@pytest.mark.integration
def test_resolve_keep_is_configurable(tmp_path):
    r, lines, _ = _resolve(tmp_path, have_key=True, RZ_BUILDER_KEEP="4")
    assert r.returncode == 0, r.stderr
    assert _removed(lines) == []


@pytest.mark.integration
def test_resolve_build_prunes_and_drops_the_bootstrap_image(tmp_path):
    r, lines, key = _resolve(tmp_path, have_key=False)
    assert r.returncode == 0, r.stderr
    removed = _removed(lines)
    assert f"rz-builder-bootstrap:src-{key}" in removed
    assert "rz-builder:src-00000000000000a1" in removed
    assert f"rz-builder:src-{key}" not in removed


@pytest.mark.integration
def test_resolve_failed_build_still_drops_the_bootstrap_image(tmp_path):
    r, lines, key = _resolve(tmp_path, have_key=False, FAKE_DOCKER_BUILD_RC="1")
    assert r.returncode == 1, r.stderr
    assert f"rz-builder-bootstrap:src-{key}" in _removed(lines)


@pytest.mark.integration
def test_resolve_pull_untags_the_registry_ref(tmp_path):
    r, lines, key = _resolve(
        tmp_path, have_key=False, RZ_BUILDER_NO_PULL="0", FAKE_DOCKER_PULL="1"
    )
    assert r.returncode == 0, r.stderr
    assert f"ghcr.io/ritz-lang/rz-builder:src-{key}" in _removed(lines)
    assert f"rz-builder:src-{key}" not in _removed(lines)


@pytest.mark.integration
def test_resolve_explicit_image_prunes_nothing(tmp_path):
    r, lines, _ = _resolve(tmp_path, have_key=True, RZ_BUILDER_IMAGE="mine:1")
    assert r.returncode == 0 and r.stdout.strip() == "mine:1"
    assert lines == []


@pytest.mark.integration
def test_resolve_survives_a_failing_prune(tmp_path):
    """Pruning is housekeeping: a docker error there must not fail the gate."""
    r, _, key = _resolve(
        tmp_path, have_key=True, FAKE_DOCKER_LS=str(tmp_path / "missing")
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"rz-builder:src-{key}"


@pytest.mark.integration
def test_resolve_survives_a_crashing_prune(tmp_path):
    r, _, key = _resolve(tmp_path, have_key=True, RZ_BUILDER_KEEP="bogus")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"rz-builder:src-{key}"


# --- static: the gate's docker invocations leave nothing behind ------------

GATE_SCRIPTS = [
    BUILDER / "resolve_image.sh",
    BUILDER / "test.sh",
    BUILDER / "accept.sh",
    ROOT / ".github" / "scripts" / "run_builder_package.sh",
    ROOT / ".github" / "workflows" / "main.yml",
]


def _logical_lines(path: Path) -> list[str]:
    out, cur = [], ""
    for raw in path.read_text().splitlines():
        line = raw.rstrip()
        if line.lstrip().startswith("#"):
            continue
        if line.endswith("\\"):
            cur += line[:-1] + " "
            continue
        out.append(cur + line)
        cur = ""
    return out


def _docker_runs(path: Path) -> list[str]:
    return [
        ln[ln.index("docker run") :]
        for ln in _logical_lines(path)
        if re.search(r"\bdocker run\b", ln)
    ]


@pytest.mark.unit
@pytest.mark.parametrize("path", GATE_SCRIPTS, ids=lambda p: p.name)
def test_gate_docker_runs_carry_rm(path):
    runs = _docker_runs(path)
    assert runs, f"{path}: no docker run found; drop it from GATE_SCRIPTS"
    assert [r for r in runs if "--rm" not in r.split()] == []


@pytest.mark.unit
@pytest.mark.parametrize("path", GATE_SCRIPTS, ids=lambda p: p.name)
def test_gate_docker_mounts_are_host_paths(path):
    """`-v /dest` alone is an anonymous volume; only `-v <host>:<dest>`."""
    lines = [
        ln for ln in _logical_lines(path) if re.search(r"\bdocker run\b|args\+=\(", ln)
    ]
    bad = []
    for ln in lines:
        for q, bare in re.findall(r'(?:^|\s|\()-v\s+(?:"([^"]*)"|(\S+))', ln):
            if ":" not in (q or bare):
                bad.append(ln.strip())
        if re.search(r"--mount\b|--volume\b", ln):
            bad.append(ln.strip())
    assert bad == []


@pytest.mark.unit
def test_builder_dockerfile_declares_no_volume():
    df = (BUILDER / "Dockerfile").read_text()
    assert not re.search(r"^\s*VOLUME\b", df, re.MULTILINE)


@pytest.mark.unit
def test_static_check_catches_a_missing_rm_and_an_anonymous_volume(tmp_path):
    """The two checks above are not vacuous."""
    p = tmp_path / "x.sh"
    p.write_text('docker run --network=none \\\n    -v "/data" img\n')
    assert [r for r in _docker_runs(p) if "--rm" not in r.split()]
    ln = _logical_lines(p)[0]
    assert any(
        ":" not in (q or b)
        for q, b in re.findall(r'(?:^|\s|\()-v\s+(?:"([^"]*)"|(\S+))', ln)
    )
