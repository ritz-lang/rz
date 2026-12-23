# Exploit primitives in Ritz

SCAN's page. Review items F1-F8 (`projects/ritz/docs/REVIEW.md`); what the
compiler does and does not check is in `.claude/skills/ritz/safety.md`.

A primitive is one thing the code does with input that its author did not
mean it to do. It is small on purpose: "the label length is not compared
with what is left" is a primitive; "remote code execution" is a chain.

## The classes

| Class | Dodgy code | The attacker controls | Grants | Item |
|---|---|---|---|---|
| `IDX` | `a[i]`, `v[i]`, `s.get(i)`, `span.get(i)`, `*(p + i)`, `v.pop()` with no length check in sight | the index | `READ`, or `WRITE` on a store | F1 |
| `LEN` | a size from input in arithmetic: `at + n > len`, a narrowing `as`, `+%`, a negative `i64` | the size | a check that passes when it should not: feeds `IDX`, `CAP`, `STOP` | F2 |
| `CAP` | `with_cap(n)`, `for i in 0..n`, recursion per nesting level, a loop that may not advance, and no `MAX_*` | a count or a depth | `SPIN` | F3 |
| `STOP` | `.unwrap()`, `/ n`, `% n`, `<< n`, `m[k]`, `v.set(i, ..)`, unchecked `+ - *` on input, `sys_exit` in a library | a value | `STOP` | F2 |
| `SECRET` | `eq`, `==` or an early-exit loop on a tag or token; a key in a message or an error; no `secure_zero` | guesses, and a clock or a log | `LEAK` | F4 |
| `RAW` | pointer arithmetic, `ptr_read`, a pointer cast, a view stored past its owner | an offset or a lifetime | `READ`, `WRITE` | F5 |
| `OPEN` | `Err(_) => pass`, `_ =>` that grants, an unknown value read as a default, a check's `Result` dropped | whether a check errors | `FORGE` | F6 |
| `SHAPE` | trusting a NUL, ignoring trailing bytes, a path used as given, a value put into a header, markup or a command, two parsers of one format | the structure | `FORGE`; `READ` or `WRITE` of files | F7 |
| `RACE` | a check, then a use of the same path or slot; shared state touched plainly | timing | whatever the check guarded | F8 |

## What a primitive grants

Six capabilities. A chain is built from them, and a chain's impact is one.

| Grant | The attacker can |
|---|---|
| `STOP` | end the process: every client loses the service |
| `SPIN` | take memory, time or stack without bound |
| `READ` | see memory or data that was not theirs: the bytes past a buffer, a file outside the root |
| `WRITE` | change memory or data that was not theirs |
| `LEAK` | learn a secret through a side channel: time, an error, a log |
| `FORGE` | have their data taken as trusted: a check skipped, a field smuggled, a second meaning |

## How each class goes wrong in Ritz

**IDX.** Nothing indexes safely. `a[i]`, `v[i]`, `span[i]`, `s.get(i)` and
`span.get(i)` read whatever is at the address. `span.slice(a, b)` and
`s.slice(a, b)` clamp both ends and give an empty view when `a >= b`, so a
slice hides the mistake instead of crashing on it: the bug moves to the code
that assumed the slice was as long as it asked for. Trace the index back. It
is safe only if a comparison with the length sits between the input and the
use, on every path.

**LEN.** The check exists and is wrong. `at + n > buf.len` overflows and
stops the program when `n` is near the top of `i64`. `n as u16` keeps the low
bits, so 65,537 becomes 1 and the next check passes. `len - HEADER` goes
negative when the input is shorter than its header, and a negative size is
below every upper bound. Ask of each size: can it be negative, can it be
larger than what is left, and what is its width after each cast?

**CAP.** A length field is a request for memory and a nested structure is a
request for stack. Find the constant that says no. If the only limit is "the
input is finite", an attacker with 10 bytes asks for 4 GiB. A loop over input
must consume something each time round: one that can stay on the same byte
is `SPIN`.

**STOP.** These end the program on purpose: `+ - *` overflow, `/` and `%`
by zero, a shift by the width or more, `.unwrap()` on `None`, `m[k]` on a
missing key, `v.set(i, ..)` past the end, an `endian_read_*` past the end.
None of them is input validation. In a server, one request stopping the
process is the whole impact.

**SECRET.** Compare with `ct_eq`, the attacker's bytes first. Anything else
answers "how many leading bytes were right?" in time. So does a branch on a
secret bit, and a table indexed by a secret byte tells a co-resident observer
of the cache which entry was read: use the hardware instruction or a bitsliced
form (`cryptosec.aes_ct`). A secret also leaks by
being named in an `Err`, printed, or left in a buffer the next request reads.

**RAW.** Inside the type that owns the memory, find the invariant between
`ptr`, `len` and `cap`, then find the method that breaks it. Outside, a
`StrView` or `Span` stored in a field outlives nothing by itself: look for
the owner being dropped, reused or grown while the view is still held.

**OPEN.** Read every `match` on a security decision for the arm that says
yes. `Err(_) => pass` grants when the check could not run. A `_ =>` arm
grants for a value added next year. A verifier called for its side effect,
with its `Result` unread, checks nothing.

**SHAPE.** The input has a shape the code assumes: a terminator, no bytes
after the end, one value per key, no `..` in a name, no `\r\n` in a field.
Each assumption is a primitive when the code does not check it. The richest:
two readers of the same bytes that disagree (the validator and the user of a
path, the proxy and the server on a header), and a value written into
structured output without the escaping that output needs.

**RACE.** The check and the use are two operations, and the world can change
between them: a path that was a file is now a symlink, a slot that was free
is taken. `atomic_*` on each access does not make the pair atomic.

## What is not a primitive

- A lead with no path from an entry. It may be a rule-book finding; it is
  not this cycle's.
- Trusted input: the program's own constant tables, a file the build wrote.
  Say who would have to be hostile. If the answer is "the developer", drop it.
- A refusal. `Err(TooBig)` on a huge length is the code working.
- A weakness in a design the package's own document states as out of scope.
  Quote the line and move on.
