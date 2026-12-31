#!/usr/bin/env python3
"""
Create an initramfs TAR image for Harland.

Creates a TAR archive containing:
- /bin/* - User programs
- /test/* - Test fixtures (AGAST #5092)
- /etc/* - Configuration files: hostname, and /etc/os-release and the motd
  naming the Indium version
  (projects/indium/tools/indium_version.py; INDIUM_VERSION overrides it)
- /etc/ssl/certs/ca-certificates.crt, /etc/ssl/cert.pem - the pinned CA
  bundle (AGAST #6082)
- /share/zoneinfo/* - the pinned IANA zone files, and /etc/localtime
- /share/fonts/JetBrainsMonoNL-Regular.ttf - the face prism rasterizes
- /etc/services/*.toml - the services init's svcd supervises
  (projects/indium/services, or --services DIR)
- /etc/keys/dev/, /etc/keys/dev-signer/ - with --dev-keys only: the
  development signing chain (tools/pkgkeys.py dev-root)
- each --layer: a prebuilt tar segment appended as is (the Indium image's
  src layer, projects/indium/tools/src_layer.py)
"""

import argparse
import os
import re
import tarfile
import tempfile
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "indium" / "tools"))
import indium_version  # noqa: E402

# The IANA zone files this image ships at /share/zoneinfo, from the
# harland project's pinned subset (docs/ZONEINFO.md), which ritzlib.tz
# reads there.
ZONEINFO_DIR = Path(__file__).resolve().parent.parent / "zoneinfo"

# The Mozilla-derived trust root bundle this image ships at
# /etc/ssl/certs/ca-certificates.crt, from cryptosec's pinned copy
# (cryptosec/certs/README.md). Without it, a guest TLS client (steven, grab)
# has nothing to verify a server certificate against.
CA_BUNDLE_PATH = (Path(__file__).resolve().parent.parent.parent
                   / "cryptosec" / "certs" / "ca-certificates.crt")

# sshd's service manifest, shipped at /etc/sshd/sshd.toml: the boot word
# sshd=on starts a svcd on /etc/sshd (indium's src/init_modes.ritz).
SSHD_MANIFEST_PATH = (Path(__file__).resolve().parent.parent.parent
                      / "ssh" / "etc" / "sshd.toml")
SSHD_MANIFEST_DEST = "./etc/sshd/sshd.toml"
# authd's service manifest, shipped at /etc/logins/authd.toml: a mode whose
# users log in starts a svcd of its own on that directory
# (projects/indium/src/init_logins.ritz).
AUTHD_MANIFEST_PATH = (Path(__file__).resolve().parent.parent.parent
                       / "authd" / "etc" / "authd.toml")
AUTHD_MANIFEST_DEST = "./etc/logins/authd.toml"

# indium's boot-suite manifests, shipped at /etc/suites/NAME.suite: the boot
# word suite=NAME runs one (indium's src/boot_suite.ritz).
SUITES_DIR = (Path(__file__).resolve().parent.parent.parent
              / "indium" / "suites")
SUITES_DEST = "./etc/suites"

# The image's service manifests, shipped at /etc/services/NAME.toml: the svcd
# init starts beside mode=shell, mode=prism and mode=prism-v2 supervises them
# (indium's src/init_modes.ritz). `--services DIR` ships DIR's instead.
SERVICES_DIR = (Path(__file__).resolve().parent.parent.parent
                / "indium" / "services")
SERVICES_DEST = "./etc/services"

# Where `--dev-keys` puts the development chain (tools/pkgkeys.py dev-root):
# the root record svcd trusts a DEV-signed binary on, and the release key
# and cert /bin/pkgsign signs with. The root's secret key is not shipped.
DEV_KEY_DESTS = (
    ("root.pub", "/etc/keys/dev/root.pub"),
    ("release.cert", "/etc/keys/dev-signer/release.cert"),
    ("release.key", "/etc/keys/dev-signer/release.key"),
)

# The terminal's face, which prism's session, terminal and unlock prompt
# rasterize at run time (angelo's MonoFont; prism term/font.ritz
# MONO_FONT_PATH), from angelo's copy (SIL OFL, angelo/fonts/OFL.txt).
MONO_FONT_PATH = (Path(__file__).resolve().parent.parent.parent
                  / "angelo" / "fonts" / "JetBrainsMonoNL-Regular.ttf")
MONO_FONT_DEST = "/share/fonts/JetBrainsMonoNL-Regular.ttf"


