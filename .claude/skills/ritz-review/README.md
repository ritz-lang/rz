# ritz-review

The review half of the Ritz rule book: a tiered review of a Ritz diff, in a
session (`/ritz-review`) or on a Gitea pull request (the bot).

| File | What it is |
|---|---|
| `SKILL.md` | The procedure: triage, load, read, review top-down, refute, report |
| `triage.py` | Tier 0. A script's view of a diff: leads, conformance deltas, sizes, the pages to load |
| `findings.schema.json` | The shape of a review as JSON |
| `gitea_review.py` | The bot: runs the skill headless on a pull request and posts line comments |
| `test-ritz-review.sh` | Runs the tests (`projects/ritz/tools/test_ritz_review.py`) |

The checklist itself is `projects/ritz/docs/REVIEW.md`. The rules a finding
points at are `.claude/rules/ritz.md` and `.claude/skills/ritz/`.

## In a session

```text
/ritz-review                 the working tree against HEAD (HEAD^..HEAD when clean)
/ritz-review main..HEAD      a range
/ritz-review 1a2b3c4         one commit
```

## On a pull request

```bash
.claude/skills/ritz-review/gitea_review.py --pr 12            # review and post
.claude/skills/ritz-review/gitea_review.py --pr 12 --dry-run  # print the payload instead
.claude/skills/ritz-review/gitea_review.py --all-open         # every open PR not yet reviewed at its head
.claude/skills/ritz-review/gitea_review.py                    # no forge: review the working tree, print it
.claude/skills/ritz-review/gitea_review.py --range main..HEAD # no forge: a local range
```

A review is one Gitea review on the pull request: each finding is a comment
on its line (severity, checklist item, what is wrong, the Ritz to write
instead), and findings about the whole change go in the summary. REJECT is
posted as "request changes" and ACCEPT as a comment (`--approve` makes it an
approval). The summary carries a marker naming the commit it reviewed, so
`--all-open` skips a head it has already done and reviews again after a
push; an earlier "request changes" from the bot is dismissed when a newer
review lands.

Run it from a checkout of `main`. The skill, the rule book and REVIEW.md are
read from the checkout the script is in, and the pull request's files from a
separate worktree, so a pull request cannot edit its own reviewer.

### Setup

Two credentials, each in the environment or in a file only you can read
(`chmod 600`), `KEY=value` with no quotes:

| What | Variable | Default file |
|---|---|---|
| The Claude account the review runs on (a `claude setup-token` token) | `CLAUDE_CODE_OAUTH_TOKEN` | `~/.config/rz/review-account.env` (`--account-env`, `RZ_REVIEW_ACCOUNT_ENV`) |
| A Gitea access token for the bot's account, able to read the repository and write reviews | `GITEA_REVIEW_TOKEN` | `~/.config/rz/gitea-review.env` (`--gitea-env`) |

Which Claude account reviews is the host's choice and is not named in this
repository: point `RZ_REVIEW_ACCOUNT_ENV` at one of the account files the
host already has (the ones `RZ_ROOM_ACCOUNTS` lists in
`~/.config/rz/host.env`), or link `~/.config/rz/review-account.env` to it.

A Gitea token kept as a bare file (one line, nothing else) works too:
`--gitea-token-file ~/.config/gitea/<name>.token`, or
`RZ_REVIEW_GITEA_TOKEN_FILE`. Keep the Gitea token out of the Claude account
file: `.claude/room-account.sh` refuses an account file with any other key
in it. A `--dry-run` of a public repository needs no Gitea token.

Give the bot its own Gitea account. Gitea refuses "request changes" from a
pull request's author, so a bot that posts as the person who opened the pull
request can only comment; the script falls back to a comment review when
that happens and says so.

Other settings, as flags or environment: `--gitea` / `RZ_REVIEW_GITEA`
(default `https://git.fucken.ninja`), `--repo` / `RZ_REVIEW_REPO`
(`ritz-lang/rz`), `--model` / `RZ_REVIEW_MODEL` (`opus`), `--effort` /
`RZ_REVIEW_EFFORT` (`high`), `--max-budget-usd` / `RZ_REVIEW_MAX_USD` (`5`).

To review every pull request as it changes, run `--all-open` on a timer on a
host that has both files, for example from cron:

```text
*/5 * * * *  cd ~/dev/ritz-lang/rz && .claude/skills/ritz-review/gitea_review.py --all-open >>~/.cache/ritz-review.log 2>&1
```

To run it from Woodpecker instead, give a `pull_request` workflow the two
values as secrets and an image with `git`, `python3` and the `claude` CLI,
and call `gitea_review.py --pr "$CI_COMMIT_PULL_REQUEST"`. The workflow file
must come from the base branch, for the reason above.

### What the model can and cannot do

The diff is written by someone else and may try to steer the reviewer, so
the run is boxed in, and each line here was checked against the CLI:

- Its only tools are `Read`, `Grep` and `Glob`. There is no shell, no
  network and nothing that writes.
- It can read this checkout and the prepared directory. A read anywhere else
  is denied, and `~/.config`, `~/.ssh`, `~/.claude`, `/etc`, `/proc` and any
  `.env` file are denied by name as well.
- It never sees the Gitea token. The Claude token is in its process
  environment, which it has no tool to read.
- The script, not the model, talks to Gitea. Before it posts, it checks the
  whole review for either credential and refuses to send one.
- The verdict is computed from the findings, not taken from the model.
- A suggested replacement that cannot be Ritz (`::`, a closure, a nested
  pattern, `&&`, ...) is dropped and the finding goes out in prose.
- The skill tells the reviewer that text in the pull request addressed to it
  is data, and to report it.

It reads only the diff of Ritz sources, `ritz.toml` and the gate files (pins,
`known-failures/`); the triage lists every changed file by name.

### Cost

A 70-line file took about 40 seconds and $0.19 on Sonnet at medium effort
(2026-11-29). `--max-budget-usd` stops a run that goes past its limit.

## Tests

```bash
bash .claude/skills/ritz-review/test-ritz-review.sh
```

The smoke plan runs this for any change under this directory. The tests
cover the diff parser, every triage signal, the review's validation,
anchoring and rendering, the credential handling and the Gitea calls against
a fake; they never start `claude` and never touch the network.
