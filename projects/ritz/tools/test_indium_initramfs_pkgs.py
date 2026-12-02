#!/usr/bin/env python3
"""One list of the packages in indium's initramfs (AGAST #2759).

init's Tier-1 suite spawns binaries from several packages: indium's own,
rzsh, and prism's hello_gfx.  `make -C projects/indium run-uefi` packed
indium's build/debug only, so hello_gfx was missing and the suite reported
"hello_gfx ... FAIL (spawn error)", while harland/tools/test_tier1_boot.sh,
which kept its own USER_PKGS list, passed.

The package list now lives in projects/indium/initramfs.pkgs, and
projects/indium/tools/stage_initramfs.sh is its one reader (AGAST #4834): an
entry may pin `compiler=ritz1_bootstrap` (AGAST #5039; it was the builder image's
ritz1) and name `bin=SRC[:DEST]` or `test=SRC[:DEST]` ELFs.
AGAST #5092 splits the image: /bin holds the programs a person runs, /test
the fixtures init's Tier-1 suite and the boot scripts spawn.  These tests
pin it:

  * every /test/NAME init.ritz spawns is staged in /test, every /bin/NAME
    in /bin, and no fixture is staged in /bin;
  * every consumer (indium's Makefile and tools/mkiso.sh, harland's boot
    scripts, buddhafinger's console test) stages through the stager and
    keeps no list or `rz build` of its own;
  * Buddhafinger's entry selects ritz1 and stages its Harland ELF, and
    only it, as /bin/buddhafinger;
  * the stager brings ritz1 up to date, builds a pinned entry with it on
    this host (no builder image), stages only its named ELF, puts `test=`
    ELFs in the test dir and a test=-only entry's other ELFs in /bin, and
    refuses a manifest naming another compiler;
  * `make -n build/initramfs.tar` stages through it into both directories
    and packs them;
  * indium's Makefile picks one compiler (AGAST #5039): ritz1 when it is
    built, else ritz0, `COMPILER=` over both, and passes it to every build
    `make shell-image` runs.

Run with:
    python3 -m pytest projects/ritz/tools/test_indium_initramfs_pkgs.py -q
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
PROJECTS = REPO / "projects"
INDIUM = PROJECTS / "indium"

# coreutils' Harland tools (AGAST #5469).  coreutils builds a Harland ELF for
# each, but indium's own cat and mkdir are /bin/cat and /bin/mkdir
# (test_repo_cleanup.py pins indium's cat), so coreutils' copies stay out of
# the image: one implementation per name.
COREUTILS_HARLAND = {
    "head", "tail", "wc", "ritzgrep", "find", "date",
    "mkdir", "rm", "cp", "mv", "cat", "sort", "uniq", "tr", "tee",
    "echo", "printf", "seq", "sleep", "pwd", "env", "rmdir", "truncate",
    "touch", "ln", "stat", "chmod", "du", "df", "ps",
}
# echo and ps moved from indium to coreutils: one /bin/echo, one /bin/ps.
MOVED_FROM_INDIUM = {"echo", "ps"}
COREUTILS_STAGED = COREUTILS_HARLAND - {"cat", "mkdir"}
PKGS_FILE = INDIUM / "initramfs.pkgs"
STAGER = INDIUM / "tools" / "stage_initramfs.sh"
HARLAND_TOOLS = PROJECTS / "harland" / "tools"
CONSUMERS = (
    INDIUM / "Makefile",
    INDIUM / "tools" / "mkiso.sh",
    # The OS image's stager consumer (AGAST #5062): build_os.sh stages every
    # initramfs.pkgs entry into out/<compiler>/<profile>/initramfs/ (/bin)
    # and out/<compiler>/<profile>/initramfs-test/ (/test, AGAST #5092).
    INDIUM / "tools" / "build_os.sh",
    HARLAND_TOOLS / "net_latency.sh",
)

# The boot scripts that consume the OS image out/ read-only (AGAST #5062):
# they source harland/tools/os_out.sh and never build or stage themselves.
BOOT_CONSUMERS = tuple(
    HARLAND_TOOLS / name
    for name in (
        "test_tier1_boot.sh", "test_shell_boot.sh", "test_dig_boot.sh",
        "test_resolvd_boot.sh", "test_resolve_boot.sh",
        "test_fbcon_boot.sh", "test_ps2_boot.sh", "test_usb_boot.sh",
        "test_hda_boot.sh", "test_msix_boot.sh",
        "test_esp_initramfs_boot.sh", "test_ahci_boot.sh", "test_nvme_boot.sh",
        "test_nvme_ap_boot.sh", "test_irq_dest_boot.sh", "test_ritz1_boot.sh",
        "test_toolchain_boot.sh", "test_selfhost_boot.sh",
        "build_selfhost_image.sh",
    )
) + (
    # `make prism`'s headless screenshot boot (AGAST #5115): it consumes the
    # same out/<compiler>/<profile>/ image as the harland boot scripts.
    PROJECTS / "indium" / "tools" / "test_prism_boot.sh",
    PROJECTS / "buddhafinger" / "tools" / "test_harland_console.sh",
)


def read_entries() -> list[list[str]]:
    """initramfs.pkgs' entries: `pkg field...` per line, `#` starts a comment."""
    return [
        line.split("#", 1)[0].split()
        for line in PKGS_FILE.read_text().splitlines()
        if line.split("#", 1)[0].split()
    ]


