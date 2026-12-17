#!/usr/bin/env python3
"""fde_image.py - the one recipe for an Indium encrypted data volume.

FULL_DISK_ENCRYPTION.md's E3.3. The volume is a raw image whose first and
last 64 KiB are the FDE primary and backup headers; the formatter (E3.1,
agast #5608, cryptosec's hosted `fde_format`) draws the master key and
volume uuid and writes both copies. This tool owns everything around the
formatter, and it is the only place the passphrase is read:

  * the passphrase comes from a file supplied out of band, or from stdin for
    the test-key mode; it is never a command-line argument and never an
    environment variable, so it cannot reach `ps`, a build log or a crash
    dump's argv;
  * a passphrase file git tracks is refused: the secret does not live in
    the repository;
  * after the formatter returns, the header magic is checked at both
    regions, so a formatter that silently wrote nothing cannot produce a
    volume that only fails at boot;
  * `test-key` generates the known-key test passphrase once under build/
    (git-ignored) and reuses it, so a boot gate knows the key while no
    committed file contains it;
  * a fixed Argon2id cost (`--kdf-*`) is accepted only with `--test-volume`:
    the known-key volume takes a small cost so the guest's unlock time does
    not depend on the build host, and a real volume cannot get one by
    accident. Without a cost the formatter calibrates on the host.

Formatter contract (also projects/indium/docs/FDE_IMAGE.md):

    <formatter> format --volume PATH --size BYTES --passphrase-stdin
                [--memory-kib KIB --passes N --lanes N]

It reads the passphrase from stdin as one line (the trailing newline is a
terminator, not part of the secret), writes the primary header at offset 0
and the backup at BYTES - 65536, and exits 0 on success. Nothing secret is
printed, so its report (the cost it chose among it) is passed through.

Usage:
    fde_image.py build --output PATH --size BYTES --formatter PATH
                       --passphrase-file PATH [--force]
                       [--kdf-memory-kib KIB --kdf-passes N --kdf-lanes N
                        --test-volume]
    fde_image.py test-key --output PATH

Exit: 0 done; 1 a refused or failed build; 2 usage. Standard library only.
"""

from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
from pathlib import Path

HEADER_REGION_BYTES = 65536
MAGIC = b"RZFDE001"
SECTOR_BYTES = 512
# A volume needs room for both header regions and at least one sector.
MIN_BYTES = 2 * HEADER_REGION_BYTES + SECTOR_BYTES
TEST_KEY_BYTES = 32
# The unlock prompt takes at most this many bytes (cryptosec fde_unlock).
MAX_PASSPHRASE_BYTES = 128

EXIT_FAIL = 1
EXIT_USAGE = 2


class RecipeError(Exception):
    """A build that must not happen, or a formatter that did not finish."""


def parse_size(text: str) -> int:
    """Bytes from `512`, `512K`, `512M` or `512G` (binary suffixes)."""
    s = text.strip().upper()
    scale = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}
    if s and s[-1] in scale:
        suffix, digits = scale[s[-1]], s[:-1]
    else:
        suffix, digits = 1, s
    if not digits.isdigit():
        raise RecipeError(f"bad size: {text!r} (use bytes, K, M or G)")
    size = int(digits) * suffix
    if size < MIN_BYTES:
        raise RecipeError(
            f"size {text} is too small: the two 64 KiB header regions and a "
            f"sector need at least {MIN_BYTES} bytes")
    if size % SECTOR_BYTES:
        raise RecipeError(f"size {text} is not a multiple of {SECTOR_BYTES}")
    return size


def _existing_ancestor(path: Path) -> Path:
    p = path.resolve()
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


