#!/usr/bin/env python3
"""The EC2 AMI from a release disk: `make -C projects/indium release-ami`.

projects/indium/tools/ec2_ami.py checks a release directory (the one
`make release` wrote, or one downloaded from the GitHub release) against its
SHA256SUMS, and its signature when there is one, writes the EC2 command line
into a copy of the disk, uploads the copy as an EBS snapshot and registers a
UEFI + ENA AMI from it with an encrypted gp3 data volume. `release` then
boots it once through `iac/run.sh --ami` and, for a tagged version, makes
it public.

Nothing here talks to AWS: every call is `--dry-run`, and PATH starts with a
poisoned `aws`, `terraform` and `ssh` that record any call. The tests fail
if one is ever executed. Each test runs its cases as table rows
(case_table.py): the tools/ suite's collected count is capped.

Run with:
    python3 -m pytest projects/ritz/tools/test_indium_ec2_ami.py -q
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from case_table import assert_rows  # noqa: E402

ROOT = HERE.parents[2]
INDIUM = ROOT / "projects" / "indium"
EC2_AMI = INDIUM / "tools" / "ec2_ami.py"
RUN_SH = INDIUM / "iac" / "run.sh"
BOOT_RUN = INDIUM / "iac" / "boot-run"
sys.path.insert(0, str(INDIUM / "tools"))
sys.path.insert(0, str(ROOT / "projects" / "harland" / "inventory"))
sys.path.insert(0, str(ROOT / "projects" / "harland" / "tools"))

import esp_image  # noqa: E402
import mkec2disk  # noqa: E402
import pkgkeys  # noqa: E402

EXPECTED_ACCOUNT = "412381736149"
OTHER_ACCOUNT = "222222222222"
TAGGED = "1.0.0"
DEV = "1.0.1-dev+3ceb9cc744e1"
COMMIT = "3ceb9cc744e1" + "0" * 28
RELEASE_CMDLINE = "quiet first-boot -- mode=prism-v2"
EC2_CMDLINE = "ebs-data-format -- mode=login sshd=on setup=ec2"
DRY_AMI = "ami-0123456789abcdef0"


# --- fixtures --------------------------------------------------------------------

def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_sums(d: Path, names: list[str]) -> None:
    (d / "SHA256SUMS").write_text("".join(f"{sha256(d / n)}  {n}\n" for n in names))


def make_release(base: Path, version: str, published: bool = False) -> Path:
    """A release directory as `make release` writes it, with stand-in boot
    files; `published` keeps only what the GitHub release holds."""
    d = base / f"indium-{version}{'-published' if published else ''}"
    d.mkdir(parents=True)
    img = f"indium-{version}-x86_64.img"
    (d / "BOOTX64.EFI").write_bytes(b"MZ" + b"e" * 3000)
    (d / "kernel.elf").write_bytes(b"\x7fELF" + b"k" * 9000)
    (d / "initramfs.tar").write_bytes(b"t" * 5000)
    mkec2disk.build_release(d / img, d / "BOOTX64.EFI", d / "kernel.elf", d / "initramfs.tar",
                            RELEASE_CMDLINE, version)
    with open(d / f"{img}.zst", "wb") as zst:
        subprocess.run(["zstd", "-q", "-1", "-T1", "-c", str(d / img)], stdout=zst, check=True)
    manifest = {"schema": 1, "version": version, "commit": COMMIT, "arch": "x86_64",
                "cmdline": RELEASE_CMDLINE}
    (d / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    names = [img, f"{img}.zst", "BOOTX64.EFI", "kernel.elf", "initramfs.tar", "manifest.json"]
    write_sums(d, names)
    if published:
        for n in (img, "BOOTX64.EFI", "kernel.elf", "initramfs.tar"):
            (d / n).unlink()
    return d


def make_env(tmp_path: Path) -> dict:
    """A PATH whose aws, terraform and ssh record the call and fail."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    poison = tmp_path / "poison"
    poison.mkdir()
    marker = tmp_path / "touched-aws"
    for tool in ("aws", "terraform", "ssh", "curl"):
        p = poison / tool
        p.write_text(f"#!/bin/sh\necho \"{tool} $*\" >> {marker}\nexit 99\n")
        p.chmod(p.stat().st_mode | stat.S_IXUSR)
    e = {k: v for k, v in os.environ.items() if not k.startswith(("DRY_", "AWS_"))}
    e.update(PATH=f"{poison}:{e['PATH']}", POLL_INTERVAL="0", TMPDIR=str(tmp_path))
    return {"env": e, "marker": marker, "tmp": tmp_path, "logs": tmp_path / "logs"}


