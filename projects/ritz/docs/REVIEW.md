# Reviewing a Ritz diff

The checklist a reviewer applies to a diff: `/ritz-review`, the review bot
that comments on pull requests, or you before you commit. The idioms are in
[`RITZ_NOT_C.md`](RITZ_NOT_C.md), the rules they cite in
[`STANDARD.md`](STANDARD.md), and the "write this instead" for every item in
the rule book (`.claude/rules/ritz.md` and the pages under
`.claude/skills/ritz/`).

`c"strings"` are only for C interop, where the callee can't take a length and
needs NUL termination; null termination is unsafe and heavily discouraged
wherever a safer API exists. If the only API for something takes NUL-terminated
`*u8`, the fix is a `StrView` API in ritzlib, not a `c""` at the call site.

## How a review is layered

A review reads the change at four tiers, **from the top down**:

| Tier | The question | Parts |
|---|---|---|
| 4. Architecture | Is this the right thing to build, in the right place? | E, B |
| 3. Module and type | Are the data model, the error type and the module's surface right? | D1-D4, D7-D8 |
| 2. Function | Do the signature and the body's shape say what happens? | A4-A10, D5-D6, F, P |
| 1. Line | Is each line the Ritz way to say it? | A1-A3, A7-A8, A11, C |

The order matters. A finding at a higher tier **replaces** the lower-tier
findings inside the code it condemns: if a function should not exist, its
`&&` is not worth a comment, and a review that buries "this is the wrong
structure" under thirty nits has failed. Say the biggest thing first, say
what to build instead, and only then polish what will survive.

Each item is marked:

- **ENFORCED** (and the tool): a gate fails on it. The review still reads the
  diff, because a ratchet counts and doesn't judge.
- **JUDGE**: no tool catches it. The reviewer does. Parts C to P are JUDGE
  unless an item says otherwise.

## Severity

| Severity | Means | Default for |
|---|---|---|
| **blocker** | the change does not merge with this in it | Part A, Part B; an E item the diff introduces; an F item reachable from input the program doesn't control; a D item in a new `pub` API |
| **should** | fix it, or reply with the reason not to | Part D, Part P; an E item the diff only extends; an F item not reachable from outside; a C item repeated three times or more, or in a `pub` signature |
| **nit** | take it or leave it; one line to fix | Part C |

A finding cites the item and the line: `A1 ritzlib/foo.ritz:42`. Any A item is
a reject unless the diff justifies it in a comment at the site. A reviewer is
opinionated: a finding names the replacement, in code where one line will do,
and never says "consider".

## Part A: C in Ritz clothing

Look at **added** lines (`+` in the diff); code the diff only moves is not a
finding.

