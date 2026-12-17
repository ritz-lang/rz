#!/usr/bin/env python3
"""The encrypted image build and its known-key test volume (AGAST #5610).

FULL_DISK_ENCRYPTION.md's E3.3: the Indium image build produces a data
volume whose payload is encrypted, with the passphrase supplied out of band
and never committed. The deterministic variant a boot gate unlocks is built
by the same recipe; only the passphrase source differs.

This pins:

  * `make fde` and `make fde-test` run ONE recipe
    (`projects/indium/tools/fde_image.py build`), with the passphrase passed
    to the formatter on stdin: never an argument, an environment variable or
    an image member;
  * `fde_image.py` refuses a passphrase file git tracks, a missing or empty
    passphrase, and a missing formatter, and it verifies that the formatter
    left a primary header at offset 0 and the backup at size - 64 KiB;
  * `make fde-test` generates the test key once into build/ (git-ignored)
    and reuses it, so the key appears in no committed file;
  * the default developer image stays unencrypted: `shell-image` still
    creates the plain qcow2 Goliath disk and mentions no FDE target.
  * the machine that boots it: `make print-fde-qemu` and
    `make fde-shell` attach FDE_VOLUME raw as the second virtio-blk drive,
    behind the unlock boot volume, with the std VGA, the virtio keyboard
    and a QMP socket, and never a passphrase in argv.

The formatter itself is E3.1 (#5608), cryptosec's hosted `fde_format`. These
tests use a fake formatter implementing the documented contract
(projects/indium/docs/FDE_IMAGE.md), so the recipe is tested before the
formatter lands.

The paths are spelled out so smoke-plan.sh maps a diff that touches
projects/indium/Makefile, projects/indium/tools/fde_image.py or
projects/indium/docs/FDE_IMAGE.md to ci:test_ci_indium_fde.py.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_indium_fde.py -q
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
INDIUM = REPO / "projects" / "indium"
TOOL = INDIUM / "tools" / "fde_image.py"
MAKEFILE = INDIUM / "Makefile"
DOC = INDIUM / "docs" / "FDE_IMAGE.md"

MAGIC = b"RZFDE001"
HEADER_REGION = 65536


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k not in ("COMPILER", "MAKEFLAGS", "MAKELEVEL", "FDE_FORMAT",
                        "FDE_PASSPHRASE_FILE", "FDE_TEST_PASSPHRASE")}
    env.update(extra)
    return env


def _run_tool(*args: str, log: Path | None = None) -> subprocess.CompletedProcess:
    env = _env(FAKE_FDE_LOG=str(log)) if log is not None else _env()
    return subprocess.run([sys.executable, str(TOOL), *args],
                          capture_output=True, text=True, timeout=120,
                          env=env, cwd=str(INDIUM))


def _make_n(target: str, *args: str, force: bool = False) -> str:
    cmd = ["make", "--no-print-directory", "-n"]
    if force:
        cmd.append("-B")
    cmd += ["-C", str(INDIUM), target, "RITZ1_MAKE=echo MAKE-RITZ1"]
    cmd += list(args)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                       env=_env())
    assert r.returncode == 0, r.stderr
    return r.stdout


def _fake_formatter(tmp_path: Path) -> Path:
    """The E3.1 contract as a stub: `format --volume P --size N
    --passphrase-stdin`, writing the magic at both header regions and
    recording what it was given (so a test can prove the secret never
    travelled in argv)."""
    path = tmp_path / "fake_fde_format"
    path.write_text(
        f"""#!{sys.executable}
import os, sys
args = sys.argv[1:]
assert args[0] == "format", args
opts = dict(zip(args[1::2], args[2::2]))
vol = opts["--volume"]
size = int(opts["--size"])
secret = sys.stdin.buffer.read()
where = os.environ.get("FAKE_FDE_LOG")
if where:
    with open(where, "wb") as log:
        log.write(b"ARGV " + b"\\x00".join(os.fsencode(a) for a in sys.argv) + b"\\n")
        log.write(b"STDIN " + secret)
with open(vol, "r+b") as f:
    f.write(b"RZFDE001")
    f.seek(size - 65536)
    f.write(b"RZFDE001")
