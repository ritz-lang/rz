# Ritz syntax: what compiles

The short tour, then the compiler's messages and what each one wants. The full
reference is [`LANGUAGE_SPEC.md`](../../../projects/ritz/docs/LANGUAGE_SPEC.md);
read the cited `§` there when this page is not enough. Don't read the whole
spec to write a function.

## One program, most of the syntax

The remark on nearly every line is this page annotating itself. Real code
does not look like that: see "Comments" on the core card.

```ritz
# A file starts with a comment saying what it is for.
import ritzlib.gvec { Vec, vec_new }     # selective import: the names you use
import ritzlib.io
import ritzlib.option { Option }
import ritzlib.strview { StrView }

const MAX_ITEMS: i64 = 1_000             # a const needs its type
var served: i64 = 0                      # a module `var` does too; no call may initialise it

enum Shape                               # a tagged union
    Circle(f64)                          # positional payload
    Rect                                 # named-field payload
        w: f64
        h: f64
    Empty

enum Level: u8                           # fieldless, stored as a u8
    Debug = 0
    Info                                 # 1
    Warn = 4

struct Counter
    n: i64

impl Counter
    pub fn new() -> Counter              # no `self`: called Counter.new()
        Counter { n: 0 }

    pub fn get(self: @Counter) -> i64    # reads
        self.n

    pub fn bump(self: @&Counter)         # changes the caller's Counter
        self.n += 1

fn area(s: Shape) -> f64
    match s                              # every variant, no `_`
        Circle(r) => 3.14159 * r * r
        Rect { w, h } => w * h           # by name; or `Rect(w, h)` by position
        Empty => 0.0

fn level_of(n: u8) -> Level
    match Level.from(n)                  # generated: Option<Level>
        Some(l) => l
        None => Level.Info

fn label(n: i64) -> StrView
    if n == 0 then "none" else "some"    # one-line `if` is an expression

fn sum(xs: [i64]) -> i64                 # `[T]` is `Span<T>`
    var total: i64 = 0
    for x in xs                          # also: arrays, Vec, StrView (bytes)
        total += x
    total                                # the last expression is the value

fn first_big(xs: [i64], floor: i64) -> Option<i64>
    for i in 0..xs.len                   # `0..n` excludes n; `0..=n` includes it
        if xs[i] > floor
            return Some(i)               # `return` only to leave early
    None

pub fn main(args: Span<StrView>) -> i32
    var v = vec_new<i64>()               # an untyped binding gives no type argument: write it
    v.push(3)
    v.push(40)
    var c = Counter.new()
    c.bump()                             # the receiver is lent for you
    let total = sum(@v)                  # an argument is not: `@v` lends, `@&v` lends mutably
    let (lo, hi) = (total - 1, total + 1)
    let which = match first_big(@v, 10)
        Some(i) => i
        None => -1
    print("{label(total)}: {total} in {lo}..{hi}, first big at {which}\n")
    var k: i64 = 10
    while k > 0
        k -= 3
    loop                                 # the endless loop; `while true` works too
        k += 1
        if k > 2
            break
    if area(Shape.Rect { w: 2.0, h: 3.0 }) > 5.0 and level_of(4) == Level.Warn and c.get() == 1
        return 0
    1
```

## The rest, briefly

- **Layout** (§2.2). Four spaces, never a tab. One statement per line; there
  is no `;`. A line that ends in a binary operator (or `and`/`or`/`as`)
  continues on the next, and so does one that ends in the `=` of a binding or
  an assignment, or in `assert c,`, when the next line is indented deeper. No
  block opens on a continuation line, nor inside `(`, `[` or `{`: start a
  multi-line `if` or `match` on the statement's first line (`let t = match n`).
  A one-line `if` breaks only in parentheses. `pass` is the empty statement.

  ```ritz
  const USAGE: StrView =
      "usage: greet [--loud] NAME"

  fn lower(a: i64, b: i64) -> i64
      let lo: i64 = (if a < b then a
                     else b)
      lo
  ```
- **Literals** (§2.6). `42`, `0xFF`, `0b1010`, `1_000_000`, `100u16` (suffix
  lowercase); no octal. `'a'` is a `u8`. `"text"` is a `StrView`. Escapes:
  `\n \t \r \\ \" \' \0 \e \xNN`, and `\{ \}` for a brace.
- **Bindings** (§4). `let` unless it is reassigned, then `var`. No shadowing,
  anywhere in the fn. `let x = 5` is an `i64`. A `var x: T` with no
  initialiser owns nothing yet: prefer a struct literal, whose omitted fields
  are zero.
