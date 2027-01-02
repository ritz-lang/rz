#!/usr/bin/env python3
"""What the Indium image ships: one rule, no list (projects/indium/docs/DISTRIBUTION.md section 5).

A `[[bin]]` with `target_os = "harland"` in a workspace package ships at
`/bin/<name>`; the exceptions sit beside the binary (`[indium]`,
`[bin.NAME.indium]`). projects/indium/tools/indium_build.py is the one
planner and the one stager. These tests hold the plan to the tree in both
directions and restate no list:

  * built but not shipped: every Harland bin in the workspace is planned
    exactly once, or is `ship = false` with a reason, or sits in a fixture
    workspace;
  * shipped or expected but not built: every /bin/NAME and /test/NAME that
    init, the shell session, the dev-box smoke or a boot script names is
    planned (unless the source declares it `image-optional`, meaning the
    program falls back when it is absent); no path has two owners; nothing
    is in both /bin and /test; the staged directories hold exactly the plan;
  * the planner, against a fake workspace: a new Harland bin ships with no
    other edit, and each plan error stops the build before anything runs;
  * every consumer stages through the planner and keeps no list of its own;
  * indium's Makefile picks one compiler for the whole image.

Run with:
    python3 -m pytest projects/ritz/tools/test_indium_initramfs_pkgs.py -q
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
PROJECTS = REPO / "projects"
INDIUM = PROJECTS / "indium"
INDIUM_TOOLS = INDIUM / "tools"
PLANNER = INDIUM_TOOLS / "indium_build.py"
HARLAND_TOOLS = PROJECTS / "harland" / "tools"

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(INDIUM_TOOLS))
import indium_build  # noqa: E402
from case_table import assert_rows  # noqa: E402

# The planner and the Makefile run as subprocesses throughout.
pytestmark = pytest.mark.integration

CONSUMERS = (
    INDIUM / "Makefile",
    INDIUM_TOOLS / "mkiso.sh",
    INDIUM_TOOLS / "build_os.sh",
    HARLAND_TOOLS / "net_latency.sh",
    HARLAND_TOOLS / "test_ntp_boot.sh",
    HARLAND_TOOLS / "test_valet_boot.sh",
)

# The boot scripts that consume the OS image out/ read-only: they source
# harland/tools/os_out.sh and never build or stage themselves.
BOOT_CONSUMERS = tuple(
    HARLAND_TOOLS / name
    for name in (
        "session_suite.sh", "test_tier1_boot.sh", "test_shell_boot.sh",
        "test_deckard_monorepo_boot.sh",
        "test_svcd_boot.sh", "test_svcd_critical_boot.sh", "test_job_limits_boot.sh",
        "test_wifi_boot.sh", "test_service_names_boot.sh",
        "test_service_demand_boot.sh",
        "test_netd_svcd_boot.sh", "test_netd_capture_boot.sh", "test_tcp_boot.sh", "test_nic_handover_boot.sh", "test_exchange_handover_boot.sh",
        "test_blk_assign_boot.sh", "test_blockdrv_boot.sh", "test_goliathd_boot.sh",
        "test_storage_crash_boot.sh", "test_service_swap_boot.sh",
        "test_netd_swap_live_boot.sh", "test_netd_crash_boot.sh",
        "test_fbcon_boot.sh", "test_splash_boot.sh", "test_ps2_boot.sh", "test_usb_boot.sh",
        "test_hda_boot.sh", "test_msix_boot.sh",
        "test_virtio_keyboard_boot.sh", "test_pointer_boot.sh", "boot_suite.sh",
        "test_esp_initramfs_boot.sh", "test_ahci_boot.sh", "test_nvme_boot.sh",
        "test_nvme_ap_boot.sh", "test_irq_dest_boot.sh", "test_selfbuild_boot.sh",
        "test_rz_test_boot.sh", "test_package_bytes_boot.sh",
        "test_netd_restart_boot.sh", "test_netd_edit_swap_boot.sh",
        "test_prof_boot.sh", "test_service_sched_boot.sh", "test_intent_log_boot.sh", "test_scrub_boot.sh",
        "test_g2_powercut_boot.sh",
        "build_selfhost_image.sh",
    )
) + (
    INDIUM_TOOLS / "test_prism_boot.sh",
    INDIUM_TOOLS / "test_dev_services_boot.sh",
    PROJECTS / "buddhafinger" / "tools" / "test_harland_console.sh",
    PROJECTS / "ssh" / "tools" / "test_ssh_shell_boot.sh",
)

# Where the guest's programs name an image path, as `"/bin/NAME"`.
GUEST_SOURCES = (
    *sorted((INDIUM / "src").glob("*.ritz")),
    HARLAND_TOOLS / "shell_session.py",
    INDIUM_TOOLS / "devbox_smoke.sh",
)
# Where a boot script picks a staged ELF, as `$INITRAMFS_BIN/NAME.elf`.
BOOT_SOURCES = (
    *sorted(HARLAND_TOOLS.glob("*.sh")),
    *sorted(INDIUM_TOOLS.glob("*.sh")),
    INDIUM / "Makefile",
    *sorted((PROJECTS / "buddhafinger" / "tools").glob("*.sh")),
)
# The dev-box image's link inputs in /bin are files, not programs.
LINK_INPUT_SUFFIXES = (".o", ".ld", ".s")
# Directories whose packages are fixtures copied into scratch workspaces.
FIXTURE_DIRS = ("testdata", "fixtures")


@pytest.fixture(scope="module")
def plan() -> indium_build.Plan:
    return indium_build.make_plan(REPO)


def _all_manifests() -> list[Path]:
    """Every ritz.toml in the tree, independent of the planner's scan."""
    found = []
    for top in ("projects", "bench"):
        for p in sorted((REPO / top).glob("**/ritz.toml")):
            parts = p.relative_to(REPO).parts
            if "build" in parts or ("docs", "archive") in zip(parts, parts[1:]):
                continue
            found.append(p)
    return found


def _harland_bins(path: Path) -> list[str]:
    config = tomllib.loads(path.read_text())
    return [b["name"] for b in config.get("bin", [])
            if b.get("target_os") == indium_build.TARGET_OS]


def _named(sources, pattern: str) -> dict[str, set[str]]:
    """Each image directory's names `pattern` finds, keyed /bin and /test."""
    names: dict[str, set[str]] = {"/bin": set(), "/test": set()}
    for src in sources:
        for d, name in re.findall(pattern, src.read_text()):
            if not name.endswith(LINK_INPUT_SUFFIXES):
                names[f"/{d.lower()}"].add(name)
    return names


# A guest may name an image path it tries and does without: init starts the
# M1 split session's programs when the image carries them and falls back to
# the v1 session when either is absent. The source declares such a path on a
# `# image-optional: /bin/NAME` line, in the file that names it.
OPTIONAL_LINE = re.compile(r"\s*#\s*image-optional:(.*)$")
IMAGE_PATH = r"/(bin|test)/([A-Za-z0-9_.-]+)"


def _declared_optional(sources) -> dict[str, set[str]]:
    """The image paths `sources` declare `image-optional`."""
    names: dict[str, set[str]] = {"/bin": set(), "/test": set()}
    for src in sources:
        for line in src.read_text().splitlines():
            match = OPTIONAL_LINE.match(line)
            if match:
                for d, name in re.findall(IMAGE_PATH, match.group(1)):
                    names[f"/{d}"].add(name)
    return names