def each_in_its_own_env(tmp_path: Path, cases) -> None:
    """Run each case(env) as a table row, each with an env of its own: a row
    sees no ec2.json, release dir or log another row left."""
    assert_rows(lambda name, case: case(make_env(tmp_path / name)),
                [(case.__name__, (case.__name__, case)) for case in cases])


def ami(env, *args, extra=None):
    e = dict(env["env"], **(extra or {}))
    p = subprocess.run([sys.executable, str(EC2_AMI), *map(str, args)], env=e,
                       capture_output=True, text=True, timeout=120)
    assert not env["marker"].exists(), "touched real AWS: " + env["marker"].read_text()
    return p


def register(env, release, *args, extra=None):
    return ami(env, "register", release, "--dry-run", "--cmdline", EC2_CMDLINE,
               "--ec2-json", env["tmp"] / "ec2.json", *args, extra=extra)


def aws_calls(stderr: str) -> list[list[str]]:
    """The argv of every `DRY aws [...]` line ec2_ami.py printed (run.sh's
    own dry lines are plain text)."""
    return [json.loads(line[len("DRY aws "):]) for line in stderr.splitlines()
            if line.startswith("DRY aws [")]


def ops(stderr: str) -> list[str]:
    return [" ".join(c[:2]) for c in aws_calls(stderr)]


def arg(call: list[str], flag: str) -> str:
    return call[call.index(flag) + 1]


# --- register ------------------------------------------------------------------------

def register_pins_the_register_image_call(env):
    """The AMI: UEFI, ENA, x86_64, IMDSv2 only, the snapshot at /dev/xvda,
    a 16 GiB encrypted gp3 data volume at /dev/sdb (R-D3: EBS encryption,
    none of ours), a name EC2 accepts and tags naming what it was made from."""
    rel = make_release(env["tmp"] / "dist", TAGGED)
    p = register(env, rel)
    assert p.returncode == 0, p.stdout + p.stderr
    assert p.stdout.strip().splitlines()[-1] == DRY_AMI
    assert ops(p.stderr) == ["sts get-caller-identity", "ec2 describe-images",
                             "ec2 register-image", "ec2 wait"], ops(p.stderr)
    assert "DRY ebs_snapshot.py upload" in p.stderr
    call = aws_calls(p.stderr)[2]
    assert call[:4] == ["ec2", "register-image", "--name", "indium-1.0.0-x86_64"]
    for flag, want in (("--architecture", "x86_64"), ("--virtualization-type", "hvm"),
                       ("--boot-mode", "uefi"), ("--root-device-name", "/dev/xvda"),
                       ("--imds-support", "v2.0")):
        assert arg(call, flag) == want, flag
    assert "--ena-support" in call
    assert json.loads(arg(call, "--block-device-mappings")) == [
        {"DeviceName": "/dev/xvda",
         "Ebs": {"SnapshotId": "snap-dry", "VolumeType": "gp3", "DeleteOnTermination": True}},
        {"DeviceName": "/dev/sdb",
         "Ebs": {"VolumeSize": 16, "VolumeType": "gp3", "Encrypted": True,
                 "DeleteOnTermination": True}},
    ]
    [spec] = json.loads(arg(call, "--tag-specifications"))
    assert spec["ResourceType"] == "image"
    tags = {t["Key"]: t["Value"] for t in spec["Tags"]}
    disk_sha = tags.pop("DiskSha256")
    assert tags == {"Name": "indium-1.0.0-x86_64", "Version": TAGGED, "Commit": COMMIT,
                    "Sha256": sha256(rel / "indium-1.0.0-x86_64.img"),
                    "Cmdline": EC2_CMDLINE, "Project": "indium-release"}
    assert re.fullmatch(r"[0-9a-f]{64}", disk_sha) and disk_sha != tags["Sha256"]

    [record] = json.loads((env["tmp"] / "ec2.json").read_text())["amis"]
    assert {k: record[k] for k in ("region", "ami_id", "snapshot_id", "name", "version",
                                   "cmdline", "public")} == {
        "region": "us-west-2", "ami_id": DRY_AMI, "snapshot_id": "snap-dry",
        "name": "indium-1.0.0-x86_64", "version": TAGGED, "cmdline": EC2_CMDLINE,
        "public": False}
    assert record["disk_sha256"] == disk_sha


