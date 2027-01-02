#!/usr/bin/env python3
"""The EC2 AMI of an Indium release, from its published disk.

    ec2_ami.py verify     DIR [--root ROOT.pub ...]
    ec2_ami.py register   DIR --cmdline TEXT [options]   # prints the AMI id
    ec2_ami.py release    DIR --cmdline TEXT [options]   # register, launch check, publish
    ec2_ami.py publish    DIR --ami ID
    ec2_ami.py deregister DIR --ami ID

DIR is a release directory: dist/indium-<ver>/ as `make release` wrote it,
or one downloaded from the GitHub release (`-published`, the .img.zst
alone). Before anything is uploaded the disk is checked against SHA256SUMS
(the .zst too, then the disk it decompresses to), and SHA256SUMS against
SHA256SUMS.sig when the directory has one: the AMI is provably the bytes the
release build made (decision R-D2). The signature is added after the AMI
(docs/RELEASE.md, step 5), so a directory without one is registered, saying
so.

The AMI boots a copy of that disk whose harland/cmdline is --cmdline, the
AMI's line (the Makefile's CMDLINE_ami: the serial shell, sshd, the account
from instance metadata, and leave to format the data volume below); every other byte is the release's. It is registered
UEFI + ENA, x86_64, IMDSv2 only, root /dev/xvda from the copy's snapshot,
and a data volume at /dev/sdb, gp3 and EBS-encrypted (decision R-D3), named
indium-<ver>-x86_64 and tagged with the version, commit and both sha256s.
Each AMI made is appended to DIR/ec2.json.

`release` then boots it once with `iac/run.sh --ami` (which walks it through
iac/acceptance.sh and never removes the AMI) and, when that passes, makes it public in that region: by default for
a tagged version only, a dev build staying private. A failed launch check
publishes nothing.

Only the `aws` CLI is used, with its own credentials (the DEFAULT profile or
the AWS_* variables), in account 412381736149 and us-west-2 unless --account
and --region name others; credentials for any other account are refused.
Never from CI. --dry-run makes no AWS call: each is printed as
`DRY aws <argv as JSON>` on stderr and answered from canned output, steered
by DRY_ACCOUNT, DRY_EXISTING (an AMI of that name already there) and
DRY_AMI_FAIL (snapshot|register|publish); a dry run writes ec2.json only
where --ec2-json says.

Exit codes: 0 done; 1 a check or step failed; 2 usage; 3 wrong account;
4 the launch check failed (the AMI stays, private).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
INDIUM = HERE.parent
sys.path.insert(0, str(INDIUM.parent / "harland" / "inventory"))
sys.path.insert(0, str(INDIUM.parent / "harland" / "tools"))

import ebs_snapshot  # noqa: E402
import esp_image  # noqa: E402
import pkgkeys  # noqa: E402

EXPECTED_ACCOUNT = "412381736149"
REGION = "us-west-2"
ARCH = "x86_64"
ROOT_DEVICE = "/dev/xvda"
DATA_DEVICE = "/dev/sdb"
DATA_GIB = 16
PROJECT_TAG = "indium-release"
CMDLINE_FILE = "harland/cmdline"
RUN_SH = INDIUM / "iac" / "run.sh"
DRY_AMI = "ami-0123456789abcdef0"
DRY_SNAPSHOT = "snap-dry"

EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_ACCOUNT = 3
EXIT_LAUNCH = 4


class AmiError(Exception):
    """A check or a step failed; `code` is the exit status."""

    def __init__(self, message: str, code: int = EXIT_FAIL):
        super().__init__(message)
        self.code = code


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def is_dev(version: str) -> bool:
    return "-dev+" in version


def ami_name(version: str) -> str:
    """indium-<version>-x86_64, each character an AMI name may not hold
    (a dev version's `+`) as `-`."""
    return re.sub(r"[^A-Za-z0-9().\-/_]", "-", f"indium-{version}-{ARCH}")


# --- the release directory -----------------------------------------------------------

@dataclass(frozen=True)
class Release:
    dir: Path
    version: str
    commit: str
    image: Path              # the verified disk: DIR's, or decompressed into the work dir
    image_sha256: str
    signed: bool


def read_sums(path: Path) -> dict[str, str]:
    """{name: sha256} from a SHA256SUMS file; AmiError for a line that is
    not `<64 hex>  <name>`."""
    if not path.is_file():
        raise AmiError(f"{path}: missing: a release directory has SHA256SUMS")
    sums: dict[str, str] = {}
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if not line:
            continue
        m = re.fullmatch(r"([0-9a-f]{64})  ([\w.+-]+)", line)
        if not m:
            raise AmiError(f"{path}:{n}: not a SHA256SUMS line")
        sums[m.group(2)] = m.group(1)
    return sums


def check_signature(d: Path, roots: list[Path], version: str) -> bool:
    """True when SHA256SUMS.sig signs exactly SHA256SUMS under one of `roots`;
    False when there is no signature; AmiError otherwise. The development
    root is trusted for a dev version only."""
    sig = d / "SHA256SUMS.sig"
    if not sig.exists():
        print(f"ec2_ami: unsigned: {d.name} has no SHA256SUMS.sig (it is signed after "
              f"the AMI, RELEASE.md step 5); SHA256SUMS alone is checked", file=sys.stderr)
        return False
    if not roots:
        raise AmiError(f"{sig} is there: name the root key it chains to with --root")
    try:
        got = pkgkeys.verify_signed_index(sig.read_bytes(), [r.read_bytes() for r in roots],
                                          int(time.time()), allow_dev=is_dev(version))
    except pkgkeys.ChainError as e:
        raise AmiError(f"{sig}: {e}") from e
    if got.index != (d / "SHA256SUMS").read_bytes():
        raise AmiError(f"{sig} signs another SHA256SUMS than {d / 'SHA256SUMS'}")
    print(f"ec2_ami: signature: OK, release key {pkgkeys.key_id(got.cert.release_key)}",
          file=sys.stderr)
    return True


def _checked(d: Path, sums: dict[str, str], name: str) -> str:
    if name not in sums:
        raise AmiError(f"{d / 'SHA256SUMS'} does not list {name}")
    got = sha256_file(d / name)
    if got != sums[name]:
        raise AmiError(f"{d / name}: sha256 {got} is not SHA256SUMS's {sums[name]}")
    return got


def verify_release(d: Path, roots: list[Path], work: Path, version: str | None = None) -> Release:
    """`d` checked against its SHA256SUMS (and signature), its disk in hand:
    `d`'s own, or the .img.zst's decompressed into `work`."""
    d = Path(d)
    sums = read_sums(d / "SHA256SUMS")
    _checked(d, sums, "manifest.json")
    manifest = json.loads((d / "manifest.json").read_text())
    v = manifest["version"]
    if version is not None and version != v:
        raise AmiError(f"{d}: manifest.json is version {v}, not {version}")
    signed = check_signature(d, roots, v)
    img_name = f"indium-{v}-{ARCH}.img"
    if img_name not in sums:
        raise AmiError(f"{d / 'SHA256SUMS'} does not list {img_name}")
    if (d / img_name).exists():
        image = d / img_name
    else:
        zst = f"{img_name}.zst"
        if not (d / zst).exists():
            raise AmiError(f"{d}: neither {img_name} nor {zst}")
        _checked(d, sums, zst)
        work.mkdir(parents=True, exist_ok=True)
        image = work / img_name
        with open(image, "wb") as out:
            subprocess.run(["zstd", "-q", "-d", "-c", str(d / zst)], stdout=out, check=True)
    got = sha256_file(image)
    if got != sums[img_name]:
        raise AmiError(f"{image} ({img_name}): sha256 {got} is not SHA256SUMS's {sums[img_name]}")
    return Release(d, v, manifest["commit"], image, got, signed)


def ami_disk(release: Release, cmdline: str, work: Path) -> Path:
    """A copy of the release disk whose harland/cmdline is `cmdline`."""
    work.mkdir(parents=True, exist_ok=True)
    out = work / f"indium-{release.version}-{ARCH}-ec2.img"
    shutil.copyfile(release.image, out)
    line = work / "cmdline"
    line.write_text(cmdline + "\n")
    esp_image.put_file(out, CMDLINE_FILE, line)
    return out


# --- AWS ---------------------------------------------------------------------------------

class Aws:
    """The aws CLI in one region and one account, or its dry-run stand-in."""

    def __init__(self, dry: bool, account: str, region: str):
        self.dry = dry
        self.account = account
        self.region = region

    def __call__(self, *args: str) -> dict:
        if self.dry:
            print("DRY aws " + json.dumps(list(args)), file=sys.stderr)
            return self._canned(args)
        p = subprocess.run(["aws", "--region", self.region, "--output", "json", *args],
                           check=False, capture_output=True, text=True)
        if p.returncode != 0:
            raise AmiError(f"aws {' '.join(args[:2])} failed ({p.returncode}): {p.stderr.strip()}")
        return json.loads(p.stdout) if p.stdout.strip() else {}

    def _canned(self, args: tuple[str, ...]) -> dict:
        op = " ".join(args[:2])
        fail = os.environ.get("DRY_AMI_FAIL", "")
        if (op, fail) in (("ec2 register-image", "register"),
                          ("ec2 modify-image-attribute", "publish")):
            raise AmiError(f"aws {op} failed (dry)")
        if op == "sts get-caller-identity":
            return {"Account": os.environ.get("DRY_ACCOUNT", self.account)}
        if op == "ec2 describe-images":
            existing = os.environ.get("DRY_EXISTING")
            return {"Images": [{"ImageId": existing}] if existing else []}
        if op == "ec2 register-image":
            return {"ImageId": DRY_AMI}
        if op == "ec2 describe-snapshots":
            return {"Snapshots": [{"SnapshotId": DRY_SNAPSHOT}]}
        if op == "ec2 get-image-block-public-access-state":
            return {"ImageBlockPublicAccessState": "unblocked"}
        return {}

    def check_account(self) -> None:
        account = self("sts", "get-caller-identity")["Account"]
        if account != self.account:
            raise AmiError(f"AWS account is '{account}', not {self.account}: "
                           f"stopping before anything is created", EXIT_ACCOUNT)

    def upload(self, disk: Path, tags: dict[str, str]) -> str:
        """The snapshot of `disk`. A failed upload deletes whatever snapshot
        it started, found by a tag only this upload carries."""
        upload_id = uuid.uuid4().hex
        tag_args = [f"{k}={v}" for k, v in {**tags, "UploadId": upload_id}.items()]
        try:
            if self.dry:
                print(f"DRY ebs_snapshot.py upload {disk}", file=sys.stderr)
                with contextlib.redirect_stdout(sys.stderr):
                    ebs_snapshot.main(["plan", str(disk)])
                if os.environ.get("DRY_AMI_FAIL") == "snapshot":
                    raise AmiError("ebs_snapshot.py upload failed (dry)")
                return DRY_SNAPSHOT
            return ebs_snapshot.upload(disk, self.region, tag_args,
                                       f"Indium {tags['Version']} AMI root")
        except (AmiError, RuntimeError, subprocess.CalledProcessError) as e:
            found = self("ec2", "describe-snapshots", "--owner-ids", "self",
                         "--filters", f"Name=tag:UploadId,Values={upload_id}")
            for s in found.get("Snapshots", []):
                self.delete_snapshot(s["SnapshotId"])
            raise AmiError(f"snapshot upload failed: {e}") from e

    def delete_snapshot(self, snapshot: str) -> None:
        try:
            self("ec2", "delete-snapshot", "--snapshot-id", snapshot)
            print(f"ec2_ami: deleted {snapshot}", file=sys.stderr)
        except AmiError as e:
            print(f"ec2_ami: LEAK: snapshot {snapshot} not deleted: {e}", file=sys.stderr)


def block_device_mappings(snapshot: str, data_gib: int) -> list[dict]:
    return [
        {"DeviceName": ROOT_DEVICE,
         "Ebs": {"SnapshotId": snapshot, "VolumeType": "gp3", "DeleteOnTermination": True}},
        {"DeviceName": DATA_DEVICE,
         "Ebs": {"VolumeSize": data_gib, "VolumeType": "gp3", "Encrypted": True,
                 "DeleteOnTermination": True}},
    ]


# --- ec2.json -------------------------------------------------------------------------------

def read_records(path: Path) -> list[dict]:
    return json.loads(path.read_text())["amis"] if path.exists() else []


def write_records(path: Path | None, records: list[dict]) -> None:
    if path is None:
        return
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"amis": records}, indent=1, sort_keys=True) + "\n")
    tmp.replace(path)