def _git_tracked(path: Path) -> bool:
    """True when git in the file's repository tracks `path`.

    A path outside any repository, or one that does not exist yet, is not
    tracked. `git ls-files --error-unmatch` is the one check: it reads the
    index, so an ignored `build/` file is not tracked even if it exists.
    """
    anchor = _existing_ancestor(path)
    if anchor.is_file():
        anchor = anchor.parent
    top = subprocess.run(["git", "-C", str(anchor), "rev-parse",
                          "--show-toplevel"],
                         capture_output=True, text=True)
    if top.returncode != 0:
        return False
    root = Path(top.stdout.strip())
    try:
        rel = path.resolve().relative_to(root)
    except ValueError:
        return False
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--error-unmatch", "--", str(rel)],
        capture_output=True)
    return listed.returncode == 0


def positive_int(text: str) -> int:
    """An argparse type: a whole number above zero."""
    if not text.isdigit() or int(text) == 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number above 0")
    return int(text)


def kdf_cost_args(args: argparse.Namespace) -> list[str]:
    """The formatter's cost flags, or none to let it calibrate.

    A fixed cost is for the known-key test volume only: it is refused
    without --test-volume, and --test-volume is refused without all three
    values, so neither half can be given alone.
    """
    cost = {"--memory-kib": args.kdf_memory_kib, "--passes": args.kdf_passes,
            "--lanes": args.kdf_lanes}
    given = [v for v in cost.values() if v is not None]
    if not given and not args.test_volume:
        return []
    if not args.test_volume:
        raise RecipeError(
            "a fixed Argon2id cost is for a test volume only; pass "
            "--test-volume to build one, or no --kdf-* option to let the "
            "formatter calibrate a real volume's cost")
    if len(given) != len(cost):
        raise RecipeError(
            "--test-volume takes all three of --kdf-memory-kib, --kdf-passes "
            "and --kdf-lanes")
    return [w for flag, v in cost.items() for w in (flag, str(v))]


def read_passphrase(path: Path) -> bytes:
    """The secret, with one trailing newline removed. Never logged."""
    if not path.is_file():
        raise RecipeError(f"passphrase file not found: {path}")
    data = path.read_bytes()
    if data.endswith(b"\n"):
        data = data[:-1]
    if data.endswith(b"\r"):
        data = data[:-1]
    if not data:
        raise RecipeError(f"passphrase file is empty: {path}")
    if b"\n" in data or b"\r" in data:
        raise RecipeError(
            f"passphrase file holds more than one line: {path}\n"
            "  the formatter reads one line from stdin")
    if len(data) > MAX_PASSPHRASE_BYTES:
        raise RecipeError(
            f"passphrase file is over {MAX_PASSPHRASE_BYTES} bytes: {path}")
    mode = path.stat().st_mode & 0o777
    if mode & 0o077:
        print(f"warning: {path} is readable beyond its owner (mode "
              f"{mode:04o}); passphrases want 0600", file=sys.stderr)
    return data


def verify_headers(path: Path, size: int) -> None:
    """The formatter wrote both copies, or the build fails now, not at boot."""
    with open(path, "rb") as f:
        primary = f.read(len(MAGIC))
        f.seek(size - HEADER_REGION_BYTES)
        backup = f.read(len(MAGIC))
    if primary != MAGIC or backup != MAGIC:
        raise RecipeError(
            f"{path} has no FDE header at offset 0 or at "
            f"{size - HEADER_REGION_BYTES}; the formatter did not format it")