- **Arrays** (§3.3, §3.4). `[N]T` is an array, `[T]` a span (`Span<T>`).
  `let a: []T = [x, y, z]` takes N from the literal, so the length is written
  once; only a `let`, `var` or `const` with a literal can be `[]T`. An array
  literal goes straight into a `[T]` parameter (`total([1, 2, 3])`) or a
  `let s: [T] = [..]`, which views a copy living as long as `s`; never build
  one by index beside a count and `span_from_ptr(@a[0], n)` (S-PTR-8).
- **Functions** (§5). No return type means no value, and a call to it can't be
  used as one. A function with a return type must produce a value on every
  path: there is no implicit `0`. A named fn is a value: `apply(add, 1, 2)`
  with `f: fn(i32, i32) -> i32`.
- **`if`** (§6.1). The condition is a `bool`. `if` used as a value needs its
  `else`. `else if` chains; no `elif`, no ternary: `if c then a else b`.
- **`match`** (§8). A pattern is an integer, `'c'` (on a `u8`) or `"text"` (on
  a `StrView`) literal; an integer `const`; a variant, bare or qualified, with
  its payload bound to names or `_`; `A | B | C` with no bindings; `_`; or a
  name, which binds everything. A name a pattern binds is immutable, like a
  `let`. An integer or `StrView` scrutinee needs a
  catch-all; an enum and a `bool` do not, and a `_` after every variant is an
  "unreachable arm" error. No guards, no ranges, no nested patterns. An
  inline arm (`P => expr`) takes an expression or a plain `=`; a compound
  assignment or more than one statement goes in a block arm, indented
  under `P =>`.
- **Attributes** (§17), on the line above the item: `[[test]]`,
  `[[test_helper]]`, `[[packed]]`, `[[inline]]`, `[[always_inline]]`,
  `[[noinline]]`, `[[must_use]]`, `[[naked]]`, `[[export]]`, `[[target_os = "linux"]]`,
  `[[target_arch = "x86_64"]]`, `[[callconv = "win64"]]`. Nothing else exists,
  and an unknown one is an error.
- **Modules** (§15). `import a.b` brings in `b`'s `pub` items by their bare
  names; `import a.b { X, y }` also checks the list. Everything is private to
  its file unless `pub`. An `impl T` lives in the file that declares `T`.
  Two `pub` fns of one name are a conflict wherever they are, which is why
  free functions carry a prefix (`string_from`, `vec_new`).
- **Printing** (§2.6). `print("x = {x}\n")`, `eprint(...)` for stderr.
  `{expr}` takes any expression; `{x:?}` is Debug; `{{` prints a brace. The
  width and radix specs (`{x:08x}`) are parsed and refused for now: build the
  text with `string_from_hex` or `push_i64`. A non-literal goes through
  `prints(s)` / `eprints(s)`, except under harland and indium, which take
  `print("{s}")` (text.md, Printing).

## What the compiler says, and what it wants

