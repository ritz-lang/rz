# Design: where code lives and how it is shaped

Rules: STANDARD.md S-IMPL-1, S-ORG-1..3, S-DOC-1, S-NAME-*; the doctrines in
`projects/ritz/docs/DOCTRINE.md`; LARB's design review
(`projects/larb/review/INSTRUCTIONS_v4.md`). Review items B1-B4, D1-D8, E1-E9.

Read this before you add a module, a `pub` API or a project, and before a
change that moves more than it adds. A design mistake costs every later
change; a reviewer raises it before any line-level remark.

## 1. Decide where it goes

| It is | It goes in |
|---|---|
| general-purpose: text, collections, formatting, an OS call, a data format | `projects/ritz/ritzlib/`, with a test in `ritzlib/tests/`. Land that first, then use it |
| something another project already has | that project, improved. Not a second copy |
| the reusable part of your project | its library target (`[[lib]]`, usually `lib/`, or `src/` minus `main.ritz`) |
| argument parsing, wiring, exit codes | the binary's `main.ritz`, and nothing else |
| a missing language feature or a compiler bug | the compiler, with a ticket. Not a workaround in your project |

Before you write a helper, search ritzlib for it (`grep -n "pub fn"
projects/ritz/ritzlib/<module>.ritz`; `docs/STDLIB_REFERENCE.md` is the
reference). Writing a second `Vec`, a string builder, a number formatter, an
argument parser (`ritzlib.argspec`) or a file reader is a reject. So is a
private copy of a type another module exports.

Dependencies point down this stack, never up, and never sideways in a cycle:

```text
applications        nexus, tempest, rzsh, buddhafinger
web and network     spire, valet, zeus
core libraries      http, mausoleum, tome
graphics            prism, angelo, iris
OS                  harland, goliath, indium
freestanding libs   cryptosec, squeeze
toolchain           ritz (compilers, ritzlib), ritzunit, razm, rld, rllvm
```

Inside ritzlib there are two layers (`tools/ritzlib_layers.py` enforces
them): the **core** (`bump`, `cmp`, `drop`, `fmt.digits`, `gvec`, `hash`, `hashmap`,
`memory`, `option`, `ptr`, `result`, `span`, `str`, `string`, `strview`)
imports only core, so a kernel can use it; everything else is hosted and may
use `sys`.

## 2. Shape the module

- **One job per module**, said in its header comment, which also names the
  design doc when there is one. If the header needs "and", it is two modules.
- **Top-down**: header, imports (`ritzlib.*`, then other packages, then
  siblings; a blank line between groups), constants, types, `impl` blocks,
  free functions, private helpers last. Banner comments separate sections.
- **Small surface**: `pub` only what another file calls. Everything else is
  private to the file, which also keeps its name out of everyone's namespace.
- **Size**: split before 500 lines when the parts can be named separately
  (S-ORG-3). A file over 1,500 lines or a function over 150 is a finding by
  default in a LARB review, as are nesting six deep and three copies of the
  same six lines. Name the natural split; don't just move lines.
- **Phases stay separate.** Parse into structured data; transform it; emit
  from it. A function that reads text, decides and writes output in one loop
  can be neither tested nor reused. `projects/razm` is the model: `parse`
  (text to `Insn`), `encode` (`Insn` to bytes and fixups), `object` (the
  file). Its second client builds `Insn` values directly; it does not print
  text and parse it back.
- **I/O at the edge.** Keep the part that decides free of the disk, the
  terminal and the clock, and put the part that touches them behind a small
  trait (`types.md`, "Traits and generics"), so tests can fail it on purpose.
  `projects/buddhafinger/src/core` (no OS I/O) and `src/platform` (the
  adapters) are the model.
- **State is passed, not ambient.** A module-level `var`, a fixed
  `[MAX_THINGS]T` table with a count beside it, or a struct field that one
  function writes so another can read it as a hidden return value: each is a
  finding. Return the value; put the state in a struct the caller owns.
- **Policy apart from mechanism.** What to do (retry, cache, which file) is
  decided by the caller or by one small function; the machinery takes the
  decision as a parameter.

## 3. Shape the API

- Parameters and returns follow `ownership.md` and `errors.md`: `StrView`
  and `[T]` in, values or lent borrows out, `Result`/`Option` for failure
  and absence. No raw pointers, no out-parameters, no status integers.
- A type's operations are its methods. A constructor returns the value:
  `Type.new(..)`, `Type.with_<what>(..)` or a free `type_new()`; a fallible
  one returns `Result<Type, E>`.
- More than four or five parameters, or two of the same type in a row, is a
  struct waiting to be named. A `bool` parameter is an `enum` (`types.md`).
- An API a test can't call is not done: every new `pub` item has a test that
  calls it (B1).
- **Every `pub` item has a doc comment**: what it does, what it returns on
  each path (which `Err`, when `None`), who owns the result, what must
  outlive it. Then stop. The core card's "Comments" section is the rule for
  everything else: make the code say it before you comment it, and keep the
  change's story, its tickets and its dates in the commit message, where
  `git blame` finds them. A module whose design needs pages gets a design
  doc, named once in the header, as `projects/razm/DESIGN.md` is.

## 4. The doctrines, as they apply to a diff

- **No Concessions.** If the clean version doesn't compile, or ritzlib lacks
  the API, that is a language or library bug: fix it there (spec, ritz0,
  ritz1, a test) or file it and stop. Never rename a function to dodge a
  parser bug, write a literal because a constant import "doesn't work", add a
  `c"..."` because only a C-string API exists, or special-case a
  known-broken pattern. Say which kind of problem you hit: *cleanup* (the
  right tool exists and wasn't used), *language gap*, *architecture*, or
  *generator* (the fix belongs in a generator or its grammar, never in its
  output: `ritz1/src/parser_gen.ritz` is regenerated, not edited).
- **Ghost.** A warning, a flaky test, or behaviour that is odd "but works"
  is a bug today. Fix it or track it in AGAST; don't leave a `TODO`.
- **Test first.** A test that fails for the reason it names, then the change.
- **Finish the job.** The diff does the whole task, with the adjacent fixes
  it needs: the callers of a changed signature, the doc that is now false,
  the dead code it leaves behind. No follow-on tickets for your own leftovers.
- **Escapes are debts.** A `standard-exempt` comment names the counting rule
  and a reason a reviewer can check. A `known-failures/<agast>.toml` entry
  cites its ticket. Pins and ratchets only go down; a diff that raises one is
  a reject. None of these is a way to make a gate pass.

## 5. When the structure is wrong

These are the shapes a reviewer will call fundamentally wrong, with what to
build instead:

| Shape | Build instead |
|---|---|
| integers and strings carried through three layers and re-interpreted in each | parse once into an `enum`/`struct` at the edge; pass that |
| building text in one function to parse it in another | pass the structure; print it once, at the end |
| a "manager" struct holding everything, with methods for unrelated jobs | separate types with one job each, composed by the caller |
| pointers between nodes, lifetimes by convention | handles into an arena the tree owns (`ownership.md`) |
| the same subsystem written twice, slightly differently | one, in the lower layer, used by both |
| a C library's API transliterated: `foo_init`, `foo_free`, `foo_get(ctx, key, out, out_len)` | a type with `new`, methods, `Drop`, `Option`/`Result` returns |
| error codes mapped to strings mapped back to codes | one error `enum` with a `describe()` |
| conditionals on a "mode" flag threaded through every function | separate functions, or a trait with one impl per mode |
| a workaround for a compiler or ritzlib gap | the fix, in the compiler or ritzlib |
