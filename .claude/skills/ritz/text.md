# Text and bytes

Rules: STANDARD.md S-TEXT-1, S-PTR-2, S-PTR-5. Review items A1-A4. Spec §2.6,
§3.5.

## Which type

| You have | Type | Notes |
|---|---|---|
| text you only read (every text parameter) | `StrView` | `{ ptr, len }`, a copy type: pass it by value, never `@StrView` |
| text you built or must keep | `String` | owns its buffer, move-only, freed when its owner's scope ends |
| bytes that are not text | `Span<u8>`, written `[u8]` | a `"..."` literal fits a `[u8]` slot directly |
| a `char *` for a C callee | `*u8`, `c"..."` | only inside the ritzlib wrapper for that callee |

A `"..."` literal is a `StrView` in every slot. It never becomes a `String`
(write `string_from("abc")`: an allocation should be visible) and never a
`*u8`. If the compiler tells you a `*u8` slot wants `c"..."`, you have found a
C-shaped API: use its `StrView` form, or add one to ritzlib with a test. The
`c` is not the fix.

A field is a `StrView` when the text it views outlives the struct, and the
comment on the field says what that text is. Otherwise it is a `String`.

## What `StrView` gives you

| Want | Write |
|---|---|
| length, emptiness | `s.len` (field) or `s.len()`, `s.is_empty()` |
| a byte | `s.get(i)` (unchecked: `i` must be in `0..s.len`), or `for b in s` |
| equality, order | `a.eq(b)`, `a.cmp(b)` (an `Ordering`) |
| prefix, suffix, substring | `s.starts_with(p)`, `s.ends_with(p)`, `s.contains(n)` |
| where something is | `s.find(n)`, `s.rfind(n)`, `s.find_byte(c)`: the index, or **`s.len` when absent**. Test `i < s.len`, never `i < 0` |
| a piece | `s.take(n)`, `s.skip(n)`, `s.slice(a, b)`: views, clamped to the text, no copy |
| two halves | `s.split_once('=')`: an `Option<SplitPair>` with `.before` and `.after`, the delimiter in neither |
| trimmed | `s.trim()`, `s.trim_start()`, `s.trim_end()` |
| a number | `parse_int<T>(s, radix)`: a `Result<T, ParseIntError>` for any integer type; `s.parse_i64()` when the reason doesn't matter; `s.split_digits()` to scan one off the front |
| a byte's class, case or digit value | `ritzlib.ascii`: `ascii_is_digit(b)`, `ascii_is_space(b)`, `ascii_to_lower(b)`, `ascii_hex_value(b)`, `ascii_hex_digit(v, upper)`; never a private `is_digit` |
| a keyword | `match s` with `"get" => ...` arms and a `_` |
| its bytes | `s.as_bytes()`, a `[u8]` over the same memory |

`String` has the same reading methods (`s.starts_with("x")`, `s.eq("x")`),
`s.as_view()` to pass it on as a `StrView`, and `s.clone()` when you really
want a second owner.

```ritz
import ritzlib.option { Option }
import ritzlib.strview { StrView }

pub struct KeyValue
    key: StrView                # views into the line that was parsed
    value: StrView

# `key = value`, each side trimmed. None when the line has no `=`.
pub fn parse_pair(line: StrView) -> Option<KeyValue>
    match line.split_once('=')
        Some(p) => Some(KeyValue { key: p.before.trim(), value: p.after.trim() })
        None => None

pub fn is_comment(line: StrView) -> bool
    line.trim_start().starts_with("#")

pub fn count_byte(s: StrView, want: u8) -> i64
    var n: i64 = 0
    for b in s
        if b == want
            n += 1
    n

fn verb_code(word: StrView) -> i32
    match word
        "get" => 1
        "put" => 2
        _ => 0

fn main() -> i32
    match parse_pair(" port = 8080 ")
        Some(kv) =>
            if kv.key.eq("port") and kv.value.parse_i64().unwrap_or(0) == 8080
                return verb_code("put") - 2 + (count_byte("a,b", ',') as i32) - 1
            1
        None => 2
```

## Building text

Build into one `String`. `format_into` appends a literal with `{expr}`
placeholders, exactly as `print` prints it, with no intermediate strings.

