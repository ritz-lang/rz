#!/usr/bin/env python3
"""The EC2 walkthrough over ssh: projects/indium/iac/acceptance.sh.

It logs in to a running instance, checks the release, the gateway, ssh out
and `lx`, writes a file, reboots the instance through the AWS API and looks
for what it left. `run.sh --ami` runs it on the instance it launched.

Nothing here talks to AWS or to an instance. Most tests are `--dry-run`,
with a poisoned `aws` and `ssh` first on PATH that fail the test if one is
ever executed; one runs the script for real against a fake pair that answers
as an instance does. They are the rows of one test (case_table.py): the
tools/ suite's collected count is capped.

Run with:
    python3 -m pytest projects/ritz/tools/test_indium_ec2_acceptance.py -q
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from case_table import assert_rows  # noqa: E402

IAC = HERE.parents[2] / "projects" / "indium" / "iac"
ACCEPTANCE = IAC / "acceptance.sh"
IP = "198.51.100.20"
INSTANCE = "i-0123456789abcdef0"
STEPS = ["uname", "ping", "ssh-out", "lx", "home", "reboot", "home-kept", "var-kept"]

LOOKUP = (f"aws --region us-west-2 ec2 describe-instances --filters Name=ip-address,Values={IP} "
          "Name=instance-state-name,Values=running "
          "--query Reservations[].Instances[].InstanceId --output text")
ENTRY = "cat /sys/boot/entry_ns"
LX = ["mkdir -p acceptance && cat > acceptance/linux-hello", "lx ./acceptance/linux-hello"]


def walk(*lx: str) -> list[str]:
    """Every call of a run that passes, in order, `lx` being what the lx
    step ran after it read the backend."""
    guest = [ENTRY, "cat /etc/os-release", "uname -a", "ip route", "ping -c 1 172.31.0.1",
             "mkdir -p acceptance && echo 'github.com ssh-ed25519 KEY' > acceptance/known_hosts",
             "ssh -n -T -F none -o StrictHostKeyChecking=yes "
             "-o UserKnownHostsFile=acceptance/known_hosts git@github.com",
             "cat /sys/vm/backend", *lx, "mkdir -p acceptance && echo TOKEN > acceptance/kept"]
    ssh = f"ssh indium@{IP} "
    return [*(ssh + line for line in guest), LOOKUP,
            f"aws --region us-west-2 ec2 reboot-instances --instance-ids {INSTANCE}",
            ssh + ENTRY, ssh + "cat acceptance/kept"]


def script(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/bash\n{body}\n")
    path.chmod(0o755)


def run(tmp_path: Path, bin_dir: Path, *args: str, extra: dict | None = None
        ) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DRY_", "AWS_"))}
    env.update(PATH=f"{bin_dir}:{env['PATH']}", POLL_INTERVAL="0", SETTLE="0",
               TMPDIR=str(tmp_path), **(extra or {}))
    return subprocess.run(["bash", str(ACCEPTANCE), *args], env=env, capture_output=True,
                          text=True, timeout=60)


def dry_runner(tmp_path: Path):
    """dry(*args, **DRY_ settings): a dry run that must touch neither tool."""
    poison = tmp_path / "poison"
    poison.mkdir()
    marker = tmp_path / "touched"
    for tool in ("aws", "ssh"):
        script(poison / tool, f'echo "{tool} $*" >> "{marker}"\nexit 99')
    key = tmp_path / "id"
    key.write_text("a private key\n")

    def go(*args: str, **settings: str) -> subprocess.CompletedProcess[str]:
        p = run(tmp_path, poison, "--dry-run", *args, IP, str(key), extra=settings)
        assert not marker.exists(), "ran a real tool: " + marker.read_text()
        return p
    return go


def calls(stderr: str) -> list[str]:
    """The DRY lines, with the run's token and GitHub's key named."""
    text = re.sub(r"indium-acceptance-\w+-\d+", "TOKEN", stderr)
    text = re.sub(r"ssh-ed25519 \S+?'", "ssh-ed25519 KEY'", text)
    return [line[len("DRY "):] for line in text.splitlines() if line.startswith("DRY ")]


def verdicts(stdout: str) -> dict[str, str]:
    return {step: word for word, step in re.findall(r"^(PASS|FAIL|SKIP) ([\w-]+):", stdout, re.M)}


def a_passing_run_makes_these_calls_in_this_order(tmp_path):
    """Without VMX or SVM `lx` is never run and its SKIP is a pass; with
    either, the binary is sent and run."""
    dry = dry_runner(tmp_path)

    def check(backend, lx_calls, lx_verdict, summary):
        p = dry(DRY_BACKEND=backend)
        assert p.returncode == 0, p.stdout + p.stderr
        assert calls(p.stderr) == walk(*lx_calls)
        assert verdicts(p.stdout) == {s: lx_verdict if s == "lx" else "PASS" for s in STEPS}
        assert p.stdout.splitlines()[-1] == f"acceptance: PASS ({summary}, 0 failed)"
        if lx_verdict == "SKIP":
            assert "SKIP lx: no VMX/SVM" in p.stdout.splitlines()

    assert_rows(check, [
        ("none", ("none", [], "SKIP", "7 passed, 1 skipped")),
        ("svm", ("svm", LX, "PASS", "8 passed, 0 skipped")),
        ("vmx", ("vmx", LX, "PASS", "8 passed, 0 skipped")),
    ])


def each_failure_fails_its_own_step_and_the_run(tmp_path):
    """A failed step does not stop the ones after it, except where they have
    nothing to look at: no login ends the run before any reboot, and a
    failed reboot leaves nothing to find."""
    dry = dry_runner(tmp_path)

    def check(fail, failed, said, settings=None, args=()):
        p = dry(*args, DRY_FAIL=fail, **(settings or {}))
        assert p.returncode == 1, p.stdout + p.stderr
        got = verdicts(p.stdout)
        assert [s for s, word in got.items() if word == "FAIL"] == failed, p.stdout
        assert said in p.stdout, p.stdout
        assert p.stdout.splitlines()[-1].startswith("acceptance: FAIL (")
        if failed != ["login"]:
            assert list(got) == STEPS, "every step has its line"

    after_reboot = ["reboot", "home-kept", "var-kept"]
    assert_rows(check, [
        ("login", ("login", ["login"], "Connection refused", {}, ["--timeout", "1"])),
        ("version", ("version", ["uname"], "not version 1.0.0")),
        ("asked-version", ("", ["uname"], "not version 1.0.1", {"DRY_UNAME_VERSION": "1.0.0"},
                           ["--version", "1.0.1"])),
        ("ping", ("ping", ["ping"], "no reply")),
        ("ssh-out", ("ssh-out", ["ssh-out"], "Connection refused")),
        ("lx", ("lx", ["lx"], "may not make virtual machines", {"DRY_BACKEND": "vmx"})),
        ("backend", ("", ["lx"], "neither svm, vmx nor none", {"DRY_BACKEND": "kvm"})),
        ("home", ("home", ["home"], "FAIL home")),
        ("api", ("api", after_reboot, "UnauthorizedOperation")),
        ("no-reboot", ("no-reboot", after_reboot, "no login on a new boot", {},
                       ["--timeout", "1"])),
        ("home-lost", ("home-lost", ["home-kept"], "No such file")),
        ("var-lost", ("var-lost", ["var-kept"], "made a new host key")),
    ])
    assert "aws" not in " ".join(calls(dry("--timeout", "1", DRY_FAIL="login").stderr))


def a_named_version_is_asked_for_instead_of_os_release(tmp_path):
    p = dry_runner(tmp_path)("--version", "1.0.1-dev+3ceb9cc744e1")
    assert p.returncode == 0, p.stdout + p.stderr
    assert not any("os-release" in c for c in calls(p.stderr))


# An instance as ssh sees it. It is one boot older until aws reboots it, its
# answers are those of dry_guest, and the binary it is sent is kept.
FAKE_SSH = """
printf '%s\\n' "$*" >> "$FAKE/ssh.log"
line=${@: -1}
[ -e "$FAKE/rebooted" ] && boot=2222 || boot=1111
case $line in
    "cat /sys/boot/entry_ns") echo $boot ;;
    "cat /etc/os-release") printf 'VERSION_ID=1.0.0\\nVERSION="1.0.0"\\n' ;;
    "uname -a") echo "Harland h 1.0.0 3ceb9cc744e1 x86_64" ;;
    "ip route") echo "default via 172.31.0.1 dev eth0" ;;
    "ssh "*) echo "git@github.com: Permission denied (publickey)."; exit 255 ;;
    "cat /sys/vm/backend") echo svm ;;
    *linux-hello) case $line in lx*) "$FAKE/linux-hello" ;; *) cat > "$FAKE/linux-hello"; chmod +x "$FAKE/linux-hello" ;; esac ;;
    *"> acceptance/kept") line=${line#*echo }; echo "${line%% *}" > "$FAKE/kept" ;;
    "cat acceptance/kept") cat "$FAKE/kept" ;;
