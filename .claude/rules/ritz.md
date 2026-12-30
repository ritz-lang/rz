---
paths:
  - "**/*.ritz"
---

# Ritz: the core card

This loads whenever you read or edit a `.ritz` file. It is the short form of
[`STANDARD.md`](../../projects/ritz/docs/STANDARD.md) (rules, cited `S-*`) and
[`LANGUAGE_SPEC.md`](../../projects/ritz/docs/LANGUAGE_SPEC.md) (cited `§n`).
Those two win over this card; a disagreement is a bug here. Every `ritz` block
in the rule book is compiled by `make -C projects/ritz tools-unit`.

Ritz is not Rust and not C. Code that would be fine in either is usually wrong
here, and most of it does not compile. Two habits to drop first:

- **Don't copy the file next door.** Much of the tree predates the standard
  (`valet`, `squeeze`, `cryptosec`, `harland/kernel`, older `ritzlib` doc
  comments). New lines follow this card whatever surrounds them. The code to
  imitate is `projects/razm/src/` (`expr.ritz`, `insn.ritz`, `parse.ritz`),
  `projects/rld/src/input.ritz` and
  `projects/buddhafinger/src/platform/save.ritz`.
- **Don't work around the language.** If Ritz or ritzlib can't express
  something cleanly, that is the bug: fix it there, with a test, then use it
  (No Concessions). A `c"..."`, a cast or a renamed function that dodges a
  compiler error is a reject at review.

## 1. What you will type wrong

| Habit (Rust / C) | Ritz | Where |
|---|---|---|
| `&x`, `&mut x`, `&T`, `&mut T` | `@x`, `@&x`, `@T`, `@&T` | §3.2 |
| `let mut x` | `var x` (`let` unless it is reassigned) | §4.2 |
| `Color::Red`, `Type::new()`, `io::prints` | `Color.Red`, `Type.new()`, bare `prints`: imports share one flat namespace, there is no `module.item` | §10.2, §15.3 |
| `&&`, `\|\|`, `!x` | `and`, `or`, `not x` | S-FMT-6 |
| `x >= lo && x < hi`; `a == b == c` | `lo <= x < hi`, `x` evaluated once. A chain runs one way: all `<` / `<=` or all `>` / `>=`, never `==` or `!=` | §7.2, S-FMT-7 |
| `if n`, `if p`, `x as bool`, `flag == true` | `if n != 0`, `if p != null`, `if flag`: only a `bool` is a condition | S-BOOL-1 |
| `{ ... }` blocks, `;`, tabs, `//` | indentation (4 spaces), one statement per line, `#` comments | §2.2 |
| `\|x\| x + 1` closures | none: a named `fn` passed by name; captured state goes in a struct | §5.6 |
| `n if n > 0 =>` match guards | none: test inside the arm | §8.1 |
| `Some(Ok(x))`, `Some(0)`, `Err(E.Bad)` patterns | a payload pattern is a name or `_`; `match` the inner value in the arm | §8.2 |
| `if let`, `while let`, iterator chains | `match`; `for x in xs`; a `next() -> Option<T>` method | §6.3 |
| `opt.unwrap()`, `.expect()`, `.map(..)` | `match`, `?`, or `opt.unwrap_or(d)`. `.unwrap()` compiles and kills the process with no message on `None`/`Err`: tests only. The others don't exist | §14 |
| shadowing: `let s = s.trim()` | an error: pick a new name. A local can't reuse a const's, global's or variant's name either | §4.3 |
| `x %= n`, `x \|= m`, `x <<= 1` | only `+= -= *= /=` (and `+%= -%= *%=`): write `x = x % n` | §4.2 |
| `fn m<T>(self, ..)` in an `impl`, `where`, `dyn Trait` | no method generics (write a free generic fn), bounds are `<T: A + B>`, dispatch is static | §9.4, §11.5 |
| `var v = vec_new()`, its type taken from a later `push` | `vec_new<i32>()`, or `var v: Vec<i32> = vec_new()`: a type argument comes from the arguments or from the slot the call fills, never from later use | §4.4 |
| `let s: String = "abc"`, `"abc"` as `char*` | `"abc"` is a `StrView`. Owned: `string_from("abc")`. A `*u8` slot refuses it | §3.5 |
| `s[i]` on a `StrView` | `s.get(i)`, or `for b in s` | §7.8 |
| `println!("{}", x)`, `printf` | `print("{x}\n")`: `{expr}` works only in a literal given to `print`, `eprint`, `println`, `eprintln`, `format_into` | §2.6 |
| integer overflow wraps | `+ - *` stop the program on overflow; wrap on purpose with `+% -% *%` | §7.1 |
| `int` is 32-bit | an unannotated integer is `i64`; narrowing needs `as` | S-INIT-2 |
| `x & 1 == 1` | `(x & 1) == 1`: bitwise operators bind looser than `==` | §7.4 |
| `f(x)` lends `x` | a value never borrows itself: `f(@x)` for `@T`, `f(@&x)` for `@&T`, `*r` to read through one. Only a method receiver (`x.m()`) is lent for you | §13.3 |
| `int main(int argc, char **argv)` | `pub fn main(args: Span<StrView>) -> i32` | §5.7 |
| `var argv: [8]T`, `argv[0] = ..`, `argc += 1`, `span_from_ptr(@argv[0], argc)` | an array literal: `run(["-p", m])` into a `[T]` param, `let s: [T] = [a, b]`, or `let a: []T = [a, b]` (length from the literal) lent as `@a` | §3.3, §3.4, S-PTR-8 |
| `unreachable!()`, `panic!`, a `_` arm that fakes a recovery from a state that can't happen | `_ => unreachable("why")`: stops with `file:line:col: unreachable: why`, fits any arm's type. For broken invariants only; bad input is a `Result` | §19.2 |
| `#[test]`, `assert` anywhere | `[[test]]`; `assert` only in `[[test]]` / `[[test_helper]]` fns | S-ERR-4 |
| `n as Color` | refused: `enum Color: u8` and `Color.from(n)` (an `Option`), or `match n` | §10.4 |

