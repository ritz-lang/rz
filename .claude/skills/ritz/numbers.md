# Integers, casts, bits and loops

Rules: STANDARD.md S-BOOL-1..3, S-INIT-1..2, S-NAME-3. Review items C2-C4,
C9, F1-F2. Spec §3.1, §6.2-6.4, §7.

## The rules that differ from C and Rust

| Fact | Consequence |
|---|---|
| An unannotated integer is `i64` (`let n = 0`, `var i = 0`). | Lengths, indexes and counts are `i64` throughout ritzlib (`len`, `get(idx)`). Use `i64` for them and you never cast. |
| A wide value never narrows by itself. | `let n: i32 = big` is an error. Type the *source* narrowly, or write `big as i32` when you mean to truncate. |
| A literal takes the type of what it meets. | With `m: u32`, `m + 1` is a `u32`. A literal that doesn't fit is an error (`x + 300` with `x: u8`). |
| `+ - *` stop the program on overflow (exit 1, a message naming the operator). So do `/ %` by zero and a shift by the width or more. In every build. | Arithmetic on a value from outside can end the process: check the range first. |
| `+% -% *%` wrap, and `+%= -%= *%=`. | Use them where wrapping is the algorithm: hashes, checksums, PRNGs, sequence numbers. Never to quiet an overflow you did not think about. |
| `ritzlib.int_ops`'s `checked_*` return `Option<T>` and `overflowing_*` return `(T, bool)`. | Ask whether an operation leaves its type instead of stopping the program; the value comes from the wrapping operator and the flag from `+`'s own overflow test. |
| An operation used directly in a wider typed slot runs at the slot's width. | `let big: i64 = m * 1000` with `m: u32` is an `i64` multiply. A cast is not a slot: `(m + 1) as i64` adds at 32 bits first. |
| `as` binds tighter than every binary operator. | `a + b as i64` is `a + (b as i64)`. Write `(a + b) as i64`. |
| Bitwise operators bind looser than `==`. | `x & 1 == 1` is an error. Write `(x & 1) == 1`. |
| `>>` is arithmetic on a signed left operand and logical on an unsigned one. Comparison and `/ %` are unsigned when either side is. | Pick the signedness on purpose; mixed-sign arithmetic is where the bugs are. |
| There is no `%=`, `&=`, `\|=`, `^=`, `<<=`, `>>=`. | `x = x % n`, `flags = flags \| BIT`. |
| A `bool` is not an integer and nothing is truthy. | `n != 0`, `p != null`; `b as i32` when you need the 0 or 1. |
| A float to an integer saturates; NaN is 0. `f32` against `f64` needs an `as` to compare. | No undefined conversions, and no silent precision change. |
| `usize` is `u64` and `isize` is `i64`: the same types. | Don't use them to "document" a size; say `i64`. |

```ritz
import ritzlib.option { Option }

const FNV_OFFSET: u32 = 2166136261
const FNV_PRIME: u32 = 16777619

# FNV-1a. Wrapping is the algorithm, so the operator says so.
pub fn fnv1a(data: [u8]) -> u32
    var h: u32 = FNV_OFFSET
    for b in data
        h = (h ^ (b as u32)) *% FNV_PRIME
    h

# The midpoint of lo..hi without the overflow `(lo + hi) / 2` has.
pub fn midpoint(lo: i64, hi: i64) -> i64
    lo + (hi - lo) / 2

# A field stored as one length byte and then that many bytes, at `at`.
# None when it does not lie inside `buf`. Every index is checked first.
pub fn field_at(buf: [u8], at: i64) -> Option<[u8]>
    if at < 0 or at >= buf.len
        return None
    let n: i64 = buf[at] as i64
    if n > buf.len - at - 1             # compare against what is left: no sum to overflow
        return None
    Some(buf[(at + 1)..(at + 1 + n)])

pub fn is_odd(x: i64) -> bool
    (x & 1) == 1

fn main() -> i32
    let wire: [5]u8 = [3, 'a', 'b', 'c', 9]
    match field_at(@wire, 0)
        Some(f) => if f.len == 3 and midpoint(2, 6) == 4 and is_odd(7) and fnv1a(f) != 0 then 0 else 1
        None => 2
```