def guest_names() -> dict[str, set[str]]:
    """The image paths the guest's programs require the plan to ship; a path
    the program falls back from when it is absent is not required."""
    required = _named(GUEST_SOURCES, r'"/(bin|test)/([A-Za-z0-9_.-]+)"')
    for d, names in _declared_optional(GUEST_SOURCES).items():
        required[d] -= names
    return required


BOOT_ELF = re.compile(r"\$\{?INITRAMFS_(BIN|TEST)\}?/([A-Za-z0-9_.-]+)\.elf")


def _boot_names_text(text: str) -> dict[str, set[str]]:
    """The `/bin` and `/test` names a boot script requires the plan to ship.

    A line that probes for a file with `[ -f ... ]` / `[ -e ... ]` is asking
    whether an optional stage is present, not requiring it: a script may name
    `/bin/prismd` under a guard while the bin does not exist yet.  A name on
    any other line is a real requirement."""
    names: dict[str, set[str]] = {"/bin": set(), "/test": set()}
    for line in text.splitlines():
        if "-f " in line or "-e " in line:
            continue
        for d, name in BOOT_ELF.findall(line):
            if not name.endswith(LINK_INPUT_SUFFIXES):
                names[f"/{d.lower()}"].add(name)
    return names


def boot_names() -> dict[str, set[str]]:
    names: dict[str, set[str]] = {"/bin": set(), "/test": set()}
    for src in BOOT_SOURCES:
        found = _boot_names_text(src.read_text())
        for d in names:
            names[d] |= found[d]
    for d, optional in _declared_optional(BOOT_SOURCES).items():
        names[d] -= optional
    return names


def test_a_guarded_probe_is_not_a_required_path():
    """`[ -f $INITRAMFS_BIN/foo.elf ]` asks whether an optional stage is
    present; it does not require the plan to ship foo.  A copy on any other
    line is a real requirement."""
    text = (
        'if [ -f "$INITRAMFS_BIN/prismd.elf" ]; then\n'
        '    cp "$INITRAMFS_BIN/hello.elf" "$TMP/bin/"\n'
        'fi\n'
    )
    found = _boot_names_text(text)
    assert "prismd" not in found["/bin"]
    assert "hello" in found["/bin"]

# --- built but not shipped ---------------------------------------------------


def test_the_plan_builds(plan):
    assert plan.units, "the plan ships nothing"
    assert len({p.name for p in plan.packages}) == len(plan.packages)


def test_every_harland_bin_is_planned_once_or_skipped_with_a_reason(plan):
    """No Harland bin is built and silently left out of the image."""
    planned: dict[tuple[str, str], int] = {}
    for u in plan.units:
        planned[(u.package, u.bin)] = planned.get((u.package, u.bin), 0) + 1
    skipped = {(s.package, s.bin): s.reason for s in plan.skipped}
    problems = []
    for toml in _all_manifests():
        pkg = indium_build.package_name(REPO, toml.parent)
        for name in _harland_bins(toml):
            key = (pkg, name)
            if key in skipped:
                if not skipped[key]:
                    problems.append(f"{pkg}:{name}: ship = false with no reason")
                continue
            count = planned.get(key, 0)
            if count == 1:
                continue
            parts = toml.relative_to(REPO).parts
            if count == 0 and any(d in parts for d in FIXTURE_DIRS):
                continue
            problems.append(f"{pkg}:{name}: planned {count} times")
    assert not problems, "\n".join(problems)


def test_an_excluded_package_ships_only_with_an_indium_table(plan):
    """buddhafinger and ritz/ritz1 are out of the sweep and in the image."""
    names = {p.name for p in plan.packages}
    assert {"buddhafinger", "ritz/ritz1"} <= names, names
    for p in ("buddhafinger", "ritz/ritz1"):
        assert "indium" in tomllib.loads((PROJECTS / p / "ritz.toml").read_text())


def test_every_indium_table_is_on_a_harland_bin():
    """A `[bin.NAME.indium]` on a hosted bin would be ignored: refuse it."""
    stray = []
    for toml in _all_manifests():
        for entry in tomllib.loads(toml.read_text()).get("bin", []):
            if indium_build.bin_rule(entry) and entry.get("target_os") != indium_build.TARGET_OS:
                stray.append(f"{toml.relative_to(REPO)}: {entry['name']}")
    assert not stray, stray


# --- shipped or expected but not built ---------------------------------------


@pytest.mark.parametrize("source", ["guest", "boot"])
def test_every_named_image_path_is_planned(plan, source):
    """init, the shell session, the dev-box smoke and the boot scripts only
    name paths the plan ships, in the directory they name."""
    names = guest_names() if source == "guest" else boot_names()
    assert names["/bin"] and names["/test"], names
    paths = plan.by_path()
    missing = sorted(f"{d}/{n}" for d, ns in names.items() for n in ns
                     if f"{d}/{n}" not in paths)
    assert not missing, f"named but not planned: {missing}"


def test_init_spawns_tools_from_bin_and_fixtures_from_test():
    names = guest_names()
    assert {"rzsh", "ping", "udp-send", "udp-recv"} <= names["/bin"], names["/bin"]
    assert {"hello", "hello_gfx", "hello_tier1", "spin"} <= names["/test"], names["/test"]


def test_nothing_is_in_both_bin_and_test(plan):
    by_dir: dict[str, set[str]] = {"/bin": set(), "/test": set()}
    for path in plan.by_path():
        d, _, name = path.rpartition("/")
        by_dir[d].add(name)
    assert not by_dir["/bin"] & by_dir["/test"], sorted(by_dir["/bin"] & by_dir["/test"])


def test_the_toolchain_and_cli_ship_under_their_guest_names(plan):
    """The guest's ritz1 -> rllvm -> rld, the CLI, the editor and rperf."""
    paths = plan.by_path()
    assert "/bin/ritz1_bootstrap" not in paths
    want = {
        "/bin/ritz1": ("ritz/ritz1", "ritz1.harland"),
        "/bin/rllvm": ("rllvm", "rllvm.harland"),
        "/bin/rld": ("rld", "rld.harland"),
        "/bin/razm": ("razm", "razm.harland"),
        "/bin/rz": ("rz", "rz.harland"),
        "/bin/buddhafinger": ("buddhafinger", "buddhafinger.harland"),
        "/bin/bf": ("buddhafinger", "buddhafinger.harland"),
        "/bin/rg": ("coreutils", "ritzgrep"),
        "/bin/rperf": ("rperf", "rperf.harland"),
    }
    got = {p: (paths[p].package, paths[p].bin) for p in want if p in paths}
    assert got == want
    assert 'find_command("ritz1")' in (
        PROJECTS / "ritz-lsp" / "src" / "diagnostics.ritz").read_text()