def read_pkgs() -> list[str]:
    """The package names, in order."""
    return [e[0] for e in read_entries()]


def entry_fields(pkg: str) -> dict[str, list[str]]:
    (entry,) = [e for e in read_entries() if e[0] == pkg]
    fields: dict[str, list[str]] = {}
    for f in entry[1:]:
        k, _, v = f.partition("=")
        fields.setdefault(k, []).append(v)
    return fields


def manifest_bins(pkg: str) -> list[dict]:
    return tomllib.loads((PROJECTS / pkg / "ritz.toml").read_text()).get("bin", [])


def _dests(fields: dict[str, list[str]], key: str) -> set[str]:
    """The DEST names of a package's bin=/test= fields."""
    return {b.partition(":")[2] or b for b in fields.get(key, [])}


def package_bin_names(pkg: str) -> set[str]:
    """The names a package stages in /bin.

    `bin=` names them outright (an entry may pin only some of its [[bin]]s:
    Buddhafinger's Linux editor never reaches the image).  Without `bin=`,
    every [[bin]] goes to /bin except the ones named as fixtures by `test=`
    (AGAST #5092): a new user tool needs no declaration to land in /bin.
    """
    fields = entry_fields(pkg)
    if fields.get("bin"):
        return _dests(fields, "bin")
    fixtures = {t.partition(":")[0] for t in fields.get("test", [])}
    return {b["name"] for b in manifest_bins(pkg)} - fixtures


def package_test_names(pkg: str) -> set[str]:
    """The names a package stages in /test: its `test=` DESTs."""
    return _dests(entry_fields(pkg), "test")


def all_staged() -> tuple[set[str], set[str]]:
    """Every name staged in /bin and in /test across initramfs.pkgs."""
    bins: set[str] = set()
    tests: set[str] = set()
    for pkg in read_pkgs():
        bins |= package_bin_names(pkg)
        tests |= package_test_names(pkg)
    return bins, tests


def init_spawns(prefix: str) -> set[str]:
    """The NAME of every `"/prefix/NAME"` path init.ritz spawns."""
    return set(
        re.findall(
            rf'"/{prefix}/([A-Za-z0-9_.-]+)"',
            (INDIUM / "user" / "init.ritz").read_text(),
        )
    )


SHELL_SESSION = HARLAND_TOOLS / "shell_session.py"


def shell_session_fixtures() -> set[str]:
    """The /test fixtures the shell boot's session types (spin, paste_check)."""
    return set(
        re.findall(r'"/test/([A-Za-z0-9_.]+)"', SHELL_SESSION.read_text())
    )


def test_pkgs_file_lists_real_packages():
    pkgs = read_pkgs()
    assert pkgs, f"{PKGS_FILE} lists no packages"
    assert len(pkgs) == len(set(pkgs)), f"duplicate package in {PKGS_FILE}: {pkgs}"
    for pkg in pkgs:
        assert (PROJECTS / pkg / "ritz.toml").is_file(), (
            f"{pkg}: no projects/{pkg}/ritz.toml"
        )


