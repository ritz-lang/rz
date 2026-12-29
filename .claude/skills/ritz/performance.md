# Performance and efficiency

Review items P1-P6. Spec §3.4, §6.3, §7.1, §18. No rule here outranks
correctness or the standard: a faster function that returns `-1` is still a
reject.

Ritz has no garbage collector, no hidden copies of move-only values, no
dynamic dispatch and no runtime format parsing. Idiomatic code is already
fast. What is left to get wrong is allocation, copying and complexity.

## Allocate less

| Instead of | Write | Because |
|---|---|---|
| `string_from(x)` to hand text to a function | pass the `StrView` | a view is two words; a `String` is an allocation and a copy |
| returning a new `String` for a piece of the input | return a `StrView` into the caller's text (`take`, `skip`, `slice`, `trim`) | zero-copy; see `text.md` for what must outlive it |
| a `String` built inside a loop, per item | one `String` outside, `clear()` each pass | one buffer, reused |
| `vec_new<T>()` then `n` pushes when `n` is known | `vec_with_cap<T>(n)` (`string_with_cap(n)`) | no regrowth, no copying while it grows |
| temporary strings concatenated to make a message | `format_into(@&out, "...{a}...{b}")` into the destination | pieces are appended in place, formatted at compile time |
| `v.slice(a, b)` or `s.slice(a, b)` on a `Vec`/`String` to read a part | a `[T]` / `StrView`: `let part: [T] = v[a..b]` | `slice` on an owner copies; in a `Span` slot the same syntax is a view |
| `x.clone()` to get past the borrow checker | restructure the borrow (`ownership.md`) | a clone is an allocation and a second owner |
| a `Box` or `Vec` for a fixed, small amount of data | a local array (`var buf: [4096]u8 = [0; 4096]`) or a plain struct | the stack is free; a big `[0; N]` fill is one `memset` |
| many small objects with one lifetime, each allocated | one `Vec` of them with handles, or an `Arena` | one allocation, one release, better locality |

```ritz
import ritzlib.gvec { Vec, vec_with_cap }
import ritzlib.string { String, string_with_cap }
import ritzlib.strview { StrView }

# The non-empty lines of `text`, as views into it. One allocation, no copies.
pub fn lines_of(text: StrView) -> Vec<StrView>
    var out: Vec<StrView> = vec_with_cap<StrView>(64)
    var rest: StrView = text
    while rest.len > 0
        let nl: i64 = rest.find_byte('\n')       # rest.len when there is none
        let line: StrView = rest.take(nl)
        if line.len > 0
            out.push(line)
        rest = rest.skip(nl + 1)
    out

# One buffer for the whole report, appended in place.
pub fn report(names: [StrView]) -> String
    var out: String = string_with_cap(names.len * 16)
    for i in 0..names.len
        let name: StrView = names[i]
        format_into(@&out, "{i}: {name}\n")
    out

fn main() -> i32
    let lines = lines_of("a\n\nbc\n")
    let text = report(@lines)
    if lines.len == 2 and text.as_view().eq("0: a\n1: bc\n")
        return 0
    1
```

## Copy less

- A struct you only read is passed as `@T` once it is more than a few words.
  `StrView`, `Span<T>`, a handle and a two-field struct are passed by value.
- `for x in xs` binds a copy of each element. For a large element, loop over
  the index and borrow: `let item: @Big = @xs[i]`.
- Return a struct by value. An out-parameter "to avoid the copy" is a
  finding (S-RESULT-3) unless a measurement says the copy matters.

## Do less work

- **Mind the shape of the loop.** A linear search inside a loop is quadratic.
  For a handful of items a scan of a `const` table or a small `Vec` wins; for
  a table that grows with the input use `HashMap<K, V>` or sort once
  (`ritzlib.sort`). Don't re-scan from the start for each item.
- **Batch output.** A syscall per byte or per line dominates everything else.
  Build the output in a `String` or a `Vec<u8>` and write it once
  (`fd.write_all`), or use a `LineBuf` (`ritzlib.fmt.line`). One `print`
  or `println` call is one write (up to 256 bytes); `print_char` in a loop is one per byte.
- **Read whole files, once**: `read_file(path)` gives a `String`; parse views
  out of it.
- **Tables are data.** A `const` array is in read-only memory at no start-up
  cost (`types.md`).
- **Recursion has no tail-call elimination.** A recursive descent over input
  needs a depth limit anyway (`safety.md`); a loop with an explicit stack is
  the alternative for deep structures.
- **Blocking.** A server waits in io_uring through `ritzlib.async`, not in a
  `while` that polls or sleeps.

## Don't "optimise" these

- **Checked arithmetic.** `+%` is not a faster `+`; it is a different
  operation. Use it where wrapping is the meaning (`numbers.md`).
- **Raw pointers.** A `*T` walk in place of a `Span` and an index saves
  nothing the compiler doesn't already do, and loses every check.
- **Inlining.** `[[inline]]`, `[[always_inline]]` and `[[noinline]]` are
  hints for a measured hot path, with the measurement in the commit message.
- **Generics.** Each instance is a copy of the code. A generic function used
  at one type is a plain function with slower builds.

## Measure, then claim

A performance change comes with a number: what was run, on what build profile,
before and after. `bench/` holds the harnesses. "Should be faster" is not a
reason to make code harder to read, and a reviewer will ask for the
measurement. When you can't measure, write the clear version.