def register_takes_a_published_dir_and_a_dev_version(env):
    """A downloaded release has only the .img.zst: both its hash and the
    decompressed disk's are checked. A dev version's `+` is not a character
    an AMI name may hold; its tag keeps it."""
    rel = make_release(env["tmp"] / "dist", DEV, published=True)
    p = register(env, rel, "--data-gib", "8")
    assert p.returncode == 0, p.stdout + p.stderr
    call = aws_calls(p.stderr)[2]
    assert arg(call, "--name") == "indium-1.0.1-dev-3ceb9cc744e1-x86_64"
    tags = {t["Key"]: t["Value"] for t in json.loads(arg(call, "--tag-specifications"))[0]["Tags"]}
    assert tags["Version"] == DEV
    assert json.loads(arg(call, "--block-device-mappings"))[1]["Ebs"]["VolumeSize"] == 8
    assert "unsigned" in p.stderr, "a dir with no SHA256SUMS.sig says so"


def the_ami_disk_is_the_release_disk_with_the_ec2_command_line(env):
    """The copy differs from the verified disk in harland/cmdline alone: the
    same loader, kernel and image bytes, the same ids and size."""
    import ec2_ami

    tmp_path = env["tmp"]
    rel = make_release(tmp_path / "dist", TAGGED)
    src = rel / "indium-1.0.0-x86_64.img"
    release = ec2_ami.verify_release(rel, roots=[], work=tmp_path / "w")
    out = ec2_ami.ami_disk(release, EC2_CMDLINE, tmp_path / "w")
    before, after = esp_image.read_files(src), esp_image.read_files(out)
    assert after.pop("harland/cmdline") == (EC2_CMDLINE + "\n").encode()
    assert before.pop("harland/cmdline") == (RELEASE_CMDLINE + "\n").encode()
    assert after == before
    assert vars(esp_image.read_ids(out)) == vars(esp_image.read_ids(src))
    assert out.stat().st_size == src.stat().st_size
    assert sha256(src) == release.image_sha256, "the source disk itself is untouched"


def a_release_that_does_not_match_its_sums_is_refused_before_any_upload(env):
    """A changed disk, a changed .zst of a published dir, a changed manifest,
    a disk SHA256SUMS does not list, and a VERSION that is not the
    manifest's: each refused, naming the file, before anything is uploaded."""
    def tamper_img(d):
        with open(d / "indium-1.0.0-x86_64.img", "r+b") as f:
            f.seek(-1, os.SEEK_END)
            f.write(b"X")
        return "indium-1.0.0-x86_64.img"

    def tamper_zst(d):
        with open(d / "indium-1.0.0-x86_64.img.zst", "ab") as f:
            f.write(b"\0")
        return "indium-1.0.0-x86_64.img.zst"

    def tamper_manifest(d):
        (d / "manifest.json").write_text((d / "manifest.json").read_text().replace(COMMIT, "f" * 40))
        return "manifest.json"

    def unlisted(d):
        sums = (d / "SHA256SUMS").read_text().splitlines(keepends=True)
        (d / "SHA256SUMS").write_text("".join(s for s in sums if not s.endswith(".img\n")))
        return "indium-1.0.0-x86_64.img"

    def wrong_version(d):
        return "--version"

    cases = {"img": (tamper_img, False), "zst": (tamper_zst, True),
             "manifest": (tamper_manifest, False), "unlisted": (unlisted, False),
             "version": (wrong_version, False)}

    def check(name, tamper, published):
        rel = make_release(env["tmp"] / name, TAGGED, published=published)
        what = tamper(rel)
        extra = ["--version", "9.9.9"] if what == "--version" else []
        p = register(env, rel, *extra)
        assert p.returncode == 1, p.stdout + p.stderr
        assert (what if what != "--version" else "9.9.9") in p.stderr, p.stderr
        assert "ebs_snapshot" not in p.stderr and "register-image" not in p.stderr
        assert not (env["tmp"] / "ec2.json").exists()

    assert_rows(check, [(n, (n, t, pub)) for n, (t, pub) in cases.items()])


