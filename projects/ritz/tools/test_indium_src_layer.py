"""The Indium image's `src` layer: the monorepo at /src/rz (DISTRIBUTION.md §6).

`projects/indium/tools/src_layer.py` stages every git-tracked file at its
repository path, applies `projects/indium/src.exclude`, checks the staged
tree with `rz list`, writes MANIFEST.sha256 and SOURCE_COMMIT, and packs the
tree as a tar segment keyed on its contents. `/share/ritzlib` in that segment
is hard links to the same bytes. `mkinitramfs.py --layer` appends a segment
to the image, and `mkuefi.py` sizes the boot volume from what it holds.

Each test builds a small git repository in tmp_path; `rz list` runs in it
as rz0's (RZ_IMPL=rz0, see `lists_with_rz0`), the reference rz's parity
harness (projects/rz/test) holds the native rz to. The native one would be
built first: on a fresh checkout ~450 CPU-s of package build, which no
tools/ test may run (AGAST #5098).
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

# Each test runs git, rz or the image tools as subprocesses.
pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[3]
SRC_LAYER = REPO / "projects/indium/tools/src_layer.py"
MKINITRAMFS = REPO / "projects/harland/tools/mkinitramfs.py"
MKUEFI = REPO / "projects/indium/tools/mkuefi.py"
SELFHOST_SRC = REPO / "projects/harland/tools/selfhost_src.py"
INDIUM_MAKEFILE = REPO / "projects/indium/Makefile"

WORKSPACE = """\
[workspace]
name = "tiny"
version = "0.1.0"
members = ["projects/*"]

[workspace.exclude]
"projects/skip" = "not part of the sweep"
"""


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def lists_with_rz0(monkeypatch):
    """Every `rz list` here, in process or in a src_layer.py child, is rz0's."""
    monkeypatch.setenv("RZ_IMPL", "rz0")


@pytest.fixture(scope="module")
def src_layer():
    return _load(SRC_LAYER, "indium_src_layer_under_test")


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          capture_output=True, text=True).stdout


