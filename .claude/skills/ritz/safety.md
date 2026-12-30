# Safety and security

Review items F1-F8. Spec §7.1, §7.4, §7.5, §7.8, §13.5, §18.

Ritz checks a great deal: moves, borrows, exhaustive `match`, narrowing,
overflow, `bool` conditions. Know exactly what it does **not** check, because
that is where the bugs that reach production are.

## What the compiler does not check

| Not checked | So |
|---|---|
| **Indexes.** `a[i]`, `v[i]`, `span[i]`, `s.get(i)`, `v.get(i)`, `v.pop()` on an empty `Vec` | compare with the length first, and return `Option`/`Result` when it is out of range |
| **Slices** are checked, not handled: `x[lo..hi]` outside `0 <= lo <= hi <= len` stops the program (§3.4), in a kernel a panic | a length or offset from input is compared with the length first, and the bad case is a `Result`; `x.slice(lo, hi)` clamps when a short piece is the right answer |
| **Raw pointers.** `*T` is never checked for null, bounds or lifetime; `@x` held in a `*T` is not a borrow | keep them inside the four places `ownership.md` lists |
| **A view outliving its owner.** A `StrView`/`Span`/reference stored in a field or a global, or carried in an `Option` | the owner is kept alive on purpose and the field's comment says so |
| **A discarded `Result`** | read the call sites you add; put `[[must_use]]` on anything that must be looked at |
| **Enum values read from memory** without a representation type | read the integer, convert with `E.from` |

What stops the program instead of misbehaving, which on input you don't
control is a denial of service you chose: `+ - *` overflow, `/ %` by zero, a
shift by the width or more, `.unwrap()` on `None`/`Err`, `m[k]` on a missing
key, `v.set(i, ..)` out of range, an `endian_read_*` past the end. None of
them is input validation. Validate first, and return an error.

## Input you don't control

Anything from a file, a socket, an argument, the environment, another process
or a device is hostile until it has been checked.

1. **Length before index, every time.** Compare against what is left
   (`n > buf.len - at`), not a sum that can overflow (`at + n > buf.len`).
2. **Cap every size, count and depth that comes from the input** with a named
   constant, before allocating or recursing: `MAX_BODY`, `MAX_NEST`. A length
   field is a request for memory; a nested structure is a request for stack.
3. **Convert at the edge.** A wire byte becomes an `enum` through `E.from`
   (unknown values are a `None` you handle); a number through `parse_i64`
   (`None` for anything but a whole decimal). Never `as` on an untrusted
   integer: it truncates silently.
4. **Parse the whole input** and say what you did with what is left. Trailing
   bytes are an error unless the format says otherwise.
5. **Text has a length.** Never scan for a NUL in data you were handed; never
   assume a `StrView` is terminated.
6. **Fail closed.** When a check can't be completed, the answer is no. A
   `_ =>` that grants, or an `Err(_) => pass` on a security decision, is a
   blocker.
7. **Paths** from outside are joined and resolved lexically
   (`ritzlib.path`, `path_join`) and checked against the directory they must
   stay in, before any file call. To open or create one under that directory,
   `ritzlib.confined`'s `ConfinedRoot` does both: it rejects absolute names,
   `..`, NUL and denied components, then walks the rest with `openat` and
   `O_NOFOLLOW`, so a symlink cannot redirect the write either.

```ritz
import ritzlib.confined
import ritzlib.fd
import ritzlib.result
import ritzlib.strview
import ritzlib.sys

# The file `rel` under `root`, opened for writing. A name that leaves the
# root, or a symlink on the way, is refused before it can be used.
pub fn open_upload(root: StrView, rel: StrView) -> Result<Fd, ConfineError>
    match confined_root_open(root)
        Ok(tree) => tree.create(rel, 420)
        Err(e) => Err(ConfineError.Io(e))
```
8. **Fuzz every parser of untrusted input.** A hand-written parser is where a
   length or an index goes wrong in a way no example input reaches. Declare a
   target beside the package's tests and run it with `rz fuzz <project>
   <target>`: the driver mutates seeded inputs, runs each in an isolated child,
   and writes minimised findings under `fuzz/<target>/crashes/`. `./rz test`
   replays the corpus, so a fixed finding stays fixed. See ritzunit's README,
   "Fuzzing", for the target form and the corpus layout.

```ritz
import ritzlib.ct { ct_eq }
import ritzlib.endian
import ritzlib.memory
import ritzlib.result { Result }
import ritzlib.span { Span }
import ritzlib.strview { StrView }