## Asking whether an operation overflowed

`+ - *` stop the program on overflow, which is wrong for a value from outside:
you want to promote it, reject it, or retry wide. `ritzlib.int_ops` has
`checked_*` (`Option<T>`) and `overflowing_*` (`(T, bool)`) for every integer
type, so the caller need not widen to i128 or compute the result twice to find
out. It also has `int_min`, `int_max`, `int_clamp` and `int_abs` for every
integer type: don't write a `min_i64` of your own.

```ritz
import ritzlib.option { Option }
import ritzlib.int_ops { checked_add, overflowing_mul }

# A decoded length plus its header, or None when it does not fit an i64.
pub fn add_len(a: i64, b: i64) -> Option<i64>
    checked_add(a, b)

# The wrapped product and whether it wrapped: a checksum must not stop.
pub fn fold(a: u32, b: u32) -> (u32, bool)
    overflowing_mul(a, b)
```

## Choosing a type

- `i64` for anything you count, index or measure.
- A fixed-width type (`u8`, `u16`, `u32`, `u64`) for a field whose width is
  the point: a wire format, a register, a hash state, a struct mirrored from
  an ABI. Convert once, at the edge, and compute in `i64` inside.
- `u8` for a byte; a character literal `'a'` is a `u8`.
- `bool` for yes/no. Never `i32` 0/1, never a `u8` flag.
- An `enum` for one of a few named values; `enum E: u8` when it has a wire
  value (see `types.md`).
- A named `const` for every number that means something: `MAX_PORT`,
  `SAVE_CHUNK`, an exit status, a register offset. A bare `4096` or `0x1F`
  in the middle of a function is a finding unless the line itself says what
  it is. Group related constants; give each its type.

A chain of casts (`x as u64 as i64 as i32`) says the types upstream are
wrong. Fix the declaration that forces it.

## Loops

```ritz body
let xs: [4]i64 = [1, 2, 3, 4]
var total: i64 = 0
for x in xs                     # the elements: arrays, Vec, Span, StrView bytes
    total += x
for i in 0..xs.len              # the indexes; `.len` of an `[N]T` is N (§3.3)
    total += xs[i] * i
for i in 0..=3                  # an inclusive range
    total -= i
var j: i64 = 3
while j >= 0                    # backwards or an uneven step: `while`
    total -= xs[j]
    j -= 2
loop                            # until a `break`
    total += 1
    if total > 0
        break
```

- `var i = 0`, `while i < n`, `i += 1` over a plain range is C. Write `for i
  in 0..n`, or `for x in xs` when the index is only used to fetch the
  element. Keep `while` for a loop that runs backwards, steps unevenly, or
  moves the index itself in the body (a scanner).
- A `for` walks the collection in place: the binding is a copy of each
  element, and a write to the collection in the body is seen. Don't `push` to
  a `Vec` while you hold a reference into it; the borrow check refuses the
  cases it can see (`ownership.md`).
- A range's bounds are evaluated once, before the first pass (§6.3): a body
  that grows or shrinks what `0..v.len()` read needs a `while`.
- A range variable has its bounds' type: `for i in 0..n` with `n: i32` is an
  `i32`.
- No iterator adaptors exist. A type that yields items has a `next(self:
  @&T) -> Option<Item>` method, called in a `loop` with a `match`
  (`projects/ritz/ritzlib/fs.ritz`, `DirIter`).
- `let` unless the binding is reassigned. A `var` that is written once is a
  finding, and so is a `var` declared far above its first use to be filled in
  later: declare it where its value is known.

## Pointer arithmetic, sizes

`sizeof(T)` is a compile-time `i64`. `p + n` on a `*T` steps by whole
elements, and `q - p` is a count of elements. A reference (`@T`, `@&T`) is one
value: arithmetic on it is an error. If you are doing pointer arithmetic
outside an allocator, a syscall wrapper or MMIO, you wanted a `Span` and an
index.