def test_init_test_fixtures_are_staged_in_test():
    """AGAST #5092: a fixture init spawns is spawned from /test, and every
    such NAME is staged there by some package (#2759's other half: a fixture
    nothing builds would fail the suite with "spawn error")."""
    spawned = init_spawns("test")
    assert {"hello", "hello_gfx", "hello_tier1"} <= spawned, spawned
    assert "rzsh" not in spawned and "ping" not in spawned, (
        "rzsh and ping are tools, spawned from /bin"
    )
    _, staged = all_staged()
    missing = sorted(spawned - staged)
    assert not missing, (
        f"init.ritz spawns /test/{missing}, staged by no package in "
        f"{PKGS_FILE.name}"
    )


def test_init_tools_are_staged_in_bin():
    """The /bin paths init spawns are user-facing tools: rzsh and the ring-3
    net tools, never a fixture (AGAST #5092)."""
    spawned = init_spawns("bin")
    assert {"rzsh", "ping", "udp-send", "udp-recv"} <= spawned, spawned
    staged, _ = all_staged()
    missing = sorted(spawned - staged)
    assert not missing, (
        f"init.ritz spawns /bin/{missing}, staged by no package in "
        f"{PKGS_FILE.name}"
    )


def test_no_fixture_is_staged_in_bin():
    """A fixture belongs in /test only: `ls /bin` on `make shell` must not
    list the Tier-1 suite's programs (AGAST #5092)."""
    fixtures = init_spawns("test") | shell_session_fixtures()
    staged, _ = all_staged()
    leaked = sorted(fixtures & staged)
    assert not leaked, f"fixtures staged in /bin: {leaked}"


def test_shell_session_fixtures_are_staged_in_test():
    """The shell boot drives /test fixtures too: they must be staged."""
    fixtures = shell_session_fixtures()
    assert fixtures, "shell_session.py spawns no /test fixture"
    _, staged = all_staged()
    missing = sorted(fixtures - staged)
    assert not missing, f"shell_session.py spawns /test/{missing}, staged nowhere"


def test_no_bin_name_is_staged_by_two_packages():
    """One implementation per /bin name: an entry later in the list would
    silently overwrite an earlier one (AGAST #5469)."""
    staged_by: dict[str, list[str]] = {}
    for pkg in read_pkgs():
        for name in package_bin_names(pkg):
            staged_by.setdefault(name, []).append(pkg)
    twice = {name: pkgs for name, pkgs in staged_by.items() if len(pkgs) > 1}
    assert not twice, f"/bin names staged by two packages: {twice}"


def test_every_indium_binary_is_staged_somewhere():
    """indium's package entry never silently drops a [[bin]]: each is either
    a /bin tool or a /test fixture (the #2759 failure mode)."""
    declared = package_bin_names("indium") | package_test_names("indium")
    all_bins = {b["name"] for b in manifest_bins("indium")}
    assert all_bins <= declared, sorted(all_bins - declared)
    assert package_test_names("indium"), "indium declares no /test fixtures"


def test_coreutils_stages_every_harland_tool_it_should():
    """AGAST #5469: coreutils builds a Harland ELF for each tool, but the
    image once staged only seven of them.  The manifest's Harland set is pinned
    here, every [[bin]] but cat and mkdir is declared bin=, and the Linux
    bins (*.linux) never appear."""
    harland = {b["name"] for b in manifest_bins("coreutils")
               if b.get("target_os") == "harland"}
    assert harland == COREUTILS_HARLAND, sorted(harland ^ COREUTILS_HARLAND)
    # rg is the ritzgrep ELF under a second name.
    assert package_bin_names("coreutils") == COREUTILS_STAGED | {"rg"}, (
        sorted(package_bin_names("coreutils"))
    )
    fields = entry_fields("coreutils")
    assert fields.get("bin"), "coreutils must name its bin= ELFs explicitly"
    staged_srcs = {b.partition(":")[0] for b in fields["bin"]}
    assert staged_srcs == COREUTILS_STAGED, sorted(staged_srcs ^ COREUTILS_STAGED)



