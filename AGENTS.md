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
`c""` strings) is a bug, not a style choice.

## Before you write Ritz: the rule book

Ritz is not Rust and not C, and most of what either habit produces does not
compile. Don't write it from memory, and don't read the 8,500-line spec to
write a function. The rule book is layered so you load what the task needs:

1. **The core card**, [`.claude/rules/ritz.md`](.claude/rules/ritz.md): the
   syntax you will get wrong, the six decisions, the shape of a module, the
   comment rule. Claude Code loads it when you read or edit a `.ritz` file.
   Any other agent, and anyone about to *create* a `.ritz` file, reads it
   first.
2. **One short page per topic**, read before the work it covers. Each is
   compiled, so its examples are real.

   | Before you... | Read |
   |---|---|
   | write syntax you are unsure of, or act on a compiler message | `.claude/skills/ritz/syntax.md` |
   | take, build, parse or print text or bytes | `.claude/skills/ritz/text.md` |
   | write a function that can fail or find nothing | `.claude/skills/ritz/errors.md` |
   | pass, return, store or release a value; touch a raw pointer | `.claude/skills/ritz/ownership.md` |
   | declare a struct, enum, trait or generic; write a `match` | `.claude/skills/ritz/types.md` |
   | do arithmetic, casts or index math; write a loop | `.claude/skills/ritz/numbers.md` |
   | add a module, a `pub` API or a project; restructure | `.claude/skills/ritz/design.md` |
   | write a parser, a hot loop or anything that allocates per item | `.claude/skills/ritz/performance.md` |
   | handle input you don't control, secrets, `asm`, shared state | `.claude/skills/ritz/safety.md` |
   | write `async fn` or `await` | `.claude/skills/ritz/async.md` |
   | write a test | `.claude/rules/ritz-tests.md` |
   | change ritzlib | `.claude/rules/ritzlib.md` |
   | work in harland or indium | `.claude/rules/ritz-freestanding.md` |

3. **The normative documents**, by section, when a page cites them:
   [`STANDARD.md`](projects/ritz/docs/STANDARD.md) (the rules, `S-*`),
   [`LANGUAGE_SPEC.md`](projects/ritz/docs/LANGUAGE_SPEC.md) (the language,
   by `§`), [`RITZ_NOT_C.md`](projects/ritz/docs/RITZ_NOT_C.md) (each C habit
   and its Ritz form), [`STDLIB_REFERENCE.md`](projects/ritz/docs/STDLIB_REFERENCE.md)
   (ritzlib). Where a page disagrees with them, they win and the page is
   fixed in the same commit.

`/ritz` is the same index as a skill. Much of the tree predates the standard:
don't copy the file next door. Imitate `projects/razm/src/`,
`projects/buddhafinger/src/platform/save.ritz` and `projects/rld/src/input.ritz`.

## Review before you commit

Run `/ritz-review` on your own diff. It reviews in tiers against
[`REVIEW.md`](projects/ritz/docs/REVIEW.md): is this the right structure, in
the right place; are the types and the error model right; does each function
say what it does; is each line the Ritz way to say it. Its verdict is a
step, not the end of your turn: fix what it finds and keep going.
`.claude/skills/ritz-review/gitea_review.py` posts the same review on a
Gitea pull request as line comments.

## Security review

`/ritz-sec <project>` triages a Ritz package for exploitable input handling:
SCAN the code for exploit primitives, CHAIN them into exploit theories, and
PROVE each theory as a failing test in `test/test_sec_<module>.ritz`. The
triage run stops at the published ledger and does not edit code; every open
chain is filed as an AGAST task. Remediation is a separate phase:
`/ritz-sec <project> seal` works from those findings in its own session (or
room) and turns the tests green. Run triage after a change to a parser, a
protocol or an authentication path. It reads and tests Ritz code in this
workspace and nothing else: it is not a pen-test tool, and its scope gate
(`.claude/skills/ritz-sec/scan.py`) refuses an address, a path outside the
workspace or a directory that is not a Ritz package.

## The concrete rules

- **Text:** `StrView`/`String`, never `*u8` + length. `c"strings"` are only
  for C interop, where the callee can't take a length and needs NUL
  termination (a syscall path/argv, an `extern fn`). If the only API for
  something takes NUL-terminated `*u8`, the fix is a `StrView` API in
  ritzlib, not a `c""` at the call site (STANDARD.md S-TEXT-1).
- **Fallibility:** `Option<T>`/`Result<T, E>` with a named error enum, never
  `i32` status codes, sentinels or out-pointers (STANDARD.md S-RESULT-1..3,
  S-OPTION-1).
- **Ownership:** a parameter says what the function does with it: `x: T`
  reads a small copy or takes ownership of a move-only value, `x: @T` reads a
  struct, `x: @&T` changes the caller's, `xs: [T]` for a run of elements. No
  raw pointers outside FFI, an allocator or the type that owns the memory
  (STANDARD.md S-PTR-1). `x:= T` means exactly `x: T`: don't write it.
- **Comments:** idiomatic Ritz explains itself. Before you comment something
  unclear, make the code clear. Write a module header, a doc comment on each
  `pub` item, and a short note where the code can't say why. Never the story
  of a change, a ticket trail, a date, a changelog or a remark on every
  line: that history is the commit message's, and `git blame` finds it
  (REVIEW.md B5).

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

## Monorepo structure

`./rz list` is the authoritative project list (every `rz.toml` member).
`./rz` runs `rz`, the workspace CLI (`projects/rz`, written in Ritz); a
command it does not implement yet falls to `rz0`, its Python bootstrap
(`tools/rz-routes`), until that list is empty. Each project keeps
library code in `lib/` and binary entry points in `src/`; `ritz.toml` declares
`[[bin]]`/`[[lib]]` targets. Using `./rz`, you do not need to set
`RITZ_PATH` — the workspace CLI sets it. Module resolution lets any project
import from any other:

```ritz
import ritzlib.sys           # From projects/ritz/ritzlib/
import lib.gzip              # From projects/squeeze/lib/
```

`projects/ritz/` is the compiler (ritz0 bootstrap, ritz1_bootstrap built by
ritz0, and self-hosted ritz1; plus ritzlib); other projects (ritzunit, squeeze, cryptosec, valet, zeus,
mausoleum, tome, spire, harland, ...) are built on it. `projects/larb/`
holds ecosystem standards and design docs, not buildable code. Design notes
for the compiler and ritzlib live under
[`projects/ritz/docs/`](projects/ritz/docs/); the terminal-output layer is
[`TTY_OUTPUT.md`](projects/ritz/docs/TTY_OUTPUT.md). The terminal
byte path (keyboard, console, pty, Ctrl-C, history) is
[`projects/harland/docs/TTY.md`](projects/harland/docs/TTY.md).

## Testing and validation

```bash
./rz test <project>          # tests pass, from the workspace root
```

**Do not use `make -C projects/<project> test`** outside `projects/ritz`: in
most project directories `make` matches the `test/` directory as an
already-up-to-date target and exits 0 having run nothing. See
[`projects/ritz/CLAUDE.md`](projects/ritz/CLAUDE.md) for the compiler's own
gates (`make ci-local`, `make matrix-full`, `make valgrind`).

## Tracking

Work is tracked in AGAST, not in `TODO.md`/`DONE.md` files. Do not recreate
them.
