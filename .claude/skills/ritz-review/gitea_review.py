#!/usr/bin/env python3
"""Run /ritz-review on a Gitea pull request and post it as line comments.

    gitea_review.py --pr N [--dry-run] [--force]     one pull request
    gitea_review.py --all-open [--dry-run]           every open one not yet
                                                     reviewed at its head
    gitea_review.py [--range A..B]                   no forge: review a local
                                                     range (default: the
                                                     working tree) and print
                                                     what would be posted

Each run: fetch the pull request's head, run triage.py on its diff, run the
`ritz-review` skill headless (`claude -p`) with file-reading tools only, check
what comes back, and post one review: a comment on each finding's line, the
rest in the summary. REJECT posts as "request changes", ACCEPT as a comment.

Run it from a checkout of main. The skill, the rule book and REVIEW.md are
read from the checkout this script is in, never from the pull request, so a
pull request cannot rewrite its own reviewer. README.md has the setup.

Credentials come from the environment or from two files, and are never
printed, logged, put on a command line or shown to the model:

  CLAUDE_CODE_OAUTH_TOKEN   or --account-env / RZ_REVIEW_ACCOUNT_ENV: a file
                            holding a `claude setup-token` token. Which
                            account is the host's choice; none is named here
  GITEA_REVIEW_TOKEN        or --gitea-token-file (a file holding only the
                            token) or --gitea-env: a Gitea access token that
                            can read the repo and write reviews

Exit: 0 reviewed (or nothing to do), 1 a run failed, 2 bad usage or setup.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import triage  # noqa: E402  (the diff parser and the tier-0 scan)

ROOT = triage.ROOT
SCHEMA = HERE / "findings.schema.json"
MARKER = "<!-- ritz-review v1 sha={sha} -->"
MARKER_RE = re.compile(r"<!-- ritz-review v1 sha=([0-9a-f]{40}) -->")

DEFAULT_GITEA = "https://git.fucken.ninja"
DEFAULT_REPO = "ritz-lang/rz"
DEFAULT_ACCOUNT_ENV = "~/.config/rz/review-account.env"     # which account is the host's to say
DEFAULT_GITEA_ENV = "~/.config/rz/gitea-review.env"

TIERS = ["architecture", "module", "function", "line"]
TIER_TITLES = {"architecture": "Architecture", "module": "Module and type",
               "function": "Function", "line": "Line"}
SEVERITIES = ["blocker", "should", "nit"]
MAX_INLINE = 40             # more line comments than this and the rest go in the summary
SNAP = 3                    # a finding this close to a line the diff shows is put on it
SECRET_SHAPES = re.compile(r"sk-ant-[A-Za-z0-9_-]{16,}")


class Failure(Exception):
    """A run that cannot go on; the message is safe to print."""

    def __init__(self, message: str, setup: bool = False):
        super().__init__(message)
        self.setup = setup          # a credential, a tool or an argument is missing


# --------------------------------------------------------------------------
# Credentials
# --------------------------------------------------------------------------

def read_env_file(path: Path, keys: tuple) -> dict:
    """KEY=VALUE lines for `keys` from a file only its owner can read."""
    if not path.is_file():
        return {}
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise Failure(f"{path} holds a token and is readable by others: chmod 600 it", setup=True)
    found = {}
    for n, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key not in keys or not value or value[0] in "\"'":
            # Never echo the line: it may hold a token.
            raise Failure(f"{path}:{n}: expected one of {', '.join(keys)}=<value>, unquoted", setup=True)
        found[key] = value
    return found


def claude_env(account_env: Path) -> dict:
    """The environment for `claude -p`: the review account, and no forge token."""
    env = dict(os.environ)
    account = read_env_file(account_env, ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR"))
    env.update(account)
    if not env.get("CLAUDE_CODE_OAUTH_TOKEN") and not env.get("CLAUDE_CONFIG_DIR"):
        raise Failure(f"no Claude account: set CLAUDE_CODE_OAUTH_TOKEN, or name an account file with "
                      f"--account-env or RZ_REVIEW_ACCOUNT_ENV (default {account_env})", setup=True)
    # An API key in the environment would be used in place of the OAuth token.
    for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "GITEA_REVIEW_TOKEN", "GITEA_PUSH_TOKEN"):
        env.pop(key, None)
    return env


def read_token_file(path: Path) -> str:
    """A file that holds one token and nothing else, readable only by its owner."""
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise Failure(f"{path} holds a token and is readable by others: chmod 600 it", setup=True)
    words = path.read_text().split()
    if len(words) != 1:
        raise Failure(f"{path}: expected one token and nothing else", setup=True)
    return words[0]


def gitea_token(gitea_env: Path, token_file=None) -> str:
    """The forge token: the environment, else a bare token file, else the env file."""
    token = os.environ.get("GITEA_REVIEW_TOKEN", "")
    if not token and token_file is not None:
        token = read_token_file(token_file)
    if not token:
        token = read_env_file(gitea_env, ("GITEA_REVIEW_TOKEN",)).get("GITEA_REVIEW_TOKEN", "")
    if not token:
        raise Failure(f"no Gitea token: set GITEA_REVIEW_TOKEN, pass --gitea-token-file, "
                      f"or put it in {gitea_env} (mode 600)", setup=True)
    return token


def secrets_in_play(env: dict, token: str) -> list:
    return [s for s in (env.get("CLAUDE_CODE_OAUTH_TOKEN", ""), token) if len(s) >= 8]


def scrub_check(text: str, secrets: list) -> None:
    """Refuse to send text that holds a credential."""
    if SECRET_SHAPES.search(text) or any(s in text for s in secrets):
        raise Failure("the review text contains a credential; nothing was posted")


# --------------------------------------------------------------------------
# Gitea
# --------------------------------------------------------------------------

class Gitea:
    def __init__(self, base: str, repo: str, token: str = "", opener=None):
        self.base, self.repo, self.token = base.rstrip("/"), repo, token
        self.opener = opener or urllib.request.urlopen

    def call(self, method: str, path: str, body=None, raw: bool = False):
        url = f"{self.base}/api/v1{path}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "text/plain" if raw else "application/json")
        req.add_header("User-Agent", "ritz-review")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"token {self.token}")
        try:
            with self.opener(req, timeout=60) as resp:
                payload = resp.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            raise Failure(f"Gitea {method} {path}: HTTP {e.code}: {detail}") from None
        except urllib.error.URLError as e:
            raise Failure(f"Gitea {method} {path}: {e.reason}") from None
        if raw:
            return payload
        return json.loads(payload) if payload.strip() else None

    def pull(self, n: int) -> dict:
        return self.call("GET", f"/repos/{self.repo}/pulls/{n}")

    def open_pulls(self) -> list:
        return self.call("GET", f"/repos/{self.repo}/pulls?state=open&limit=50") or []

    def reviews(self, n: int) -> list:
        return self.call("GET", f"/repos/{self.repo}/pulls/{n}/reviews?limit=50") or []

    def post_review(self, n: int, payload: dict) -> dict:
        return self.call("POST", f"/repos/{self.repo}/pulls/{n}/reviews", payload)

    def dismiss(self, n: int, review_id: int, message: str) -> None:
        self.call("POST", f"/repos/{self.repo}/pulls/{n}/reviews/{review_id}/dismissals",
                  {"message": message})

    def login(self) -> str:
        return (self.call("GET", "/user") or {}).get("login", "")


def reviewed_shas(reviews: list) -> set:
    return {m.group(1) for r in reviews for m in MARKER_RE.finditer(r.get("body") or "")}


# --------------------------------------------------------------------------
# The model's answer
# --------------------------------------------------------------------------

def validate(result) -> dict:
    """The findings object, checked against what the schema promises."""
    if not isinstance(result, dict):
        raise Failure("the review is not a JSON object")
    findings = result.get("findings")
    if result.get("verdict") not in ("ACCEPT", "REJECT") or not isinstance(findings, list) \
            or not isinstance(result.get("summary"), str):
        raise Failure("the review is missing its verdict, summary or findings")
    clean = []
    for f in findings:
        if not isinstance(f, dict):
            raise Failure("a finding is not an object")
        if f.get("tier") not in TIERS or f.get("severity") not in SEVERITIES:
            raise Failure("a finding has an unknown tier or severity")
        for key in ("item", "file", "title", "why"):
            if not isinstance(f.get(key), str) or not f[key].strip():
                raise Failure(f"a finding has no {key}")
        line = f.get("line", 0)
        if not isinstance(line, int) or isinstance(line, bool) or line < 0:
            raise Failure("a finding's line is not a line number")
        also = [n for n in f.get("also_at") or [] if isinstance(n, int) and not isinstance(n, bool) and n > 0]
        severity = f["severity"]
        if re.match(r"[AB]\d+\b", f["item"].strip()):
            severity = "blocker"            # REVIEW.md: a Part A or Part B finding is a reject
        suggestion = (f.get("suggestion") or "").strip("\n")
        bad = not_ritz(suggestion)
        if bad:
            print(f"ritz-review: dropped a suggestion at {f['file']}:{line} that had {bad}", file=sys.stderr)
            suggestion = ""
        clean.append({
            "tier": f["tier"], "severity": severity, "item": f["item"].strip(),
            "file": f["file"].strip(), "line": line, "also_at": also,
            "title": f["title"].strip().rstrip("."), "why": f["why"].strip(),
            "suggestion": suggestion,
        })
    clean.sort(key=lambda f: (TIERS.index(f["tier"]), SEVERITIES.index(f["severity"]), f["file"], f["line"]))
    # The verdict follows from the findings; the model's own word is not trusted over them.
    verdict = "REJECT" if any(f["severity"] == "blocker" for f in clean) else "ACCEPT"
    return {"verdict": verdict, "summary": result["summary"].strip(), "findings": clean}


# What a suggestion must not contain: each is not Ritz, or not house Ritz. A
# replacement that does not compile is worse than none, so one that trips this
# is dropped and the finding goes out in prose.
NOT_RITZ = [
    (re.compile(r"::"), "`::`"),
    (re.compile(r"&&|\|\|"), "`&&` / `||`"),
    (re.compile(r"\blet\s+mut\b|&mut\b|&self\b"), "Rust references or `let mut`"),
    (re.compile(r"\b(?:if|while)\s+let\b"), "`if let` / `while let`"),
    (re.compile(r"(?:=|\(|,)\s*\|[^|\n]*\|\s*[^\s|=]"), "a closure"),
    (re.compile(r"^\s*[^=\n]*\S\s+if\s+[^=\n]+=>"), "a match guard"),
    (re.compile(r"^\s*[\w.]+\(\s*[\w.]+\([^)]*\)\s*\)\s*=>"), "a nested pattern"),
    (re.compile(r"^\s*[\w.]+\(\s*(?:[A-Z]\w*\.[A-Z]\w*|\d+|\"\"|true|false)\s*\)\s*=>"), "a value in a payload pattern"),
    (re.compile(r"\.(?:map|and_then|or_else|expect|unwrap_or_else|iter|collect|to_string|to_owned)\("), "a method Ritz does not have"),
    (re.compile(r"(?:%|\||&|\^|<<|>>)="), "a compound operator Ritz does not have"),
    (re.compile(r"\b\w+!\("), "a macro"),
    (re.compile(r";\s*$"), "a `;`"),
]


def not_ritz(code: str) -> str:
    """Why `code` cannot be Ritz, or "" when nothing here rules it out."""
    for raw in code.splitlines():
        if re.match(r"\s*#\[", raw):
            return "a Rust attribute"           # to Ritz that line is a comment
        line, _comment = triage.split_line(raw)
        for rx, what in NOT_RITZ:
            if rx.search(line):
                return what
    return ""


def fence(code: str) -> str:
    ticks = "```"
    while ticks in code:
        ticks += "`"
    return f"{ticks}ritz\n{code}\n{ticks}"


def comment_body(f: dict, at_line: int = 0) -> str:
    parts = [f"**{f['severity']}** · `{f['item']}` · {f['title']}", "", f["why"]]
    if f["suggestion"]:
        parts += ["", fence(f["suggestion"])]
    notes = []
    if at_line and at_line != f["line"]:
        notes.append(f"About line {f['line']}.")
    if f["also_at"]:
        notes.append("Also at line" + ("s " if len(f["also_at"]) > 1 else " ")
                     + ", ".join(str(n) for n in f["also_at"]) + ".")
    if notes:
        parts += ["", " ".join(notes)]
    return "\n".join(parts)


def anchor(f: dict, files: dict) -> int:
    """The new-file line a finding's comment goes on, or 0 for the summary."""
    shown = files.get(f["file"])
    if not shown or f["line"] <= 0:
        return 0
    if f["line"] in shown:
        return f["line"]
    near = [n for n in shown if abs(n - f["line"]) <= SNAP]
    return min(near, key=lambda n: abs(n - f["line"])) if near else 0