""")
    path.chmod(0o755)
    return path


def _passphrase_file(tmp_path: Path, secret: bytes | None = None) -> Path:
    # Random, so no test key literal lives in a committed file either.
    p = tmp_path / "passphrase"
    p.write_bytes((secret or os.urandom(32).hex().encode()) + b"\n")
    p.chmod(0o600)
    return p


# --------------------------------------------------------------------------
# The recipe: one command, secret on stdin only
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_build_hands_the_passphrase_to_the_formatter_on_stdin_only(tmp_path):
    fmt = _fake_formatter(tmp_path)
    pp = _passphrase_file(tmp_path)
    out = tmp_path / "storage.raw"
    log = tmp_path / "log"

    r = _run_tool("build", "--output", str(out), "--size", "512M",
                  "--formatter", str(fmt), "--passphrase-file", str(pp),
                  "--force", log=log)
    assert r.returncode == 0, r.stderr
    assert out.is_file()

    recorded = log.read_bytes()
    argv = recorded.split(b"\n", 1)[0][len(b"ARGV "):]
    assert b"--passphrase-stdin" in argv
    secret = pp.read_bytes().rstrip(b"\n")
    assert secret not in argv, "the passphrase must never be an argument"
    assert recorded.split(b"STDIN ", 1)[1] == secret + b"\n"
    # The documented formatter contract (docs/FDE_IMAGE.md).
    words = [os.fsdecode(w) for w in argv.split(b"\x00")]
    assert words[1] == "format"
    # The formatter writes a scratch volume that is renamed into place, so a
    # failed format leaves no half-written image (and the secret still only
    # travelled on stdin).
    assert words[2] == "--volume" and Path(words[3]).parent == out.parent
    assert words[4] == "--size" and words[5] == str(512 * 1024 * 1024)


@pytest.mark.integration
def test_build_writes_a_primary_and_a_backup_header(tmp_path):
    fmt = _fake_formatter(tmp_path)
    pp = _passphrase_file(tmp_path)
    out = tmp_path / "storage.raw"
    r = _run_tool("build", "--output", str(out), "--size", "1M",
                  "--formatter", str(fmt), "--passphrase-file", str(pp))
    assert r.returncode == 0, r.stderr
    size = out.stat().st_size
    with open(out, "rb") as f:
        assert f.read(8) == MAGIC
        f.seek(size - HEADER_REGION)
        assert f.read(8) == MAGIC


@pytest.mark.integration
def test_build_refuses_a_tracked_passphrase_file(tmp_path):
    fmt = _fake_formatter(tmp_path)
    out = tmp_path / "storage.raw"
    r = _run_tool("build", "--output", str(out), "--size", "1M",
                  "--formatter", str(fmt),
                  "--passphrase-file", str(MAKEFILE), "--force")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "tracked" in r.stderr.lower(), r.stderr
    assert not out.exists()


@pytest.mark.integration
def test_build_refuses_a_missing_or_empty_passphrase(tmp_path):
    fmt = _fake_formatter(tmp_path)
    out = tmp_path / "storage.raw"
    missing = _run_tool("build", "--output", str(out), "--size", "1M",
                        "--formatter", str(fmt), "--passphrase-file",
                        str(tmp_path / "nope"), "--force")
    assert missing.returncode == 1
    assert "passphrase" in missing.stderr.lower()

    empty = tmp_path / "empty"
    empty.write_bytes(b"\n")
    r = _run_tool("build", "--output", str(out), "--size", "1M",
                  "--formatter", str(fmt), "--passphrase-file", str(empty),
                  "--force")
    assert r.returncode == 1
    assert "empty" in r.stderr.lower()


@pytest.mark.integration
def test_build_refuses_a_multi_line_passphrase(tmp_path):
    fmt = _fake_formatter(tmp_path)
    pp = tmp_path / "multiline"
    pp.write_bytes(b"first\nsecond\n")
    r = _run_tool("build", "--output", str(tmp_path / "storage.raw"),
                  "--size", "1M", "--formatter", str(fmt),
                  "--passphrase-file", str(pp), "--force")
    assert r.returncode == 1
    assert "one line" in r.stderr


@pytest.mark.integration
def test_build_refuses_a_missing_formatter_and_names_the_dependency(tmp_path):
    pp = _passphrase_file(tmp_path)
    out = tmp_path / "storage.raw"
    r = _run_tool("build", "--output", str(out), "--size", "1M",
                  "--formatter", str(tmp_path / "no-such-formatter"),
                  "--passphrase-file", str(pp), "--force")
    assert r.returncode == 1
    assert "#5608" in r.stderr, r.stderr


@pytest.mark.integration
def test_build_refuses_a_volume_without_headers(tmp_path):
    fmt = tmp_path / "bad_formatter"
    fmt.write_text("#!/bin/sh\nexit 0\n")
    fmt.chmod(0o755)
    pp = _passphrase_file(tmp_path)
    out = tmp_path / "storage.raw"
    r = _run_tool("build", "--output", str(out), "--size", "1M",
                  "--formatter", str(fmt), "--passphrase-file", str(pp),
                  "--force")
    assert r.returncode == 1
    assert "header" in r.stderr.lower(), r.stderr
    assert not out.exists(), "a failed format leaves no volume"


# --------------------------------------------------------------------------
# The known-key test volume: generated under build/, never committed
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_test_key_is_untracked_private_and_reused(tmp_path):
    out = tmp_path / "test-passphrase"
    first = _run_tool("test-key", "--output", str(out))
    assert first.returncode == 0, first.stderr
    key = out.read_bytes()
    assert re.fullmatch(rb"[0-9a-f]{64}\n", key), key
    assert out.stat().st_mode & 0o077 == 0, "the test key is private"

    second = _run_tool("test-key", "--output", str(out))
    assert second.returncode == 0, second.stderr
    assert out.read_bytes() == key, "the known-key volume is deterministic"
    assert key.strip() not in first.stdout.encode() + second.stdout.encode(), \
        "the tool never prints the key"


@pytest.mark.integration
def test_a_generated_key_under_build_is_gitignored_and_absent_from_git(tmp_path):
    out = INDIUM / "build" / "fde-test" / str(os.getpid()) / "test-passphrase"
    try:
        r = _run_tool("test-key", "--output", str(out))
        assert r.returncode == 0, r.stderr
        assert out.is_file()
        ignored = subprocess.run(
            ["git", "-C", str(REPO), "check-ignore", "-q", str(out)])
        assert ignored.returncode == 0, f"{out} is not git-ignored"
        tracked = subprocess.run(
            ["git", "-C", str(REPO), "ls-files", "--error-unmatch", "--",
             str(out)], capture_output=True)
        assert tracked.returncode != 0, "the test key must not be tracked"
        key = out.read_bytes().strip().decode()
        found = subprocess.run(
            ["git", "-C", str(REPO), "grep", "-qF", "--", key],
            capture_output=True)
        assert found.returncode != 0, "the test key appears in a committed file"
    finally:
        out.unlink(missing_ok=True)
        try:
            out.parent.rmdir()
            out.parent.parent.rmdir()
        except OSError:
            pass


@pytest.mark.integration
def test_test_key_refuses_a_tracked_output(tmp_path):
    r = _run_tool("test-key", "--output", str(MAKEFILE))
    assert r.returncode == 1
    assert "tracked" in r.stderr.lower(), r.stderr


# --------------------------------------------------------------------------
# The Makefile: one recipe, both targets; the default image is unencrypted
# --------------------------------------------------------------------------


def _build_lines(recipe: str) -> list[str]:
    return [ln.strip() for ln in recipe.splitlines()
            if "fde_image.py build" in ln]


@pytest.mark.integration
def test_make_fde_and_fde_test_share_one_recipe():
    fde = _make_n("fde", "FDE_PASSPHRASE_FILE=/outside/passphrase", force=True)
    test = _make_n("fde-test", force=True)

    fde_lines = _build_lines(fde)
    test_lines = _build_lines(test)
    assert len(fde_lines) == 1, fde
    assert len(test_lines) == 1, test

    # The two differ only in --output and --passphrase-file; everything else,
    # including the formatter and the size, is the one recipe.
    def head(line: str) -> str:
        return line.split(" --output ")[0]

    assert head(fde_lines[0]) == head(test_lines[0]), (fde_lines, test_lines)
    assert "tools/fde_image.py build" in fde_lines[0]

    # `make fde` demands a passphrase supplied out of band.
    assert re.search(r'--passphrase-file\s+"?/outside/passphrase"?',
                     fde_lines[0]), fde_lines[0]
    guard = [ln for ln in fde.splitlines() if "FDE_PASSPHRASE_FILE" in ln]
    assert guard, "make fde must say how to supply the passphrase"
    assert "outside the repository" in fde or "outside the repo" in fde.lower(), fde

    # `make fde-test` generates the key first, under build/.
    assert "fde_image.py test-key" in test, test
    assert "build/fde/test-passphrase" in test, test


@pytest.mark.integration
def test_the_default_developer_image_stays_unencrypted():
    # -B: a shell-storage.qcow2 left in build/ by an earlier `make
    # shell-image` or boot smoke would otherwise drop the disk's recipe.
    recipe = _make_n("shell-image", "RITZ1_BIN=/nonexistent/ritz1", force=True)
    assert "fde_image.py" not in recipe, recipe
    assert "qemu-img create -f qcow2" in recipe, recipe
    assert "storage.qcow2" in recipe, recipe


def test_the_recipe_is_documented():
    text = DOC.read_text()
    for want in ("FDE_PASSPHRASE_FILE", "fde-test", "stdin",
                 "passphrase-stdin", "#5608", "test-passphrase"):
        assert want in text, f"{DOC.name} does not mention {want}"


# --------------------------------------------------------------------------
# The FDE machine: `make fde-shell` and `make print-fde-qemu`
# --------------------------------------------------------------------------


def _print_fde_qemu(*args: str) -> list[str]:
    cmd = ["make", "--no-print-directory", "-s", "-C", str(INDIUM),
           "print-fde-qemu", "ACCEL=tcg", *args]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                       env=_env())
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def _drives(argv: list[str]) -> dict[str, str]:
    """Each `-drive` by its id, so a test reads a drive's options by name."""
    out = {}
    for flag, value in zip(argv, argv[1:]):
        if flag == "-drive" and "id=" in value:
            opts = dict(o.split("=", 1) for o in value.split(",") if "=" in o)
            out[opts["id"]] = value
    return out


