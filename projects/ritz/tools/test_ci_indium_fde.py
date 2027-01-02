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
  * the known-key test volume has a fixed small Argon2id cost:
    `make fde-test` passes `--kdf-*` (the formatter's -m/-P/-l) so the
    guest's unlock time does not depend on the build host, while `make
    fde` passes none and the formatter calibrates; `fde_image.py` refuses a
    cost unless the volume is declared a test volume.
  * the machine that boots it: `make print-fde-qemu` and
    `make fde-shell` attach FDE_VOLUME raw as the second virtio-blk drive,
    behind the unlock boot volume, with the std VGA, the virtio keyboard
    and a QMP socket, and never a passphrase in argv.
  * the boot gate: `make fde-boot-test` and the workflow run
    tools/test_fde_boot.sh, and tools/fde_session.py's verdicts refuse a
    panic, a reset, a session over a locked volume and a missing line.
  * the TPM boots: `make tpm-boot-test` and the workflow run
    tools/test_tpm_boot.sh, which is skipped by name without swtpm.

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

from case_table import assert_rows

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
SWITCHES = ("--passphrase-stdin", "--force", "--recovery")
opts, rest = {{}}, args[1:]
while rest:
    if rest[0] in SWITCHES:
        rest = rest[1:]
    else:
        opts[rest[0]], rest = rest[1], rest[2:]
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
# The real formatter's report line; "calibrated" stands for a host-chosen
# pass count at the default memory and lanes.
cost = [opts.get(k, "calibrated") for k in ("--memory-kib", "--passes", "--lanes")]
print("fde_format: formatted " + vol)
print("  argon2id: %s KiB, %s passes, %s lanes" % tuple(cost))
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
                 "passphrase-stdin", "#5608", "test-passphrase",
                 "FDE_TEST_COST", "--kdf-memory-kib", "--test-volume"):
        assert want in text, f"{DOC.name} does not mention {want}"


# --------------------------------------------------------------------------
# The Argon2id cost: fixed and small for the test volume, calibrated for real
# --------------------------------------------------------------------------

TEST_COST = ("--kdf-memory-kib", "8192", "--kdf-passes", "1",
             "--kdf-lanes", "1")
COST_FLAGS = ("--memory-kib", "--passes", "--lanes", "--target-ms")


def _formatter_argv(log: Path) -> list[str]:
    argv = log.read_bytes().split(b"\n", 1)[0][len(b"ARGV "):]
    return [os.fsdecode(w) for w in argv.split(b"\x00")]


def _cost_options(words: list[str]) -> dict[str, str]:
    """The formatter's cost flags: the valued options after the switch."""
    after = words[words.index("--passphrase-stdin") + 1:]
    return dict(zip(after[0::2], after[1::2]))


@pytest.mark.integration
def test_build_forwards_a_test_cost_as_the_formatter_cost_flags(tmp_path):
    fmt = _fake_formatter(tmp_path)
    pp = _passphrase_file(tmp_path)
    out = tmp_path / "storage-test.raw"
    log = tmp_path / "log"
    r = _run_tool("build", "--output", str(out), "--size", "1M",
                  "--formatter", str(fmt), "--passphrase-file", str(pp),
                  *TEST_COST, "--test-volume", log=log)
    assert r.returncode == 0, r.stderr
    words = _formatter_argv(log)
    assert _cost_options(words) == {"--memory-kib": "8192", "--passes": "1",
                                    "--lanes": "1"}, words
    # The formatter's report reaches the build log.
    assert "argon2id: 8192 KiB, 1 passes, 1 lanes" in r.stdout, r.stdout


@pytest.mark.integration
def test_build_without_a_cost_leaves_the_formatter_to_calibrate(tmp_path):
    fmt = _fake_formatter(tmp_path)
    pp = _passphrase_file(tmp_path)
    log = tmp_path / "log"
    r = _run_tool("build", "--output", str(tmp_path / "storage.raw"),
                  "--size", "1M", "--formatter", str(fmt),
                  "--passphrase-file", str(pp), log=log)
    assert r.returncode == 0, r.stderr
    words = _formatter_argv(log)
    assert not set(COST_FLAGS) & set(words), words
    assert "argon2id: calibrated KiB" in r.stdout, r.stdout


@pytest.mark.integration
@pytest.mark.parametrize("cost", [TEST_COST, ("--kdf-passes", "1")],
                         ids=["full", "partial"])
def test_build_refuses_a_cost_on_a_volume_not_declared_a_test_volume(
        tmp_path, cost):
    fmt = _fake_formatter(tmp_path)
    pp = _passphrase_file(tmp_path)
    out = tmp_path / "storage.raw"
    log = tmp_path / "log"
    r = _run_tool("build", "--output", str(out), "--size", "1M",
                  "--formatter", str(fmt), "--passphrase-file", str(pp),
                  *cost, log=log)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "for a test volume only" in r.stderr, r.stderr
    assert not log.exists(), "the formatter must not run"
    assert not out.exists()


@pytest.mark.integration
def test_build_refuses_a_partial_or_non_positive_test_cost(tmp_path):
    fmt = _fake_formatter(tmp_path)
    pp = _passphrase_file(tmp_path)
    base = ("build", "--output", str(tmp_path / "v.raw"), "--size", "1M",
            "--formatter", str(fmt), "--passphrase-file", str(pp),
            "--test-volume")
    partial = _run_tool(*base, "--kdf-memory-kib", "8192")
    assert partial.returncode == 1, partial.stdout + partial.stderr
    assert "all three" in partial.stderr, partial.stderr
    zero = _run_tool(*base, "--kdf-memory-kib", "8192", "--kdf-passes", "0",
                     "--kdf-lanes", "1")
    assert zero.returncode == 2, zero.stdout + zero.stderr
    # --test-volume alone is a test volume at the calibrated cost: refused,
    # since the point of the flag is the fixed cost.
    bare = _run_tool(*base)
    assert bare.returncode == 1, bare.stdout + bare.stderr
    assert "all three" in bare.stderr, bare.stderr


@pytest.mark.integration
def test_make_fde_test_passes_the_fixed_cost_and_make_fde_does_not():
    fde = _build_lines(_make_n("fde", "FDE_PASSPHRASE_FILE=/outside/p",
                               force=True))[0]
    test = _build_lines(_make_n("fde-test", force=True))[0]
    for flag in ("--kdf-memory-kib 8192", "--kdf-passes 1", "--kdf-lanes 1",
                 "--test-volume"):
        assert flag in test, test
    assert "--kdf-" not in fde and "--test-volume" not in fde, fde


@pytest.mark.integration
def test_make_fde_test_prints_the_fixed_argon2id_cost(tmp_path):
    # The recipe `make fde-test` prints, run as printed: a dry run plus a
    # shell, since a tools/ test never runs a package's make.
    fmt = _fake_formatter(tmp_path)
    recipe = _make_n("fde-test", f"FDE_FORMAT={fmt}", "FDE_SIZE=1M",
                     f"FDE_TEST_STORAGE={tmp_path / 'storage-test.raw'}",
                     f"FDE_TEST_PASSPHRASE={tmp_path / 'test-passphrase'}",
                     force=True)
    lines = [ln for ln in recipe.splitlines() if "fde_image.py" in ln]
    assert len(lines) == 2, recipe
    r = subprocess.run(["sh", "-ec", "\n".join(lines)], capture_output=True,
                       text=True, timeout=120, env=_env(), cwd=str(INDIUM))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "argon2id: 8192 KiB, 1 passes, 1 lanes" in r.stdout, r.stdout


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
    # The kernel finds the root pool by its id, and storage is the second of
    # the other disks: the boot volume, then the encrypted volume, as raw,
    # never qcow2.
    assert [d for d in _blk_order(argv) if d != "root"] == ["boot", "storage"], argv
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
    # The split session (mode=unlock); FDE_BOOT=build/boot/shell unlocks into rzsh.
    assert "file=build/boot/unlock.img" in drives["boot"].split(","), drives
    shell = _print_fde_qemu("FDE_BOOT=build/boot/shell")
    assert "file=build/boot/shell.img" in _drives(shell)["boot"].split(",")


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
            and "build/boot/unlock.img" in ln]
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


# --------------------------------------------------------------------------
# The boot gate: tools/test_fde_boot.sh and its driver, tools/fde_session.py
# --------------------------------------------------------------------------

sys.path.insert(0, str(INDIUM / "tools"))
import fde_session  # noqa: E402

REFUSED_LOG = (b"fde_unlock: the volume header opens at keyslot 0; reading the keyboard\r\n"
               b"fde_unlock: wrong passphrase 3 times; halting\r\n"
               b"[init_unlock] the unlock client exited 1; the volume stays locked; halting\r\n"
               b"[exit] init exited with code 1, powering off\r\n"
               b"[keys] home keys wiped before poweroff: 0 held\r\n"
               b"[fde] block keys wiped before poweroff: none installed\r\n")
EXIT_LOG = (b"Goodbye!\r\n[init] Shell exited\r\n"
            b"[exit] init exited with code 0, powering off\r\n"
            b"[keys] home keys wiped before poweroff: 0 held\r\n"
            b"[fde] block keys wiped before poweroff: one installed\r\n")


@pytest.mark.integration
def test_make_and_the_workflow_run_each_gate_script():
    workflow = (REPO / ".github" / "workflows" / "main.yml").read_text()

    def check(target, script, doc):
        assert f"bash ./tools/{script}" in _make_n(target)
        assert f"make -C projects/indium {target}" in doc.read_text()
        assert f"SKIP_BUILD=1 bash projects/indium/tools/{script}" in workflow

    assert_rows(check, [
        ("encrypted volume", ("fde-boot-test", "test_fde_boot.sh", DOC)),
        ("the key in a TPM", ("tpm-boot-test", "test_tpm_boot.sh", DOC)),
        ("first-boot setup", ("setup-boot-test", "test_setup_boot.sh",
                              INDIUM / "docs" / "FIRST_BOOT.md")),
    ])


def test_the_gate_boots_a_sealed_pool_to_the_greeter_both_ways():
    script = (INDIUM / "tools" / "test_fde_boot.sh").read_text()
    boots = re.findall(r'^boot (\S+) (\S+) "\$(\w+)" --sealed', script, re.M)
    assert boots == [
        ("sealed-write", "write", "PASSPHRASE"),
        ("sealed-refuse", "refuse", "PASSPHRASE"),
        ("sealed-greeter", "greeter", "PASSPHRASE"),
        ("sealed-recovery", "greeter", "CODE"),
        ("sealed-read", "read", "CODE"),
    ]
    assert 'cmp "$WORK/before.raw" "$SEALED"' in script, "a refusal must not write"


# --------------------------------------------------------------------------
# The key in the machine's TPM: tools/test_tpm_boot.sh
# --------------------------------------------------------------------------

TPM_SCRIPT = INDIUM / "tools" / "test_tpm_boot.sh"
CLOSED = fde_session.TPM_SHUT + b"\r\n"
UNATTENDED_LOG = CLOSED + fde_session.TPM_OPENED + b"\r\n"


def _torn(line: bytes) -> bytes:
    """`line` with a kernel line after the first 16 bytes, one burst of COM1."""
    return line[:16] + b"[    4.196929] [fb_map] Mapped 2025 pages\r\n" + line[16:]


def _prompted_log(why: bytes) -> bytes:
    return (fde_session.TPM_REFUSED + why + b"\r\n" + fde_session.ASKING + b"0\r\n"
            + fde_session.TPM_KEPT + b"\r\n" + CLOSED)


@pytest.mark.integration
def test_the_tpm_boots_are_skipped_by_name_without_swtpm(tmp_path):
    # The script wants a QEMU before it looks for swtpm; tools-tests has none.
    qemu = tmp_path / "qemu-system-x86_64"
    qemu.write_text("#!/bin/sh\nexit 1\n")
    qemu.chmod(0o755)
    r = subprocess.run(["bash", str(TPM_SCRIPT)], capture_output=True, text=True, timeout=60,
                       env=_env(SWTPM="no-such-swtpm", PATH=f"{tmp_path}:{os.environ['PATH']}"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout == ("SKIP (tpm): no swtpm on this machine; "
                        "the TPM unlock boots did not run\n")


def test_the_gate_boots_each_machine_the_tpm_must_tell_apart():
    boots = re.findall(r"^boot (\S+) (\S+) ", TPM_SCRIPT.read_text(), re.M)
    assert boots == [
        ("enrol", "enrol"),
        ("unattended", "unattended"),
        ("changed-kernel", "changed"),
        ("updated-kernel", "unattended"),
        ("changed-system", "changed"),
        ("other-tpm", "stolen"),
    ]


def test_the_tpm_boots_verdicts():
    why = fde_session.OTHER_BOOT
    good = _prompted_log(why)
    unattended = fde_session.unattended_problems

    def refused(log):
        return fde_session.prompted_tpm_problems(log, why)

    def check(problems, log, passes):
        assert (problems(log) == []) == passes

    assert_rows(check, [
        ("the TPM opened it", (unattended, UNATTENDED_LOG, True)),
        ("it did not", (unattended, CLOSED, False)),
        ("unattended, the TPM left open", (unattended, fde_session.TPM_OPENED, False)),
        ("unattended, and asked", (unattended, UNATTENDED_LOG + fde_session.ASKING, False)),
        ("the TPM kept the key", (refused, good, True)),
        ("for another reason", (refused, _prompted_log(fde_session.OTHER_TPM), False)),
        ("nobody asked", (refused, good.replace(fde_session.ASKING, b""), False)),
        ("the key not sealed again", (refused, good.replace(fde_session.TPM_KEPT, b""), False)),
        ("the TPM left open", (refused, good.replace(CLOSED, b""), False)),
        ("the TPM opened it after all", (refused, good + fde_session.TPM_OPENED, False)),
    ])
    # A kernel line landed inside one of the client's: what it said still counts.
    assert_rows(check, [
        (f"torn {line!r}", (problems, log.replace(line, _torn(line)), passes))
        for problems, line, log, passes in (
            (refused, fde_session.TPM_REFUSED, good, True),
            (refused, fde_session.ASKING, good, True),
            (refused, fde_session.TPM_KEPT, good, True),
            (unattended, fde_session.TPM_OPENED, UNATTENDED_LOG, True),
            (unattended, fde_session.ASKING, UNATTENDED_LOG + fde_session.ASKING, False),
            (refused, fde_session.TPM_OPENED, good + fde_session.TPM_OPENED, False))
    ])
    assert refused(good.replace(b"the TPM did", b"the TPM\r\n did")), "torn by no kernel line"
    # The driver reads for the words these programs print.
    client = (REPO / "projects/prism/src/fde_unlock.ritz").read_text()
    reasons = (REPO / "projects/cryptosec/lib/tpm_wire.ritz").read_text()
    kernel = (REPO / "projects/harland/kernel/src/drivers/tpm/tpm.ritz").read_text()
    for line in (fde_session.TPM_OPENED, fde_session.TPM_REFUSED, fde_session.TPM_KEPT):
        assert line.decode() in client
    for reason in (fde_session.NOTHING_SEALED, fde_session.OTHER_BOOT, fde_session.OTHER_TPM):
        assert f'"{reason.decode()}"' in reasons
    assert fde_session.TPM_SHUT.decode() in kernel


def test_the_prompt_is_not_the_greeter(monkeypatch):
    # Stub faces: the real ones build angelo (minutes on a host with no
    # built compiler), and a frame that is not the art is refused before
    # any glyph is read.
    stub = (0, {"SMALL": (8, 16, {}), "LARGE": (16, 32, {})})
    monkeypatch.setattr(fde_session.prism_m1, "_FACES_CACHE", stub)
    prompt = b"P6\n64 48\n255\n" + fde_session.PROMPT_BG * (64 * 48)
    assert not fde_session.is_login(prompt)


def test_only_a_clean_refusal_passes():
    assert fde_session.refusal_problems(REFUSED_LOG) == []
    said = fde_session.REFUSED[0]
    assert fde_session.refusal_problems(REFUSED_LOG.replace(said, _torn(said))) == []

    def check(log):
        assert fde_session.refusal_problems(log), "passed as a clean refusal"

    rows = [(f"without {line!r}", (REFUSED_LOG.replace(line, b""),))
            for line in fde_session.REFUSED]
    rows += [(f"with {extra!r}", (REFUSED_LOG + extra,))
             for extra in (b"/> ", b"KERNEL PANIC",
                           b"kfs: the encrypted volume is attached",
                           b"kfs: the sealed pool is unlocked")]
    rows.append(("a key was installed",
                 (REFUSED_LOG.replace(b"none installed", b"one installed"),)))
    assert_rows(check, rows)


def test_only_a_power_off_is_a_clean_end():
    def check(reason, status, ok):
        assert (fde_session.ending_problems(reason, status) == []) is ok

    assert_rows(check, [
        ("power-off", ("guest-shutdown", 0, True)),
        ("reboot", ("guest-reset", 0, False)),  # under -no-reboot it exits 0 too
        ("no event", (None, 0, False)),
        ("qemu failed", ("guest-shutdown", 1, False)),
        ("still running", ("guest-shutdown", None, False)),
    ])


def test_exit_must_name_the_key_it_wiped():
    assert fde_session.exit_problems(EXIT_LOG, b"one") == []
    assert fde_session.exit_problems(EXIT_LOG, b"none")
    assert fde_session.exit_problems(EXIT_LOG.replace(b"[init] Shell exited", b""), b"one")


def test_no_wrong_passphrase_is_the_right_one():
    def check(right):
        wrong = fde_session.wrong_passphrases(right)
        assert len(wrong) == 3 and right not in wrong
        assert wrong[-1][:-1] == right[:-1], "the last differs by one digit"

    assert_rows(check, [("ends in 0", ("ab10",)), ("ends in f", ("ab1f",))])


def test_a_logged_passphrase_or_key_is_a_leak():
    assert fde_session.leak_problems(REFUSED_LOG, "ab10") == []
    assert fde_session.leak_problems(REFUSED_LOG + b"ab10", "ab10")
    assert fde_session.leak_problems(
        REFUSED_LOG + b"[virtio-input] event type=1 code=30 value=1", "ab10")


class ScriptedConsole:
    """A console whose answer to the typed line is scripted: expect() gives
    back `answer`, as Console.expect does, up to and including the prompt."""

    def __init__(self, answer: bytes):
        self.answer = answer
        self.typed: list[str] = []

    def type_line(self, line: str) -> None:
        self.typed.append(line)

    def expect(self, marker, timeout: float) -> bytes:
        return self.answer


STATE = "cat /sys/storage/state"
LEASE = b"[resolvd] lease servers: 10.0.2.3:53\r\n"
KLOG = b"[   13.240259] kfs: the encrypted volume is attached\r\n"
ECHO = STATE.encode() + b"\r\n"


def test_a_service_line_around_the_answer_is_not_the_answer(capsys):
    """Boot.run reads what follows the command's echo, and a service's line
    in the answer is set aside, but the rest must be exactly the answer
    (gate train-f943a955e478-1: resolvd logged after the prompt)."""
    def check(answer, ok):
        boot = fde_session.Boot(ScriptedConsole(answer), None, None, None, 1.0)
        try:
            boot.run(STATE, ["mounted"])
        except fde_session.Failure as e:
            assert not ok, f"refused a right answer: {e}"
        else:
            assert ok, "passed a wrong answer"
            assert "PASS: `cat /sys/storage/state` prints ['mounted']" in capsys.readouterr().out

    assert_rows(check, [
        ("the answer alone", (ECHO + b"mounted\r\n/> ", True)),
        ("a line after the prompt, before the echo", (LEASE + ECHO + b"mounted\r\n/> ", True)),
        ("a kernel line before the echo", (KLOG + ECHO + b"mounted\r\n/> ", True)),
        ("a line between the echo and the answer", (ECHO + LEASE + b"mounted\r\n/> ", True)),
        ("a line after the answer", (ECHO + b"mounted\r\n" + LEASE + b"/> ", True)),
        ("a line on both sides of the echo", (LEASE + ECHO + KLOG + b"mounted\r\n/> ", True)),
        ("a wrong answer", (ECHO + b"locked\r\n/> ", False)),
        ("a wrong answer and a service line", (LEASE + ECHO + b"locked\r\n/> ", False)),
        ("only a service line", (ECHO + LEASE + b"/> ", False)),
        ("no answer", (ECHO + b"/> ", False)),
        ("the answer twice", (ECHO + b"mounted\r\nmounted\r\n/> ", False)),
        ("the answer and an error", (ECHO + b"mounted\r\nrzsh: oops\r\n/> ", False)),
    ])


def test_a_wrong_answer_is_named_with_every_line_it_printed():
    boot = fde_session.Boot(ScriptedConsole(LEASE + ECHO + b"locked\r\n/> "),
                            None, None, None, 1.0)
    with pytest.raises(fde_session.Failure) as failed:
        boot.run(STATE, ["mounted"])
    assert str(failed.value) == (
        "`cat /sys/storage/state` printed "
        "['locked'], not ['mounted']")


def test_the_boot_script_keeps_each_boots_verdict_for_the_pool():
    """boot_pool prints `*.verdict`'s FAIL lines beside its FAILED line: the
    step's own stdout interleaves with every other boot's in the gate log."""
    script = (INDIUM / "tools" / "test_fde_boot.sh").read_text()
    assert '-no-reboot 2>&1 | tee "$verdict"' in script
    assert "rc=${PIPESTATUS[0]}" in script
    after_logs = script.split('LOGS="${KEEP_WORK:-$WORK}"', 1)[1]
    assert re.search(r'^fail\(\) \{ echo "FAIL: \$\*" \| tee -a "\$LOGS/fde\.verdict"; exit 1; \}$',
                     after_logs, re.M), "the script's own FAIL lines reach the pool too"


# --------------------------------------------------------------------------
# First-boot setup: tools/test_setup_boot.sh and its metadata service
# --------------------------------------------------------------------------

import imds_fixture  # noqa: E402


def test_the_metadata_fixture_answers_only_imdsv2():
    pages = {"/latest/meta-data/local-hostname": "host", imds_fixture.USER_DATA_PATH: "login-key = k"}
    token = {imds_fixture.TOKEN_HEADER: imds_fixture.TOKEN}
    ttl = {imds_fixture.TTL_HEADER: "60"}

    def check(method, path, headers, want):
        assert imds_fixture.answer(method, path, headers, pages) == want

    name = "/latest/meta-data/local-hostname"
    assert_rows(check, [
        ("a token", ("PUT", imds_fixture.TOKEN_PATH, ttl, (200, imds_fixture.TOKEN))),
        ("no ttl", ("PUT", imds_fixture.TOKEN_PATH, {}, (400, ""))),
        ("IMDSv1", ("GET", name, {}, (401, ""))),
        ("a wrong token", ("GET", name, {imds_fixture.TOKEN_HEADER: "x"}, (401, ""))),
        ("a page", ("GET", name, token, (200, "host"))),
        ("the user data", ("GET", imds_fixture.USER_DATA_PATH, token, (200, "login-key = k"))),
        ("no page", ("GET", "/latest/meta-data/none", token, (404, ""))),
    ])


def test_the_metadata_fixture_reads_a_pages_dir_at_each_request(tmp_path):
    root = tmp_path / "pages"
    (root / "iam" / "security-credentials").mkdir(parents=True)
    (root / "iam" / "security-credentials" / "index").write_text("web-server")
    (root / "local-hostname").write_text("first")
    (tmp_path / "secret").write_text("outside")
    fixed = {"/latest/meta-data/public-keys/0/openssh-key": "ssh-ed25519 A"}
    pages = imds_fixture.PageDir(root, fixed)
    token = {imds_fixture.TOKEN_HEADER: imds_fixture.TOKEN}

    def got(path):
        return imds_fixture.answer("GET", "/latest/meta-data/" + path, token, pages)

    assert got("local-hostname") == (200, "first")
    (root / "local-hostname").write_text("second")
    assert got("local-hostname") == (200, "second"), "read again at each request"
    assert got("iam/security-credentials/") == (200, "web-server"), "a listing is its index"
    assert got("iam/security-credentials/web-server") == (404, "")
    assert got("public-keys/0/openssh-key") == (200, "ssh-ed25519 A"), "--key under --pages"
    assert got("../secret") == (404, ""), "nothing outside DIR"
    (root / "local-hostname").unlink()
    assert got("local-hostname") == (404, ""), "a file taken away is a 404"


REGISTERS = ("CPU#0\r\nRAX=0000000000000000 RBX=0\r\n"
             "RIP=ffffffff80123456 RFL=00000246 [---Z-P-] CPL=0 II=0 A20=1 SMM=0 HLT=1\r\n"
             "CPU#1\r\nRIP=0000000100004321 RFL=00000202 [-------] CPL=3 II=0 A20=1 SMM=0 HLT=0\r\n")


class RegistersQmp:
    """A QMP session whose guest is still up: HMP answers with REGISTERS."""

    def __init__(self):
        self.asked: list[str] = []

    def hmp(self, command: str) -> str:
        self.asked.append(command)
        return REGISTERS


class GoneQmp:
    """A QMP session whose QEMU has exited."""

    def hmp(self, command: str) -> str:
        raise ConnectionResetError("QEMU hung up")


def _never_drawn(boot, passphrase):
    raise fde_session.Failure("the screen never showed the greeter's login")


def test_a_failed_check_carries_where_the_running_guest_is():
    """A stage that times out on a guest still running (the sealed greeter
    that never drew, CI 52798579412) keeps its vCPUs' RIP lines with the
    FAIL: that one occurrence is all a rare stall leaves."""
    qmp = RegistersQmp()
    boot = fde_session.Boot(None, qmp, None, None, 1.0)
    with pytest.raises(fde_session.Failure) as failed:
        fde_session.run_session(_never_drawn, boot, "ab10", None, 2)
    assert str(failed.value) == "the screen never showed the greeter's login"
    assert failed.value.detail == [
        "CPU#0 RIP=ffffffff80123456 RFL=00000246 [---Z-P-] CPL=0 II=0 A20=1 SMM=0 HLT=1",
        "CPU#1 RIP=0000000100004321 RFL=00000202 [-------] CPL=3 II=0 A20=1 SMM=0 HLT=0",
    ]
    assert qmp.asked == ["info registers -a"]


def test_a_failed_check_reads_the_kernel_when_given_its_elf(monkeypatch):
    monkeypatch.setattr(fde_session.stall_dump, "nm_text", lambda elf: "")
    boot = fde_session.Boot(None, RegistersQmp(), None, None, 1.0)
    with pytest.raises(fde_session.Failure) as failed:
        fde_session.run_session(_never_drawn, boot, "ab10", "harland.elf", 2)
    assert len(failed.value.detail) == 3
    assert failed.value.detail[2].startswith("stall dump: no symbol"), "a dump that cannot run says why"


def test_a_failed_check_on_a_guest_that_is_gone_says_so():
    boot = fde_session.Boot(None, GoneQmp(), None, None, 1.0)
    with pytest.raises(fde_session.Failure) as failed:
        fde_session.run_session(_never_drawn, boot, "ab10", None, 2)
    assert failed.value.detail == ["no guest state: QEMU hung up"]


def test_a_passing_session_reads_nothing_of_the_guest():
    qmp = RegistersQmp()
    boot = fde_session.Boot(None, qmp, None, None, 1.0)
    fde_session.run_session(lambda b, p: None, boot, "ab10", None, 2)
    assert qmp.asked == []


def test_the_fail_line_is_followed_by_the_guest_state(capsys):
    failed = fde_session.Failure("the screen never showed the greeter's login")
    failed.detail = ["CPU#0 RIP=ffffffff80123456 HLT=1"]
    fde_session.report(failed)
    assert capsys.readouterr().out == (
        "FAIL: the screen never showed the greeter's login\n"
        "----- the guest at the failure (harland tools/stall_dump.py) -----\n"
        "CPU#0 RIP=ffffffff80123456 HLT=1\n")
    fde_session.report(fde_session.Failure("QEMU never connected its serial port"))
    assert capsys.readouterr().out == "FAIL: QEMU never connected its serial port\n"


def test_the_boot_script_gives_the_driver_the_kernel_it_booted():
    script = (INDIUM / "tools" / "test_fde_boot.sh").read_text()
    assert '--kernel-elf "$KERNEL_ELF"' in script