def the_signature_is_checked_when_the_release_has_one(env):
    """SHA256SUMS.sig is added after the AMI (RELEASE.md step 5), so a dir
    without one is registered, saying so. With one, the chain must check out
    against --root and sign exactly this SHA256SUMS; the insecure
    development root is accepted for a dev version only."""
    keys = env["tmp"] / "keys"
    keys.mkdir()
    pkgkeys.make_dev_root(keys)

    def sign(d):
        signer = pkgkeys.open_signer(f"file:{keys / 'release.key'}")
        signed = pkgkeys.sign_index((keys / "release.cert").read_bytes(), signer,
                                    (d / "SHA256SUMS").read_bytes(), int(__import__("time").time()))
        (d / "SHA256SUMS.sig").write_bytes(signed)

    def check(name, version, root, change_sums_after, want_rc, want):
        rel = make_release(env["tmp"] / name, version)
        sign(rel)
        if change_sums_after:
            (rel / "SHA256SUMS").write_text((rel / "SHA256SUMS").read_text() + "\n")
        p = register(env, rel, *(["--root", keys / "root.pub"] if root else []))
        assert p.returncode == want_rc, p.stdout + p.stderr
        assert want in p.stderr, p.stderr
        if want_rc:
            assert "register-image" not in p.stderr

    assert_rows(check, [
        ("dev-signed", ("dev-signed", DEV, True, False, 0, "signature: OK")),
        ("no-root", ("no-root", DEV, False, False, 1, "--root")),
        ("sums-changed", ("sums-changed", DEV, True, True, 1, "SHA256SUMS")),
        ("dev-root-on-a-tag", ("tag", TAGGED, True, False, 1, "dev-chain")),
    ])


def register_guards(env):
    """The wrong account, an AMI of that name already there, and a failed
    snapshot or register-image: each stops with nothing left behind; a
    snapshot already made is deleted."""
    def check(name, extra, want_rc, want, deleted):
        rel = make_release(env["tmp"] / name, TAGGED)
        p = register(env, rel, extra=extra)
        assert p.returncode == want_rc, p.stdout + p.stderr
        assert want in p.stderr, p.stderr
        assert ("ec2 delete-snapshot" in ops(p.stderr)) == deleted, ops(p.stderr)
        assert not (env["tmp"] / "ec2.json").exists()

    assert_rows(check, [
        ("account", ("account", {"DRY_ACCOUNT": "111111111111"}, 3, EXPECTED_ACCOUNT, False)),
        ("exists", ("exists", {"DRY_EXISTING": "ami-00000000000000001"}, 1,
                    "ami-00000000000000001", False)),
        ("snapshot", ("snapshot", {"DRY_AMI_FAIL": "snapshot"}, 1, "snapshot", True)),
        ("register", ("register", {"DRY_AMI_FAIL": "register"}, 1, "register-image", True)),
    ])


def account_names_the_one_account_that_is_accepted(env):
    """--account replaces the expected account for every command that calls
    AWS, it does not add one: a login on the default account is then the
    mismatch, refused before anything is created or changed."""
    rel = make_release(env["tmp"] / "dist", DEV)
    ec2_json = env["tmp"] / "ec2.json"
    named = ["--account", OTHER_ACCOUNT, "--region", "us-east-2"]
    right, wrong = {"DRY_ACCOUNT": OTHER_ACCOUNT}, {"DRY_ACCOUNT": EXPECTED_ACCOUNT}

    def refused(p):
        assert p.returncode == 3, p.stdout + p.stderr
        assert f"'{EXPECTED_ACCOUNT}', not {OTHER_ACCOUNT}" in p.stderr
        assert ops(p.stderr) == ["sts get-caller-identity"]
        assert "ebs_snapshot" not in p.stderr

    refused(register(env, rel, *named, extra=wrong))
    p = register(env, rel, *named, extra=right)
    assert p.returncode == 0, p.stdout + p.stderr
    [record] = json.loads(ec2_json.read_text())["amis"]
    assert record["region"] == "us-east-2"
    for cmd in ("publish", "deregister"):
        argv = [cmd, rel, "--dry-run", "--ec2-json", ec2_json, "--ami", DRY_AMI, *named]
        refused(ami(env, *argv, extra=wrong))
        p = ami(env, *argv, extra=right)
        assert p.returncode == 0, p.stdout + p.stderr
    for bad in (["--account", "sandbox"], ["--region", "us-east-2 x"]):
        p = register(env, rel, *bad)
        assert p.returncode == 2 and not aws_calls(p.stderr), p.stdout + p.stderr