def test_echo_and_ps_have_one_implementation():
    """echo and ps are coreutils' (AGAST #5522): indium builds neither, so
    /bin/echo and /bin/ps have one source each."""
    indium = {b["name"] for b in manifest_bins("indium")}
    assert not indium & MOVED_FROM_INDIUM, sorted(indium & MOVED_FROM_INDIUM)
    assert MOVED_FROM_INDIUM <= package_bin_names("coreutils")
    for name in MOVED_FROM_INDIUM:
        assert not (INDIUM / "user" / f"{name}.ritz").exists(), name

def _code(path: Path) -> str:
    """Code only: a comment naming initramfs.pkgs is not a read of it."""
    return "\n".join(
        ln for ln in path.read_text().splitlines() if not ln.lstrip().startswith("#")
    )


@pytest.mark.parametrize("consumer", CONSUMERS, ids=lambda p: p.name)
def test_consumers_stage_through_the_stager(consumer: Path):
    code = _code(consumer)
    assert "stage_initramfs.sh" in code, f"{consumer} does not use the stager"
    # The stager is initramfs.pkgs' one reader: no consumer parses it, keeps
    # a USER_PKGS list, loops over package names or builds a listed package
    # by hand other than its own (indium's `userspace`; harland's scripts
    # build harland, the kernel, which is no initramfs package).
    assert not re.search(r"\bsed\b[^\n]*initramfs\.pkgs", code), (
        f"{consumer} reads initramfs.pkgs itself"
    )
    assert "USER_PKGS" not in code, f"{consumer} keeps its own package list"
    own = consumer.relative_to(PROJECTS).parts[0]
    for pkg in read_pkgs():
        assert not re.search(rf"\bfor[ \t]+\w+[ \t]+in[ \t]+[^;$\n]*\b{pkg}\b", code), (
            f"{consumer} loops over its own list"
        )
        if pkg == own:
            continue
        assert not re.search(rf"\brz\S*\s+build\s+{pkg}\b", code), (
            f"{consumer} builds {pkg} by hand"
        )


def test_the_stager_is_the_one_reader():
    assert re.search(r"\bsed\b[^\n]*\$PKGS_FILE", _code(STAGER))
    assert 'PKGS_FILE="$INDIUM_DIR/initramfs.pkgs"' in STAGER.read_text()


@pytest.mark.parametrize("consumer", BOOT_CONSUMERS, ids=lambda p: p.name)
def test_boot_scripts_consume_the_os_image(consumer: Path):
    """A boot consumes out/<compiler>/<profile>/ read-only (AGAST #5062): it
    sources os_out.sh and never builds or stages the initramfs itself."""
    code = _code(consumer)
    assert 'os_out.sh' in code, f"{consumer} does not consume the OS image"
    assert "stage_initramfs.sh" not in code, f"{consumer} stages by hand"
    assert not re.search(r"\brz\S*\s+build\b", code), f"{consumer} builds by hand"


def test_the_toolchain_packages_stage_their_harland_elfs():
    """AGAST #5094: razm, rllvm and rld are packaged as the Harland ELFs
    /bin/razm, /bin/rllvm and /bin/rld, so ritz1_bootstrap -> rllvm -> rld can build a
    program on the guest."""
    for tool in ("razm", "rllvm", "rld"):
        assert tool in read_pkgs(), read_pkgs()
        fields = entry_fields(tool)
        assert fields.get("bin") == [f"{tool}.harland:{tool}"], fields
        (harland,) = [b for b in manifest_bins(tool)
                      if b["name"] == f"{tool}.harland"]
        assert harland.get("target_os") == "harland", harland
        assert harland.get("freestanding") is True, harland
        assert harland.get("link_runtime") is True, harland