def build_review(review: dict, diff_files: list, head_sha: str, approve: bool = False) -> dict:
    """The body of POST /pulls/{n}/reviews for a validated review."""
    shown = {d.path: d.new_lines for d in diff_files if d.path}
    inline, general = [], []
    for f in review["findings"]:
        at = anchor(f, shown)
        if at and len(inline) < MAX_INLINE:
            inline.append({"path": f["file"], "new_position": at, "old_position": 0,
                           "body": comment_body(f, at)})
        else:
            general.append(f)

    counts = {s: sum(1 for f in review["findings"] if f["severity"] == s) for s in SEVERITIES}
    tally = ", ".join(f"{counts[s]} {s}{'s' if counts[s] != 1 and s != 'should' else ''}" for s in SEVERITIES)
    body = [f"## ritz-review: {review['verdict']}", "",
            f"{tally}. Reviewed `{head_sha[:12]}`.", "", review["summary"]]
    for tier in TIERS:
        here = [f for f in general if f["tier"] == tier]
        if not here:
            continue
        body += ["", f"### {TIER_TITLES[tier]}"]
        for f in here:
            where = f["file"] + (f":{f['line']}" if f["line"] else "")
            body += ["", f"`{where}`", "", comment_body(f)]
    body += ["", "---",
             "A blocker stops the merge; a should wants a fix or a reply; a nit is yours to take. "
             "The checklist is `projects/ritz/docs/REVIEW.md`, the rule book `.claude/rules/ritz.md`.",
             MARKER.format(sha=head_sha)]
    if review["verdict"] == "REJECT":
        event = "REQUEST_CHANGES"
    else:
        event = "APPROVED" if approve else "COMMENT"
    return {"body": "\n".join(body), "event": event, "commit_id": head_sha, "comments": inline}