def the_region_reaches_the_aws_cli(env):
    """Every real call and the snapshot upload go to the named region."""
    import ec2_ami

    seen = []
    with pytest.MonkeyPatch.context() as m:
        m.setattr(ec2_ami.subprocess, "run", lambda argv, **_: seen.append(argv)
                  or subprocess.CompletedProcess(argv, 0, "{}", ""))
        m.setattr(ec2_ami.ebs_snapshot, "upload", lambda _disk, region, *_: region)
        aws = ec2_ami.Aws(False, OTHER_ACCOUNT, "us-east-2")
        aws("ec2", "describe-images")
        assert aws.upload(env["tmp"] / "d.img", {"Version": DEV}) == "us-east-2"
    assert seen == [["aws", "--region", "us-east-2", "--output", "json", "ec2", "describe-images"]]


@pytest.mark.integration
def test_register(tmp_path):
    each_in_its_own_env(tmp_path, [
        register_pins_the_register_image_call,
        register_takes_a_published_dir_and_a_dev_version,
        the_ami_disk_is_the_release_disk_with_the_ec2_command_line,
        a_release_that_does_not_match_its_sums_is_refused_before_any_upload,
        the_signature_is_checked_when_the_release_has_one,
        register_guards,
        account_names_the_one_account_that_is_accepted,
        the_region_reaches_the_aws_cli,
    ])


# --- release: register, launch check, publish ---------------------------------------

def release_checks_the_launch_then_publishes_a_tagged_version(env):
    """`release` registers, boots the AMI once through run.sh --ami, and
    makes a tagged version public (R-D2: public, us-west-2 only); a dev
    version stays private unless asked. A failed launch check publishes
    nothing and leaves the AMI private, saying how to remove it."""
    def check(name, version, args, extra, want_rc, published):
        rel = make_release(env["tmp"] / name, version)
        ec2_json = env["tmp"] / f"{name}.json"
        p = ami(env, "release", rel, "--dry-run", "--cmdline", EC2_CMDLINE,
                "--ec2-json", ec2_json, "--launch-arg=--log-dir",
                f"--launch-arg={env['logs']}", *args,
                extra={"DRY_AMI_VERSION": version, **extra})
        assert p.returncode == want_rc, p.stdout + p.stderr
        out = p.stdout + p.stderr
        assert f"run.sh --ami {DRY_AMI} --dry-run" in out
        assert ("ec2 modify-image-attribute" in ops(p.stderr)) == published, ops(p.stderr)
        if published:
            call = next(c for c in aws_calls(p.stderr) if c[1] == "modify-image-attribute")
            assert arg(call, "--image-id") == DRY_AMI
            assert json.loads(arg(call, "--launch-permission")) == {"Add": [{"Group": "all"}]}
        [record] = json.loads(ec2_json.read_text())["amis"]
        assert record["public"] == published
        assert record["launch_check"] == ("passed" if want_rc == 0 else "failed")
        if want_rc:
            assert "deregister" in p.stderr and DRY_AMI in p.stderr
        assert "deregister-image" not in out

    assert_rows(check, [
        ("tagged", ("tagged", TAGGED, [], {}, 0, True)),
        ("dev", ("dev", DEV, [], {}, 0, False)),
        ("dev-public", ("dev-public", DEV, ["--visibility", "public"], {}, 0, True)),
        ("tagged-private", ("tagged-private", TAGGED, ["--visibility", "private"], {}, 0, False)),
        ("launch-fails", ("launch-fails", TAGGED, [], {"DRY_FAIL": "apply"}, 4, False)),
        ("walk-fails", ("walk-fails", TAGGED, [], {"DRY_FAIL": "home-lost"}, 4, False)),
    ])