def test_rz_stages_its_harland_elf_as_bin_rz():
    """AGAST #5126: the workspace CLI is /bin/rz in the shell and Prism
    images. Only its Harland ELF is staged: the Linux binary and the
    one-release rzrz alias are not shipped."""
    assert "rz" in read_pkgs(), read_pkgs()
    fields = entry_fields("rz")
    assert fields.get("bin") == ["rz.harland:rz"], fields
    (harland,) = [b for b in manifest_bins("rz") if b["name"] == "rz.harland"]
    assert harland.get("target_os") == "harland", harland
    assert harland.get("freestanding") is True, harland
    assert harland.get("link_runtime") is True, harland
    linux = {b["name"] for b in manifest_bins("rz") if b.get("target_os") == "linux"}
    assert {"rz", "rzrz"} <= linux, linux


def test_buddhafinger_is_built_by_ritz1_and_stages_its_harland_elf():
    """AGAST #4834: the editor builds with a ritz1 compiler only (#4813),
    ritz1 itself since #5039, and only its Harland ELFs belong in the image:
    the editor as /bin/buddhafinger and as /bin/bf, and the save contract
    (#4835) as /bin/bf-save-contract."""
    assert "buddhafinger" in read_pkgs()
    fields = entry_fields("buddhafinger")
    assert fields.get("compiler") == ["ritz1_bootstrap"], fields
    assert fields.get("bin") == ["buddhafinger.harland:buddhafinger",
                                 "buddhafinger.harland:bf",
                                 "bf-save-contract.harland:bf-save-contract"], fields
    for name in ("buddhafinger.harland", "bf-save-contract.harland"):
        (harland,) = [b for b in manifest_bins("buddhafinger") if b["name"] == name]
        assert harland.get("target_os") == "harland", harland
    # The Linux editor is exactly what bin= keeps out. The benchmarks are
    # `bench/*.ritz` files on ritzunit's harness (AGAST #5276), not a
    # package binary.
    linux = {b["name"] for b in manifest_bins("buddhafinger") if b.get("target_os") == "linux"}
    assert linux == {"buddhafinger"}, linux


def test_harland_compiler_is_staged_as_the_bootstrap():
    """AGAST #5068 step 1: the stage-1 compiler is ritz1_bootstrap, so the
    Harland image stages its ELF as /bin/ritz1_bootstrap, and ritz-lsp
    searches for exactly that name there (no $RITZ1 or $PATH on Harland)."""
    assert "ritz/ritz1" in read_pkgs()
    fields = entry_fields("ritz/ritz1")
    assert fields.get("bin") == ["ritz1.harland:ritz1_bootstrap"], fields
    assert "ritz1_bootstrap" in package_bin_names("ritz/ritz1")
    ritz_check = (INDIUM / "user" / "ritz_check.ritz").read_text()
    assert 'run("/bin/ritz1_bootstrap", @args)' in ritz_check
    diagnostics = (PROJECTS / "ritz-lsp" / "src" / "diagnostics.ritz").read_text()
    assert 'find_command("ritz1_bootstrap")' in diagnostics


def test_only_ritz1_is_pinnable():
    """ritz1 is the bootstrap's fixed-point check, not a compiler
    an image is built with (AGAST #5039)."""
    for entry in read_entries():
        for f in entry[1:]:
            k, _, v = f.partition("=")
            assert k in ("compiler", "bin", "test"), f"{entry[0]}: unknown field {f!r}"
            if k == "compiler":
                assert v == "ritz1_bootstrap", f"{entry[0]}: {f}"


def test_bin_and_test_fields_name_real_bins():
    """A bin=/test= SRC is a [[bin]] of its package: a typo fails here, not as
    a silently thinner image (AGAST #5092)."""
    for pkg in read_pkgs():
        fields = entry_fields(pkg)
        built = {b["name"] for b in manifest_bins(pkg)}
        for key in ("bin", "test"):
            for value in fields.get(key, []):
                src = value.partition(":")[0]
                assert src in built, f"{pkg}: {key}={value}: no [[bin]] {src}"


# --- the stager, against a fake rz and a fake ritz1 build ---------------------