def test_indium_declares_init_and_setup_and_each_moved_program_ships_from_its_owner(plan):
    """Indium is a distribution: its package is init and the first-boot setup init runs. Each
    mode is a boot word, not a second init; /bin/echo and /bin/ps come from
    coreutils alone, and the supervisor and its boot tests' checks from
    harland's svc package, at their old image paths."""
    assert _harland_bins(INDIUM / "ritz.toml") == ["init", "indium-setup"]
    assert not (INDIUM / "user").exists()
    paths = plan.by_path()
    want = {
        "/bin/init": ("indium", "init"),
        "/bin/indium-setup": ("indium", "indium-setup"),
        "/bin/echo": ("coreutils", "echo"),
        "/bin/ps": ("coreutils", "ps"),
        "/bin/svcd": ("harland/svc", "svcd"),
        "/test/svc_probe": ("harland/svc", "svc_probe"),
        "/test/order_probe": ("harland/svc", "order_probe"),
        "/test/room_probe": ("harland/svc", "room_probe"),
        "/test/log_probe": ("harland/svc", "log_probe"),
        "/bin/svcstore": ("harland/svc", "svcstore"),
        "/test/netd_check": ("harland/svc", "netd_check"),
        "/test/capture_check": ("harland/svc", "capture_check"),
    }
    got = {p: (paths[p].package, paths[p].bin) for p in want if p in paths}
    assert got == want
    for gone in ("/bin/init_interactive", "/bin/init_prism"):
        assert gone not in paths, gone


REGISTRY = PROJECTS / "prism" / "src" / "broker" / "registry.ritz"


REGISTRY_APPS = [
    ("imgview", "imgview"), ("calc", "calc"), ("jamz", "jamz-window"),
    ("richtext", "richtext"),
]


def test_each_desktop_app_the_registry_launches_ships_at_its_path(plan):
    """prism-open's built-in registry launches these by image path, so each
    is a Harland bin of its own package at /bin/<bin>.  One test over a
    table (docs/TESTING.md): the rows share one plan and one read."""
    registry = REGISTRY.read_text()
    paths = plan.by_path()
    for package, bin in REGISTRY_APPS:
        path = f"/bin/{bin}"
        assert f"| {path} |" in registry, f"the registry names {path}"
        assert path in paths, f"{path} is not in the image"
        assert (paths[path].package, paths[path].bin) == (package, bin), path


def test_buddhafinger_and_deckard_are_pinned_to_ritz1(plan):
    pins = {p.name: p.compiler for p in plan.packages
            if p.name in ("buddhafinger", "deckard")}
    assert pins == {"buddhafinger": "ritz1", "deckard": "ritz1"}


def test_the_staged_directories_hold_exactly_the_plan(plan, tmp_path):
    """Every planned ELF is staged at its path, and nothing else: a built
    ELF outside the plan (a Linux binary, a skipped bin) stays out."""
    pkgs_root = tmp_path / "pkgs"
    for u in plan.units:
        d = pkgs_root / u.package / "build" / "debug"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{u.bin}.elf").write_text(u.bin)
    for s in plan.skipped:
        d = pkgs_root / s.package / "build" / "debug"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{s.bin}.elf").write_text(s.bin)
    out = {"/bin": tmp_path / "bin", "/test": tmp_path / "test"}
    r = subprocess.run(
        [sys.executable, str(PLANNER), "stage", "--no-build", str(out["/bin"]), str(out["/test"])],
        # A compiler other than ritz0, so no pin asks for a build manifest.
        env={**os.environ, "PKGS_ROOT": str(pkgs_root), "COMPILER": "ritz1"},
        capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    staged = {f"{d}/{p.name.removesuffix('.elf')}" for d, root in out.items()
              for p in root.iterdir()}
    assert staged == set(plan.by_path())


# --- the builder image (DISTRIBUTION.md section 5.5) --------------------------

DISTRIBUTION = INDIUM / "docs" / "DISTRIBUTION.md"
BUILDER_SECTION = "### 5.5 The builder image"
# A program the builder image runs, by where its path is written: the
# guest build's toolchain, svcd and the services it starts, init's login, shell and
# Prism modes, the program authd starts at a login, and the split session's.
BUILDER_NEEDS = (
    (PROJECTS / "rz/src/guest_build.ritz", r'path_join\(root, "(bin/[\w.-]+)"\)'),
    (INDIUM / "services", r'^exec = "(/bin/[\w.-]+)"'),
    (INDIUM / "src/init_login.ritz", r'"(/bin/[\w.-]+)"'),
    (INDIUM / "src/init_modes.ritz", r'"(/bin/[\w.-]+)"'),
    (INDIUM / "src/init_split.ritz", r'"(/bin/[\w.-]+)"'),
    (INDIUM / "src/init_setup.ritz", r'"(/bin/[\w.-]+)"'),
    (INDIUM / "src/init_svcd.ritz", r'"(/bin/[\w.-]+)"'),
    (PROJECTS / "authd/lib/session_host.ritz", r'"(/bin/[\w.-]+)"'),
    (PROJECTS / "prism/src/broker/lock.ritz", r'PROMPT_PROGRAM: StrView = "(/bin/[\w.-]+)"'),
    (PROJECTS / "prism/src/broker/registry.ritz", r'TERMINAL_PROGRAM: StrView = "(/bin/[\w.-]+)"'),
    (PROJECTS / "prism/src/broker/seat.ritz", r'GREETER_APP: StrView = "([\w.-]+)"'),
    (PROJECTS / "prism/src/broker/session.ritz", r'SESSION_APPS: \[\d+\]StrView = \[(.*)\]'),
)


def _base_paths(plan) -> set[str]:
    return {p for u in plan.units if u.tier == "base" for p in u.paths()}


def _needed_paths(full: set[str]) -> dict[str, str]:
    """Each image path a builder-image boot runs, and the file naming it. A
    session app the registry may lack (one the full image does not ship) is
    not a need."""
    needs: dict[str, str] = {}
    for where, pattern in BUILDER_NEEDS:
        files = sorted(where.glob("*.toml")) if where.is_dir() else [where]
        for f in files:
            for m in re.finditer(pattern, f.read_text(), re.M):
                for word in re.findall(r'"([^"]+)"', m.group(1)) or [m.group(1)]:
                    path = word if word.startswith("/") else f"/bin/{word.removeprefix('bin/')}"
                    if path in full:
                        needs.setdefault(path, str(f.relative_to(REPO)))
    return needs


def _builder_table() -> set[str]:
    """The image paths DISTRIBUTION.md's builder table names."""
    text = DISTRIBUTION.read_text()
    assert BUILDER_SECTION in text, f"{DISTRIBUTION} has no '{BUILDER_SECTION}'"
    section = text.split(BUILDER_SECTION, 1)[1].split("\n## ", 1)[0].split("\n### ", 1)[0]
    return {p for cell in re.findall(r"^\| (`/bin/[^|]*)\|", section, re.M)
            for p in re.findall(r"`(/bin/[\w.-]+)`", cell)}


def _the_builder_image_holds_every_program_its_boot_runs(plan):
    full = set(plan.by_path())
    needs = _needed_paths(full)
    for tool in ("/bin/ritz1", "/bin/rllvm", "/bin/rld", "/bin/svcd", "/bin/login",
                 "/bin/prism-session", "/bin/prismterm"):
        assert tool in needs, f"the needs scan lost {tool}: a pattern no longer matches"
    missing = {p: f for p, f in needs.items() if p not in _base_paths(plan)}
    assert not missing, ("not in the base tier ([indium] tier = \"base\"), though the "
                         f"builder image runs it: {missing}")


def _the_builder_table_names_exactly_the_base_tier(plan):
    """The table says why each base program is there; a program in one and
    not the other is drift."""
    base, table = _base_paths(plan), _builder_table()
    assert not base - table, f"base tier, not in {BUILDER_SECTION}: {sorted(base - table)}"
    assert not table - base, f"in {BUILDER_SECTION}, not base tier: {sorted(table - base)}"


def _the_builder_image_has_the_named_toolchain(plan):
    """The toolchain a person develops with on the guest, and the editor."""
    base = _base_paths(plan)
    for tool in ("/bin/rz", "/bin/ritz1", "/bin/rllvm", "/bin/razm", "/bin/rld",
                 "/bin/rzsh", "/bin/deckard", "/bin/init"):
        assert tool in base, f"{tool} is not in the base tier"
    assert not any(p.startswith("/test/") for p in base)


BUILDER_ROWS = (
    _the_builder_image_holds_every_program_its_boot_runs,
    _the_builder_table_names_exactly_the_base_tier,
    _the_builder_image_has_the_named_toolchain,
)


def test_the_builder_image_is_the_base_tier_and_holds_what_it_runs(plan):
    """The real tree's base tier against what the builder boot runs and what
    DISTRIBUTION.md 5.5 names, as table rows (AGAST #7353, docs/TESTING.md)."""
    assert_rows(lambda body: body(plan),
                [(f"test{body.__name__}", (body,)) for body in BUILDER_ROWS])


# --- the planner, against a fake workspace -----------------------------------


def _exe(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


def _harland_bin(name: str, extra: str = "") -> str:
    return f'[[bin]]\nname = "{name}"\ntarget_os = "harland"\n{extra}'


@pytest.fixture
def ws(tmp_path):
    return _workspace(tmp_path)


def _workspace(tmp_path: Path) -> dict:
    """A workspace with the real planner and two packages: `plain` (one
    Harland bin) and `ed` (excluded from the sweep, pinned to
    ritz1, a Linux and a Harland bin). Its fake rz writes each
    Harland bin's ELF with a manifest naming its --compiler (ed's:
    $ED_COMPILER when set); its fake ritz1 build fails when $RITZ1_FAILS is
    set. The share is one job, so packages build one at a time. A table
    test's rows each take their own, in a directory of their own."""
    root = tmp_path / "repo"
    tools = root / "projects" / "indium" / "tools"
    tools.mkdir(parents=True)
    for f in ("elf_strip.py", "indium_build.py", "indium_version.py", "package_pool.py", "src_layer.py",
              "phase.py"):
        shutil.copy(INDIUM_TOOLS / f, tools / f)
    (root / "projects/ritz/tools").mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "projects/ritz/tools/job_sizing.py", root / "projects/ritz/tools")
    (root / "rz.toml").write_text(
        '[workspace]\nmembers = ["projects/**"]\n'
        '[workspace.exclude]\n"projects/ed" = "ritz1 only"\n')
    w = {"root": root, "bin": tmp_path / "bin", "test": tmp_path / "test",
         "log": tmp_path / "calls.log"}
    write_pkg(w, "plain", _harland_bin("plain"))
    write_pkg(w, "ed", '[indium]\ncompiler = "ritz1"\n'
              '[[bin]]\nname = "ed"\ntarget_os = "linux"\n'
              + _harland_bin("ed.harland"))
    _exe(root / "rz", f'[ "$2" = --help ] && exit 0\necho "rz $*" >> {w["log"]}\n'
         'd="$PKGS_ROOT/$2/build/debug"; mkdir -p "$d"; c=ritz0; prev=\n'
         'for a in "$@"; do [ "$prev" = --compiler ] && c=$a; prev=$a; done\n'
         '[ "$2" = ed ] && c="${ED_COMPILER:-$c}"\n'
         'for n in $(sed -n "s/^name = \\"\\(.*\\)\\"/\\1/p" "$PKGS_ROOT/$2/ritz.toml"); do\n'
         '  echo "$n" > "$d/$n.elf"\n'
         '  echo "{\\"compiler\\": \\"$c\\"}" > "$d/$n.elf.manifest.json"; done\n')
    ritz1_make = tmp_path / "make-ritz1"
    _exe(ritz1_make, f'echo "make ritz1" >> {w["log"]}\n[ -z "${{RITZ1_FAILS:-}}" ]\n')
    env = dict(os.environ, RZ_CLI=str(root / "rz"), PKGS_ROOT=str(root / "projects"),
               RITZ1_MAKE=str(ritz1_make), RZ_TIMING="0", RZ_GATE_JOBS="1")
    for k in ("COMPILER", "ED_COMPILER", "RITZ1_FAILS", "INDIUM_WORKSPACE",
              "RZ_GATE_JOBS_FILE"):
        env.pop(k, None)
    w["env"] = env
    return w


def write_pkg(w, name: str, body: str) -> None:
    d = w["root"] / "projects" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "ritz.toml").write_text(f'[package]\nname = "{name}"\n{body}')


