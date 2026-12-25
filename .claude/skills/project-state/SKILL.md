---
name: project-state
description: Produce the "state of the nation" breakdown of the Ritz stack (compiler → kernel → OS → desktop → productivity, plus the server/infra foundation) as widgets — a release table (Indium 1.0 "First Light", 1.1 "Afterglow" and later), a layer table, a critical-path diagram, a milestone roll-up chart and a pace chart. Use when Aaron asks "what's the project state", "where are we", "state of the nation", "progress report", "roadmap status", or wants the project-state widgets refreshed.
---

# project-state: the Ritz state of the nation

One report, five widgets, every number measured. Tracks 0 to 3 built the
platform and are nearly closed; the live work is the Indium releases, so the
report leads with them. Release versions and names come from
[`projects/indium/docs/RELEASES.md`](../../../projects/indium/docs/RELEASES.md):
every row of its table is a release to roll up, under the name it gives
(1.0 "First Light", 1.1 "Afterglow", and whatever is added after them). The
roadmap's own rule
(`projects/ritz/docs/ROADMAP.md`, "This document holds structure, not status")
applies here too: **status comes from commands and AGAST, never from memory or
from an earlier report.**

This skill is read-only. It may run from the `rz` main room: it does not edit
code, run gates or touch room branches.

## 1. Measure

```bash
.claude/skills/project-state/collect.sh > /tmp/project-state.json   # ~15 s
```

It fetches `origin/main` (use `--no-fetch` to skip) and outputs JSON with:

| Key | What | Feeds |
|---|---|---|
| `main` | SHA and subject being described | every widget title |
| `layers[]` | packages per layer, Ritz kLOC (live code only) | table |
| `unmapped_projects` | `projects/*` dirs not in the layer map | fix the map first |
| `ritz_parts_kloc`, `examples_kloc` | ritz1 / ritzlib split; the regression corpus (not counted as compiler) | table detail |
| `python_kloc.ritz0` | Python that M1.4 retires (`tooling` is rz/scripts) | compiler detail |
| `known_failures` | `known-failures/` (AGAST #1834): ritz0/ritz1 regression entries, matrix entries per compiler, build excuses with their AGAST IDs | compiler, productivity rows |
| `pace` | commits and `ritz-task-N:` merges per month (committer date), last 7 days, today, total | pace chart |
| `ci.jobs` | per job on `main`: latest conclusion and the last green SHA in the scanned runs | CI line, corrections |
| `kernel.boot_gate_ci_files` | `.github` files that run qemu/OVMF; `[]` = **no boot gate** | kernel row |
| `kernel.lld_link_on_host` | can rooms link the UEFI loader here | kernel row |
| `rooms_live` | active `adele-agent@ritz-task-*` units **on this host only** | "running" line |

`rooms_live` does not see bangerang or the skronks. For the fleet-wide count
of running work, use AGAST: `search_tasks(project_id=1, group_by="status")`
and read `executing`.

**`main` can lag the merge train.** Work is merged on `rz-train/<sha>` branches
and reaches `main` when a train's gate passes. Measure the gap and report it
in the main points whenever it is more than a day or 50 tickets:

```bash
for r in $(git for-each-ref --sort=-committerdate --count=1 \
    --format='%(refname:short)' 'refs/remotes/origin/rz-train/*'); do
  echo "$r $(git log -1 --format=%cI $r)" \
       "tickets=$(git log origin/main..$r --format=%s | grep -cE '^ritz-task-[0-9]+:')"
done
git log origin/main -1 --format=%cI
```

Everything else in the report describes `main`, not the train.

**The layer map lives in `collect.sh` (`LAYERS`), not here.** If
`unmapped_projects` is non-empty, add the package to a layer in `collect.sh`
before reporting.

## 2. Roll up the milestones (AGAST MCP)

**The quick way:** `get_rollups(task_ids=[…every ID in the table below…],
recursive=True)` returns `total` and `done` for each, counting the union of
subtasks and dependencies at every level. Two things to correct for:

- **Recursion follows dependencies, so a milestone that depends on an earlier
  milestone counts that one's tickets too.** M1.4 #1831 depends on M1.1 and
  M1.2; M2.4 #1842 depends on M2.3. Check `get_task_dependencies(ID)` for
  milestone IDs in `depends_on` and subtract their roll-ups. The same applies
  inside a release: milestones A #6462 and R #6461 depend on the whole of 1.0,
  and Goliath G4 #5623 and G5 #5624 depend on the earlier Goliath phases. Roll
  those up with `recursive=False`.
- **Sub-epic counts inside one release are therefore not additive.** Quote the
  release's own roll-up for the total, and the sub-epics for the breakdown.

The rest of this section is the manual method the roll-up tool replaces. Use
it to check a number that looks wrong.

AGAST links work to a roadmap item in one of two ways, and the IDs below use both:

- **Milestones (M1.x, M2.x) link by dependency.** Call `get_task_dependencies(task_id=ID)`:
  - total = `len(depends_on)`;
  - done = entries with `is_blocking: false`.

  For example, #1828 had 7 done of 21 on 2026-11-03.
- **Epics (#46, #47, #48, #1833, #6460, #6466, #5056) link by subtask.** Call
  `search_tasks(parent_task_id=ID, limit=200)`:
  - total = the number of results;
  - done = results with `status == "completed"`.

  For example, #47 had 12 done of 27. Its `depends_on` holds only the previous phase.

**Since the 2026-11-17 restructure, membership is by subtask.** Every open ritz
ticket was re-parented under its milestone; the old dependency links were kept
and still hold the history (for example, M1.1's 21 done items are dependencies,
and its 30 open items are subtasks). So for each ID, count the **union** of both
sets by task ID: done = members with `status == "completed"`. Don't pick
whichever call finds more, because that drops one of the two halves. New work is
only ever added as subtasks.

Sub-epics count toward their milestone. Count their children too, at every
level: #1812 (and its #1816 and #1823) under M1.3 #1830, the buckets #3786
(LARB R54–R67) under M1.2 and #3787 (ritz0 maintenance) under M1.4, #1844 under
M2.1, #198, #1343 and #1347 under #47, and every sub-epic of Indium 1.0, 1.1 and
Fast iteration v2 (milestone A #6462 is one of 1.0's).

Page `search_tasks` (`page=1, 2, …`, `limit=200`) while `has_more` is true;
without `page`, the list is cut off at `limit`. Run every call in one parallel
batch. Large results get saved to a file; count them with `jq` and don't read the
whole file.

### Tree health (two lines in the report, below the pace chart)

- **Orphans:** `search_tasks(project_id=1, parent_task_id=0, completed=False,
  count_only=True)` minus the open root epics: every result with
  `kind == "epic"` or `subtask_count > 0` (on 2026-12-25: #46, #48, #1833,
  #5056, #5181 Deckard, #5182 and #5183 parked, #6460, #6466, #6838 wx). Say
  how many of the orphans are `executing`: a card in a room is misfiled, not
  lost. Also count
  `search_tasks(parent_task_id=3788, completed=False, count_only=True)` (Triage).
  The target is 0 orphans and a Triage bucket emptied each cycle.
- **Filed vs merged, last 3 days:** tickets created in project 1 per UTC day
  against `ritz-task` merges per day (`collect.sh` pace data). The target is
  filed ≤ merged over a rolling 3 days. Report triage closures (duplicates,
  already fixed) separately; they aren't merges.

| Row label | AGAST | Track / epic |
|---|---|---|
| T0 Fast iter | #1801 | Track 0 |
| M1.1 Parity | #1828 | Track 1 (#46) |
| M1.2 One lang | #1829 | Track 1 |
| M1.3 Structure | #1830 (its body is epic #1812) | Track 1 |
| M1.4 ritz1 default | #1831 | Track 1 |
| M2.1 Boot gate | #1839 | Track 2 (#48) |
| M2.2 ritz1 kernel | #1840 | Track 2 |
| M2.3 EC2 | #1841 | Track 2 |
| M2.4 Laptop | #1842 | Track 2 |
| M2.5 Caps | #1843 | Track 2 |
| T3 ritzlib | #47 | Track 3 |
| Tooling | #1833 | Tooling |
| 1.0 First Light | #6460 | Indium 1.0: a daily-driver OS on QEMU and EC2 |
| 1.1 Afterglow | #6466 | Indium 1.1: real GPU, browser, storage as a service |
| Fast iter v2 | #5056 | Track 0's successor (boot suite, fleet) |
| Deckard | #5181 | git in Ritz (gates "develop on Indium") |
| wx | #6838 | Windows on Harland |

Add a row for each later release as `RELEASES.md` gains one. A release with
no epic yet has nothing to roll up: name it in the prose, not the chart.

**Inside each release** (feeds 4e): `get_task(<release epic>)` lists its
direct children. Roll up every child that is an epic or a milestone; count
the loose cards together as one "other cards" row. Don't hard-code the list:
both releases gained milestones in their first ten days (O #7105 and DL #6761
in 1.0, ST #7143 in 1.1).

The PHASE 7–10 cards (#49–#52) were retired on 2026-11-30 (ROADMAP.md,
"Parked"). Don't roll them up, draw them or quote their counts: their children
say nothing about progress.

Track totals (Track 1 "11/16" etc.) are the same roll-up on the epic IDs (#46, #48).
If the ROADMAP's track table changes, update this table from it. That table is
the authority. The last three rows are not in it yet; they are here because
that is where the work is.

**Decisions waiting on Aaron.** These are the hexagons in the diagram.
None are open as of 2026-11-10: #1854 (Drop) was decided as option (a), and
its parts are #2156–#2159. #1849 (AWS) and #1853 (laptop) were decided on
2026-11-08 (record: #2455).

Add new ones as they appear (ticket text asks Aaron to choose, approve or provide).
To re-check one, **don't** use `search_tasks(query="#ID")`: it searches text, so
it returns tickets that *mention* the ID, not the ticket itself. A ticket also
stays open after Aaron decides it, because the implementation hangs off it.
Instead, read the ticket's own description (via a child's `parent_task_id` or
`get_task_dependencies`) for a `DECISION` / `AARON <date>` header, and search
for a decision-record ticket (`search_tasks(query="DECISIONS (Aaron")`). The
11-09 report showed three hexagons that had already been decided because of this.

## 3. Decide each layer's State

Pick the **first** rule that matches, top to bottom:

| State | Accent | Rule |
|---|---|---|
| Mostly broken | danger | a core package is in `known_failures.build_excused` |
| Self-hosts | success | the layer's main artifact builds itself and a CI job checks it (compiler: `ci.jobs.selfhosted-build` green) |
| Boots in CI | success | it needs to boot, `kernel.boot_gate_ci_files` is non-empty and every `boots (N)` job is green on `main.sha` |
| Boots in CI, gate red | warning | as above, but a `boots (N)` or `ritz0-os` job is red on `main.sha`: name the jobs and their `last_green` in `detail` |
| Builds in CI | success | a layer that does not boot by itself, with `ci.jobs.build-all` green on `main.sha` (ritz1 has been the default compiler since M1.4 closed) |
| Works on ritz0 | success | builds and tests pass under ritz0 only; the ritz1 build is unmeasured or partial |
| Builds, never booted in CI | warning | builds, but needs to boot and `kernel.boot_gate_ci_files` is `[]` |
| Builds, boot unverified | warning | userland that builds but has no boot or run test in CI |

A red `test-all` on `main.sha` is a CI line and a main point, not a layer
state, unless you have read the log and can name the failing package.

If the evidence for a state is older than this run (e.g. "ritz1 builds 3/7
infra packages, measured Sep 12"), say so in `detail` with the date.

## 4. Emit the widgets

Send 4e first, then 4a to 4d in order, in one message, after a one-line correction section
if anything earlier was wrong. Load `/widget` if the schema is unfamiliar. Fill
`<…>` from steps 1–3. Titles always carry `main <sha7>` and the measured date.

### 4a. Layer table

```json
{
  "widget_type": "table", "schema_version": 1,
  "title": "Ritz stack: the state of each layer (main <sha7>, <YYYY-MM-DD HH:MM> UTC)",
  "fallback_text": "<one sentence per layer: name, state, milestone count>",
  "data": {
    "columns": [
      { "key": "layer", "label": "Layer" },
      { "key": "pkgs", "label": "Packages" },
      { "key": "kloc", "label": "Ritz kLOC", "align": "right", "format": "number", "sortable": true },
      { "key": "milestone", "label": "Roadmap (done/total)" },
      { "key": "state", "label": "State", "conditional": { "rules": [
        { "op": "eq", "value": "Self-hosts", "accent": "success" },
        { "op": "eq", "value": "Works on ritz0", "accent": "success" },
        { "op": "eq", "value": "Boots in CI", "accent": "success" },
        { "op": "eq", "value": "Builds in CI", "accent": "success" },
        { "op": "eq", "value": "Boots in CI, gate red", "accent": "warning" },
        { "op": "eq", "value": "Builds, never booted in CI", "accent": "warning" },
        { "op": "eq", "value": "Builds, boot unverified", "accent": "warning" },
        { "op": "eq", "value": "Mostly broken", "accent": "danger" }
      ] } }
    ],
    "rows": [
      { "layer": "<layers[i].layer>", "pkgs": "<packages, comma-separated>", "kloc": <ritz_kloc>,
        "milestone": "<Track/epic #id: done/total>", "state": "<step 3>",
        "detail": "**Done:** …\n\n**Open:** …\n\n**Today:** <merges touching this layer>" }
    ]
  }
}
```

Leave out the "Not a layer" row. In the compiler row's `detail`, give the ritz1
known-failure count against the previous report, the matrix excuses, and the
ritz0 Python kLOC.

### 4b. Critical path (mermaid)

Nodes are the milestones with `done/total`, and edges follow the ROADMAP's
dependency notes. Decisions waiting on Aaron are hexagons `{{…}}` with class `you`.

```
graph LR
  T0["T0 Fast iteration d/t"]:::<cls> --> M11["M1.1 ritz1 parity d/t"]:::<cls>
  T0 --> M21
  U1{{"#1854 Drop decision"}}:::you --> M12["M1.2 One language d/t"]:::<cls>
  M11 --> M14["M1.4 ritz1 by default d/t"]:::<cls>
  M12 --> M14
  M12 --> M22["M2.2 ritz1 builds kernel d/t"]:::<cls>
  M13["M1.3 Structural d/t"]:::<cls> --> M22
  K1844["#1844 land harland-main"]:::<cls> --> M21["M2.1 QEMU boot gate d/t"]:::<cls>
  M21 --> M22
  M21 --> M23["M2.3 EC2 d/t"]:::<cls>
  U2{{"#1849 AWS creds"}}:::you --> M23
  M23 --> M24["M2.4 Laptop d/t"]:::<cls>
  U3{{"#1853 laptop model"}}:::you --> M24
  M22 --> IV1["1.0 First Light d/t"]:::<cls>
  IV1 --> IV11["1.1 Afterglow d/t"]:::<cls>
  FI2["#5056 Fast iteration v2 d/t"]:::<cls> --> IV1
  T3["T3 ritzlib d/t"]:::<cls> --> IV1
  classDef near fill:#1f7a3f,color:#fff
  classDef wip fill:#1d4e89,color:#fff
  classDef ready fill:#2f6f8f,color:#fff
  classDef todo fill:#555,color:#fff
  classDef stuck fill:#8a5a00,color:#fff
  classDef you fill:#8b1e1e,color:#fff
```

**Once a whole track is `near`, collapse it to one node** ("Track 1: self-hosted
language d/t") and spend the space on the releases instead. Draw each
release's open sub-epics and milestones as nodes feeding the release node, in
a `subgraph` per release, with the edges AGAST gives (`get_task_dependencies`
on milestones A and R, and on any sub-epic that waits on another). Leave out
sub-epics that are 100% done; give their count in the fallback text.

Node classes:
- `near`: at least 90% done;
- `wip`: some done, not near;
- `ready`: 0 done, startable now;
- `todo`: 0 done, waiting on an upstream milestone;
- `stuck`: waiting on a `you` hexagon.

Widget: `{"widget_type":"diagram","schema_version":1,"title":"Critical path: what blocks what (hexagons need you)","fallback_text":"<edges in prose>","data":{"format":"mermaid","source":"<above>"}}`.

### 4c. Milestone roll-up (bar)

```json
{ "widget_type": "chart", "schema_version": 1,
  "title": "Roadmap milestones: AGAST children done vs open", "style": { "accent": "info" },
  "fallback_text": "Done/open: <label d/o, …>",
  "data": { "chart_type": "bar",
    "x_axis": { "label": "Milestone", "key": "m" }, "y_axis": { "label": "Tickets" },
    "series": [ { "name": "Done", "key": "done" }, { "name": "Open", "key": "open" } ],
    "records": [ { "m": "<row label from step 2>", "done": <d>, "open": <o> } ] } }
```

Use every step-2 row, T0 to wx.

### 4d. Pace (bar)

The same shape as 4c, with `"accent": "success"` and the title "Pace: commits and
ticket branches merged to main". There's one record per month from `pace.by_month`,
with `{"month": "Mon", "commits": c, "tasks": t}`. Collapse runs of empty months
into a single label (e.g. "Jun–Aug" = 0/0); `by_month` omits them. Give the
current partial month as "Nov 1–3". Put `tickets_total`, `tickets_last_7d` and
`tickets_today` in the fallback text.

### 4e. Releases (table)

One row per sub-epic or milestone of each release in `RELEASES.md`, grouped
by release, open work first. This widget goes **first** in the message: it is
what Aaron is steering.

```json
{ "widget_type": "table", "schema_version": 1,
  "title": "Indium releases: what is left in each (AGAST, <YYYY-MM-DD HH:MM> UTC)",
  "fallback_text": "<per release: name, done/total, then each open part with its count>",
  "data": {
    "columns": [
      { "key": "release", "label": "Release" },
      { "key": "part", "label": "Part" },
      { "key": "done", "label": "Done", "align": "right", "format": "number" },
      { "key": "open", "label": "Open", "align": "right", "format": "number", "sortable": true },
      { "key": "state", "label": "State", "conditional": { "rules": [
        { "op": "eq", "value": "Done", "accent": "success" },
        { "op": "eq", "value": "Closing", "accent": "success" },
        { "op": "eq", "value": "In progress", "accent": "info" },
        { "op": "eq", "value": "Not started", "accent": "warning" },
        { "op": "eq", "value": "Needs you", "accent": "danger" }
      ] } }
    ],
    "rows": [ { "release": "1.0 First Light", "part": "<title, #id>", "done": 0, "open": 0, "state": "…" } ] } }
```

State: `Done` at 100%; `Closing` at 90% or more; `Needs you` when the part's
roll-up has `needs_decision > 0` and nothing else in it can start;
`Not started` at 0 done; otherwise `In progress`. The first row of each
release is the release itself ("whole release"), from its own recursive
roll-up.

## 5. Prose after the widgets (short)

1. **Main points:** 3–4 bullets. Which layer moves fastest, what is blocked and on
   whom.
2. **Since last report:** merges and regressions, with ticket IDs.
3. **CI:** for each job, whether it is green or red on `main.sha`. For a red job,
   give `last_green` (or "not green in the last N runs").
4. **Needs you:** the open hexagon decisions, one line each.

Then one footnote line: **Parked** (ROADMAP.md): virtualization, ritzunit
parallel runs and JUnit XML, squeeze lazy matching, valet HTTP/2 and WebSocket,
cryptosec AES-NI. Name a parked item only if a track now depends on it. Don't
call a package or layer parked: the packages stay in the gates, and the desktop
and apps carry live work under Indium 1.0 and 1.1.

## Rules

- **Every number has a source:** a `collect.sh` key or an AGAST call made this
  run. If you can't measure something now, write "last measured <date>" or leave
  it out. Never carry a figure over from an earlier report.
- **Corrections go first.** If this run contradicts something said earlier
  (a CI job you called green, a count), the report opens with the correction.
- **Compare like with like.** kLOC leaves out `projects/ritz/examples` (the corpus)
  and `docs/archive`, and Python counts only `projects/ritz/ritz0`. If you change
  the counting, say so in the report; the numbers won't be comparable with earlier ones.
- **Name tickets and packages, not just numbers.** "M1.2 1/17, waiting on #1854" is
  useful; "M1.2 6%" is not.
- **No status in files.** Don't write the results into ROADMAP.md or any doc. The
  report is the message; the method is this skill.