const HEADER_LEN: i64 = 4
const MAX_BODY: i64 = 65536

pub enum FrameError
    Short                       # fewer bytes than the header, or than it declares
    TooBig(i64)                 # the declared length

# The body of the length-prefixed frame at the start of `buf`: a view into it.
pub fn frame_body(buf: [u8]) -> Result<[u8], FrameError>
    if buf.len < HEADER_LEN
        return Err(FrameError.Short)
    let declared: i64 = endian_read_u32_be(buf, 0) as i64   # u32 into i64: no loss
    if declared > MAX_BODY
        return Err(FrameError.TooBig(declared))
    if declared > buf.len - HEADER_LEN
        return Err(FrameError.Short)
    Ok(buf[HEADER_LEN..(HEADER_LEN + declared)])

# True when the presented token is the expected one. The time taken does not
# depend on where they differ: the attacker's input goes first.
pub fn token_ok(presented: StrView, expected: StrView) -> bool
    ct_eq(presented, expected)

# A tag from a key that is wiped before the function returns.
pub fn tag_of(seed: u8) -> u8
    var key: [32]u8 = [0; 32]
    for i in 0..32
        key[i] = seed +% (i as u8)
    let tag: u8 = key[0] ^ key[31]
    secure_zero(@key[0], 32)        # a plain zeroing loop is deleted as a dead store
    tag

fn main() -> i32
    let wire: [6]u8 = [0, 0, 0, 2, 'o', 'k']
    match frame_body(@wire)
        Ok(body) => if body.len == 2 and token_ok("a", "a") and tag_of(1) == 33 then 0 else 1
        Err(_) => 2
```

## Secrets

- Compare with `ct_eq(attacker_input, secret)` from `ritzlib.ct`, never `eq`,
  `cmp` or a loop that stops at the first difference.
- Wipe with `secure_zero` (`ritzlib.memory`, or `span.secure_zero()`) as soon
  as the secret is no longer needed, on every exit: put it in a `defer` or in
  the `Drop` of the type that holds the key. A plain `= 0` loop or `memzero`
  on a buffer that is never read again is removed by the optimiser.
- Never print, log or put a secret in an error value. An error names the
  step, not the key.
- Don't write your own primitive. `projects/cryptosec` has them; a new one
  needs published test vectors and a constant-time argument.

## Arithmetic that guards memory

A size computed from input decides how much is read, written or allocated, so
its arithmetic is part of the security boundary. Compute it in `i64` from
values you have already range-checked. Don't use `+%`/`*%` on a length (a
wrapped length passes the next check) and don't narrow one with `as`. A
negative `i64` length is as wrong as a huge one: check `< 0` too.

## Unsafe machinery stays in a box

`*T` arithmetic, `ptr_read`, pointer `as` casts, `extern fn`, `asm`,
`volatile_load`/`volatile_store`, the `atomic_*` builtins and `[[naked]]`
are legitimate in an allocator, a syscall or FFI wrapper, the private part
of a type that owns raw memory, and a driver. Each use sits behind a function
or a type whose own signature is safe (`StrView`, `[T]`, `Option`, `Result`),
with a comment saying what makes it sound, and a `standard-exempt` line where
the conformance report counts it. A raw pointer in the signature of an
ordinary `pub fn` is a finding. `.claude/rules/ritz-freestanding.md` has the
kernel-side rules.

## Concurrency

Shared state touched from more than one thread or CPU is read and written
through the `atomic_*` builtins (sequentially consistent) or under a lock,
never plainly. `volatile` is for device registers and orders nothing between
CPUs. A check followed by a use of the same shared thing (a file's existence,
a slot's state) is a race unless one operation does both.
