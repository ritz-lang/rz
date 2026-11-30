---
name: ritz
description: The Ritz rule book. Load before writing, editing or reviewing Ritz (.ritz) code, when a Ritz compile error needs explaining, or when a review finding cites a rule. Routes to the core card and to one short, compiled page per topic - syntax, text, errors, ownership, types, numbers, design, performance, safety, async, tests, ritzlib, kernel.
argument-hint: "[topic ...]"
---

# The Ritz rule book

Topic asked for: $ARGUMENTS

The rule book is how an agent writes Ritz that is functional, idiomatic,
conforming, safe and fast without reading the 8,500-line spec first. It is
layered so you load only what the task needs:

1. **The core card**, `.claude/rules/ritz.md`: the syntax traps, the six
   decisions, the shape of a module, the comment rule. It loads by itself when you read or edit
   a `.ritz` file. If you are about to *create* one and it is not in your
   context yet, `Read` it now: a rule that loads on the write arrives after
   the code is written.
2. **One page per topic**, below. `Read` a page before the work its row
   describes, not after the compiler or a reviewer objects.
3. **The normative documents**, when a page cites them or is not enough:
   `projects/ritz/docs/STANDARD.md` (the rules, `S-*`),
   `projects/ritz/docs/LANGUAGE_SPEC.md` (the language, by `§`: read the
   section, not the file), `projects/ritz/docs/STDLIB_REFERENCE.md` (ritzlib,
   by module), `projects/ritz/docs/REVIEW.md` (what a review rejects).

If a topic was given above, read its page now and stop reading this file.
With no topic, pick from the table.

| Topic | Page | Read it before you... |
|---|---|---|
| `syntax` | `.claude/skills/ritz/syntax.md` | write syntax you are unsure of; act on a compiler message |
| `text` | `.claude/skills/ritz/text.md` | take, build, slice, parse, compare or print text or bytes |
| `errors` | `.claude/skills/ritz/errors.md` | write a function that can fail or find nothing; design an error type |
| `ownership` | `.claude/skills/ritz/ownership.md` | pass, return, store or release a value; fix a move or borrow error; touch a raw pointer |
| `types` | `.claude/skills/ritz/types.md` | declare a struct, enum, trait or generic; write a `match` or a table |
| `numbers` | `.claude/skills/ritz/numbers.md` | do arithmetic, casts, bit operations or index math; write a loop |
| `design` | `.claude/skills/ritz/design.md` | add a module, a `pub` API or a project; decide where code lives; restructure |
| `performance` | `.claude/skills/ritz/performance.md` | write a parser, a hot loop or anything that allocates per item |
| `safety` | `.claude/skills/ritz/safety.md` | handle input you don't control, wire lengths, secrets, `asm`, shared state |
| `async` | `.claude/skills/ritz/async.md` | write `async fn` or `await` |
| `tests` | `.claude/rules/ritz-tests.md` | write a test (loads by itself in test files) |
| `ritzlib` | `.claude/rules/ritzlib.md` | change the standard library (loads by itself there) |
| `kernel` | `.claude/rules/ritz-freestanding.md` | work in harland or indium (loads by itself there) |

A typical task needs two or three pages. A parser: `text`, `errors`, `types`.
A new library module: `design`, `errors`, `tests`. A driver: `kernel`,
`numbers`, `safety`. A hash or a codec: `numbers`, `performance`, `safety`.

## Code to imitate

Much of the tree predates the standard. These are current:

- `projects/razm/src/`: `expr.ritz` (enums, handles into an arena,
  `Result` and `?`), `insn.ritz` (copy types, `const` tables), `parse.ritz`
  (a zero-copy parser that owns the text it makes), `main.ritz` (a `main`).
- `projects/buddhafinger/src/platform/save.ritz`: an error enum by step, a
  trait as a test seam, `Drop`, section banners, a proper `standard-exempt`.
- `projects/rld/src/input.ritz`: an error enum with payloads, long `?` chains.
- `projects/harland/nic/src/e1000e.ritz`, `harland/driver_abi/src/`: hardware
  behind traits, documented atomics.
- `projects/ritz/ritzlib/`: `strview.ritz`, `fd.ritz`, `errno.ritz`, `fs.ritz`.

## When you are done writing

Run `/ritz-review` on your diff. It is the same rule book read as a
checklist, and its verdict is a step, not the end of your turn.

## Keeping the rule book true

Every `ritz` block in these pages is compiled, under each compiler that is
built, by `make -C projects/ritz tools-unit` (`tools/test_ritz_review.py`).
To check the pages after an edit:

```bash
bash .claude/skills/ritz/test-rule-book.sh
```

A page that disagrees with the compiler or with STANDARD.md is a bug in the
page: fix it in the commit that found it. A rule that is missing goes in the
page it belongs to, with a compiled example, not in a new file of notes.
