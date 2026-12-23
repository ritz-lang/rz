---
paths:
  - "**/test/**/*.ritz"
  - "**/tests/**/*.ritz"
  - "**/test_*.ritz"
---

# Ritz tests

Loads when you touch a Ritz test file. Rules: STANDARD.md S-TEST-1..2,
S-ERR-4. Review items B1, D8. Reference:
`projects/ritz/docs/TESTING.md`; spec §17.1, §19.2. The core card
(`.claude/rules/ritz.md`) still applies: a test is Ritz, not a place for C.

## The order of work

1. Write the test first. Run it and see it fail **for the reason its name
   gives**, not for a compile error or a typo.
2. Make it pass.
3. Break each part of the fix in turn and check that only its own tests go
   red. A test that stays green when the code is wrong tests nothing.

Run tests with `./rz test <project>` from the workspace root. Outside
`projects/ritz`, `make -C projects/<p> test` matches the `test/` directory as
an up-to-date target and runs nothing. Don't pipe the run into `tail` and
trust the exit status: it is `tail`'s.

## The shape of a test

```ritz
import ritzlib.option { Option }
import ritzlib.strview { StrView }

# In a real test file this is `import <package>.<module>`: a test imports
# the code it tests and never copies it.
fn parse_bool(s: StrView) -> Option<bool>
    match s
        "true" => Some(true)
        "false" => Some(false)
        _ => None

# The value `text` parses to. Fails the calling test, at its line, otherwise.
[[test_helper]]
fn parsed(text: StrView) -> bool
    match parse_bool(text)
        Some(b) => b
        None =>
            assert false, "expected a bool"
            false

[[test]]
fn test_parse_bool_reads_both_words() -> i32
    assert parsed("true"), "true"
    assert not parsed("false"), "false"
    0

[[test]]
fn test_parse_bool_refuses_other_text() -> i32
    assert parse_bool("yes").is_none(), "yes is not a bool"
    assert parse_bool("").is_none(), "the empty string"
    assert parse_bool("TRUE").is_none(), "case matters"
    0
```

- A test is a `[[test]]` fn with no parameters. It returns `0` (or nothing)
  to pass. Name it `test_<unit>_<behaviour>`: the name is the sentence a
  failure prints.
- `assert cond, "what was expected"`. The message is a `"..."` literal. A
  comparison (`assert got == 4`) prints both sides on failure, so compare
  values directly rather than computing a `bool` first.
- A helper that asserts carries `[[test_helper]]`, so a failure reports the
  calling test's line. A helper that only builds values is a plain fn.
- For a `Result` or `Option`, `match` it and put `assert false, "..."` in the
  arm that should not happen (`projects/razm/test/test_coff.ritz`). `.unwrap()`
  in a test kills it with no message.
- One behaviour per test. Several cases of one behaviour are several asserts
  or a small table, not one test per input.

## What a change needs

- Every new `pub` item has a test that calls it (review item B1).
- Every error variant and every `None` you can return has a test that gets
  it. The failure paths are where the bugs are.
- The edges: empty, one, the maximum, one past it, a negative where an
  integer is signed.
- Code that touches a disk, a socket or a device is tested through a fake of
  its trait that fails on purpose (`projects/buddhafinger/test/test_save.ritz`).

## Where tests live

- A package's tests: `test/test_<module>.ritz`. Shared builders:
  `test/support/<name>.ritz`. ritzlib's: `ritzlib/tests/test_<module>.ritz`.
- A file has `[[test]]` fns or a `main`, never both: the harness strips
  `main` from a test file.
- Only tests that pass live in `test/`. A demonstration of a failure goes
  elsewhere.

## Running programs and touching files

Use `ritzlib.testlib`, never a hand-rolled `fork`/`pipe`/`dup2`:

- `exec_capture(bin, args, env, stdin)` runs a built binary and gives its
  exit status and output as a `Result`.
- `capture(fn)` runs a function in a child and captures what it prints.
- `spawn_background(@&command)` starts a server beside the test; dropping the
  `Background` it gives kills the server and what that started. Never keep a
  pid file in the sandbox.
- `expect_exec`, `expect_read`, `expect_write`, `expect_bytes` and
  `expect_fixture(name)` do the usual step and fail the calling test when it
  does not work. Don't write a local one.
- `sandbox_path(prefix, suffix)` gives a scratch path under `$TMPDIR`. Never
  a fixed `/tmp/name`: two gates share one `/tmp`. Bind the `Result`, clean
  up, then `match` it, so the file goes away when the assertion fails.
- Open the package's own files by a path relative to the package, never `../`.
- A `test.sh` takes scratch space from its own `mktemp -d` and removes it in
  an `EXIT` trap.

## Not a test

A test that asserts nothing about production code is worse than none: one
that re-declares the types it checks, compares a constant with itself, skips
when an artefact is missing, or prints and returns `0`. A reviewer rejects
it. So is a test that only passes because it mirrors the implementation line
for line: state the expected value from the specification, a published
vector or an oracle (`projects/razm/tests/` compares with `as`).