def _exe(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


def _manifest(elf: Path, compiler: str) -> None:
    Path(f"{elf}.manifest.json").write_text(json.dumps({"compiler": compiler}))


@pytest.fixture
def stager(tmp_path):
    """A repo with the real stager, two packages (`plain`; `ed`, pinned to
    ritz1 with a Linux and a Harland ELF), a fake rz whose manifests name
    its --compiler (ed's: $ED_COMPILER when set) and a fake ritz1 build that
    fails when $RITZ1_FAILS is set."""
    root = tmp_path / "repo"
    tools = root / "projects" / "indium" / "tools"
    tools.mkdir(parents=True)
    shutil.copy(STAGER, tools / STAGER.name)
    (root / "projects" / "indium" / "initramfs.pkgs").write_text(
        "plain\n# the editor\ned  compiler=ritz1_bootstrap  bin=ed.harland:ed\n"
    )
    log = tmp_path / "calls.log"
    # rz build PKG [--compiler C]: PKG's ELFs, each manifest naming C.
    _exe(root / "rz", f'echo "rz $*" >> {log}\n'
         'd="$PKGS_ROOT/$2/build/debug"; mkdir -p "$d"; c="${4:-ritz0}"\n'
         'names="$2"; [ "$2" = ed ] && { names="ed ed.harland"; c="${ED_COMPILER:-$c}"; }\n'
         '[ "$2" = mixed ] && names="keep drop"\n'
         'for n in $names; do echo "$n" > "$d/$n.elf"\n'
         '  echo "{\\"compiler\\": \\"$c\\"}" > "$d/$n.elf.manifest.json"; done\n')
    ritz1_make = tmp_path / "make-ritz1"
    _exe(ritz1_make, f'echo "make ritz1_bootstrap" >> {log}\n[ -z "${{RITZ1_FAILS:-}}" ]\n')
    env = dict(
        os.environ,
        RZ_CLI=str(root / "rz"),
        PKGS_ROOT=str(root / "projects"),
        RITZ1_MAKE=str(ritz1_make),
    )
    for k in ("COMPILER", "ED_COMPILER", "RITZ1_FAILS"):
        env.pop(k, None)
    return {"script": tools / STAGER.name, "env": env, "log": log,
            "root": root, "bin": tmp_path / "bin", "test": tmp_path / "test"}


def _stage(s, *args, **env) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(s["script"]), *args],
        env={**s["env"], **env}, capture_output=True, text=True, timeout=60,
    )


@pytest.mark.integration
def test_stager_builds_a_pinned_entry_with_ritz1_on_this_host(stager):
    """AGAST #5039: ritz1 is brought up to date once, then the pinned entry
    is an ordinary `rz build --compiler ritz1_bootstrap`; no builder image, no docker."""
    r = _stage(stager, str(stager["bin"]), str(stager["test"]))
    assert r.returncode == 0, r.stdout + r.stderr
    calls = stager["log"].read_text().splitlines()
    assert calls == ["make ritz1_bootstrap", "rz build plain", "rz build ed --compiler ritz1_bootstrap"], calls
    # Only the Harland ELF, as /bin/ed, with its manifest beside it.
    staged = sorted(p.name for p in stager["bin"].iterdir())
    assert staged == ["ed.elf", "ed.elf.manifest.json", "plain.elf", "plain.elf.manifest.json"]
    assert (stager["bin"] / "ed.elf").read_text() == "ed.harland\n"
    # No fixture in this list: /test is created, empty.
    assert stager["test"].is_dir() and list(stager["test"].iterdir()) == []


@pytest.mark.integration
def test_stager_stages_fixtures_in_test_and_everything_else_in_bin(stager):
    """AGAST #5092: `test=` names fixtures for /test; the package's other
    ELFs stay /bin, so a new tool needs no declaration to ship."""
    (stager["root"] / "projects/indium/initramfs.pkgs").write_text(
        "mixed  test=drop:fixture\n"
    )
    r = _stage(stager, str(stager["bin"]), str(stager["test"]))
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(p.name for p in stager["bin"].iterdir()) == [
        "keep.elf", "keep.elf.manifest.json"]
    assert sorted(p.name for p in stager["test"].iterdir()) == [
        "fixture.elf", "fixture.elf.manifest.json"]
    # SRC is drop.elf; it is renamed to the DEST, /test/fixture.
    assert (stager["test"] / "fixture.elf").read_text() == "drop\n"