esac
"""
FAKE_AWS = f"""
printf '%s\\n' "$*" >> "$FAKE/aws.log"
case "$*" in
    *describe-instances*) echo {INSTANCE} ;;
    *reboot-instances*) touch "$FAKE/rebooted" ;;
esac
"""


def a_real_run_logs_in_with_the_key_alone_and_sends_a_working_binary(tmp_path):
    """Not a dry run: ssh is given the key and no other identity, the user's
    ssh configuration and known hosts stay out of it, and the host key first
    seen is the one every later login must show. The binary sent is a static
    Linux one, so this host can run it."""
    fake = tmp_path / "fake"
    fake.mkdir()
    script(fake / "ssh", FAKE_SSH)
    script(fake / "aws", FAKE_AWS)
    key = tmp_path / "id"
    key.write_text("a private key\n")
    p = run(tmp_path, fake, IP, str(key), extra={"FAKE": str(fake)})
    assert p.returncode == 0, p.stdout + p.stderr
    assert verdicts(p.stdout) == dict.fromkeys(STEPS, "PASS"), p.stdout

    logins = (fake / "ssh.log").read_text().splitlines()
    for login in logins:
        for option in ("-F /dev/null", f"-i {key}", "IdentitiesOnly=yes", "BatchMode=yes",
                       "StrictHostKeyChecking=accept-new", f"indium@{IP} "):
            assert option in login, (option, login)
    assert len({re.search(r"UserKnownHostsFile=(\S+)", s)[1] for s in logins}) == 1
    assert (fake / "aws.log").read_text().splitlines()[-1] == \
        f"--region us-west-2 ec2 reboot-instances --instance-ids {INSTANCE}"
    elf = (fake / "linux-hello").read_bytes()
    assert elf[:5] == b"\x7fELF\x02" and b"/ld-" not in elf


def argument_errors(tmp_path):
    """Refused with the usage and exit 2 before any call."""
    key = tmp_path / "id"
    key.write_text("a private key\n")

    def check(args):
        p = run(tmp_path, tmp_path, "--dry-run", *args)
        assert p.returncode == 2, p.stdout + p.stderr
        assert "Usage:" in p.stderr and "DRY" not in p.stderr and p.stdout == ""

    k = str(key)
    assert_rows(check, [(" ".join(a), (a,)) for a in (
        [], [IP], [IP, k, "more"], ["not-an-address", k], [IP, str(tmp_path / "absent")],
        ["--timeout", "0", IP, k], ["--timeout", "3601", IP, k], ["--timeout"],
        ["--version", "", IP, k], ["--verbose", IP, k])])


@pytest.mark.integration
def test_acceptance(tmp_path):
    def check(case):
        work = tmp_path / case.__name__
        work.mkdir()
        case(work)

    assert_rows(check, [(case.__name__, (case,)) for case in (
        a_passing_run_makes_these_calls_in_this_order,
        each_failure_fails_its_own_step_and_the_run,
        a_named_version_is_asked_for_instead_of_os_release,
        a_real_run_logs_in_with_the_key_alone_and_sends_a_working_binary,
        argument_errors,
    )])