def release_checks_the_launch_in_the_account_and_region_it_registered_in(env):
    """The launch check gets both, and so does the walkthrough it runs; the
    command a failed one prints to remove the AMI names them too."""
    named = f"--account {OTHER_ACCOUNT} --region us-east-2"
    rel = make_release(env["tmp"] / "dist", DEV)

    def go(**extra):
        return ami(env, "release", rel, "--dry-run", "--cmdline", EC2_CMDLINE, *named.split(),
                   "--launch-arg=--log-dir", f"--launch-arg={env['logs']}",
                   extra={"DRY_AMI_VERSION": DEV, "DRY_ACCOUNT": OTHER_ACCOUNT, **extra})

    p = go()
    assert p.returncode == 0, p.stdout + p.stderr
    assert f"run.sh --ami {DRY_AMI} --dry-run {named}" in p.stderr
    assert f"account {OTHER_ACCOUNT}" in p.stdout.splitlines()
    assert "-var aws_region=us-east-2" in p.stderr
    assert "DRY aws --region us-east-2 ec2 reboot-instances" in p.stderr
    p = go(DRY_FAIL="apply")
    assert p.returncode == 4, p.stdout + p.stderr
    assert f"deregister {rel} --ami {DRY_AMI} {named}" in p.stderr


# --- run.sh --ami ------------------------------------------------------------------------

def run_sh(env, *args, extra=None):
    e = dict(env["env"], **(extra or {}))
    p = subprocess.run(["bash", str(RUN_SH), "--dry-run", "--log-dir", str(env["logs"]), *args],
                       env=e, capture_output=True, text=True, timeout=60)
    assert not env["marker"].exists(), "touched real AWS: " + env["marker"].read_text()
    return p


def steps(out: str) -> list[str]:
    return re.findall(r"^==> ([\w-]+)", out, re.M)


def run_sh_ami_launches_checks_ssh_and_never_destroys_the_ami(env):
    """--ami boots an existing AMI: no build, no snapshot, a throwaway key
    pair and an SSH rule for this host alone; it waits for the shell, then
    `ssh indium@<ip> uname -a` must name the AMI's version, and
    acceptance.sh must pass on the instance. Success or
    failure, the AMI and its snapshot are never deregistered or deleted,
    and terraform is told the AMI is not its own."""
    def check(name, extra, want_rc, want_steps_tail, want):
        p = run_sh(env, "--ami", DRY_AMI, "--ssh-timeout", "1",
                   extra={"DRY_AMI_VERSION": TAGGED, **extra})
        out = p.stdout + p.stderr
        assert p.returncode == want_rc, out
        got = steps(p.stdout)
        assert got[:2] == ["account", "ami"], got
        assert "build" not in got and "snapshot" not in got and "delete-snapshot" not in got
        assert got[-len(want_steps_tail):] == want_steps_tail, got
        assert want in out, out
        for forbidden in ("deregister-image", "delete-snapshot", "ec2-disk", "ebs_snapshot"):
            assert forbidden not in out, forbidden
        assert f"ami_id={DRY_AMI}" in p.stderr and "peer_ping=false" in p.stderr
        assert "ssh_cidr=203.0.113.7/32" in p.stderr
        assert re.search(r"ssh_public_key=ssh-ed25519 \S+", p.stderr)

    assert_rows(check, [
        ("ok", ("ok", {}, 0, ["ssh", "walkthrough", "save-log", "terminate", "destroy",
                              "verify-state", "summary"], "result: passed the walkthrough")),
        ("walk-fails", ("walk-fails", {"DRY_FAIL": "ping"}, 7,
                        ["walkthrough", "save-log", "terminate", "destroy", "verify-state",
                         "summary"], "FAIL ping: ")),
        ("wrong-version", ("wrong-version", {"DRY_UNAME_VERSION": "0.9.0"}, 6,
                           ["destroy", "verify-state", "summary"], "not version 1.0.0")),
        ("no-ssh", ("no-ssh", {"DRY_SSH": "fail"}, 6, ["destroy", "verify-state", "summary"],
                    "no ssh answer")),
        ("apply-fails", ("apply-fails", {"DRY_FAIL": "apply"}, 1,
                         ["destroy", "verify-state", "summary"], "DRY terraform destroy")),
    ])
    p = run_sh(env, "--ami", DRY_AMI, "--ssh-timeout", "1", extra={"DRY_AMI_VERSION": TAGGED})
    assert "DRY aws --region us-west-2 ec2 reboot-instances --instance-ids i-" in p.stderr
    assert "os-release" not in p.stderr, "the walkthrough is told the AMI's version"
    log = next(env["logs"].iterdir()).read_text()
    assert log.startswith("# harland boot on EC2 Nitro (AGAST #1849)")
    assert f"# ami: {DRY_AMI} version {TAGGED}" in log
    assert "# ssh: Harland" in log and "# result: passed the walkthrough" in log
    for line in ("PASS reboot: ", "SKIP lx: no VMX/SVM", "acceptance: PASS (7 passed, 1 skipped"):
        assert f"\n# walkthrough: {line}" in log, line