| # | Signal in the diff | Ritz form | Status |
|---|---|---|---|
| A1 | `c"` outside an interop boundary. Reject unless the diff says which callee needs the NUL and why no `StrView` API exists | `"..."` (a `StrView`); add the `StrView` API to ritzlib | ENFORCED: `make tools-ratchets` pins each project's `c"` count down-only (`tools/test_standard_callers.py`), and the compilers refuse a `c"` in a `StrView` slot. Whether a site is a real boundary: JUDGE (S-TEXT-1) |
| A2 | a call of a `*_cstr(` helper (`eprints_cstr`, `eq_cstr`, `starts_with_cstr`) | the `StrView` form (`eprints`, `.eq`, `.starts_with`) | ENFORCED where the helper is `standard-exempt`: the callers pin in `tools/test_standard_callers.py`. JUDGE otherwise (S-TEXT-1) |
| A3 | `strcmp`, `strlen`, `memcmp`, `memcpy` or a hand-rolled NUL scan in app code | `StrView`/`Span` methods, `String`, `Vec` | JUDGE (S-TEXT-1, S-OWN-2) |
| A4 | a new Ritz API with a `*u8` text parameter, or a pointer + length pair | `StrView` / `Span<T>` | JUDGE; counted by `standard_report.py` (`raw-ptr-param`, `ptr-len-param`) (S-PTR-1, S-PTR-2) |
| A5 | `-> i32` (or `i64`) returning a status, `0`/`-1` or a raw errno | `Result<T, E>` with a named error enum | ENFORCED in the modules pinned under `tools/test_standard_pins/` (`status-return`, `make tools-unit`); JUDGE elsewhere (S-RESULT-1, S-RESULT-2) |
| A6 | an out-parameter (`*T`, `@&T`, `:&`) carrying a result beside a status | return a struct, `Option` or `Result` | ENFORCED in the pinned modules (`out-param`); JUDGE elsewhere (S-RESULT-3) |
| A7 | `!= 0` / `== 0` on a bool, an integer as a condition, `-> i32` for yes/no | `bool` | ENFORCED: the compilers refuse a bool/integer mix and a non-bool condition (S-BOOL-1, S-BOOL-3). A predicate returning `i32`: ENFORCED in the pinned modules (`bool-return`), JUDGE elsewhere (S-BOOL-2) |
| A8 | `null` returned or tested for "nothing here" | `Option<T>` | JUDGE; counted by `standard_report.py` (`null-return`) (S-OPTION-1) |
| A9 | `malloc`/`free` outside an owning type; cleanup repeated before each `return` | an owning type with `Drop`; `defer` | JUDGE; counted (`raw-alloc`) (S-OWN-2, S-OWN-4) |
| A10 | a raw `sys_*` call in app code | the ritzlib wrapper (`fs`, `fd`, `process`, `time`) | ENFORCED where the `sys_*` fn is `standard-exempt`: the callers pin. JUDGE otherwise (S-RESULT-2) |
| A11 | a `switch`-style table. Three shapes: a `match` arm for a case an earlier `return` already handled (a dead arm); one condition re-tested in several checks in a row (`(op == Eq or op == Ne) and ...` three times); `_ =>` giving a real output in a table from an enum to output (`_ => "add i64 "`) | each case is handled in one place; test the shared condition once and nest the checks under it; list every variant, with the ones that have no output giving an error. A `_` that means "none of these" (`false`, `None`, `pass`) is fine | JUDGE (S-MATCH-3) |
| A12 | an array filled one index at a time beside a count (`var argv: [8]StrView`, `argv[0] = ..`, `argc += 1`) and handed on as `span_from_ptr(@argv[0], argc)`; an `[N]T` whose N repeats its literal's length | an array literal: straight into the `[T]` parameter (`run(["-p", m])`), a `let args: [StrView] = [..]` view, or a `let args: []StrView = [..]` array lent as `@args`; a `Vec` for a run that grows | ENFORCED: `make tools-ratchets` pins each project's `span_from_ptr(@x[0], n)` over a local array down-only (`tools/test_standard_callers.py`). A literal's length spelled twice: JUDGE (S-PTR-8) |

## Part B: the change as a whole