def _package(root: Path, rel: str, name: str) -> None:
    d = root / rel
    (d / "src").mkdir(parents=True)
    (d / "ritz.toml").write_text(
        f'[package]\nname = "{name}"\nversion = "0.1.0"\n'
        f'description = "{name} package"\n')
    (d / "src" / "main.ritz").write_text(f"# {name}\n")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A tracked workspace: two packages, an excluded one, a ritzlib, a file
    symlink, a directory symlink, plus untracked and ignored files."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    (root / "rz.toml").write_text(WORKSPACE)
    _package(root, "projects/alpha", "alpha")
    _package(root, "projects/beta", "beta")
    _package(root, "projects/skip", "skip")
    _package(root, "projects/ritz", "ritz")
    lib = root / "projects/ritz/ritzlib"
    (lib / "fmt").mkdir(parents=True)
    (lib / "sys.ritz").write_text("pub fn f()\n")
    (lib / "fmt" / "digits.ritz").write_text("pub fn g()\n")
    (root / "projects/alpha/docs").mkdir()
    (root / "projects/alpha/docs/big.txt").write_text("x" * 5000)
    os.symlink("main.ritz", root / "projects/alpha/src/alias.ritz")
    os.symlink("ritz/ritzlib", root / "projects/lib-link")
    (root / ".gitignore").write_text("build/\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "init")
    (root / "projects/alpha/build").mkdir()
    (root / "projects/alpha/build/alpha.o").write_bytes(b"OBJ")
    (root / "notes.txt").write_text("untracked\n")
    return root


def _stage(src_layer, repo: Path, out: Path, exclude: str = "") -> object:
    ex = out.parent / f"{out.name}.exclude"
    ex.write_text(exclude)
    return src_layer.stage(repo, out, ex)


def _shipped(out: Path) -> Path:
    """The layer's /src/rz, extracted from OUT/src.tar: what the guest gets."""
    dest = out.parent / f"{out.name}.shipped"
    with tarfile.open(out / "src.tar") as t:
        t.extractall(dest, filter="data")
    return dest / "src/rz"


def _members(tar_path: Path) -> dict[str, tarfile.TarInfo]:
    with tarfile.open(tar_path) as t:
        return {m.name: m for m in t.getmembers()}


# --- what ships ---------------------------------------------------------

def test_rz_impl_rz0_lists_with_rz0_and_builds_no_rz(src_layer, repo, tmp_path, monkeypatch):
    """RZ_IMPL=rz0, ./rz's own override, reaches the check: `rz list` is
    rz0's (the parity reference) with RZ_ROOT naming the tree, and no rz is
    built for it, as a cold one is ~450 CPU-s of package build (AGAST #5098).
    It still tells a staged tree that drops a package from one that does not."""
    monkeypatch.setenv("RZ_IMPL", "rz0")

    def no_build():
        raise AssertionError("src_layer built rz under RZ_IMPL=rz0")
    monkeypatch.setattr(src_layer, "_ensure_rz", no_build)
    monkeypatch.setattr(src_layer, "RZ", tmp_path / "no-such-rz")
    _stage(src_layer, repo, tmp_path / "out")
    assert (_shipped(tmp_path / "out") / "projects/alpha/src/main.ritz").is_file()
    with pytest.raises(src_layer.StageError, match="lacks:(.|\n)*beta"):
        _stage(src_layer, repo, tmp_path / "out2", exclude="projects/beta/\n")


def test_stage_ships_tracked_files_at_their_repo_paths(src_layer, repo, tmp_path):
    out = tmp_path / "out"
    _stage(src_layer, repo, out)
    tree = _shipped(out)
    assert (tree / "projects/alpha/src/main.ritz").read_text() == "# alpha\n"
    assert (tree / "projects/ritz/ritzlib/fmt/digits.ritz").is_file()
    assert (tree / ".gitignore").is_file()
    # Untracked, ignored and git's own files are out by construction.
    assert not (tree / "notes.txt").exists()
    assert not (tree / "projects/alpha/build").exists()
    assert not (tree / ".git").exists()


def test_stage_ships_the_real_workspace_file(src_layer, repo, tmp_path):
    out = tmp_path / "out"
    _stage(src_layer, repo, out)
    assert (_shipped(out) / "rz.toml").read_bytes() == (repo / "rz.toml").read_bytes()


def test_stage_writes_a_manifest_selfhost_check_accepts(src_layer, repo, tmp_path):
    out = tmp_path / "out"
    _stage(src_layer, repo, out)
    tree = _shipped(out)
    lines = (tree / "MANIFEST.sha256").read_text().splitlines()
    rels = [line[66:] for line in lines]
    assert rels == sorted(rels)
    assert "rz.toml" in rels and "projects/alpha/src/main.ritz" in rels
    assert "MANIFEST.sha256" not in rels
    # src_check on the guest reads the format selfhost_src.py check reads.
    r = subprocess.run([sys.executable, str(SELFHOST_SRC), "check", str(tree)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert f"OK {len(lines)} files" in r.stdout


def test_stage_records_the_commit_and_a_clean_tree(src_layer, repo, tmp_path):
    out = tmp_path / "out"
    _stage(src_layer, repo, out)
    head = _git(repo, "rev-parse", "HEAD").strip()
    text = (_shipped(out) / "SOURCE_COMMIT").read_text()
    toolchain = src_layer._builder_src_key().toolchain_key(repo, head)
    assert len(toolchain) == 16
    assert text == f"commit {head}\ndirty no\ncount 1\ntoolchain {toolchain}\n"


def test_stage_records_a_dirty_tree_with_its_work_tree_bytes(src_layer, repo, tmp_path):
    (repo / "projects/beta/src/main.ritz").write_text("# edited\n")
    out = tmp_path / "out"
    _stage(src_layer, repo, out)
    tree = _shipped(out)
    assert "\ndirty yes\n" in (tree / "SOURCE_COMMIT").read_text()
    assert (tree / "projects/beta/src/main.ritz").read_text() == "# edited\n"


def test_stage_links_a_file_symlink_and_drops_a_directory_one(src_layer, repo, tmp_path):
    out = tmp_path / "out"
    layer = _stage(src_layer, repo, out)
    members = _members(layer.tar)
    alias = members["./src/rz/projects/alpha/src/alias.ritz"]
    assert alias.islnk()
    assert alias.linkname == "./src/rz/projects/alpha/src/main.ritz"
    # The guest has no symlinks; the directory's target ships at its own path.
    assert not any(n.startswith("./src/rz/projects/lib-link") for n in members)


def test_stage_leaves_no_second_source_tree(src_layer, repo, tmp_path):
    """Only the tar and its key stay: a staged copy of the sources would be
    walked by every tool that globs the tree for `.ritz`."""
    out = tmp_path / "out"
    _stage(src_layer, repo, out)
    assert sorted(p.name for p in out.iterdir()) == ["src.key", "src.tar"]
    assert _stage(src_layer, repo, out).reused


# --- src.exclude and the rz.toml guard ---------------------------------

def test_exclude_removes_matching_paths(src_layer, repo, tmp_path):
    out = tmp_path / "out"
    _stage(src_layer, repo, out,
           "# docs are not build inputs\n\nprojects/alpha/docs/\n*.gitignore\n")
    tree = _shipped(out)
    assert not (tree / "projects/alpha/docs").exists()
    assert not (tree / ".gitignore").exists()
    assert (tree / "projects/alpha/src/main.ritz").is_file()
    manifest = (tree / "MANIFEST.sha256").read_text()
    assert "projects/alpha/docs/big.txt" not in manifest


def test_exclude_may_not_remove_a_workspace_member(src_layer, repo, tmp_path):
    with pytest.raises(src_layer.StageError, match="rz list"):
        _stage(src_layer, repo, tmp_path / "out", "projects/beta/\n")


def test_exclude_may_not_remove_a_workspace_exclude_entry(src_layer, repo, tmp_path):
    # rz refuses an exclude entry that matches no package.
    with pytest.raises(src_layer.StageError, match="rz list"):
        _stage(src_layer, repo, tmp_path / "out", "projects/skip/\n")


def test_exclude_may_not_remove_the_workspace_file(src_layer, repo, tmp_path):
    with pytest.raises(src_layer.StageError, match="rz.toml"):
        _stage(src_layer, repo, tmp_path / "out", "rz.toml\n")


# --- the layer tar and its key -----------------------------------------

def test_layer_holds_the_tree_under_src_rz_dirs_first(src_layer, repo, tmp_path):
    layer = _stage(src_layer, repo, tmp_path / "out")
    with tarfile.open(layer.tar) as t:
        members = t.getmembers()
    names = [m.name for m in members]
    assert names[:2] == ["./src", "./src/rz"]
    seen_dirs = set()
    for m in members:
        parent = m.name.rsplit("/", 1)[0]
        if parent != ".":
            assert parent in seen_dirs, f"{m.name} before its directory"
        if m.isdir():
            seen_dirs.add(m.name)
    assert "./src/rz/MANIFEST.sha256" in names
    assert "./src/rz/SOURCE_COMMIT" in names
    assert all(m.mtime == 0 and m.uid == 0 and m.gid == 0 for m in members)


def test_layer_share_ritzlib_is_hard_links_to_the_src_copy(src_layer, repo, tmp_path):
    layer = _stage(src_layer, repo, tmp_path / "out")
    members = _members(layer.tar)
    assert members["./share"].isdir() and members["./share/ritzlib"].isdir()
    assert members["./share/ritzlib/fmt"].isdir()
    for rel in ("sys.ritz", "fmt/digits.ritz"):
        link = members[f"./share/ritzlib/{rel}"]
        assert link.islnk(), rel
        assert link.linkname == f"./src/rz/projects/ritz/ritzlib/{rel}"
        assert link.size == 0
    with tarfile.open(layer.tar) as t:
        assert t.extractfile("./share/ritzlib/sys.ritz").read() == b"pub fn f()\n"


def test_layer_is_reproducible(src_layer, repo, tmp_path):
    a = _stage(src_layer, repo, tmp_path / "a")
    b = _stage(src_layer, repo, tmp_path / "b")
    assert a.key == b.key
    assert a.tar.read_bytes() == b.tar.read_bytes()


def test_layer_is_reused_while_its_key_holds(src_layer, repo, tmp_path):
    out = tmp_path / "out"
    first = _stage(src_layer, repo, out)
    stamp = first.tar.stat().st_mtime_ns
    again = _stage(src_layer, repo, out)
    assert again.reused and again.key == first.key
    assert again.tar.stat().st_mtime_ns == stamp
    assert (out / "src.key").read_text().strip() == first.key


def test_layer_key_follows_content_and_exclusions(src_layer, repo, tmp_path):
    out = tmp_path / "out"
    base = _stage(src_layer, repo, out).key
    (repo / "projects/alpha/src/main.ritz").write_text("# changed\n")
    edited = _stage(src_layer, repo, out)
    assert not edited.reused and edited.key != base
    excluded = _stage(src_layer, repo, out, "projects/alpha/docs/\n")
    assert excluded.key != edited.key


def test_cli_stage_prints_the_layer_and_its_size(repo, tmp_path):
    out = tmp_path / "out"
    ex = tmp_path / "empty.exclude"
    ex.write_text("")
    r = subprocess.run([sys.executable, str(SRC_LAYER), "stage", "--root", str(repo),
                        "--out", str(out), "--exclude", str(ex)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "src layer:" in r.stdout and "files" in r.stdout
    assert (out / "src.tar").is_file()
    r = subprocess.run([sys.executable, str(SRC_LAYER), "stage", "--root", str(repo),
                        "--out", str(out), "--exclude", str(ex)],
                       capture_output=True, text=True)
    assert r.returncode == 0 and "reused" in r.stdout, r.stdout


def test_cli_stage_refuses_an_exclusion_that_drops_a_package(repo, tmp_path):
    ex = tmp_path / "bad.exclude"
    ex.write_text("projects/alpha/\n")
    r = subprocess.run([sys.executable, str(SRC_LAYER), "stage", "--root", str(repo),
                        "--out", str(tmp_path / "out"), "--exclude", str(ex)],
                       capture_output=True, text=True)
    assert r.returncode == 3, r.stdout + r.stderr
    assert "rz list" in r.stderr


def test_the_shipped_layer_leaves_out_no_tracked_file():
    """docs/DISTRIBUTION.md section 6.5: programs open files at their
    /src/rz paths (/bin/panda its assets), so an entry in src.exclude breaks
    the program and not the build."""
    src_layer = _load(SRC_LAYER, "indium_src_layer_whole")
    patterns = src_layer.read_exclude(REPO / "projects/indium/src.exclude")
    everything = {f.rel for f in src_layer.tracked(REPO, [])}
    shipped = {f.rel for f in src_layer.tracked(REPO, patterns)}
    assert sorted(everything - shipped) == []
    panda = (REPO / "projects/panic-panda/src/harland.ritz").read_text()
    root = re.search(r'^const ASSETS: StrView = "/src/rz/([^"]+)"$', panda, re.M)
    assert root, "panda's asset path is not under /src/rz"
    assert any(rel.startswith(root.group(1) + "/") for rel in shipped), root.group(1)


def test_stage_refuses_a_directory_goliath_cannot_hold(src_layer, repo, tmp_path, monkeypatch):
    # The fullest directory is the root: rz.toml, projects, .gitignore,
    # MANIFEST.sha256 and SOURCE_COMMIT.
    monkeypatch.setattr(src_layer, "DIR_ENTRIES_MAX", 4)
    with pytest.raises(src_layer.StageError, match=r"\.: 5 entries"):
        _stage(src_layer, repo, tmp_path / "out")
    monkeypatch.setattr(src_layer, "DIR_ENTRIES_MAX", 5)
    assert _stage(src_layer, repo, tmp_path / "out2").files > 0


def test_dir_entries_max_is_goliaths(src_layer):
    """The guard's cap is the guest filesystem's: goliath's MAX_DIR_ENTRIES."""
    text = (REPO / "projects/goliath/src/namespace.ritz").read_text()
    m = re.search(r"^pub const MAX_DIR_ENTRIES: i32 = (\d+)$", text, re.M)
    assert m, "MAX_DIR_ENTRIES not found in goliath's namespace.ritz"
    assert src_layer.DIR_ENTRIES_MAX == int(m.group(1))


def test_the_shipped_tree_fits_goliaths_directories():
    src_layer = _load(SRC_LAYER, "indium_src_layer_dirs")
    files = src_layer.tracked(REPO, src_layer.read_exclude(REPO / "projects/indium/src.exclude"))
    src_layer.check_directories(files)


# --- the image: mkinitramfs --layer and the boot volume's size ----------

def _mkinitramfs(tmp_path: Path, *extra: str) -> subprocess.CompletedProcess:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "init.elf").write_bytes(b"TIER1")
    return subprocess.run([sys.executable, str(MKINITRAMFS), "--bin-dir", str(bin_dir),
                           "--output", str(tmp_path / "i.tar"), *extra],
                          capture_output=True, text=True, timeout=60)


def test_mkinitramfs_appends_a_layer_as_one_archive(src_layer, repo, tmp_path):
    layer = _stage(src_layer, repo, tmp_path / "out")
    r = _mkinitramfs(tmp_path, "--layer", str(layer.tar))
    assert r.returncode == 0, r.stderr
    image = tmp_path / "i.tar"
    with tarfile.open(image) as t:
        names = t.getnames()
        assert t.extractfile("./bin/init").read() == b"TIER1"
        assert t.extractfile("./src/rz/projects/alpha/src/main.ritz").read() == b"# alpha\n"
        assert t.extractfile("./share/ritzlib/sys.ritz").read() == b"pub fn f()\n"
    assert names.index("./bin/init") < names.index("./src/rz")
    # One end-of-archive: nothing but zero padding after the last member.
    data = image.read_bytes()
    with tarfile.open(image) as t:
        last = t.getmembers()[-1]
    end = last.offset_data + -(-last.size // 512) * 512
    assert data[end:] == bytes(len(data) - end)
    assert len(data) - end >= 1024


def test_mkinitramfs_refuses_a_layer_that_is_not_a_tar(tmp_path):
    bad = tmp_path / "bad.tar"
    bad.write_bytes(b"not a tar" * 100)
    r = _mkinitramfs(tmp_path, "--layer", str(bad))
    assert r.returncode != 0
    assert "--layer" in r.stderr


def test_boot_volume_size_grows_with_its_payload():
    mkuefi = _load(MKUEFI, "indium_mkuefi_under_test")
    mib = 1024 * 1024
    assert mkuefi.volume_size_mib(10 * mib) == 64
    big = mkuefi.volume_size_mib(130 * mib)
    assert big * mib >= 130 * mib * 1.05
    assert big < 200


# --- the dev-box image uses the layer -----------------------------------

def _make_n() -> str:
    env = {k: v for k, v in os.environ.items()
           if k not in ("COMPILER", "MAKEFLAGS", "MAKELEVEL")}
    return subprocess.run(
        ["make", "-n", "-C", str(INDIUM_MAKEFILE.parent), "shell-image",
         "RITZ1_MAKE=echo MAKE-RITZ1", "RITZ1_BIN=/nonexistent/ritz1"],
        capture_output=True, text=True, check=True, env=env).stdout


def test_shell_image_packs_the_src_layer_and_nothing_it_supersedes():
    out = _make_n()
    assert "src_layer.py stage" in out, out
    assert "--layer build/src/src.tar" in out, out
    for gone in (":/share/ritzlib", "selfhost_src.py stage", ":/src/hello.ritz",
                 ":/src/devbox-pkg", ":/test/rz-workspace", ":/bin/linker_pie.ld",
                 ":/bin/isr_stubs.s", ":/bin/ritz_start.o", ":/bin/isr_stubs.linux.o"):
        assert gone not in out, f"the shell image still packs {gone}"
    for lib in (":/lib/ritz_start.o", ":/lib/linker_pie.ld", ":/lib/isr_stubs.s",
                ":/lib/isr_stubs.linux.o"):
        assert lib in out, f"the shell image is missing {lib}"


# --- the harland boots that pack the layer ------------------------------

def _layer_boots() -> dict[str, str]:
    """{name: text} of each harland boot script whose image holds the layer."""
    scripts = {p.name: p.read_text() for p in sorted((REPO / "projects/harland/tools").glob("*.sh"))}
    return {name: text for name, text in scripts.items()
            if "--layer " in text and "qemu-system-x86_64" in text}


def test_no_layer_boot_uses_a_vvfat_esp():
    """QEMU's `fat:` directory is FAT16 and holds 516 MB: past it QEMU exits
    before the guest starts. An image with the layer grows with the tree, so
    its ESP is a FAT32 image sized to its files."""
    boots = _layer_boots()
    assert set(boots) >= {"test_netd_restart_boot.sh", "test_oom_build_boot.sh",
                          "test_rz_test_boot.sh", "test_selfbuild_boot.sh"}
    assert [name for name, text in boots.items() if "fat:rw:" in text] == []
    assert [name for name, text in boots.items() if 'inventory/esp_image.py" build' not in text] == []


def test_netd_restart_boot_reports_a_qemu_that_exited():
    """A QEMU that ends before the check's verdict is a failure of its own,
    printed with what QEMU said."""
    text = (REPO / "projects/harland/tools/test_netd_restart_boot.sh").read_text()
    report = text[text.index('if [ "$qemu_exited" -eq 1 ]'):]
    report = report[:report.index("\nfi\n")]
    assert 'fail "QEMU exited $qemu_rc' in report and '"$WORK/qemu.log"' in report