def _blk_order(argv: list[str]) -> list[str]:
    """The virtio-blk devices' drives, in the order the guest enumerates them."""
    return [re.search(r"drive=([^,]+)", v).group(1)
            for flag, v in zip(argv, argv[1:])
            if flag == "-device" and v.startswith("virtio-blk-pci,")]


@pytest.mark.integration
def test_print_fde_qemu_attaches_the_raw_fde_volume_as_the_storage_drive():
    argv = _print_fde_qemu("FDE_VOLUME=build/fde/storage-test.raw")
    drives = _drives(argv)
    # Harland's Goliath reads the second virtio-blk device: the boot volume
    # first, the encrypted volume second, as raw, never qcow2.
    assert _blk_order(argv) == ["boot", "storage"], argv
    storage = drives["storage"].split(",")
    assert "file=build/fde/storage-test.raw" in storage, storage
    assert "format=raw" in storage, storage
    assert "readonly=on" not in storage, "the unlocked volume is written"
    assert "shell-storage.qcow2" not in " ".join(argv)


@pytest.mark.integration
def test_print_fde_qemu_defaults_to_make_fde_volume_and_the_unlock_boot():
    argv = _print_fde_qemu()
    drives = _drives(argv)
    assert "file=build/fde/storage.raw" in drives["storage"].split(","), drives
    # The FDE boot order (mode=unlock) until the shell mode unlocks too.
    assert "file=fat:build/boot/unlock" in drives["boot"].split(","), drives
    shell = _print_fde_qemu("FDE_BOOT=build/boot/shell")
    assert "file=fat:build/boot/shell" in _drives(shell)["boot"].split(",")