```ritz
import ritzlib.string { String, string_new, string_with_cap }
import ritzlib.strview { StrView }

# "a, b, c" from the parts.
pub fn join(parts: [StrView], sep: StrView) -> String
    var out: String = string_new()
    for i in 0..parts.len
        if i > 0
            out.push_str(sep)
        out.push_str(parts[i])
    out

# One allocation, sized up front, for a line the caller prints or logs.
pub fn describe(name: StrView, line: i64, why: StrView) -> String
    var out: String = string_with_cap(64)
    format_into(@&out, "{name}:{line}: {why}")
    out

fn main() -> i32
    var parts: [3]StrView = ["a", "b", "c"]
    let joined = join(@parts, ", ")
    let msg = describe("razm", 12, "unknown mnemonic")
    if joined.as_view().eq("a, b, c") and msg.as_view().eq("razm:12: unknown mnemonic")
        return 0
    1
```

Use `format_into` when the text has two or more pieces; a chain of `push_str`
calls building one message is the same thing spelled badly. `push_i64(n)`,
`string_from_i64(n)` and `string_from_hex(n)` cover numbers where a
placeholder can't. Hand-rolled digit loops and fixed `[32]u8` scratch buffers
for formatting are C: ritzlib already has the formatter.

## Printing

`print("...{x}...")` and `eprint` (stderr) format at compile time and allocate
nothing. Errors and diagnostics go to `eprint`. A value that is already a
`StrView` prints with `prints(s)`, or inside a literal as `{s}`; a `String` as
`{s.as_view()}`. With `ritzlib.errno` imported a print is a
`Result<(), Errno>`: use `?` when a failed write should stop the function,
as it should for a tool whose output is its product.

Printed text is buffered: written at each newline on a terminal, when 4096
bytes are held on a file or a pipe. ritzlib writes it out at every exit, fork,
spawn, stdin read, wait, stderr write and direct write to fd 1, so don't
sprinkle `stdout_flush()`. Call it (`ritzlib.io`) when the write's failure matters
before the program ends. Once a program forks, or spawns a child that runs
beside it, both write each line as it ends, so processes sharing fd 1 keep
their lines whole and in the order they take turns. A service calls
`stdout_line_buffered()` first in `main`, so a crash can't take its last
lines and each log line is one write; `stdout_raw()` holds nothing.

Under `projects/harland` and `projects/indium`, write `print("{s}")`, never
`prints(s)`: `projects/ritz/tools/test_harland_indium_print.py` refuses
ritzlib.io's legacy printers there, because on Harland `print` lowers to an
inline formatter and a raw write with no ritzlib import.

## At a C boundary

The wrapper takes a `StrView` and makes the NUL-terminated copy itself, so no
caller ever sees a `*u8`:

```ritz
import ritzlib.string { String, string_from }
import ritzlib.strview { StrView }

extern fn strlen(s: *u8) -> i64            # the C side: no length, needs the NUL

# The length C sees. The only `*u8` is inside this function.
pub fn c_len(text: StrView) -> i64
    var owned: String = string_from(text)  # a copy with a terminator
    strlen(owned.as_ptr())

fn main() -> i32
    (c_len("hello") - 5) as i32
```

A view is not NUL-terminated (only a view of a whole literal happens to be),
so `s.ptr` handed to a C callee reads past the end. Copy first, as above.

## A view does not keep its text alive

The compiler follows a view within one function, and refuses to return one of
that function's own `String` (`ownership.md`). It doesn't see a view a callee or
a struct behind a pointer keeps. Two rules keep those true:

- Return a `StrView` only when it views something the **caller** gave you or
  a literal. If you built the text, return the `String`.
- When a structure hands out views of text it made, it owns that text for as
  long as the views live, and says so. `projects/razm/src/parse.ritz` does
  this with `TextPool`: `keep(text: String) -> StrView` moves the string into
  a pool the parse result owns.

## Not Ritz

| Instead of | Write |
|---|---|
| `fn f(s: *u8, len: i64)` | `fn f(s: StrView)`, or `fn f(bytes: [u8])` for binary |
| `c"usage: ..."` passed to anything written in Ritz | `"usage: ..."` |
| `strlen`, `strcmp`, `memcmp`, `*_cstr(..)` | `s.len`, `a.eq(b)`, `a.cmp(b)`, the `StrView` method |
| `while i < s.len` with `*(s.ptr + i)` | `for b in s`, or `s.get(i)` when you need the index |
| `if s.find_byte(':') < 0` | `if s.find_byte(':') >= s.len`, or `s.split_once(':')` and match it |
| `var buf: [256]u8` filled by hand, then a `(ptr, len)` pair | a `String`, or a `[u8]` over the buffer |
| `text.as_view().eq(other.as_view())` on two `String`s | `text.eq_string(@other)` |
| comparing one byte at a time to recognise a keyword | `match word` with string patterns, or a `const` table of `StrView` |
| `string_from(a)` only to pass it to a `StrView` parameter | pass `a` |