def run(w, *args, **env) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(w["root"] / "projects/indium/tools/indium_build.py"), *args],
        env={**w["env"], **env}, capture_output=True, text=True, timeout=60)


def stage(w, *args, **env) -> subprocess.CompletedProcess:
    return run(w, "stage", *args, str(w["bin"]), str(w["test"]), **env)


def planned(w) -> list[str]:
    r = run(w, "plan")
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.splitlines()


def staged(d: Path) -> list[str]:
    return sorted(p.name for p in d.iterdir())


def test_plan_ships_every_harland_bin_by_the_rule(ws):
    assert planned(ws) == ["/bin/ed ed ed.harland", "/bin/plain plain plain"]


def test_a_new_harland_bin_ships_with_no_other_edit(ws):
    """The acceptance: add an app to a package and the next image has it."""
    write_pkg(ws, "plain", _harland_bin("plain") + _harland_bin("demo.harland"))
    write_pkg(ws, "newpkg", _harland_bin("newapp") + '[[bin]]\nname = "host"\n')
    assert planned(ws) == ["/bin/ed ed ed.harland", "/bin/newapp newpkg newapp",
                           "/bin/plain plain plain", "/bin/demo plain demo.harland"]


def test_a_removed_bin_leaves_nothing_behind(ws):
    write_pkg(ws, "plain", "")
    r = stage(ws)
    assert r.returncode == 0, r.stdout + r.stderr
    assert staged(ws["bin"]) == ["ed.elf", "ed.elf.manifest.json"]


def test_dir_install_and_aliases_place_a_bin(ws):
    write_pkg(ws, "plain", '[indium]\ndir = "/test"\n'
              + _harland_bin("fixture") + _harland_bin("tool")
              + '[bin.tool.indium]\ninstall = "/bin/tool"\naliases = ["t"]\n')
    assert planned(ws) == ["/bin/ed ed ed.harland", "/test/fixture plain fixture",
                           "/bin/tool plain tool", "/bin/t plain tool"]
    r = stage(ws)
    assert r.returncode == 0, r.stdout + r.stderr
    assert staged(ws["bin"]) == ["ed.elf", "ed.elf.manifest.json", "t.elf",
                                 "t.elf.manifest.json", "tool.elf", "tool.elf.manifest.json"]
    assert staged(ws["test"]) == ["fixture.elf", "fixture.elf.manifest.json"]


def test_an_excluded_package_without_an_indium_table_is_not_scanned(ws):
    (ws["root"] / "rz.toml").write_text(
        '[workspace]\nmembers = ["projects/**"]\n'
        '[workspace.exclude]\n"projects/ed" = "x"\n"projects/fx" = "fixtures"\n')
    write_pkg(ws, "fx", _harland_bin("fixture_app"))
    assert planned(ws) == ["/bin/ed ed ed.harland", "/bin/plain plain plain"]


