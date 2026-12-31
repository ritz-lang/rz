"""Every harland boot test runs under KVM where KVM works.

`projects/harland/tools/accel.sh` chooses the accelerator: `accel_setup`
probes QEMU itself (a readable, writable /dev/kvm lies on WSL2, where the
node can exist with no kernel module behind it) and gives `-accel kvm -cpu
host`, else TCG at four times the boot cap; `accel_tcg REASON` is TCG on
purpose, for a test that needs what KVM does not give it.  Either prints the
mode up front (`boot: KVM`, `boot: TCG (<why>)`).  A boot whose guest runs in
a VM of harland's calls `accel_lx BACKEND`: svm (TCG), svm-kvm or vmx.

These tests hold every `tools/test_*boot*.sh` to it, and Indium's Prism boot
(`projects/indium/tools/test_prism_boot.sh`: on TCG alone its
stages could neither overlap in the boot pool nor finish in a gate's time)
and its `linux` boot (`test_linux_boot.sh`):
none may run under TCG
unconditionally without saying why, carry its own copy of the probe, or
size its boot cap for one mode only.  Each rule is one test over every
script, naming the offenders, not one case per script (docs/TESTING.md).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "harland" / "tools"
ACCEL_SH = TOOLS / "accel.sh"
# The boot suites' machines, one of them the SVM CPU.
SUITE_MACHINE = TOOLS / "suite_machine.sh"
# Boot scripts outside harland/tools held to the same rules.
OTHER_BOOTS = tuple(HERE.parents[1] / "indium" / "tools" / name
                    for name in ("test_prism_boot.sh", "test_linux_boot.sh"))

SOURCES = re.compile(
    r'^\s*\. "\$(SCRIPT_DIR|PROJECTS_DIR/harland/tools)/accel\.sh"\s*$', re.M)
# accel_vmx and accel_svm are KVM or a SKIP that says why; accel_lx is one of
# them, or TCG with accel.sh's own reason.
SETUP = re.compile(r"^\s*accel_(?:setup|vmx|svm|lx)\b", re.M)
TCG = re.compile(r'^\s*accel_tcg\s+"([^"]+)"', re.M)
CAP_USE = re.compile(r"\$\{BOOT_TIMEOUT\b")
WEAK_PROBE = re.compile(r"\[\s*-r\s+/dev/kvm\s*\]")
# The accelerator and CPU come from ACCEL_ARGS alone.
OWN_CHOICE = (r"-accel\s", r"accel=(kvm|tcg)", r"-cpu\s", r"/dev/kvm")
TCG_FACTOR = 4


# The scripts another one starts its boots with.
STARTERS = ("/session_suite.sh", "/test_selfbuild_boot.sh")


def _boot_scripts() -> list[Path]:
    """The scripts that start QEMU themselves, not through a STARTERS one."""
    scripts = [p for p in sorted(TOOLS.glob("test_*boot*.sh"))
               if not any(starter in _code(p) for starter in STARTERS)]
    assert len(scripts) >= 28, "expected harland's boot scripts"
    return [TOOLS / "session_suite.sh", *scripts] + list(OTHER_BOOTS)


def _code(path: Path) -> str:
    return "\n".join(line for line in path.read_text().splitlines()
                     if not line.lstrip().startswith("#"))


def _setups(code: str) -> list[int]:
    return [m.start() for m in (*SETUP.finditer(code), *TCG.finditer(code))]


def test_every_boot_script_uses_kvm_or_says_why_not():
    offenders = []
    for p in _boot_scripts():
        code = _code(p)
        if not SOURCES.search(code):
            offenders.append(f'{p.name}: does not source "$SCRIPT_DIR/accel.sh"')
        if not _setups(code):
            offenders.append(f'{p.name}: neither accel_setup nor accel_tcg "<why>"')
        offenders += [f"{p.name}: accel_tcg's reason does not say why: {r!r}"
                      for r in TCG.findall(code) if len(r.split()) < 3]
    assert not offenders, "\n".join(offenders)


def test_every_boot_script_boots_qemu_with_the_chosen_accelerator():
    offenders = []
    for p in _boot_scripts():
        code = _code(p)
        if '"${ACCEL_ARGS[@]}"' not in code:
            offenders.append(f"{p.name}: no QEMU command takes ACCEL_ARGS")
        offenders += [f"{p.name}: picks its own accelerator or CPU ({pat})"
                      for pat in OWN_CHOICE if re.search(pat, code)]
    # Any script at all, boot test or not: /dev/kvm's permissions lie.
    offenders += [f"{p.name}: chooses KVM from /dev/kvm permissions"
                  for p in sorted(TOOLS.glob("*.sh")) if WEAK_PROBE.search(p.read_text())]
    assert not offenders, "\n".join(offenders)


def test_every_boot_cap_is_scaled_for_the_chosen_mode():
    offenders = []
    for p in _boot_scripts():
        code = _code(p)
        offenders += [f"{p.name}: BOOT_TIMEOUT without accel_timeout: {line.strip()}"
                      for line in code.splitlines()
                      if CAP_USE.search(line) and "accel_timeout" not in line]
        # A script with no setup at all is the first test's offender.
        first = min(_setups(code), default=-1)
        if any(m.start() < first for m in re.finditer(r"accel_timeout", code)):
            offenders.append(f"{p.name}: scales its cap before the accelerator is chosen")
    assert not offenders, "\n".join(offenders)


# accel.sh itself, run under bash.

def _accel(snippet: str, **env: str) -> subprocess.CompletedProcess:
    script = f'. "$1"; {snippet}; echo "ACCEL=$ACCEL ARGS=${{ACCEL_ARGS[*]}}"'
    return subprocess.run(
        ["bash", "-c", script, "_", str(ACCEL_SH)],
        capture_output=True, text=True, check=False,
        env={"PATH": "/usr/bin:/bin", **env},
    )


@pytest.mark.integration
def test_accel_sh_chooses_and_announces_the_mode(tmp_path):
    # A QEMU that refuses KVM behind a device that opens: WSL2's node with no
    # module behind it.  A directory exists but no one, root included, opens
    # it read-write.
    bins = tmp_path / "bin"
    bins.mkdir()
    qemu = bins / "qemu-system-x86_64"
    qemu.write_text("#!/bin/sh\necho 'Could not access KVM kernel module' >&2\nexit 1\n")
    qemu.chmod(0o755)
    absent = str(tmp_path / "no-kvm")
    refusing = {"PATH": f"{bins}:/usr/bin:/bin", "KVM_DEV": "/dev/null"}
    rows = [
        # (snippet, env, stdout lines)
        ("accel_setup", {"ACCEL": "kvm"},
         ["boot: KVM", "ACCEL=kvm ARGS=-accel kvm -cpu host"]),
        ("accel_setup Haswell-v1,+x2apic", {"ACCEL": "tcg"},
         ["boot: TCG (ACCEL=tcg)", "ACCEL=tcg ARGS=-accel tcg -cpu Haswell-v1,+x2apic"]),
        ("accel_setup", refusing,
         ["boot: TCG (QEMU's KVM accelerator failed to start (Could not access KVM kernel module))",
          "ACCEL=tcg ARGS=-accel tcg -cpu Haswell-v1"]),
        ("accel_setup", {"KVM_DEV": absent},
         [f"boot: TCG ({absent} is absent)", "ACCEL=tcg ARGS=-accel tcg -cpu Haswell-v1"]),
        ("accel_setup", {"KVM_DEV": str(tmp_path)},
         [f"boot: TCG ({tmp_path} can't be opened read-write)",
          "ACCEL=tcg ARGS=-accel tcg -cpu Haswell-v1"]),
        ("accel_setup", {"ACCEL": "tcg", "REQUIRE_KVM": "1"},
         ["SKIP: KVM unavailable (REQUIRE_KVM=1)"]),
        ('accel_tcg "the test needs it"', {"ACCEL": "kvm"},
         ["boot: TCG (the test needs it)", "ACCEL=tcg ARGS=-accel tcg -cpu Haswell-v1"]),
    ]
    failures = []
    for snippet, env, want in rows:
        r = _accel(snippet, **env)
        got = r.stdout.splitlines()
        if r.returncode != 0 or got != want:
            failures.append(f"{snippet} {env}: rc={r.returncode} {got!r} {r.stderr}")
    assert not failures, "\n".join(failures)


@pytest.mark.integration
def test_accel_lx_boots_the_backend_it_names(tmp_path):
    # A QEMU that starts, and one CPU of each vendor.
    bins = tmp_path / "bin"
    bins.mkdir()
    qemu = bins / "qemu-system-x86_64"
    qemu.write_text("#!/bin/sh\nexit 0\n")
    qemu.chmod(0o755)
    cpus = {}
    for name, flags in (("amd", "fpu svm npt"), ("intel", "fpu vmx ept"), ("neither", "fpu svm_lock")):
        cpus[name] = tmp_path / name
        cpus[name].write_text(f"flags\t\t: {flags}\n")
    absent = str(tmp_path / "no-kvm")

    def host(cpu: str, kvm: str = "/dev/null") -> dict[str, str]:
        return {"PATH": f"{bins}:/usr/bin:/bin", "KVM_DEV": kvm, "CPUINFO": str(cpus[cpu])}

    kvm = ["boot: KVM", "ACCEL=kvm ARGS=-accel kvm -cpu host"]
    svm_tcg = ["boot: TCG (the svm backend is emulated; svm-kvm runs it on a host CPU with SVM)",
               f"ACCEL=tcg ARGS=-accel tcg -cpu {_svm_cpu()}"]
    unknown = "FAIL: the lx backend is svm, svm-kvm or vmx, not 'kvm'"
    rows = [
        # (snippet, env, stdout lines, exit code)
        ("accel_lx svm", host("amd"), svm_tcg, 0),
        ("accel_lx svm +rdrand", host("intel"), [svm_tcg[0], svm_tcg[1] + ",+rdrand"], 0),
        ("accel_lx svm-kvm +rdrand", host("amd"), kvm, 0),
        ("accel_lx svm-kvm", host("intel"), ["SKIP: the svm backend on KVM needs a host CPU with SVM"], 0),
        ("accel_lx svm-kvm", host("neither"), ["SKIP: the svm backend on KVM needs a host CPU with SVM"], 0),
        ("accel_lx svm-kvm", host("amd", absent), [f"SKIP: the svm backend on KVM needs KVM ({absent} is absent)"], 0),
        ("accel_lx svm-kvm", {**host("amd"), "ACCEL": "tcg"},
         ["SKIP: the svm backend on KVM needs KVM (ACCEL=tcg)"], 0),
        ("accel_lx vmx", host("intel"), kvm, 0),
        ("accel_lx vmx", host("amd"), ["SKIP: the vmx backend needs a host CPU with VMX"], 0),
        ("accel_lx kvm", host("amd"), [], 1),
    ]
    failures = []
    for snippet, env, want, code in rows:
        r = _accel(snippet, **env)
        got = r.stdout.splitlines()
        if r.returncode != code or got != want or (code and unknown not in r.stderr):
            failures.append(f"{snippet} {env}: rc={r.returncode} {got!r} {r.stderr}")
    assert not failures, "\n".join(failures)


# The SVM guest CPU.  TCG has no host CPU with SVM to borrow, so an SVM boot
# runs qemu64 plus svm and npt.  Every harland binary, lxk the guest kernel
# included, compiles for build_pipeline.HARLAND_MARCH, and TCG raises #UD on
# an instruction whose CPUID bit the vCPU lacks: lxk's `pinsrb` (SSE4.1) in
# stat_user stopped lx at its first guest.  So the SVM CPU names
# each feature the march compiles for, defined once in accel.sh.
QEMU_FLAG_OF_V2 = {
    # x86-64-v2 feature: the QEMU -cpu flag that turns it on.
    "cx16": "cx16", "lahf_lm": "lahf-lm", "popcnt": "popcnt", "sse3": "pni",
    "ssse3": "ssse3", "sse4.1": "sse4.1", "sse4.2": "sse4.2",
}
SVM_CPU_VAR = "$HARLAND_SVM_CPU"


def _svm_cpu() -> str:
    (cpu,) = re.findall(r'^HARLAND_SVM_CPU="([^"$]*)"$', ACCEL_SH.read_text(), re.MULTILINE)
    return cpu


def test_harland_march_is_the_one_the_svm_cpu_covers():
    # A new HARLAND_MARCH must bring its features to HARLAND_SVM_CPU.
    build_pipeline = (HERE.parent / "build_pipeline.py").read_text()
    assert re.search(r'^HARLAND_MARCH = "x86-64-v2"$', build_pipeline, re.MULTILINE)


def test_svm_cpu_has_every_feature_harland_compiles_for():
    model, *flags = _svm_cpu().split(",")
    assert model == "qemu64"
    missing = [f"+{flag}" for flag in ("svm", "npt", *QEMU_FLAG_OF_V2.values())
               if f"+{flag}" not in flags]
    assert not missing, f"HARLAND_SVM_CPU lacks {missing}"


def test_every_svm_boot_uses_the_shared_cpu():
    # A script that hand-writes qemu64 drifts from the march; l2 did.
    offenders = []
    for p in [*_boot_scripts(), SUITE_MACHINE, ACCEL_SH]:
        for cpu in re.findall(r'^\s*accel_\w+\s+"[^"]*"\s+"([^"]*)"', _code(p), re.MULTILINE):
            if "qemu64" in cpu or ("svm" in cpu and not cpu.startswith(SVM_CPU_VAR)):
                offenders.append(f"{p.name}: {cpu!r} is not {SVM_CPU_VAR}[,+extra]")
    assert not offenders, "\n".join(offenders)


@pytest.mark.integration
def test_qemu_knows_every_svm_cpu_flag():
    qemu = shutil.which("qemu-system-x86_64")
    if qemu is None:
        pytest.skip("qemu-system-x86_64 not installed")
    r = subprocess.run([qemu, "-accel", "tcg", "-machine", "pc", "-S", "-display", "none",
                        "-nodefaults", "-monitor", "stdio", "-cpu", _svm_cpu() + ",+rdrand"],
                       input="quit\n", capture_output=True, text=True, timeout=60, check=False)
    assert r.returncode == 0 and "warning" not in r.stderr.lower(), r.stderr


@pytest.mark.integration
def test_accel_timeout_scales_only_under_tcg():
    got = {}
    for accel in ("tcg", "kvm"):
        r = subprocess.run(
            ["bash", "-c", '. "$1"; ACCEL="$2"; accel_timeout "$3"', "_",
             str(ACCEL_SH), accel, "180"],
            capture_output=True, text=True, check=False,
        )
        assert r.returncode == 0, r.stderr
        got[accel] = r.stdout.strip()
    assert got == {"tcg": str(180 * TCG_FACTOR), "kvm": "180"}