def render_text(review: dict) -> str:
    """REVIEW.md's terminal form, for a local run."""
    out = []
    for tier in TIERS:
        here = [f for f in review["findings"] if f["tier"] == tier]
        if not here:
            continue
        out.append(f"## Tier {4 - TIERS.index(tier)}: {TIER_TITLES[tier].lower()}")
        for f in here:
            where = f["file"] + (f":{f['line']}" if f["line"] else "")
            also = f" (also {', '.join(str(n) for n in f['also_at'])})" if f["also_at"] else ""
            out.append(f"[{f['severity']}] {f['item']} {where}{also}: {f['title']}. {f['why']}")
            if f["suggestion"]:
                out += ["    " + line for line in f["suggestion"].splitlines()]
        out.append("")
    counts = {s: sum(1 for f in review["findings"] if f["severity"] == s) for s in SEVERITIES}
    out += [review["summary"], "",
            f"**{review['verdict']}**: {counts['blocker']} blocker(s), {counts['should']} should, {counts['nit']} nit(s)."]
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------
# Running the skill
# --------------------------------------------------------------------------

def git(*args: str, env=None) -> str:
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise Failure(f"git {args[0]} failed: {r.stderr.strip()[:300]}")
    return r.stdout


def worktree_git(*args: str) -> subprocess.CompletedProcess:
    """`git worktree <args>` under the repository's worktree lock
    (host-env.sh's rz_worktree), which every scripted add and remove takes."""
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    return subprocess.run(["flock", f"{common}/rz-worktree.lock", "git", "-C", str(ROOT),
                           "worktree", *args], capture_output=True, text=True)