| Message | Means | Do |
|---|---|---|
| ``Legacy `&T` reference syntax is no longer supported`` / ``Legacy `&x` syntax`` | Rust spelling | `@T`, `@&T`, `@x`, `@&x` |
| `unexpected 'mut'` | `let mut` | `var` |
| ``` `Color::Red`: `::` was removed in RERITZ ``` | path syntax | `Color.Red`, `Type.new()`, a bare imported name |
| ``there is no `module.item` access`` | `io.prints(..)` | `prints(..)` |
| ``if condition must be bool, got an integer: write `x != 0` `` | truthiness | compare explicitly |
| ``cannot use bool as an integer: write `b as i32` `` | a predicate returning `i32` | return `bool` |
| ``a comparison chain runs one way, all `<` / `<=` or all `>` / `>=`: write `and` between the comparisons`` | `a == b == c`, `a < b > c` | `a == b and b == c`; a range check is `lo <= x < hi` |
| `unexpected '='` at `x %= 3` | no such operator | `x = x % 3` |
| `unexpected 'let'` at `if let` | no `if let` | `match` |
| `a compound assignment goes in a block arm: put it on its own line under the arm` | `0 => n += 1` | `0 =>`, then `n += 1` indented under it |
| `closures aren't supported: write a named fn and pass it by name` | `\|x\| ...` | a named fn; state in a struct |
| ``a string literal is a `StrView`; a `*u8` slot takes `c"..."` `` | you called a C-string API | find or add the `StrView` API; don't add the `c` |
| ``a string literal is not a `String`: write `string_from("abc")` `` | implicit allocation | `string_from(..)` |
| ``a StrView is not a `*u8` `` | text passed to a raw API | use the `StrView` API |
| `print() requires a single string literal argument` | `print(s)` | `prints(s)`, or `print("{s}")` |
| ``implicit narrowing: `n` is declared `i32` but its initialiser has type `i64` `` | a wide value in a narrow slot | type the source as the narrow type, or `as` if you mean to truncate |
| `` `300` does not fit in `u8` `` | a literal out of range | fix the literal or the type |
| ``operand of `&` must be an integer, got bool`` | `x & 1 == 1` | `(x & 1) == 1` |
| ``a value doesn't fit a reference slot: write `@x` to borrow it`` | `f(x)` for `x: @T` | `f(@x)` (`f(@&x)` for `@&T`) |
| ``an array literal fits a `[T]` slot only as a call's argument or a `let` or `var`'s value`` | `return [1, 2]`, `s = [..]` or a field `[T]` from a literal: its copy would be gone | bind it with `let a: []T = [..]` where it must live, and pass `@a` |
| ``` `[]T` takes its length from an array literal: only a binding initialised with one can have it ``` | `[]T` as a parameter, field or bare `var` | `[T]` for a parameter, `[N]T` otherwise |
| `` `@x` is shared and doesn't fit an `@&T` or `:&` slot: write `@&x` `` | callee writes | `@&x` |
| `` `@x` doesn't fit a by-value slot: drop the `@` `` | callee takes a value | `f(x)` |
| `a reference or pointer doesn't fit a by-value slot` | `f(r)` with `r: @T` | `f(*r)` to copy the referent |
| ``cannot write through an `@T`: make it `@&T` `` | writing via a read-only borrow | change the parameter to `@&T` |
| ``cannot assign to `let` binding `x`; declare it `var` `` | | `var` |
| ``cannot borrow match binding `c` as mutable; move it into a `var` first`` (or ``assign through``) | `Some(c) => c.n = 1` / `c.bump()`: the binding is a copy, the write would be lost | `var m = c` in the arm, or `var c = match ...` |
| ``use of moved value: `r` `` | a move-only value passed by value, then used | lend it (`@r`), or `r.clone()` if two owners are meant |
| `cannot move out of a reference` | `*r` of a `Drop` type | borrow, or restructure so the owner hands it over |
| ``cannot borrow `x` as mutable - `x` is already borrowed as immutable`` | an `@x` still live | read what you need into a local first, or narrow the borrow's block |
| ``cannot return a reference to local `c`: it ends with the fn`` | dangling | return the value |
| `non-exhaustive match: missing Green, Blue` | | add the arms; not a `_` |
| `unreachable match arm: the arm at line N covers it` | a repeated or dead arm, often `_` after every variant | delete it |
| ``a variant's payload pattern is a name or `_` `` | `Some(Ok(x))`, `Err(E.Bad)` | bind it, then `match` it in the arm |
| `a local can't reuse a name bound earlier in its fn` | shadowing | a new name |
| `a local can't take the name of a const` (or `variant`) | | rename the local |
| ``no method `m` on `T`: declare it in `impl T` `` | a free fn called with `.` | make it a method |
| ``can't infer `T` for `f`: write `f<T>(...)` `` | | `vec_new<i64>()` |
| ``an `if` with no `else` has no value`` | `let x = if c` with one arm | add the `else` |
| `` `pass` has no value`` | `pass` where a value is wanted | write the value |
| ``statement has no effect: the value of `e` is discarded`` | a stray expression | delete it or use it |
| `unreachable code` | statements after a `return` or a diverging `if`/`match` | delete them |
| ``assert is only allowed in [[test]] and [[test_helper]] functions`` | `assert` in library code | check and return a `Result`/`Option` |
| ``result of [[must_use]] fn 'f' is discarded`` | | bind and handle it |
| `Try operator used in function not returning Result type` | `?` in a fn returning something else | return a `Result`, or `match` here |
| `Try operator on a Result used in a function returning a Result with a different error type` | `?` doesn't convert | `match`, wrapping: `Err(e) => Err(Outer.Inner(e))` |
| `` `helper` is private to a.ritz; mark it `pub` `` | | `pub`, only if it is API |
| `` `x` is undefined: it comes from `c`; import it`` | relying on a transitive import | `import c` |
| `` `Foo` is declared in a.ritz: its `impl` must be there`` | | move the impl |
| ``ambiguous enum variant 'B'`` | two enums in scope share it | `S.B` |
| `` `Bounds` is a struct, not a tuple: read its fields`` | `let (a, b) = s` | `s.a`, `s.b` |
| ``a block can't open inside `(` `` | multi-line `match` as an argument | bind it to a `let` |
| ``calling async fn `f` without `await` `` | | `await f()` |
| ``integer overflow in `+` `` at run time, exit 1 | checked arithmetic | widen the type, validate the input, or `+%` if wrapping is the point |

A message not in this table usually quotes the fix. If it doesn't, read the
`§` it names. If the compiler crashes or the message is wrong, that is a
compiler bug: file it in AGAST with the smallest program that shows it. Do
not restructure your code to step around it.