# The kernel's initramfs loader, whose MAX_FILE_SIZE is the largest file it
# loads: it skips a larger one, so the program is missing at run time.
KERNEL_LOADER = (Path(__file__).resolve().parent.parent
                 / "kernel" / "src" / "fs" / "initramfs.ritz")


def kernel_file_limit(loader: Path = KERNEL_LOADER) -> int:
    """The largest file, in bytes, the kernel at `loader` loads from an
    image."""
    found = re.search(r"^const MAX_FILE_SIZE: u64 = (\d+)", loader.read_text(), re.MULTILINE)
    if found is None:
        raise SystemExit(f"mkinitramfs: {loader}: no `const MAX_FILE_SIZE: u64 = N`")
    return int(found.group(1))


FILE_LIMIT = kernel_file_limit()


def _check_size(info: tarfile.TarInfo, where: str = "") -> None:
    """Refuse a regular file the kernel would not load, naming it."""
    if info.isreg() and info.size > FILE_LIMIT:
        raise SystemExit(
            f"mkinitramfs: {where}{info.name}: {info.size} bytes, over the "
            f"{FILE_LIMIT} the kernel loads (MAX_FILE_SIZE in {KERNEL_LOADER.name})")


def _reproducible(info: tarfile.TarInfo) -> tarfile.TarInfo:
    """Drop what differs between two packs of the same files: the time each
    was written and who owns it. The same inputs then pack to the same
    bytes, so an unchanged image is not replaced and two boots can be shown
    to load one image. A file the kernel would not load is refused here,
    before its bytes are read."""
    _check_size(info)
    info.mtime = 0
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    if info.isdir():
        info.mode = _dir_mode(info.name, info.mode)
    return info


# Harland keeps an archive directory's mode, sticky bit included. A packed
# directory is 0755 whatever the build host's umask made it; a sticky one,
# and the image's /tmp (the kernel's TMP_MODE), are 01777 as on Linux.
DIR_MODE = 0o755
SHARED_DIR_MODE = 0o1777
TMP_ARCNAME = "./tmp"


def _dir_mode(arcname: str, mode: int) -> int:
    if mode & 0o1000 or arcname.rstrip("/") == TMP_ARCNAME:
        return SHARED_DIR_MODE
    return DIR_MODE


