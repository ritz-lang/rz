"""tools/root_pool.py and the Makefile's use of it: the developer image's
system tree is a root pool on a disk of its own
(projects/harland/docs/ROOT_POOL.md)."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import shlex
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

INDIUM = Path(__file__).resolve().parents[1]
TOOL = INDIUM / "tools" / "root_pool.py"
_spec = importlib.util.spec_from_file_location("root_pool", TOOL)
rp = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = rp
_spec.loader.exec_module(rp)

pytestmark = pytest.mark.unit


def _goliath2(tmp_path: Path, body: str = "") -> Path:
    """A goliath2 that writes its argv to the pool it is told to pack and
    counts its runs."""
    tool = tmp_path / "goliath2"
    tool.write_text(f'#!/bin/sh\necho run >> "{tmp_path}/runs"\n{body}\necho "$@" > "$2"\n')
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    return tool


def _runs(tmp_path: Path) -> int:
    log = tmp_path / "runs"
    return len(log.read_text().splitlines()) if log.exists() else 0


def test_pool_id_is_the_trees_hash_and_an_unchanged_tree_is_not_packed_again(tmp_path):
    tool = _goliath2(tmp_path)
    tree, pool = tmp_path / "tree.tar", tmp_path / "system.goliath"
    tree.write_bytes(b"one")
    want = hashlib.sha256(b"one").hexdigest()[:32]
    assert rp.pack(tool, tree, pool)
    argv = pool.read_text().split()
    assert argv[argv.index("--pool-id") + 1] == want and argv[-1] == str(tree)
    assert rp.pool_id(pool) == want
    before = pool.stat().st_mtime_ns
    assert not rp.pack(tool, tree, pool)
    assert _runs(tmp_path) == 1 and pool.stat().st_mtime_ns == before
    # A new tree, a new goliath2 and a lost pool each pack again.
    tree.write_bytes(b"two")
    assert rp.pack(tool, tree, pool)
    assert rp.pool_id(pool) == hashlib.sha256(b"two").hexdigest()[:32]
    tool.write_text(tool.read_text() + "# newer\n")
    assert rp.pack(tool, tree, pool)
    pool.unlink()
    assert rp.pack(tool, tree, pool)


def test_a_named_dataset_holds_the_tree_and_renaming_it_packs_again(tmp_path):
    tool = _goliath2(tmp_path)
    tree, pool = tmp_path / "tree.tar", tmp_path / "system.goliath"
    tree.write_bytes(b"one")
    rp.pack(tool, tree, pool)
    assert "--dataset" not in pool.read_text()
    assert rp.pack(tool, tree, pool, "base")
    argv = pool.read_text().split()
    assert argv[argv.index("--dataset") + 1] == "base" and argv[-1] == str(tree)
    assert rp.pool_id(pool) == hashlib.sha256(b"one").hexdigest()[:32]
    assert not rp.pack(tool, tree, pool, "base")


def test_a_new_pool_leaves_a_running_guest_the_one_it_booted(tmp_path):
    tree, pool = tmp_path / "tree.tar", tmp_path / "system.goliath"
    tool = _goliath2(tmp_path)
    tree.write_bytes(b"one")
    rp.pack(tool, tree, pool)
    booted = pool.read_text()
    with open(pool) as guest:
        tree.write_bytes(b"two")
        rp.pack(tool, tree, pool)
        assert guest.read() == booted
    assert pool.read_text() != booted


def test_a_failed_pack_keeps_the_last_pool_and_says_why(tmp_path, capsys):
    tree, pool = tmp_path / "tree.tar", tmp_path / "system.goliath"
    tree.write_bytes(b"one")
    rp.pack(_goliath2(tmp_path), tree, pool)
    kept, kept_id = pool.read_text(), rp.pool_id(pool)
    tree.write_bytes(b"two")
    bad = _goliath2(tmp_path, 'echo "no space left"; exit 1')
    assert rp.main(["pack", "--goliath2", str(bad), str(tree), str(pool)]) == 1
    assert "no space left" in capsys.readouterr().err
    assert pool.read_text() == kept and rp.pool_id(pool) == kept_id


def test_cmdline_puts_root_among_the_kernels_words(tmp_path):
    pool = tmp_path / "system.goliath"
    rp.key_file(pool).write_text("ab" * 32 + " tool\n")
    root = "root=" + "ab" * 16
    for words, want in (
        ("-- mode=shell", f"{root} -- mode=shell"),
        ("quiet -- mode=prism sshd=on", f"quiet {root} -- mode=prism sshd=on"),
        ("quiet", f"quiet {root}"),
        ("", root),
    ):
        assert rp.cmdline(pool, words) == want
    # A volume names its pool through a link.
    link = tmp_path / "shell.goliath"
    link.symlink_to(pool)
    assert rp.cmdline(link, "-- mode=shell") == f"{root} -- mode=shell"
    with pytest.raises(rp.RootPoolError):
        rp.cmdline(pool, f"{root} -- mode=shell")
    with pytest.raises(rp.RootPoolError):
        rp.cmdline(tmp_path / "missing.goliath", "")


def test_the_command_takes_words_that_start_with_dashes(tmp_path, capsys):
    pool = tmp_path / "system.goliath"
    rp.key_file(pool).write_text("cd" * 32 + " tool\n")
    assert rp.main(["cmdline", str(pool), "-- mode=shell"]) == 0
    assert capsys.readouterr().out == "root=" + "cd" * 16 + " -- mode=shell\n"


def test_rescue_holds_only_the_boot_payload_and_stays_under_32_mib(tmp_path):
    shell, out = tmp_path / "rzsh.elf", tmp_path / "boot.tar"
    shell.write_bytes(b"\x7fELF shell")
    assert rp.rescue(shell, out) == out.stat().st_size
    first = out.read_bytes()
    with tarfile.open(out) as tar:
        assert tar.getnames() == ["./boot", "./boot/bin", "./boot/etc", "./boot/bin/sh"]
        assert tar.getmember("./boot/bin/sh").mode == 0o755
        assert tar.extractfile("./boot/bin/sh").read() == b"\x7fELF shell"
    os.utime(shell, (1, 1))
    rp.rescue(shell, out)
    assert out.read_bytes() == first, "the same shell packs to the same bytes"
    with open(shell, "wb") as f:
        f.truncate(rp.INITRAMFS_MAX)
    with pytest.raises(rp.RootPoolError, match="not under"):
        rp.rescue(shell, out)
    assert out.read_bytes() == first


def _make_n(*args: str) -> str:
    env = {k: v for k, v in os.environ.items()
           if k not in ("COMPILER", "MAKEFLAGS", "MAKELEVEL", "GPU", "NET", "PRISM_SESSION")}
    return subprocess.run(["make", "-n", "-B", "-C", str(INDIUM), "RITZ1_MAKE=true",
                           "OVMF_CODE=/x/OVMF_CODE.fd", *args],
                          env=env, check=True, capture_output=True, text=True, timeout=180).stdout


def test_each_volume_boots_the_pool_and_its_initramfs_holds_only_the_payload():
    for mode in ("shell", "prism", "unlock"):
        volume = f"build/boot/{mode}"
        out = _make_n(volume)
        pack = ("tools/root_pool.py pack --goliath2 ../goliath/build/debug/goliath2 "
                "build/indium-initramfs.tar build/system.goliath")
        line = f"tools/root_pool.py cmdline {volume}.goliath"
        assert pack in out and line in out, out
        assert out.index(pack) < out.index(line), "the line names the pool just packed"
        assert f"ln -sfr build/system.goliath {volume}.goliath" in out, out
        assert f"ln -sfr build/boot-initramfs.tar {volume}/harland/initramfs.tar" in out, out
        assert f"build/indium-initramfs.tar {volume}" not in out, out


def test_every_machine_attaches_its_volumes_pool_read_only():
    want = "file={}.goliath,format=raw,if=none,id=root,readonly=on"
    for target, volume in (("shell", "build/boot/shell"), ("prism", "build/boot/prism"),
                           ("indium-desktop", "build/boot/prism"),
                           ("fde-shell", "build/boot/unlock"),
                           ("print-shell-qemu", "build/boot/shell"),
                           ("print-fde-qemu", "build/boot/unlock")):
        words = shlex.split(_make_n(target, "FDE_PASSPHRASE_FILE=/x/p").replace("\\\n", " "),
                            comments=True)
        assert want.format(volume) in words, target
        assert "virtio-blk-pci,drive=root" in words, target