def have_commit(sha: str) -> bool:
    return subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"{sha}^{{commit}}"],
                          capture_output=True).returncode == 0


def fetch(url: str, ref: str, token: str) -> None:
    """Fetch `ref` from the forge. The token reaches git only through a helper
    that reads it from the environment: never argv, never the URL."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    args = ["-c", "credential.helper="]
    if token:
        env["RITZ_REVIEW_FETCH_TOKEN"] = token
        helper = ('!f() { test "$1" = get || exit 0; echo "username=$RITZ_REVIEW_FETCH_TOKEN"; '
                  'echo "password=x-oauth-basic"; }; f')
        args += ["-c", f"credential.helper={helper}"]
    git(*args, "fetch", "--no-tags", "--quiet", url, ref, env=env)


def settings_for(dirs: list) -> str:
    """Permission rules: read under these directories, and nowhere a secret lives."""
    allow = []
    for d in dirs:
        for tool in ("Read", "Grep", "Glob"):
            allow.append(f"{tool}(/{d}/**)")        # `//abs/path` is an absolute path rule
    deny = [f"Read({p})" for p in (
        "~/.config/**", "~/.ssh/**", "~/.claude/**", "~/.claude.json", "~/.git-credentials",
        "~/.netrc", "~/.aws/**", "~/.gnupg/**", "//proc/**", "//etc/**", "**/.env", "**/*.env")]
    return json.dumps({"permissions": {"allow": allow, "deny": deny}})


def run_claude(prepared: Path, env: dict, args) -> dict:
    """The validated review of the change laid out in `prepared`."""
    claude = shutil.which("claude", path=env.get("PATH", "") + os.pathsep + str(Path.home() / ".local/bin"))
    if not claude:
        raise Failure("no `claude` CLI on PATH or in ~/.local/bin", setup=True)
    cmd = [
        claude, "-p", f"/ritz-review --json --prepared {prepared}",
        "--output-format", "json",
        "--json-schema", SCHEMA.read_text(),
        "--model", args.model,
        "--effort", args.effort,
        "--tools", "Read,Grep,Glob",
        "--permission-mode", "dontAsk",
        "--settings", settings_for([str(ROOT), str(prepared)]),
        "--setting-sources", "project",
        "--strict-mcp-config",
        "--add-dir", str(prepared),
        "--no-session-persistence",
        "--max-budget-usd", str(args.max_budget_usd),
    ]
    try:
        r = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        raise Failure(f"the review did not finish in {args.timeout} s") from None
    try:
        envelope = json.loads(r.stdout)
    except json.JSONDecodeError:
        raise Failure(f"claude exited {r.returncode} without a JSON result: {r.stderr.strip()[:300]}") from None
    if isinstance(envelope, list):          # some versions print the event list
        envelope = next((e for e in reversed(envelope) if isinstance(e, dict) and e.get("type") == "result"), {})
    if envelope.get("is_error") or r.returncode != 0:
        why = envelope.get("subtype") or envelope.get("result") or r.stderr.strip()
        raise Failure(f"the review run failed: {str(why)[:300]}")
    cost = envelope.get("total_cost_usd")
    if cost is not None:
        print(f"ritz-review: model run cost about ${cost:.2f}", file=sys.stderr)
    structured = envelope.get("structured_output")
    if structured is None:
        try:
            structured = json.loads(envelope.get("result") or "")
        except json.JSONDecodeError:
            raise Failure("the review run returned no structured findings") from None
    return validate(structured)


def in_scope(path: str) -> bool:
    """A file whose diff the reviewer reads: Ritz source, and what the gates pin.
    The triage still lists every changed file."""
    return (path.endswith(".ritz") or path.endswith(("/ritz.toml", "rz.toml"))
            or path.startswith("known-failures/") or "test_standard_pins/" in path
            or path.endswith(("test_standard_callers.py", "_ratchet.py")))


def scoped_diff(diff: str) -> str:
    """`diff` without the files that are not in scope."""
    kept = []
    for part in re.split(r"(?m)^(?=diff --git )", diff):
        m = re.match(r"diff --git a/(.*) b/(.*)$", part.split("\n", 1)[0])
        if m and (in_scope(m.group(1)) or in_scope(m.group(2))):
            kept.append(part)
    return "".join(kept)


def prepare(change, head_sha: str) -> tuple:
    """(directory for the model, the worktree to remove or None)."""
    base = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    prepared = Path(tempfile.mkdtemp(prefix="ritz-review-", dir=base))
    (prepared / "diff.patch").write_text(scoped_diff(change.diff))
    (prepared / "triage.md").write_text(triage.render(triage.triage(ROOT, change)))
    worktree = None
    if head_sha:
        worktree = prepared / "head"
        add = worktree_git("add", "--detach", "--quiet", str(worktree), head_sha)
        if add.returncode != 0:
            raise Failure(f"git worktree failed: {add.stderr.strip()[:300]}")
    else:
        (prepared / "head").symlink_to(ROOT, target_is_directory=True)
    return prepared, worktree


def cleanup(prepared: Path, worktree) -> None:
    if worktree is not None:
        worktree_git("remove", "--force", str(worktree))
    shutil.rmtree(prepared, ignore_errors=True)


def review_change(change, head_sha: str, env: dict, args) -> tuple:
    """(validated review, the diff's files)."""
    files = triage.parse_diff(change.diff)
    if not any(f.is_ritz for f in files):
        return {"verdict": "ACCEPT", "summary": "No Ritz source in this change.", "findings": []}, files
    prepared, worktree = prepare(change, head_sha)
    try:
        return run_claude(prepared, env, args), files
    finally:
        cleanup(prepared, worktree)


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def review_pull(forge: Gitea, n: int, env: dict, token: str, args) -> bool:
    """Review pull request `n`. False when there was nothing to do."""
    pr = forge.pull(n)
    head = pr["head"]["sha"]
    if pr.get("state") != "open" and not args.force:
        print(f"#{n}: {pr.get('state')}, skipped")
        return False
    earlier = forge.reviews(n)
    if head in reviewed_shas(earlier) and not args.force:
        print(f"#{n}: {head[:12]} already reviewed")
        return False

    url = f"{forge.base}/{forge.repo}.git"
    if not have_commit(head):
        fetch(url, f"refs/pull/{n}/head", token)
    base = pr.get("merge_base") or pr["base"]["sha"]
    if not have_commit(base):
        fetch(url, pr["base"]["ref"], token)
    change = triage.resolve(ROOT, f"{base}..{head}")

    review, files = review_change(change, head, env, args)
    payload = build_review(review, files, head, approve=args.approve)
    scrub_check(json.dumps(payload), secrets_in_play(env, token))
    if args.dry_run:
        print(json.dumps(payload, indent=2))
        return True
    try:
        forge.post_review(n, payload)
    except Failure as e:
        # Gitea refuses "request changes" and "approve" from the pull request's
        # own author. The findings still go up, as a comment review.
        if "HTTP 422" not in str(e) or payload["event"] == "COMMENT":
            raise
        print(f"#{n}: Gitea refused a {payload['event']} review from this account; posting it as a comment",
              file=sys.stderr)
        payload["event"] = "COMMENT"
        forge.post_review(n, payload)
    print(f"#{n}: {review['verdict']}, {len(payload['comments'])} line comments, "
          f"{len(review['findings']) - len(payload['comments'])} in the summary")

    me = forge.login()
    for old in earlier:
        stale = MARKER_RE.search(old.get("body") or "")
        if (stale and stale.group(1) != head and old.get("state") == "REQUEST_CHANGES"
                and not old.get("dismissed") and (old.get("user") or {}).get("login") == me):
            try:
                forge.dismiss(n, old["id"], f"Superseded by the review of {head[:12]}.")
            except Failure as e:
                print(f"#{n}: could not dismiss review {old['id']}: {e}", file=sys.stderr)
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--pr", type=int, help="the pull request to review")
    what.add_argument("--all-open", action="store_true", help="every open pull request not reviewed at its head")
    what.add_argument("--range", default=None, help="a local git range; no forge is contacted")
    ap.add_argument("--dry-run", action="store_true", help="print the review instead of posting it")
    ap.add_argument("--force", action="store_true", help="review again a head that already has a review")
    ap.add_argument("--approve", action="store_true", help="post ACCEPT as an approval, not a comment")
    ap.add_argument("--gitea", default=os.environ.get("RZ_REVIEW_GITEA", DEFAULT_GITEA))
    ap.add_argument("--repo", default=os.environ.get("RZ_REVIEW_REPO", DEFAULT_REPO))
    ap.add_argument("--account-env", type=Path, default=Path(os.environ.get("RZ_REVIEW_ACCOUNT_ENV", DEFAULT_ACCOUNT_ENV)).expanduser())
    ap.add_argument("--gitea-env", type=Path, default=Path(os.environ.get("RZ_REVIEW_GITEA_ENV", DEFAULT_GITEA_ENV)).expanduser())
    ap.add_argument("--gitea-token-file", type=Path,
                    default=Path(os.environ["RZ_REVIEW_GITEA_TOKEN_FILE"]).expanduser()
                    if os.environ.get("RZ_REVIEW_GITEA_TOKEN_FILE") else None,
                    help="a file holding the Gitea token and nothing else")
    ap.add_argument("--model", default=os.environ.get("RZ_REVIEW_MODEL", "opus"))
    ap.add_argument("--effort", default=os.environ.get("RZ_REVIEW_EFFORT", "high"))
    ap.add_argument("--max-budget-usd", type=float, default=float(os.environ.get("RZ_REVIEW_MAX_USD", "5")))
    ap.add_argument("--timeout", type=int, default=1800, help="seconds for one review run")
    args = ap.parse_args(argv)

    try:
        env = claude_env(args.account_env)
        if args.pr is None and not args.all_open:
            change = triage.resolve(ROOT, args.range or "")
            head_sha = git("rev-parse", change.head).strip() if change.head else ""
            review, _files = review_change(change, head_sha, env, args)
            text = render_text(review)
            scrub_check(text, secrets_in_play(env, ""))
            print(text, end="")
            return 0
        # A dry run reads a public repository without a token.
        have_token = (os.environ.get("GITEA_REVIEW_TOKEN") or args.gitea_token_file is not None
                      or args.gitea_env.is_file())
        token = gitea_token(args.gitea_env, args.gitea_token_file) if have_token or not args.dry_run else ""
        forge = Gitea(args.gitea, args.repo, token)
        if args.pr is not None:
            review_pull(forge, args.pr, env, token, args)
            return 0
        failed = 0
        for pr in forge.open_pulls():
            try:
                review_pull(forge, pr["number"], env, token, args)
            except Failure as e:
                failed += 1
                print(f"#{pr['number']}: {e}", file=sys.stderr)
        return 1 if failed else 0
    except Failure as e:
        print(f"ritz-review: {e}", file=sys.stderr)
        return 2 if e.setup else 1


if __name__ == "__main__":
    sys.exit(main())