def _reproducible_mode(mode: int):
    """`_reproducible`, with the entry's mode fixed at `mode` rather than
    whatever the host checked the source file out with. Used for a vendored
    file an unprivileged user job must be able to read (the CA bundle,
    AGAST #6082): the pack must not depend on the build host's umask."""
    def keep(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info = _reproducible(info)
        info.mode = mode
        return info
    return keep


def _add_text(tar: tarfile.TarFile, tmpdir: Path, arcname: str, text: str) -> None:
    """One generated text file at `arcname`, readable by every user job."""
    path = tmpdir / "generated"
    path.write_text(text)
    tar.add(str(path), arcname=arcname, filter=_reproducible_mode(0o644))


def _find_elf(name: str, dirs: tuple[Path, ...]) -> Path | None:
    """The first <dir>/NAME.elf that exists."""
    for d in dirs:
        candidate = d / f"{name}.elf"
        if candidate.is_file():
            return candidate
    return None


def _split_spec(spec: str) -> tuple[Path, str]:
    """`SRC:DEST` from --file/--dir: SRC on this host, DEST in the image."""
    src, sep, dest = spec.partition(":")
    if not sep or not src or not dest:
        raise SystemExit(f"mkinitramfs: expected SRC:DEST, got {spec!r}")
    return Path(src), dest


def _add_parent_dirs(tar: tarfile.TarFile, added: set[str], dest: str) -> None:
    """Add every missing ancestor directory of image path `dest`.

    The kernel's initramfs loader creates a directory when it reads a
    directory entry; it does not create the parents, so `./share/ritzlib`
    needs `./share` first (AGAST #5094)."""
    parts = [p for p in dest.strip("/").split("/")[:-1] if p]
    for i in range(len(parts)):
        name = "./" + "/".join(parts[:i + 1])
        if name in added:
            continue
        info = tarfile.TarInfo(name=name)
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
        tar.addfile(info)
        added.add(name)


# A Ritz package's build output, which a host that built the package in
# place has inside the tree --dir packs. It is not source, and ritzlib's
# alone (libritzlib.a) does not fit the 64 MiB dev-box disk.
BUILD_DIR_NAME = "build"


def _without_build_output(root: str):
    """A tarfile filter for the tree packed at `root`: it drops a build/
    directory below `root`, and everything under it."""
    def keep(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
        below = info.name[len(root):].split("/")
        return None if BUILD_DIR_NAME in below else info
    return keep


def _reproducible_without_build_output(root: str):
    """Both filters: a tree packed at `root` without its build/ output, its
    entries' times and owners dropped."""
    without_build = _without_build_output(root)
    def keep(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
        kept = without_build(info)
        return None if kept is None else _reproducible(kept)
    return keep


def _add_extra(tar: tarfile.TarFile, specs: list[str], added: set[str],
               directory: bool) -> None:
    """`--file SRC:DEST` / `--dir SRC:DEST`: one host file or a whole host
    directory tree at DEST in the image (the toolchain's runtime shim,
    linker script and ritzlib sources, AGAST #5094). A tree is packed
    without its build/ output."""
    for spec in specs:
        src, dest = _split_spec(spec)
        if directory and not src.is_dir():
            raise SystemExit(f"mkinitramfs: --dir {spec}: {src} is not a directory")
        if not directory and not src.is_file():
            raise SystemExit(f"mkinitramfs: --file {spec}: {src} is not a file")
        _add_parent_dirs(tar, added, dest)
        arcname = "./" + dest.strip("/")
        tar.add(src, arcname=arcname, recursive=directory,
                filter=_reproducible_without_build_output(arcname) if directory else _reproducible)
        added.add(arcname)


def _layer_end(layer: Path) -> int:
    """The byte offset just past `layer`'s last member: where its
    end-of-archive blocks begin. A member the kernel would not load is
    refused."""
    try:
        with tarfile.open(layer, "r:") as tar:
            members = tar.getmembers()
    except (OSError, tarfile.TarError) as exc:
        raise SystemExit(f"mkinitramfs: --layer {layer}: not a tar archive ({exc})")
    for member in members:
        _check_size(member, f"--layer {layer}: ")
    if not members:
        return 0
    last = members[-1]
    return last.offset_data + -(-last.size // tarfile.BLOCKSIZE) * tarfile.BLOCKSIZE


def _append_layers(tar_path: Path, body_end: int, layers: list[Path]) -> None:
    """Rewrite the archive at `tar_path` as its members up to `body_end`, then
    each layer's members, then one end-of-archive: a single archive the
    kernel walks to its first zero block."""
    with open(tar_path, "r+b") as out:
        out.truncate(body_end)
        out.seek(body_end)
        for layer in layers:
            end = _layer_end(layer)
            with open(layer, "rb") as src:
                remaining = end
                while remaining > 0:
                    chunk = src.read(min(remaining, 1 << 20))
                    if not chunk:
                        raise SystemExit(f"mkinitramfs: --layer {layer}: truncated")
                    out.write(chunk)
                    remaining -= len(chunk)
        size = out.tell() + 2 * tarfile.BLOCKSIZE
        size += -size % tarfile.RECORDSIZE
        out.write(bytes(size - out.tell()))


def _dev_key_files(keys: Path) -> list[str]:
    """`--dev-keys DIR`'s files as `SRC:DEST` specs, after making the chain
    in DIR if it holds none. Made once and reused, so two packs of one tree
    give the same image."""
    if not (keys / "root.pub").is_file():
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import pkgkeys
        print(f"  {pkgkeys.make_dev_root(keys)}")
    return [f"{keys / name}:{dest}" for name, dest in DEV_KEY_DESTS]


def create_initramfs(bin_dir: Path, output: Path, extra_files: dict = None,
                     init: str | None = None, test_dir: Path | None = None,
                     files: list[str] = (), dirs: list[str] = (),
                     zoneinfo: Path | None = None,
                     localtime: str = "UTC",
                     ca_bundle: Path | None = None,
                     layers: list[Path] = (),
                     version: "indium_version.Version | None" = None,
                     suites_dir: Path = SUITES_DIR,
                     services: Path | None = None,
                     dev_keys: Path | None = None):
    """Create an initramfs TAR archive.

    Args:
        bin_dir: Directory containing the user ELF binaries (/bin)
        output: Output TAR file path (or qcow2 if write_to_disk is True)
        extra_files: Dict of {path: content} for additional files
        init: Name of the ELF (bin_dir/NAME.elf, else test_dir/NAME.elf) to
              install as /bin/init in place of init.elf, e.g.
              "ritz_check", a /test fixture, as the boot's one program;
              None: init.elf, which picks its mode from the boot command
              line.
        test_dir: Directory containing the test fixtures (/test, AGAST
                  #5092). None or a missing directory: no /test entries.
        files: `SRC:DEST` host files to add at image path DEST.
        dirs: `SRC:DEST` host directory trees to add at image path DEST.
        zoneinfo: Directory tree installed at /share/zoneinfo; None
                  means the harland project's pinned subset. A missing
                  directory adds nothing.
        localtime: The file under `zoneinfo` installed as /etc/localtime.
        ca_bundle: PEM file installed at /etc/ssl/certs/ca-certificates.crt
                   and /etc/ssl/cert.pem; None means cryptosec's pinned
                   bundle (AGAST #6082). A missing file adds nothing; an
                   explicit path that is not a file is an error.
        layers: Tar segments appended after everything above, in order. A
                layer's directories come before its files, and a hard link
                after the file it names.
        version: The Indium version /etc/os-release and the motd name; None
                 means indium_version.py's for this repository.
        suites_dir: The boot-suite manifests shipped at /etc/suites.
        services: Directory whose *.toml are installed at /etc/services;
                  None means the image's own (SERVICES_DIR), none when that
                  is missing; an explicit path that is not a directory is
                  an error.
        dev_keys: Directory holding the development chain, made there by
                  pkgkeys.py when it holds none; its public root and its
                  release key and cert are installed under /etc/keys. None:
                  no keys (every image but the developer's).
    """
    if version is None:
        try:
            version = indium_version.compute(indium_version.default_root())
        except indium_version.VersionError as e:
            raise SystemExit(f"mkinitramfs: no image version: {e}")
    if services is not None and not services.is_dir():
        raise SystemExit(f"mkinitramfs: --services {services}: not a directory")
    services = SERVICES_DIR if services is None else services
    dev_key_files = [] if dev_keys is None else _dev_key_files(dev_keys)
    search = (bin_dir,) if test_dir is None else (bin_dir, test_dir)
    init_elf = None
    if init:
        init_elf = _find_elf(init, search)
        if init_elf is None:
            raise SystemExit(
                f"mkinitramfs: --init {init}: no {init}.elf in "
                + " or ".join(str(d) for d in search))
    print(f"Creating initramfs: {output}")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir = Path(tmpdir)
        tar_path = tmpdir / "initramfs.tar"

        # Create TAR archive (USTAR format, no PAX headers)
        with tarfile.open(tar_path, "w", format=tarfile.USTAR_FORMAT) as tar:
            # Helper to add a directory entry
            def add_dir(name):
                info = tarfile.TarInfo(name=name)
                info.type = tarfile.DIRTYPE
                info.mode = _dir_mode(name, DIR_MODE)
                tar.addfile(info)

            # Add directory structure first (required by Harland kernel)
            print("  Adding directories...")
            # /test only in an image given the test layer: the shipped
            # image has none.
            base_dirs = ["./etc", "./bin", "./tmp"]
            if test_dir is not None:
                base_dirs.insert(2, "./test")
            added = set(base_dirs)
            for d in base_dirs:
                add_dir(d)

            # Add /etc files
            print("  Adding /etc...")

            _add_text(tar, tmpdir, "./etc/hostname", "harland\n")
            _add_text(tar, tmpdir, "./etc/motd", indium_version.motd(version))
            _add_text(tar, tmpdir, "./etc/os-release", indium_version.os_release(version))

            # /share/zoneinfo and /etc/localtime: the pinned IANA data
            # ritzlib.tz loads on Harland, which has no host zoneinfo.
            zones = ZONEINFO_DIR if zoneinfo is None else zoneinfo
            if zones.is_dir():
                print("  Adding /share/zoneinfo...")
                _add_extra(tar, [f"{zones}:/share/zoneinfo"], added,
                           directory=True)
                local_file = zones / localtime
                if not local_file.is_file():
                    raise SystemExit(
                        f"mkinitramfs: --localtime {localtime}: "
                        f"no {local_file}")
                _add_extra(tar, [f"{local_file}:/etc/localtime"], added,
                           directory=False)
            elif zoneinfo is not None:
                raise SystemExit(
                    f"mkinitramfs: --zoneinfo-dir {zoneinfo}: not a directory")

            # /etc/ssl/certs/ca-certificates.crt and /etc/ssl/cert.pem: the
            # pinned Mozilla trust root bundle cryptosec's ca_store looks for
            # (cryptosec/certs/README.md). Both are plain
            # copies of the same file, not a link to it: Harland has no
            # symbolic links. Readable by every user job, not only root
            # (mode fixed at 0644 regardless of how the host checked the
            # source file out).
            bundle = CA_BUNDLE_PATH if ca_bundle is None else ca_bundle
            if bundle.is_file():
                print("  Adding /etc/ssl...")
                add_dir("./etc/ssl")
                add_dir("./etc/ssl/certs")
                added.add("./etc/ssl")
                added.add("./etc/ssl/certs")
                tar.add(str(bundle), arcname="./etc/ssl/certs/ca-certificates.crt",
                         filter=_reproducible_mode(0o644))
                tar.add(str(bundle), arcname="./etc/ssl/cert.pem",
                         filter=_reproducible_mode(0o644))
            elif ca_bundle is not None:
                raise SystemExit(
                    f"mkinitramfs: --ca-bundle {ca_bundle}: not a file")

            # sshd's manifest, for the svcd sshd=on starts, and authd's.
            for path, dest in ((SSHD_MANIFEST_PATH, SSHD_MANIFEST_DEST),
                               (AUTHD_MANIFEST_PATH, AUTHD_MANIFEST_DEST)):
                if path.is_file():
                    add_dir(os.path.dirname(dest))
                    added.add(os.path.dirname(dest))
                    tar.add(str(path), arcname=dest, filter=_reproducible_mode(0o644))

            # The boot suites' manifests.
            suites = sorted(Path(suites_dir).glob("*.suite"))
            if suites:
                add_dir(SUITES_DEST)
                added.add(SUITES_DEST)
                for manifest in suites:
                    tar.add(str(manifest), arcname=f"{SUITES_DEST}/{manifest.name}",
                            filter=_reproducible_mode(0o644))

            # The service manifests the services' svcd reads.
            add_dir(SERVICES_DEST)
            added.add(SERVICES_DEST)
            for manifest in sorted(services.glob("*.toml")):
                tar.add(str(manifest), arcname=f"{SERVICES_DEST}/{manifest.name}",
                        filter=_reproducible_mode(0o644))

            # The development chain, for the developer image.
            _add_extra(tar, dev_key_files, added, directory=False)

            # The terminal face, readable by every user job.
            if MONO_FONT_PATH.is_file():
                print("  Adding /share/fonts...")
                _add_parent_dirs(tar, added, MONO_FONT_DEST)
                arcname = "." + MONO_FONT_DEST
                tar.add(str(MONO_FONT_PATH), arcname=arcname,
                        filter=_reproducible_mode(0o644))
                added.add(arcname)

            # Add user binaries
            init_installed = False
            if bin_dir.exists():
                print(f"  Adding binaries from {bin_dir}...")
                for elf in sorted(bin_dir.glob("*.elf")):
                    if elf.name == "harland.elf":
                        continue  # Skip kernel
                    # Remove .elf extension for /bin name
                    bin_name = elf.stem
                    src = elf
                    if bin_name == "init" and init_elf is not None:
                        src = init_elf
                        init_installed = True
                    print(f"    /bin/{bin_name}" + (f" ({src.name})" if src != elf else ""))
                    tar.add(str(src), arcname=f"./bin/{bin_name}", filter=_reproducible)
            # An --init ELF need not come from bin_dir's init.elf: ritz_check
            # is a /test fixture installed as /bin/init.
            if init_elf is not None and not init_installed:
                print(f"    /bin/init ({init_elf.name})")
                tar.add(str(init_elf), arcname="./bin/init", filter=_reproducible)

            # Add test fixtures: /test is init's Tier-1 suite's
            # and the boot scripts' home, never /bin's.
            if test_dir is not None and test_dir.exists():
                print(f"  Adding fixtures from {test_dir}...")
                for elf in sorted(test_dir.glob("*.elf")):
                    if elf.name == "harland.elf" or elf.name == "init.elf":
                        continue
                    print(f"    /test/{elf.stem}")
                    tar.add(str(elf), arcname=f"./test/{elf.stem}", filter=_reproducible)

            # Add any extra files
            if extra_files:
                for path, content in extra_files.items():
                    extra_path = tmpdir / "extra"
                    extra_path.write_text(content)
                    tar.add(str(extra_path), arcname=f".{path}", filter=_reproducible)

            # Host files and directory trees at fixed image paths (the
            # Harland link's runtime shim, linker script and ritzlib
            # sources).
            if files or dirs:
                print("  Adding toolchain files...")
                _add_extra(tar, list(files), added, directory=False)
                _add_extra(tar, list(dirs), added, directory=True)
            body_end = tar.offset

        if layers:
            print("  Appending layers...")
            for layer in layers:
                print(f"    {layer}")
            _append_layers(tar_path, body_end, list(layers))

        # Check output type
        if output.suffix == ".qcow2":
            # Write TAR to qcow2 image
            print(f"  Writing to QCOW2 image...")

            # Create raw image from TAR
            tar_size = tar_path.stat().st_size
            # Round up to 1MB boundary
            image_size = ((tar_size + 1024*1024 - 1) // (1024*1024)) * 1024*1024
            image_size = max(image_size, 64 * 1024 * 1024)  # Minimum 64MB

            raw_path = tmpdir / "initramfs.raw"

            # Create raw image with TAR contents
            with open(raw_path, "wb") as f:
                with open(tar_path, "rb") as tar_file:
                    f.write(tar_file.read())
                # Pad to image_size
                f.truncate(image_size)

            # Convert to QCOW2
            subprocess.run([
                "qemu-img", "convert", "-f", "raw", "-O", "qcow2",
                str(raw_path), str(output)
            ], check=True)
        else:
            # Just copy the TAR file
            import shutil
            shutil.copy(tar_path, output)

        # Print stats
        tar_size = tar_path.stat().st_size
        print(f"  TAR size: {tar_size} bytes ({tar_size // 1024} KB)")

    print(f"  Created: {output}")


def main():
    parser = argparse.ArgumentParser(description="Create initramfs for Harland")
    parser.add_argument("--bin-dir", type=Path, required=True,
                        help="Directory containing user ELF binaries")
    parser.add_argument("--test-dir", type=Path,
                        help="Directory containing test fixtures for /test "
                             "(AGAST #5092)")
    parser.add_argument("--output", type=Path, required=True,
                        help="Output file (.tar or .qcow2)")
    parser.add_argument("--init", metavar="NAME",
                        help="install BIN_DIR/NAME.elf (else TEST_DIR/NAME.elf) "
                             "as /bin/init (e.g. ritz_check: a /test fixture "
                             "as the boot's one program)")
    parser.add_argument("--file", action="append", default=[], metavar="SRC:DEST",
                        help="add one host file at image path DEST (repeatable)")
    parser.add_argument("--dir", action="append", default=[], metavar="SRC:DEST",
                        help="add a host directory tree at image path DEST "
                             "(repeatable)")
    parser.add_argument("--layer", action="append", default=[], type=Path,
                        metavar="TAR",
                        help="append a prebuilt tar segment's entries "
                             "(repeatable, in order)")
    parser.add_argument("--zoneinfo-dir", type=Path, metavar="SRC",
                        help="host tree installed at /share/zoneinfo "
                             "(default: harland/zoneinfo)")
    parser.add_argument("--localtime", metavar="NAME", default="UTC",
                        help="file under the zoneinfo tree installed as "
                             "/etc/localtime (default: UTC)")
    parser.add_argument("--ca-bundle", type=Path, metavar="SRC",
                        help="PEM file installed at "
                             "/etc/ssl/certs/ca-certificates.crt and "
                             "/etc/ssl/cert.pem (default: cryptosec's "
                             "pinned bundle)")
    parser.add_argument("--suites-dir", type=Path, metavar="DIR", default=SUITES_DIR,
                        help="the boot-suite manifests shipped at /etc/suites "
                             "(default: projects/indium/suites; boot_suite.sh "
                             "passes one shard's)")
    parser.add_argument("--services", type=Path, metavar="DIR",
                        help="install DIR/*.toml at /etc/services (default: "
                             "the image's own, projects/indium/services)")
    parser.add_argument("--dev-keys", type=Path, metavar="DIR",
                        help="install the development signing chain kept in "
                             "DIR under /etc/keys, making it there first if "
                             "DIR holds none (the developer image's)")

    args = parser.parse_args()

    create_initramfs(args.bin_dir, args.output, init=args.init,
                     test_dir=args.test_dir,
                     files=args.file, dirs=args.dir,
                     zoneinfo=args.zoneinfo_dir, localtime=args.localtime,
                     ca_bundle=args.ca_bundle,
                     layers=args.layer, suites_dir=args.suites_dir,
                     services=args.services, dev_keys=args.dev_keys)
    return 0


if __name__ == "__main__":
    exit(main())