PLAN_ERRORS = {
    "duplicate-path": (_harland_bin("ed"), "/bin/ed: two owners, ed:ed.harland and plain:ed"),
    "skip-without-reason": (_harland_bin("x") + '[bin.x.indium]\nship = false\n',
                            "plain: bin 'x': ship = false needs a reason"),
    "outside-image": (_harland_bin("x") + '[bin.x.indium]\ninstall = "/usr/x"\n',
                      "plain: bin 'x': '/usr/x' is not a file in /bin or /test"),
    "alias-collision": (_harland_bin("x") + '[bin.x.indium]\ninstall = "/bin/plain"\n',
                        "/bin/plain: two owners"),
    "ritz1_bootstrap-pin": ('[indium]\ncompiler = "ritz1_bootstrap"\n' + _harland_bin("x"),
                            "plain: [indium] compiler = 'ritz1_bootstrap': only 'ritz1' can be pinned"),
    "bad-dir": ('[indium]\ndir = "/etc"\n' + _harland_bin("x"), "'/etc/x' is not a file in"),
    "unknown-tier": ('[indium]\ntier = "core"\n' + _harland_bin("x"),
                     "plain: [indium] tier = 'core': the one tier is 'base'"),
    "unknown-bin-tier": (_harland_bin("x") + '[bin.x.indium]\ntier = "full"\n',
                         "plain: bin 'x': tier = 'full': the one tier is 'base'"),
    "test-in-base": (_harland_bin("x") + '[bin.x.indium]\ninstall = "/test/x"\ntier = "base"\n',
                     "plain: bin 'x': /test/x is a test fixture: the builder image has no /test"),
}


def test_a_plan_error_stops_the_build_before_anything_runs(ws):
    def check(body, error):
        write_pkg(ws, "plain", _harland_bin("plain") + body)
        r = stage(ws)
        assert r.returncode == 1, r.stdout + r.stderr
        assert error in r.stderr
        assert not ws["log"].exists()

    assert_rows(check, list(PLAN_ERRORS.items()))


def test_ship_false_with_a_reason_is_not_staged(ws):
    write_pkg(ws, "plain", _harland_bin("plain") + _harland_bin("dup")
              + '[bin.dup.indium]\nship = false\nreason = "another package owns /bin/dup"\n')
    assert planned(ws) == ["/bin/ed ed ed.harland", "/bin/plain plain plain"]
    r = stage(ws)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "dup.elf" not in staged(ws["bin"])


def _tiered(w) -> None:
    """plain: Harland bins `plain` and `tool`, only `tool` in the base tier,
    and a Linux bin; ed: in the base tier whole."""
    write_pkg(w, "plain", _harland_bin("plain") + _harland_bin("tool")
              + '[bin.tool.indium]\ntier = "base"\n' + '[[bin]]\nname = "host"\n')
    write_pkg(w, "ed", '[indium]\ncompiler = "ritz1"\ntier = "base"\n'
              + _harland_bin("ed.harland"))


def _tier_base_plans_only_the_base_bins(ws):
    _tiered(ws)
    r = run(ws, "plan", "--tier", "base")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines() == ["/bin/ed ed ed.harland", "/bin/tool plain tool"]
    assert planned(ws) == ["/bin/ed ed ed.harland", "/bin/plain plain plain",
                           "/bin/tool plain tool"]
    r = run(ws, "packages", "--tier", "base")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines() == ["ed", "plain"]


def _tier_base_stage_builds_and_stages_only_the_base_bins(ws):
    """A package whose Harland bins are all base builds by its system; one
    with others names its base bins, so nothing else compiles."""
    _tiered(ws)
    r = stage(ws, "--tier", "base")
    assert r.returncode == 0, r.stdout + r.stderr
    builds = sorted(ln for ln in ws["log"].read_text().splitlines() if ln.startswith("rz "))
    assert builds == ["rz build ed --compiler ritz1 --target-os harland",
                      "rz build plain --target-os harland --bin tool"]
    assert staged(ws["bin"]) == ["ed.elf", "ed.elf.manifest.json",
                                 "tool.elf", "tool.elf.manifest.json"]


def _tier_base_stage_builds_a_with_package_whole_beside_the_base(ws):
    _tiered(ws)
    write_pkg(ws, "kern", '[[bin]]\nname = "kern"\n')
    r = stage(ws, "--tier", "base", "--with", "kern")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "rz build kern" in ws["log"].read_text().splitlines()
    assert "kern.elf" not in staged(ws["bin"])


def _a_with_package_builds_only_the_bins_it_names(ws):
    write_pkg(ws, "kern", '[[bin]]\nname = "k"\n[[bin]]\nname = "k2"\n[[bin]]\nname = "k3"\n')
    r = run(ws, "stage", "--build-only", "--with", "kern:k2,k3")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "rz build kern --bin k2,k3" in ws["log"].read_text().splitlines()
    for bad in ("kern:", ":k2"):
        assert run(ws, "stage", "--build-only", "--with", bad).returncode == 2, bad


def _tier_takes_only_base(ws):
    _tiered(ws)
    for args in (("plan", "--tier", "full"), ("plan", "--tier"), ("packages", "--tier", "x")):
        r = run(ws, *args)
        assert r.returncode == 2, (args, r.stdout + r.stderr)


TIER_ROWS = (
    _tier_base_plans_only_the_base_bins,
    _tier_base_stage_builds_and_stages_only_the_base_bins,
    _tier_base_stage_builds_a_with_package_whole_beside_the_base,
    _a_with_package_builds_only_the_bins_it_names,
    _tier_takes_only_base,
)


def test_tier_base_and_with_pick_what_builds_and_stages(tmp_path):
    """--tier base and --with, as table rows (AGAST #7353, docs/TESTING.md):
    each row is one old test, named as it was, on a workspace of its own."""
    def row(body):
        name = body.__name__.lstrip("_")
        body(_workspace(tmp_path / name))

    assert_rows(row, [(f"test{body.__name__}", (body,)) for body in TIER_ROWS])


def test_stage_builds_a_pinned_package_with_ritz1_on_this_host(ws):
    r = stage(ws)
    assert r.returncode == 0, r.stdout + r.stderr
    assert ws["log"].read_text().splitlines() == [
        "make ritz1", "rz build ed --compiler ritz1 --target-os harland",
        "rz build plain --target-os harland"]
    # Only the Harland ELF, as /bin/ed, with its manifest beside it.
    assert staged(ws["bin"]) == ["ed.elf", "ed.elf.manifest.json",
                                 "plain.elf", "plain.elf.manifest.json"]
    assert (ws["bin"] / "ed.elf").read_text() == "ed.harland\n"
    assert staged(ws["test"]) == []


def test_stage_refuses_a_pinned_package_built_by_another_compiler(ws):
    r = stage(ws, ED_COMPILER="ritz1_bootstrap")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: ed.harland.elf was built by ritz1_bootstrap, not ritz1" in r.stdout


