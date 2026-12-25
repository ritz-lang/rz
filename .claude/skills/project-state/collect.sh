#!/usr/bin/env bash
# collect.sh — measure the Ritz stack's state of the nation, emit one JSON doc.
#
# Read-only: the only write is `git fetch` (skip it with --no-fetch). Every
# number the project-state skill shows must come from this output or from the
# AGAST roll-up described in SKILL.md, never from memory.
#
# Usage:  .claude/skills/project-state/collect.sh [--no-fetch] [--runs N] > state.json
#   --runs N   how many main-branch CI runs to scan for "last green" per job (default 15)
#
# Needs: git, python3 (3.11+, tomllib), gh (optional: CI section is empty without it),
#        systemctl --user (optional: rooms section is empty without it).
set -euo pipefail

FETCH=1
RUNS=15
while [ $# -gt 0 ]; do
    case "$1" in
        --no-fetch) FETCH=0 ;;
        --runs) RUNS="$2"; shift ;;
        -h|--help) sed -n 2,13p "$0"; exit 0 ;;
        *) echo "unknown arg: $1" >&2; exit 2 ;;
    esac
    shift
done

ROOT="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
cd "$ROOT"
[ "$FETCH" = 1 ] && git fetch -q origin main

RUNS="$RUNS" python3 -I - <<'PY'
import collections, datetime as dt, json, os, re, subprocess, sys, tomllib

REF = "origin/main"
RUNS = int(os.environ["RUNS"])