@pytest.mark.integration
def test_print_fde_qemu_has_a_display_a_keyboard_and_a_qmp_socket():
    argv = _print_fde_qemu("FDE_QMP=/tmp/fde-pin.qmp")
    pairs = list(zip(argv, argv[1:]))
    # The unlock client draws on the GOP the loader sets up on the std VGA,
    # and reads the virtio keyboard QMP send-key types into.
    assert any(f == "-device" and v.startswith("VGA,") for f, v in pairs), argv
    assert ("-device", "virtio-keyboard-pci,romfile=") in pairs, argv
    qmp = [v for f, v in pairs if f == "-qmp"]
    assert qmp == ["unix:/tmp/fde-pin.qmp,server=on,wait=off"], argv
    # The caller picks the serial port and the display; the scripted machine
    # is silent, like print-shell-qemu's.
    assert "-display" not in argv and "-serial" not in argv, argv
    assert ("-audiodev", "none,id=snd0") in pairs, argv
    assert all(" " not in a for a in argv), "one word per line"


@pytest.mark.integration
def test_fde_shell_boots_the_volume_interactively_without_the_passphrase():
    secret = "/outside/the/repo/fde-passphrase"
    argv = _print_fde_qemu(f"FDE_PASSPHRASE_FILE={secret}",
                           f"FDE_TEST_PASSPHRASE={secret}")
    assert not any("passphrase" in a for a in argv), argv
    recipe = _make_n("fde-shell", "FDE_VOLUME=build/fde/storage-test.raw",
                     f"FDE_TEST_PASSPHRASE={secret}",
                     "RITZ1_BIN=/nonexistent/ritz1", "ACCEL=tcg",
                     "AUDIO=none", force=True)
    qemu = [ln for ln in recipe.splitlines() if "qemu-system-x86_64" in ln
            and "fat:" in ln]
    assert len(qemu) == 1, recipe
    assert "passphrase" not in qemu[0], qemu[0]
    # Interactive: COM1 on this terminal, the QMP socket fresh each boot,
    # the known-key volume built by its own recipe first.
    assert "-chardev stdio" in qemu[0], qemu[0]
    assert "file=build/fde/storage-test.raw,format=raw" in qemu[0], qemu[0]
    assert "-display none" not in qemu[0], "fde-shell opens a window"
    assert re.search(r"rm -f \S*fde\.qmp", recipe), recipe
    assert "fde_image.py test-key" in recipe, recipe


def test_booting_the_fde_volume_is_documented():
    text = DOC.read_text()
    assert "## Booting it" in text, DOC.name
    for want in ("make fde-shell", "print-fde-qemu", "FDE_VOLUME",
                 "FDE_QMP", "format=raw"):
        assert want in text, f"{DOC.name} does not mention {want}"