def cmd_build(args: argparse.Namespace) -> int:
    out = Path(args.output)
    if _git_tracked(out):
        raise RecipeError(f"refusing to overwrite a git-tracked file: {out}")
    if out.exists() and not out.is_file():
        raise RecipeError(f"{out} exists and is not a file")
    if out.exists() and not args.force:
        raise RecipeError(f"{out} exists; pass --force to reformat it")

    formatter = Path(args.formatter)
    if not (formatter.is_file() and os.access(formatter, os.X_OK)):
        raise RecipeError(
            f"formatter not found or not executable: {formatter}\n"
            "  it is E3.1 (#5608), cryptosec's hosted fde_format; build it "
            "with `./rz build cryptosec`, or set --formatter/FDE_FORMAT")

    pp_path = Path(args.passphrase_file)
    if _git_tracked(pp_path):
        raise RecipeError(
            f"passphrase file is tracked by git: {pp_path}\n"
            "  the passphrase is supplied out of band and must never be "
            "committed")
    passphrase = read_passphrase(pp_path)
    size = parse_size(args.size)
    cost = kdf_cost_args(args)

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.name}.tmp.{os.getpid()}")
    try:
        # The recipe makes the sparse file at its published size; the
        # formatter only writes the header regions, so the geometry it
        # records cannot disagree with the device.
        with open(tmp, "wb") as f:
            f.truncate(size)

        cmd = [str(formatter), "format",
               "--volume", str(tmp), "--size", str(size),
               "--passphrase-stdin", *cost]
        try:
            done = subprocess.run(cmd, input=passphrase + b"\n",
                                  capture_output=True)
        except OSError as e:
            raise RecipeError(f"cannot run formatter {formatter}: {e}")
        if done.returncode != 0:
            detail = done.stderr.decode(errors="replace").strip()
            raise RecipeError(
                f"formatter failed on {out} (exit {done.returncode})"
                + (f": {detail}" if detail else ""))

        verify_headers(tmp, size)
        os.replace(tmp, out)
        sys.stdout.write(done.stdout.decode(errors="replace"))
        print(f"encrypted data volume: {out} ({size} bytes, "
              f"payload {size - 2 * HEADER_REGION_BYTES} bytes)")
        return 0
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def cmd_test_key(args: argparse.Namespace) -> int:
    out = Path(args.output)
    if out.exists() and not out.is_file():
        raise RecipeError(f"{out} exists and is not a file")
    if _git_tracked(out):
        raise RecipeError(
            f"refusing to write a test key to a git-tracked file: {out}\n"
            "  the key lives under build/, which is never committed")
    if out.is_file() and out.stat().st_size:
        # Deterministic: every build in this workspace unlocks with the same
        # key until build/ is cleaned. Never reprint the secret.
        print(f"test passphrase: {out} (reused)")
        return 0

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.name}.tmp.{os.getpid()}")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_bytes(TEST_KEY_BYTES).hex().encode() + b"\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, out)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
    print(f"test passphrase: {out} (generated)")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="fde_image.py",
        description="Build Indium's encrypted data volume (FDE E3.3).")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="format an encrypted data volume")
    build.add_argument("--output", required=True,
                       help="the raw volume to write")
    build.add_argument("--size", default="512M",
                       help="volume size: bytes, K, M or G (default 512M)")
    build.add_argument("--formatter", required=True,
                       help="cryptosec's hosted fde_format (#5608)")
    build.add_argument("--passphrase-file", required=True,
                       help="a file outside git holding the passphrase")
    build.add_argument("--force", action="store_true",
                       help="reformat an existing volume")
    build.add_argument("--kdf-memory-kib", type=positive_int, metavar="KIB",
                       help="fixed Argon2id memory (test volumes only)")
    build.add_argument("--kdf-passes", type=positive_int, metavar="N",
                       help="fixed Argon2id passes (test volumes only)")
    build.add_argument("--kdf-lanes", type=positive_int, metavar="N",
                       help="fixed Argon2id lanes (test volumes only)")
    build.add_argument("--test-volume", action="store_true",
                       help="a known-key test volume: allows the fixed "
                            "--kdf-* cost, which it requires")
    build.set_defaults(func=cmd_build)

    key = sub.add_parser("test-key",
                         help="generate/reuse the known-key test passphrase")
    key.add_argument("--output", required=True,
                     help="where under build/ the test key lives")
    key.set_defaults(func=cmd_test_key)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except RecipeError as e:
        print(f"error: {e}", file=sys.stderr)
        return EXIT_FAIL
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