def run_sh_ami_argument_errors(env):
    def check(args):
        p = run_sh(env, *args)
        assert p.returncode == 2, p.stdout + p.stderr
        assert steps(p.stdout) == []

    assert_rows(check, [(" ".join(a), (a,)) for a in (
        ["--ami"], ["--ami", "ami-xyz"], ["--ami", "snap-0123456789abcdef0"])])


def boot_run_terraform_keeps_an_existing_ami_out_of_its_state(_env):
    """With ami_id set terraform registers no AMI (count 0), so its destroy
    has none to remove; the SSH rule, the key pair and the public address
    exist only for an --ami run, and the rule admits one CIDR on port 22."""
    tf = (BOOT_RUN / "main.tf").read_text()
    variables = (BOOT_RUN / "variables.tf").read_text()
    for var in ("ami_id", "ssh_cidr", "ssh_public_key"):
        assert f'variable "{var}"' in variables, var
    amib = tf[tf.index('resource "aws_ami" "harland"'):]
    assert 'count               = var.ami_id == "" ? 1 : 0' in amib[:200]
    assert re.search(r'ami\s+= local\.ami_id', tf)
    rule = tf[tf.index('dynamic "ingress"'):]
    rule = rule[:rule.index("\n  }\n")]
    assert 'for_each = var.ssh_cidr == "" ? [] : [var.ssh_cidr]' in rule
    assert "from_port   = 22" in rule and "to_port     = 22" in rule
    assert 'protocol    = "tcp"' in rule and "cidr_blocks = [ingress.value]" in rule
    assert 'resource "aws_key_pair" "launch"' in tf
    assert 'associate_public_ip_address = var.ssh_cidr != ""' in tf
    assert 'output "public_ip"' in (BOOT_RUN / "outputs.tf").read_text()


@pytest.mark.integration
def test_run_sh_ami(tmp_path):
    each_in_its_own_env(tmp_path, [
        run_sh_ami_launches_checks_ssh_and_never_destroys_the_ami,
        run_sh_ami_argument_errors,
        boot_run_terraform_keeps_an_existing_ami_out_of_its_state,
    ])


def make_release_ami_runs_the_tool_with_the_ec2_command_line(env):
    """`make release-ami VERSION=<ver>` names the release dir, preferring
    the downloaded `-published` one, and passes CMDLINE_ami, the one line with ebs-data-format; no VERSION is
    an error, even under `make -n` (a tools/ test runs no package make)."""
    dist = env["tmp"] / "dist"

    def make(*args):
        return subprocess.run(["make", "-s", "-n", "-C", str(INDIUM), "release-ami",
                               f"DIST_DIR={dist}", *args],
                              capture_output=True, text=True, timeout=60)

    p = make("VERSION=1.0.0")
    assert p.returncode == 0, p.stderr
    assert "./tools/ec2_ami.py release" in p.stdout
    assert f"{dist}/indium-1.0.0 " in p.stdout
    assert f"--cmdline '{EC2_CMDLINE}'" in p.stdout
    (dist / "indium-1.0.0-published").mkdir(parents=True)
    assert f"{dist}/indium-1.0.0-published " in make("VERSION=1.0.0").stdout
    p = make()
    assert p.returncode != 0 and "VERSION=" in p.stderr


@pytest.mark.integration
def test_release(tmp_path):
    each_in_its_own_env(tmp_path, [
        release_checks_the_launch_then_publishes_a_tagged_version,
        release_checks_the_launch_in_the_account_and_region_it_registered_in,
        make_release_ami_runs_the_tool_with_the_ec2_command_line,
    ])
