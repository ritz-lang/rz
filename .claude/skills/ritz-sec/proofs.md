# Proofs: a theory as a test

PROVE's page, and SEAL's. The test rules in `.claude/rules/ritz-tests.md`
apply in full: a proof is a Ritz test, and the first one a reviewer reads.

## What a proof is

A `[[test]]` that hands the code the chain's exact input and asserts what
safe code does with it: refuses it, caps it, or gives the right answer. It is
red today because the code does something else, and that red run is the
demonstration. The same test, green, is the regression that keeps the hole
shut.

It never asserts that the attack works. Such a test is green while the hole
is open, goes red when someone fixes it, and teaches the next reader that the
unsafe behaviour is the specified one.

## Where it lives

| What | Where |
|---|---|
| the security suite of a package | `test/test_sec_<module>.ritz`, one file per module under test |
| a test's name | `test_<unit>_refuses_<what>`, or `_caps_`, `_survives_`: the sentence a failure prints |
| the chain it proves | a one-line comment above the test, in the input's terms. No id, no date: the ledger has those |
| a crash, a hang or an overread found by mutation | `fuzz/<target>/corpus/`, replayed by every `./rz test` |

`ritzlib`'s suite is `projects/ritz/ritzlib/tests/test_sec_<module>.ritz`.

## The forms

```ritz
import ritzlib.endian
import ritzlib.result { Result }
import ritzlib.span { Span }

const HEADER_LEN: i64 = 4
const MAX_BODY: i64 = 65536

pub enum FrameError
    Short                       # fewer bytes than the header, or than it declares
    TooBig(i64)                 # the declared length

# In a real suite this is `import <package>.<module>`: a proof calls the
# package's code and never carries a copy of it.
pub fn frame_body(buf: [u8]) -> Result<[u8], FrameError>
    if buf.len < HEADER_LEN
        return Err(FrameError.Short)
    let declared: i64 = endian_read_u32_be(buf, 0) as i64
    if declared > MAX_BODY
        return Err(FrameError.TooBig(declared))
    if declared > buf.len - HEADER_LEN
        return Err(FrameError.Short)
    Ok(buf[HEADER_LEN..(HEADER_LEN + declared)])

# Why `wire` is refused. Fails the calling test when it is accepted.
[[test_helper]]
fn refusal(wire: [u8]) -> FrameError
    match frame_body(wire)
        Ok(_) =>
            assert false, "accepted"
            FrameError.Short
        Err(e) => e

# A frame that declares 9 bytes and carries 2.
[[test]]
fn test_frame_body_refuses_a_length_past_the_buffer() -> i32
    let wire: [6]u8 = [0, 0, 0, 9, 'o', 'k']
    match refusal(@wire)
        Short => pass
        TooBig(_) =>
            assert false, "9 is under the cap: Short, not TooBig"
    0

# A length field that asks for 4 GiB.
[[test]]
fn test_frame_body_caps_the_declared_length() -> i32
    let wire: [4]u8 = [255, 255, 255, 255]
    match refusal(@wire)
        TooBig(declared) =>
            assert declared == 4294967295, "the error carries what was asked for"
        Short =>
            assert false, "the cap is checked before the bytes are counted"
    0

# Every input: an answer, never a stop, and never more than the cap.
[[fuzz]]
fn fuzz_frame_body(input: [u8]) -> i32
    match frame_body(input)
        Ok(body) => if body.len > MAX_BODY then 1 else 0
        Err(_) => 0
```

- **A refusal** (`IDX`, `LEN`, `SHAPE`, `OPEN`). Assert the `Err` variant or
  the `None`, not only "it did not succeed": the wrong refusal is a second
  bug. Where the hole is a wrong value, assert the right one from the
  format's specification.
- **A cap** (`CAP`). Give the size as the header would, without the bytes:
  four bytes that ask for 4 GiB. The test must be refused before anything is
  allocated, so it passes in milliseconds or it is red.
- **A stop** (`STOP`, and any `IDX` that faults). Ritzunit runs each test in
  its own child, so an abort, a fault or the five-second deadline is that
  test's failure and the red you want. Write the test as a refusal; do not
  catch the crash.
- **A fuzz target** for every parser a chain went through. It takes one
  `[u8]`, returns 0 for every input, and a stop, a hang or a non-zero is a
  finding. Put the chain's input in `fuzz/<target>/corpus/` so the replay
  holds it, then run `./rz fuzz <project> <target>` for the inputs nobody
  thought of.
- **A program** (argv, environment, a file it opens). Build it with
  `./rz build`, run it with `exec_capture` from `ritzlib.testlib`, give it
  files under `sandbox_path`, and assert its status and output.

## What cannot be proved this way

- **Time on a clock.** A stopwatch is not an honest unit test. What makes the
  time vary is provable: `trace_of` in
  `projects/cryptosec/test/support/ct_trace.ritz` single-steps a call and
  hashes the instructions it runs and the read-only data it reads, and two
  secrets must give equal traces (`test_sec_aes.ritz`). Where that does not
  fit, fix it as an F4 finding (`ct_eq`, the
  attacker's bytes first) and record the chain as `sealed` with the diff as
  its proof. A leak through an error value or an output is provable: assert
  the bytes are not there.
- **An overread that lands on mapped memory.** It returns garbage instead of
  faulting. Prove it through what the caller sees: a length larger than the
  input, bytes the input did not hold, a value the specification forbids.
- **A race.** Prove the single-threaded half: that the check and the use are
  one call. A test that sleeps and hopes is not a proof.

If a theory fits none of the forms, it stays a `THEORY` in the ledger with
the reason, and a person decides.

## Reading the run

```bash
./rz test <project>
```

Read the line for your test, not the exit status alone. `PROVEN` is your
test failing on its own assertion, or stopped by a signal or the deadline,
with every other test still green. A compile error, a failure in a helper or
a red neighbour is not a verdict. Keep the failing line: it is the evidence
the ledger asks for.

## Sealing

The fix goes where the trust was misplaced, and it reads like the rule book:

| The proof showed | The seal |
|---|---|
| an index or a length used unchecked | the comparison with what is left, then `Err(<Variant>)`; `n > buf.len - at`, never `at + n > buf.len` |
| a size with no ceiling | a named `MAX_*`, checked before the allocation, with a variant that carries the size |
| a stop on input | the check that makes the stopping operation unreachable, and a `Result` |
| a grant on error | an arm per case, refusing in every one that is not a yes |
| an assumed shape | the check for it at the edge: trailing bytes, duplicates, `..`, CR and LF are errors |

Then prove the seal: revert the fix and watch the test go red again, restore
it and watch the whole package go green. A fix that changes a `pub`
signature ports every caller in the same change.
