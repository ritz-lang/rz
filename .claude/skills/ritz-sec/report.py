#!/usr/bin/env python3
"""The report of a /ritz-sec run: a ledger in, a tree of documents out.

    report.py LEDGER.json [--out DIR] [--root SLUG] [-C REPO]

The ledger is what the cycle found (ledger.schema.json): primitives, chains
and lessons. This script checks it, computes every count and the verdict from
it, and writes one Markdown document per level, highest first:

    <root>                              the standing index of runs
    <root>/<date>-<commit>              the overview of this run
    <root>/<date>-<commit>/<package>    one page per package
    <root>/<date>-<commit>/<package>/<chain>   one page per chain
    <root>/<date>-<commit>/lessons      what the run teaches the rule book

Each file starts with the slug, the parent's slug, the title and the tags,
and `index.json` lists them parents first, which is the order to post them
in. The script posts nothing: whoever holds a Nexus tool does.

What the reviewer wrote is checked, not trusted: a chain that is `proven`,
`refuted` or `sealed` must name a proof that exists in the tree (the test
file and the `[[test]]` in it, or a fuzz corpus file), every step must be a
primitive of the ledger, and the verdict is computed here.

Exit 0 when the ledger is sound, 2 when it is not (nothing is written).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = Path(__file__).resolve().with_name("ledger.schema.json")

SEVERITIES = ["critical", "high", "medium", "low"]
STATES = ["proven", "theory", "sealed", "refuted"]         # open work first
OPEN_STATES = ("proven", "theory")
STATE_MEANS = {
    "proven": "the test is red: the hole is open",
    "theory": "not run: nobody knows",
    "sealed": "was red, is fixed, the test holds it",
    "refuted": "the test was green before any fix",
}


class BadLedger(Exception):
    """The ledger does not say what the schema or the tree requires."""


# --------------------------------------------------------------------------
# Checking
# --------------------------------------------------------------------------

def _check_shape(value, schema: dict, where: str, problems: list) -> None:
    """The subset of JSON Schema that ledger.schema.json uses."""
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict):
            problems.append(f"{where}: expected an object")
            return
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                problems.append(f"{where}: missing `{key}`")
        for key, item in value.items():
            if key in props:
                _check_shape(item, props[key], f"{where}.{key}", problems)
            elif schema.get("additionalProperties") is False:
                problems.append(f"{where}: unknown key `{key}`")
    elif kind == "array":
        if not isinstance(value, list):
            problems.append(f"{where}: expected a list")
            return
        if len(value) < schema.get("minItems", 0):
            problems.append(f"{where}: needs at least {schema['minItems']} item(s)")
        for i, item in enumerate(value):
            _check_shape(item, schema.get("items", {}), f"{where}[{i}]", problems)
    elif kind == "string":
        if not isinstance(value, str):
            problems.append(f"{where}: expected text")
        elif "enum" in schema and value not in schema["enum"]:
            problems.append(f"{where}: `{value}` is not one of {', '.join(schema['enum'])}")
    elif kind == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            problems.append(f"{where}: expected a whole number")


def proof_problem(repo: Path, proof: str) -> str:
    """Why `proof` names nothing in the tree, or "" when it does."""
    path, _, fn = proof.partition("::")
    file = (repo / path).resolve()
    if repo.resolve() not in file.parents:
        return f"`{path}` is outside the workspace"
    if not file.is_file():
        return f"`{path}` does not exist"
    if not fn:
        return "" if "fuzz" in file.parts else "a test proof is `<file>::<test fn>`"
    text = file.read_text(errors="replace")
    if not re.search(rf"\[\[(?:test|fuzz)\]\]\s*\n\s*(?:pub\s+)?fn\s+{re.escape(fn)}\s*\(", text):
        return f"`{path}` has no [[test]] or [[fuzz]] named `{fn}`"
    return ""


def check(ledger, repo: Path) -> None:
    """Raise BadLedger naming every problem, or return."""
    problems: list = []
    _check_shape(ledger, json.loads(SCHEMA.read_text()), "ledger", problems)
    if problems:
        raise BadLedger("\n".join(problems))
    primitives = {}
    for p in ledger["primitives"]:
        if p["id"] in primitives:
            problems.append(f"{p['id']}: two primitives share this id")
        primitives[p["id"]] = p
        if not re.fullmatch(r"F[1-8]", p["item"]):
            problems.append(f"{p['id']}: `{p['item']}` is not a REVIEW.md Part F item")
    seen = set()
    for c in ledger["chains"]:
        cid = c["id"]
        if cid in seen:
            problems.append(f"{cid}: two chains share this id")
        seen.add(cid)
        for step in c["steps"]:
            if step not in primitives:
                problems.append(f"{cid}: step `{step}` is not a primitive of this ledger")
        state = c["state"]
        if state != "theory":
            if not c.get("proof"):
                problems.append(f"{cid}: `{state}` needs a proof; reading is not proving")
            else:
                why = proof_problem(repo, c["proof"])
                if why:
                    problems.append(f"{cid}: proof: {why}")
            if not c.get("evidence"):
                problems.append(f"{cid}: `{state}` needs evidence: what the run printed, or the check that stops it")
        if state == "sealed" and not c.get("fix"):
            problems.append(f"{cid}: `sealed` needs the fix")
    for lesson in ledger["lessons"]:
        for ref in lesson["from"]:
            if ref not in primitives and ref not in seen:
                problems.append(f"lesson `{lesson['title']}`: `{ref}` is neither a chain nor a primitive")
    if problems:
        raise BadLedger("\n".join(problems))


# --------------------------------------------------------------------------
# Counting
# --------------------------------------------------------------------------

def _rank(chain: dict) -> tuple:
    return (STATES.index(chain["state"]), SEVERITIES.index(chain["severity"]), chain["id"])


def _by_severity(chain: dict) -> tuple:
    return (SEVERITIES.index(chain["severity"]), STATES.index(chain["state"]), chain["id"])


def name_of(package: str) -> str:
    return package.rstrip("/").split("/")[-1]


def tally(chains: list) -> dict:
    return {state: sum(1 for c in chains if c["state"] == state) for state in STATES}


def verdict(chains: list) -> str:
    t = tally(chains)
    if t["proven"]:
        return f"OPEN: {t['proven']} proven and not sealed"
    if t["theory"]:
        return f"UNPROVEN: {t['theory']} theor{'y' if t['theory'] == 1 else 'ies'} not run"
    return "SEALED" if t["sealed"] else "CLEAN"


def summary_line(ledger: dict) -> str:
    chains = ledger["chains"]
    t = tally(chains)
    return (f"{len(ledger['primitives'])} primitives, {len(chains)} chains: {t['sealed']} sealed, "
            f"{t['refuted']} refuted, {t['proven'] + t['theory']} open.")


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def _cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def _table(header: list, rows: list) -> list:
    if not rows:
        return []
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return out + [""]


def _counts(chains: list) -> str:
    t = tally(chains)
    return ", ".join(f"{t[s]} {s}" for s in STATES if t[s]) or "none"


def _matrix(chains: list) -> list:
    rows = []
    for sev in SEVERITIES:
        of = [c for c in chains if c["severity"] == sev]
        if of:
            t = tally(of)
            rows.append([sev, *[t[s] or "" for s in STATES], len(of)])
    return _table(["Severity", *STATES, "all"], rows)


def _chain_rows(chains: list, slug_of) -> list:
    return [[f"`{c['id']}`", c["severity"], c["state"], c["impact"], c["title"], f"`{slug_of(c)}`"]
            for c in sorted(chains, key=_by_severity)]


def render(ledger: dict, root: str) -> list:
    """The documents, parents first: dicts with slug, parent_slug, title, tags, body."""
    run = ledger["run"]
    commit = run["commit"][:9]
    run_slug = f"{root}/{run['date']}-{commit}"
    chains, primitives = ledger["chains"], ledger["primitives"]
    by_id = {p["id"]: p for p in primitives}
    packages = sorted({c["package"] for c in chains} | {p["package"] for p in primitives} | set(run["scope"]))

    def package_slug(package: str) -> str:
        return f"{run_slug}/{name_of(package)}"

    def chain_slug(chain: dict) -> str:
        return f"{package_slug(chain['package'])}/{chain['id'].lower()}"

    docs = [{
        "slug": root, "parent_slug": "", "title": "Ritz security reviews", "index": True,
        "tags": ["ritz-sec"],
        "body": "\n".join([
            "# Ritz security reviews", "",
            "Runs of `/ritz-sec` over the Ritz workspace: SCAN the code for exploit primitives, CHAIN them into",
            "theories, PROVE each theory as a failing test, SEAL it with a fix. One child per run, newest last.",
            "Each run reads top down: the overview, a page per package, a page per chain.", "",
            "The durable record is in the tree, not here: every sealed chain is a `test_sec_*` test or a fuzz",
            "corpus file that `./rz test` runs.", ""]),
    }]

    open_chains = sorted((c for c in chains if c["state"] in OPEN_STATES), key=_by_severity)
    body = [f"# Security review {run['date']} ({commit})", "",
            f"**Verdict: {verdict(chains)}.** {summary_line(ledger)}", "", run["summary"], ""]
    body += ["## Where it stands", ""] + _matrix(chains)
    body += [f"- **{s}**: {STATE_MEANS[s]}" for s in STATES] + [""]
    if open_chains:
        body += ["## Open", "", "Work, worst first. A proven chain is a hole with a red test waiting for its fix.", ""]
        body += _table(["Chain", "Severity", "State", "Impact", "What", "Page"], _chain_rows(open_chains, chain_slug))
    body += ["## By package", ""]
    rows = []
    for package in packages:
        of = [c for c in chains if c["package"] == package]
        worst = min(of, key=_by_severity)["severity"] if of else ""
        rows.append([f"`{package}`", worst, _counts(of),
                     sum(1 for p in primitives if p["package"] == package), f"`{package_slug(package)}`"])
    body += _table(["Package", "Worst", "Chains", "Primitives", "Page"], rows)
    closed = sorted((c for c in chains if c["state"] not in OPEN_STATES), key=_by_severity)
    if closed:
        body += ["## Sealed and refuted", ""]
        body += _table(["Chain", "Severity", "State", "Impact", "What", "Page"], _chain_rows(closed, chain_slug))
    if ledger["lessons"]:
        body += ["## Lessons", "", f"{len(ledger['lessons'])} proposals for the rule book and the scanner: `{run_slug}/lessons`.", ""]
    if run.get("not_covered"):
        body += ["## Not covered", ""] + [f"- {line}" for line in run["not_covered"]] + [""]
    docs.append({"slug": run_slug, "parent_slug": root,
                 "title": f"Security review {run['date']} ({commit})",
                 "tags": ["ritz-sec", "overview", f"run:{run['date']}"], "body": "\n".join(body)})

    for package in packages:
        of = sorted((c for c in chains if c["package"] == package), key=_by_severity)
        prims = [p for p in primitives if p["package"] == package]
        body = [f"# {name_of(package)}", "", f"`{package}`. Chains: {_counts(of)}. Primitives: {len(prims)}.", ""]
        if of:
            body += ["## Chains", ""] + _table(["Chain", "Severity", "State", "Impact", "What", "Page"], _chain_rows(of, chain_slug))
        else:
            body += ["No chain: nothing read here could be reached with hostile input.", ""]
        if prims:
            used = {step: [c["id"] for c in of if step in c["steps"]] for step in by_id}
            body += ["## Primitives", ""] + _table(
                ["Id", "Class", "Site", "The attacker controls", "Grants", "Needs", "In"],
                [[f"`{p['id']}`", f"{p['class']} {p['item']}", f"`{p['file']}:{p['line']}`", p["controls"],
                  p["grants"], p["needs"] or "nothing", ", ".join(used[p["id"]]) or "no chain"] for p in prims])
        docs.append({"slug": package_slug(package), "parent_slug": run_slug, "title": f"{name_of(package)}: security review",
                     "tags": ["ritz-sec", "package", f"package:{name_of(package)}", f"run:{run['date']}"],
                     "body": "\n".join(body)})
        for c in of:
            body = [f"# {c['id']}: {c['title']}", "",
                    f"**{c['state']}** ({STATE_MEANS[c['state']]}). Severity **{c['severity']}**. Impact `{c['impact']}`.", "",
                    "## Theory", "", c["theory"], "", f"**Entry:** {c['entry']}", "", "## Steps", ""]
            for n, step in enumerate(c["steps"], 1):
                p = by_id[step]
                body += [f"{n}. `{p['id']}` **{p['class']}** ({p['item']}) at `{p['file']}:{p['line']}`",
                         f"   - controls: {p['controls']}",
                         f"   - grants: `{p['grants']}`; needs: {p['needs'] or 'nothing'}",
                         f"   - {p['note']}"]
            body.append("")
            if c.get("proof"):
                body += ["## Proof", "", f"`{c['proof']}`", ""]
            if c.get("evidence"):
                body += ["Refuted by:" if c["state"] == "refuted" else "The red run:", "", "```text", c["evidence"], "```", ""]
            if c.get("fix"):
                body += ["## Seal", "", c["fix"], ""]
            docs.append({"slug": chain_slug(c), "parent_slug": package_slug(package), "title": f"{c['id']}: {c['title']}",
                         "tags": ["ritz-sec", "chain", f"package:{name_of(package)}", f"state:{c['state']}",
                                  f"severity:{c['severity']}", f"impact:{c['impact']}",
                                  *[f"composes:{step}" for step in c["steps"]]],
                         "body": "\n".join(body)})

    if ledger["lessons"]:
        body = ["# Lessons", "", "What this run teaches the rule book and the scanner. Proposals: a person decides.", ""]
        for n, lesson in enumerate(ledger["lessons"], 1):
            body += [f"## {n}. {lesson['title']}", "", f"**Change:** `{lesson['target']}`. **From:** {', '.join(lesson['from']) or 'the run as a whole'}.", "",
                     lesson["rule"], "", f"**Cost:** {lesson['cost']}", ""]
        docs.append({"slug": f"{run_slug}/lessons", "parent_slug": run_slug, "title": f"Lessons of {run['date']}",
                     "tags": ["ritz-sec", "lesson", f"run:{run['date']}"], "body": "\n".join(body)})
    return docs


def terminal(ledger: dict) -> str:
    lines = []
    for c in sorted(ledger["chains"], key=_rank):
        tail = c.get("proof") or c["title"]
        if c["state"] == "refuted":
            tail = c.get("evidence", "").splitlines()[0] if c.get("evidence") else c["title"]
        lines.append(f"[{c['state'].upper()}] {c['id']} {c['severity']} {tail}")
    lines.append(summary_line(ledger))
    lines.append(f"Verdict: {verdict(ledger['chains'])}")
    return "\n".join(lines) + "\n"


def write(docs: list, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    index = []
    for doc in docs:
        name = doc["slug"].replace("/", "__") + ".md"
        head = ["---", f"slug: {doc['slug']}", f"parent_slug: {doc['parent_slug']}", f"title: {json.dumps(doc['title'])}",
                f"tags: {json.dumps(doc['tags'])}", "---", ""]
        (out / name).write_text("\n".join(head) + doc["body"].rstrip() + "\n")
        index.append({"slug": doc["slug"], "parent_slug": doc["parent_slug"], "title": doc["title"],
                      "tags": doc["tags"], "file": name, "index": bool(doc.get("index"))})
    (out / "index.json").write_text(json.dumps(index, indent=2) + "\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ledger", type=Path)
    ap.add_argument("--out", type=Path, help="write the document tree here")
    ap.add_argument("--root", default="ritz-sec", help="the slug the run is posted under")
    ap.add_argument("-C", dest="repo", type=Path, default=ROOT)
    args = ap.parse_args(argv)
    try:
        ledger = json.loads(args.ledger.read_text())
        check(ledger, args.repo)
    except (OSError, json.JSONDecodeError) as e:
        print(f"ritz-sec report: {args.ledger}: {e}", file=sys.stderr)
        return 2
    except BadLedger as e:
        print(f"ritz-sec report: the ledger is not sound:\n{e}", file=sys.stderr)
        return 2
    if args.out:
        docs = render(ledger, args.root.strip("/"))
        write(docs, args.out)
        print(f"{len(docs)} documents in {args.out} (post in index.json's order)")
    print(terminal(ledger), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