Three things compile and are still wrong: indexing (`a[i]`, `v[i]`,
`s.get(i)`) is **not bounds-checked**, a raw `*T` is not checked for anything,
and an `i64` from outside is whatever the sender wanted. Check before you index.
A slice is checked: `x[lo..hi]` outside `0 <= lo <= hi <= len` stops the
program with `file:line:col` (§3.4), so check a length from outside before you
slice with it. `x.slice(lo, hi)`, the method, clamps instead.

## 2. The six decisions

1. **Text** is a `StrView` when borrowed (every text parameter) and a `String`
   when owned. Bytes are `Span<u8>` (`[u8]`). `c"..."` and NUL-terminated `*u8`
   exist only where a C callee needs the NUL (a syscall path, an `extern fn`),
   inside the ritzlib wrapper for it. No `*_cstr` helpers, no `strlen`
   (S-TEXT-1, S-PTR-2).
2. **Failure** is `Result<T, E>` where `E` is an enum naming each failure.
   **Absence** is `Option<T>`. Propagate with `?`. Never `-1`, `0`, `null`, an
   `i32` status or an out-parameter. A library never ends the program
   (S-RESULT-1..3, S-OPTION-1, S-ERR-1, S-ERR-3).
3. **Parameters** say what the function does: `x: T` reads a small copy or
   takes ownership of a move-only value, `x: @T` reads a struct, `x: @&T`
   changes the caller's, `xs: [T]` / `s: StrView` for a run of elements. A raw
   `*T` only at a syscall, an allocator or inside the type that owns the memory
   (S-PTR-1).
4. **Behaviour** of a type lives in its `impl`, called `x.verb()`. The receiver
   says what happens to `self`: `self: @T` reads, `self: @&T` changes, bare
   `self` consumes or works on a copy. A constructor is `Type.new(..)` /
   `Type.with_<what>(..)`, or a free `type_new()` (S-IMPL-1, S-IMPL-3).
5. **Ownership**: one owner frees, once. A type that owns something implements
   `Drop` and the compiler releases it; any other cleanup is a `defer` on the
   line after the acquire. No `malloc`/`free` outside an owning type, no
   `deinit()` on a binding, never call `drop` yourself (S-OWN-1..4).
6. **Branching** on an enum is a `match` that names every variant. `_` is for
   "none of these" (`false`, `None`, `pass`), never for a real output
   (S-MATCH-1..3).

## 3. The shape of a module

```ritz
# addr: parse a `host:port` listen address.
import ritzlib.option { Option }
import ritzlib.result { Result }
import ritzlib.strview { StrView }

const MAX_PORT: i64 = 65535
const FIRST_UNPRIVILEGED_PORT: i64 = 1024

# Why an address does not parse.
pub enum AddrError
    NoColon
    EmptyHost
    BadPort(StrView)            # the text that is not a port

pub struct Addr
    host: StrView               # a view into the caller's text
    port: i64

impl Addr
    # True for a port only root may bind.
    pub fn is_privileged(self: @Addr) -> bool
        self.port < FIRST_UNPRIVILEGED_PORT

fn parse_port(text: StrView) -> Result<i64, AddrError>
    match text.parse_i64()
        Some(n) => if n < 1 or n > MAX_PORT then Err(AddrError.BadPort(text)) else Ok(n)
        None => Err(AddrError.BadPort(text))

# `host:port` as an Addr. Borrows `text`; allocates nothing.
pub fn parse_addr(text: StrView) -> Result<Addr, AddrError>
    let colon: i64 = text.find_byte(':')     # the index, or text.len when absent
    if colon >= text.len
        return Err(AddrError.NoColon)
    if colon == 0
        return Err(AddrError.EmptyHost)
    let port: i64 = parse_port(text.skip(colon + 1))?
    Ok(Addr { host: text.take(colon), port: port })

[[test]]
fn test_parse_addr_splits_host_and_port() -> i32
    match parse_addr("localhost:8080")
        Ok(a) =>
            assert a.host.eq("localhost"), "host"
            assert a.port == 8080, "port"
            assert not a.is_privileged(), "8080 is unprivileged"
        Err(_) =>
            assert false, "localhost:8080 parses"
    0
```