def test_stage_fails_when_ritz1_does_not_build(ws):
    r = stage(ws, RITZ1_FAILS="1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: ritz1 did not build" in r.stdout
    assert ws["log"].read_text().splitlines() == ["make ritz1"]


def test_a_pin_yields_to_any_compiler_but_ritz0(ws):
    r = stage(ws, COMPILER="ritz1_bootstrap")
    assert r.returncode == 0, r.stdout + r.stderr
    assert ws["log"].read_text().splitlines() == [
        "rz build ed --compiler ritz1_bootstrap --target-os harland",
        "rz build plain --compiler ritz1_bootstrap --target-os harland"]
    ws["log"].unlink()
    r = stage(ws, COMPILER="ritz0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert ws["log"].read_text().splitlines() == [
        "make ritz1", "rz build ed --compiler ritz1 --target-os harland",
        "rz build plain --compiler ritz0 --target-os harland"]


def test_check_compiler_holds_unpinned_packages_to_it(ws):
    r = stage(ws, "--check-compiler", "ritz1_bootstrap", COMPILER="ritz1_bootstrap")
    assert r.returncode == 0, r.stdout + r.stderr
    plain = ws["root"] / "projects/plain/build/debug/plain.elf.manifest.json"
    plain.write_text(json.dumps({"compiler": "ritz0"}))
    r = stage(ws, "--no-build", "--check-compiler", "ritz1_bootstrap")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: plain.elf was built by ritz0, not ritz1_bootstrap" in r.stdout


def test_no_build_stages_what_is_built_and_runs_nothing(ws):
    r = stage(ws, "--no-build")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not ws["log"].exists()
    assert "note: plain: plain.elf not built; not staged" in r.stdout
    assert "note: ed: ed.harland.elf not built; not staged" in r.stdout
    assert staged(ws["bin"]) == [] and staged(ws["test"]) == []


def test_build_only_stages_nothing(ws):
    r = run(ws, "stage", "--build-only")
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(ws["log"].read_text().splitlines()) == 3
    assert not ws["bin"].exists()


def test_a_build_line_reaches_the_log_while_its_package_builds(ws, tmp_path):
    # A CI log is a pipe: a line held back until its package finishes is a
    # step that looks hung for as long as its slowest package builds.
    go = tmp_path / "go"
    _exe(ws["root"] / "rz", f'[ "$2" = --help ] && exit 0\necho "compiling $2"\n'
         f'for _ in $(seq 100); do [ -e {go} ] && exit 0; sleep 0.1; done\nexit 1\n')
    proc = subprocess.Popen(
        [sys.executable, str(ws["root"] / "projects/indium/tools/indium_build.py"),
         "stage", "--build-only"],
        env={**{k: v for k, v in ws["env"].items() if k != "PYTHONUNBUFFERED"},
             "RITZ1_MAKE": "true"},
        stdout=subprocess.PIPE, text=True)
    try:
        seen = []
        while not go.exists():
            line = proc.stdout.readline()
            assert line, f"rz exited before its line reached the log: {seen}"
            seen.append(line)
            if line.startswith("compiling "):
                go.touch()
    finally:
        go.touch()
        proc.communicate(timeout=60)
    assert proc.returncode == 0


def test_stage_fails_when_a_planned_elf_is_missing(ws):
    _exe(ws["root"] / "rz", "exit 0\n")
    r = stage(ws)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: ed built no ed.harland.elf" in r.stdout


# --- the package pool ---------------------------------------------------------

# A fake rz that logs `start PKG`, runs $RZ_FAKE/PKG/run when there is one
# and logs `end PKG`. In a script, `started PKG...` waits until each has
# started, and `also N` takes N spare slots as a build compiling N + 1 modules
# at once does, logs `with PKG N`, and puts them back when the script ends.
POOL_RZ = """
[ "$2" = --help ] && { echo "ready $4" >> "$RZ_FAKE/log"; exit 0; }
started() {
  for want in "$@"; do
    for _ in $(seq 200); do grep -q "^start $want$" "$RZ_FAKE/log" && continue 2; sleep 0.05; done
    echo "$want never started"; return 1
  done
}
exec 9<>"$RZ_JOB_SLOTS"
slots=
also() {
  while [ ${#slots} -lt $1 ]; do
    read -r -t 10 -N 1 -u 9 || { echo "no slot is spare"; return 1; }
    slots+=+
    echo "with $pkg ${#slots}" >> "$RZ_FAKE/log"
  done
}
pkg=$2
echo "start $2" >> "$RZ_FAKE/log"
echo "log of $2: $*"
rc=0
[ -e "$RZ_FAKE/$2/run" ] && { . "$RZ_FAKE/$2/run"; rc=$?; }
echo "end of $2"
echo "end $2" >> "$RZ_FAKE/log"
printf '%s' "$slots" >&9
exit $rc
"""


@pytest.fixture
def pool(ws, tmp_path):
    """`pool(jobs, {package: (deps, script)}, *args, **env)`: build those
    packages alone on a share of `jobs`; the run and the events it logged."""
    fake = tmp_path / "fake"
    fake.mkdir()
    _exe(ws["root"] / "rz", POOL_RZ)
    for name in ("ed", "plain"):
        shutil.rmtree(ws["root"] / "projects" / name)

    def build(jobs: int, packages: dict, *args: str, **env):
        (fake / "log").write_text("")
        for old in fake.glob("*/"):
            shutil.rmtree(ws["root"] / "projects" / old.name)
            shutil.rmtree(old)
        for name, (deps, script) in packages.items():
            table = "".join(f'{d} = {{ path = "../{d}" }}\n' for d in deps)
            write_pkg(ws, name, f"[dependencies]\n{table}" + _harland_bin(name))
            (fake / name).mkdir()
            (fake / name / "run").write_text(script)
        r = run(ws, "stage", "--build-only", *args, RZ_GATE_JOBS=str(jobs),
                RZ_FAKE=str(fake), **env)
        return r, (fake / "log").read_text().splitlines()

    return build


def _peak_slots(events: list[str]) -> int:
    """The most slots the running builds held at once."""
    held, peak = {}, 0
    for e in events:
        what, *rest = e.split()
        if what == "ready":
            continue
        name, *n = rest
        if what == "start":
            held[name] = 1
        elif what == "with":
            held[name] = 1 + int(n[0])
        elif what == "end":
            del held[name]
        peak = max(peak, sum(held.values()))
    return peak


def test_independent_packages_fill_the_share_and_never_pass_it(pool):
    # a and b can only finish together.
    r, events = pool(2, {"a": ([], "started b"), "b": ([], "started a"),
                         "c": ([], ""), "d": ([], ""), "e": ([], "")})
    assert r.returncode == 0, r.stdout + r.stderr
    assert _peak_slots(events) == 2, events
    assert sum(e.startswith("end ") for e in events) == 5


def test_a_running_build_takes_the_slots_no_package_needs(pool):
    # a gets the third slot at once and b's when b ends.
    r, events = pool(3, {"a": ([], "also 2"), "b": ([], "sleep 0.3")})
    assert r.returncode == 0, r.stdout + r.stderr
    assert _peak_slots(events) == 3, events
    assert events.index("with a 1") < events.index("end b") < events.index("with a 2")


def test_a_waiting_package_comes_before_a_running_builds_next_module(pool):
    # b ends while a wants its slot and c, which needs b, wants one too.
    r, events = pool(2, {"a": ([], "started b; also 1"), "b": ([], "sleep 0.3"),
                         "c": (["b"], "sleep 0.3")})
    assert r.returncode == 0, r.stdout + r.stderr
    assert events.index("start c") < events.index("with a 1"), events


def test_a_waiting_package_gets_the_slot_a_running_build_puts_back(pool):
    # b's end readies c and d: c has b's slot, and d the one a returns between
    # two modules. c ends only once d has started, and says nothing meanwhile
    # that would wake the pool.
    modules = ("also 1; started c; sleep 0.2; for _ in $(seq 60); do grep -q '^start d$' $RZ_FAKE/log && break; "
               "printf + >&9; slots=; sleep 0.002; also 1; done; "
               "grep -q '^start d$' $RZ_FAKE/log")
    r, events = pool(3, {"a": ([], modules), "b": ([], "started a"),
                         "c": (["b"], "started d"), "d": (["b"], "")})
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_package_starts_after_everything_it_depends_on(pool, ws):
    # app reaches base only through lib, which ships nothing.
    write_pkg(ws, "lib", '[dependencies]\nbase = { path = "../base" }\n')
    r, events = pool(4, {"app": (["lib"], ""), "base": ([], "started other"),
                         "other": ([], "")})
    assert r.returncode == 0, r.stdout + r.stderr
    assert events.index("end base") < events.index("start app"), events


def test_a_package_builds_beside_a_dependency_built_another_way(pool, ws):
    # Each pair can only finish together: neither may wait for the other.
    # A dependency built whole, or by another compiler, compiles its modules
    # for another target or into other objects than the dependent does.
    write_pkg(ws, "pin", '[indium]\ncompiler = "ritz1"\n[dependencies]\na = { path = "../a" }\n'
              + _harland_bin("pin"))

    def check(packages, args):
        r, _ = pool(2, packages, *args, COMPILER="ritz0")
        assert r.returncode == 0, r.stdout + r.stderr

    assert_rows(check, [
        ("whole-waits-for-planned", ({"a": ([], "started kernel"), "kernel": (["a"], "")},
                                     ("--with", "kernel"))),
        ("planned-waits-for-whole", ({"a": (["kernel"], ""), "kernel": ([], "started a")},
                                     ("--with", "kernel"))),
        ("whole-waits-for-whole", ({"tool": ([], "started kernel"), "kernel": (["tool"], "")},
                                   ("--with", "kernel", "--with", "tool"))),
        ("other-compiler", ({"a": ([], "started pin")}, ())),
    ])


def test_a_dependency_cycle_builds_nothing(pool):
    r, events = pool(4, {"a": (["b"], ""), "b": (["a"], "")})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: packages depend on each other: a, b" in r.stdout + r.stderr
    assert not [e for e in events if e.startswith("start")]


def test_logs_are_whole_and_in_plan_order(pool):
    r, events = pool(3, {"a": ([], "started c; sleep 0.3; echo a warns >&2"),
                         "b": ([], ""), "c": ([], "")})
    assert r.returncode == 0, r.stdout + r.stderr
    said = [ln for ln in r.stdout.splitlines() if " of " in ln or "warns" in ln]
    assert [ln.split(":")[0] for ln in said] == [
        "log of a", "a warns", "end of a", "log of b", "end of b", "log of c", "end of c"]


def test_a_failure_is_reported_and_the_others_still_build(pool):
    def check(scripts, code, says):
        r, events = pool(2, {n: (["a"] if n == "b" else [], s) for n, s in scripts.items()})
        assert r.returncode == code, r.stdout + r.stderr
        assert sum(e.startswith("end ") for e in events) == len(scripts), events
        for text in says:
            assert text in r.stdout + r.stderr, r.stdout + r.stderr

    failed = "(exit 1)"
    assert_rows(check, [
        ("one-fails", ({"a": failed, "b": "", "c": ""}, 1,
                       ["log of a", "FAIL: build of a failed", "FAIL: 1 of 3 packages: a\n"])),
        ("two-fail", ({"a": failed, "b": "", "c": failed}, 1,
                      ["FAIL: 2 of 3 packages: a, c\n"])),
        ("no-toolchain", ({"a": "(exit 3)", "b": ""}, 3,
                          ["SETUP ERROR: build of a: a toolchain binary is missing"])),
        # A broken package is the code's fault, whatever this machine lacks.
        ("both", ({"a": "(exit 3)", "b": failed}, 1, ["SETUP ERROR: build of a",
                                                      "FAIL: build of b failed"])),
    ])


def test_the_largest_package_starts_first(pool, ws):
    src = ws["root"] / "projects" / "big" / "src"
    src.mkdir(parents=True)
    (src / "main.ritz").write_text("#" * 1000)
    r, events = pool(1, {"a": ([], ""), "big": (["dep"], ""), "dep": ([], "")})
    assert r.returncode == 0, r.stdout + r.stderr
    starts = [e.split()[1] for e in events if e.startswith("start")]
    assert starts == ["dep", "big", "a"], "dep holds up the largest"


def test_the_pool_widens_with_the_gates_share(pool, tmp_path):
    share = tmp_path / "share"
    share.write_text("1\n")
    r, events = pool(1, {"a": ([], f"echo 2 > {share}; started b"), "b": ([], "")},
                     RZ_GATE_JOBS_FILE=str(share))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _peak_slots(events) == 2, events


def test_the_pool_narrows_with_the_gates_share(pool, tmp_path):
    share = tmp_path / "share"
    share.write_text("2\n")
    r, events = pool(2, {"a": ([], f"started b; echo 1 > {share}; sleep 1.3"),
                         "b": ([], "sleep 2"), "c": ([], ""), "d": ([], "")},
                     RZ_GATE_JOBS_FILE=str(share))
    assert r.returncode == 0, r.stdout + r.stderr
    after = events[events.index("end a"):]
    assert _peak_slots(["start b", *after[1:]]) == 1, events


def test_more_workspace_packages_join_the_build(pool):
    r, events = pool(2, {"a": ([], "started kernel")}, "--with", "kernel", COMPILER="ritz0")
    assert r.returncode == 0, r.stdout + r.stderr
    # kernel is built whole, not only its Harland bins.
    assert "log of kernel: build kernel --compiler ritz0\n" in r.stdout
    assert "log of a: build a --compiler ritz0 --target-os harland\n" in r.stdout


def test_each_compiler_is_brought_up_to_date_before_the_pool_starts(pool, ws):
    # `./rz` rebuilds a stale compiler, or rz itself, before it builds: two
    # at once would write the same files.
    write_pkg(ws, "pin", '[indium]\ncompiler = "ritz1"\n' + _harland_bin("pin"))
    r, events = pool(2, {"a": ([], "")}, COMPILER="ritz0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(events[:2]) == ["ready ritz0", "ready ritz1"], events
    assert sum(e.startswith("ready") for e in events) == 2, events


def test_the_share_is_the_gates_else_the_hosts(tmp_path, monkeypatch):
    import package_pool
    file = tmp_path / "share"
    monkeypatch.setenv("RZ_TEST_JOBS_NPROC", "6")
    monkeypatch.setenv("RZ_TEST_JOBS_MEMORY_MAX", "")
    monkeypatch.setenv("RZ_TEST_JOBS_MEMORY_HIGH", "")

    def check(env, text, want):
        file.write_text(text)
        assert package_pool.share({**env, "RZ_GATE_JOBS_FILE": str(file)}) == want

    assert_rows(check, [
        ("file", ({"RZ_GATE_JOBS": "4"}, "9\n", 9)),
        ("half-written", ({"RZ_GATE_JOBS": "4"}, "", 4)),
        ("not-a-count", ({"RZ_GATE_JOBS": "0"}, "x", 6)),
        ("host", ({}, "", 6)),
    ])


# --- host tools --------------------------------------------------------------


def _hosted_rz(w) -> None:
    """A fake rz that builds the hosted bin its --bin names."""
    _exe(w["root"] / "rz", f'echo "rz $*" >> {w["log"]}\n'
         'd="$PKGS_ROOT/$2/build/debug"; mkdir -p "$d"; prev=\n'
         'for a in "$@"; do [ "$prev" = --bin ] && : > "$d/$a"; prev=$a; done\n')


def test_host_builds_only_the_named_bin_with_the_image_compiler(ws):
    _hosted_rz(ws)
    r = run(ws, "host", "plain", "tool", COMPILER="ritz1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert ws["log"].read_text().splitlines() == [
        "rz build plain --compiler ritz1 --bin tool"]
    assert not ws["bin"].exists()


def test_host_honours_the_packages_compiler_pin(ws):
    _hosted_rz(ws)
    r = run(ws, "host", "ed", "ed", COMPILER="ritz0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert ws["log"].read_text().splitlines() == [
        "make ritz1", "rz build ed --compiler ritz1 --bin ed"]


def test_host_reports_a_build_that_made_no_tool(ws):
    def check(body, code, message):
        _exe(ws["root"] / "rz", body)
        r = run(ws, "host", "plain", "tool")
        assert r.returncode == code, r.stdout + r.stderr
        assert message in r.stdout + r.stderr

    assert_rows(check, [
        ("nothing-built", ("exit 0\n", 1, "FAIL: plain built no tool")),
        ("build-failed", ("exit 1\n", 1, "FAIL: build of plain failed")),
        ("no-toolchain", ("exit 3\n", 3, "SETUP ERROR: build of plain")),
    ])


def test_host_needs_a_package_and_a_bin(ws):
    assert run(ws, "host", "plain").returncode == 2
    r = run(ws, "host", "nowhere", "tool")
    assert r.returncode == 1 and "nowhere" in r.stderr, r.stdout + r.stderr
    assert not ws["log"].exists()


# --- consumers ---------------------------------------------------------------


def _code(path: Path) -> str:
    """Code only: a comment naming the planner is not a use of it."""
    return "\n".join(
        ln for ln in path.read_text().splitlines() if not ln.lstrip().startswith("#")
    )


def test_no_package_list_remains():
    assert not (INDIUM / "initramfs.pkgs").exists()
    assert not (INDIUM_TOOLS / "stage_initramfs.sh").exists()


def test_consumers_stage_through_the_planner(plan):
    def check(consumer: Path):
        code = _code(consumer)
        assert "indium_build.py" in code, f"{consumer} does not use the planner"
        assert "USER_PKGS" not in code, f"{consumer} keeps its own package list"
        own = consumer.relative_to(PROJECTS).parts[0]
        for pkg in (p.name for p in plan.packages):
            if pkg == own:
                continue
            assert not re.search(rf"\brz\S*\s+build\s+{re.escape(pkg)}\b", code), (
                f"{consumer} builds {pkg} by hand")

    assert_rows(check, [(p.name, (p,)) for p in CONSUMERS])


def test_boot_scripts_consume_the_os_image():
    """A boot consumes out/<compiler>/<profile>/ read-only: it sources
    os_out.sh and never builds or stages the initramfs itself."""

    def check(consumer: Path):
        code = _code(consumer)
        assert "os_out.sh" in code, f"{consumer} does not consume the OS image"
        assert "indium_build.py" not in code, f"{consumer} stages by hand"
        assert not re.search(r"\brz\S*\s+build\b", code), f"{consumer} builds by hand"

    assert_rows(check, [(p.name, (p,)) for p in BOOT_CONSUMERS])


@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_make_initramfs_stages_and_packs_the_planned_packages():
    out = subprocess.run(
        ["make", "-n", "-C", str(INDIUM), "-B", "build/initramfs.tar", "RITZ1_MAKE=true"],
        capture_output=True, text=True, check=True,
    ).stdout
    stages = re.findall(r"tools/indium_build\.py stage (\S+) (\S+)", out)
    assert stages == [("build/initramfs-bin", "build/initramfs-test")], out
    assert not re.search(r"\brz build\b", out), out
    pack = [ln for ln in out.splitlines()
            if "mkinitramfs.py" in ln or "--bin-dir" in ln or "--test-dir" in ln]
    assert any("--bin-dir build/initramfs-bin" in ln for ln in pack), out
    assert any("--test-dir build/initramfs-test" in ln for ln in pack), out
    assert not any("build/debug" in ln for ln in pack), out


# --- indium's Makefile: one compiler for the whole image ----------------------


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


def _stages(out: str) -> list[str]:
    return [ln for ln in out.splitlines() if "indium_build.py stage" in ln]


def _assert_one_compiler(out: str, compiler: str) -> None:
    assert out.count(f"indium: building with {compiler}") == 1, out
    builds = _builds(out)
    assert any("rz build harland" in b for b in builds), out
    assert builds and all(b.endswith(f"--compiler {compiler}") for b in builds), builds
    assert _stages(out) and all(f"COMPILER={compiler} " in ln for ln in _stages(out)), out


@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_shell_image_builds_with_ritz1_when_it_is_built(ritz1_bin):
    out = _make_n("shell-image", f"RITZ1_BIN={ritz1_bin}")
    _assert_one_compiler(out, "ritz1")
    assert out.count("MAKE-RITZ1") == 1, out
    assert out.index("MAKE-RITZ1") < out.index("rz build harland"), out


@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_shell_image_builds_with_ritz0_when_ritz1_is_not_built(tmp_path):
    out = _make_n("shell-image", f"RITZ1_BIN={tmp_path / 'absent'}")
    _assert_one_compiler(out, "ritz0")
    assert "MAKE-RITZ1" not in out, out


@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_compiler_override_wins(ritz1_bin, tmp_path):
    out = _make_n("shell-image", f"RITZ1_BIN={ritz1_bin}", "COMPILER=ritz0")
    _assert_one_compiler(out, "ritz0")
    assert "MAKE-RITZ1" not in out, out
    out = _make_n("shell-image", f"RITZ1_BIN={tmp_path / 'absent'}", "COMPILER=ritz1_bootstrap")
    _assert_one_compiler(out, "ritz1_bootstrap")
    assert "MAKE-RITZ1" in out, out


@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
@pytest.mark.parametrize("target", ["shell", "initramfs-bin"])
def test_the_other_image_targets_use_the_one_compiler(ritz1_bin, target):
    out = _make_n(target, f"RITZ1_BIN={ritz1_bin}")
    assert out.count("indium: building with ritz1") == 1, out
    builds = _builds(out)
    assert all(b.endswith("--compiler ritz1") for b in builds), builds
    assert _stages(out) and all("COMPILER=ritz1 " in ln for ln in _stages(out)), out


@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_the_split_desktop_gets_its_account_tools_from_the_planner(ritz1_bin, tmp_path):
    """After the stage, which builds the same package with the same compiler,
    and one after the other: two builds of one build/debug must not run at
    once."""
    out = _make_n("build/desktop-grants.stamp", "PRISM_SESSION=split", "-B",
                  f"RITZ1_BIN={ritz1_bin}", f"SSH_ADDUSER={tmp_path / 'adduser'}")
    host = "COMPILER=ritz1 python3 ./tools/indium_build.py host authd "
    steps = ["indium_build.py stage", f"{host}adduser\n", f"{host}grant\n",
             "--store build/desktop-authd harland", "--power --hypervisor harland"]
    assert [out.count(step) for step in steps[1:]] == [1, 1, 1, 1], out
    at = [out.index(step) for step in steps]
    assert at == sorted(at), out
