# AGENTS.md

Guidance for coding agents in the `rz` monorepo, the Ritz language ecosystem.
`CLAUDE.md` at the repo root is a symlink to this file. The compiler
project's own agent doc is [`projects/ritz/CLAUDE.md`](projects/ritz/CLAUDE.md).

## Write idiomatic Ritz, not C in Ritz clothing

**No Concessions:** never make concessions for the language — we are MAKING
the language. If Ritz can't express something cleanly, fix Ritz; don't work
around it. If a feature is missing, implement it in `projects/ritz/ritzlib`
with tests, submit the change, and only then use it. "It compiles" is not
"idiomatic" — C-with-Ritz-syntax (raw pointers, out-params, status codes,
`c""` strings) is a bug, not a style choice. If the only API for something
takes NUL-terminated `*u8`, the fix is a `StrView` API in ritzlib, not a
`c""` at the call site.

## Before you write Ritz: the rule book

Ritz is not Rust and not C, and most of what either habit produces does not
compile. Don't write it from memory, and don't read the 8,500-line spec to
write a function:

1. **The core card**, [`.claude/rules/ritz.md`](.claude/rules/ritz.md): the
   syntax you will get wrong, the six decisions (text, failure, ownership,
   ...), the shape of a module, the comment rule. Claude Code loads it when
   you read or edit a `.ritz` file; anyone about to *create* one, and any
   other agent, reads it first.
2. **One short, compiled page per topic**, indexed in
   [`.claude/skills/ritz/SKILL.md`](.claude/skills/ritz/SKILL.md) (`/ritz`
   in Claude Code). Read the page before the work it covers.
3. **The normative documents** (`projects/ritz/docs/STANDARD.md`,
   `LANGUAGE_SPEC.md`, `RITZ_NOT_C.md`, `STDLIB_REFERENCE.md`), by section,
   when a page cites them. They win where a page disagrees, and the page is
   fixed in the same commit.

Much of the tree predates the standard: don't copy the file next door.
Imitate `projects/razm/src/`, `projects/buddhafinger/src/platform/save.ritz`
and `projects/rld/src/input.ritz`.

## Review before you commit

Run `/ritz-review` on your own diff (against
[`REVIEW.md`](projects/ritz/docs/REVIEW.md)). Its verdict is a step, not the
end of your turn: fix what it finds and keep going. After a change to a
parser, a protocol or an authentication path, run `/ritz-sec <project>`.

## Doctrines

- **Ghost Doctrine:** warnings are the ghosts of future production outages.
  Fix anomalies when discovered, not later; a compiler warning is a bug.
  Track every known failure in AGAST — a `known-failures/<agast>.toml` entry
  must cite the AGAST task (validated by `projects/ritz/tools/known_failures.py`).
- **TDD:** write a failing test first, implement to pass it, refactor with
  confidence, all tests green before committing.
- **Main is always green**, CI enforced. Branches are short-lived; squash on
  merge. Commit format: `<scope>: 🤖 <description>`, cross-project as
  `ritzlib,squeeze,valet: 🤖 <description>`.

## Working in the monorepo

- `./rz list` is the authoritative project list (every `rz.toml` member).
  `./rz` runs `rz`, the workspace CLI (`projects/rz`, written in Ritz); a
  command it does not implement yet falls to `rz0`, its Python bootstrap
  (`tools/rz-routes`), until that list is empty. Run everything through
  `./rz` from the workspace root: it sets `RITZ_PATH`, and module resolution
  lets any project import any other (`import lib.gzip` resolves to
  `projects/squeeze/lib/gzip.ritz`). `projects/larb/` holds ecosystem
  standards and design docs, not buildable code.
- **The OS** (Harland kernel, Indium distribution, Prism desktop): start at
  [`projects/harland/docs/SYSTEM.md`](projects/harland/docs/SYSTEM.md), the
  system's quick reference, before reading the kernel.
- Test with `./rz test <project>`. **Do not use `make -C projects/<project>
  test`** outside `projects/ritz`: in most project directories `make`
  matches the `test/` directory as an up-to-date target and exits 0 having
  run nothing.
- Work is tracked in AGAST (conventions: `/agast`,
  `.claude/skills/agast/SKILL.md`), never in `TODO.md`/`DONE.md` files.
- In a task room (`ritz-task-*`), `.claude/skills/rz-iterate/ROOM.md` is your
  rule book. The `rz` coordinator room runs `/rz-iterate`.