What to notice: a header comment saying what the module is for; selective
imports, `ritzlib.*` first; named constants instead of bare numbers; an
error enum whose variants carry what the caller needs to report; views into
the caller's text instead of copies; `?` where an error only passes through;
the value of a function as its last expression, `return` only to leave early;
and how few comments there are. In a real package the test lives in
`test/test_addr.ritz`.

## 4. Comments

Idiomatic Ritz explains itself: names, types, enums and small functions say
what the code does. A comment is for what the code cannot say.

- **Question the code before you comment it.** If something needs a comment
  to be understood, fix that first: rename it, name the constant, extract the
  function, turn the flag into an enum. A comment that explains confusing
  code leaves the code confusing.
- **Write**: the module's header (what it is for); a doc comment on each
  `pub` item (what it promises, what it returns on each path, who owns what);
  a short note on *why*, an invariant, a unit, an order of operations that
  matters, or what must outlive what; a few words beside a field or variant.
- **Don't write**: what the next line plainly does; a remark on most lines;
  the story of how the code got here ("previously", "used to", "now
  returns", "fixed in"); ticket numbers, dates or names; a changelog; a
  design essay (that is a design doc, linked once from the header);
  commented-out code.
- **History lives in git.** The commit message says what changed and why and
  names the ticket; `git blame` and `git log -L` give the lineage of any
  line. A comment that repeats it is clutter the day it lands and wrong soon
  after. The one ticket a comment may name is an *open* one behind a
  deliberate oddity, so the reader knows when the oddity can go. It takes one
  fixed form, which opens the comment: `# open #N: <why>`. A job lists them
  (`projects/ritz/tools/ticket_refs.py --open`) to check each is still open;
  every other ticket reference in a comment counts against the project's pin
  (`ticket_ref_pins.toml`, run by `./rz test`), a ceiling that only falls.

If deleting a comment loses nothing a reader needs, delete it. A diff that
litters code with history is rejected at review (REVIEW.md B5).

## 5. Before you say it is done

1. `./rz build <project>` and `./rz test <project>` from the workspace root,
   and read the output: a warning is a bug (Ghost Doctrine).
2. A test that fails without your change, written first.
3. `/ritz-review` on your diff, then fix what it finds and keep going.
4. No new `c"`, no raised pin, no new `standard-exempt` or `known-failures/`
   entry without a real reason, no TODO left for a follow-on ticket, no
   comment that tells the change's story.

## 6. The rule book: open a page before you need it

Read the page (one `Read` call) when the left column describes what you are
about to do. They are short, and each one is compiled.

| You are about to... | Read |
|---|---|
| write syntax you are not sure of, or the compiler refused something | `.claude/skills/ritz/syntax.md` |
| take, build, slice, parse, compare or print text or bytes | `.claude/skills/ritz/text.md` |
| write a function that can fail or can find nothing; design an error type | `.claude/skills/ritz/errors.md` |
| pass, return, store or release a value; fix a move or borrow error; touch a raw pointer | `.claude/skills/ritz/ownership.md` |
| declare a struct, enum, trait or generic; write a `match` or a lookup table | `.claude/skills/ritz/types.md` |
| do arithmetic, casts, bit operations, sizes or index math; write a loop | `.claude/skills/ritz/numbers.md` |
| add a module, a `pub` API or a project; decide where code lives; restructure | `.claude/skills/ritz/design.md` |
| write a parser, a hot loop, or anything that allocates per item | `.claude/skills/ritz/performance.md` |
| handle input you don't control, lengths from a wire, secrets, `asm`, MMIO | `.claude/skills/ritz/safety.md` |
| write `async fn` or `await` | `.claude/skills/ritz/async.md` |
| write a test (auto-loads in test files) | `.claude/rules/ritz-tests.md` |
| change `projects/ritz/ritzlib` (auto-loads there) | `.claude/rules/ritzlib.md` |
| work in `harland`, a kernel or a freestanding target (auto-loads there) | `.claude/rules/ritz-freestanding.md` |

When a page and the compiler disagree, the compiler is right about what
compiles and the standard is right about what is idiomatic: read the cited
`§` of the spec, then fix the page in the same commit.