def update_record(path: Path | None, ami: str, **fields) -> None:
    if path is None:
        return
    records = read_records(path)
    for r in records:
        if r["ami_id"] == ami:
            r.update(fields)
    write_records(path, records)


def recorded(path: Path | None, ami: str) -> dict:
    for r in read_records(path) if path else []:
        if r["ami_id"] == ami:
            return r
    raise AmiError(f"{ami} is not an AMI {path} records: only one made from this release")


# --- the commands -------------------------------------------------------------------------

def register(a: argparse.Namespace, aws: Aws) -> tuple[str, str]:
    """The AMI registered from `a.dir`, and the release's version."""
    with tempfile.TemporaryDirectory(prefix="ec2-ami-") as tmp:
        work = Path(tmp)
        release = verify_release(a.dir, a.root, work, a.version)
        disk = ami_disk(release, a.cmdline, work)
        disk_sha = sha256_file(disk)
        name = ami_name(release.version)
        aws.check_account()
        found = aws("ec2", "describe-images", "--owners", "self",
                    "--filters", f"Name=name,Values={name}")["Images"]
        if found:
            raise AmiError(f"an AMI named {name} is there already: {found[0]['ImageId']}")
        tags = {"Name": name, "Version": release.version, "Commit": release.commit,
                "Sha256": release.image_sha256, "DiskSha256": disk_sha,
                "Cmdline": a.cmdline, "Project": PROJECT_TAG}
        # The upload passes its tags in the CLI's shorthand, which a value
        # holding `=` or `,` (the command line) would break.
        snapshot = aws.upload(disk, {k: tags[k] for k in ("Name", "Version", "Commit", "Project")})
        try:
            image = aws("ec2", "register-image", "--name", name,
                        "--description", f"Indium {release.version} ({release.commit[:12]})",
                        "--architecture", ARCH, "--virtualization-type", "hvm",
                        "--boot-mode", "uefi", "--ena-support",
                        "--root-device-name", ROOT_DEVICE, "--imds-support", "v2.0",
                        "--block-device-mappings",
                        json.dumps(block_device_mappings(snapshot, a.data_gib)),
                        "--tag-specifications",
                        json.dumps([{"ResourceType": "image",
                                     "Tags": [{"Key": k, "Value": v} for k, v in tags.items()]}]))
            ami = image["ImageId"]
            aws("ec2", "wait", "image-available", "--image-ids", ami)
        except AmiError:
            aws.delete_snapshot(snapshot)
            raise
    records = read_records(a.ec2_json) if a.ec2_json else []
    records.append({"region": aws.region, "ami_id": ami, "snapshot_id": snapshot, "name": name,
                    "version": release.version, "commit": release.commit,
                    "image_sha256": release.image_sha256, "disk_sha256": disk_sha,
                    "cmdline": a.cmdline, "signed": release.signed, "public": False,
                    "launch_check": None,
                    "registered": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    write_records(a.ec2_json, records)
    print(f"ec2_ami: registered {ami} ({name}) from {snapshot}", file=sys.stderr)
    return ami, release.version


def publish(a: argparse.Namespace, aws: Aws, ami: str) -> None:
    state = aws("ec2", "get-image-block-public-access-state").get("ImageBlockPublicAccessState")
    if state not in (None, "unblocked"):
        raise AmiError(f"the account blocks public AMIs ({state}): "
                       f"aws ec2 disable-image-block-public-access, then publish again")
    aws("ec2", "modify-image-attribute", "--image-id", ami,
        "--launch-permission", json.dumps({"Add": [{"Group": "all"}]}))
    update_record(a.ec2_json, ami, public=True)
    print(f"ec2_ami: {ami} is public in {aws.region}", file=sys.stderr)


def where(a: argparse.Namespace) -> list[str]:
    """The options that send another command to `a`'s account and region."""
    return ["--account", a.account, "--region", a.region]


def launch_check(a: argparse.Namespace, ami: str) -> int:
    argv = ["bash", str(RUN_SH), "--ami", ami, *(["--dry-run"] if a.dry_run else []),
            *where(a), *a.launch_arg]
    print("ec2_ami: launch check: run.sh " + " ".join(argv[2:]), file=sys.stderr, flush=True)
    return subprocess.run(argv, check=False).returncode


def wants_public(visibility: str, version: str) -> bool:
    return visibility == "public" or (visibility == "auto" and not is_dev(version))


def cmd_release(a: argparse.Namespace, aws: Aws) -> int:
    ami, version = register(a, aws)
    rc = launch_check(a, ami)
    update_record(a.ec2_json, ami, launch_check="passed" if rc == 0 else "failed")
    if rc != 0:
        print(f"ec2_ami: the launch check failed (run.sh exit {rc}): {ami} stays private. "
              f"To remove it: ec2_ami.py deregister {a.dir} --ami {ami} "
              f"{' '.join(where(a))}", file=sys.stderr)
        print(ami)
        return EXIT_LAUNCH
    if wants_public(a.visibility, version):
        publish(a, aws, ami)
    else:
        print(f"ec2_ami: {ami} stays private (--visibility {a.visibility})", file=sys.stderr)
    print(ami)
    return 0


def cmd_deregister(a: argparse.Namespace, aws: Aws) -> int:
    record = recorded(a.ec2_json, a.ami)
    aws.check_account()
    aws("ec2", "deregister-image", "--image-id", a.ami)
    aws.delete_snapshot(record["snapshot_id"])
    update_record(a.ec2_json, a.ami, deregistered=True, public=False)
    return 0


def account_id(text: str) -> str:
    if not re.fullmatch(r"[0-9]{12}", text):
        raise argparse.ArgumentTypeError(f"'{text}' is not a 12-digit account id")
    return text


def region_name(text: str) -> str:
    if not re.fullmatch(r"[a-z]{2}(-[a-z]+)+-[0-9]", text):
        raise argparse.ArgumentTypeError(f"'{text}' is not an AWS region")
    return text


def parse(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    parsers = {name: sub.add_parser(name) for name in
               ("verify", "register", "release", "publish", "deregister")}
    for name, p in parsers.items():
        p.add_argument("dir", type=Path, help="the release directory")
        p.add_argument("--dry-run", action="store_true", help="make no AWS call")
        p.add_argument("--ec2-json", type=Path,
                       help="the AMI record (default DIR/ec2.json; none on a dry run)")
        if name != "verify":
            p.add_argument("--account", type=account_id, default=EXPECTED_ACCOUNT,
                           help="the only AWS account to run in (default %(default)s)")
            p.add_argument("--region", type=region_name, default=REGION,
                           help="where the AMI is or goes (default %(default)s)")
        if name in ("verify", "register", "release"):
            p.add_argument("--root", type=Path, action="append", default=[],
                           help="a root public key SHA256SUMS.sig may chain to")
            p.add_argument("--version", help="refuse a release of any other version")
        if name in ("register", "release"):
            p.add_argument("--cmdline", required=True, help="the AMI disk's harland/cmdline")
            p.add_argument("--data-gib", type=int, default=DATA_GIB,
                           help=f"the data volume's size (default {DATA_GIB})")
        if name == "release":
            p.add_argument("--visibility", choices=("auto", "public", "private"),
                           default="auto", help="auto: public for a tagged version only")
            p.add_argument("--launch-arg", action="append", default=[],
                           help="one more argument for run.sh --ami")
        if name in ("publish", "deregister"):
            p.add_argument("--ami", required=True)
    a = ap.parse_args(argv)
    if a.ec2_json is None and not a.dry_run:
        a.ec2_json = a.dir / "ec2.json"
    return a


def main(argv: list[str] | None = None) -> int:
    a = parse(argv)
    try:
        if a.cmd == "verify":
            with tempfile.TemporaryDirectory(prefix="ec2-ami-") as tmp:
                r = verify_release(a.dir, a.root, Path(tmp), a.version)
            print(f"{r.dir}: version {r.version}, disk sha256 {r.image_sha256}, "
                  f"{'signed' if r.signed else 'unsigned'}")
            return 0
        aws = Aws(a.dry_run, a.account, a.region)
        if a.cmd == "register":
            print(register(a, aws)[0])
            return 0
        if a.cmd == "release":
            return cmd_release(a, aws)
        if a.cmd == "publish":
            recorded(a.ec2_json, a.ami)
            aws.check_account()
            publish(a, aws, a.ami)
            return 0
        return cmd_deregister(a, aws)
    except AmiError as e:
        print(f"ec2_ami: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