| # | Check | Status |
|---|---|---|
| B1 | A new public API has a test that calls it | JUDGE |
| B2 | No new `standard-exempt`, allowlist or `known-failures/` entry without a stated reason | ENFORCED for the form: an exemption without a key and a reason counts as `exempt-malformed` (pinned at 0 in `tools/test_standard_pins/`), and a known failure must cite its AGAST ticket (`tools/known_failures.py`). Whether the reason holds: JUDGE |
| B3 | Pins move down only. A diff that raises a pin is a reject, except a callers pin raised by the commit that newly exempts that API, naming it | ENFORCED upward by the ratchets (`make tools-ratchets`, `make tools-unit`); the pin edit in the diff: JUDGE |
| B4 | No follow-on tickets: the diff finishes its job, adjacent fixes included | JUDGE |
| B5 | No history in the comments. The diff adds no comment that tells the story of a change ("previously", "used to", "now returns", "fixed in"), cites a ticket, a date or a person, keeps a changelog, runs to an essay, or holds commented-out code. The commit message carries all of that, and `git blame` finds it from the line. One exception: a line that is deliberately odd because of an *open* bug names that ticket in one form, opening the comment: `# open #N: <why>` | JUDGE, and CHECKED for tickets: `tools/ticket_refs.py` counts `AGAST #N`, `#NNN`, `(#NNN)` and `ritz-task-N` in comments against per-project pins that only fall (S-DOC-1; the core card's "Comments") |

## Part C: not quite Ritz

Line-level. Each has a one-line fix, and the finding gives it.

| # | Signal | Write instead |
|---|---|---|
| C1 | `&&`, `\|\|`, `!x` | `and`, `or`, `not x` (S-FMT-6) |
| C2 | `x == true`, `x == false`, `if c then true else false` | `x`, `not x`, `c` (S-BOOL-1) |
| C3 | a `var` that is never reassigned; a `var` declared above the point where its value is known | `let`, where the value is known (S-INIT-1) |
| C4 | `var i = 0` / `while i < n` / `i += 1` over a plain range or a collection | `for i in 0..n`, or `for x in xs`. `while` stays for backwards, uneven or scanner loops |
| C5 | a `match` whose `Err` arm only returns the same error (`Err(e) => return Err(e)`) | `let v = f()?` (S-ERR-1). An arm that wraps the error in another type is right |
| C6 | a `match` that is `unwrap_or` (`Some(v) => v`, `None => d`); `is_some()` or `is_err()` tested and then matched or unwrapped | `o.unwrap_or(d)`; the `match` alone |
| C7 | `.unwrap()` outside a test | `match`, `?` or `unwrap_or`: `unwrap` ends the program with no message (S-ERR-3) |
| C8 | `(*p).f`; `x:= T`; `*(s.ptr + i)`; a `StrView` or `Span` passed as `@StrView` | `p.f`; `x: T`; `s.get(i)` or `for b in s`; by value |
| C9 | a number or string that means something, bare in the code, or the same literal twice | a named, typed `const` (S-NAME-3) |
| C10 | an `if`/`else if` chain of `==` on an enum; a ladder of `if`s or arms that differ only in their literals | a `match` (S-MATCH-2); a `const` table |
| C11 | a comment that restates the code, or explains what a better name, a constant, a small function or an enum would make plain; a remark on most lines | delete it; fix the code so it needs none |
| C12 | text built the long way: a `push_str` chain for one message; `string_from(x)`, `.clone()` or `.as_view()` only to pass a value along; `s.find_byte(c) < 0` (never true: it returns `s.len`, so this one is a bug) | `format_into`; pass the view; `>= s.len` or `split_once` |
| C13 | layout and names: an explicit `return` on a function's last line; names against S-NAME-1..5; a line over 100 characters; imports ungrouped; a `pub` item with no doc comment | the tail expression; the convention (S-FMT-3, S-ORG-1, S-DOC-1) |

## Part D: shape

Function and type level. The finding says what the type or signature should
be.

| # | Signal | Build instead |
|---|---|---|
| D1 | the data model lets wrong states exist: an integer `kind` with constants, flag fields that exclude each other, a sentinel in a field (`-1` for "unset"), a tuple read by position, parallel arrays | an `enum` with payloads, an `Option`, a `struct`, one `Vec` of a struct |
| D2 | parameters that don't say what they mean: a `bool` parameter, two or more of one type in a row, more than five, text where a fixed set of values is meant | an `enum`; a named `struct`; an `enum` parsed once at the edge |
| D3 | ownership left to convention: a field or return value that views text or memory with no stated owner; a hand-written `Drop` that drains a `Vec` (a `Vec` drops its elements itself) or a raw copy of an element it still holds; `clone()` to get past the borrow checker; pointers between nodes | the owner named in the comment and kept alive; no `Drop` for the `Vec`'s elements; `@v[i]`, or `pop`/`remove`/`replace` to move one out; a narrower borrow; handles into an arena |
| D4 | an error type that can't be acted on: one catch-all variant, the inner error dropped (`Err(_) => Err(Failed)`), a `bool` for a failure with more than one cause, a library that prints its own errors or ends the program (`sys_exit` outside `main`, S-ERR-3) | one variant per cause, wrapping the inner error; a `describe()` on the type; the caller prints, and only `main` exits |
| D5 | a function with two jobs (parse and emit, decide and do I/O), or over the LARB thresholds (more than 150 lines, nesting six deep, complexity over 30), or one that hands back a result through a field or a global | the split, named; a return value |
| D6 | a free `type_verb(x: @Type)` on a type the module declares; a receiver that claims more than the method does (`@&` on a reader); a raw `self: *T`; a constructor that fills an out-parameter | a method; `self: @T`; a borrow; `Type.new(..) -> Type` (S-IMPL-1, S-IMPL-3) |
| D7 | an abstraction that is not earning its place, or one that is missing: a trait with one implementation and no test fake, a generic used at one type, code that touches a disk or a device with no seam to test it through | the plain struct or function; a small trait with a fake |
| D8 | tests that don't test: nothing asserted about production code, the code under test copied into the test, no test for an error path, expectations derived from the implementation, a fixed `/tmp` path, a hand-rolled `fork`/`pipe` | `.claude/rules/ritz-tests.md` |

## Part E: architecture and doctrine

The whole change. An opinion is expected: say what the structure should be.

| # | Signal | Build instead |
|---|---|---|
| E1 | the wrong home: a private copy of what ritzlib or another project already has (a vector, a string builder, a number formatter, an argument parser, a file reader); general-purpose code inside an application; application logic inside `main` | reuse it, or add it to ritzlib with a test and then use it; a library target; a `main` that only wires (CHECKED: `tools/check_duplicates.py` counts a top-level fn that takes the name or the normalised body of a public ritzlib fn, a body in two or more projects, and a raw `syscallN(` or `asm` outside ritzlib, the kernel and the compiler, against per-project pins in `tools/duplicate_pins.toml` that are the exact counts, so removing a copy lowers its pin in the same commit; a match that is not a copy, such as the kernel's own side of a syscall, goes in `tools/duplicate_exemptions.py` with its reason, never one that is only work to remove; `/ritz-review` lists the ones the diff adds) |
| E2 | layering: a lower layer importing a higher one, a cycle, ritzlib core importing a hosted module (ENFORCED: `tools/ritzlib_layers.py`), phases fused, policy inside mechanism | dependencies point down; parse, transform, emit as separate steps; the decision passed in |
| E3 | a concession to the language: a function renamed to dodge a parser bug, a literal because a constant import "doesn't work", a `c"..."` because only a C-string API exists, a special case for a known-broken pattern | the fix in the compiler or ritzlib, with a test (No Concessions). Say it is a language gap |
| E4 | duplication: a second implementation of a subsystem, or the same six lines three times | one implementation, in the lower layer |
| E5 | ambient state: a module-level `var`, a fixed `MAX_*` table with a count beside it, a field one function writes for another to read | a struct the caller owns; a return value |
| E6 | the wrong representation: values carried as integers or strings through layers and re-interpreted in each; text built in one place to be parsed in another; a C library's API transliterated (`init`/`free`/`get(ctx, out, out_len)`) | parse once into types at the edge; pass the structure; a type with methods, `Drop`, and `Option`/`Result` |
| E7 | generated code edited by hand | the generator or its grammar; regenerate |
| E8 | decomposition: a file past 500 lines that the diff grows (a finding by default past 1,500), a module with two jobs, dead code or a doc the change made false left behind | the split, named (S-ORG-3); delete; update |
| E9 | a ghost left in: a warning, a flaky test, "works for now", a `TODO`; an exemption, a known-failure entry or a pin used to get past a gate | fix it now or track it in AGAST (Ghost Doctrine); see B2, B3 |

## Part F: safety and security

What the compiler does not check. A blocker when input the program doesn't
control can reach it.

| # | Signal | Do instead |
|---|---|---|
| F1 | an index or a length used before it is checked: `a[i]`, `v[i]`, `s.get(i)`, a slice, `pop` on a possibly empty `Vec` | compare with the length first; return `Option`/`Result` |
| F2 | arithmetic on a size from outside that can overflow (which stops the program), wrap (`+%`), truncate (`as`) or go negative | range-check, then compute in `i64`; compare against what is left |
| F3 | no cap on a size, count or nesting depth taken from input, before allocating, looping or recursing | a named `MAX_*` checked first |
| F4 | a secret compared with `eq`, left unwiped, printed, or put in an error | `ct_eq`; `secure_zero` in a `defer` or `Drop`; an error that names the step |
| F5 | unsafe machinery outside its box: a raw pointer, `ptr_read`, a pointer cast, `asm`, volatile or atomic access behind an ordinary signature, or with nothing saying why it is sound | a safe signature around it; the soundness comment; `standard-exempt` with a reason |
| F6 | failing open: an error or an unknown value treated as success; `Err(_) => pass` or a `_ =>` that grants | refuse by default; list the cases |
| F7 | trusting the input's shape: a NUL terminator, no trailing bytes, an integer cast to mean an enum, a path used as given | lengths; reject leftovers; `E.from`; resolve and confine the path |
| F8 | shared state read or written plainly from two threads or CPUs; a check followed by a use of the same shared thing | `atomic_*` or a lock; one operation that does both |

## Part P: performance and efficiency

A should, unless the cost grows with the input or a measurement shows it.

| # | Signal | Do instead |
|---|---|---|
| P1 | an allocation or a copy per item: `string_from`, `clone`, `Vec.slice` or `String.slice` in a loop, or to pass a value along | a view; one buffer reused |
| P2 | an owner returned where a view would do; a large struct copied on each pass | a `StrView` or `[T]` into the caller's data; `@T` |
| P3 | complexity that grows with the input: a scan inside a loop over the same data, repeated concatenation | a `HashMap`, a sort, or one pass |
| P4 | a syscall per byte or per line | build the output, write it once |
| P5 | growth without a capacity when the size is known; temporary strings made to format one | `with_cap`; `format_into` the destination |
| P6 | an "optimisation" with no measurement: `+%` to skip a check, raw pointers for speed, inlining attributes, hand-unrolled code | the clear version, or the number |

## Output

In a terminal, by tier from the top, one line per finding:

```text
[<severity>] <item> <file>:<line>: <what>; <Ritz form>
```

A repeat is one finding listing its lines. After the findings: the `c"`
literals the diff adds and removes, then the verdict. **REJECT** when any
finding is a blocker, with the blockers named. Otherwise **ACCEPT**, with the
count of shoulds and nits left to the author. An item marked JUDGE that you
decided to let through is listed with the reason.

On a pull request each finding is a comment on its line: the severity, the
item, one sentence on what is wrong and why, and the replacement in a code
block. Findings about the whole change, and any on a line the diff does not
show, go in the review's summary. `.claude/skills/ritz-review/` holds the
procedure and the bot.