@pytest.mark.integration
def test_stager_refuses_a_pinned_entry_built_by_another_compiler(stager):
    r = _stage(stager, str(stager["bin"]), str(stager["test"]), ED_COMPILER="ritz1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: ed.harland.elf was built by ritz1, not ritz1_bootstrap" in r.stdout


@pytest.mark.integration
def test_stager_refuses_a_ritz1_pin(stager):
    (stager["root"] / "projects/indium/initramfs.pkgs").write_text(
        "ed  compiler=ritz1  bin=ed.harland:ed\n"
    )
    r = _stage(stager, str(stager["bin"]), str(stager["test"]))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: ed: compiler=ritz1: only compiler=ritz1_bootstrap can be pinned" in r.stdout
    assert not stager["log"].exists()


@pytest.mark.integration
def test_stager_fails_when_ritz1_does_not_build(stager):
    r = _stage(stager, str(stager["bin"]), str(stager["test"]), RITZ1_FAILS="1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: ritz1_bootstrap did not build" in r.stdout
    assert stager["log"].read_text().splitlines() == ["make ritz1_bootstrap"]


@pytest.mark.integration
def test_stager_builds_ritz1_for_compiler_ritz1_without_a_pin(stager):
    (stager["root"] / "projects/indium/initramfs.pkgs").write_text("plain\n")
    r = _stage(stager, str(stager["bin"]), str(stager["test"]), COMPILER="ritz1_bootstrap")
    assert r.returncode == 0, r.stdout + r.stderr
    assert stager["log"].read_text().splitlines() == ["make ritz1_bootstrap", "rz build plain --compiler ritz1_bootstrap"]
    r = _stage(stager, str(stager["bin"]), str(stager["test"]), COMPILER="ritz0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert stager["log"].read_text().splitlines()[2:] == ["rz build plain --compiler ritz0"]


@pytest.mark.integration
def test_stager_check_compiler_holds_unpinned_entries_to_it(stager):
    # COMPILER=ritz1_bootstrap builds `plain` with ritz1_bootstrap; the pinned entry keeps its own.
    r = _stage(stager, "--check-compiler", "ritz1_bootstrap", str(stager["bin"]), str(stager["test"]), COMPILER="ritz1_bootstrap")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "rz build plain --compiler ritz1_bootstrap" in stager["log"].read_text()
    # A stale ritz0 `plain` fails the check.
    r = _stage(stager, "--no-build", "--check-compiler", "ritz1_bootstrap", str(stager["bin"]), str(stager["test"]))
    assert r.returncode == 0, r.stdout + r.stderr
    _manifest(stager["root"] / "projects/plain/build/debug/plain.elf", "ritz0")
    r = _stage(stager, "--no-build", "--check-compiler", "ritz1_bootstrap", str(stager["bin"]), str(stager["test"]))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: plain.elf was built by ritz0, not ritz1_bootstrap" in r.stdout


@pytest.mark.integration
def test_stager_no_build_stages_what_is_built_and_runs_nothing(stager):
    r = _stage(stager, "--no-build", str(stager["bin"]), str(stager["test"]))
    assert r.returncode == 0, r.stdout + r.stderr
    assert not stager["log"].exists()
    assert "note: plain: nothing built" in r.stdout
    assert "note: ed: ed.harland.elf not built" in r.stdout
    assert list(stager["bin"].iterdir()) == []
    assert list(stager["test"].iterdir()) == []


@pytest.mark.integration
def test_stager_build_only_stages_nothing(stager):
    r = _stage(stager, "--build-only")
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(stager["log"].read_text().splitlines()) == 3
    assert not stager["bin"].exists()


@pytest.mark.integration
def test_stager_fails_when_a_pinned_bin_is_missing(stager):
    (stager["root"] / "projects/indium/initramfs.pkgs").write_text(
        "ed  compiler=ritz1_bootstrap  bin=nope:ed\n"
    )
    r = _stage(stager, str(stager["bin"]), str(stager["test"]))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: ed built no nope.elf" in r.stdout


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_make_initramfs_stages_and_packs_the_listed_packages():
    out = subprocess.run(
        ["make", "-n", "-C", str(INDIUM), "-B", "build/initramfs.tar", "RITZ1_MAKE=true"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # The packages are built and staged by the stager, once, into /bin's and
    # /test's staging dirs (AGAST #5092)...
    stages = re.findall(r"tools/stage_initramfs\.sh (\S+) (\S+)", out)
    assert stages == [("build/initramfs-bin", "build/initramfs-test")], out
    assert not re.search(r"\brz build\b", out), out
    # ...and the tar is packed from both, not indium's build/debug.
    pack = [
        ln for ln in out.splitlines()
        if "mkinitramfs.py" in ln or "--bin-dir" in ln or "--test-dir" in ln
    ]
    assert any("--bin-dir build/initramfs-bin" in ln for ln in pack), out
    assert any("--test-dir build/initramfs-test" in ln for ln in pack), out
    assert not any("build/debug" in ln for ln in pack), out


# --- indium's Makefile: one compiler for the whole image (AGAST #5039) --------


def _make_n(target: str, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ("COMPILER", "MAKEFLAGS", "MAKELEVEL")}
    return subprocess.run(
        ["make", "-n", "-C", str(INDIUM), target, "RITZ1_MAKE=echo MAKE-RITZ1", *args],
        capture_output=True, text=True, check=True, env=env,
    ).stdout


@pytest.fixture
def ritz1_bin(tmp_path):
    exe = tmp_path / "ritz1"
    _exe(exe, "exit 0\n")
    return exe


def _builds(out: str) -> list[str]:
    """Every `rz build` line, the kernel's (harland's sub-make) included."""
    return [ln.strip() for ln in out.splitlines() if re.search(r"\brz build\b", ln)]


def _assert_one_compiler(out: str, compiler: str) -> None:
    assert out.count(f"indium: building with {compiler}") == 1, out
    builds = _builds(out)
    assert any("rz build harland" in b for b in builds), out
    assert builds and all(b.endswith(f"--compiler {compiler}") for b in builds), builds
    stages = [ln for ln in out.splitlines() if "stage_initramfs.sh" in ln]
    assert stages and all(f"COMPILER={compiler} " in ln for ln in stages), stages


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_shell_image_builds_with_ritz1_when_it_is_built(ritz1_bin):
    out = _make_n("shell-image", f"RITZ1_BIN={ritz1_bin}")
    _assert_one_compiler(out, "ritz1_bootstrap")
    # ...brought up to date first, once: a stale ritz1 is rebuilt, not used.
    assert out.count("MAKE-RITZ1") == 1, out
    assert out.index("MAKE-RITZ1") < out.index("rz build harland"), out


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_shell_image_builds_with_ritz0_when_ritz1_is_not_built(tmp_path):
    out = _make_n("shell-image", f"RITZ1_BIN={tmp_path / 'absent'}")
    _assert_one_compiler(out, "ritz0")
    assert "MAKE-RITZ1" not in out, out


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_compiler_override_wins(ritz1_bin, tmp_path):
    out = _make_n("shell-image", f"RITZ1_BIN={ritz1_bin}", "COMPILER=ritz0")
    _assert_one_compiler(out, "ritz0")
    assert "MAKE-RITZ1" not in out, out
    out = _make_n("shell-image", f"RITZ1_BIN={tmp_path / 'absent'}", "COMPILER=ritz1_bootstrap")
    _assert_one_compiler(out, "ritz1_bootstrap")
    assert "MAKE-RITZ1" in out, out


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
@pytest.mark.parametrize("target", ["shell", "initramfs-bin"])
def test_the_other_image_targets_use_the_one_compiler(ritz1_bin, target):
    out = _make_n(target, f"RITZ1_BIN={ritz1_bin}")
    assert out.count("indium: building with ritz1") == 1, out
    builds = _builds(out)
    assert all(b.endswith("--compiler ritz1_bootstrap") for b in builds), builds
    stages = [ln for ln in out.splitlines() if "stage_initramfs.sh" in ln]
    assert stages and all("COMPILER=ritz1_bootstrap " in ln for ln in stages), stages