def sh(*cmd, check=True):
    """Run a command, return stdout ('' if the tool is missing and check=False)."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, check=check)
        return r.stdout
    except (FileNotFoundError, subprocess.CalledProcessError):
        if check:
            raise
        return ""


# ---------------------------------------------------------------------------
# Layer map: the ONE place packages are assigned to layers. SKILL.md refers
# here. Any project under projects/ that is not listed lands in "unmapped",
# so a new package shows up instead of silently vanishing from the report.
# ---------------------------------------------------------------------------
LAYERS = {
    "1 · Compiler": ["ritz", "ritzlib", "ritzunit", "ritz-lsp", "rz"],
    # AGAST project 71: the assembler, IR compiler and linker
    # that replace clang/lld for ELF builds. Its own row, so the compiler
    # row's kLOC stays comparable with reports before 2026-11-26.
    # rdb: GDB-class debugger for Harland guests, the other half of a
    # native toolchain (its stub lives in harland/rdb_abi).
    # ritz-c: ritzc, the C compiler written in Ritz.
    "1b · Native toolchain": ["razm", "rllvm", "rld", "rdb", "ritz-c"],
    "2 · Kernel": ["harland"],
    # rperf: the iperf-style network benchmark that ships in the image.
    # authd: the account service (USERS.md). lx: the Linux personality,
    # the lx launcher and the lxk guest kernel (POSIX_PERSONALITY.md).
    # wx: its Windows counterpart, the ntk guest kernel
    # (WINDOWS_PERSONALITY.md). rosetta: wx's Wine fork.
    # hexdump, zloc: command-line tools that ship in the image.
    "3 · OS / userland": ["indium", "rzsh", "ls", "coreutils", "dash", "rperf",
                          "authd", "lx", "wx", "rosetta", "oci", "hexdump",
                          "zloc"],
    # imaging: the PNG/JPEG codecs that feed Indium's splash and Prism's
    # compositor, so one RGBA image format across the desktop.
    # doom: the DOOM port, a fullscreen Prism client and the desktop's
    # first real graphical workload. jamz: the music player (Media epic).
    # audio, media: decoders and demuxers under jamz. richtext: the document
    # model under rich-text editing. imgview: the image viewer's engine.
    # panic-panda: the Vulkan demo in a Prism window. vidz: the video
    # player. vulkan-samples: the Khronos Vulkan samples on the guest GPU.
    # venus: the Vulkan driver that forwards to the host GPU.
    "4 · Desktop": ["prism", "angelo", "iris", "imaging", "doom", "jamz",
                    "audio", "media", "richtext", "imgview", "panic-panda",
                    "vidz", "vulkan-samples", "venus"],
    # buddhafinger: AGAST project 72, the editor.
    # deckard: our git. rythoz (Python) and z8 (JavaScript): language runtimes.
    # calc: the Tempest calculator's engine. steven: the Claude client.
    # adele: the agent that runs Steven in a room.
    "5 · Productivity": ["tempest", "lexis", "sage", "nexus", "buddhafinger",
                         "deckard", "rythoz", "z8", "calc", "steven", "adele"],
    # builder: AGAST project 73, the CI builder image (no .ritz).
    "Foundation · Server & infra": ["valet", "zeus", "spire", "http", "cryptosec",
                                    "squeeze", "mausoleum", "tome", "goliath",
                                    "builder", "dns", "ssh", "grab", "fakelan"],
    "Not a layer (reviews/docs)": ["larb"],
}
# Paths that are tracked but are not live code (rz.toml [workspace.exclude]).
DEAD_PREFIXES = ("projects/ritz/docs/archive/",)
# The regression corpus: real Ritz, but test inputs, not the compiler. Counted
# separately (examples_kloc) so the compiler layer's kLOC is the compiler.
CORPUS_PREFIX = "projects/ritz/examples/"
# Sub-trees of projects/ritz worth naming in the compiler row.
RITZ_PARTS = {"ritz1": "projects/ritz/ritz1/", "ritzlib": "projects/ritz/ritzlib/"}

head = sh("git", "rev-parse", REF).strip()
head_subject = sh("git", "log", "-1", "--format=%s", REF).strip()
now = dt.datetime.now(dt.timezone.utc)

# --- lines of code per project (tracked files at origin/main) ---------------
files = sh("git", "ls-tree", "-r", "--name-only", REF).splitlines()
ritz_lines = collections.Counter()   # project -> live .ritz lines
part_lines = collections.Counter()   # RITZ_PARTS key -> .ritz lines
py_lines = collections.Counter()     # "ritz0" (the compiler M1.4 retires) / "tooling"
examples_lines = 0


# Count lines in REF's blobs, not the local checkout: a worktree behind main
# would otherwise report stale (or zero) counts for packages that landed.
def _ref_line_counts():
    wanted = [f for f in files if f.startswith("projects/")
              and f.endswith((".ritz", ".py"))]
    proc = subprocess.run(["git", "cat-file", "--batch"],
                          input="".join(f"{REF}:{f}\n" for f in wanted).encode(),
                          capture_output=True, check=True)
    out, pos, counts = proc.stdout, 0, {}
    for f in wanted:
        nl = out.index(b"\n", pos)
        header = out[pos:nl].split()
        if header[-1] == b"missing":
            pos = nl + 1
            continue
        size = int(header[2])
        counts[f] = out[nl + 1:nl + 1 + size].count(b"\n")
        pos = nl + 1 + size + 1
    return counts


_LINES = _ref_line_counts()


def nlines(path):
    return _LINES.get(path, 0)


for f in files:
    if not f.startswith("projects/") or f.startswith(DEAD_PREFIXES):
        continue
    proj = f.split("/")[1]
    if f.endswith(".ritz"):
        if f.startswith(CORPUS_PREFIX):
            examples_lines += nlines(f)
            continue
        n = nlines(f)
        ritz_lines[proj] += n
        for part, prefix in RITZ_PARTS.items():
            if f.startswith(prefix):
                part_lines[part] += n
    elif f.endswith(".py") and proj == "ritz":
        py_lines["ritz0" if f.startswith("projects/ritz/ritz0/") else "tooling"] += nlines(f)

# Only packages that exist at REF. A local scratch directory (untracked or
# gitignored) is not a layer, and reporting it as "unmapped" hides the real
# signal: a package that landed in projects/ without a layer assignment.
tracked_projects = {f.split("/")[1] for f in files if f.startswith("projects/")}
# Enumerate from REF's tree, not the local checkout: a planning worktree that
# is behind main would otherwise drop packages that already landed there.
projects = sorted(d for d in tracked_projects
                  if f"projects/{d}" not in files and not d.startswith("."))
mapped = {p for ps in LAYERS.values() for p in ps}
layers = []
for name, pkgs in LAYERS.items():
    layers.append({
        "layer": name,
        "packages": pkgs,
        "ritz_kloc": round(sum(ritz_lines[p] for p in pkgs) / 1000, 1),
        "per_package_kloc": {p: round(ritz_lines[p] / 1000, 1) for p in pkgs},
    })
unmapped = [p for p in projects if p not in mapped]


# --- known failures (the allowlists ARE the roadmap, ROADMAP.md §46) --------
# One schema: known-failures/<agast>.toml, parsed by
# projects/ritz/tools/known_failures.py.
kf0 = kf1 = None
matrix, build_excuses = {}, {}
try:
    sys.path.insert(0, "projects/ritz/tools")
    import known_failures as kfm  # noqa: E402  (repo code, data only)
    kf_all = kfm.load()
    kf0 = [e.unit for e in kf_all if (e.gate, e.compiler) == ("regression", "ritz0")]
    kf1 = [e.unit for e in kf_all if (e.gate, e.compiler) == ("regression", "ritz1_bootstrap")]
    matrix = dict(collections.Counter(e.compiler for e in kf_all if e.gate == "matrix"))
    build_excuses = {e.unit: f"#{e.agast}" for e in kf_all if e.gate == "build"}
except Exception as e:  # report, don't guess
    matrix = {"error": f"{type(e).__name__}: {e}"}

# --- pace: commits and ticket branches merged, per month --------------------
pace = collections.OrderedDict()
ticket_re = re.compile(r"^ritz-task-\d+:")
log = sh("git", "log", REF, "--since=2026-01-01", "--format=%cI%x09%s").splitlines()
last7 = today = 0
for line in log:
    when, _, subj = line.partition("\t")
    t = dt.datetime.fromisoformat(when)
    key = t.strftime("%Y-%m")
    row = pace.setdefault(key, {"commits": 0, "tickets": 0})
    row["commits"] += 1
    if ticket_re.match(subj):
        row["tickets"] += 1
        if now - t <= dt.timedelta(days=7):
            last7 += 1
        if t.astimezone(dt.timezone.utc).date() == now.date():
            today += 1
pace = dict(sorted(pace.items()))
tickets_total = sum(1 for l in sh("git", "log", REF, "--format=%s").splitlines() if ticket_re.match(l))

# --- CI: latest conclusion and last green per job on main ------------------
ci = {"available": False}
runs_raw = sh("gh", "run", "list", "-b", "main", "-L", str(RUNS),
              "--json", "databaseId,headSha,conclusion,status,createdAt,workflowName", check=False)
if runs_raw.strip():
    runs = json.loads(runs_raw)
    jobs = {}   # job name -> {"latest":..., "last_green": {...}}
    for r in runs:  # newest first
        jr = sh("gh", "run", "view", str(r["databaseId"]), "--json", "jobs", check=False)
        if not jr.strip():
            continue
        for j in json.loads(jr)["jobs"]:
            e = jobs.setdefault(j["name"], {"latest": None, "latest_sha": None, "last_green": None})
            if e["latest"] is None:
                e["latest"] = j["conclusion"] or j["status"]
                e["latest_sha"] = r["headSha"][:7]
            if e["last_green"] is None and j["conclusion"] == "success":
                e["last_green"] = {"sha": r["headSha"][:7], "at": r["createdAt"]}
    ci = {
        "available": True,
        "runs_scanned": len(runs),
        "latest_run": {k: runs[0][k] for k in ("headSha", "status", "conclusion", "createdAt")} if runs else None,
        "head_has_run": any(r["headSha"] == head for r in runs),
        "jobs": jobs,
    }

# --- kernel boot gate: does any CI job boot an image? ----------------------
boot_gate_files = sh("git", "grep", "-liE", "qemu-system|ovmf", REF, "--", ".github", check=False)
boot_gate = [l.split(":", 1)[1] for l in boot_gate_files.splitlines()]

# --- live rooms -------------------------------------------------------------
units = sh("systemctl", "--user", "list-units", "--type=service", "--state=active",
           "--no-legend", "--plain", "adele-agent@ritz-task-*", check=False)
rooms = sorted(re.findall(r"adele-agent@(ritz-task-\d+)\.service", units))

state = {
    "measured_at": now.strftime("%Y-%m-%d %H:%M UTC"),
    "main": {"sha": head[:7], "subject": head_subject},
    "layers": layers,
    "unmapped_projects": unmapped,
    "ritz_parts_kloc": {k: round(v / 1000, 1) for k, v in part_lines.items()},
    "examples_kloc": round(examples_lines / 1000, 1),
    "python_kloc": {k: round(v / 1000, 1) for k, v in py_lines.items()},
    "known_failures": {
        "ritz0_regression": len(kf0) if kf0 is not None else None,
        "ritz1_regression": len(kf1) if kf1 is not None else None,
        "ritz1_regression_entries": kf1,
        "matrix_expected_by_compiler": matrix,
        "build_excused": build_excuses,
    },
    "pace": {"by_month": pace, "tickets_last_7d": last7, "tickets_today": today,
             "tickets_total": tickets_total},
    "ci": ci,
    "kernel": {"boot_gate_ci_files": boot_gate,
               "lld_link_on_host": bool(sh("sh", "-c", "command -v lld-link", check=False).strip())},
    "rooms_live": rooms,
}
json.dump(state, sys.stdout, indent=2)
print()
PY
