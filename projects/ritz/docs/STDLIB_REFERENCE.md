# Ritzlib Standard Library Reference

The Ritz Standard Library (ritzlib) provides essential functionality for Ritz programs. Unlike traditional standard libraries that wrap libc, ritzlib interfaces directly with the Linux kernel through syscalls, resulting in smaller binaries and eliminating C runtime dependencies.

**Status**: covers ritzlib as it stands on **2026-09-03**, after the RERITZ syntax
migration. Every fenced ` ```ritz ` block below is compiled against the real
ritzlib by `tools/check_doc_examples.py` on every build, and the signatures in
the tables were checked against `ritzlib/*.ritz` on that date. If an example
here stops compiling, the build fails.

**Reference syntax reminder** (RERITZ): `@x` takes an immutable reference (the
old `&x` is rejected with a migration diagnostic), `@T` is an immutable
reference *type* and `@&T` a mutable one (the old `&T` / `&mut T`), `var` is a
mutable binding and `let` an immutable one, and a bare `"text"` literal is a
`StrView`, not a `*u8` — use `c"text"` where a C string is wanted.

---

## Philosophy

**No libc, No Dependencies**

Ritzlib is built on three core principles:

1. **Direct Syscalls**: All system interaction goes through Linux syscalls, with no libc dependency. This means Ritz binaries are truly standalone.

2. **Plain Data, No Runtime**: `String`, `Vec<T>` and `HashMapI64` are ordinary structs over memory from `ritzlib.memory`; their functions compile to direct code, with no garbage collector, reference counting or runtime type information behind them.

3. **Explicit Resource Management**: Resources are managed through the `Drop` trait for automatic cleanup, or explicit `*_drop()` functions for manual control.

**Target Platform**: Linux x86-64 (kernel 5.1+ for io_uring features)

### Core and hosted

ritzlib has two layers (AGAST #4119). The **core** (`str`, `strview`, `span`,
`option`, `result`, `cmp`, `gvec`, `deque`, `arena`, `bump`, `btree`, `string`,
`hashmap`, `indexmap`, `sha256`, `siphash`, `crc32`, `memory`, and `fmt.digits`, `drop` and
`hash`, which they use) builds for a freestanding target, such as a kernel
with no syscalls: no core module imports a module outside the core, so
`ritzlib.sys` is never in its import closure. Everything else (`sys`, `io`,
`fs`, `net`, `uring`, `process`, `os.env`, ...) is **hosted**. The list lives
in `tools/ritzlib_layers.py`, whose check (`make tools-unit`) fails when a
core module imports a hosted one.

Inside the core, the **bare** modules (`strview`, `option`, `cmp`, `fmt.digits`,
`path_norm`, `cpu`)
import only each other, so they reach no allocator: a target with no heap at
all, such as harland's UEFI loader, imports them (AGAST #4601). The same check
fails when a bare module imports one that is not bare.

### Three tiers of a hosted program

Core, bare and hosted say what a module may import. The three tiers
below are a different cut: who may call what once a program
is hosted on Linux or native on Harland
([`POSIX_PERSONALITY.md`](../../harland/docs/POSIX_PERSONALITY.md) §5.2).

| Tier | Modules | Who imports it |
|---|---|---|
| Portable API | `ritzlib.fs`, `io`, `process`, `time`, `net`, `random`, `path`, and the other modules with the same signatures on every target | applications |
| Platform backend | `ritzlib.sys` and the `[[target_os]]` code behind the portable API. Linux numbers on Linux, the Harland ABI on Harland | ritzlib only |
| Platform-only extras | `ritzlib.harland.*` (capabilities, channels, jobs, shared memory, VM) and `ritzlib.linux.*` (byte-range locks), each gated by `[[target_os]]` | programs that are deliberately not portable |

Application code does not call `syscall0`..`syscall6` or `__syscall0`..`__syscall6`, and it does not name a raw `SYS_*` constant from `ritzlib/sys.ritz`. Nor does it write `asm`: `ritzlib.cpu` holds the instructions a program needs (the TSC, CPUID, `pause`, the optimisation barriers). The checks are `tools/test_raw_syscall.py`, collected by `make tools-unit`, and `tools/check_duplicates.py`'s raw-syscall kind. A new caller fails by path. The exceptions, each with its reason, are `tools/raw_allowlist.py`, which only shrinks.

The core reaches the platform only through four hooks it declares
`extern fn`:

| Hook | Signature | Used by |
|------|-----------|---------|
| `ritz_platform_page_map` | `fn(len: i64) -> *u8` | `memory`'s default page source |
| `ritz_platform_page_unmap` | `fn(p: *u8, len: i64) -> i32` | `memory`'s default page source |
| `ritz_platform_fatal` | `fn(msg: *u8, len: i64, status: i32)` | `hashmap`'s missing key (status 101) |
| `ritz_platform_random_key` | `fn(dest: *u8, len: i64) -> i64` | `hashmap`'s map seed (the OS CSPRNG) |

`ritzlib.sys` defines them (anonymous mmap; `msg` and a newline on stderr, then
exit; getrandom). Every hosted `_start` (`runtime/ritz_start*.ll`, and the one
ritz0 or ritz1 emits) also carries weak copies, so a program that imports only
core modules links without sys. A freestanding program defines all four
itself.

---

## Table of Contents

1. [Core Types](#core-types)
   - [option](#option) - Optional values
   - [result](#result) - Error handling
   - [int_ops](#int_ops) - Checked and overflowing integer arithmetic; min, max, clamp, abs; parse_int
   - [drop](#drop) - Automatic cleanup trait
   - [hash](#hash) - Hashing utilities
   - [crc32](#crc32) - CRC-32 and CRC-32C checksums
   - [sha256](#sha256) - SHA-256 (FIPS 180-4) over bytes, as a digest or hex text
2. [Memory Management](#memory-management)
   - [ptr](#ptr) - Taking a value out of raw memory
   - [bump](#bump) - `BumpArena`: values and slices that end together
   - [memory](#memory) - Allocators (Heap, malloc/free)
   - [box](#box) - Heap-allocated single values
   - [secret_bytes](#secret_bytes) - Owned bytes zeroed before their memory is freed
   - [rc](#rc) - Single-threaded shared ownership (`Rc<T>`, `Weak<T>`)
3. [Collections](#collections)
   - [gvec](#gvec) - Generic dynamic array (`Vec<T>`)
   - [bitset](#bitset) - Growable 64-bit word bit set with rank and iteration
   - [deque](#deque) - Growable ring buffer (`VecDeque<T>`)
   - [arena](#arena) - Typed slab addressed by generational handles
   - [string](#string) - Owned UTF-8 strings
   - [hashmap](#hashmap) - Hash map for i64 keys
   - [intern](#intern) - Interned strings: `Symbol` and `Interner`
   - [indexmap](#indexmap) - Insertion-ordered hash map (`IndexMap<K, V>`)
   - [sort](#sort) - Stable in-place sorts: by `Ord`, or by a comparison and its state
   - [heap](#heap) - Binary heap priority queue (`BinaryHeap<T: Ord>`)
   - [btree](#btree) - Ordered map and set (`BTreeMap<K, V>`, `BTreeSet<K>`)
   - [diff](#diff) - Line diff: edit scripts and unified output
   - [children](#children) - `Children<C>`: a value that takes child values one at a time
   - [span](#span) - Non-owning memory views
4. [String Utilities](#string-utilities)
   - [strview](#strview) - Borrowed string views (`StrView`)
   - [str](#str) - The libc memory symbols
   - [ascii](#ascii) - ASCII byte classes, case mapping and digit values
   - [path_norm](#path_norm) - Lexical path normalisation into a buffer
   - [fmt.digits](#fmtdigits) - Integer-to-text digit routines
   - [fmt.fill](#fmtfill) - `format_into` a caller's buffer, no heap
   - [fmt](#fmt) - Writer, Display / Debug, format specs
   - [ct](#ct) - Constant-time comparison of secrets
   - [buf](#buf) - Buffer and parsing utilities
5. [System Interface](#system-interface)
   - [harland.abi](#harlandabi) - Native syscall numbers and the records that cross the boundary
   - [harland.stat](#harlandstat) - The Harland file record
   - [harland.syscall_table](#harlandsyscall_table) - Each native syscall's name and argument kinds
   - [sys](#sys) - Raw syscall wrappers
   - [cpu](#cpu) - x86_64 instructions: TSC, CPUID, XCR0, pause, optimisation barriers
   - [cap](#cap) - Capability handles and channel endpoints (Harland)
   - [shm](#shm) - Anonymous shared memory as a grantable capability (Harland)
   - [filepager](#filepager) - Memory objects: a file's pages, mapped by programs and filled by a pager (Harland)
   - [block](#block) - The storage volume's cipher key (Harland)
   - [profiler](#profiler) - Sample a process's CPU time with the kernel's profiler (Harland)
   - [trace](#trace) - Trace one process's syscalls (Harland)
   - [Program entry](#program-entry) - `_start` and the `main` signatures
6. [I/O Operations](#io-operations)
   - [io](#io) - Console I/O
   - [random](#random) - The OS CSPRNG (`getrandom`)
   - [rand](#rand) - Seedable pseudo-random generators
   - [fs](#fs) - Filesystem operations
   - [fs.walk](#fswalk) - Recursive, sorted directory walk
   - [fs.copy](#fscopy) - Copying a directory tree
   - [fs.atomic](#fsatomic) - LockFile and crash-safe whole-file replacement
   - [config](#config) - Configuration files: `/run/etc` over `/var/etc` over `/etc`
   - [fd](#fd) - Owned file descriptors, pipes
   - [iovec](#iovec) - Vectored I/O for scatter/gather writes
7. [Networking](#networking)
   - [net_addr](#net_addr) - IPv4, IPv6, IP and socket address value types
   - [net](#net) - TCP/IP socket operations
   - [netif](#netif) - The IPv4 addresses on this host's network interfaces
   - [async_net](#async_net) - TCP accept, send and receive through an io_uring
   - [url](#url) - RFC 3986 references: parse, resolve, normalise
8. [Async Runtime](#async-runtime)
   - [async.runtime](#asyncruntime) - Tasks on one thread, waiting on fds, deadlines and each other
   - [async.queue](#asyncqueue) - A queue between tasks
   - [async.boxed](#asyncboxed) - An async fn's future on the heap, for a field, a `Vec` or recursion
   - [async.tasks](#asynctasks) - Multi-task executor
   - [async.blocking_fs](#asyncblocking_fs) - Blocking file calls behind `async fn`
   - [uring](#uring) - io_uring bindings
9. [Process Management](#process-management)
   - [process](#process) - Subprocess spawning
   - [command](#command) - Start a program with its stdio from your fds (Linux and Harland)
   - [pager](#pager) - Send stdout through a pager program (Linux)
   - [tty](#tty) - Terminal detection and the colour policy
   - [term](#term) - Terminal attributes and size
   - [termsession](#termsession) - Raw mode, keys and escape output
   - [term_palette](#term_palette) - The terminal colours every Ritz terminal draws with
   - [timedread](#timedread) - A read that gives up after a timeout
   - [console_hold](#console_hold) - Read the text console alone, unechoed, for a password prompt (Harland)
   - [input](#input) - Input device records and pointer events (Harland)
   - [argspec](#argspec) - Argument parsing
   - [os.env](#osenv) - Environment variables
   - [os.user](#osuser) - The user id (Linux and Harland)
   - [os.power](#ospower) - Restart the machine (Harland)
   - [os.uname](#osuname) - The running kernel's names (Linux)
10. [Mathematics](#mathematics)
    - [math.bits](#mathbits) - Float bits, classification, `scalbn`, `sqrt`
    - [math.f32](#mathf32) - f32 rounding, min, max and clamp for layout math
    - [math.f64](#mathf64) - f64 min and max
    - [math.exp](#mathexp) - exp, log and expm1 family for `f64`
    - [math.pow](#mathpow) - `pow(x, y)` = x^y
    - [math.trig](#mathtrig) - sin, cos, tan, their inverses, atan2
    - [math.hyperbolic](#mathhyperbolic) - sinh, cosh, tanh, asinh, acosh, atanh
11. [Utilities](#utilities)
    - [timer](#timer) - High-precision timing
    - [instant](#instant) - Monotonic clock, time that cannot be set back
    - [math.round](#mathround) - f64 rounding, decomposition and exact operations
    - [time](#time) - Duration, sleep, wall clock
    - [tz](#tz) - IANA time zones: TZif files, POSIX rules, local time
    - [json](#json) - JSON parsing
    - [toml](#toml) - TOML parsing and deterministic writing
    - [regex](#regex) - Regular expressions, linear time
    - [glob](#glob) - Shell-style path patterns (`**/*.ritz`) and git wildmatch
    - [shlex](#shlex) - POSIX shell word splitting and quoting
    - [plain_text](#plain_text) - Text from outside, safe on a terminal or in a log
    - [utf8](#utf8) - Decoding and encoding UTF-8 one code point at a time
    - [suggest](#suggest) - Edit distance and closest-match suggestions
    - [unicode](#unicode) - Character properties: category, identifiers, case, digits
    - [unicode_normalization](#unicode_normalization) - NFC, NFD, NFKC and NFKD normalization
    - [unicode.grapheme](#unicodegrapheme) - Extended grapheme clusters (UAX #29)
    - [unicode.width](#unicodewidth) - Terminal cell widths from East_Asian_Width
    - [utf16](#utf16) - UTF-16 code units, lone surrogates, and WTF-8
    - [elf](#elf) - ELF binary parsing
    - [endian](#endian) - Big- and little-endian integers in a byte buffer
    - [byte_reader](#byte_reader) - Read fields off the front of a byte run, each checked
    - [snapshot](#snapshot) - Tagged state snapshot: header, records and fields
    - [snapshot_record](#snapshot_record) - Records of a snapshot, by a table of their fields
    - [snapshot_schema](#snapshot_schema) - Whether one build can read another's snapshot
    - [base64](#base64) - RFC 4648 base64, standard and URL-safe
    - [hex](#hex) - Hexadecimal encode and decode
    - [testlib](#testlib) - Test helpers: files, fixtures, captured runs
    - [testing](#testing) - Removed; use `assert`

---

## Core Types

### option

**Module**: `ritzlib.option`

Represents a value that may or may not be present.

```ritz
enum Option<T>
    None
    Some(T)
```

`None` is declared first, so zeroed memory (a global with no initialiser,
or an Option field of one) reads as `None` (LANGUAGE_SPEC §4.3, §10.1).

**Functions**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `option_is_some` | `fn<T>(opt: *Option<T>) -> i32` | Returns 1 if Some, 0 if None |
| `option_is_none` | `fn<T>(opt: *Option<T>) -> i32` | Returns 1 if None, 0 if Some |
| `option_unwrap_or` | `fn<T>(opt: *Option<T>, default: T) -> T` | Returns value or default, an ordinary argument: evaluated either way |

**Methods**: `o.is_some()` and `o.is_none()` read the Option; `o.unwrap_or(default)`
takes it and returns its value, or `default`, which is evaluated only on `None`
(LANGUAGE_SPEC §14.1).

**Example**:
```ritz
import ritzlib.option
import ritzlib.gvec

fn find_first(items: @Vec<i32>, target: i32) -> Option<i32>
    var i: i64 = 0
    while i < items.len()
        if items.get(i) == target
            return Some(i as i32)
        i += 1
    return None
```

`Vec`'s accessors are methods, so their element type comes from the receiver:
`items.len()`, `items.get(i)` (AGAST #4537).

---

### result

**Module**: `ritzlib.result`

Represents either a success value or an error value. Essential for error handling.

```ritz
enum Result<T, E>
    Ok(T)
    Err(E)
```

**Methods** (`impl<T, E> Result<T, E>`, AGAST #4445):

| Method | Signature | Description |
|--------|-----------|-------------|
| `r.is_ok()` | `fn() -> bool` | Whether it is `Ok` |
| `r.is_err()` | `fn() -> bool` | Whether it is `Err` |
| `r.unwrap_or(default)` | `fn(self, default: T) -> T` | Takes `r`: the `Ok` value, or `default`, evaluated lazily: only on `Err`, not as an ordinary by-value argument |
| `r.ok()` | `fn(self) -> Option<T>` | Takes `r`: the `Ok` value as an Option, the error dropped |
| `r.err()` | `fn(self) -> Option<E>` | Takes `r`: the `Err` value as an Option, the `Ok` value dropped |

`unwrap_or`, `ok` and `err` take the Result, so a move-only value leaves it
once, owned by the caller: `let v = load().unwrap_or(vec_new<u8>())`.

**Example**:
```ritz
import ritzlib.int_ops { ParseIntError, parse_int }
import ritzlib.result { Result }
import ritzlib.strview { StrView }

# Why a count did not read.
enum CountError
    NotANumber(ParseIntError)
    Negative(i64)

# A count of items: a whole decimal number, not below zero.
fn parse_count(s: StrView) -> Result<i64, CountError>
    match parse_int<i64>(s, 10)
        Ok(n) => if n < 0 then Err(CountError.Negative(n)) else Ok(n)
        Err(e) => Err(CountError.NotANumber(e))
```

---

### int_ops

**Module**: `ritzlib.int_ops`

Checked and overflowing arithmetic on every integer type: `checked_*` return
`Option<T>` where the trapping operator would stop the program, and
`overflowing_add` / `overflowing_sub` / `overflowing_mul` return `(T, bool)`.
Both operands are the same `T`. Division by zero and a signed minimum over
-1 give `None`; so does a shift count outside `0..bits-1`. `int_min`,
`int_max`, `int_clamp` and `int_abs` are the same for every integer type, so
a package needs no `min_i64` / `clamp_u8` of its own.

| Function | Signature | Description |
|----------|-----------|-------------|
| `checked_add` | `fn<T>(a: T, b: T) -> Option<T>` | The sum, or None on overflow |
| `checked_sub` | `fn<T>(a: T, b: T) -> Option<T>` | The difference, or None on overflow |
| `checked_mul` | `fn<T>(a: T, b: T) -> Option<T>` | The product, or None on overflow |
| `checked_div` | `fn<T>(a: T, b: T) -> Option<T>` | The quotient, or None on zero / MIN over -1 |
| `div_floor` | `fn<T>(a: T, b: T) -> T` | `a / b` rounded toward minus infinity; stops where `/` does |
| `checked_rem` | `fn<T>(a: T, b: T) -> Option<T>` | The remainder, or None on zero / MIN over -1 |
| `checked_neg` | `fn<T>(a: T) -> Option<T>` | The negation, or None when it leaves T |
| `checked_shl` | `fn<T>(a: T, n: i64) -> Option<T>` | `a << n`, or None for a count outside `0..bits-1` |
| `checked_shr` | `fn<T>(a: T, n: i64) -> Option<T>` | `a >> n`, or None for a count outside `0..bits-1` |
| `overflowing_add` | `fn<T>(a: T, b: T) -> (T, bool)` | The wrapped sum and whether it wrapped |
| `overflowing_sub` | `fn<T>(a: T, b: T) -> (T, bool)` | The wrapped difference and whether it wrapped |
| `overflowing_mul` | `fn<T>(a: T, b: T) -> (T, bool)` | The wrapped product and whether it wrapped |
| `int_min` | `fn<T>(a: T, b: T) -> T` | The smaller of the two |
| `int_max` | `fn<T>(a: T, b: T) -> T` | The larger of the two |
| `int_clamp` | `fn<T>(x: T, lo: T, hi: T) -> T` | `x` held to `lo..=hi`; `lo` when `lo > hi` |
| `int_abs` | `fn<T>(a: T) -> T` | `\|a\|`; like `-a`, stops the program on a signed minimum |
| `checked_abs` | `fn<T>(a: T) -> Option<T>` | `\|a\|`, or None for a signed minimum |

**Example**:
```ritz
import ritzlib.option { Option }
import ritzlib.int_ops { checked_add, int_clamp, overflowing_mul }

# A volume held to 0..=100, whatever the caller asked for.
fn volume(asked: i32) -> i32
    int_clamp(asked, 0, 100)

# The sum as an i64, or None when it leaves u16.
fn widened(a: u16, b: u16) -> Option<i64>
    match checked_add(a, b)
        Some(sum) => Some(sum as i64)
        None => None

# The wrapped product and whether it wrapped: a checksum must not stop.
fn fold(a: u32, b: u32) -> (u32, bool)
    overflowing_mul(a, b)
```

**Integer parsing** (a free generic fn: a method can't be generic; `StrView.parse_i64` is `parse_int<i64>(s, 10)`):

| Function | Signature | Description |
|----------|-----------|-------------|
| `parse_int` | `fn<T>(text: StrView, radix: i64) -> Result<T, ParseIntError>` | The whole of `text` as a `T` in `radix` 2..36: an optional `+`/`-`, then digits of either case. No white space, no `0x` prefix |

`ParseIntError` names each failure: `NoDigits` (empty, or a bare sign),
`InvalidDigit(i64)` (the offset of the first byte that is no digit of the
radix; a `-` for an unsigned `T` is one, at 0), `Overflow` (outside `T`) and
`InvalidRadix(i64)`. `e.message()` names one in words, without its payload
(`invalid digit`), and allocates nothing.

```ritz
import ritzlib.int_ops { ParseIntError, parse_int }
import ritzlib.result { Result }
import ritzlib.strview { StrView }

# A TCP port written in hex, as a u16; `Overflow` past 0xffff.
fn hex_port(text: StrView) -> Result<u16, ParseIntError>
    parse_int<u16>(text, 16)
```

---

### drop

**Module**: `ritzlib.drop`

The Drop trait enables automatic cleanup when values go out of scope.

```ritz
trait Drop
    fn drop(self: @&Self)
```

Note: `ritzlib/drop.ritz` holds this declaration as a comment, not live code.
The `impl Drop for T` blocks in `box.ritz`, `hashmap.ritz` and `buf.ritz` are
live, as are `String`'s and `Vec<T>`'s. A `Vec<T>` drops its elements too
(see [gvec](#gvec)).

The rules are in LANGUAGE_SPEC §13. In short, a type that implements `Drop`,
or contains a field that does, is move-only, and every other type copies. The
compiler calls `drop` on each binding that still owns such a value:
- at the end of its block;
- before `return`;
- on `break`/`continue`, for bindings declared inside the loop;
- before assigning a new value to the binding.

Drops run in reverse declaration order (LIFO). A moved-from binding is not
dropped. Don't call `drop` yourself.

ritz0 (AGAST #2157) and ritz1 (AGAST #2158) don't implement all of this yet.
`ritz0/test_ownership_free_count.py` lists each compiler's gaps.

---

### hash

**Module**: `ritzlib.hash`

The keyed `Hash` trait, and the unkeyed FNV-1a functions.

`Hash` implementations hash through keyed SipHash-1-3 (`ritzlib.siphash`): the
`seed` is the map's secret word, so keys chosen by an attacker cannot be
placed in one bucket. A map of trusted integer keys that wants the cheaper
unkeyed hash uses `HashMapI64`, which hashes with FNV-1a.

**Constants**:
- FNV offset basis: 14695981039346656037
- FNV prime: 1099511628211

**Functions**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `fnv1a_init` | `fn() -> u64` | Initialize hash state |
| `fnv1a_byte` | `fn(h: u64, b: u8) -> u64` | Hash a single byte |
| `fnv1a_i32` | `fn(h: u64, val: i32) -> u64` | Hash an i32 into state |
| `fnv1a_i64` | `fn(h: u64, val: i64) -> u64` | Hash an i64 into state |
| `fnv1a_u64` | `fn(h: u64, val: u64) -> u64` | Hash a u64 into state |
| `hash_i32` | `fn(val: i32) -> u64` | Standalone hash for i32 |
| `hash_i64` | `fn(val: i64) -> u64` | Standalone hash for i64 |
| `hash_u64` | `fn(val: u64) -> u64` | Standalone hash for u64 |

**Traits**: what `HashMap<K, V>` needs of `K` (LANGUAGE_SPEC §11.5). `StrView`
implements both, here in the traits' file (LARB R65).

```ritz
trait Hash
    fn hash(self: @Self, seed: u64) -> u64

trait Eq
    fn equals(self: @Self, other: @Self) -> bool
```

`hash` takes the map's seed and must mix it into the key's bytes; an
implementation that ignores it gives an attacker a hash he can compute
offline. `StrView`'s and `i64`'s feed their bytes to `siphash13_seeded`.

`Eq`'s method is `equals`, not `eq`: a type has one method per name, and
`StrView` already has a by-value `s.eq(t)`. A primitive can implement either
now, but only in the trait's file (LARB R36's revisit, #4294). This file is
that file, so it carries `impl Hash for i64` and `impl Eq for i64`, and
`HashMap<i64, V>` is legal.

Two functions take any `Eq` type:

| Function | Signature | Description |
|----------|-----------|-------------|
| `contains_equal` | `fn<T: Eq>(items: [T], want: @T) -> bool` | Whether `items` holds one equal to `want`; a `Vec` passes as `span_from_vec(@v)` |
| `option_equals` | `fn<T: Eq>(a: @Option<T>, b: @Option<T>) -> bool` | Both absent, or both present with equal values |

### siphash

**Module**: `ritzlib.siphash`

SipHash, the keyed 64-bit hash a map uses for attacker-chosen keys.
`siphash13_seeded` derives its 128-bit key from one seed word, which is what a
map stores; `siphash13` and `siphash24` take the key halves directly.

| Function | Signature | Description |
|----------|-----------|-------------|
| `siphash13` | `fn(k0: u64, k1: u64, data: [u8]) -> u64` | SipHash-1-3 under the 128-bit key |
| `siphash24` | `fn(k0: u64, k1: u64, data: [u8]) -> u64` | SipHash-2-4, the variant the paper's vectors use |
| `siphash13_seeded` | `fn(seed: u64, data: [u8]) -> u64` | SipHash-1-3 under a key derived from one seed word |

```ritz
import ritzlib.siphash

fn main() -> i32
    var msg: [3]u8 = ['a', 'b', 'c']
    let mac: u64 = siphash13_seeded(0x5208, @msg)
    (mac != 0) as i32
```

### crc32

**Module**: `ritzlib.crc32`

CRC-32 (IEEE 802.3) and CRC-32C (Castagnoli), the two reflected 32-bit
checksums gzip, zip and pack indexes write. Each is a streaming hasher
(`new`, `update`, `finish`) and a one-shot function; `combine` folds the CRCs
of two runs into the CRC of their concatenation. A CRC-32 run of 64 bytes or
more folds 16 bytes per carry-less multiply (PCLMULQDQ) when the CPU has it;
the rest, and CRC-32C, use slice-by-eight tables. Nothing here imports a
hosted module.

| Function | Signature | Description |
|----------|-----------|-------------|
| `crc32` | `fn(bytes: [u8]) -> u32` | CRC-32 of the bytes (gzip, zip, pack index) |
| `crc32c` | `fn(bytes: [u8]) -> u32` | CRC-32C (Castagnoli) of the bytes |
| `combine` | `fn(crc_a: u32, crc_b: u32, len_b: i64) -> u32` | CRC of `a ++ b` from the two CRCs and `len_b` |

| Method | Signature | Description |
|--------|-----------|-------------|
| `v.new()` | `fn() -> Crc32` / `Crc32c` | A hasher with no bytes fed; its finish is 0 |
| `v.update(...)` | `fn(self: @&T, bytes: [u8])` | Feed the next bytes; any split gives the same finish |
| `v.finish()` | `fn(self: @T) -> u32` | The checksum of everything fed so far |

```ritz
import ritzlib.crc32

fn main() -> i32
    var msg: [9]u8 = ['1', '2', '3', '4', '5', '6', '7', '8', '9']
    let whole: u32 = crc32(@msg)
    var hasher: Crc32 = Crc32.new()
    hasher.update(@msg)
    if whole == 0xCBF43926 and hasher.finish() == whole then 0 else 1
```

### sha256

**Module**: `ritzlib.sha256`

SHA-256 (FIPS 180-4), the digest a content manifest, a build cache key, an
interface signature, a TLS transcript or an HMAC is checked against: the
workspace's one SHA-256. `Sha256` hashes a message fed in pieces;
`sha256_digest` returns the 32 bytes of one in hand, `sha256_hex` the 64
lowercase digits `sha256sum` writes. No branch or table index depends on the
message bytes, and `Sha256` is plain data a caller can wipe.

| Function | Signature | Description |
|----------|-----------|-------------|
| `sha256_digest` | `fn(bytes: [u8]) -> [32]u8` | The digest, most significant byte first |
| `sha256_hex` | `fn(text: StrView) -> String` | The digest of the text's bytes as 64 hex digits |

| Method | Signature | Description |
|--------|-----------|-------------|
| `Sha256.new()` | `fn() -> Sha256` | A hasher with nothing fed; it uses the CPU's SHA instructions when it has them |
| `Sha256.portable()` | `fn() -> Sha256` | The same, using no optional CPU instruction |
| `h.update(...)` | `fn(self: @&Sha256, bytes: [u8])` | Feed the next bytes; any split gives the same digest |
| `h.finish()` | `fn(self: @Sha256) -> [32]u8` | The digest so far; pads a copy, so `h` may be fed more |

```ritz
import ritzlib.sha256
import ritzlib.string { String }

fn main() -> i32
    let hex: String = sha256_hex("abc")
    var h: Sha256 = Sha256.new()
    h.update("ab".as_bytes())
    h.update("c".as_bytes())
    let digest: [32]u8 = h.finish()
    if hex.eq("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad") and digest[0] == 0xba
        return 0
    1
```

---

## Memory Management

### ptr

**Module**: `ritzlib.ptr`

`*p` of a move-only value is an error (LANGUAGE_SPEC §13.2), so code that keeps
values in raw memory reads them with `ptr_read`.

```ritz
import ritzlib.ptr

fn main() -> i32
    var n: i32 = 3
    ptr_read<i32>(@n)
```

`ptr_read<T>(p: *T) -> T` is a bitwise read. The caller owns the result, and the
memory at `p` no longer holds a value: reading it again or dropping it is a
double drop.

`replace_value<T>(slot: @&T, value: T) -> T` puts `value` in `slot` and returns
what it held. It is how a move-only value leaves a field reached through a
reference, which `let old = self.field` refuses. Nothing is dropped.

```ritz
import ritzlib.option { Option }
import ritzlib.ptr { replace_value }
import ritzlib.string { String }

struct Named
    name: String
    before: Option<String>

# Rename, keeping the old name.
fn rename(n: @&Named, name: String)
    n.before = Some(replace_value(@&n.name, name))
```

### bump

**Module**: `ritzlib.bump`

A `BumpArena` is one mapping from which values and slices are bumped, and which
ends them all at once: for a compiler's AST, a parser, a request. It maps from
`ritzlib.memory`'s page source.

**Functions**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `arena_new` | `fn(size: i64) -> Option<BumpArena>` | An arena of `size` bytes; `None` when it can't be mapped |
| `arena_make<T>` | `fn(a: @&BumpArena, value: T) -> Option<@&T>` | `value` moved into the arena and lent back; `None` when full. The arena never runs `T`'s drop |
| `arena_slice<T>` | `fn(a: @&BumpArena, count: i64) -> Option<[T]>` | `count` zeroed `T`s, 8-byte aligned; `None` when they don't fit or `count` is negative |

**Methods** (`impl BumpArena`):

| Method | Signature | Description |
|--------|-----------|-------------|
| `a.reset()` | `fn()` | Reset arena (free all, keep memory) |
| `a.destroy()` | `fn()` | Free underlying memory |
| `a.used()` | `fn() -> i64` | Get current usage |
| `a.remaining()` | `fn() -> i64` | Get remaining capacity |
| `a.allocator()` | `fn() -> Allocator` | A `memory` [`Allocator`](#allocator) that bumps from `a`; `free` gives nothing back until `reset` or `destroy` |

What `arena_make` and `arena_slice` lend is valid until `reset` or `destroy`.

```ritz
import ritzlib.bump
import ritzlib.option { Option }

struct Point
    x: i64
    y: i64

fn sum_of_ones(count: i64) -> Option<i64>
    var a: BumpArena = arena_new(65536)?
    defer a.destroy()
    let total: @&Point = arena_make(@&a, Point { x: 0, y: 0 })?
    let ones: [i64] = arena_slice<i64>(@&a, count)?
    ones.fill(1)
    for n in ones
        total.x += n
    Some(total.x)
```

### memory

**Module**: `ritzlib.memory`

Provides allocation primitives: the page source, the process heap, a jemalloc-style malloc/free and the `Allocator` a collection can be built on. `BumpArena` is [`bump`](#bump)'s.

#### Process Heap (Simple)

Simple mmap-based heap for when you need per-allocation free.

| Function | Signature | Description |
|----------|-----------|-------------|
| `heap_alloc` | `fn(size: i64) -> *u8` | Allocate from heap |
| `heap_free` | `fn(ptr: *u8, size: i64)` | Free (requires size) |
| `heap_realloc` | `fn(ptr: *u8, old_size: i64, new_size: i64) -> *u8` | Reallocate |

#### jemalloc-style Allocator

Proper malloc/free with size classes (no need to track sizes when freeing).

**Size Classes**:
- Class 0: 16 bytes usable
- Class 1: 32 bytes usable
- Class 2: 64 bytes usable
- Class 3: 128 bytes usable
- Class 4: 256 bytes usable
- Class 5: 512 bytes usable
- Class 6: 1024 bytes usable
- Class 7: 2048 bytes usable
- Class 8+: Direct mmap

| Function | Signature | Description |
|----------|-----------|-------------|
| `malloc` | `fn(size: i64) -> *u8` | Allocate size bytes |
| `free` | `fn(ptr: *u8)` | Free pointer (no size needed) |
| `realloc` | `fn(ptr: *u8, new_size: i64) -> *u8` | Reallocate to new size |
| `calloc` | `fn(count: i64, size: i64) -> *u8` | Allocate and zero-initialize; null if `count * size` overflows |
| `malloc_count` | `fn() -> u64` | Blocks `malloc` has handed out in this process, `calloc`'s and a moving `realloc`'s included; a refused request, `free` and other `Allocator`s leave it alone |
| `free_count` | `fn() -> u64` | Blocks `free` has given back to the global heap in this process, a moving `realloc`'s old block included; `free(null)` and other `Allocator`s leave it alone. `malloc_count() - free_count()` is the live block count |
| `out_of_memory_hook_set` | `fn(hook: fn(i64))` | Call `hook(size)` whenever `malloc` (`realloc` and `calloc` too) is about to return null because the page source refused it; the hook ends the program or returns, and `malloc` then returns null. Not armed while it runs |
| `out_of_memory_hook_clear` | `fn()` | Remove the hook: a refused `malloc` returns null and calls nothing |
| `heap_use_hook_set` | `fn(hook: fn())` | Call `hook()` at the start of every `malloc` and `free` of the global heap (`realloc` and `calloc` through those), before the heap is touched; `malloc(0)`, `free(null)` and other `Allocator`s' blocks do not call it. A kernel that gives the heap to one CPU checks the caller here |
| `heap_use_hook_clear` | `fn()` | Remove the hook: `malloc` and `free` call nothing |

A program whose callers cannot report a null (a `Vec`'s grow, `heap e`)
names the failure instead, before the null is used:

```ritz
import ritzlib.memory
import ritzlib.sys

const OUT_OF_MEMORY: i32 = 70

fn out_of_memory(size: i64)
    let why: StrView = "error: out of memory\n"
    let _: i64 = sys_write(2, why.ptr, why.len)
    sys_exit(OUT_OF_MEMORY)

pub fn main() -> i32
    out_of_memory_hook_set(out_of_memory)
    0
```

A test that a stretch of code allocates nothing reads `malloc_count` on each
side of it:

```ritz
import ritzlib.memory

fn sum(xs: [i64]) -> i64
    var total: i64 = 0
    for x in xs
        total += x
    total

fn allocates_nothing() -> bool
    let xs: [3]i64 = [1, 2, 3]
    let before: u64 = malloc_count()
    let _ = sum(@xs)
    malloc_count() == before
```

A test that a stretch of code frees everything it allocates, on every path,
reads both counts on each side of it:

```ritz
import ritzlib.memory
import ritzlib.string

fn greet(name: StrView) -> i64
    var s: String = string_from("hello, ")
    s.push_str(name)
    s.len()

fn leaks_nothing() -> bool
    let mallocs: u64 = malloc_count()
    let frees: u64 = free_count()
    let _ = greet("world")
    malloc_count() - mallocs == free_count() - frees
```

#### Page Source

Every allocator above gets its pages from one page source and returns them
there. The default is the platform hooks `ritz_platform_page_map` /
`ritz_platform_page_unmap` (see [Core and hosted](#core-and-hosted)): anonymous
mmap on a hosted target. A kernel, which has no mmap, defines the hooks over its
frame allocator or installs a source, and a test can install one that fails. `map(len)` returns `len` zeroed
read-write bytes, or a value `mmap_failed` accepts (null or `-errno`); every
allocator then returns null.

```ritz
import ritzlib.memory

fn no_pages(len: i64) -> *u8
    return -12 as *u8          # -ENOMEM

fn give_back(p: *u8, len: i64) -> i32
    return 0

fn main() -> i32
    var src: PageSource = PageSource { map: no_pages, unmap: give_back }
    let prev: PageSource = src.set()
    let p: *u8 = malloc(8192)  # null: the source had no pages
    prev.set()
    if p == null
        return 0
    return 1
```

| Method | Signature | Description |
|--------|-----------|-------------|
| `src.set()` | `fn() -> PageSource` | Install `src`; returns the source it replaces |

| Function | Signature | Description |
|----------|-----------|-------------|
| `page_source_get` | `fn() -> PageSource` | The installed source (the platform hooks until set) |
| `mmap_failed` | `fn(p: *u8) -> bool` | True for null and `-errno` (any `p <= 0`) |

Install a source before the first allocation, or restore the previous one
before anything allocated under it is freed. To give one subsystem its own
pages instead, build its collections on `h.allocator()` or `src.allocator()`
(below): those blocks go back to their own source whatever is installed.

On Linux, `ritzlib.sys`'s hooks keep a freed mapping of up to
`FREED_MAPPING_PAGES_MAX` (32) pages mapped, up to `FREED_MAPPINGS_BYTES_MAX`
(8 MiB) in all, and hand it to the next map of as many pages, zeroed again: a
program that frees and allocates blocks of a few pages in turn does not fault
in fresh pages for each. Harland's hooks keep nothing, since a Harland
process's pages come from the kernel's heap, and nor does a kernel's own
source. The cache is a `FreedMappings` (`ritzlib.sys`, Linux only).

| Method / function | Signature | Description |
|-------------------|-----------|-------------|
| `freed_mappings_new` | `fn() -> FreedMappings` | An empty cache |
| `c.take(len)` | `fn(len: i64) -> Option<Span<u8>>` | A kept mapping of as many whole pages as `len` spans, zeroed; `None` when none is kept |
| `c.keep(run)` | `fn(run: Span<u8>) -> bool` | Keep the mapped run of pages; `false` (the caller unmaps it) when not page-aligned or over either limit |
| `c.kept_bytes()` | `fn() -> i64` | The bytes kept |
| `freed_mappings_bytes` | `fn() -> i64` | The bytes `ritzlib.sys`'s hooks keep (Linux only) |

#### Allocator

`malloc`/`free`/`realloc` are one global heap. An `Allocator` is any other
memory source (an Arena, a subsystem's own pages, a kernel heap) that a `Vec`,
`String` or `HashMap` can be built on (AGAST #4120). It has the shape
goliath's allocator had (AGAST #1881) plus a `ctx`, and goliath now uses it:

```text
pub struct Allocator
    ctx: *u8                       # the allocator's state
    alloc: fn(*u8, i64) -> *u8     # alloc(ctx, len): len bytes, 8-aligned, or null
    free: fn(*u8, *u8, i64) -> i32 # free(ctx, p, len): what one alloc(ctx, len) returned
```

```ritz
import ritzlib.bump
import ritzlib.gvec
import ritzlib.memory
import ritzlib.option { Option }

# The Vec's drop at the end of this function returns its block to `a`; only
# then is the arena safe to destroy (a Vec owns its buffer, AGAST #2159).
fn use_arena_vec(a: *Allocator) -> i64
    var v: Vec<i64> = vec_new_in<i64>(a)    # every grow comes from the arena
    v.push(7)
    v.get(0)

fn arena_vec() -> Option<i64>
    var ar: BumpArena = arena_new(65536)?
    defer ar.destroy()
    var a: Allocator = ar.allocator()
    Some(use_arena_vec(@a))
```

`a.malloc(n)` takes `n + 16` bytes from `a`, and the block's header names
`a` as its owner. Plain `free` and `realloc` read that header, so collection
code is unchanged and a block never goes back to the wrong allocator. A null
owner is the global heap. The `Allocator` must stay at its address while any
block it handed out is live, because the header points at it.

| Function | Signature | Description |
|----------|-----------|-------------|
| `allocator_of` | `fn(p: *u8) -> *Allocator` | `p`'s owner; null for the global heap and for null |
| `global_allocator_clear` | `fn()` | Stop serving `malloc` from the global allocator: the bins serve it again. Its blocks still go back to it when freed |

| Method | Signature | Description |
|--------|-----------|-------------|
| `a.malloc(size)` | `fn(size: i64) -> *u8` | `size` bytes owned by `a` (null `a`: `malloc`) |
| `a.calloc(count, size)` | `fn(count: i64, size: i64) -> *u8` | `count * size` zeroed bytes owned by `a`; null on overflow or a negative (null `a`: `calloc`) |
| `a.make_global()` | `fn()` | Serve every `malloc` (`calloc`, `realloc`, `heap e`) from `a`, replacing any global allocator before; its blocks name `a`, so `free` routes them back. A block the bins gave out earlier still goes back to the bins: install before anything allocates, and before a second thread of control can call `malloc`. A kernel whose CPUs share `malloc` installs its own heap here. A refusal calls the out-of-memory hook. With none installed, `malloc` costs what it did |
| `src.allocator()` | `fn() -> Allocator` | Each block its own whole-page mapping from `src`, unmapped there |
| `h.init(src)` | `fn(src: PageSource)` | Fill `h` as a size-class heap whose slabs and large blocks map from `src` |
| `h.allocator()` | `fn() -> Allocator` | Small blocks from `h`'s 64 KiB slabs, freed into its bins; over 2 KiB, its own mapping |
| `h.destroy()` | `fn()` | Unmap every slab and live large block of `h` to its source; `h` is empty again |

A `Heap` (AGAST #4326) is the global heap's size classes over a source of its
own: `src.allocator()` costs a page per block, `h.allocator()` packs small
blocks into slabs. The global heap is itself a `Heap` that follows the
installed source. The `Heap` must stay at its address while its allocator or
any block from it is live, and `h.destroy()` frees every block at once:

```ritz
import ritzlib.memory
import ritzlib.gvec

fn use_heap_vec(a: *Allocator) -> i64
    var v: Vec<u8> = vec_new_in<u8>(a)         # a slab block, not a page
    v.push(7)
    v.get(0) as i64                            # drop returns it to h's bins

fn heap_vec() -> i64
    var h: Heap
    h.init(page_source_get())           # keeps this source
    var a: Allocator = h.allocator()
    let x: i64 = use_heap_vec(@a)
    h.destroy()                           # every slab back to the source
    x
```

The collections' `_in` constructors take one: `vec_new_in` / `vec_with_cap_in` /
`vec_zeroed_in`
(`ritzlib.gvec`), `string_new_in` / `string_with_cap_in` (`ritzlib.string`) and
`hashmap_new_in` / `hashmap_with_cap_in` and `hashmap_i64_new_in` /
`hashmap_i64_with_cap_in` (`ritzlib.hashmap`), whose grows build the bigger
table in the same allocator, and `box_new_in` (`ritzlib.box`). An empty Vec remembers nothing, so
`vec_new_in` reserves 8 elements. A slice or clone, and a push after a drop,
use the global heap.

The `heap e` expression (see [heap](#heap)) allocates with this `malloc`, so a
module using it needs `ritzlib.memory` loaded, imported directly or not. ritz1
lowers `heap e` to `__heap_new(e)`, a generic `fn<T>(value: T) -> *T` here;
it is the compiler's, not for direct use.

**Utility**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `memzero` | `fn(dst: *u8, n: i64)` | Zero n bytes at dst. Outside ritzlib, use `s.zero()` on a `Span` |
| `secure_zero` | `fn(dst: *u8, n: i64)` | Zero n bytes at dst with volatile stores the optimiser cannot remove; use it to wipe secrets (LANGUAGE_SPEC §18.4). Outside ritzlib, use `key.secure_zero()` on a `Span` |

#### mapping

**Module**: `ritzlib.mapping`

`import ritzlib.mapping`: anonymous memory as a `Result`, the typed layer
over `sys_mmap` / `sys_munmap` (which return `-errno` in a pointer and an
`i32`). The `Ok` is a `MappedMemory` that owns the pages: dropping it unmaps
them, so no caller unmaps by hand. Its `.bytes()` is a borrowed view that
must not outlive it.

| Function | Signature | Description |
|----------|-----------|-------------|
| `mmap_anon` | `fn(len: i64) -> Result<MappedMemory, Errno>` | `len` zeroed, private, read-write bytes; `Err(Inval)` for `len <= 0`, the kernel's errno otherwise |
| `mmap_anon_shared` | `fn(len: i64) -> Result<MappedMemory, Errno>` | `len` zeroed, read-write bytes shared with processes forked after the call (a child's store is the parent's); `Err(Inval)` for `len <= 0`. Linux only |

| Method | Signature | Description |
|--------|-----------|-------------|
| `m.bytes()` | `fn() -> Span<u8>` | The mapped bytes, a view that must not outlive `m` |
| `m.len()` | `fn() -> i64` | How many bytes are mapped |
| `m.release(start, end)` | `fn(start: i64, end: i64) -> Result<(), Errno>` | Give back the memory of the whole pages inside bytes `[start, end)` (the last page counts as whole; the range is clamped to the mapping). On Linux a page given back reads from its file again when next touched, or as zero if anonymous; Harland gives nothing back. `Err` from madvise(2) |
| `MappedMemory.of_file` | `fn(fd: i32, len: i64, access: FileAccess) -> Result<MappedMemory, Errno>` | The first `len` bytes of the file behind `fd`, mapped `FileAccess.ReadPrivate` or `FileAccess.ReadWriteShared`; `Err(Inval)` for `len <= 0`, `BadF` for a closed fd, `Acces` for an fd without the mode `access` needs. Linux only. Takes the descriptor's number so `ritzlib.mapping` imports no `ritzlib.fd`; programs call `ritzlib.file_mapping`'s `map_read` / `map_shared`, which take an `@Fd` and give a `MappedFile` |
| `protect_pages` | `fn(start: i64, len: i64, access: PageAccess) -> Result<(), Errno>` | Set the pages `[start, start + len)` to `PageAccess.NoAccess`, `Read`, `ReadWrite` or `ReadExec` (an `enum: i32` of mprotect(2)'s prot bits: 0, 1, 3, 5); they need not come from this module (a program's own read-only data). `start` must be page-aligned, the last page counts as whole. `Err(Inval)` for a misaligned start, `NoMem` for a range not mapped, from mprotect(2). Linux only |

A mapping that must outlive every frame (one a global's view points into)
is held behind a pointer allocated once, since a global can't hold a `Drop`
type (LANGUAGE_SPEC §4).

```ritz
import ritzlib.mapping { mmap_anon }

fn main() -> i32
    match mmap_anon(4096)
        Ok(m) =>
            let buf: Span<u8> = m.bytes()
            buf[0] = 7
            (buf[0] - 7) as i32 + (m.len() - 4096) as i32
        Err(_) => 1
```

#### file_mapping

**Module**: `ritzlib.file_mapping`

`import ritzlib.file_mapping`: a file's bytes mapped as a `Result`, apart
from `mapping` so a program that maps only anonymous memory imports no
`ritzlib.fd`. The `Ok` is a `MappedFile`, which unmaps itself when dropped.

| Function | Signature | Description |
|----------|-----------|-------------|
| `map_read` | `fn(fd: @Fd, len: i64) -> Result<MappedFile, Errno>` | The first `len` bytes of `fd`, mapped private and read-only; the fd may be read-only. `Err(Inval)` for `len <= 0`, the kernel's errno otherwise. On Harland, a private copy read from offset 0 (`Err(Io)` for a file shorter than `len`) |
| `map_shared` | `fn(fd: @Fd, len: i64) -> Result<MappedFile, Errno>` | The first `len` bytes of `fd`, mapped shared and read-write: a store reaches the file and every other mapping of it (a memfd). `Err(Inval)` for `len <= 0`, the kernel's errno otherwise. Linux only |

| Method | Signature | Description |
|--------|-----------|-------------|
| `m.bytes()` | `fn() -> Span<u8>` | The mapped bytes, a view that must not outlive `m` |
| `m.len()` | `fn() -> i64` | How many bytes are mapped |
| `m.release(start, end)` | `fn(start: i64, end: i64) -> Result<(), Errno>` | Give back the resident pages of bytes `[start, end)` (`madvise(MADV_DONTNEED)`, whole pages only, the range clamped to the mapping): they read the same and come back from the file when next touched. For a large file read once, so it does not stay resident. A no-op on Harland, whose mapping is a private copy |

#### linux.keeper

**Module**: `ritzlib.linux.keeper`

`import ritzlib.linux.keeper`: the process `Command.own_tree` runs a program
under on Linux. Programs use `own_tree`; only `ritzlib.command` calls this.

| Function | Signature | Description |
|----------|-----------|-------------|
| `can_keep` | `fn() -> bool` | Whether the kernel lists a process's children (`/proc/thread-self/children`), which a keeper needs |
| `fork_under_keeper` | `fn(starter: i32)` | In a process `starter` just forked: returns in a child of it, which goes on to exec the program, while the process itself becomes the keeper and never returns |
| `wait_exit_code` | `fn(status: i32) -> i32` | The exit code in a wait4(2) status: the program's own, or 128 + n for signal n |

#### linux.range_lock

**Module**: `ritzlib.linux.range_lock`

`import ritzlib.linux.range_lock`: exclusive locks on byte ranges of a file
(fcntl(2)'s open file description locks). Linux only. They belong to one
opening of the file: two `RangeLocks` on one file exclude each other, in one
process or in two, and a forked child shares its parent's. The kernel frees
them when the last process with the opening closes it or dies.

| Method | Signature | Description |
|--------|-----------|-------------|
| `RangeLocks.open` | `fn(path: StrView) -> Result<RangeLocks, Errno>` | The file at `path`, opened anew (read-write, close-on-exec) and holding no lock. Dropping it closes the file and frees its locks |
| `l.try_lock(start, len)` | `fn(start: i64, len: i64) -> Result<bool, Errno>` | Lock `len` bytes from `start` without waiting; `false`, with nothing locked, when another opening holds any of them. The bytes need not exist |
| `l.unlock(start, len)` | `fn(start: i64, len: i64) -> Result<(), Errno>` | Free those bytes |
| `l.len()` | `fn() -> Result<i64, Errno>` | The file's length now |

---

### box

**Module**: `ritzlib.box`

Heap-allocated container for a single value with automatic cleanup.

```ritz
struct Box<T>
    ptr: *T    # Pointer to heap-allocated T
```

**Constructors**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `box_new` | `fn<T>(value: T) -> Box<T>` | Create box containing value |
| `box_new_in` | `fn<T>(a: *Allocator, value: T) -> Box<T>` | `box_new` with the value in memory from `a`; empty if `a` is out of memory |

**Operations** are methods (AGAST #4445):

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.get()` | `fn() -> T` | Get value (returns copy) |
| `b.as_ptr()` | `fn() -> *T` | Get pointer to value |
| `b.set(value)` | `fn(value: T)` | Set new value |
| `b.valid()` | `fn() -> bool` | Check if valid |
| `b.drop()` | `fn()` | Free the box now (`Box` implements `Drop`: it also runs at scope end). The value drops, then its block is wiped before it is freed |

**The `heap` keyword is not a `Box`.** `heap 42` is a raw allocation
expression of type `*i64`: dereference it with `*p` and free it with
`free(p as *u8)`. `box_new<i64>(42)` returns a `Box<i64>`, which is what
`b.get` / `b.set` / `b.drop()` and the `Drop` impl operate on. Passing a
`heap`-keyword pointer to `b.get` is a type error.

```ritz
import ritzlib.box

fn heap_vs_box() -> i64
    var p = heap 42            # `heap` keyword: a bare *i64, deref with `*p`
    var q = box_new<i64>(42)   # constructor: a Box<i64> wrapper
    *p + q.get()
```

ritzlib once also had `ritzlib.heap`, a `Heap<T>` identical to `Box<T>` with a
`heap_` prefix; it was folded into `box` (AGAST #3916).

---

### secret_bytes

**Module**: `ritzlib.secret_bytes` (core)

Owned bytes for a key, a decrypted record or anything else that must not be
left in freed memory. Dropping a `SecretBytes` zeroes its whole buffer with
`secure_zero`, then frees it. It never grows, and no field can be moved out of
it (a type with its own `drop`, LANGUAGE_SPEC §13.6), so nothing takes the
buffer away unwiped.

| Method | Signature | Description |
|--------|-----------|-------------|
| `SecretBytes.zeroed` | `fn(len: i64) -> SecretBytes` | `len` zero bytes to decrypt or derive into; empty when `len <= 0` or out of memory |
| `SecretBytes.empty` | `fn() -> SecretBytes` | No bytes, no buffer |
| `SecretBytes.copied` | `fn(bytes: [u8]) -> SecretBytes` | A copy of `bytes`, built at full size; empty if `bytes` is or out of memory |
| `SecretBytes.from_vec` | `fn(v: Vec<u8>) -> SecretBytes` | Takes `v`'s buffer as it is. A buffer `v` grew out of was already freed unwiped: build in place with `zeroed` when that matters |
| `s.clone()` | `fn() -> SecretBytes` | A copy in a buffer of its own, built at full size; empty if out of memory |
| `s.len()` | `fn() -> i64` | How many bytes it holds |
| `s.view()` | `fn() -> [u8]` | The bytes, to read or write in place; must not outlive `s` |

```ritz
import ritzlib.secret_bytes { SecretBytes }

# The XOR of a 32-byte key derived in place, which is wiped on return.
fn key_parity(seed: u8) -> u8
    let key: SecretBytes = SecretBytes.zeroed(32)
    let bytes: [u8] = key.view()
    var parity: u8 = 0
    for i in 0..bytes.len
        bytes[i] = seed +% (i as u8)
        parity = parity ^ bytes[i]
    parity

fn main() -> i32
    if key_parity(1) == key_parity(1) then 0 else 1
```

---

### rc

**Module**: `ritzlib.rc`

Single-threaded shared ownership. `Rc<T>` shares one heap value among its
clones: the value drops with the last strong handle. `Weak<T>` observes the
value without keeping it alive, and `upgrade` succeeds only while a strong
handle exists. The block lives until the last strong and the last weak are
gone, so a Weak never dangles. A cycle of strong Rcs never frees; break it with
a Weak back-link.

Not thread-safe: the counts are plain `i64`, so an `Rc<T>` must stay on one
thread. Neither `Rc<T>` nor `Weak<T>` implements the `Send` or `Sync` marker
traits, so a boundary that requires `<T: Send>` refuses to move one across a
thread (AGAST #5280).

**Constructors** are free generic functions, like `vec_new<T>`:

| Function | Signature | Description |
|----------|-----------|-------------|
| `rc_new` | `fn<T>(value: T) -> Result<Rc<T>, RcError>` | A strong handle holding `value` on the global heap; `Err(OutOfMemory)` when it cannot allocate |
| `rc_new_in` | `fn<T>(a: *Allocator, value: T) -> Result<Rc<T>, RcError>` | `rc_new` with the block from `a`; every clone and the last Weak keep it there |

**`Rc<T>` operations** are methods:

| Method | Signature | Description |
|--------|-----------|-------------|
| `r.clone()` | `fn() -> Rc<T>` | Another strong handle; aborts if the count would overflow |
| `r.get()` | `fn() -> @T` | The value, lent while this Rc lives |
| `r.get_mut()` | `fn() -> Option<@&T>` | The value writable, or `None` while another strong Rc shares it |
| `r.strong_count()` | `fn() -> i64` | How many strong handles share the value |
| `r.weak_count()` | `fn() -> i64` | How many Weaks refer to it |
| `r.ptr_eq(other)` | `fn(@Rc<T>) -> bool` | Whether both handles point at one shared value |
| `r.downgrade()` | `fn() -> Weak<T>` | A Weak handle that does not keep the value alive |
| `r.try_unwrap()` | `fn() -> Result<T, Rc<T>>` | The value when this is the only strong Rc, else the same Rc back; a live Weak keeps the emptied block until it drops |

**`Weak<T>` operations** are methods:

| Method | Signature | Description |
|--------|-----------|-------------|
| `w.upgrade()` | `fn() -> Option<Rc<T>>` | A strong handle, or `None` once every strong Rc is gone |
| `w.strong_count()` | `fn() -> i64` | The strong count; 0 after the last one dropped |
| `w.weak_count()` | `fn() -> i64` | How many Weaks refer to it, this one included |

```ritz
import ritzlib.option { Option }
import ritzlib.rc { Rc, Weak, RcError, rc_new }
import ritzlib.result { Result }

fn share_and_observe() -> bool
    match rc_new<i64>(7)
        Ok(first) =>
            let second: Rc<i64> = first.clone()
            let seen: Weak<i64> = second.downgrade()
            match seen.upgrade()
                Some(again) => again.strong_count() == 3
                None => false
        Err(_) => false
```

---

## Collections

### gvec

**Module**: `ritzlib.gvec`

Generic dynamic array (growable vector). A Vec owns its elements: when it is
dropped, each element is dropped in index order and then the buffer is freed,
and `clear`, `truncate` and `set` drop the elements they discard. An element
leaves only by moving out (`pop`, `remove`, `replace`, `take`), so a `Vec<String>`
needs no cleanup of its own. For a copy `T` the element loop is skipped
(`needs_drop<T>()`, LANGUAGE_SPEC §7.10).

```ritz
struct Vec<T>
    data: *T       # Pointer to heap-allocated array
    len: i64       # Current number of elements
    cap: i64       # Allocated capacity
```

**Constructors**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `vec_new` | `fn<T>() -> Vec<T>` | Create empty Vec |
| `vec_with_cap` | `fn<T>(cap: i64) -> Vec<T>` | Create with pre-allocated capacity |
| `vec_from_span` | `fn<T>(xs: Span<T>) -> Vec<T>` | An owned copy of `xs`, in order (plain-data T); empty if out of memory |
| `vec_new_in` | `fn<T>(a: *Allocator) -> Vec<T>` | Empty, every grow from `a` (reserves 8 elements) |
| `vec_with_cap_in` | `fn<T>(a: *Allocator, cap: i64) -> Vec<T>` | With capacity, from `a` |
| `vec_zeroed_in` | `fn<T>(a: @Allocator, len: i64) -> Vec<T>` | `len` all-zero elements from `a`; empty if `len` <= 0 or `a` is out of memory |

**Core Operations** are methods (`impl<T> Vec<T>`, AGAST #4445):

| Method | Signature | Description |
|--------|-----------|-------------|
| `v.push(item)` | `fn(item: T) -> bool` | Push element (false only if the growth allocation fails) |
| `v.pop()` | `fn() -> T` | Pop last element (caller ensures non-empty) |
| `v.get(idx)` | `fn(idx: i64) -> T` | A copy of the element (caller ensures in range); refused for a move-only `T`: borrow `@v[i]` |
| `v.get_ptr(idx)` | `fn(idx: i64) -> *T` | Get pointer to element |
| `v.set(idx, item)` | `fn(idx: i64, item: T)` | Set element, dropping the one it replaces; an index outside `0..len` ends the program with status 101 |
| `v.replace(idx, item)` | `fn(idx: i64, item: T) -> T` | Set element and return the one it replaces; an index outside `0..len` ends the program with status 101 |
| `v.insert(idx, item)` | `fn(idx: i64, item: T) -> bool` | Insert at `idx` (0..=len), shifting later elements up; an index outside that range ends the program with status 101, and false means the growth allocation failed |
| `v.remove(idx)` | `fn(idx: i64) -> T` | Remove and return the element at `idx`, shifting later elements down; caller ensures in range |
| `v.len()` | `fn() -> i64` | Get length |
| `v.cap()` | `fn() -> i64` | Get capacity |
| `v.is_empty()` | `fn() -> bool` | Check if empty |
| `v.valid()` | `fn() -> bool` | Always true: an empty Vec with null data is valid |
| `v.grow(new_cap)` | `fn(new_cap: i64) -> bool` | Grow to `new_cap`; true when the Vec has the capacity |
| `v.ensure_cap(needed)` | `fn(needed: i64) -> bool` | Ensure at least `needed` capacity; true on success |
| `v.clear()` | `fn()` | Drop every element (keeps capacity) |
| `v.secure_clear()` | `fn()` | Drop every element, then zero the whole capacity with stores the optimiser keeps (buffer kept): wipe a secret before it drops. Reserve its room first: a copy left by an earlier growth is not reached |
| `v.take()` | `fn() -> Vec<T>` | Move every element and the buffer into the Vec returned, leaving `v` empty with no buffer: how a Vec behind a reference hands its contents on |
| `v.truncate(n)` | `fn(n: i64)` | Keep the first `n` elements and drop the rest (keeps capacity) |
| `v.remove_at(idx)` | `fn(idx: i64)` | Remove and drop the element at `idx`, shifting later elements down; an index outside `0..len` does nothing |
| `v.deinit()` | `fn()` | Drop the elements and free the buffer now, for a Vec in raw memory; an owned Vec does this in its `Drop` at scope end |

A zero-size element (a field-less struct) allocates nothing: `len` and `cap`
count elements as usual, and `data` is a non-null dangling pointer that
`v.deinit()` never frees.

**Utilities**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `v.first()` | `fn() -> T` | A copy of the first element; copy `T` only, as `get` |
| `v.last()` | `fn() -> T` | A copy of the last element; copy `T` only, as `get` |
| `v.as_ptr()` | `fn() -> *T` | Get raw pointer |
| `v.as_view()` | `fn() -> StrView` | Borrow the elements' bytes (`len * sizeof(T)`); a `Vec<u8>` views as its text |
| `v.slice(start, end)` | `fn(start: i64, end: i64) -> Vec<T>` | Copy of `[start, end)`, bounds clamped; copy `T` only, as `get` |
| `v.clone()` | `fn() -> Vec<T>` | Copy every element; copy `T` only, as `get` |
| `v.swap(i, j)` | `fn(i: i64, j: i64) -> bool` | Swap elements (they move, so any `T`); false if either index is out of range |
| `v.rotate_right(lo, hi)` | `fn(lo: i64, hi: i64)` | Move the element at `hi - 1` to `lo` and the rest of `lo..hi` up one (they move, so any `T`); a range outside `0..=len` ends the program (101) |
| `v.push_bytes(data)` | `fn(data: Span<T>) -> bool` | `push_span` under the print-sink protocol's name (LANGUAGE_SPEC §2.6) |
| `v.push_span(data)` | `fn(data: Span<T>) -> bool` | Push every element of a span |

**Line Utilities** (to read a whole fd into a `Vec<u8>`, use `Fd.read_to_vec` in [fd](#fd)):

```ritz
struct LineBounds
    start: i64      # Start offset in buffer
    length: i64     # Length in bytes
```

| Method | Signature | Description |
|--------|-----------|-------------|
| `v.find_lines(lines)` | `fn(lines: @&Vec<LineBounds>) -> bool` | Append each line's bounds (trailing newline included) to `lines`; `Vec<u8>` only; false if a push fails |

---

### bitset

**Module**: `ritzlib.bitset`

A growable set of non-negative integers, packed 64 bits to a `u64` word.
Bit `i` lives at bit `i % 64` of word `i / 64`; a write past the current
capacity grows the word array, and the reads (`contains`, `len`, `rank`,
iteration) allocate nothing. `len` is the number of **set bits**, not the
capacity; `capacity` is the number of bits the words can hold, a multiple of
64. An out-of-range or negative index is not an error: `contains` is `false`
and `remove` does nothing.

The set-algebra methods change the receiver in place. `union_with` and
`symmetric_difference_with` grow it to the wider of the two sets;
`intersect_with` keeps the receiver's capacity.

**Constructors**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `BitSet.new()` | `fn() -> BitSet` | An empty set, no words |
| `BitSet.with_len(bits)` | `fn(bits: i64) -> BitSet` | An empty set with room for `bits` bits |

Operations are methods:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.insert(i)` | `fn(i: i64)` | Set bit `i`, growing to hold it (negative: ignored) |
| `s.remove(i)` | `fn(i: i64)` | Clear bit `i` (negative or out of range: ignored) |
| `s.toggle(i)` | `fn(i: i64)` | Flip bit `i`, growing to hold it (negative: ignored) |
| `s.contains(i)` | `fn(i: i64) -> bool` | Whether bit `i` is set (negative or out of range: false) |
| `s.len()` | `fn() -> i64` | The number of set bits |
| `s.capacity()` | `fn() -> i64` | The bits the words can hold, a multiple of 64 |
| `s.is_empty()` | `fn() -> bool` | Whether no bit is set |
| `s.clear()` | `fn()` | Clear every bit, keeping the words |
| `s.union_with(other)` | `fn(other: @BitSet)` | Add every member of `other` |
| `s.intersect_with(other)` | `fn(other: @BitSet)` | Keep only the bits also in `other` |
| `s.difference_with(other)` | `fn(other: @BitSet)` | Remove every bit of `other` |
| `s.symmetric_difference_with(other)` | `fn(other: @BitSet)` | Keep the bits in exactly one set |
| `s.is_subset(other)` | `fn(other: @BitSet) -> bool` | Whether every member of `s` is in `other` |
| `s.is_disjoint(other)` | `fn(other: @BitSet) -> bool` | Whether the sets share no member |
| `s.rank(i)` | `fn(i: i64) -> i64` | Set bits at indexes below `i` |
| `s.iter()` | `fn() -> BitIter` | A walk over the set bits, ascending |

`BitIter.next()` returns `Option<i64>`. It reads each word once and finds its
bits with count-trailing-zeros, so the walk costs one step per set bit rather
than one per index. The iterator borrows the set by convention; finish the
walk before mutating, since the compiler does not check a reference held in a
struct.

```ritz
import ritzlib.bitset { BitSet, BitIter }

fn main() -> i32
    var seen: BitSet = BitSet.with_len(256)
    seen.insert(3)
    seen.insert(64)
    seen.insert(70)
    if not seen.contains(64) or seen.contains(65)
        return 1
    if seen.len() != 3 or seen.rank(65) != 2
        return 2
    var it: BitIter = seen.iter()
    var sum: i64 = 0
    loop
        match it.next()
            Some(i) => sum = sum + i
            None => break
    (sum - 137) as i32          # 3 + 64 + 70
```

---

### deque

**Module**: `ritzlib.deque`

`VecDeque<T>` is a growable ring buffer: push and pop at either end cost O(1)
amortised, not a shift of the whole run. It is the collection where the front
moves too: job and microtask queues, breadth-first walks, retransmit queues.
Growth reallocates and moves the live elements into order from slot 0;
capacity arithmetic is checked, and a push that cannot grow returns `false`
and leaves the deque unchanged.

```ritz
struct VecDeque<T>
    data: *T       # The ring buffer: `cap` slots, each one element
    head: i64      # Slot holding the front element when `len` > 0
    len: i64       # Live elements, in logical order from `head`
    cap: i64       # Allocated slots (number of T elements)
```

**Constructors** are associated functions; the element type follows the
binding:

| Method | Signature | Description |
|--------|-----------|-------------|
| `VecDeque.new()` | `fn() -> VecDeque<T>` | Empty; allocates on the first push |
| `VecDeque.with_capacity(cap)` | `fn(cap: i64) -> VecDeque<T>` | Empty with room for `cap`; a non-positive or unallocatable `cap` gives an empty deque |

**Methods**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `d.push_back(item)` | `fn(item: T) -> bool` | Add at the back; false only when the growth allocation fails |
| `d.push_front(item)` | `fn(item: T) -> bool` | Add at the front; false only when the growth allocation fails |
| `d.pop_back()` | `fn() -> Option<T>` | Remove and return the back, or None when empty |
| `d.pop_front()` | `fn() -> Option<T>` | Remove and return the front, or None when empty |
| `d.front()` | `fn() -> Option<@T>` | The front element, or None |
| `d.back()` | `fn() -> Option<@T>` | The back element, or None |
| `d.get(i)` | `fn(i: i64) -> Option<@T>` | Element at logical position `i`, or None when out of range |
| `d.len()` | `fn() -> i64` | Live elements |
| `d.is_empty()` | `fn() -> bool` | True when empty |
| `d.cap()` | `fn() -> i64` | Allocated slots |
| `d.clear()` | `fn()` | Drop every element, keeping the buffer |
| `d.as_slices()` | `fn() -> DequeSlices<T>` | The two contiguous runs, in order |
| `d.iter()` | `fn() -> DequeIter<T>` | A walk front to back; `it.next()` gives `Option<@T>` |

`DequeSlices<T>` has `first: Span<T>` and `second: Span<T>`; `first` then
`second` is the deque in order, and both view the deque's buffer. `DequeIter<T>`
borrows the deque and is valid until it is changed.

```ritz
import ritzlib.deque

pub fn main() -> i32
    var q: VecDeque<i32> = VecDeque.new()
    q.push_back(2)
    q.push_front(1)
    var total: i32 = 0
    var it: DequeIter<i32> = q.iter()
    loop
        match it.next()
            Some(x) =>
                total = total + *x
            None =>
                break
    total - 3
```

---

### arena

**Module**: `ritzlib.arena`

A slab of values addressed by `Handle<T>`: the way a tree or graph refers to
its nodes without pointers between them. Freeing a slot bumps its generation,
so a handle to it resolves to `None` rather than to whatever is stored there
next. `Handle<T>` is a copy type, and its type parameter ties it to its arena.

```ritz
import ritzlib.arena { Arena, Handle }

fn main() -> i32
    var arena: Arena<i64> = Arena.new()
    let a: Handle<i64> = arena.alloc(2)
    let b: Handle<i64> = arena.alloc(3)
    arena.free(a)
    let c: Handle<i64> = arena.alloc(4)
    match arena.get(c)
        Some(v) => (*v - 4) as i32
        None => 1
```

**Constructors** (methods on the typed type, so the slot spells `T`):

| Method | Signature | Description |
|--------|-----------|-------------|
| `Arena.new()` | `fn<T>() -> Arena<T>` | Empty arena; slots start at generation 0 |
| `Arena.with_generation(g)` | `fn<T>(generation: i64) -> Arena<T>` | Empty, slots start at `generation` (a test seam for the retirement policy) |

**Methods**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `a.alloc(v)` | `fn(v: T) -> Handle<T>` | Store `v`, reusing a freed slot when there is one; returns its handle |
| `a.get(h)` | `fn(h: Handle<T>) -> Option<@T>` | The value, or `None` once its slot was freed or reused |
| `a.get_mut(h)` | `fn(h: Handle<T>) -> Option<@&T>` | The value, writable, with the same `None` |
| `a.free(h)` | `fn(h: Handle<T>) -> Option<T>` | Remove the value and hand ownership back; `None` for a stale handle |
| `handle(index, generation)` | `fn<T>(index: i64, generation: i64) -> Handle<T>` | Build a handle from its parts; it resolves only while that slot is live at that generation |
| `a.len()` | `fn() -> i64` | How many slots hold a value |
| `a.iter()` | `fn() -> Iter<T>` | Cursor over the live values in slab order; `it.next()` is `Option<@T>` |

A slot that reaches `GENERATION_MAX` is retired: its index is never reused, so
no handle can outlive the value it named (`next_generation` is that policy).

---

### string

**Module**: `ritzlib.string`

Owned, growable UTF-8 string. Always null-terminated for C interop.

```ritz
import ritzlib.gvec

struct String
    data: Vec<u8>    # Underlying byte storage
```

**Constructors** (free fns; also reachable as `String.new(...)`, `String.from(...)`, ...):

| Function | Signature | Description |
|----------|-----------|-------------|
| `string_new` | `fn() -> String` | Create empty string |
| `string_with_cap` | `fn(cap: i64) -> String` | Create with capacity |
| `string_from` | `fn(sv: StrView) -> String` | Create from a StrView (`"text"` literal) |
| `string_from_bytes` | `fn(bytes: Span<u8>) -> String` | Create from a byte span |

**Methods** (`impl String`; call `s.method(...)`):

Accessors:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.len()` | `fn() -> i64` | Get length |
| `s.cap()` | `fn() -> i64` | Get capacity |
| `s.is_empty()` | `fn() -> bool` | Check if empty |
| `s.as_ptr()` | `fn() -> *u8` | Get null-terminated C string |
| `s.as_view()` | `fn() -> StrView` | Borrow the bytes as a StrView (no copy), valid until `s` is modified or dropped; how a String prints in `print`/`eprint` interpolation or reaches a StrView API |
| `s.get(idx)` | `fn(idx: i64) -> u8` | Get byte at index |
| `s.char_at(idx)` | `fn(idx: i64) -> u8` | Get char at index |

Modification:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.push(b)` | `fn(b: u8) -> bool` | Push byte |
| `s.push_char(cp)` | `fn(cp: u32) -> bool` | Push a code point as UTF-8; a surrogate or a value past U+10FFFF pushes U+FFFD |
| `s.push_str(sv)` | `fn(sv: StrView) -> bool` | Push StrView (a `"..."` literal) |
| `s.push_string(other)` | `fn(other: @String) -> bool` | Push String |
| `s.push_span(bytes)` | `fn(bytes: Span<u8>) -> bool` | Push a byte span |
| `s.push_bytes(bytes)` | `fn(bytes: Span<u8>) -> bool` | Append a byte span; the print-sink protocol `format_into(@&s, "...")` appends through (AGAST #4555) |
| `s.push_i64(n)` | `fn(n: i64) -> bool` | Push an integer in decimal (all of i64); replaces `itoa` |
| `s.push_u64(n)` | `fn(n: u64) -> bool` | Push an unsigned integer in decimal (all of u64) |
| `s.insert_str(at, text)` | `fn(at: i64, text: StrView) -> bool` | Insert `text` at byte offset `at` (0..=len, else exit 101); `text` may view `s` itself; false only when growing fails |
| `s.remove_range(start, end)` | `fn(start: i64, end: i64)` | Remove the bytes in start..end (0 <= start <= end <= len, else exit 101); capacity stays |
| `s.clear()` | `fn()` | Clear string |
| `s.take()` | `fn() -> String` | Move the text and buffer out, leaving this string empty with no buffer; nothing is copied |
| `s.secure_clear()` | `fn()` | Zero the whole buffer with stores the optimiser keeps, then clear (capacity kept): wipe a secret before it drops. A copy left by an earlier growth is not reached |
| `s.pop()` | `fn() -> u8` | Pop last byte |
| `s.set_char(idx, c)` | `fn(idx: i64, c: u8) -> bool` | Set char at index |
| `s.deinit()` | `fn()` | Free the string now, for one in raw memory; an owned String is freed by its `Drop` impl at scope end (AGAST #2159) |

Comparison:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.eq(other)` | `fn(other: StrView) -> bool` | Compare to a StrView (a `"..."` literal) |
| `s.eq_string(b)` | `fn(b: @String) -> bool` | Compare two Strings |
| `s.eq_strview(sv)` | `fn(sv: StrView) -> bool` | Same as `s.eq` |
| `s.hash()` | `fn() -> u64` | Hash the string |

Search/Slice:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.starts_with(prefix)` | `fn(prefix: StrView) -> bool` | Check prefix |
| `s.starts_with_string(prefix)` | `fn(prefix: @String) -> bool` | Check prefix String |
| `s.ends_with(suffix)` | `fn(suffix: StrView) -> bool` | Check suffix |
| `s.ends_with_string(suffix)` | `fn(suffix: @String) -> bool` | Check suffix String |
| `s.contains(needle)` | `fn(needle: StrView) -> bool` | Check contains |
| `s.contains_string(needle)` | `fn(needle: @String) -> bool` | Check contains String |
| `s.find(needle)` | `fn(needle: @String) -> i64` | Find substring; index, or `len` when absent |
| `s.slice(start, end)` | `fn(start: i64, end: i64) -> String` | Extract substring |
| `s.clone()` | `fn() -> String` | Deep copy |

Conversion:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.to_lower()` | `fn() -> String` | ASCII lowercase copy |
| `s.replace_all(from, to)` | `fn(from: StrView, to: StrView) -> String` | A copy with every `from` replaced by `to`, left to right; an empty `from` replaces nothing |

Free conversion constructors:

| Function | Signature | Description |
|----------|-----------|-------------|
| `string_from_i64` | `fn(n: i64) -> String` | Integer to String |
| `string_from_hex` | `fn(n: u64) -> String` | Integer to hex String |

**StrView join**: views joined into one owned `String`, one allocation sized
for the pieces (and the NUL `as_ptr` adds). The `String` frees it on Drop;
`as_view()` reads it, `as_ptr()` gives a C callee its NUL-terminated bytes.

| Function | Signature | Description |
|----------|-----------|-------------|
| `strview_join2` | `fn(a: StrView, b: StrView) -> String` | `a` then `b` |
| `strview_join3` | `fn(a: StrView, sep: StrView, b: StrView) -> String` | `a`, `sep`, then `b` (e.g. `"Type_method"`) |

**A Vec of texts**: `T` is `String` or `StrView`, the types with
`ritzlib.strview`'s `TextEq`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `contains_text` | `fn<T: TextEq>(texts: @Vec<T>, want: StrView) -> bool` | Whether an element equals `want`; a linear search |
| `owned_texts` | `fn<T: TextEq>(texts: @Vec<T>) -> Vec<String>` | Each element as a String of its own, in order (`Vec.clone` is for copy elements) |

---

### hashmap

**Module**: `ritzlib.hashmap`

Hash maps using open addressing with linear probing: the generic
`HashMap<K: Hash + Eq, V>`, and `HashMapI64` for i64 keys and values.

**`HashMap<K, V>`** (AGAST #1858) keeps its slots in a `Vec`. `K` needs
`Hash` and `Eq` from `ritzlib.hash`; a key type without them is an error at
the type argument. `ritzlib.hash` provides both for `StrView` and `i64` (the
latter only there, the trait's file, #4294). `get` returns `Option<V>`, so a
missing key is `None`.

Each map has a seed, used by keyed SipHash-1-3; `hashmap_new`,
`hashmap_with_cap` and their `_in` forms draw it from the OS CSPRNG, so
attacker-chosen keys cannot be flooded into one chain. `hashmap_with_seed`
takes the seed and is deterministic: use it with `HASHMAP_FIXED_SEED` for a
test, or for a build (the compiler) that must reproduce its output.

| Function | Signature | Description |
|----------|-----------|-------------|
| `hashmap_new<K, V>` | `fn() -> HashMap<K, V>` | Create with 16 slots, keyed from the OS CSPRNG |
| `hashmap_with_cap<K, V>` | `fn(cap: i64) -> HashMap<K, V>` | Create with `cap` slots, rounded up to a power of 2 |
| `hashmap_new_in<K, V>` | `fn(a: *Allocator) -> HashMap<K, V>` | 16 slots, every grow from `a` |
| `hashmap_with_cap_in<K, V>` | `fn(a: *Allocator, cap: i64) -> HashMap<K, V>` | With capacity, from `a` |
| `hashmap_with_seed<K, V>` | `fn(seed: u64, cap: i64) -> HashMap<K, V>` | With `cap` slots, keyed by `seed` |
| `hashmap_with_seed_in<K, V>` | `fn(a: *Allocator, seed: u64, cap: i64) -> HashMap<K, V>` | As `hashmap_with_seed`, table from `a` |

Operations are methods (AGAST #4445):

| Method | Signature | Description |
|--------|-----------|-------------|
| `m.insert(key, value)` | `fn(key: K, value: V)` | Insert or overwrite |
| `m.get(key)` | `fn(key: K) -> Option<V>` | The value, or `None` |
| `m.get_mut(key)` | `fn(key: K) -> Option<@&V>` | The value, borrowed in place (for a move-only `V`), or `None` |
| `m.contains(key)` | `fn(key: K) -> bool` | Whether the key is present |
| `m.remove(key)` | `fn(key: K) -> bool` | Remove and drop key and value (true if it was there) |
| `m.len()` | `fn() -> i64` | The number of keys |
| `m.cap()` | `fn() -> i64` | The number of slots (a power of 2) |
| `m.slot_state(i)` | `fn(i: i64) -> Slot` | Slot `i`'s state: `Empty`, `Full` or `Tomb` |
| `m.slot_value(i)` | `fn(i: i64) -> V` | Slot `i`'s value (read it when `Full`) |
| `m.clear()` | `fn()` | Remove and drop every key and value, keeping the table allocated |
| `m.free()` | `fn()` | Drop every key and value and free the table |
| `m.take()` | `fn() -> HashMap<K, V>` | Every key and value, moved into the map returned; this one is left empty and takes inserts |

**Iteration** walks the slots: `for i in 0..m.cap()` and
`m.slot_state(i) == Slot.Full`. `Tomb` is a removed key's slot; a
probe chain still steps over it. Do not insert or remove during a walk.

**Growth**: an insert that would leave the table more than 75% `Full` or
`Tomb` rebuilds it without its `Tomb`s. The new table has twice the slots only
when more than half of them are to hold keys, so a map whose keys come and go
stays as small as the keys it holds. `HashMapI64` does the same.

The map owns its keys and values: its drop, `m.clear()`, `m.free()` and
`m.remove(key)` drop the ones they discard, and `m.insert` drops the value it
overwrites. An owned map is move-only and the compiler drops it at scope end;
`m.free()` remains for a map in raw memory.

```ritz
import ritzlib.hash
import ritzlib.hashmap
import ritzlib.option
import ritzlib.strview

fn main() -> i32
    var m: HashMap<StrView, i64> = hashmap_new<StrView, i64>()
    m.insert("one", 1)
    m.insert("one", 2)
    let one: i64 = match m.get("one")
        Some(v) => v
        None => -1
    let two: i64 = match m.get("two")
        Some(v) => v
        None => 0
    m.free()
    (one + two - 2) as i32
```

**`HashMapI64`** is the map for trusted i64 keys (pointers, interned name
hashes). It is the explicit opt-in to unkeyed FNV-1a: integer keys it did not
take from outside do not need a secret seed, and a stable hash keeps a build's
output reproducible.

```ritz
enum Slot
    Empty   # never used
    Full    # holds a live key/value
    Tomb    # held a key that was removed

struct HashMapEntryI64
    key: i64
    value: i64
    state: Slot

struct HashMapI64
    entries: *HashMapEntryI64
    cap: i64
    len: i64
    tombstones: i64
```

**Constructors**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `hashmap_i64_new` | `fn() -> HashMapI64` | Create with default capacity (16) |
| `hashmap_i64_with_cap` | `fn(cap: i64) -> HashMapI64` | Create with capacity |
| `hashmap_i64_new_in` | `fn(a: *Allocator) -> HashMapI64` | Table (and every grow) from `a` |
| `hashmap_i64_with_cap_in` | `fn(a: *Allocator, cap: i64) -> HashMapI64` | With capacity, from `a`; empty if `a` is out of memory |

**Operations** are methods (AGAST #4445):

| Method | Signature | Description |
|--------|-----------|-------------|
| `m.insert(key, value)` | `fn(key: i64, value: i64)` | Insert or update |
| `m.get(key)` | `fn(key: i64) -> Option<i64>` | The value, or `None` if not found (a stored 0 is `Some(0)`) |
| `m.find(key)` | `fn(key: i64) -> Option<i64>` | The key's slot index, or `None` |
| `m.contains(key)` | `fn(key: i64) -> bool` | Check if key exists |
| `m.remove(key)` | `fn(key: i64) -> bool` | Remove key (true if it was there) |
| `m.len()` | `fn() -> i64` | Get entry count |
| `m.cap()` | `fn() -> i64` | Get capacity |
| `m.is_empty()` | `fn() -> bool` | Check if empty |
| `m.clear()` | `fn()` | Remove every key, keeping the table allocated |
| `m.free()` | `fn()` | Free the map |
| `m.get_mut(key)` | `fn(key: i64) -> Option<@&i64>` | The value's slot, borrowed (None if not found) |
| `hashmap_i64_missing_key` | `fn(key: i64)` | Exit 101: `HashMapI64: key not found: <key>` |

**Indexing** (LANGUAGE_SPEC §7.8): `HashMapI64` implements `Index`, `IndexMut` and
`IndexSet` at `K` = `V` = `i64`. `m[k] = v` inserts or replaces; `m[k]`, `@m[k]`,
`@&m[k]` and `m[k] += x` end the program through `hashmap_i64_missing_key` when `k`
is missing. Test for a key with `m.contains` or `m.get`.

```ritz
import ritzlib.hashmap

fn main() -> i32
    var m: HashMapI64 = hashmap_i64_new()
    m[7] = 1
    m[7] += 2
    if not m.contains(8)
        m[8] = 0
    (m[7] + m[8] - 3) as i32
```

---

### indexmap

**Module**: `ritzlib.indexmap`

`IndexMap<K: Hash + Eq, V>` is a hash map that iterates in insertion order,
like Python's `dict` and JavaScript's `Map`. It uses CPython 3.6+'s compact
layout: a dense `Vec` of `(hash, key, value)` entries in insertion order, and
a sparse power-of-2 index table of open-addressed slots pointing into it.
`K` needs `Hash` and `Eq` from `ritzlib.hash`, as `HashMap<K, V>`'s does.

An update or a re-insert of a present key keeps its position and drops the
old value. `remove` is the O(1) removal: it marks a tombstone so the order
and positions of the other keys are unchanged. Once tombstones pass half the
dense entries the map compacts automatically, moving the live entries into a
fresh array and rebuilding the index. `shift_remove` instead returns the value
and shifts the later entries down (O(n)); the order is kept but later entries
change position. The map is move-only and drops the keys and values it still
holds at scope end.

Each map has a seed, used by keyed SipHash-1-3; `indexmap_new` and
`indexmap_with_cap` draw it from the OS CSPRNG, so attacker-chosen keys cannot
be flooded into one chain. `indexmap_with_seed` takes the seed and is
deterministic: use it with `HASHMAP_FIXED_SEED` for a test, or for a build that
must reproduce its output.

| Function | Signature | Description |
|----------|-----------|-------------|
| `indexmap_new<K, V>` | `fn() -> IndexMap<K, V>` | Create with 8 index slots, keyed from the OS CSPRNG |
| `indexmap_with_cap<K, V>` | `fn(cap: i64) -> IndexMap<K, V>` | Create with at least `cap` slots, rounded up to a power of 2, keyed from the OS CSPRNG |
| `indexmap_with_seed<K, V>` | `fn(seed: u64, cap: i64) -> IndexMap<K, V>` | Create with at least `cap` slots, keyed by `seed` |

Operations are methods:

| Method | Signature | Description |
|--------|-----------|-------------|
| `m.insert(key, value)` | `fn(key: K, value: V)` | Insert, or update in place (a present key keeps its position) |
| `m.get(key)` | `fn(key: K) -> Option<@V>` | The value, lent, or `None` |
| `m.get_mut(key)` | `fn(key: K) -> Option<@&V>` | The value, borrowed in place, or `None` |
| `m.contains(key)` | `fn(key: K) -> bool` | Whether the key is present |
| `m.remove(key)` | `fn(key: K) -> bool` | Remove key, leaving a tombstone (true if it was there) |
| `m.shift_remove(key)` | `fn(key: K) -> Option<V>` | Remove key and return its value, shifting later entries down |
| `m.get_index(i)` | `fn(i: i64) -> Option<IndexEntryRef<K, V>>` | The i-th live entry in insertion order, or `None` |
| `m.iter()` | `fn() -> IndexMapIter<K, V>` | A walk over the live entries, oldest first |
| `m.len()` | `fn() -> i64` | The number of live keys |
| `m.is_empty()` | `fn() -> bool` | Whether the map holds no key |
| `m.cap()` | `fn() -> i64` | The number of index slots (a power of 2) |
| `m.tombstones()` | `fn() -> i64` | Removed dense entries awaiting compaction |
| `m.clear()` | `fn()` | Remove and drop every key and value, keeping the buffers |

Iteration returns an `IndexEntryRef<K, V>` whose `key` and `value` are shared
references into the map; they are valid until the map is mutated. The
compiler does not track that borrow, so finish a walk before inserting or
removing.

```ritz
import ritzlib.indexmap
import ritzlib.option

fn main() -> i32
    var m: IndexMap<i64, i64> = indexmap_new<i64, i64>()
    m.insert(10, 1)
    m.insert(20, 2)
    m.insert(10, 11)            # keeps 10's position, value becomes 11
    var it: IndexMapIter<i64, i64> = m.iter()
    var sum: i64 = 0
    loop
        match it.next()
            Some(e) => sum = sum + *e.key + *e.value
            None => break
    (sum - 43) as i32           # (10 + 11) + (20 + 2)
```

---

### intern

**Module**: `ritzlib.intern`

Interned strings (AGAST #5206): equal text becomes the same small `Symbol`,
so two identifiers compare in O(1) and hash alike. Text is copied once into
one byte buffer and kept by offset, so `resolve` keeps working as the buffer
grows.

An interner has a named cap on total text bytes and on distinct symbols.
`intern` returns a `Result`, so untrusted input cannot make it allocate
unboundedly. A symbol means something only to the interner that issued it;
compare two with `Eq.equals` and hash one with `Hash.hash` from
`ritzlib.hash`.

**Constructors**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `interner_new` | `fn() -> Interner` | Default limits (64 MiB of text, 2M symbols) |
| `interner_with_limits` | `fn(max_bytes: i64, max_symbols: i64) -> Interner` | An interner with explicit limits |
| `interner_with_words` | `fn(words: [StrView]) -> Result<Interner, InternError>` | Seed a keyword table: `words[i]` is `Symbol.from_index(i)` |

**Operations** are methods:

| Method | Signature | Description |
|--------|-----------|-------------|
| `pool.intern(text)` | `fn(text: StrView) -> Result<Symbol, InternError>` | The symbol for `text`, copying it in on first use |
| `pool.lookup(text)` | `fn(text: StrView) -> Option<Symbol>` | The symbol if present; inserts nothing |
| `pool.resolve(symbol)` | `fn(symbol: Symbol) -> StrView` | The text, a view of the interner's storage |
| `pool.len()` | `fn() -> i64` | How many distinct texts are interned |
| `Symbol.from_index(i)` | `fn(i: i64) -> Symbol` | The symbol at a known index (a seeded keyword) |
| `symbol.equals(@other)` | `fn(other: @Symbol) -> bool` | O(1) symbol compare (`Eq` from `ritzlib.hash`) |
| `symbol.hash()` | `fn() -> u64` | Symbol hash (`Hash` from `ritzlib.hash`) |

`InternError` is `TooManyBytes`, `TooManySymbols` or `OutOfMemory`, and
`describe()` renders it. `resolve` returns a view into the interner's buffer:
do not intern through the same interner while holding it, as growth can move
the bytes.

```ritz
import ritzlib.hash
import ritzlib.intern
import ritzlib.strview

fn main() -> i32
    var pool: Interner = interner_new()
    let name: Symbol = match pool.intern("alpha")
        Ok(symbol) => symbol
        Err(_) => return 1
    let again: Symbol = match pool.intern("alpha")
        Ok(symbol) => symbol
        Err(_) => return 2
    if not name.equals(@again)
        return 3
    if not pool.resolve(name).eq("alpha")
        return 4
    if pool.len() != 1
        return 5
    0
```

---

### sort

**Module**: `ritzlib.sort`

`sort<T: Ord>(@&v)`, `sort_by<T, C>(@&v, @context, compare)` and
`try_sort_by<T, C, E>(@&v, @context, compare)` sort a `Vec<T>` in place,
stably: elements that compare `Equal` keep their order. `sort` takes the
order from `T`'s `compare` (`ritzlib.cmp`'s `Ord`); the other two take it from
a named function plus the state it reads, because Ritz has no closures.
`try_sort_by` stops at the first `Err` the comparison returns. Timsort:
natural runs, binary insertion up to a minimum run length, then galloping
merges; O(n log n) compares with one scratch `Vec` of n elements, and O(n) on
already-sorted or reversed input. With no memory for it, insertion sort (no
allocation). Every sort leaves `v` a permutation of what it held, even when
the comparison is inconsistent or fails partway. Elements are copied in and
out, so `T` is plain data: a move-only `T` is refused where a sort is
instantiated.

```ritz
import ritzlib.cmp
import ritzlib.gvec
import ritzlib.result
import ritzlib.sort

struct Hit
    score: i64
    index: i64

# Best first.
impl Ord for Hit
    fn compare(self: @Hit, other: @Hit) -> Ordering
        cmp_i64(other.score, self.score)

# What a comparison reads. Ritz has no closures, so the comparator is a named
# function and what a closure would have captured is a struct beside it.
struct ByIndex
    base: i64

fn by_index(ctx: @&ByIndex, a: @Hit, b: @Hit) -> Ordering
    cmp_i64(a.index - ctx.base, b.index - ctx.base)

enum NoFailure
    Unreachable

fn by_index_checked(ctx: @&ByIndex, a: @Hit, b: @Hit) -> Result<Ordering, NoFailure>
    Ok(by_index(ctx, a, b))

[[test]]
fn test_sort_example() -> i32
    var hits: Vec<Hit> = vec_new<Hit>()
    hits.push(Hit { score: 3, index: 0 })
    hits.push(Hit { score: 9, index: 1 })
    hits.push(Hit { score: 3, index: 2 })
    sort<Hit>(@&hits)
    assert hits.get(0).index == 1
    assert hits.get(1).index == 0 and hits.get(2).index == 2   # stable
    var order = ByIndex { base: 0 }
    sort_by<Hit, ByIndex>(@&hits, @&order, by_index)
    assert hits.get(0).index == 0
    match try_sort_by<Hit, ByIndex, NoFailure>(@&hits, @&order, by_index_checked)
        Ok(_) => pass
        Err(_) =>
            assert false, "this comparison never fails"
    var ns: Vec<i64> = vec_new<i64>()
    ns.push(2)
    ns.push(-1)
    sort<i64>(@&ns)
    assert ns.get(0) == -1
    0
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `sort<T: Ord>` | `fn(v: @&Vec<T>)` | Stable ascending sort in place |

---

### diff

**Module**: `ritzlib.diff`

An edit script is a run-length list of `Equal`, `Delete` and `Insert` ranges
over two sequences. `split_lines` views newline-terminated lines in place, so
no text is copied; a line is a `StrView` into the caller's buffer.

`diff` is Myers O(ND) with the linear-space divide and conquer, so memory is
O(N) on any input and the script is shortest. `diff_patience` matches
`git diff --patience`: lines unique on both sides are matched, their longest
increasing run kept, and a gap with no unique line falls back to Myers. Both
shift change groups into the position GNU diff and git give them.

`format_hunks` writes the unified-diff body; `format_patch` adds the two file
header lines. Hunks use `DEFAULT_CONTEXT` (3) unchanged lines, a
`@@ -a,b +c,d @@` header, git's section heading, and
`\ No newline at end of file`; the caller supplies `--- path` and
`+++ path` without `a/`/`b/` prefixes.

```ritz
import ritzlib.diff
import ritzlib.gvec
import ritzlib.span
import ritzlib.strview

[[test]]
fn test_diff_example() -> i32
    let old: Vec<StrView> = split_lines("a\nb\nc\n")
    let new: Vec<StrView> = split_lines("a\nX\nc\n")
    let script: EditScript = diff_lines(@old, @new)
    assert script.changed_lines() == 2
    let patch = script.format_patch("--- a/f", "+++ b/f",
                                    span_from_vec<StrView>(@old),
                                    span_from_vec<StrView>(@new),
                                    DEFAULT_CONTEXT)
    assert patch.as_view().eq("--- a/f\n+++ b/f\n@@ -1,3 +1,3 @@\n a\n-b\n+X\n c\n")
    0
```

| Item | Signature | Description |
|------|-----------|-------------|
| `split_lines` | `fn(text: StrView) -> Vec<StrView>` | Lines, each with its `\n` except a last line that has none |
| `diff<T: Eq>` | `fn(a: [T], b: [T]) -> EditScript` | Shortest script, Myers, O(N) memory |
| `diff_patience<T: Eq + Hash>` | `fn(a: [T], b: [T]) -> EditScript` | Patience script, as `git diff --patience` |
| `diff_with<T: Eq + Hash>` | `fn(a, b, algo: DiffAlgorithm) -> EditScript` | `Myers` or `Patience` |
| `diff_lines`, `diff_lines_patience` | `fn(@Vec<StrView>, @Vec<StrView>) -> EditScript` | The line-list form |
| `EditScript.len()`, `get(i)`, `is_empty()` | | Its runs, and whether the inputs differ |
| `EditScript.changed_lines()` | `fn() -> i64` | Deleted plus inserted lines: the edit distance |
| `EditRange` | `struct { kind, old_start, old_len, new_start, new_len }` | One run; Delete has `new_len` 0, Insert `old_len` 0 |
| `format_hunks` | `s.format_hunks(old: [StrView], new: [StrView], context: i64) -> String` | The hunk body, no file headers |
| `format_patch` | `s.format_patch(old_header, new_header, old, new, context) -> String` | Headers plus hunks; empty when the inputs are equal |
| `DEFAULT_CONTEXT` | `const i64 = 3` | git's default context |
| `MAX_EDIT_DISTANCE` | `const i64 = 4096` | The Myers cap: beyond it a region is replaced wholesale |

---

### xdiff

**Module**: `ritzlib.xdiff`

`changes(old, new)` is the change list `git merge-file` walks: xdiff's own
preprocessing (lines with no counterpart are marked changed before the
split), its tie-breaking among equally short scripts, and its group slide.
`ritzlib.diff` gives the script the unified formatter shows; the two agree on
the edit distance but not always on which repeated lines pair up, and a
three-way merge's conflicts depend on that pick. `ritzlib.merge3` uses this
list.

```ritz
import ritzlib.gvec
import ritzlib.span
import ritzlib.xdiff

[[test]]
fn test_xdiff_example() -> i32
    var old: Vec<i64> = vec_new<i64>()
    old.push(1)
    old.push(2)
    var new: Vec<i64> = vec_new<i64>()
    new.push(1)
    new.push(3)
    let runs: Vec<XChange> = changes<i64>(span_from_vec<i64>(@old),
                                          span_from_vec<i64>(@new))
    assert runs.len() == 1
    assert runs.get(0).old_len() == 1
    0
```

| Item | Signature | Description |
|------|-----------|-------------|
| `changes<T: Eq + Hash>` | `fn(old: [T], new: [T]) -> Vec<XChange>` | xdiff's runs turning `old` into `new` |
| `XChange.old_start()`, `old_len()` | `fn() -> i64` | The run's span in the old file |
| `XChange.new_start()`, `new_len()` | `fn() -> i64` | Its span in the new file |

---

### merge3

**Module**: `ritzlib.merge3`

`merge3(base, ours, theirs, opts)` merges two lines of development from a
common ancestor, line by line. It reproduces `git merge-file`: both sides
are diffed against the ancestor with xdiff's own split, a change that ends
before the other side's next one is taken whole, the same change on both
sides is taken once, and anything overlapping becomes a conflict block.
Conflicts are refined against each other and near-touching ones are joined
exactly as git does by default.

`MergeOptions` selects the conflict style (`Merge`, `Diff3` with the
ancestor section, or `ZDiff3` with the shared lines trimmed), a favor
(`Ours`, `Theirs`, `Union`) instead of markers, the marker width and the
three labels. `MergeResult` owns the merged text and reports how many
conflict blocks remain; nothing in the merge can fail.

```ritz
import ritzlib.merge3

[[test]]
fn test_merge3_example() -> i32
    let result: MergeResult = merge3("a\nb\nc\n", "a\nours\nc\n",
                                     "a\ntheirs\nc\n",
                                     merge_options_default())
    assert result.has_conflicts()
    assert result.conflict_count() == 1
    0
```

| Item | Signature | Description |
|------|-----------|-------------|
| `merge3` | `fn(base: StrView, ours: StrView, theirs: StrView, opts: MergeOptions) -> MergeResult` | Three-way line merge, git's semantics |
| `merge_options_default()` | `fn() -> MergeOptions` | Merge style, seven-byte markers, no labels, conflicts kept |
| `MergeOptions.set_style` | `fn(@&MergeOptions, style: MergeStyle)` | `Merge`, `Diff3` or `ZDiff3` |
| `MergeOptions.set_favor` | `fn(@&MergeOptions, favor: MergeFavor)` | Resolve conflicts to `Ours`, `Theirs` or `Union` |
| `MergeOptions.set_marker_size` | `fn(@&MergeOptions, size: i64)` | Marker width; zero or less uses 7 |
| `MergeOptions.set_labels` | `fn(@&MergeOptions, ours, base, theirs: StrView)` | The text after each marker |
| `MergeResult.text()` | `fn() -> StrView` | The merged text, owned by the result |
| `MergeResult.conflict_count()`, `has_conflicts()` | `fn() -> i64`, `fn() -> bool` | Conflict blocks left in it |
| `DEFAULT_MARKER_SIZE` | `const i64 = 7` | git's marker width |

---

### heap

**Module**: `ritzlib.heap`

`BinaryHeap<T: Ord>` is a priority queue on a `Vec<T>`: a **max-heap**, so
`pop` returns the greatest element by `T`'s `compare` (`ritzlib.cmp`'s `Ord`)
and `peek` lends it. `push` and `pop` cost O(log n); `heap_from_vec` orders an
existing `Vec` in O(n) by heapifying. The heap owns its elements and releases
them when it drops, unlike a bare `Vec<T>`, which frees only its buffer.

Ordering is total but **not stable**: elements that compare `Equal` come out
in no promised order. Break a tie by pairing the key with a sequence number,
as git's commit queue does (and Deckard will): a heap of `Task` below pops the
newest commit first among equal priorities.

A **min-heap** is a heap of `Reverse<T>`: `push(reverse_new(x))`, and a popped
`Reverse` gives `x` back with `into_inner()`.

```ritz
import ritzlib.cmp
import ritzlib.gvec
import ritzlib.heap { BinaryHeap, heap_new, heap_from_vec, Reverse, reverse_new }

struct Task
    priority: i64
    seq: i64            # rises as tasks arrive: the newest wins a tie

impl Ord for Task
    fn compare(self: @Task, other: @Task) -> Ordering
        let by_priority: Ordering = cmp_i64(self.priority, other.priority)
        if by_priority.is_ne()
            return by_priority
        cmp_i64(self.seq, other.seq)

[[test]]
fn test_heap_example() -> i32
    var urgent: BinaryHeap<Task> = heap_new<Task>()
    urgent.push(Task { priority: 1, seq: 0 })
    urgent.push(Task { priority: 9, seq: 1 })
    match urgent.peek()
        Some(top) =>
            assert top.priority == 9, "the highest priority is the root"
        None =>
            assert false, "the heap has a task"
    match urgent.pop()
        Some(task) =>
            assert task.priority == 9
        None =>
            assert false, "the heap pops"

    var smallest: BinaryHeap<Reverse<i64>> = heap_new<Reverse<i64>>()
    smallest.push(reverse_new<i64>(5))
    smallest.push(reverse_new<i64>(2))
    match smallest.pop()
        Some(r) =>
            assert r.into_inner() == 2
        None =>
            assert false, "the min-heap pops"

    var ns: Vec<i64> = vec_new<i64>()
    ns.push(3)
    ns.push(1)
    let ordered: BinaryHeap<i64> = heap_from_vec<i64>(ns)
    let sorted: Vec<i64> = ordered.into_sorted_vec()
    assert sorted.get(0) == 1 and sorted.get(1) == 3
    0
```

| Item | Signature | Description |
|------|-----------|-------------|
| `BinaryHeap<T: Ord>` | `struct` on `Vec<T>` | A max-heap priority queue, owning `T` |
| `heap_new<T>` | `fn() -> BinaryHeap<T>` | An empty heap |
| `heap_from_vec<T: Ord>` | `fn(items: Vec<T>) -> BinaryHeap<T>` | Take the Vec and heapify, O(n) |
| `h.len()` | `fn() -> i64` | Element count |
| `h.is_empty()` | `fn() -> bool` | True when no element is held |
| `h.peek()` | `fn() -> Option<@T>` | The greatest element, borrowed; `None` when empty |
| `h.push(item)` | `fn(item: T) -> bool` | Add, O(log n); false only when allocation fails |
| `h.pop()` | `fn() -> Option<T>` | Remove and return the greatest; `None` when empty |
| `h.into_sorted_vec()` | `fn() -> Vec<T>` | Consume the heap; every element ascending, O(n log n) |
| `Reverse<T>` | `struct` | A value ordered the other way round: a min-heap |
| `reverse_new<T>` | `fn(value: T) -> Reverse<T>` | Wrap a value with reversed order |
| `r.inner()` | `fn() -> @T` | Borrow the wrapped value |
| `r.into_inner()` | `fn() -> T` | The wrapped value, by value; consumes the `Reverse` |
| `sort_by<T, C>` | `fn(v: @&Vec<T>, context: @&C, compare: fn(@&C, @T, @T) -> Ordering)` | Stable sort by an infallible comparison |
| `try_sort_by<T, C, E>` | `fn(v: @&Vec<T>, context: @&C, compare: fn(@&C, @T, @T) -> Result<Ordering, E>) -> Result<(), E>` | Stable sort by a comparison that may stop it |
| `sorted_views` | `fn(texts: @Vec<String>) -> Vec<StrView>` | Views of `texts` in byte order, borrowed from them: walks owned names (`list_dir`'s) in order without moving the Strings |

---

### btree

**Module**: `ritzlib.btree`

`BTreeMap<K: Ord, V>` is a sorted map: keys stay in `K`'s `compare` order
(`ritzlib.cmp`'s `Ord`), so iteration, `first`/`last`, `pop_first`/`pop_last`
and bounded ranges need no sorting. Lookup, insert and remove are O(log n).
`BTreeSet<K>` is the same tree with no value, for membership.

The tree is a B-tree of order B = 6: a node holds at most 11 entries and 12
children, and every non-root node at least 5 entries. Nodes live in an
`Arena` and are referred to by `Handle`, not by pointers, so the map is
move-only and drops the keys and values it still holds at scope end.
`is_valid` checks every invariant and is meant for tests and debugging.

`Bound` names a range end: `Unbounded` is open, `Included(k)` and `Excluded(k)`
are closed and open. A range walk yields the entries smallest key first and
stops at the upper bound.

```ritz
import ritzlib.btree { BTreeMap, BTreeMapIter, BTreeMapRange, Bound, btreemap_new }

[[test]]
fn test_btree_example() -> i32
    var m: BTreeMap<i64, i64> = btreemap_new<i64, i64>()
    m.insert(2, 20)
    m.insert(1, 10)
    m.insert(3, 30)
    match m.get(1)
        Some(v) =>
            assert *v == 10, "get finds the value"
        None =>
            assert false, "1 is present"

    var it: BTreeMapIter<i64, i64> = m.iter()
    var sum: i64 = 0
    loop
        match it.next()
            Some(e) => sum = sum + *e.key
            None => break
    assert sum == 6, "every key once, in order"

    var wins: BTreeMapRange<i64, i64> = m.range(Excluded(1), Included(3))
    var seen: i64 = 0
    loop
        match wins.next()
            Some(e) => seen = seen + *e.value
            None => break
    assert seen == 50, "1 < key <= 3"

    match m.pop_first()
        Some(e) =>
            assert e.key == 1 and e.value == 10, "the smallest goes first"
        None =>
            assert false, "the map is not empty"
    assert m.len() == 2 and m.is_valid()
    0
```

| Item | Signature | Description |
|------|-----------|-------------|
| `BTreeMap<K: Ord, V>` | `struct` | A sorted map, owning its keys and values |
| `btreemap_new<K, V>` | `fn() -> BTreeMap<K, V>` | An empty map |
| `m.insert(key, value)` | `fn(key: K, value: V) -> Option<V>` | Insert or replace; `Some(old)` when the key was present |
| `m.get(key)` | `fn(key: K) -> Option<@V>` | The value, lent, or `None` |
| `m.get_mut(key)` | `fn(key: K) -> Option<@&V>` | The value, borrowed in place, or `None` |
| `m.remove(key)` | `fn(key: K) -> Option<V>` | Remove and return the value, or `None` |
| `m.contains(key)` | `fn(key: K) -> bool` | Whether the key is present |
| `m.first()` | `fn() -> Option<EntryRef<K, V>>` | The smallest entry, lent, or `None` |
| `m.last()` | `fn() -> Option<EntryRef<K, V>>` | The largest entry, lent, or `None` |
| `m.pop_first()` | `fn() -> Option<Entry<K, V>>` | Remove and return the smallest entry |
| `m.pop_last()` | `fn() -> Option<Entry<K, V>>` | Remove and return the largest entry |
| `m.iter()` | `fn() -> BTreeMapIter<K, V>` | A walk over every entry, smallest first |
| `m.range(lower, upper)` | `fn(Bound<K>, Bound<K>) -> BTreeMapRange<K, V>` | A walk over the entries the bounds admit |
| `m.range_inclusive(lo, hi)` | `fn(K, K) -> BTreeMapRange<K, V>` | The entries with `lo <= key <= hi` |
| `m.range_exclusive(lo, hi)` | `fn(K, K) -> BTreeMapRange<K, V>` | The entries with `lo <= key < hi` |
| `m.len()` | `fn() -> i64` | Entry count |
| `m.is_empty()` | `fn() -> bool` | True when no entry is held |
| `m.is_valid()` | `fn() -> bool` | Check every B-tree invariant, O(n) |
| `BTreeSet<K: Ord>` | `struct` | A sorted set, owning its keys |
| `btreeset_new<K>` | `fn() -> BTreeSet<K>` | An empty set |
| `s.insert(key)` | `fn(key: K) -> bool` | Add; true when it was new |
| `s.remove(key)` | `fn(key: K) -> bool` | Remove; true when it was there |
| `s.contains(key)` | `fn(key: K) -> bool` | Whether the key is present |
| `s.first()` / `s.last()` | `fn() -> Option<@K>` | The smallest or largest key, lent |
| `s.pop_first()` / `s.pop_last()` | `fn() -> Option<K>` | Remove and return the smallest or largest key |
| `s.iter()` | `fn() -> BTreeSetIter<K>` | A walk over the keys, smallest first |
| `s.range(lower, upper)` | `fn(Bound<K>, Bound<K>) -> BTreeSetRange<K>` | A walk over the keys the bounds admit |

A walk yields an `EntryRef<K, V>` whose `key` and `value` are shared
references into the map; they are valid until the map is mutated. The
compiler does not track that borrow, so finish a walk before changing the map.
`pop_first` and `pop_last` return an owned `Entry<K, V>` instead.

---

### cmp

**Module**: `ritzlib.cmp` (core, bare)

`Ordering`, what every three-way compare returns (`StrView.cmp`, `Span<u8>`'s `cmp`,
`cmp_i64`) in place of C's -1/0/1 `i32`.

```ritz
import ritzlib.cmp

fn sign(n: i64) -> i64
    match cmp_i64(n, 0)
        Less => -1
        Equal => 0
        Greater => 1

[[test]]
fn test_cmp_example() -> i32
    assert sign(-5) == -1
    assert cmp_i64(1, 2).is_lt() and cmp_i64(2, 2).is_ge()
    assert cmp_i64(1, 2).reverse() == Ordering.Greater
    0
```

| Item | Signature | Description |
|------|-----------|-------------|
| `Ordering` | `enum { Less, Equal, Greater }` | A three-way result |
| `o.is_eq()`, `o.is_ne()` | `fn() -> bool` | `Equal` / not `Equal` |
| `o.is_lt()`, `o.is_le()` | `fn() -> bool` | `Less` / not `Greater` |
| `o.is_gt()`, `o.is_ge()` | `fn() -> bool` | `Greater` / not `Less` |
| `o.reverse()` | `fn() -> Ordering` | `Less` and `Greater` swapped |
| `Ord` | `trait { fn compare(self: @Self, other: @Self) -> Ordering }` | A total order, what `ritzlib.sort` needs; `i64` has one. `compare`, not `cmp`: `StrView` already has a `cmp` |
| `cmp_i64` | `fn(a: i64, b: i64) -> Ordering` | Compare two integers |

---

### children

**Module**: `ritzlib.children` (hosted, no imports)

`Children<C>`, a generic trait (LANGUAGE_SPEC §12.3): a value that takes
children of type `C`, one `add_child` at a time. A tree builder implements it
for the child type it takes, and the trailing child block calls it once per
child line. A generic asks for it as `P: Children<C>`, and `C` is inferred from
`P`'s impl.

```ritz
import ritzlib.children

struct Tally
    sum: i64

impl Children<i64> for Tally
    fn add_child(self: @&Tally, child: i64)
        self.sum += child

fn add_two<C, P: Children<C>>(parent: @&P, a: C, b: C)
    parent.add_child(a)
    parent.add_child(b)

[[test]]
fn test_children_example() -> i32
    var t = Tally { sum: 0 }
    add_two(@&t, 2, 5)
    assert t.sum == 7
    0
```

| Item | Signature | Description |
|------|-----------|-------------|
| `Children<C>` | `trait { fn add_child(self: @&Self, child: C) }` | Takes `child`, which it owns from then on |

---

### span

**Module**: `ritzlib.span`

Non-owning view into contiguous memory. Zero-cost abstraction.

```ritz
struct Span<T>
    ptr: *T        # Pointer to first element (not owned)
    len: i64       # Number of elements
```

**Constructors**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `span_empty` | `fn<T>() -> Span<T>` | Create empty span |
| `span_from_ptr` | `fn<T>(ptr: *T, len: i64) -> Span<T>` | From raw pointer |
| `span_from_vec` | `fn<T>(v: @Vec<T>) -> Span<T>` | From Vec |
| `span_from_strview` | `fn(sv: StrView) -> Span<u8>` | Same bytes as a StrView, no copy |
| `span_literal` | `fn(ptr: *u8, len: i64) -> Span<u8>` | From literal with known length |

**Methods** (`impl<T> Span<T>`, AGAST #4445):

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.len()` | `fn() -> i64` | Get length |
| `s.is_empty()` | `fn() -> bool` | Check if empty |
| `s.get(idx)` | `fn(idx: i64) -> T` | Get element |
| `s.get_ptr(idx)` | `fn(idx: i64) -> *T` | Pointer to element `idx` |
| `s.as_ptr()` | `fn() -> *T` | Get raw pointer |
| `s.slice(start, end)` | `fn(start: i64, end: i64) -> Span<T>` | Sub-span `[start, end)` |
| `s.from(start)` | `fn(start: i64) -> Span<T>` | From `start` to the end |
| `s.to(end)` | `fn(end: i64) -> Span<T>` | From the beginning to `end` |
| `s.copy_from(src)` | `fn(src: Span<T>) -> i64` | Copy `min(s.len, src.len)` elements of `src` to the front of `s`, overlap-safe; returns the count. Replaces `memcpy`/`memmove` |
| `s.fill(v)` | `fn(v: T)` | Set every element to `v`. Replaces `memset` |
| `s.swap(i, j)` | `fn(i: i64, j: i64) -> bool` | Exchange the elements at `i` and `j` in place; `false` (nothing moves) when either is out of bounds. As `Vec.swap` |
| `s.as_bytes()` | `fn() -> Span<u8>` | The elements' bytes, `len * sizeof(T)` of them, viewing the same memory: read a file straight into a buffer of plain-data words |
| `s.zero()` | `fn()` | Zero every byte (`len * sizeof(T)`). Replaces `memzero(p, n)` |
| `s.secure_zero()` | `fn()` | Zero every byte with volatile stores the optimiser cannot remove: wipe keys with `key.secure_zero()`. Replaces `secure_zero(p, n)` |
| `s.is_zero()` | `fn() -> bool` | Whether every byte (`len * sizeof(T)`) is zero; true for an empty span. Replaces a hand-written "all zero" loop |

`span_slice(@s, start, end)` is `s.slice(start, end)`; it stays as a free fn
only because ritz1 looks the symbol up to detect `ritzlib.span`. Take the
first `n` with `s.to(n)` and skip `n` with `s.from(n)`.

**Byte operations** (`trait Bytes`, `impl Bytes for Span<u8>`, AGAST #4684):

`Span<u8>` has StrView's layout; each method delegates to the `StrView`
method of the same name. They are methods of a trait declared in
`span.ritz` because an inherent `impl Span<u8>` beside `impl<T> Span<T>` is
refused, while a trait impl on one instantiation is allowed in the trait's
file (LANGUAGE_SPEC §12). The methods resolve from the receiver's type, so a
selective `import ritzlib.span { Span }` reaches them too.

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.as_strview()` | `fn() -> StrView` | View the same bytes as a StrView (`span_from_strview` goes back) |
| `a.eq(@b)` | `fn(other: @Span<u8>) -> bool` | Compare equality |
| `a.cmp(@b)` | `fn(other: @Span<u8>) -> Ordering` | Bytewise order, as `StrView.cmp`. Replaces `memcmp` |
| `h.contains(@n)` | `fn(needle: @Span<u8>) -> bool` | Contains check |
| `s.starts_with(@p)` | `fn(prefix: @Span<u8>) -> bool` | Prefix check |
| `s.ends_with(@x)` | `fn(suffix: @Span<u8>) -> bool` | Suffix check |
| `h.find(@n)` | `fn(needle: @Span<u8>) -> i64` | Index of `n`, or `h.len` when absent |
| `s.find_byte(c)` | `fn(c: u8) -> i64` | Index of `c`, or `s.len` when absent |
| `s.count_byte(c)` | `fn(c: u8) -> i64` | How many bytes are `c`: all zero is `s.count_byte(0) == s.len` |

---

### bigint

**Module**: `ritzlib.bigint`

Arbitrary-precision signed integers with Python's integer semantics where
they differ from C's: `divmod_floor` rounds the quotient toward negative
infinity and gives the remainder the divisor's sign; `shr` is arithmetic;
`bit_and`/`bit_or`/`bit_xor`/`bit_not` treat a negative value as an infinite
two's complement. `divmod_trunc` is the C/Rust pair (quotient toward zero,
remainder takes the dividend's sign). Division by zero is a
`BigIntError.DivideByZero`, never a trap.

```ritz
import ritzlib.gvec { Vec }

struct BigInt
    negative: bool       # never true for zero
    limbs: Vec<u64>      # magnitude, little-endian, no trailing zero limb
```

**Constructors**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `bigint_zero` | `fn() -> BigInt` | Zero |
| `bigint_one` | `fn() -> BigInt` | One |
| `bigint_from_i64` | `fn(n: i64) -> BigInt` | Any i64, including `i64::MIN` |
| `bigint_from_u64` | `fn(n: u64) -> BigInt` | Any u64 |
| `bigint_from_decimal` | `fn(text: StrView) -> Result<BigInt, BigIntError>` | Decimal, optional sign |
| `bigint_from_radix` | `fn(text: StrView, radix: i64) -> Result<BigInt, BigIntError>` | Radix 2..=36, optional sign |

**Operators** (LANGUAGE_SPEC §7.13): `a + b`, `a - b`, `a * b` (Karatsuba above
32 limbs) and `-a`, with `+=`, `-=` and `*=`. Both operands are lent, so `a` and
`b` are still yours, and the result is a new `BigInt`. Through a reference, read
it first: `*r + *s`. Division and the shifts can fail, so they are methods.

**Methods** (`impl BigInt`):

| Method | Signature | Description |
|--------|-----------|-------------|
| `a.is_zero()` | `fn() -> bool` | Exactly zero |
| `a.is_negative()` | `fn() -> bool` | Less than zero |
| `a.sign()` | `fn() -> Sign` | `Negative`, `Zero` or `Positive` |
| `a.bit_length()` | `fn() -> i64` | Significant bits of the magnitude |
| `a.clone()` | `fn() -> BigInt` | Copy |
| `a.abs()` | `fn() -> BigInt` | Magnitude |
| `a.divmod_trunc(@b)` | `fn(other: @BigInt) -> Result<DivMod, BigIntError>` | Truncating quotient and remainder |
| `a.divmod_floor(@b)` | `fn(other: @BigInt) -> Result<DivMod, BigIntError>` | Floor quotient and remainder (Python) |
| `a.div_trunc(@b)`, `a.rem_trunc(@b)` | `fn(other: @BigInt) -> Result<BigInt, BigIntError>` | One half of `divmod_trunc` |
| `a.div_floor(@b)`, `a.rem_floor(@b)` | `fn(other: @BigInt) -> Result<BigInt, BigIntError>` | One half of `divmod_floor` |
| `a.pow(e)` | `fn(exponent: i64) -> Result<BigInt, BigIntError>` | `a^e`; `NegativeExponent` below zero |
| `a.shl(n)`, `a.shr(n)` | `fn(bits: i64) -> Result<BigInt, BigIntError>` | Left; arithmetic right; `NegativeShift` below zero |
| `a.bit_and(@b)`, `a.bit_or(@b)`, `a.bit_xor(@b)` | `fn(other: @BigInt) -> BigInt` | Two's-complement bitwise ops |
| `a.bit_not()` | `fn() -> BigInt` | `-a - 1` |
| `a.cmp(@b)` | `fn(other: @BigInt) -> Ordering` | Three-way comparison |
| `a.to_i64()` | `fn() -> Option<i64>` | None when it does not fit |
| `a.to_u64()` | `fn() -> Option<u64>` | None when negative or too large |
| `a.to_radix(r)` | `fn(radix: i64) -> Result<String, BigIntError>` | Radix 2..=36, lowercase |
| `a.to_decimal()` | `fn() -> String` | Decimal text |

`DivMod` has the fields `quotient` and `remainder`, both `BigInt`. A library
never ends the program: every failure is a `BigIntError` naming the cause.

```ritz
import ritzlib.bigint
import ritzlib.strview { StrView }

pub fn main() -> i32
    let a = match bigint_from_decimal("123456789012345678901234567890")
        Ok(v) => v
        Err(_) => bigint_zero()
    let b = bigint_from_i64(7)
    match a.divmod_floor(@b)
        Ok(dm) =>
            let text = dm.quotient.to_decimal()
            if text.as_view().eq("17636684144620811271604938270") and dm.remainder.is_zero()
                return 0
            return 1
        Err(_) => 2
```

---

## String Utilities

### strview

**Module**: `ritzlib.strview`

`StrView` is a borrowed `{ ptr: *u8, len: i64 }` view of UTF-8 bytes, and the
type of a bare `"..."` literal. It never allocates or frees, is not
NUL-terminated, and must not outlive the bytes it points at. Use `String`
(`ritzlib.string`) when you need to own or grow the text. Every method takes
the view by value; slicing returns a new view of the same bytes. The module
is bare (no allocator in its imports); for an owned NUL-terminated copy, use
`ritzlib.string`'s `string_from(sv)` and its `as_ptr()` (the `String`'s drop
frees it).

**Construction** (free fns; no method form):

| Function | Signature | Description |
|----------|-----------|-------------|
| `strview_empty` | `fn() -> StrView` | Empty view (`ptr` null, `len` 0) |
| `strview_from_ptr` | `fn(ptr: *u8, len: i64) -> StrView` | View `len` bytes at `ptr` |
| `strview_from_bytes` | `fn(bytes: Span<u8>) -> StrView` | View a byte span in place; the view must not outlive it |

**Methods** (`impl StrView`; call `s.method(...)`, the view by value):

Access / conversion:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.len()` | `fn() -> i64` | Length in bytes |
| `s.is_empty()` | `fn() -> bool` | `len == 0` |
| `s.get(idx)` | `fn(idx: i64) -> u8` | Byte at `idx` (unchecked) |
| `s.as_ptr()` | `fn() -> *u8` | Pointer to the first byte |
| `s.parse_i64()` | `fn() -> Option<i64>` | `parse_int<i64>(s, 10)` with the error dropped: `None` for empty, a bare sign, whitespace, junk or overflow. Trim first if needed |

Comparison:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.eq(t)` | `fn(t: StrView) -> bool` | Same length and bytes |
| `s.cmp(t)` | `fn(t: StrView) -> Ordering` | Bytewise order, bytes unsigned; a prefix sorts first (`ritzlib.cmp`) |
| `s.compare(@t)` | `fn(other: @StrView) -> Ordering` | `Ord`, as `cmp`: a `Vec<StrView>` sorts with `sort` |
| `s.eq_ignore_ascii_case(t)` | `fn(t: StrView) -> bool` | Equal with ASCII letters folded to one case; other bytes exact |
| `s.cmp_natural(t)` | `fn(t: StrView) -> Ordering` | Natural order: digit runs by value (`"img2"` < `"img10"`), other bytes as `cmp`; equal values spelled differently fall back to `cmp` |

Slicing (no allocation):

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.slice(start, end)` | `fn(start: i64, end: i64) -> StrView` | Bytes `[start, end)`, bounds clamped to `[0, len]`; empty if `start >= end` |
| `s.take(n)` | `fn(n: i64) -> StrView` | First `n` bytes (all if `n >= len`, none if `n <= 0`) |
| `s.skip(n)` | `fn(n: i64) -> StrView` | Everything after the first `n` bytes (nothing if `n >= len`, everything if `n <= 0`) |
| `s.trim_start()` | `fn() -> StrView` | Drop leading space, `\t`, `\n`, `\r` |
| `s.trim_end()` | `fn() -> StrView` | Drop trailing whitespace |
| `s.trim()` | `fn() -> StrView` | Both ends |
| `s.trim_start_byte(c)` | `fn(c: u8) -> StrView` | Drop the leading run of byte `c` (none: the whole view) |
| `s.trim_end_byte(c)` | `fn(c: u8) -> StrView` | Drop the trailing run of byte `c` (none: the whole view) |
| `s.split_digits()` | `fn() -> SplitPair` | `before`: the leading ASCII decimal digits (maybe empty); `after`: the rest. Read the number with `p.before.parse_i64()` |
| `s.split_once(delim)` | `fn(delim: u8) -> Option<SplitPair>` | Split at the first `delim`: `Some` of `{before, after}`, the delimiter in neither (either may be empty), or `None` when `delim` is absent |
| `s.split(sep)` | `fn(sep: u8) -> SplitIter` | Every piece between `sep`s, in order, as views into `s`: `it.next()` is `Some(piece)` until the last, then `None`. Empty pieces count, so `""` gives one empty piece and `"a,,b"` gives `a`, `""`, `b`. No allocation |
| `SplitIter` | `struct` | The iterator `s.split(sep)` returns: the text not yet split and the separator. A copy type that borrows `s`, so it must not outlive it |
| `it.next()` | `fn(self: @&SplitIter) -> Option<StrView>` | The next piece, a view into the split text; `None` once the piece after the last separator has been given, and on every call after |

Search:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.starts_with(p)` | `fn(p: StrView) -> bool` | Prefix test |
| `s.ends_with(p)` | `fn(p: StrView) -> bool` | Suffix test |
| `s.contains(t)` | `fn(t: StrView) -> bool` | Substring test; an empty needle is always found |
| `s.find(t)` | `fn(t: StrView) -> i64` | First index of `t`, or `len` when absent (0 for an empty needle) |
| `s.rfind(t)` | `fn(t: StrView) -> i64` | Last index of `t`, or `len` when absent |
| `s.find_byte(c)` | `fn(c: u8) -> i64` | First index of byte `c`, or `len` when absent |
| `s.offset_of(v)` | `fn(v: StrView) -> Option<i64>` | Where view `v` starts inside `s` (`0..=len`), or `None` when `v` is not a view into `s`: a position, not a search (equal bytes elsewhere don't count) |

The constructors stay free functions: they have no method form (LARB R66).

**Example**:
```ritz
import ritzlib.option
import ritzlib.cmp
import ritzlib.strview

# "key = value" -> the value as an i64, or None
fn config_int(line: StrView, key: StrView) -> Option<i64>
    match line.split_once('=')
        Some(p) =>
            if not p.before.trim().eq(key)
                return None
            (p.after.trim()).parse_i64()
        None => None

[[test]]
fn test_strview_example() -> i32
    let port = match config_int("  port = 8080 ", "port")
        Some(n) => n
        None => -1
    assert port == 8080
    assert config_int("port = 80x", "port").is_none()
    let path = "/usr/lib/libc.so"
    let base = path.skip(path.rfind("/") + 1)
    assert base.eq("libc.so")
    assert path.starts_with("/usr") and path.ends_with(".so")
    assert ("abc").cmp("abd") == Ordering.Less
    assert path.find_byte('l') == 5
    assert path.len() == 16
    0
```

---

### cstr

**Module**: `ritzlib.cstr`

C interop only; `StrView`/`String` everywhere else (AGAST #4688). The one module
that names a NUL-terminated `*u8`, for argv/envp, syscalls and C APIs.

| Function | Signature | Description |
|----------|-----------|-------------|
| `strlen` | `fn(s: *u8) -> i64` | Bytes before the NUL |
| `streq` | `fn(a: *u8, b: *u8) -> bool` | Equal C strings |
| `strneq` | `fn(a: *u8, b: *u8, n: i64) -> bool` | First `n` bytes equal (or both end first) |
| `strview_from_cstr` | `fn(cstr: *u8) -> StrView` | View a NUL-terminated string, without the NUL |
| `string_from_cstr` | `fn(cstr: *u8) -> String` | Owned copy of a C string |
| `cstr_of` | `fn(s: @&String) -> *u8` | The String's own NUL-terminated buffer |
| `eprints_cstr` | `fn(s: *u8)` | Print a C string to stderr. Prefer `eprints` |
| `eprintln_cstr` | `fn(s: *u8)` | Print a C string and newline to stderr. Prefer `eprintln` |

### str

**Module**: `ritzlib.str`

The libc memory symbols. The byte predicates (`isdigit` .. `tolower`) are
[ascii](#ascii)'s `ascii_is_digit` .. `ascii_to_lower`. The C-string API is in
[cstr](#cstr); `strcmp`, `strcpy`, `strcat`, `strchr`, `strstr` and `atoi` are
gone (AGAST #4688). New code uses `StrView` (`ritzlib.strview`, borrowed) and
`String` (`ritzlib.string`, owned).

| Gone from `str` | Use instead |
|-------|-------------|
| `strcmp` | `s.cmp(t) -> Ordering` |
| `strchr` | `s.find_byte(c)` |
| `strrchr` | `s.rfind(t)` |
| `strstr` | `s.find(t)`, `s.contains(t)` |
| `memcpy`, `memmove`, `memset`, `memcmp` | `dst.copy_from(src)`, `s.fill(b)`, `a.cmp(@b)` on a `Span` |
| `bzero`, `explicit_bzero` | `s.zero()`, `s.secure_zero()` on a `Span` |
| `strcpy`, `strncpy` | `string_from` (a `String` owns its copy); `s.take(n)` to bound it |
| `strcat` | `s.push_str(v)`, `s.push_string(other)` |
| `atoi` | `parse_int<T>(s, 10) -> Result<T, ParseIntError>`, or `s.parse_i64() -> Option<i64>`: an error for empty, junk or overflow, where `atoi` returned 0 or a prefix |
| `isdigit` .. `tolower` | `ascii_is_digit` .. `ascii_to_lower` ([ascii](#ascii)) |
| `itoa` (deleted, AGAST #4685) | `s.push_i64(n) -> bool` / `string_from_i64` / `{n}`; `fmt_i64_into(@buf, n)` with no allocation |
| `String.push_cstr`, `Vec.push_str(*T)` | `s.push_str(v)` / `v.push_view(sv)` |
| `String.eq_cstr`, `StrView.eq_cstr` | `s.eq(t)` / `==` |
| `StrView.starts_with_cstr` | `s.starts_with("...")` |
| `StrView.as_cstr_unchecked` | `string_from(sv)` then `cstr_of(@&s)` |
| `Vec.as_str` | `strview_from_ptr(v.data, v.len)` |

`memset`/`memcpy`/`memcmp`/`bcmp`/`memmove` stay here because the compiler
emits calls to those symbols.

**Memory Operations**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `memset` | `fn(dest: *u8, c: u8, n: i64) -> *u8` | Fill memory |
| `memcpy` | `fn(dest: *u8, src: *u8, n: i64) -> *u8` | Copy memory |
| `memcmp` | `fn(a: *u8, b: *u8, n: i64) -> i32` | Compare memory |

---

### ascii

**Module**: `ritzlib.ascii`

One byte's ASCII meaning: its class, its case, its value as a digit. A byte
at or above 0x80 is in no class and keeps its case. Free functions with the
`ascii_` prefix, since `u8` takes no `impl`; each is a `fn(u8) -> bool` where
a predicate is wanted, so `b.take_while(ascii_is_digit)` works. Bare (no
allocator, no syscalls), so freestanding code uses it too.

| Function | Signature | Description |
|----------|-----------|-------------|
| `ascii_is_digit` | `fn(c: u8) -> bool` | `0-9` |
| `ascii_is_hex` | `fn(c: u8) -> bool` | `0-9`, `a-f`, `A-F` |
| `ascii_is_alpha` | `fn(c: u8) -> bool` | `A-Z`, `a-z` |
| `ascii_is_alnum` | `fn(c: u8) -> bool` | A letter or a digit |
| `ascii_is_ident_start` | `fn(c: u8) -> bool` | A letter or `_`: what can start an identifier |
| `ascii_is_ident` | `fn(c: u8) -> bool` | A letter, a digit or `_` |
| `ascii_is_octal` | `fn(c: u8) -> bool` | `0-7` |
| `ascii_is_binary` | `fn(c: u8) -> bool` | `0` or `1` |
| `ascii_is_upper` | `fn(c: u8) -> bool` | `A-Z` |
| `ascii_is_lower` | `fn(c: u8) -> bool` | `a-z` |
| `ascii_is_space` | `fn(c: u8) -> bool` | POSIX white space: space, tab, LF, VT, FF, CR |
| `ascii_is_json_space` | `fn(c: u8) -> bool` | JSON's white space (RFC 8259): space, tab, LF, CR |
| `ascii_is_blank` | `fn(c: u8) -> bool` | Space or tab |
| `ascii_is_control` | `fn(c: u8) -> bool` | `0x00-0x1f` and DEL |
| `ascii_is_graphic` | `fn(c: u8) -> bool` | Visible: `!` to `~` |
| `ascii_is_print` | `fn(c: u8) -> bool` | Visible or space: ` ` to `~` |
| `ascii_is_punct` | `fn(c: u8) -> bool` | Visible, not a letter or digit |
| `ascii_to_lower` | `fn(c: u8) -> u8` | An upper-case letter lowered; any other byte as it is |
| `ascii_to_upper` | `fn(c: u8) -> u8` | A lower-case letter raised; any other byte as it is |
| `ascii_digit_value` | `fn(c: u8, radix: i64) -> Option<u8>` | `c`'s value in `radix` 2..36 (letters 10..35, either case); None when it is no digit of the radix, or the radix is out of range |
| `ascii_hex_value` | `fn(c: u8) -> Option<u8>` | A hex digit's value 0..15, either case |
| `ascii_hex_digit` | `fn(v: u8, upper: bool) -> u8` | The hex digit for `v`'s low four bits: `b >> 4` and `b` are a byte's two |

```ritz
import ritzlib.ascii { ascii_hex_value, ascii_is_space }
import ritzlib.option { Option }
import ritzlib.strview { StrView }

# The byte a `%XX` escape at `at` spells, or None.
fn percent_byte(text: StrView, at: i64) -> Option<u8>
    if at + 2 >= text.len or text.get(at) != '%'
        return None
    let hi: u8 = match ascii_hex_value(text.get(at + 1))
        Some(v) => v
        None => return None
    let lo: u8 = match ascii_hex_value(text.get(at + 2))
        Some(v) => v
        None => return None
    Some((hi << 4) | lo)

# The number of white-space bytes in `text`.
fn spaces(text: StrView) -> i64
    var n: i64 = 0
    for b in text
        if ascii_is_space(b)
            n += 1
    n
```

---

### path_norm

**Module**: `ritzlib.path_norm` (core, bare)

Lexical path normalisation with no heap: the one implementation of what a
path means. `ritzlib.path`'s `path_resolve` and the Harland kernel's path
syscalls both call it, so userspace and the kernel agree on every path.
`..` drops the name before it (and stays at the root), `.` and empty names
change nothing, and the result is absolute with no trailing `/`. The form
is written at the start of the caller's `[u8]` and returned as a view of it;
it must be shorter than the buffer. Only the finished path needs room: a
long name that a later `..` drops takes none.

| Function | Signature | Description |
|----------|-----------|-------------|
| `path_normalize_into` | `fn(cwd: StrView, path: StrView, buf: [u8]) -> Result<StrView, PathNormError>` | `path` against `cwd` (ignored when `path` is absolute); `Empty`, `BadCwd` or `TooLong` |
| `path_holds` | `fn(dir: StrView, path: StrView) -> bool` | whether the normal absolute `path` is `dir` or below it, by whole names: `/home` holds `/home/x`, not `/homely` |

```ritz
import ritzlib.path_norm
import ritzlib.result

fn path_norm_example() -> i64
    var buf: [64]u8
    match path_normalize_into("/home/user", "../etc/./motd", @buf)
        Ok(normal) => normal.len    # 14: "/home/etc/motd"
        Err(_) => -1
```

---

### path

**Module**: `ritzlib.path`

Paths as owned Strings, over `path_norm`, and the process's working
directory. Every failure is an `Errno`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `path_resolve` | `fn(cwd: StrView, path: StrView) -> Result<String, Errno>` | `path` against `cwd`, normal and absolute; no syscall |
| `path_absolute` | `fn(path: StrView) -> Result<String, Errno>` | `path` against the working directory |
| `current_dir` | `fn() -> Result<String, Errno>` | the working directory, absolute, without a NUL |
| `path_below` | `fn(dir: StrView, path: StrView) -> Option<StrView>` | the part of `path` under `dir`, a view; None when it is not below |
| `path_relative` | `fn(dir: StrView, path: StrView) -> Result<String, Errno>` | `path` as written from the directory `dir` (`../../c/d`, `.` for `dir` itself); both absolute, normalised first; no syscall |

```ritz
import ritzlib.errno
import ritzlib.path
import ritzlib.result
import ritzlib.string

fn current_dir_example() -> i64
    match current_dir()
        Ok(dir) => dir.len()    # "/home/user" is 10
        Err(_) => -1
```

---

### fmt.digits

**Module**: `ritzlib.fmt.digits` (core)

The one integer digit routine. Every ritzlib integer formatter (`print("{n}")`
interpolation, `eprint_int`, `String.push_i64`, `string_from_hex`,
`IoVecBuilder.append_int`/`append_uint`, `ritzlib.fmt`'s Display) calls it, so all of them
handle i64's minimum (AGAST #1856). Each writes into a caller `[u8]` and
returns a `StrView` of the digits at its start; it writes no NUL. The span
must hold the widest result (`FMT_DEC_MAX` 20, `FMT_HEX_MAX` 16,
`FMT_RADIX_MAX` 64): a shorter one ends the program through
`ritz_platform_fatal(.., 101)` whatever the value, rather than writing past it
(AGAST #4685; they took a bare `*u8`). Pass an array as `@buf`. Text being
built goes through `String.push_i64` or `{n}` instead. It needs no imports
(a freestanding image defines `ritz_platform_fatal`), so freestanding code can
use it too. It was `ritzlib.fmt` until AGAST #201 made that name the hosted
formatting surface below.

| Function | Signature | Description |
|----------|-----------|-------------|
| `fmt_i64_into` | `fn(buf: [u8], n: i64) -> StrView` | Decimal with `-` when negative; needs 20 bytes |
| `fmt_u64_into` | `fn(buf: [u8], n: u64) -> StrView` | Unsigned decimal; needs 20 bytes |
| `fmt_u64_hex_into` | `fn(buf: [u8], n: u64) -> StrView` | Lowercase hex, no `0x`, no leading zeros; needs 16 bytes |
| `fmt_u64_radix_into` | `fn(buf: [u8], n: u64, radix: u64, upper: bool) -> StrView` | Base 2..16, `upper` for `A`..`F`; needs 64 bytes |

```ritz
import ritzlib.fmt.digits

fn fmt_example() -> i64
    var buf: [20]u8
    let digits: StrView = fmt_i64_into(@buf, -9223372036854775807 - 1)
    digits.len   # 20: "-9223372036854775808"
```

---

### fmt.fill

**Module**: `ritzlib.fmt.fill` (core)

`Fill` is a `format_into` sink over a `[u8]` the caller owns, for code with
no allocator, such as a freestanding kernel building a file's text. Bytes past
the buffer's end are dropped and remembered: `done` is `None` when the text
did not fit, and `view` holds the part that did. A `Fill` must not outlive
its buffer.

| Item | Signature | Description |
|------|-----------|-------------|
| `fill_into` | `fn(out: [u8]) -> Fill` | A Fill writing from `out`'s start |
| `Fill.push_bytes` | `fn(self: @&Fill, data: Span<u8>)` | The sink: as much of `data` as still fits |
| `Fill.view` | `fn(self: @Fill) -> StrView` | The text written so far, a view into the buffer |
| `Fill.done` | `fn(self: @Fill) -> Option<i64>` | The byte count; `None` when some text did not fit |

```ritz
import ritzlib.fmt.fill
import ritzlib.option

fn fill_example() -> i64
    var buf: [32]u8
    var out: Fill = fill_into(@buf)
    let kb: i64 = 65536
    format_into(@&out, "MemTotal: {kb} kB\n")
    out.done().unwrap_or(-1)   # 19
```

---

### fmt

**Module**: `ritzlib.fmt` (hosted)

Formatting and printing, in one import (AGAST #201, docs/V1_ABI_CLEANUP.md
Phase 2). It `pub import`s `ritzlib.fmt.digits`, `.spec`, `.writer`,
`.impls`, `.display` and `ritzlib.io` (for `println` / `eprintln`); `print`
and `eprint` are builtins ([LANGUAGE_SPEC §2.6](LANGUAGE_SPEC.md)).

**Writer** (`ritzlib.fmt.writer`). A byte sink: a fn pointer and the state it
needs. `write_str`, `write_byte`, `write_fill`, `write` and `writeln` return
`Result<(), Errno>` (AGAST #4930): a write that succeeds took every byte. A
full span is `NoSpc` and a String that can't grow is `NoMem`, both writing
nothing; an fd returns the kernel's errno, possibly after a partial write. The
sink they and the print builtins hand each piece to is a
`fn(@&Writer, StrView) -> Result<(), Errno>` under the same rule, so a program
can write its own. `w.len` counts the bytes of every write that succeeded. A Writer is a `format_into` sink: it has `push_bytes`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `stdout_writer` / `stderr_writer` | `fn() -> Writer` | fd 1 / fd 2 |
| `fd_writer` | `fn(fd: @Fd) -> Writer` | Any fd; short writes are retried |
| `string_writer` | `fn(s: @&String) -> Writer` | Appends to `*s` |
| `span_writer` | `fn(buf: Span<u8>) -> Writer` | Fills `buf`; a write that doesn't fit is `Err(NoSpc)` and writes nothing |
| `null_writer` | `fn() -> Writer` | Discards; `w.len` measures |
| `write` / `writeln` | `fn(w: @&Writer, s: StrView) -> Result<(), Errno>` | `s` (and a newline) to `w`; stops at the first error. With a placeholder in the literal it is the builtin, with the same Result (LANGUAGE_SPEC §2.6) |
| `format` | `fn(s: StrView) -> String` | `s` copied into a new String |

**Methods** (`impl Writer`, AGAST #4445):

| Method | Signature | Description |
|--------|-----------|-------------|
| `w.write_str(s)` | `fn(s: StrView) -> Result<(), Errno>` | Every byte of `s`, or the sink's error |
| `w.write_byte(b)` | `fn(b: u8) -> Result<(), Errno>` | One byte |
| `w.write_fill(b, n)` | `fn(b: u8, n: i64) -> Result<(), Errno>` | `b`, `n` times; an error may leave a prefix written |
| `w.push_bytes(data)` | `fn(data: Span<u8>) -> Result<(), FmtError>` | The `format_into` sink: every byte, or `FmtError.Io` with the sink's errno |
| `w.len()` | `fn() -> i64` | Bytes accepted so far |
| `w.view()` | `fn() -> StrView` | What a `span_writer` holds |

**Display and Debug** (`ritzlib.fmt.display`). `{v}` is Display and `{v:?}`
is Debug. A user type opts in with an impl; the methods need no `pub`
(§15.2). The generics `fmt_show`, `fmt_show_debug` and `fmt_show_with` call
them, and `fmt_show_with` pads any Display type to a spec's width. A type with
no `impl Debug` still prints as `{v:?}`, derived from its shape
(LANGUAGE_SPEC §2.6), but `fmt_show_debug`'s bound needs the impl.

```ritz
# ritzlib/fmt/display.ritz
import ritzlib.fmt.writer

pub trait Display
    fn show(self: @Self, w: @&Writer) -> Result<i64, FmtError>

pub trait Debug
    fn show_debug(self: @Self, w: @&Writer) -> Result<i64, FmtError>
```

`show` returns the bytes it wrote. `FmtError.Io(errno)` is a Writer that
refused a write (a full `span_writer` is `Io(NoSpc)`); `FmtError.BadSpec` is
a format spec outside the v1 set, or `?` given to `fmt_show_with`. A show
body propagates with `?`; `fmt_io` turns a Writer method's
`Result<(), Errno>` into one. A print stops at the first `Err`, whose errno
is the print's `Err` (`BadSpec` is `Errno.Inval`).

```ritz
import ritzlib.fmt
import ritzlib.span

struct Point
    x: i64
    y: i64

impl Display for Point
    fn show(self: @Point, w: @&Writer) -> Result<i64, FmtError>
        var n: i64 = fmt_show_strview("(", w)?
        n = n + fmt_show_i64(self.x, w)? + fmt_show_strview(", ", w)?
        Ok(n + fmt_show_i64(self.y, w)? + fmt_show_strview(")", w)?)

fn main() -> i32
    var buf: [32]u8
    var w: Writer = span_writer(span_from_ptr<u8>(@buf[0], 32))
    let p = Point { x: 3, y: 4 }
    fmt_show_with(@p, @&w, ">8")          # "  (3, 4)"
    fmt_show_i64_with(255, @&w, "08x")    # "000000ff"
    (w.len() - 16) as i32
```

**The built-in types** (`ritzlib.fmt.impls`). R36's revisit (#4294) lets
`ritzlib.fmt.display` — the trait's file — carry the real impls: `impl
Display` and `impl Debug` for `i8`..`i64`, `u8`..`u64`, `bool`, `StrView`,
`*u8` and `Span<u8>`, each body one of the fns below. The fns remain for the
`_with` spec forms: for each of `i8`..`i64`, `u8`..`u64`, `bool`, `strview`,
`string` (`@String`), `cstr` (`*u8`) and `bytes` (`Span<u8>`) there are three
fns: `fmt_show_T(v, w)`, `fmt_show_T_with(v, w, spec)` and
`fmt_debug_T(v, w)`. `String` also has the real `impl Display` and `impl
Debug`. Debug quotes text and escapes `"`, `\`, `\n`, `\t`, `\r` and other
bytes outside `' '`..`'~'` as `\xNN`; `Span<u8>` is `[1, 2, 255]`; integers
and `bool` are as Display. `f64` has the two impls and `fmt_show_f64` /
`fmt_debug_f64`, which print its shortest round-trip text (below); it has no
`_with` form because no radix or zero padding applies to it, though a width
still does.

**Specs** (`ritzlib.fmt.spec`). `fmt_spec_parse(spec: StrView) -> FmtSpec`
reads the v1 set: `x` `X` `b` `o`, a width before them with an optional
`0` for zero padding (`08x`), `<N` `>N` `^N`, and `?`. Anything else has
`ok == false`, and the `_with` fns then write nothing and return -1. Under
`x` `X` `b` `o` a negative signed value prints its two's complement at its own
width (`-1 as i8` is `ff`). A width never truncates.

### float

**Module**: `ritzlib.float` (hosted)

An f64 to and from decimal text, exactly (AGAST #5185). Parsing is correctly
rounded: the digits are compared with the two neighbouring f64 values through
a small bignum, never accumulated in f64 arithmetic, so `0.1`, the halfway
cases and the subnormal edge land on the right bits. Formatting is the
shortest decimal that reads back as the same value (Burger & Dybvig), handed
to the caller as data so each syntax can lay it out its own way. Neither
direction allocates, and neither uses `c"..."` or a status code.

| Function | Signature | Description |
|----------|-----------|-------------|
| `parse_f64` | `fn(s: StrView) -> Result<f64, ParseFloatError>` | An optional sign, then digits with an optional fraction and exponent, or `inf` / `infinity` / `nan` (case-insensitive). Nearest, ties to even. A magnitude past the range is the matching infinity; one that rounds to zero is the matching signed zero. `Empty` for no text, `Invalid(text)` otherwise |
| `decompose` | `fn(v: f64) -> FloatValue` | `Finite(Decimal)`, `Infinite(negative)` or `NaN` |
| `format_f64_into` | `fn(buf: [u8], v: f64) -> StrView` | The shortest text in `buf` (needs `FLOAT_TEXT_MAX` bytes). Plain for exponents -6..20 and scientific outside; `inf`, `-inf`, `nan` |
| `format_f64` | `fn(v: f64) -> String` | The same text, owned |
| `float_bits` / `float_from_bits` | `fn(v: f64) -> u64` / `fn(bits: u64) -> f64` | The IEEE-754 bit pattern, sign of zero and NaN payload included |

`Decimal` is the data a caller lays out itself: a `bool negative`, and
`count()`, `digit(i)` and `exponent()` such that the value is
`digit(0).digit(1)... * 10^exponent`. `count()` is 0 for zero.

```ritz
import ritzlib.float

fn main() -> i32
    match parse_f64("0.1")
        Ok(v) =>
            match decompose(v)
                FloatValue.Finite(d) =>
                    if d.count() == 1 and d.digit(0) == 1 and d.exponent() == -1 then 0 else 1
                _ => 1
        Err(_) => 1
```

`toml` parses its float tokens through `parse_f64`, so `1_0.0_1` is correctly
rounded rather than accumulated.

### ct

**Module**: `ritzlib.ct`

Constant-time comparison for secrets such as passwords and tokens (AGAST #1863).
`strcmp`/`memcmp` stop at the first differing byte, so their timing reveals
how much of a guess was right. `ct_eq` examines every byte of `a`, never
branches on the contents, and reports a length mismatch without an early exit.
Pass the untrusted input as `a` and the secret as `b`: the running time depends
only on `a.len`. Lengths, not NUL terminators, bound the comparison. tome's
`AUTH` uses it.

| Function | Signature | Description |
|----------|-----------|-------------|
| `ct_eq` | `fn(a: StrView, b: StrView) -> bool` | Equal length and contents, in constant time |

```ritz
import ritzlib.ct
import ritzlib.strview

fn password_ok(given: StrView) -> bool
    ct_eq(given, "hunter2")
```

---

### buf

**Module**: `ritzlib.buf`

Buffer utilities for parsing.

Text goes in as a `StrView` (a `"..."` literal) and comes out as a `StrView`
slice of the buffer's own bytes: zero-copy, never truncated. Predicates return
`bool`. Buffer and GrowBuf operations are impl methods: `@Buffer` is read-only,
`@&Buffer` moves the cursor; a method call on a local takes the receiver
automatically.

```ritz
import ritzlib.buf
import ritzlib.strview

fn key_of(line: StrView) -> StrView
    var b: Buffer = buf_new(line)
    b.skip_whitespace()
    let key: StrView = b.take_ident()
    b.skip_whitespace()
    if not b.match_char('=')
        return strview_empty()
    return key
```

#### Buffer (Read-Only View)

```ritz
struct Buffer
    data: *u8       # Pointer to data (not owned)
    len: i64        # Length of data
    pos: i64        # Current read position
```

**Initialization**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `buf_new` | `fn(s: StrView) -> Buffer` | Cursor at the start of `s` (borrows its bytes) |
| `buf_from` | `fn(data: Span<u8>) -> Buffer` | Cursor at the start of `data` (borrows it) |

`b.init(data)` and `b.from_str(s)` went with AGAST #4930: assign
`buf_from(data)` or `buf_new(s)` instead.

**Position**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.pos()` | `fn() -> i64` | Current position |
| `b.len()` | `fn() -> i64` | Total length |
| `b.remaining()` | `fn() -> i64` | Remaining bytes |
| `b.eof()` | `fn() -> bool` | At end? |
| `b.rest()` | `fn() -> StrView` | Unread bytes, as a slice |
| `b.save()` | `fn() -> i64` | Save position |
| `b.restore(pos)` | `fn(pos: i64)` | Restore position |

**Peek (Don't Advance)**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.peek()` | `fn() -> u8` | Peek current byte (0 at end) |
| `b.peek_at(offset)` | `fn(offset: i64) -> u8` | Byte at the cursor plus `offset`, or `0` when that byte is outside the buffer |
| `b.peek_view(n)` | `fn(n: i64) -> StrView` | Up to `n` bytes, as a slice |

**Consume (Advance)**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.advance()` | `fn() -> u8` | Read and advance |
| `b.advance_n(n)` | `fn(n: i64) -> i64` | Advance by up to `n` bytes; `0` when `n <= 0`. Returns how many the cursor moved |
| `b.skip(n)` | `fn(n: i64)` | Move the cursor `n` bytes on, stopping at the end; a count `<= 0` leaves it |

**Pattern Matching**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.match_char(c)` | `fn(c: u8) -> bool` | Consume `c` if next |
| `b.match_str(s)` | `fn(s: StrView) -> bool` | Consume `s` if next |
| `b.starts_with(s)` | `fn(s: StrView) -> bool` | Check prefix (no advance) |

**Skip Utilities**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.skip_whitespace()` | `fn() -> i64` | Skip space/tab/CR/LF |
| `b.skip_until(c)` | `fn(c: u8) -> i64` | Skip until char |
| `b.skip_while(pred)` | `fn(pred: fn(u8) -> bool) -> i64` | Skip a run matching `pred`; returns the count |

**Reads** (each returns a slice of the buffer's bytes, but `take_quoted`, which decodes into an owned `String`):

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.take_until(c)` | `fn(c: u8) -> StrView` | Up to (not including) `c`, or to the end |
| `b.take_digits()` | `fn() -> StrView` | Run of `[0-9]` |
| `b.take_ident()` | `fn() -> StrView` | Run of `[A-Za-z0-9_]` |
| `b.take_while(pred)` | `fn(pred: fn(u8) -> bool) -> StrView` | Run matching `pred` |
| `b.take_quoted(quote)` | `fn(quote: u8) -> Result<String, BufQuoteError>` | Decode a quoted string. `NotQuoted`: not at `quote`, the cursor has not moved; `Unterminated`: no closing quote, the cursor is at the end |

**Byte Predicates** (for `b.take_while` / `b.skip_while`):

| Function | Signature | Description |
|----------|-----------|-------------|
| `ascii_is_digit` | `fn(c: u8) -> bool` | `[0-9]` ([ascii](#ascii); any of its predicates fits) |
| `ascii_is_ident` | `fn(c: u8) -> bool` | `[A-Za-z0-9_]` ([ascii](#ascii)) |
| `buf_is_space` | `fn(c: u8) -> bool` | space, tab, CR, LF |

**Deprecated**:

| Method | Signature | Use instead |
|--------|-----------|-------------|
| `b.peek_n(out)` | `fn(out: Span<u8>) -> i64` | `b.peek_view(n)` |

**Location Tracking**:

```ritz
struct BufLoc
    line: i32
    col: i32
    offset: i64
```

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.loc()` | `fn() -> BufLoc` | The cursor's 1-based line and column, and its offset (was `get_loc(@&loc)`) |

#### GrowBuf (Growable Buffer)

```ritz
struct GrowBuf
    data: *u8
    len: i64
    cap: i64
```

A standalone struct, not an alias of `Vec<u8>`: the fields match `Vec<u8>`'s
in name and layout, but the types are distinct: every compiler rejects a
`GrowBuf` passed to a `Vec<u8>` function (#1948). It has
an `impl Drop`, as `Vec<T>` does; whether that drop is inserted
automatically depends on the compiler (#1854), so `b.free()` remains for
explicit release. To read a whole file descriptor, use `Fd.read_to_vec`
and point a `Buffer` at the bytes.

| Function | Signature | Description |
|----------|-----------|-------------|
| `growbuf_new` | `fn() -> GrowBuf` | Create empty |
| `growbuf_with_cap` | `fn(cap: i64) -> GrowBuf` | Create with capacity |

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.free()` | `fn()` | Free (deprecated, use Drop) |
| `b.grow(new_cap)` | `fn(new_cap: i64) -> bool` | Grow capacity |
| `b.ensure_cap(needed)` | `fn(needed: i64) -> bool` | Ensure capacity |
| `b.append(data)` | `fn(data: Span<u8>) -> bool` | Append bytes |
| `b.append_view(s)` | `fn(s: StrView) -> bool` | Append a StrView |
| `b.append_byte(byte)` | `fn(byte: u8) -> bool` | Append single byte |
| `b.push_bytes(data)` | `fn(data: Span<u8>) -> bool` | Append a byte span; the sink `format_into(@&b, "...")` appends through (AGAST #4555) |
| `b.clear()` | `fn()` | Clear (keep capacity) |
| `b.len()` | `fn() -> i64` | Get length |
| `b.cap()` | `fn() -> i64` | Get capacity |
| `b.get(idx)` | `fn(idx: i64) -> u8` | Byte at index (0 out of range) |
| `b.is_empty()` | `fn() -> bool` | Empty? |
| `b.view()` | `fn() -> StrView` | Contents as a slice (invalidated by the next append) |
| `b.as_span()` | `fn() -> Span<u8>` | Contents as a byte span (invalidated by the next append) |

---

## System Interface

### harland.abi

**Module**: `ritzlib.harland.abi`

Native syscall numbers, the group byte, a file's kind, and `Timespec`.
The module imports nothing. A number is `group << 8 | index`, and `index`
starts at 1, so a value below 256 is not a native syscall. `Errno` stays
in `ritzlib.errno`. The kernel re-exports `Syscall` from
`syscall/numbers.ritz`. ritzlib's Harland `SYS_*` constants are these
discriminants written as integers.

```ritz
import ritzlib.harland.abi { FileKind, Syscall, Timespec }

fn native_read() -> u64
    Syscall.Read as u64

fn a_file() -> FileKind
    FileKind.File

fn epoch() -> Timespec
    Timespec { tv_sec: 0, tv_nsec: 0 }
```

| Item | Shape |
|------|-------|
| `SyscallGroup` | `enum : u64`. File 1 through Vm 12, Debug 15. Groups 13 and 14 are empty |
| `Syscall` | `enum : u64`. 137 variants. `Read` is `0x101`, `Exit` is `0x201`, `VmCreate` is `0xC01` |
| `FileKind` | `enum : u8`. `None` 0, `File` 1, `Dir` 2, `Console` 3, `Pipe` 4, `Pty` 5 |
| `Timespec` | `tv_sec: i64`, `tv_nsec: i64` |

### harland.device

**Module**: `ritzlib.harland.device`

Which devices a Harland DEVICE capability covers. The capability's object id
is a packed `DeviceScope`: every assignable device, one class of them, or one
PCI function. `device_assign`, `device_assign_frozen` and `device_freeze`
(`ritzlib.driver`) and `CapHandle.narrow_device` (`ritzlib.cap`) take one. A
PCI function is its requester id: segment, bus, device and function in one
word.

**Targets**: hosted and freestanding; the module makes no system call.

```ritz
import ritzlib.harland.device { DeviceClass, DeviceScope, pci_function }

# What a manifest's `address`, or else its `class`, names.
fn scope_of(address: StrView, class: StrView) -> Option<DeviceScope>
    if address.len > 0
        return Some(DeviceScope.Function(pci_function(address)?))
    Some(DeviceScope.Class(DeviceClass.named(class)?))
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `pci_function` | `fn(StrView) -> Option<u32>` | The requester id of `BB:DD.F` or `SSSS:BB:DD.F`, in hex; `None` for anything else |

| Method | Signature | Description |
|--------|---------|-----------|
| `DeviceClass.named` | `fn(StrView) -> Option<DeviceClass>` | The class `"net"` or `"block"` names; `None` for any other word |
| `DeviceClass.word` | `fn(self) -> StrView` | The word that names the class |
| `DeviceScope.pack` | `fn(self) -> u64` | The scope as a capability's object id; 0 is every device |
| `DeviceScope.unpack` | `fn(u64) -> Option<DeviceScope>` | The scope a word packs; `None` for one `pack` never makes |
| `DeviceScope.covers` | `fn(self, DeviceClass, u32) -> bool` | Whether the device of that class at that requester id is in the scope |
| `DeviceScope.contains` | `fn(self, DeviceScope, Option<DeviceClass>) -> bool` | Whether every device of the inner scope is in this one. The class is that of the device an inner `Function` names, `None` when there is none |

### harland.stat

**Module**: `ritzlib.harland.stat`

The file record the kernel writes through the caller's pointer. No owner;
`perm` is the 07777 bits the entry was made with, which nothing enforces.
`size` is 0 for a directory, a console, a pipe and
a pty. `dataset` and `ino` are 0 until the namespace reports them.
`modified` is the one file clock. `ritzlib.sys` declares the same fields
for a Harland program and holds the methods shared code calls. This module
is the kernel's record, so `sys` does not import it.

```ritz
import ritzlib.harland.abi { FileKind, Timespec }
import ritzlib.harland.stat { Stat }

fn empty_file() -> Stat
    Stat {
        kind: FileKind.File,
        perm: 420,
        size: 0,
        dataset: 0,
        ino: 0,
        modified: Timespec { tv_sec: 0, tv_nsec: 0 },
    }
```

| Field | Type |
|-------|------|
| `kind` | `FileKind` |
| `perm` | `u32` |
| `size` | `u64` |
| `dataset` | `u64` |
| `ino` | `u64` |
| `modified` | `Timespec` |

### harland.syscall_table

**Module**: `ritzlib.harland.syscall_table`

One row per `Syscall`: its name, and what each of its argument registers
holds. `strace` and `sysrate` print names from it. Heap-free, so the kernel
can import it. A new `Syscall` needs a row here;
`tools/test_syscall_table.py` fails without one.

```ritz
import ritzlib.harland.syscall_table { SyscallRow, syscall_row }
import ritzlib.option { Option }
import ritzlib.strview { StrView }

fn name_of(nr: u64) -> StrView
    match syscall_row(nr)
        Some(row) => row.name
        None => "?"

fn main() -> i32
    if name_of(0x103).eq("Open") then 0 else 1
```

| Item | Shape | What it is |
|------|-------|------------|
| `syscall_row` | `fn(nr: u64) -> Option<SyscallRow>` | The row for a number; `None` when no `Syscall` has it |
| `SYSCALL_ROWS` | `[]SyscallRow` | Every row, in the enum's order |
| `SyscallRow` | `call: Syscall`, `name: StrView`, `args: [SYSCALL_ARGS]ArgKind` | The arguments first, then `Empty` |
| `row.arg_count()` | `fn(self: @SyscallRow) -> i64` | How many arguments the call takes, 0 to `SYSCALL_ARGS` (4) |
| `row.path_arg()` | `fn(self: @SyscallRow) -> Option<i64>` | The index of the first path the call looks up; `None` without one |
| `ArgKind` | `enum : u8` | `Empty`, `Int`, `Fd`, `Pointer`, `Length`, `Path` (its `Length` follows, or it ends at a NUL), `Flags` |

### cpu

**Module**: `ritzlib.cpu`

The x86_64 instructions Ritz has no builtin for, each behind a safe
signature, so a program reads the cycle counter or asks the CPU what it
supports without writing `asm`. Bare: it imports nothing, allocates nothing
and makes no syscall, so a kernel, netd and a hosted program all use it.
Everything is legal at ring 3 and none can fault: `read_xcr0` checks
CPUID.1:ECX.OSXSAVE before XGETBV, and an `InterruptHold` turns interrupts
off only in ring 0, where code shared by a kernel and processes (a vector
section, cryptosec's `KernelVectors`) needs them off. `asm` outside ritzlib, the kernel and the
compilers stands only where `tools/raw_allowlist.py` gives its reason.

```ritz
import ritzlib.cpu { CpuidRegs, cpuid, read_tsc, cpu_relax, black_box }

const LEAF_FEATURES: u32 = 1
const EDX_TSC: u32 = 0x10                  # CPUID.1:EDX bit 4

fn has_tsc() -> bool
    let regs: CpuidRegs = cpuid(LEAF_FEATURES, 0)
    (regs.edx & EDX_TSC) != 0

# Cycles spent in `spins` turns of a spin-wait.
fn spin_cycles(spins: i64) -> u64
    let start: u64 = read_tsc()
    for _ in 0..black_box(spins)
        cpu_relax()
    read_tsc() - start
```

| Item | Shape |
|------|-------|
| `CpuidRegs` | `eax`, `ebx`, `ecx`, `edx`: `u32` |
| `cpuid(leaf: u32, subleaf: u32) -> CpuidRegs` | CPUID; check leaf 0's `eax` (the maximum) first |
| `read_xcr0() -> Option<u64>` | XCR0, the state the OS saves; `None` without OSXSAVE |
| `read_tsc() -> u64` | RDTSC: cycles at the nominal rate, monotonic on one CPU |
| `read_tsc_fenced() -> u64` | the same, once every earlier store is seen by every CPU |
| `cpu_relax()` | PAUSE: one turn of a spin-wait; keeps the loop |
| `black_box(x: i64) -> i64` | `x` through a barrier: the work that made it stays |
| `black_box_bytes(bytes: [u8])` | the bytes are taken as read and written here |
| `cpu_ring() -> u8` | the privilege ring this code runs in, 0 to 3 |
| `InterruptHold` | `take()`: interrupts off on this CPU in ring 0 when they were on, nothing elsewhere; `release()` undoes it, once; `none()` holds nothing; `turned_off()` |

### speed

**Module**: `ritzlib.speed`

How fast the CPU running the caller is now: a fixed workload (four
independent xorshift streams, bound by the core's throughput, touching no
memory) timed by the TSC. A reading is the fastest of several trials, so a
trial the hypervisor stopped part-way does not count: measure steal apart.
Readings compare only on one machine. Bare like `ritzlib.cpu`. svcd times a
live swap's CPUs with it (harland `docs/NETD_LIVE_SWAP.md`).

```ritz
import ritzlib.option { Option }
import ritzlib.speed { reference_ticks }

const TRIALS: i64 = 16

# True when this CPU runs at under half the speed `fastest` was read at.
fn running_slow(fastest: u64) -> bool
    match reference_ticks(TRIALS)
        Some(now) => now > 2 * fastest
        None => false
```

| Item | Shape |
|------|-------|
| `REFERENCE_ROUNDS: i64` | the workload's rounds in one trial |
| `reference_ticks(trials: i64) -> Option<u64>` | TSC ticks of the fastest of `trials` runs; `None` under one trial |

### svc_control

**Module**: `ritzlib.svc_control`

The control page svcd shares with a service whose manifest says
`control = true` (harland `docs/SUPERVISOR.md` §5.1). svcd asks one request
at a time and the service answers, each posting DATA on the page. A service
says Ready once, when it holds its names; svcd then pings it each second and
ends it as a crash after three Pings unanswered, or if Ready does not come
within its `health_ms`. `Supervised` is the service's end: two calls.
`Control` views a mapping the caller made, so a host test drives both ends
over a page in memory; `supervised` maps a spawn seed, which only Harland
has (`None` elsewhere).

```ritz
import ritzlib.option { Option }
import ritzlib.span { Span }
import ritzlib.strview { StrView }
import ritzlib.svc_control { Supervised, supervised }

# Serve, saying Ready to svcd if it started us with a control page, and
# answering its Pings each turn with how many clients there are.
fn serve(args: Span<StrView>, turns: i64)
    let svcd: Option<Supervised> = supervised(args)
    match svcd
        Some(page) => page.say_ready()
        None => pass
    for _ in 0..turns
        match svcd
            Some(page) => page.answer(0)
            None => pass
```

| Item | Shape |
|------|-------|
| `supervised(args: Span<StrView>) -> Option<Supervised>` | the page `--control SEED` names, mapped; `None` without the flag, for a seed that is not an SHM object, or one without the page's magic |
| `supervised_at(seed: u32) -> Option<Supervised>` | the page at spawn seed `seed`, as `supervised` checks it |
| `Supervised.say_ready()` | set the page's Ready word and post DATA; again changes nothing |
| `Supervised.answer(clients: u64)` | each turn, with the clients there are now: answer the waiting request, if any: a Ping with Pong, the most clients at once since the last Pong, any other op `UnknownOp` |
| `Control.answer_ping(clients: u64) -> bool` | the same on a page in memory: false when nothing was asked |
| `pong_to(op: Option<ControlOp>, clients: u64) -> Result<u64, ControlRefusal>` | that answer, for a service serving the page itself |
| `control_at(bytes: [u8]) -> Option<Control>` | a view of a mapping at least `CONTROL_BYTES` long |
| `Control.ask(op, buf_handle, buf_bytes, arg) -> Result<u32, AskError>` | svcd: ask, the request's sequence; `PingUnanswered(seq)`, the page untouched, while a Ping waits |
| `Control.answer_of(seq) -> Option<Result<u64, AnswerError>>` | svcd: the answer, `None` until written |
| `Control.ponged(seq) -> bool` | svcd: request `seq` is answered and not refused, or a later one is answered |
| `Control.unanswered() -> Option<u32>` | svcd: the request still waiting, if any |
| `Control.said_ready() -> bool` / `Control.say_ready()` | the Ready word, read and set |
| `Control.next_asked() -> Option<Asked>` / `Control.answer(seq, outcome, took_us)` | the service: the waiting request, and its answer |
| `EXIT_DEVICE_UNFIT: i32` | the exit status (34) of a service whose device the kernel could not reset after its last owner: no later try finds it better |
| `control_seed_of(args) -> Option<u32>` | the seed `--control SEED` names |
| `Supervised.serve(clients: u64) -> Option<Order>` | an overlap-swapped service: answer a Ping as `answer` does, and hand back an Activate or Drain svcd gave, again each call until obeyed |
| `Supervised.obey(order: Order)` / `Control.obey(order)` | `order` is carried out: answer it (a Drain's answer is Drained) |
| `Supervised.reply(seq: u32, outcome: Result<u64, ControlRefusal>, took_us: u64)` | a service that reads its requests with `Control.next_asked`: answer request `seq` and post DATA |
| `Control.serve(clients: u64) -> Served` | `Idle`; `Answered` (a Ping, or an op it does not do refused `UnknownOp`); `Asked(Order)` |
| `Order` | `Activate(seq)`: the standby takes over, writing state from now; `Drain(seq)`: take no new work, obey once nothing is in flight. `.seq()` |
| `standing_by(args) -> bool` / `STANDBY_FLAG` | the service was started as an overlap swap's standby, `--standby` |
| `ControlOp` | `SnapshotCopy`, `Schema`, `Freeze`, `Thaw`, `Adopt`, `Reference`, `Ping`, `Activate`, `Drain`, `Prepare` |

### windows.nt

**Module**: `ritzlib.windows.nt`

Files, clocks, pages and the process's end on Windows, over kernel32. It is
the backend of `ritzlib.sys` for `target_os = "windows"`: a portable program
imports `ritzlib.fs`, `io`, `time` and `random` and never names this module.

What the Windows backend does today: files by path and by descriptor
(open, read, write, seek, truncate, sync, stat, rename, remove), directories
made and removed, the working directory, both clocks, sleep, random bytes,
arguments, and the three standard streams. A GUI program
(`[bin.NAME.linker] subsystem = "gui"`) started without them, as from the
desktop, prints to nowhere and reads an ended stdin. What answers `NoSys` or does not
compile for Windows yet: listing a directory, pipes, `dup`, processes
(`ritzlib.process`), sockets, permissions and links, and the environment,
which reads as empty. `ritzlib.path` resolves only paths that start with
`/`, so it refuses a drive path such as `C:/Users/me`.

Each function makes one kernel32 call and answers a `Result` whose `Err` is
a `Win32Error`, the call's `GetLastError` code (the `WIN32_ERROR_*`
constants name the ones `sys` tells apart). An open file is a `Win32Handle`,
a number to copy: whoever opened it closes it, once. A path goes in as UTF-8
and comes out as UTF-8 with `/` between its names, which Windows takes back
as it is.

A program that is for Windows alone may call it.

Three functions call nothing and exist on every target:

```ritz
import ritzlib.windows.nt

# A FILETIME, 100 ns ticks since 1601, as nanoseconds since the Unix epoch.
fn file_time_ns(ticks: i64) -> i64
    win32_filetime_unix_ns(ticks)

# A performance counter reading as nanoseconds.
fn counter_ns(ticks: i64, per_sec: i64) -> i64
    win32_ticks_to_ns(ticks, per_sec)
```

| Function | What it does |
|----------|--------------|
| `win32_filetime_unix_ns(ticks)` | FILETIME ticks as nanoseconds since the Unix epoch |
| `win32_file_clock_unix_ns(ticks)` | the same for a file's clock: a FILETIME of 0, a clock the file does not keep, is the epoch |
| `win32_ticks_to_ns(ticks, per_sec)` | a counter's ticks as nanoseconds, without overflow |
| `win32_forward_slashes(path)` | each `\` of a path's bytes (`[u8]`) becomes `/`, in place |
| `win32_open(path, access, disposition)`, `win32_std_handle(id)` | a `Win32Handle` |
| `win32_path_info(path)` | a `Win32FileInfo`: type, attributes, size, times, volume and index |
| `win32_dir_create`, `win32_dir_remove`, `win32_file_delete`, `win32_rename` | names |
| `win32_current_dir(into)`, `win32_set_current_dir(path)` | the working directory |
| `win32_wall_clock_ns`, `win32_monotonic_ns`, `win32_sleep_ms` | clocks |
| `win32_pages_map(len)`, `win32_pages_unmap(pages)` | zeroed pages from `VirtualAlloc`, as a `[u8]` |
| `win32_random_fill(into)` | bytes from the system's generator |
| `win32_exit` | ends the process |

| Method | What it does |
|--------|--------------|
| `Win32Handle.read(into)`, `.write(bytes)` | bytes in and out, each a `[u8]`: how many moved |
| `Win32Handle.seek(offset, from)`, `.set_len(len)`, `.sync()` | the position, the length, and what is on the disk |
| `Win32Handle.info()` | the `Win32FileInfo` of what it is open on |
| `Win32Handle.is_console()` | true for a console |
| `Win32Handle.is_absent()` | true for a standard stream the process was started without |
| `Win32Handle.close()` | closes it, for every copy |

### sys

**Module**: `ritzlib.sys`

The platform backend: low-level syscall wrappers. On Linux the numbers are
Linux's; on Harland they are Harland's. This module is ritzlib's to call.
Application code does not call `syscallN` and does not name a raw `SYS_*`
constant. The portable API is `fs`, `io`, `process`, `time`, `net` and the
other modules in the tier table under [Three tiers of a hosted program](#three-tiers-of-a-hosted-program).
`tools/test_raw_syscall.py` rejects a new raw call outside ritzlib.

#### Raw Syscall Interface

`syscallN(n, a1..aN)` executes the x86-64 `syscall` instruction: the number in
rax, the arguments in rdi, rsi, rdx, r10, r8, r9, the result from rax. Each is
an `[[inline]]` `asm` fn (LANGUAGE_SPEC §18.6); no compiler knows the names.

| Function | Signature |
|----------|-----------|
| `syscall0` | `fn(n: i64) -> i64` |
| `syscall1` | `fn(n: i64, a1: i64) -> i64` |
| `syscall2` | `fn(n: i64, a1: i64, a2: i64) -> i64` |
| `syscall3` | `fn(n: i64, a1: i64, a2: i64, a3: i64) -> i64` |
| `syscall4` | `fn(n: i64, a1: i64, a2: i64, a3: i64, a4: i64) -> i64` |
| `syscall5` | `fn(n: i64, a1: i64, a2: i64, a3: i64, a4: i64, a5: i64) -> i64` |
| `syscall6` | `fn(n: i64, a1: i64, a2: i64, a3: i64, a4: i64, a5: i64, a6: i64) -> i64` |

#### Stat Structure

On Linux, `Stat` is the 144-byte record below. On Harland the fields are
[`harland.stat`](#harlandstat), and shared code reads them through the
methods listed under `stat` / `lstat` in [fs](#fs) (`kind`, `byte_size`,
`permissions`, `id`, `owner_id`, ...).
On Harland, `type_mode` is `kind_perm_mode(kind, perm)`: the kind's Linux
type bits (`kind_type_mode`) with the entry's 07777 permission bits, the
shape of Linux's `st_mode`.

```ritz
struct Stat
    st_dev: i64       # device ID
    st_ino: i64       # inode number
    st_nlink: i64     # number of hard links
    st_mode: i32      # file mode
    st_uid: i32       # user ID
    st_gid: i32       # group ID
    __pad0: i32
    st_rdev: i64      # device ID (if special)
    st_size: i64      # total size in bytes
    st_blksize: i64   # block size
    st_blocks: i64    # 512B blocks allocated
    st_atime: i64     # last access time
    st_atime_ns: i64
    st_mtime: i64     # last modification time
    st_mtime_ns: i64
    st_ctime: i64     # last status change time
    st_ctime_ns: i64
    __reserved: i64
    __reserved2: i64
    __reserved3: i64
```

#### File I/O Syscalls

| Function | Signature | Description |
|----------|-----------|-------------|
| `sys_read` | `fn(fd: i32, buf: *u8, count: i64) -> i64` | Read from fd |
| `sys_write` | `fn(fd: i32, buf: *u8, count: i64) -> i64` | Write to fd |
| `sys_open` | `fn(path: *u8, flags: i32) -> i32` | Open file |
| `sys_open3` | `fn(path: *u8, flags: i32, mode: i32) -> i32` | Open with mode |
| `sys_close` | `fn(fd: i32) -> i32` | Close fd |
| `sys_lseek` | `fn(fd: i32, offset: i64, whence: i32) -> i64` | Seek |
| `sys_ftruncate` | `fn(fd: i32, length: i64) -> i32` | Truncate file |

#### File Metadata

| Function | Signature | Description |
|----------|-----------|-------------|
| `sys_stat2` | `fn(path: *u8, statbuf: @&Stat) -> i32` | Typed stat |
| `sys_fstat2` | `fn(fd: i32, statbuf: @&Stat) -> i32` | Typed fstat |
| `sys_lstat2` | `fn(path: *u8, statbuf: @&Stat) -> i32` | Typed lstat (no follow) |
| `sys_chmod` | `fn(path: *u8, mode: i32) -> i32` | Change mode |
| `sys_umask` | `fn(mask: i32) -> i32` | Set the creation mask; returns the previous one |
| `sys_access` | `fn(path: *u8, mode: i32) -> i32` | Check access |

#### Directory Operations

| Function | Signature | Description |
|----------|-----------|-------------|
| `sys_mkdir` | `fn(path: *u8, mode: i32) -> i32` | Create directory |
| `sys_rmdir` | `fn(path: *u8) -> i32` | Remove directory |
| `sys_getcwd` | `fn(buf: *u8, size: i64) -> i64` | Get CWD |
| `sys_chdir` | `fn(path: *u8) -> i32` | Change directory |
| `sys_getdents64` | `fn(fd: i32, dirp: *u8, count: i64) -> i64` | Read directory |

#### File Operations

| Function | Signature | Description |
|----------|-----------|-------------|
| `sys_unlink` | `fn(path: *u8) -> i32` | Remove file |
| `sys_rename` | `fn(oldpath: *u8, newpath: *u8) -> i32` | Rename |
| `sys_link` | `fn(oldpath: *u8, newpath: *u8) -> i32` | Create hard link |
| `sys_symlink` | `fn(target: *u8, linkpath: *u8) -> i32` | Create symlink |
| `sys_readlink` | `fn(path: *u8, buf: *u8, size: i64) -> i64` | Read symlink |

#### Memory Operations

| Function | Signature | Description |
|----------|-----------|-------------|
| `sys_mmap` | `fn(addr: i64, length: i64, prot: i32, flags: i32, fd: i32, offset: i64) -> *u8` | Map memory (kernel ABI: an address or -errno; prefer `sys_mmap_anon` / `ritzlib.memory`) |
| `sys_munmap` | `fn(addr: *u8, length: i64) -> i32` | Unmap memory |

**Memory Protection Flags**: `PROT_NONE`, `PROT_READ`, `PROT_WRITE`, `PROT_EXEC`

**Map Flags**: `MAP_SHARED`, `MAP_PRIVATE`, `MAP_ANONYMOUS`, `MAP_FIXED`

#### Process Operations

| Function | Signature | Description |
|----------|-----------|-------------|
| `sys_exit` | `fn(status: i32)` | Exit this thread |
| `exit_process` | `fn(status: i32)` | Exit the process, including its other threads |
| `sys_getpid` | `fn() -> i32` | Get PID |
| `sys_getppid` | `fn() -> i32` | Get parent PID |
| `sys_getuid` | `fn() -> i32` | Get UID |
| `sys_fork` | `fn() -> i32` | Fork process |
| `sys_execve` | `fn(path: *u8, argv: **u8, envp: **u8) -> i32` | Execute program |
| `sys_wait4` | `fn(pid: i32, status: *i32, options: i32, rusage: *u8) -> i32` | Wait for child |
| `sys_kill` | `fn(pid: i32, sig: i32) -> i32` | Send signal |

#### Pipe/Dup Operations

| Function | Signature | Description |
|----------|-----------|-------------|
| `sys_pipe` | `fn(pipefd: *i32) -> i32` | Create pipe |
| `sys_dup` | `fn(oldfd: i32) -> i32` | Duplicate fd |
| `sys_dup2` | `fn(oldfd: i32, newfd: i32) -> i32` | Duplicate to specific fd |

#### Time Operations

| Function | Signature | Description |
|----------|-----------|-------------|
| `sys_nanosleep` | `fn(req: *i64, rem: *i64) -> i32` | Sleep |
| `sys_gettimeofday` | `fn(tv: *Timeval, tz: *u8) -> i32` | Get time |

#### Signal Constants

Exported (Linux), for `SigSet`, `kill` and signalfd callers: `SIGHUP`,
`SIGINT`, `SIGPIPE`, `SIGTERM`, `SIGCONT`, `SIGSTOP`, `SIGTSTP` and `SIGWINCH`
(28; AGAST #4819). The rest (`SIGQUIT`, `SIGKILL`, `SIGCHLD`, ...) are
module-private.

#### Standard File Descriptors

`STDIN` (0), `STDOUT` (1), `STDERR` (2)

#### Open Flags

`O_RDONLY`, `O_WRONLY`, `O_RDWR`, `O_CREAT`, `O_EXCL`, `O_TRUNC`, `O_APPEND`, `O_NONBLOCK`, `O_DIRECTORY`, `O_CLOEXEC`

#### File Mode Constants

`S_IFDIR`, `S_IFREG`, `S_IFLNK`, `S_IRUSR`, `S_IWUSR`, `S_IXUSR`, etc.

#### Error Codes

`EPERM`, `ENOENT`, `EINTR`, `EIO`, `EAGAIN`, `ENOMEM`, `EACCES`, `EEXIST`, `ENOTDIR`, `EISDIR`, `EINVAL`, `ENOSPC`, `EPIPE`

#### Terminal Attributes

`Termios` is the Linux TCGETS record `ritzlib.term` reads and writes.

| Method | Signature | Description |
|--------|-----------|-------------|
| `Termios.echoes` | `fn(self: @Termios) -> bool` | Linux: whether ECHO is set (the terminal echoes what is typed) |
| `Termios.canonical` | `fn(self: @Termios) -> bool` | Linux: whether ICANON is set (input edited a line at a time) |

#### Windows Backend

For `target_os = "windows"`, `syscall0..6` are functions that call
[`windows.nt`](#windowsnt) and answer as a Unix kernel would. These are that
backend's translations: what a Unix call's numbers are to kernel32. They call
nothing, so every target compiles and tests them.

```ritz
import ritzlib.sys
import ritzlib.windows.nt

# True when open(2)'s `flags` make every write land at the end of the file.
fn appends(flags: i32) -> bool
    (win32_open_access(flags) & WIN32_GENERIC_WRITE) != WIN32_GENERIC_WRITE and flags != 0
```

| Function | What it gives |
|----------|---------------|
| `win32_errno(code)` | the errno for a `GetLastError` code; `EIO` for one with no other |
| `win32_open_access(flags)` | `CreateFileW`'s access for open(2)'s flags; `O_APPEND` is `FILE_APPEND_DATA` alone |
| `win32_open_disposition(flags)` | what to do about a file that is or is not there, from `O_CREAT`, `O_EXCL`, `O_TRUNC` |
| `win32_file_mode(file_type, attributes)` | `st_mode`: the type bits, and 0755 or 0555 for a read-only file |

---

### cap

**Module**: `ritzlib.cap`

Typed capability handles and channel endpoints (AGAST #5548). On Harland
every capability is a handle in the calling process's table; a handle carries
an index and a generation and is packed as `index | generation << 32`
whenever a register or a message field carries it. `CapHandle` and
`ChannelPair` are that packed value as a type, and every operation returns
`Result<_, Errno>`.

A channel endpoint is a `CapHandle` to a `CAP_TYPE_CHANNEL` entry. Sending
needs `CAP_RIGHT_SEND` on the entry, receiving `CAP_RIGHT_RECV`, and copying
the handle to another process `CAP_RIGHT_GRANT`; closing a handle drops
only the caller's entry, and revoking it withdraws every copy granted or
seeded from it too. The channel closes when no handle names either endpoint.

**Targets**: Linux has no capability table, so `channel_create`, `grant`,
`revoke`, `close`, `narrow`, `resolver_narrow`, `sysfs_register`, `serve_resolver`,
`ResolverAttach.exchange`, `serve_wifi` and `attach_wifi` are `Err(NoSys)` there. `resolver_narrow` of a
profile above `0xFFFF`, and `sysfs_register` of a prefix the kernel would
refuse as `Inval`, are `Err(Inval)` on either target. `serve_resolver` and
`exchange` take no argument the kernel would reject first.

```ritz
pub struct CapHandle
    index: u32
    generation: u32

pub struct ChannelPair
    endpoint_a: CapHandle
    endpoint_b: CapHandle
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `channel_create` | `fn() -> Result<ChannelPair, Errno>` | A new channel pair, both endpoints in the caller's table with SEND, RECV and GRANT. `Err(Perm)` without a channel capability, `Err(NoMem)` when the table is full |
| `resolver_narrow` | `fn(Option<u32>) -> Result<(), Errno>` | Replace every resolver capability with one READ-only capability for the profile, or drop them all for `None`. `Err(Inval)` above `0xFFFF`, `Err(Perm)` without one or when a narrowed one is asked for another profile, `Err(NoMem)` when the table is full |
| `sysfs_register` | `fn(StrView) -> Result<CapHandle, Errno>` | Register a `/sys` prefix this process serves and return the service handle. `Err(Inval)` when it is empty, longer than 64 bytes, not under `/sys`, `/sys` itself, or ends in `/`; `Err(Exist)` when the kernel or another service owns it; `Err(Perm)` without a table; `Err(NoMem)` with no slot |
| `serve_resolver` | `fn() -> Result<(), Errno>` | Take the resolver service. `Err(Perm)` without GRANT on a resolver capability, `Err(Exist)` while another live process serves |
| `serve_wifi` | `fn() -> Result<(), Errno>` | Take the WiFi service. `Err(Perm)` without ASSIGN on a WiFi capability, `Err(Exist)` while another live process serves |
| `attach_wifi` | `fn() -> Result<CapHandle, Errno>` | The caller's exchange with the WiFi service. `Err(Perm)` without READ on a WiFi capability, `Err(NoDev)` when the service is not running, `Err(Again)` when its inbox is full |
| `seeded_handle` | `fn(u32) -> CapHandle` | The handle spawn seed `i` lands at in a fresh table: index `i`, generation `i + 1` |
| `seed_of_type` | `fn(u8) -> Option<CapHandle>` | The first of the caller's seeds it holds with that type: how a program started with exact capabilities finds what it was given by kind. `None` when no seed has it, and on Linux |
| `nth_seed_of_type` | `fn(u8, i64) -> Option<CapHandle>` | The `n`th seed of that type, from 0, in the order they were seeded: how a program seeded several of one type, in an order its starter keeps, tells them apart. `None` past the last, and on Linux |
| `seed_of_object` | `fn(u8, u64) -> Option<CapHandle>` | The first seed of that type on that object, as `NET_SERVICE_OBJECT` or `SERVICE_ANY_NAME`: how a program seeded two capabilities of one type tells them apart. `None` when no seed is that one, and on Linux |

The rights are the kernel's `u32` constants: a channel endpoint carries
`CAP_RIGHT_GRANT` (8), `CAP_RIGHT_SEND` (32) and `CAP_RIGHT_RECV` (64); the
filesystem `CAP_RIGHT_READ` (1), `CAP_RIGHT_WRITE` (2), `CAP_RIGHT_EXECUTE`
(4), `CAP_RIGHT_CREATE` (512), `CAP_RIGHT_DELETE` (1024) and `CAP_RIGHT_LIST`
(2048); `CAP_RIGHT_DERIVE` (16) allows `narrow`, and `CAP_RIGHT_INSPECT`
(8192) on a service lets its holder observe it. The types a caller asks
about are `CAP_TYPE_CHANNEL` (2), `CAP_TYPE_NAMESPACE` (7),
`CAP_TYPE_SERVICE` (10), `CAP_TYPE_POWER` (11), `CAP_TYPE_DISPLAY` (12),
`CAP_TYPE_CLOCK` (13), `CAP_TYPE_RESOLVER` (14), `CAP_TYPE_INPUT` (15), `CAP_TYPE_HYPERVISOR` (19)
and `CAP_TYPE_WIFI` (26).

| Method | Signature | Description |
|--------|-----------|-------------|
| `h.from_packed(packed)` | `fn(u64) -> CapHandle` | The handle a register or message field carries; the kernel's invalid index is `0xFFFFFFFF` |
| `h.from_syscall(rc)` | `fn(i64) -> Result<CapHandle, Errno>` | The handle a syscall returned packed, or the errno a small negative return names: for the wrappers of the calls that make a handle |
| `h.packed()` | `fn() -> u64` | The packed form to pass to a syscall: index in the low half, generation in the high half |
| `h.is_valid()` | `fn() -> bool` | False for the kernel's invalid handle |
| `h.grant(target_pid, rights)` | `fn(u32, u32) -> Result<CapHandle, Errno>` | Give `target_pid` a copy intersected with `rights`; `Err(Perm)` without `CAP_RIGHT_GRANT` or when the target has no table, `Err(NoMem)` when it is full |
| `h.revoke()` | `fn() -> Result<(), Errno>` | Drop this handle and every copy granted or seeded from it, transitively. `Err(BadF)` when the caller does not hold it |
| `h.close()` | `fn() -> Result<(), Errno>` | Drop this handle only; the copies granted or seeded from it stay. `Err(BadF)` when the caller does not hold it |
| `h.is_type(cap_type)` | `fn(u8) -> bool` | True when the caller holds this handle and it is of that type |
| `h.object_id()` | `fn() -> Option<u64>` | The kernel object the handle names (a job's id); `None` when the caller does not hold it, and on Linux |
| `h.cap_type()` | `fn() -> Option<u8>` | The handle's capability type; `None` when the caller does not hold it, and on Linux |
| `h.rights()` | `fn() -> Option<u32>` | The rights the caller holds it with; `None` when it does not hold it, and on Linux |
| `h.narrow(rights)` | `fn(u32) -> Result<CapHandle, Errno>` | A new handle on the same object holding only `rights` of this one's, to seed into a child that should do less. `Err(BadF)` without `CAP_RIGHT_DERIVE`, `Err(NoMem)` when the table is full |
| `h.narrow_device(scope, rights)` | `fn(DeviceScope, u32) -> Result<CapHandle, Errno>` | A new DEVICE handle on the devices of `scope` only, with `rights` as far as this one holds them. `Err(BadF)` when this is no DEVICE handle, `Err(Perm)` without `CAP_RIGHT_DERIVE` or for a device this one does not cover, `Err(NoMem)` when the table is full |
| `pair.close()` | `fn() -> Result<(), Errno>` | Drop both of the caller's handles of this `ChannelPair`, leaving the ends it granted with their holders. Both are tried; the first error is returned |
| `end.exchange()` | `fn() -> Result<CapHandle, Errno>` | The caller's exchange of this `ResolverAttach` end. `Err(Perm)` without the capability, `Err(Again)` when the inbox is full, `Err(NoDev)` when resolvd is not running |

```ritz
import ritzlib.cap
import ritzlib.errno
import ritzlib.result

# Give `child_pid` the sending end of a new channel; on Ok the caller holds
# the receiving end, and its own copy of the sending end.
fn hand_sending_end(child_pid: u32) -> Result<CapHandle, Errno>
    let pair: ChannelPair = channel_create()?
    pair.endpoint_b.grant(child_pid, CAP_RIGHT_SEND)
```

### job

**Module**: `ritzlib.job`

Jobs on Harland (harland `docs/USERS.md` part 2): every process belongs to
exactly one job, set when it is spawned and never changed, and jobs nest
under init's root job. A `Job` is a JOB capability handle; its rights say
what the holder may do: `JOB_RIGHT_CREATE` (512) make a child job,
`JOB_RIGHT_SPAWN` (128) start a process inside it (`Command.in_job`),
`JOB_RIGHT_KILL` (256) end it and every job under it, `JOB_RIGHT_INSPECT`
(8192) list its processes, `JOB_RIGHT_TRACE` (131072) trace the
syscalls of a process in it or in a job under it (`ritzlib.trace`),
`JOB_RIGHT_SERVICE` (524288) start a marked service in it
(`Command.service`; a child job's handle has it only when its maker's did),
`JOB_RIGHT_GRANT` (8) pass the handle on and `JOB_RIGHT_DERIVE` (16) make a
narrower copy. `CAP_TYPE_JOB` is 6 and
`ROOT_JOB_ID` is 1.

A holder of `JOB_RIGHT_KILL` bounds the job (`set_limits`): its memory
(a page past `mem_max` ends the process that asked, exit 137), its CPU
weight (1 to `JOB_MAX_CPU_WEIGHT`, default `JOB_DEFAULT_CPU_WEIGHT` 100: a
share among the jobs that want a CPU) and its live processes (a spawn past
`procs_max` is `Err(Again)`), each charged to every job above it too
(harland `docs/SUPERVISOR.md` §26.4). `job_usage` reads `/sys/job/<id>/`.

**Targets**: Linux has no jobs: every call is `Err(NoSys)` there.

```ritz
import ritzlib.cap { CapHandle }
import ritzlib.option { Option }

pub struct Job
    handle: CapHandle

pub struct JobLimits
    mem_max: Option<u64>        # bytes; None: no limit
    cpu_weight: u32
    procs_max: Option<u64>      # None: no limit

pub struct JobUsage
    mem_bytes: u64
    mem_max: Option<u64>
    cpu_ns: u64
    procs: u64
    oom_kills: u64
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `job_of` | `fn(i32) -> Result<u64, Errno>` | The id of the job process `pid` is in (`/sys/proc/<pid>/job`); `Err(NoEnt)` for no such process; `Err(NoSys)` on Linux |
| `job_usage` | `fn(u64) -> Result<JobUsage, Errno>` | What job `id` and the jobs under it hold now, and its memory limit (`/sys/job/<id>/`); `Err(NoEnt)` for no such job; `Err(NoSys)` on Linux |

| Method | Signature | Description |
|--------|-----------|-------------|
| `Job.from_handle(h)` | `fn(CapHandle) -> Job` | The job a held handle names |
| `JobLimits.none()` | `fn() -> JobLimits` | No limit and the default weight; `.with_mem_max(bytes)`, `.with_cpu_weight(w)` and `.with_procs_max(n)` each return a copy with one set |
| `j.handle()` | `fn() -> CapHandle` | The handle, to seed or grant |
| `j.id()` | `fn() -> Result<u64, Errno>` | The job's id; `Err(Perm)` when the caller does not hold the handle |
| `j.create_child()` | `fn() -> Result<Job, Errno>` | A new job nested under this one, every right. `Err(Perm)` without CREATE, `Err(Srch)` once this job has ended, `Err(Again)` when the kernel's job table is full |
| `j.narrow(rights)` | `fn(u32) -> Result<Job, Errno>` | A copy holding only `rights` of this handle's; `Err(BadF)` without DERIVE |
| `j.end()` | `fn() -> Result<(), Errno>` | End the job and every job under it; returns once their processes have exited. `Err(Perm)` without KILL or for the root job, `Err(Srch)` once ended |
| `j.pids(out)` | `fn(Span<u64>) -> Result<i64, Errno>` | How many processes are in this job itself, the first `out.len()` pids written. `Err(Perm)` without INSPECT |
| `j.set_limits(limits)` | `fn(JobLimits) -> Result<(), Errno>` | Replace the job's limits. `Err(Perm)` without KILL, `Err(Srch)` once ended, `Err(Inval)` for a weight out of range, a memory limit under a page or room for no process |

```ritz
import ritzlib.command
import ritzlib.errno
import ritzlib.job
import ritzlib.result
import ritzlib.span
import ritzlib.strview

# Run `path` in a job of its own under `parent`, then end that job: the
# program and everything it started exit.
fn run_contained(parent: @Job, path: StrView, args: Span<StrView>) -> Result<(), Errno>
    let job: Job = parent.create_child()?
    var cmd: Command = command(path, args)
    cmd.in_job(@job)
    cmd.spawn()?
    job.end()
```

### shm

**Module**: `ritzlib.shm`

Anonymous shared memory as a grantable capability (Harland; every operation
is `Err(NoSys)` on Linux). `Shm.create(size)` asks ShmCreate (235) for a
page-aligned object and holds its packed `CAP_TYPE_SHM` handle;
`Shm.from_handle(handle, size)` wraps a handle a granter sent you.

| Member | Signature | What it does |
|--------|-----------|--------------|
| `Shm.create` | `fn(size: i64) -> Result<Shm, Errno>` | A new object, rounded up to pages; `Err(Inval)` for an empty or over-1-TiB request, `Err(NoMem)` when the kernel is full, `Err(Perm)` with no capability table |
| `Shm.from_handle` | `fn(handle: i64, size: i64) -> Result<Shm, Errno>` | A Shm for a handle another process granted; `Err(Inval)` unless the size is a positive whole number of pages |
| `Shm.size` | `fn() -> i64` | The object's bytes |
| `Shm.map` | `fn() -> Result<Span<u8>, Errno>` | Map it into the caller and return its bytes; writable with the WRITE right; `Err(Perm)` without a handle, `Err(Inval)` when the object is smaller than the Shm's size, `Err(NoDev)` for a retired object |
| `Shm.grant_to` | `fn(pid: i32, rights: i64) -> Result<i64, Errno>` | Give `pid` a handle with `rights` and return that process's packed handle to send it; needs GRANT |
| `Shm.revoke` | `fn() -> Result<(), Errno>` | Drop the caller's handle; the last one unmaps the object and frees its pages |

| Function | Signature | Description |
|----------|-----------|-------------|
| `shm_map_handle` | `fn(u64) -> Result<u64, Errno>` | Map the packed handle and return its user address. A generation with the high bit set is still a handle. `Err(Perm)` when this process does not hold it, `Err(NoMem)` when the window is full |
| `shm_notify` | `fn(u64, u32) -> Result<(), Errno>` | Post DATA (1) and/or SPACE (2) to the other holders. `Err(Inval)` for zero or any other bit, `Err(Perm)` when the handle is not held, `NoDev` when there is no peer |
| `shm_wait` | `fn([u8]) -> Result<i64, Errno>` | One wait. The buffer is a 40-byte WaitRequest; shorter is `Err(Inval)`. Ok is 2 when records were copied and 1 at the deadline, and the kernel writes out_count into the buffer |

| `poll_window_us` | `fn(mine: i64, peer: i64) -> i64` | How long a side homed on CPU `mine` polls for a peer on CPU `peer` before it parks: `POLL_WINDOW_US` (100), or 0 on one CPU, where polling keeps the peer from running |
| `poll_before_park` | `fn<A: Arrival>(source: @A, window_us: i64) -> bool` | Poll `source` for the window: true as soon as something has arrived, false when the caller should park. One look for a window of 0 |

`Arrival` is the trait a polled ring or word implements: `has_arrived()`,
one load. A service polls after it answers and a caller after it asks, so a
burst of requests pays for one wake.

`SHM_RIGHT_READ`, `SHM_RIGHT_WRITE` and `SHM_RIGHT_GRANT` are the rights
bits, and `SHM_PAGE_SIZE` is 4096. There is no ambient inheritance: a
spawned process starts with none of its parent's shared objects, so the
granter sends the packed handle (over a channel, or a pipe as indium's
`shm_test` does) and the receiver adopts it.

```ritz
import ritzlib.shm { Shm, SHM_PAGE_SIZE, SHM_RIGHT_READ, SHM_RIGHT_WRITE }
import ritzlib.errno { Errno }

pub fn main() -> i32
    match Shm.create(SHM_PAGE_SIZE)
        Ok(s) =>
            var shm: Shm = s
            match shm.map()
                Ok(bytes) =>
                    if bytes.len() > 0
                        *(bytes.get_ptr(0)) = 1
                Err(_) => pass
            match shm.grant_to(2, SHM_RIGHT_READ | SHM_RIGHT_WRITE)
                Ok(_) => pass           # the packed handle, to send child 2
                Err(_) => pass
            shm.revoke()
        Err(_) => pass                  # NoSys off Harland
    0
```

### filepager

**Module**: `ritzlib.filepager`

A memory object holds a file's pages. One process, its **pager**, makes it,
fills it and writes it back; any other maps it, and waits at a page that is
not there until the pager supplies it (Harland; on Linux every operation but
`copy_mapped` is `Err(NoSys)`). The rules are
`projects/harland/docs/STORAGE_SERVICE.md` sections 4.2 and 5.4 to 5.8.

A mapper needs a `Shm` handle to a page of grants, with the read right alone:

| Function | Signature | Description |
|----------|-----------|-------------|
| `map_object` | `fn(grants: @Shm, index: u32, kind: MapKind, offset: u64, len: i64) -> Result<[u8], Errno>` | Map part of the object that entry `index` names. `MapKind` is `Read`, `Write`, `Private`, `Execute`, `Header` or `HeaderWrite`. `Err(Perm)` when the entry grants less, `Err(NoEnt)` when it names no object, `Err(Inval)` past the object's end |
| `copy_mapped` | `fn(dst: [u8], src: [u8]) -> Result<(), Errno>` | Copy to or from a mapping; a page the pager refuses is its errno. Any other touch of such a page ends the process |
| `grant_word` | `fn(id: u64, rights: u64) -> u64` | A grant page's entry, with `GRANT_*` of `ritzlib.harland.abi` |

A pager holds a `CAP_TYPE_PAGER` seed. `FilePager` has one method a kernel
operation:

| Member | Signature | What it does |
|--------|-----------|--------------|
| `FilePager.serve` | `fn(latch: @Shm) -> Result<FilePager, Errno>` | Serve the capability's name; DATA on `latch` says a fault waits. `Err(Busy)` while another process does |
| `latch` | `fn() -> u64` | The packed handle to wait on |
| `faults` | `fn(room: [ObjectFault]) -> Result<[ObjectFault], Errno>` | The next faults, each told once; read until none is left |
| `publish_grants` | `fn(grants: @Shm) -> Result<(), Errno>` | A page of `grant_word`s for a client |
| `make` | `fn(spec: ObjectSpec) -> Result<u64, Errno>` | One object: its id |
| `objects` | `fn() -> ObjectWalk` | A walk of the name's objects, an earlier pager's too: `walk.next()` is `Result<Option<ObjectRecord>, Errno>` |
| `supply` | `fn(at: ObjectPage, bytes: [u8], space: Space) -> Result<i64, Errno>` | Give whole pages of the caller's memory to the object, which leaves zeroed ones in their place: how many it took |
| `set_space` | `fn(run: ObjectRun, space: Space) -> Result<(), Errno>` | Whether a store to the pages may go ahead without asking |
| `refuse` | `fn(run: ObjectRun, why: Errno) -> Result<i64, Errno>` | Fail the faults that wait for the pages |
| `dirty` | `fn(id: u64, after: Option<u64>, room: [DirtyRecord]) -> Result<[DirtyRecord], Errno>` | Pages stored to and not yet written, oldest first |
| `clean`, `clean_done` | `fn(runs: [ObjectRun])` | A writeback's start (`Result<i64, Errno>`, pages to write) and end (`Result<(), Errno>`) |
| `evict` | `fn(runs: [ObjectRun]) -> Result<i64, Errno>` | Drop clean pages |
| `revoke` | `fn(id: u64, why: Errno, when: RevokeWhen) -> Result<(), Errno>` | End the object |

```ritz
import ritzlib.errno { Errno }
import ritzlib.filepager { MapKind, copy_mapped, map_object }
import ritzlib.shm { Shm }

# The first bytes of the file entry 0 of `grants` names, or why the pager
# has no such page.
fn read_start(grants: @Shm, out: [u8]) -> Result<(), Errno>
    let file: [u8] = map_object(grants, 0, MapKind.Read, 0, out.len)?
    copy_mapped(out, file)
```

### profiler

**Module**: `ritzlib.profiler`

Sample a process's CPU time with the kernel's profiler (Harland; every
operation is `Err(NoSys)` on Linux). The kernel samples one process at a
time, the caller or a live child of its own, at each timer tick or, where
the CPU counts core cycles, each counter overflow. The session's owner
drains the samples as 32-byte records in prof_abi's wire form
(`projects/harland/docs/PROFILING.md`).

| Member | Signature | What it does |
|--------|-----------|--------------|
| `ProfileSession.start` | `fn(pid: i32) -> Result<ProfileSession, Errno>` | Start sampling `pid` (0: the caller); `Err(Srch)` for a process that is not the caller or a live child, `Err(Again)` while another process's session runs |
| `ProfileSession.start_self` | `fn() -> Result<ProfileSession, Errno>` | Start sampling the caller; `start`'s errors, `Err(NoSys)` off Harland |
| `ProfileSession.source` | `fn() -> SampleSource` | `Timer` or `Pmu`: what raises the samples |
| `ProfileSession.drain` | `fn(out: [u8]) -> Result<i64, Errno>` | Move the oldest whole records into `out`: the bytes written, 0 when none waits; `Err(Inval)` under one record |
| `ProfileSession.stop` | `fn() -> Result<u64, Errno>` | Stop sampling: the samples the kernel's ring dropped since the start; the rest stay drainable |

`PROFILE_RECORD_LEN` is 32.

```ritz
import ritzlib.profiler { ProfileSession, PROFILE_RECORD_LEN }
import ritzlib.errno { Errno }

pub fn main() -> i32
    match ProfileSession.start_self()
        Ok(session) =>
            var buf: [8 * PROFILE_RECORD_LEN]u8
            match session.drain(@buf)
                Ok(_) => pass           # bytes of whole records
                Err(_) => pass
            match session.stop()
                Ok(_) => pass           # samples the ring dropped
                Err(_) => pass
        Err(_) => pass                  # NoSys off Harland
    0
```

### trace

**Module**: `ritzlib.trace`

Trace one process's syscalls (Harland; `Err(NoSys)` on Linux). A `Tracer`
is the caller's trace of a process: from attach until it is dropped, or the
caller exits, the kernel records every syscall the process starts. A process
has one tracer. When the tracer falls behind, the oldest events are
overwritten and counted; the process never waits
(`projects/harland/docs/TRACING.md`).

```ritz
pub struct Tracer               # move-only: dropping it ends the trace
    pid: u64
    tsc_hz: u64                 # an event's TSC ticks in a second

pub struct TraceDrain
    count: i64                  # events written; 0 once the process has exited and all were read
    dropped: u64                # events overwritten since the previous read
```

| Method | Signature | What it does |
|--------|-----------|--------------|
| `Tracer.attach(pid)` | `fn(u64) -> Result<Tracer, Errno>` | Trace `pid`, keeping its last `TRACE_RING_EVENTS` unread events. `Err(Perm)` without `JOB_RIGHT_TRACE` (`ritzlib.job`) on its job or a job above it, or for no such pid; `Err(Busy)` when it is traced already; `Err(Srch)` once it has exited; `Err(Inval)` for the caller itself |
| `Tracer.with_capacity(pid, events)` | `fn(u64, i64) -> Result<Tracer, Errno>` | `attach`, keeping `events`: `Err(Inval)` unless 1 to `TRACE_RING_EVENTS_MAX` |
| `t.read(out)` | `fn(self: @&Tracer, out: [SyscallEvent]) -> Result<TraceDrain, Errno>` | Take the oldest events, at most `TRACE_READ_EVENTS`, sleeping until there is one or the process has exited; `Err(Inval)` for an empty span |

```ritz
import ritzlib.errno { Errno }
import ritzlib.harland.trace_event { SyscallEvent, TRACE_READ_EVENTS }
import ritzlib.result { Result }
import ritzlib.trace { TraceDrain, Tracer }

# The syscalls `pid` makes from now until it exits.
pub fn count_calls(pid: u64) -> Result<i64, Errno>
    var tracer: Tracer = Tracer.attach(pid)?
    var events: [TRACE_READ_EVENTS]SyscallEvent
    var calls: i64 = 0
    loop
        let drained: TraceDrain = tracer.read(@events)?
        if drained.count == 0
            return Ok(calls)
        calls += drained.count + drained.dropped as i64
```

### harland.trace_event

**Module**: `ritzlib.harland.trace_event`

One syscall event as TraceRead copies it, `SYSCALL_EVENT_LEN` (72) bytes, each
field little-endian in the struct's order. Heap-free; the kernel and a tracer
share it. `TRACE_RING_EVENTS` (512) is what a trace keeps by default,
`TRACE_RING_EVENTS_MAX` (8192) the most it can, and `TRACE_READ_EVENTS` (64)
the most one read copies.

```ritz
import ritzlib.harland.syscall_table { SYSCALL_ARGS }

pub struct SyscallEvent
    seq: u64                    # its place in the trace, from 0; a gap is events lost
    tsc_in: u64                 # the TSC as the call entered the kernel
    tsc_out: u64                # and as it left
    nr: u32                     # the native syscall number
    cpu: u16                    # the CPU the process made the call on
    flags: u16                  # TRACE_FORWARDED | TRACE_NO_RETURN
    args: [SYSCALL_ARGS]u64     # the argument registers
    result: i64                 # negative is the failure
```

| Method | Signature | What it does |
|--------|-----------|--------------|
| `is_forwarded` | `fn(self: @SyscallEvent) -> bool` | Whether some of the call ran on the BSP and not on `cpu` |
| `returned` | `fn(self: @SyscallEvent) -> bool` | False for `Exit`, recorded on its way in: `result` means nothing |
| `cycles` | `fn(self: @SyscallEvent) -> u64` | The cycles the call took; 0 when it did not return |
| `store` | `fn(self: @SyscallEvent, out: [u8], at: i64) -> bool` | Write the event's bytes at `at`; false, writing nothing, when they do not all lie in `out` |
| `SyscallEvent.load` | `fn(raw: [u8], at: i64) -> Option<SyscallEvent>` | The event at `at`; `None` when its bytes do not all lie in `raw` |

```ritz
import ritzlib.harland.trace_event { SyscallEvent, SYSCALL_EVENT_LEN }

pub fn main() -> i32
    var buf: [SYSCALL_EVENT_LEN]u8
    let ev = SyscallEvent {
        seq: 0, tsc_in: 100, tsc_out: 350, nr: 0x101, cpu: 2, flags: 0, args: [3, 0, 0, 0],
        result: -1,
    }
    if not ev.store(@buf, 0)
        return 1
    match SyscallEvent.load(@buf, 0)
        Some(back) => if back.result == -1 and back.cycles() == 250 then 0 else 1
        None => 1
```

### block

**Module**: `ritzlib.block`

The storage volume's cipher key and header regions (Harland; every operation
is `Err(NoSys)` on Linux). `block_key_install` hands the cipher key, 32 bytes for ChaCha20 or 64 for
AES-256-XTS, to BlockKeyInstall (240) as a pointer and a length; the key
travels as a syscall argument, never on a channel, in argv or in the
environment. The kernel copies it into memory it controls, wipes its
staging copy, and refuses a buffer of any other length.
`block_key_wipe` asks BlockKeyWipe (241) to zero the installed key, so the
next crypt read fails. `block_header_read` asks BlockHeaderRead (`0xB12`) for
the start of the volume's primary or backup header region (its first or last
64 KiB, `HeaderRegion` in `ritzlib.harland.abi`), or of one of a Goliath
pool's four labels (`Label0` to `Label3`, 4 KiB each), which the unlock
client parses; no sector outside the region is read. `block_header_write` and
`block_setup_finish` serve first-boot setup alone: the kernel takes them only
for a disk it holds for setup. `setup_answers` takes the boot volume's answer
file, `\harland\setup`, which the kernel gives out once
(`projects/indium/docs/FIRST_BOOT.md`). `tpm_transact` and `pool_tpm_store`
open a sealed pool by the machine's TPM: the kernel takes them only while that
pool waits for its key (`projects/harland/docs/FULL_DISK_ENCRYPTION.md`,
"Unlock by TPM").

| Function | Signature | What it does |
|----------|-----------|--------------|
| `block_header_read` | `fn(region: HeaderRegion, out: [u8]) -> Result<u64, Errno>` | Fill `out` from the region's start; `Ok` is the device's size in 512-byte sectors. `Err(Inval)` for an empty buffer or one past the region, `Err(Perm)` without `CAP_TYPE_BLOCK` with READ, `Err(NoDev)` with no volume or one too small for the region, `Err(Io)` when the device refuses |
| `block_key_install` | `fn(key: [u8]) -> Result<(), Errno>` | Install `key` as the volume key; `Err(Inval)` unless it is 32 or 64 bytes, `Err(Perm)` without `CAP_TYPE_BLOCK` with WRITE |
| `block_key_wipe` | `fn() -> Result<(), Errno>` | Zero the installed key; `Err(Perm)` without `CAP_TYPE_BLOCK` with WRITE |
| `block_header_write` | `fn(region: HeaderRegion, data: [u8]) -> Result<(), Errno>` | Write a header record, durably, to a disk held for first-boot setup. `Err(Inval)` for an empty record or one longer than a header, `Err(Perm)` without `CAP_TYPE_BLOCK` with WRITE or for any other volume, `Err(Io)` when the device refuses |
| `block_setup_finish` | `fn() -> Result<(), Errno>` | End the setup: the disk is an ordinary encrypted volume from the next boot. `Err(Busy)` while it is not mounted, `Err(Perm)` as above |
| `setup_answers` | `fn(out: [u8]) -> Result<i64, Errno>` | Move the answer file into `out`: its length, 0 when there is none left to give. The caller wipes `out`. `Err(Inval)` for a buffer under `SETUP_ANSWERS_MAX`, `Err(Perm)` without `CAP_TYPE_BLOCK` with WRITE |
| `tpm_transact` | `fn(command: [u8], response: [u8]) -> Result<i64, Errno>` | Send one TPM 2.0 command: the answer's length, at the start of `response`. `Err(Inval)` for an empty buffer, `Err(NoDev)` with no TPM the kernel drives, `Err(Perm)` without `CAP_TYPE_BLOCK` with WRITE, on a boot that was not measured or when no sealed pool waits, `Err(Io)` when the TPM does not answer |
| `pool_tpm_store` | `fn(record: [u8]) -> Result<(), Errno>` | Replace the waiting pool's TPM record, durably. `Err(Inval)` for bytes that are no record, `Err(Perm)` as above or for a pool whose TPM is not turned on, `Err(Io)` when the device refuses |

`BLOCK_KEY_CHACHA20_BYTES` is 32 and `BLOCK_KEY_XTS_BYTES` is 64 (the data
key, then the tweak key): the two keys the crypt layer schedules.
`CAP_TYPE_BLOCK` is seeded in init without GRANT: init lends the unlock client
a narrowed copy and revokes it when the client exits, and no holder can grant
it on. `CAP_RIGHT_READ` reads the header regions; `CAP_RIGHT_WRITE` installs
and wipes the key and is what the three setup calls need. The kernel
wipes the copy it made; the caller still owns the buffer it passed and wipes
it with `Span.secure_zero` once the install returns.

```ritz
import ritzlib.block { block_header_read, block_key_install, block_key_wipe }
import ritzlib.harland.abi { HeaderRegion }
import ritzlib.span                # Span<u8>'s secure_zero

pub fn main() -> i32
    var header: [512]u8 = [0; 512]
    match block_header_read(HeaderRegion.Backup, @header)
        Ok(_) => pass                  # the device's size in sectors
        Err(_) => pass                 # Perm without CAP_TYPE_BLOCK READ, NoSys off Harland
    var key: [32]u8 = [0x42; 32]
    match block_key_install(@key)
        Ok(_) => pass
        Err(_) => pass                 # Perm without CAP_TYPE_BLOCK, NoSys off Harland
    match block_key_wipe()
        Ok(_) => pass
        Err(_) => pass
    let key_bytes: [u8] = @key       # the caller owns its copy
    key_bytes.secure_zero()
    0
```

### dataset

**Module**: `ritzlib.dataset`

Updates of a Harland system. The system runs from a read-only dataset of the
root pool; an update is written into a clone of it at `STAGED_DIR`
(`/staged`) with the ordinary file calls. Once it is confirmed `/bin` and the
other system directories are the clone's, and the next boot runs from it. What
this boot started from stays readable at `BOOTED_DIR` (`/booted`). The next
boot is a trial: unless `dataset_ready` is called in it, which `svcd` does once
the services are up, the boot after it goes back to the dataset before. A program that runs and a file that is open
stay as they are, and `/etc` changes with the next boot.

Each call needs a `CAP_TYPE_DATASET` capability: with `CAP_RIGHT_WRITE` to
clone, open and discard, with `CAP_RIGHT_BOOT` for the others. Without it the
call is `Err(Perm)` and nothing changes.

**Targets**: on Linux every call is `Err(NoSys)`. On Harland a system without
a root pool gives `Err(NoDev)`, and one whose disk takes no writes
`Err(RoFs)`.

```ritz
import ritzlib.cap { CapHandle }
import ritzlib.dataset
import ritzlib.errno { Errno }
import ritzlib.fs
import ritzlib.result { Result }
import ritzlib.strview { StrView }

# Have /bin/hello be the tool `text` from now on.
fn update(version: StrView, text: StrView) -> Result<(), Errno>
    dataset_clone(version)?
    let tree: CapHandle = dataset_open()?
    if write_file("/staged/bin/hello", text).is_err()
        tree.close()?
        return dataset_discard()
    dataset_confirm()

fn main() -> i32
    match update("2.1", "#!/bin/sh\n")
        Ok(_) => 0
        Err(_) => 1
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `dataset_clone` | `fn(StrView) -> Result<(), Errno>` | Clone the running dataset under this name: 1 to 248 visible ASCII bytes, no `/`. `Err(Busy)` while a clone is staged, `Err(Exist)` for a name the pool has, `Err(NameTooLong)` or `Err(Inval)` for one it does not take or a pool without named datasets, `Err(NoSpc)` when it is full. A clone nobody confirms is gone at the next boot |
| `dataset_open` | `fn() -> Result<CapHandle, Errno>` | A NAMESPACE capability over `STAGED_DIR`, which no other capability reaches. Once the clone is confirmed or discarded, it and every copy of it reach nothing. `Err(NoEnt)` with no clone, `Err(NoMem)` when the table is full |
| `dataset_confirm` | `fn() -> Result<(), Errno>` | The system directories are the clone's from now on; boot it next, on trial. `Err(NoEnt)` with no clone, `Err(Busy)` while this boot is itself on trial, `Err(Io)` when a write to the clone was lost |
| `dataset_rollback` | `fn() -> Result<(), Errno>` | Boot the dataset before this one next, for good; after a confirm in this boot, the system directories are back at once. `Err(NoEnt)` when there is none |
| `dataset_discard` | `fn() -> Result<(), Errno>` | Remove the clone. `Err(NoEnt)` with none, `Err(Busy)` while a file of it is open |
| `dataset_ready` | `fn() -> Result<(), Errno>` | This boot came up: keep its dataset. Nothing changes in a boot that is no trial |

### subtree

**Module**: `ritzlib.subtree`

A directory of a Harland storage pool that can be sealed, cloned at once
whatever it holds, and removed whole. A clone shares the blocks of the tree it
was made from until one side changes them.

A tree lies below `/var` or a home and in no other tree. It stays where it was
made: renaming it, or a directory above it, is `Err(Busy)`, and a rename or a
hard link across its edge `Err(Xdev)`. What a call did is on the disk when it
returns. The caller's namespace must allow what the call amounts to, else
`Err(Perm)`.

**Targets**: on Linux every call is `Err(NoSys)`. On Harland a path no storage
pool holds gives `Err(NoDev)`, and a pool that takes no writes `Err(RoFs)`.

```ritz
import ritzlib.errno { Errno }
import ritzlib.fs
import ritzlib.result { Result }
import ritzlib.subtree

const RWX_RX_RX: i32 = 493

# Make /var/base, and /var/work as a copy of it that can be changed.
fn base_and_copy() -> Result<(), Errno>
    mkdir("/var/base", RWX_RX_RX)?
    subtree_init("/var/base")?
    write_file("/var/base/motd", "hello\n")?
    subtree_seal("/var/base")?
    mkdir("/var/work", RWX_RX_RX)?
    subtree_clone("/var/base", "/var/work")

fn main() -> i32
    match base_and_copy()
        Ok(_) => 0
        Err(_) => 1
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `subtree_init` | `fn(StrView) -> Result<(), Errno>` | Make an empty directory a tree. `Err(Exist)` when it is one, `Err(NotEmpty)`, `Err(NotDir)` or `Err(NoEnt)` when it is no empty directory, `Err(Inval)` for one that cannot be a tree, `Err(NameTooLong)` for a path past about 200 bytes |
| `subtree_seal` | `fn(StrView) -> Result<(), Errno>` | Keep the tree as it is now, for clones. `Err(Exist)` when it was sealed before, `Err(Inval)` when no tree is there |
| `subtree_clone` | `fn(StrView, StrView) -> Result<(), Errno>` | Make the empty directory (second) a tree that holds what the first held when it was sealed. `Err(NoEnt)` when that is not sealed, `Err(Xdev)` when the two are not of one home, and as `subtree_init` |
| `subtree_remove` | `fn(StrView) -> Result<(), Errno>` | Remove what the tree holds; the directory stays, empty. `Err(Busy)` while a clone of it is there or a file of it is open |

### elevation

**Module**: `ritzlib.elevation`

The channel a Harland program asks for one more capability on, which the user
grants or refuses on Prism's trusted prompt: what `sudo` uses
(`projects/prism/docs/ELEVATION.md`). A child inherits no channel, so a program
that starts `sudo` itself, as a shell does, seeds its own endpoint into it and
says in the environment which seed that is.

**Targets**: on Linux `elevation_endpoint` is always `None`.

```ritz
import ritzlib.command { Command, command }
import ritzlib.elevation { elevation_endpoint, elevation_environment }
import ritzlib.errno { Errno }
import ritzlib.gvec { Vec }
import ritzlib.option { Option }
import ritzlib.os.env { env_iter }
import ritzlib.result { Result }
import ritzlib.span { span_from_vec }
import ritzlib.strview { StrView }

# Power the machine off once the user agrees: sudo's exit status.
fn power_off() -> Result<i32, Errno>
    let args: [4]StrView = ["/bin/sudo", "--power", "--", "/bin/poweroff"]
    var cmd: Command = command(args[0], @args)
    let entries: Vec<StrView> = elevation_environment(env_iter())
    match elevation_endpoint()
        Some(endpoint) =>
            cmd.seed_cap(@endpoint)?
            cmd.environment(span_from_vec<StrView>(@entries))
        None => pass                   # sudo says that this program may not ask
    var child = cmd.spawn()?
    child.wait()

fn main() -> i32
    match power_off()
        Ok(status) => status
        Err(_) => 1
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `elevation_endpoint` | `fn() -> Option<CapHandle>` | The endpoint this process was seeded with, found by `ELEVATE_SEED_VAR` (`PRISM_ELEVATE_SEED`) in its environment. `None` for a program that may not ask |
| `endpoint_seed` | `fn(StrView) -> Option<CapHandle>` | The seed that variable's value names, held or not. `None` when it is no decimal below `SPAWN_SEEDS_MAX` |
| `elevation_environment` | `fn([StrView]) -> Vec<StrView>` | These `KEY=VALUE` entries for a child whose first seed is the endpoint. They view the ones given |

### driver

**Module**: `ritzlib.driver`

Harland's ring-1 device calls. `drv_mmio_map` maps a granted MMIO window.
`drv_dma_alloc` returns one zeroed DMA run and copies its 16-byte IOVA
record into the caller. `drv_notify_wait` posts up to eight 16-byte notes,
then waits on the driver's IRQ. `queue_grant` lends another process one
queue pair of the device the caller owns: up to eight of its DMA runs,
mapped at the same VAs, and the doorbell window. `vf_grant` gives another
process one SR-IOV virtual function of that device: the kernel puts the
VF's IRQ and register window in the target's table and returns those
handles as a `VfGrant`. `device_assign`, `device_assign_frozen` and
`device_freeze` move a whole device from one owner to the next. The sizes are the ones
`driver_abi/test/test_layout.ritz` pins. A request the kernel would reject
is `Err(Inval)` or `Err(NoMem)` before the call.

**Targets**: Linux has no device calls, so a legal request is `Err(NoSys)`.
A size of 0, a short record, a short wait request, a note of the wrong
size, more than eight notes, or no runs or more than eight for
`queue_grant` is `Err(Inval)` on either target. A run
above 4 MiB is `Err(NoMem)` on either target.

```ritz
import ritzlib.driver

struct Note
    handle: u64
    bits: u64

fn map_window(handle: u64) -> i32
    match drv_mmio_map(handle)
        Ok(_) => 0
        Err(_) => 1

fn one_run(irq: u64) -> i32
    var rec: [16]u8 = [0; 16]
    match drv_dma_alloc(irq, 4096, @rec)
        Ok(_) => 0
        Err(_) => 1

fn wait_one(irq: u64) -> i32
    var req: [40]u8 = [0; 40]
    var notes: [1]Note
    notes[0] = Note { handle: 0, bits: 0 }
    match drv_notify_wait<Note>(irq, @req, @notes)
        Ok(_) => 0
        Err(_) => 1

fn lend_queue(target: u32, irq: u64, doorbells: u64, rx: u64, tx: u64) -> i32
    let runs: [2]u64 = [rx, tx]
    match queue_grant(target, irq, doorbells, @runs)
        Ok(_) => 0
        Err(_) => 1

fn give_vf(target: u32, irq: u64) -> u64
    match vf_grant(target, irq, 0)
        Ok(g) => g.regs_len
        Err(_) => 0
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `drv_mmio_map` | `fn(u64) -> Result<u64, Errno>` | The user VA of the MMIO window. `Err(Perm)` without the window, `Err(Inval)` when it is not a window or a page holds the MSI-X table, `Err(NoMem)` when the window or a page table is full |
| `drv_dma_alloc` | `fn(u64, u64, [u8]) -> Result<u64, Errno>` | One zeroed run for the IRQ, of the given size. The buffer holds one 16-byte record. Ok is the user VA. `Err(Inval)` for a size of 0 or a short buffer, `Err(NoMem)` above 4 MiB or when no run is free, `Err(Perm)` without the IRQ handle |
| `drv_notify_wait` | `fn<N>(u64, [u8], [N]) -> Result<i64, Errno>` | Post the notes, then wait. The request is 40 bytes and each note is 16, at most 8. Ok is 0 for the IRQ, 1 at the deadline, 2 when events were copied. `Err(Inval)` for a short request, a note of another size, or a longer list. `Err(Perm)` without the IRQ handle or when a note names no shared object this process holds |
| `device_assign` | `fn(@CapHandle, DeviceScope) -> Result<u64, Errno>` | Become the owner of the one device in the scope that the DEVICE handle covers. Ok is the address of its boot page. A frozen owner's device comes whole, without a reset; any other owner is told to exit. `Err(Again)` while it leaves; `Err(Perm)` without the handle or its ASSIGN right, or for a device it does not cover; `Err(NoDev)` for none in the scope; `Err(Inval)` for several; `Err(Io)` when a past reset failed; `Err(NoMem)` when the grants were not made; `Err(NoSpc)` when a frozen owner's exchanges do not fit the caller's table |
| `device_assign_frozen` | `fn(@CapHandle, DeviceScope) -> Result<u64, Errno>` | The same, only from an owner that froze the device: `Err(Again)` otherwise, and nobody is told to exit |
| `device_freeze` | `fn(@CapHandle, DeviceScope) -> Result<(), Errno>` | The caller, the device's owner, stops touching it, so the next `device_assign` takes it whole. `Err(Perm)` when it is not the owner |
| `queue_grant` | `fn(u32, u64, u64, [u64]) -> Result<u64, Errno>` | Lend the target pid one queue pair: the IRQ handle, the doorbell window's MMIO handle and the VAs of 1 to 8 of the caller's DMA runs. Ok is the target's VA of the doorbell window's first page. `Err(Inval)` for no runs or more than 8, a VA that does not start a run, or a window with the MSI-X table or queue registers; `Err(Perm)` when the caller does not own the IRQ or hold the window, or the target holds no QUEUE with ASSIGN; `Err(Srch)` for no such process; `Err(Busy)` when the target has DMA or a queue; `Err(NoMem)` when the share table or a page table is full |
| `vf_grant` | `fn(u32, u64, u32) -> Result<VfGrant, Errno>` | Give the target pid VF `n` of the device whose IRQ handle is given. Ok is the target's packed IRQ and MMIO handles and the register window's length. `Err(Perm)` when the caller does not own the IRQ, or the target is init or holds no VF with ASSIGN; `Err(Inval)` for no such VF; `Err(Srch)` for no such process; `Err(Exist)` when the target has a VF; `Err(Busy)` when the VF is taken; `Err(Io)` when a reset of the VF failed; `Err(NoMem)` when the target's table is full |
| `radio_check` | `fn(u32, u64) -> Result<(), Errno>` | Whether the target pid may hold the radio of the NIC whose IRQ handle is given. `Err(Perm)` when it holds no WIFI with ASSIGN, or the caller does not own the IRQ; `Err(Srch)` for no such process |

### frame

**Module**: `ritzlib.frame`

The frame Harland gives a program. `fb_info` copies the firmware mode, 24
bytes: the physical address, the size, the pitch and the pixel format. It
does not map the frame. `fb_map` maps it and returns the user address.
`fb_epoch` packs the owner count above the map count. `ivshmem_map` maps
PCI 1af4:1110 BAR 2, write-back, and returns the user address and the byte
count. `gpu_submit` posts one virtio-gpu control command. `gpu_map` maps
one blob that process created and returns the user address of its first
byte and the blob's length.

**Targets**: Linux has no display and no such device, so each of these is
`Err(NoSys)`.

```ritz
import ritzlib.frame

fn mode_width() -> i32
    match fb_info()
        Ok(mode) => mode.width as i32
        Err(_) => 0
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `fb_info` | `fn() -> Result<FbInfo, Errno>` | The firmware mode. `NoDev` when nothing is published, `Fault` when the kernel cannot write the record. A mode of all zeroes is not an error of this call |
| `fb_map` | `fn() -> Result<u64, Errno>` | The frame's user address. `Perm` without the display capability, `NoDev` when no display is published, `NoMem` when a page cannot be mapped. The kernel console stops drawing until this process exits |
| `fb_epoch` | `fn() -> Result<u64, Errno>` | Owners in the high 32 bits and maps in the low 32. The kernel answers that word, not an errno |
| `ivshmem_map` | `fn() -> Result<IvshmemMap, Errno>` | The shared window. `NoDev` when the device or BAR 2 is absent, `Inval` when the BAR is not page-aligned or shorter than a page, `NoMem` when a page table is full, `Fault` when the kernel cannot write the record. The syscall answers 0; the address is in the record |
| `gpu_submit` | `fn([u8], [u8]) -> Result<(), Errno>` | One virtio-gpu control command. The kernel reads the command and writes the response. `Inval` when the command is empty, either buffer is longer than 512 bytes, or the command is not one allowed Venus command, `Perm` without the GPU capability or for an id this process does not own, `NoMem` when the id table is full, `NoDev` when no virtio-gpu is up, `Io` when the device does not answer, `Fault` when the command is not readable or the response is not writable. The syscall answers 0. A device error is 0 as well: its code is in the response, and the id is not recorded |
| `gpu_map` | `fn(u32) -> Result<GpuHostMap, Errno>` | One blob this process created. The address comes from the process's mmap cursor. `Perm` without the GPU capability or when that blob is not mapped, `NoDev` when the device or its host window is absent, `Inval` when the window cannot hold the blob, `NoMem` when the address space or a page table cannot hold it, `Fault` when the kernel cannot write the record. The syscall answers 0; the address is in the record |

### ipc

**Module**: `ritzlib.ipc`

Fixed-size messages between processes over a channel endpoint (Harland;
`send`, `recv` and `close` are `Err(NoSys)` on Linux). A channel comes from
`ritzlib.cap`'s `channel_create`, one endpoint is granted to the peer, and
either end sends `Message`s of 4096 bytes: a 16-byte header and up to 4080
payload bytes. `recv` is non-blocking and answers `Err(Again)` when the
queue is empty. A server with nothing left to read parks on a `Watch` of
its endpoints, its pipe and pty fds (and, for the display server, the input
device) instead of sleeping between polls: a message, a closed peer, bytes
to read or a key wakes it. The server of a named service (`ritzlib.service`)
parks with `wait_clients`, which also gives it the clients that connected.

**Targets**: Harland only.

```ritz
import ritzlib.cap { CapHandle }

pub struct MessageHeader
    msg_type: u32
    flags: u32
    seq: u32
    payload_len: u32

pub struct Message
    header: MessageHeader
    payload: [4080]u8

pub struct Received
    sender: u32
    len: i64

pub struct Client
    channel: CapHandle
    grant: u32
    service: u32
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `send` | `fn(to: @CapHandle, msg: @Message) -> Result<(), Errno>` | Send on the endpoint `to` names; `Err(Perm)` without SEND |
| `recv` | `fn(from: @CapHandle, msg: @&Message) -> Result<Received, Errno>` | Take one message; `Err(Again)` when empty, `Err(Perm)` without RECV |
| `recv_within` | `fn(from: @CapHandle, msg: @&Message, patience: Duration) -> Result<Received, Errno>` | `recv`, parked on the endpoint while it is empty; `Err(TimedOut)` when nothing came within `patience` |
| `close` | `fn(endpoint: @CapHandle) -> Result<(), Errno>` | Drop the caller's endpoint handle and every copy granted from it; `CapHandle.close` leaves the copies |

| `Watch` method | Signature | Description |
|----------------|-----------|-------------|
| `Watch.new` | `fn() -> Watch` | A watch on nothing; its wait only times out |
| `w.add_endpoint(h)` | `fn(@CapHandle) -> bool` | Watch an endpoint too; false past `WAIT_ENDPOINTS_MAX` (8) |
| `w.add_fd(fd)` | `fn(@Fd) -> bool` | Watch a pipe's read end or a pty end too; false past `WAIT_FDS_MAX` (64) |
| `w.add_room(fd)` | `fn(@Fd) -> bool` | Watch a pipe's write end or a pty end for room to write, or its other side gone; counts with `add_fd`'s |
| `w.add_shared(handle, bits)` | `fn(u64, u32) -> bool` | Watch shared memory for another holder's `shm_notify` of any of `bits`, or its exit; the wait takes the post. False past `WAIT_SHARED_MAX` (2) |
| `w.add_vm(vm)` | `fn(i64) -> bool` | Watch a VM for a started vCPU that needs its owner (`vcpu_look`); false for a second one |
| `w.add_irq(irq)` | `fn(u64) -> bool` | Watch the device interrupt behind a `CAP_TYPE_IRQ` handle too: one that lands wakes the wait once, as `posted`. The wait becomes DrvIrqWait, its timeout capped at `DEVICE_WAIT_MS` (1 s); false for a second one |
| `w.add_input()` | `fn()` | Watch the input device too (needs the input capability) |
| `w.add_stdin()` | `fn()` | Watch fd 0 too, whatever it is: a console byte, or bytes or a hang-up on a pty or pipe. Needs no capability |
| `w.add_children()` | `fn()` | Watch this process's children too: an exit wakes the wait once; `Child.try_wait` reaps |
| `w.endpoints()` | `fn() -> i64` | How many endpoints are watched |
| `w.fds()` | `fn() -> i64` | How many fds are watched |
| `w.wait(timeout)` | `fn(Duration) -> Result<bool, Errno>` | Park until an endpoint has a message or lost its peer, an fd or stdin can be read (bytes, or the other side gone), a room fd can be written, shared memory is posted, a VM needs its owner, a watched interrupt lands, input has a record, or a watched child has exited (`Ok(true)`), or the timeout (`Ok(false)`); takes nothing but shared memory's post. `Err(Perm)` for an endpoint without RECV, a VM this process has no capability for or input without the capability, `Err(BadF)` for an fd that is no pipe end or pty. On Linux only fds can be watched, else `Err(NoSys)`. A client that connects to a service this process serves does not end it and is not lost |
| `w.wait_which(timeout)` | `fn(Duration) -> Result<WokenBy, Errno>` | `wait`, saying what was ready: `WokenBy.vm`, `.fd` (fd 0 among them) and `.posted` (an endpoint, shared memory, input or a child); `timed_out()` when none |
| `w.wait_clients(timeout)` | `fn(Duration) -> Result<Vec<Client>, Errno>` | `wait`, ended by a client's connecting too: the clients that did, in order, and none when something else ended the wait. Each `Client` has its `channel`, now the server's to close, the `grant` word of the capability it connected with, and the `service` id `service_serve` gave |
| `w.wait_arrivals(timeout)` | `fn(Duration) -> Result<Arrivals, Errno>` | `wait_clients` for a process that holds names (`service_hold`): `clients` as there, and `names`, a `Vec<NameEvent>` of `Wanted(service)`, the first connect since the hold, and `Served(NameServer { service, pid })`, a server that took a seat |

| Method | Signature | Description |
|--------|-----------|-------------|
| `Message.new` | `fn(msg_type: u32) -> Message` | An empty message of that type |
| `m.write_u32(off, value)` | `fn(i64, u32) -> bool` | Big-endian into the payload; false when four bytes do not fit at `off` |
| `m.read_u32(off)` | `fn(i64) -> Option<u32>` | The field at `off`, or `None` when it does not fit |
| `m.set_text(text)` | `fn(StrView) -> bool` | Make the text the whole payload; false when it does not fit |
| `m.text()` | `fn() -> Option<StrView>` | The payload as text, viewing the message; `None` when the sender's header claims more than a payload holds |
| `m.set_payload_len(n)` | `fn(i64)` | Clamped to `0..MSG_MAX_PAYLOAD` |
| `m.msg_type()` / `m.set_msg_type(t)` | `fn() -> u32` / `fn(u32)` | The header type |
| `m.seq()` / `m.set_seq(n)` | `fn() -> u32` / `fn(u32)` | The header sequence number |

A payload field is read with `Option` because its offset may come from the
wire: check `payload_len()` first, then decode.

```ritz
import ritzlib.ipc { Message, send }
import ritzlib.cap { CapHandle }
import ritzlib.errno { Errno }

# A request with one field in its payload.
fn describe(width: u32) -> Message
    var msg: Message = Message.new(7)
    let _ = msg.write_u32(0, width)
    msg.set_payload_len(4)
    msg

# Off Harland there is no channel, so a send is Err(NoSys).
fn has_no_channel(endpoint: @CapHandle) -> bool
    let msg: Message = describe(640)
    match send(endpoint, @msg)
        Ok(_) => false
        Err(e) => e.code() == Errno.NoSys.code()
```

```ritz
import ritzlib.ipc { Watch }
import ritzlib.cap { CapHandle }
import ritzlib.time { duration_ms }

# Park until `client` has something or a key arrives, at most 100 ms. True
# when something is ready to read.
fn park(client: @CapHandle) -> bool
    var watch: Watch = Watch.new()
    let _ = watch.add_endpoint(client)
    watch.add_input()
    match watch.wait(duration_ms(100))
        Ok(ready) => ready
        Err(_) => false
```

---

### service

**Module**: `ritzlib.service`

Named services on Harland (harland `docs/SUPERVISOR.md` section 6). The
kernel keeps one registry: a name has one active server and at most one
standby, and a client that connects by name gets a channel (`ritzlib.ipc`)
to whichever process serves it now. A handover moves the name for the next
client; a channel already made stays with the process that has it, and a
server's exit frees the name.

Each call needs a SERVICE capability for the name, with `CAP_RIGHT_SERVE`
(1048576), `CAP_RIGHT_CONNECT` (2097152) or `CAP_RIGHT_HANDOVER` (4194304). svcd
gives them out from a service's manifest. The capability also carries the
**grant word** the server reads from `Client.grant`: what the client may ask
for comes from its capability, never from its message.

The capability for every name has the object id `SERVICE_ANY_NAME`
(`ritzlib.cap`), which `seed_of_object` finds among a program's seeds.

**Targets**: Linux has no registry: every call is `Err(NoSys)` there. A name
that is empty, longer than 64 bytes or not printable ASCII without spaces is
`Err(Inval)` on either target.

| Function | Signature | Description |
|----------|-----------|-------------|
| `is_service_name` | `fn(StrView) -> bool` | Whether a service can have the name |
| `service_serve` | `fn(StrView) -> Result<u32, Errno>` | Serve the name: the service's id. `Err(Exist)` while another live process does, `Err(Perm)` without SERVE for it |
| `service_standby` | `fn(StrView) -> Result<Seat, Errno>` | Serve the name, or wait to: `Seat.Active(id)` when nothing serves it, else `Seat.Standby(id)` until a handover. `Err(Exist)` when another standby waits |
| `service_handover` | `fn(StrView) -> Result<(), Errno>` | Make the standby the active server in one step. `Err(NoDev)` without a live standby, `Err(Perm)` without HANDOVER |
| `service_connect` | `fn(StrView) -> Result<CapHandle, Errno>` | A channel to the active server. `Err(NoDev)` when nothing serves the name, `Err(Again)` when its server has too many clients waiting or the name is held, `Err(Perm)` without CONNECT, `Err(NoMem)` without room for the channel, `Err(Inval)` for the caller's own name |
| `service_connect_parked` | `fn(StrView, Duration) -> Result<CapHandle, Errno>` | `service_connect`, asleep in the kernel for up to that long while the name is held. `Err(NoDev)` when the wait ends without a server |
| `service_connect_within` | `fn(StrView, Duration) -> Result<CapHandle, Errno>` | `service_connect_parked`, tried again for that long while it is `NoDev` or `Again`: how a client rides out its server's start or restart |
| `service_hold` | `fn(StrView, Duration) -> Result<u32, Errno>` | Hold the name: clients that connect wait, at most the limit each, until a release. Again changes the limit. The answer is the id `wait_arrivals` reports the name by. `Err(Exist)` while another live process holds it, `Err(Perm)` without HANDOVER, `Err(Inval)` for a limit under 1 ms or over an hour |
| `service_release` | `fn(StrView, Release) -> Result<(), Errno>` | End the hold: `Release.ToServer` answers the waiting clients, in order, with channels to the active server, `Release.ToNobody` with `NoDev` |
| `service_limit` | `fn(Duration) -> Result<(), Errno>` | From here on each file call of this process on a service's mount ends `Err(TimedOut)` once it has waited that long; a process that never asked waits as long as it takes. For a process that must not be stopped by a service that is down, as the one that restarts it. A spawned child has no limit. `Err(Inval)` under 1 ms or over a day, `Err(NoSys)` on Linux |
| `service_freeze` | `fn(StrView) -> Result<(), Errno>` | The caller, the name's server, has stopped: its disks, its clients' exchanges and its kept memory wait for a successor or a thaw, and so do its clients. `Err(Perm)` when it is not the server, `Err(Again)` while the name is frozen or not yet active, `Err(Inval)` when it owns a device that is no disk |
| `service_thaw` | `fn(StrView) -> Result<(), Errno>` | Take the freeze back and serve on. `Err(Perm)` when a standby adopted the name first |
| `service_adopt` | `fn(StrView, into: [AdoptedExchange]) -> Result<Adopted, Errno>` | The standby takes everything of a frozen name's, or nothing: the disks, the exchanges (their handles and clients in `into`), the mount, the kept memory, the name. `Adopted.devices` says whether the disks run on (`Moved`) or their owner died (`Reset`). `Err(Again)` while the name is not frozen, `Err(Perm)` when the caller is not the standby or may not own a disk, `Err(NoSpc)` or `Err(NoMem)` without room |
| `service_activate` | `fn(StrView) -> Result<(), Errno>` | Serve the adopted name: the clients that waited go on. `Err(Perm)` when the caller did not adopt it |
| `service_keep` | `fn(StrView, KeptKind, bytes: i64) -> Result<CapHandle, Errno>` | Memory the kernel keeps for the name, zeroed when new, to map: `KeptKind.Record` until a successor is active, `KeptKind.Ledger` until the reboot. Only the name's server has it. `Err(Inval)` for no bytes or over 4 MiB, `Err(NoSpc)` when it was made smaller |
| `service_narrow` | `fn(any: @CapHandle, name: StrView, rights: u32, grant: u32) -> Result<CapHandle, Errno>` | A capability for one name, from the one for every name: `rights` as far as `any` holds them, and the grant word its connections carry. `Err(Perm)` when `any` is another capability or lacks DERIVE, `Err(NoMem)` without room |
| `service_seed` | `fn() -> Option<CapHandle>` | The registry capability among the program's seeds, for one name or for every name: what a supervisor passes on to a child it starts. `None` on Linux |
| `service_seed_for` | `fn(service: u32, rights: u32) -> Option<CapHandle>` | The first seed for the one service with that id (`Seat.id`) that holds every one of `rights`: the capability a server lends its clients. `None` on Linux |

| Method | Signature | Description |
|--------|-----------|-------------|
| `Seat.id` | `fn(self: @Seat) -> u32` | The service's id, whether the seat is `Active` or `Standby` |

```ritz
import ritzlib.cap { CapHandle }
import ritzlib.errno { Errno }
import ritzlib.gvec { Vec }
import ritzlib.ipc { Client, Message, Watch, recv_within, send }
import ritzlib.result { Result }
import ritzlib.service { service_connect_within, service_serve }
import ritzlib.time { duration_ms, duration_secs }

# Serve `echo` until something fails, answering each client's first message.
fn serve_echo() -> Result<(), Errno>
    let _ = service_serve("echo")?
    let watch: Watch = Watch.new()
    loop
        for client in watch.wait_clients(duration_secs(60))?
            answer(@client)

fn answer(client: @Client)
    var msg: Message = Message.new(0)
    if recv_within(@client.channel, @&msg, duration_ms(100)).is_ok()
        let _ = send(@client.channel, @msg)
    let _ = client.channel.close()

# One message to `echo` and its answer.
fn ask_echo(msg: @&Message) -> Result<(), Errno>
    let server: CapHandle = service_connect_within("echo", duration_secs(10))?
    defer server.close()
    send(@server, msg)?
    let _ = recv_within(@server, msg, duration_secs(1))?
    Ok(())
```

---

### service_conn

**Module**: `ritzlib.service_conn`

A client's channel to a named service that rides out the service's swap or
restart (harland `docs/SUPERVISOR.md` §7.2). When the server is swapped, its
clients' channels close: a receive answers `Err(Pipe)`. That means
reconnect, not fail. `ServiceConn.reconnect` drops the old channel and
connects again. It tries after `RECONNECT_FIRST_MS`, then waits twice as
long each time, at most `RECONNECT_LONGEST_MS` apart, while the name is
`NoDev` or `Again`, for `RECONNECT_PATIENCE_MS` in all. Any other failure
is `Refused` at once.

What the old channel held is gone. The client sets it up again and re-sends
an in-flight request only if repeating it is harmless. A request that
changes the service's state carries an id from `next_id`. The service keeps
the ids it has applied in its state (`AppliedIds`), so its successor answers
a re-sent request instead of applying it twice.

```ritz
import ritzlib.cap { CapHandle }
import ritzlib.result { Result }
import ritzlib.service_conn { ConnError, RegistryDialer, ServiceConn, service_conn }

# The channel to `authd` after the old one closed, made again.
fn redial(conn: @&ServiceConn<RegistryDialer>) -> Result<CapHandle, ConnError>
    conn.reconnect()

# A connection to `authd`, waiting out a swap in progress.
fn open_authd() -> Result<ServiceConn<RegistryDialer>, ConnError>
    service_conn(RegistryDialer.new(), "authd")
```

| Item | Shape |
|------|-------|
| `service_conn(dialer: D, name: StrView) -> Result<ServiceConn<D>, ConnError>` | a channel to `name`'s server, tried as a reconnect is |
| `ServiceConn.channel() -> Option<CapHandle>` / `ServiceConn.name() -> StrView` | the channel to use, `None` after a failed reconnect; the name it reaches |
| `ServiceConn.reconnect() -> Result<CapHandle, ConnError>` | hang up the closed channel and connect to whoever serves the name now. Dropping a `ServiceConn` hangs up its channel |
| `ServiceConn.next_id() -> u64` | a fresh request id, never 0, starting from the dialer's random `first_id` |
| `ConnError` | `Unavailable(Errno)`: nothing served the name in time; `Refused(Errno)`: no wait helps (`Perm`, `Inval`, `NoSys`); `NoIds(Errno)`: no random start for request ids. `.errno()` gives the error |
| `Dialer` | `dial`, `now_ms`, `pause_ms`, `hang_up`, `first_id`: a host test passes a fake |
| `RegistryDialer.new()` | the kernel registry (`ritzlib.service`); every dial is `NoSys` off Harland |
| `applied_ids_new() -> AppliedIds` | no ids applied yet |
| `AppliedIds.has(id) -> bool` / `.record(id)` / `.len() -> i64` | ids applied, the latest `APPLIED_MAX` (64), oldest forgotten first; 0 is no id |
| `AppliedIds.clone() -> AppliedIds` | a copy of its own, to hand on while the original is still used |
| `AppliedIds.to_bytes() -> Vec<u8>` / `applied_ids_from(bytes: [u8]) -> Option<AppliedIds>` | the ids as a little-endian u32 count and u64 ids; `None` for any other length or a count over `APPLIED_MAX` |

---

### Program entry

No ritzlib module is involved. There is one entry path
(`docs/V1_ABI_CLEANUP.md`): one `_start` calls `main(argc, argv, envp)`. A
package built by `build.py` links it as `runtime/ritz_start.<arch>.o`, built
from the `.ll` of the same name, and a single file compiled by ritz0 gets the
same `_start` inline.

**`main`**: pick one shape. Each is a complete program because each block
here is compiled:

```ritz
pub fn main()                                       # returns 0
    let x: i32 = 1
```

```ritz
pub fn main(args: Span<StrView>) -> i32             # args[0] is the program
    args.len as i32
```

```ritz
pub fn main(args: Span<StrView>, env: Span<StrView>) -> i32   # env is "KEY=VALUE"
    env.len as i32
```

`-> i32` is optional on each: without it `main` returns 0. A `main` taking
`Span<StrView>` must be `pub`. Most code reads the environment with
`ritzlib.os.env` (`env_get`, `env_get_or`) and doesn't take `env` at all.
The compiler adds a small adapter `main(argc, argv, envp)`, written in Ritz,
that builds the spans and calls yours, and refuses any other parameter list
or return type.

The C shapes `main(argc: i32, argv: **u8) -> i32` and
`main(argc: i32, argv: **u8, envp: **u8) -> i32` are still accepted while the
workspace migrates (AGAST #203). They are removed in #204.

`_start`:
1. Extracts argc, argv, envp from the stack, and stores envp in `__ritz_envp`
   (which `ritzlib.os.env` reads)
2. Aligns the stack to 16 bytes
3. Calls `main(argc, argv, envp)`
4. Passes its return value to the exit syscall

---

## I/O Operations

### io

**Module**: `ritzlib.io`

High-level console I/O functions. Numbers and Strings print through the
`print("{x}")` / `eprint("{x}")` builtins' interpolation; `prints_cstr`,
`println_cstr`, `print_int`, `print_hex` and `print_string` were deleted
(AGAST #4565).

Each call is one `write`, except a `println` or `eprintln` of 256 bytes or
more, which is two: the text, then its newline. A short write is retried.
These functions return nothing, so an error ends the write.

**Output to stdout**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `prints` | `fn(s: StrView)` | Print a StrView (`"text"` literal) |
| `println` | `fn(s: StrView)` | Print a StrView with newline |
| `print_char` | `fn(c: u8)` | Print character |
| `print_size_human` | `fn(size: i64)` | Print human-readable size (K/M/G/T) |
| `newline` | `fn()` | Print newline |

**When printed text is written**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `stdout_flush` | `fn() -> Result<(), Errno>` | Write out what is held. `Err` for the first write that failed since the last flush |
| `stdout_line_buffered` | `fn()` | From here on write at each newline, even to a file or a pipe |
| `stdout_raw` | `fn()` | From here on write every print at once |

A program holds up to 4096 bytes of printed text (`print`, `println` and the
functions above), one buffer for the whole program. On a terminal it is
written at each newline; to a file or a pipe, when the buffer is full. A print
is written whole: one that doesn't fit beside what is held goes out after it,
never cut in two, unless it is longer than the buffer. stderr is not buffered.

ritzlib writes held text out before anything that would lose, repeat, reorder
or delay it, so most programs never call `stdout_flush`:

- when `main` returns, at `sys_exit` / `exit_process`, and before the message
  of a failed check, a failed `assert` or `unreachable`;
- before a fork, an exec or a spawn, so a child never repeats its parent's text.
  From a fork, or a spawn whose child runs beside this program, both sides
  write each line as it ends, even to a file or a pipe (a buffer set to hold
  until full holds only an unfinished line). They share fd 1: neither tears
  the other's lines, and a line printed before a store, a wake or a signal
  the other side acts on is written before that side's next line;
- before a read of stdin, a sleep, a poll or any other wait, so a prompt shows;
- before a direct write to fd 1 (`Fd.write`, `sys_write`) and any write to
  stderr, and before fd 1 is closed, replaced or copied.

It is one load and a branch when nothing is held. What it does not cover:

- **A signal that kills the program, or a memory fault, loses what is held**:
  up to 4096 bytes on a file or a pipe, the unfinished line on a terminal.
  A service, or any program whose log somebody reads while it runs, calls
  `stdout_line_buffered()` first in `main`.
- **A write through a copy of fd 1** made earlier (`dup`) or a raw `syscallN`
  is not seen: `stdout_flush()` before it.
- **A signal handler must not print, flush or end the program with
  `sys_exit`**: the code it interrupted may be inside the buffer, and the
  handler would wait for it forever. Set a flag, or write with `syscallN`.
- **A program not entered at the runtime's `_start`** holds nothing, because
  nothing would write it out when `main` returns.

A failed write is the `Err` of the print or the `stdout_flush` that made it. If no
`stdout_flush` reported it, the program says `stdout: write failed: errno N` on stderr
when it ends and exits 1 instead of 0. When the reader is gone (`EPIPE`, as in
`prog | head`) the status is 1 with no message. Prints and flushes on two
threads never mix.

```ritz
import ritzlib.errno
import ritzlib.io
import ritzlib.result

# A tool whose output is its product: say so when it could not be written.
fn main() -> i32
    for i in 0..3
        print("row {i}\n")
    match stdout_flush()
        Ok(_) => 0
        Err(e) =>
            eprint("rows: cannot write: errno {e.code()}\n")
            2
```

**Output to stderr**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `eprints` | `fn(s: StrView)` | Print a StrView to stderr |
| `eprintln` | `fn(s: StrView)` | Print a StrView to stderr with newline |
| `eprint_char` | `fn(c: u8)` | Print char to stderr |
| `eprint_int` | `fn(n: i64)` | Print int to stderr |

**String Type Output**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `println_string` | `fn(s: @String)` | Print String with newline |
| `eprint_string` | `fn(s: @String)` | Print String to stderr |
| `eprintln_string` | `fn(s: @String)` | Print String to stderr with newline |
| `print_i64` | `fn(n: i64)` | Print i64 as String |
| `println_i64` | `fn(n: i64)` | Print i64 with newline |
| `eprint_i64` | `fn(n: i64)` | Print i64 to stderr |
| `eprintln_i64` | `fn(n: i64)` | Print i64 to stderr with newline |
| `print_hex64` | `fn(n: u64)` | Print hex |
| `println_hex64` | `fn(n: u64)` | Print hex with newline |

**Reading a whole fd**: `Fd.read_to_end` (into a `String`) and `Fd.read_to_vec` (into a `Vec<u8>`), in [fd](#fd).

---

### errno

**Module**: `ritzlib.errno`

`Errno`, a typed kernel error code: the `Err` payload of ritzlib's fallible
syscall wrappers (`ritzlib.fs`, `ritzlib.net` and `ritzlib.process`, which
each re-export it). One variant per errno those modules return, numbered as on Linux x86_64, and `Other(n)` for any other code, so no
number is lost. The variant names follow Harland's kernel `Errno`; the raw
`i32` constants (`ENOENT`, ...) stay in `ritzlib.sys`.

```ritz
pub enum Errno
    Perm            # EPERM 1
    NoEnt           # ENOENT 2
    Srch            # ESRCH 3
    Intr            # EINTR 4
    Io              # EIO 5
    TooBig          # E2BIG 7
    NoExec          # ENOEXEC 8
    BadF            # EBADF 9
    Child           # ECHILD 10
    Again           # EAGAIN 11
    NoMem           # ENOMEM 12
    Acces           # EACCES 13
    Fault           # EFAULT 14
    Busy            # EBUSY 16
    Exist           # EEXIST 17
    Xdev            # EXDEV 18
    NoDev           # ENODEV 19
    NotDir          # ENOTDIR 20
    IsDir           # EISDIR 21
    Inval           # EINVAL 22
    NFile           # ENFILE 23
    MFile           # EMFILE 24
    NotTy           # ENOTTY 25
    FBig            # EFBIG 27
    NoSpc           # ENOSPC 28
    RoFs            # EROFS 30
    MLink           # EMLINK 31
    Pipe            # EPIPE 32
    Range           # ERANGE 34
    NameTooLong     # ENAMETOOLONG 36
    NoSys           # ENOSYS 38
    NotEmpty        # ENOTEMPTY 39
    Loop            # ELOOP 40
    Overflow        # EOVERFLOW 75
    Restarted       # ERESTART 85: the service behind an open file restarted; open it again
    AddrInUse       # EADDRINUSE 98
    ConnReset       # ECONNRESET 104
    TimedOut        # ETIMEDOUT 110
    ConnRefused     # ECONNREFUSED 111
    Other(i32)      # any other errno, by its positive number
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `errno_from_raw` | `fn(code: i32) -> Errno` | The Errno for `code`; either sign, so a raw `-errno` syscall return converts directly |
| `errno_check` | `fn(raw: i64) -> Result<(), Errno>` | `Ok` when `raw` (a count or syscall return) is not negative, else the `Err` of its errno; an fd print's value (LANGUAGE_SPEC §2.6) |

**Methods** (`impl Errno`, AGAST #4445):

| Method | Signature | Description |
|--------|-----------|-------------|
| `e.code()` | `fn() -> i32` | The positive number (`NoEnt` -> 2, `Other(n)` -> n) |
| `e.name()` | `fn() -> StrView` | `"ENOENT"`, ...; `"EUNKNOWN"` for `Other` |
| `e.message()` | `fn() -> StrView` | strerror(3)'s text (`"No such file or directory"`); `"Unknown error"` for `Other` |

`Errno` carries data, so `e as i32` is an error: use `e.code()`.

```ritz
import ritzlib.fd
import ritzlib.fs
import ritzlib.io
import ritzlib.string

# 0 if `path` was read or is simply missing; otherwise report why and return 1.
fn read_if_present(path: StrView) -> i32
    match read_file(path)
        Ok(s) =>
            var text: String = s
            0
        Err(e) => match e
            NoEnt => 0
            _ =>
                eprint("cannot read file: ")
                fd_stderr().write_errno(e)
                eprint("\n")
                1
```

---

### vm

**Module**: `ritzlib.vm`

A virtual machine and its vCPU, as a `Result`. Harland's VmCreate (262),
VcpuCreate (263), VmMap (264), VmDestroy (265), VcpuRegs (267) and VcpuRun (266). Linux has
no such calls and answers ENOSYS.

```ritz
import ritzlib.vm
import ritzlib.errno

# Linux has no virtual machine: the call is ENOSYS.
fn open_vm() -> i32
    match vm_create()
        Ok(_) => 0
        Err(_) => 1
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `vm_create` | `fn() -> Result<i64, Errno>` | A new VM. Ok is its capability. Err is the kernel errno, and `NoSys` on Linux |
| `vcpu_create` | `fn(vm: i64) -> Result<i64, Errno>` | A vCPU of `vm`. Ok is its capability. Err is the kernel errno, and `NoSys` on Linux |
| `vm_map` | `fn(vm: i64, gpa: u64, user: u64, len: u64) -> Result<(), Errno>` | Map `len` bytes of the caller's memory at `user` into the guest at `gpa`. `NoSys` on Linux |
| `vm_destroy` | `fn(vm: i64) -> Result<(), Errno>` | Release the VM, its vCPUs and its guest page tables. `NoSys` on Linux |
| `vcpu_set_rip` | `fn(vcpu: i64, rip: u64) -> Result<(), Errno>` | Set the vCPU's instruction pointer. `NoSys` on Linux |
| `vcpu_run` | `fn(vcpu: i64) -> Result<(), Errno>` | Resume across kernel scheduling intervals until a clean halt. Err is a fault or an unexpected exit. `NoSys` on Linux |
| `vcpu_run_shared` | `fn(vcpu: i64) -> Result<(), Errno>` | As `vcpu_run`, on this CPU, but the host's other processes run whenever they want it. `NoDev` where this CPU cannot hold a guest beside the others (QEMU TCG's BSP): start it on a runner instead. `NoSys` on Linux |
| `vcpu_look` | `fn(vm: i64) -> Result<Option<i64>, Errno>` | Serve the hypercalls `vm`'s started vCPUs are stopped at, without waiting: the ordinal of one that halted, or `None`. `Watch.add_vm` says when to look again. `NoSys` on Linux |
| `vcpu_inject` | `fn(vcpu: i64, vector: u8) -> Result<(), Errno>` | Interrupt the vCPU with `vector`; a started one wakes from VmIdle to take it. `NoSys` on Linux |
| `vcpu_bind_irq` | `fn(vcpu: i64, irq: u64, vector: u8) -> Result<(), Errno>` | From now on the device interrupt behind IRQ handle `irq` also goes into the vCPU as `vector`; vector 0 ends that. `Perm` without the handle, `NoDev` once the device is gone, `Busy` while another device's goes in. `NoSys` on Linux |
| `vcpu_exits` | `fn(vcpu: i64) -> Result<u64, Errno>` | How many exits the vCPU's guest has made: its hypercalls, halts and faults, not the host's interrupts. `NoSys` on Linux |

---

### pcm

**Module**: `ritzlib.pcm`

PCM playback on the HD Audio output, as a `Result`: 48 kHz 16-bit stereo,
4 bytes a frame. `pcm_play` plays one buffer to its end (Harland's
PcmPlay). `pcm_open` gives a `PcmStream` that a player writes into as
room appears, with no gap between writes, and drains or drops on close
(PcmOpen, PcmWrite, PcmStatus, PcmClose). Linux has no device behind this
API and answers ENODEV.

```ritz
import ritzlib.pcm
import ritzlib.errno

# Play a 128-byte buffer of silence: 32 frames.
fn play_silence() -> i32
    var buf: [128]u8 = [0; 128]
    match pcm_play(@buf)
        Ok(_) => 0
        Err(_) => 1

# Stream `blocks` copies of `block` back to back, then let them play out.
fn stream_blocks(block: Span<u8>, blocks: i64) -> Result<(), Errno>
    var out: PcmStream = pcm_open()?
    for _ in 0..blocks
        out.write_all(block)?
    out.drain()
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `pcm_play` | `fn(pcm: Span<u8>) -> Result<i64, Errno>` | Play `pcm` and return the bytes played. `Perm`: this process holds no audio capability. `Inval`: empty or not whole frames. `Other(16)` (EBUSY): another process has the stream. `NoDev` (ENODEV): no output, and always on Linux. `Io`: the device stopped playing |
| `pcm_open` | `fn() -> Result<PcmStream, Errno>` | Open the output stream, silent until the first write. `Perm`, `Other(16)` (EBUSY), `NoDev` (ENODEV) as above |
| `pcm_error_message` | `fn(e: Errno) -> StrView` | `e` for a person: "this program may not use the audio output" for `Perm`, "another program is using the audio output" for `Busy`, "there is no audio output" for `NoDev`, else `e.message()` |

| Method | Signature | Description |
|--------|-----------|-------------|
| `PcmStream.write` | `fn(self: @&PcmStream, pcm: Span<u8>) -> Result<i64, Errno>` | Queue what fits now: the bytes taken, 0 when the ring is full. `Inval`: not whole frames. `Io`: the device stopped |
| `PcmStream.write_all` | `fn(self: @&PcmStream, pcm: Span<u8>) -> Result<i64, Errno>` | Queue all of `pcm`, waiting for room; short only when the process is being killed |
| `PcmStream.status` | `fn(self: @PcmStream) -> Result<PcmStatus, Errno>` | `played` and `queued` frames, and `underruns`: times the device ran out and played silence |
| `PcmStream.drain` | `fn(self: @&PcmStream) -> Result<(), Errno>` | Play what is queued to its end, then close. `Io`: the device stopped first |
| `PcmStream.close` | `fn(self: @&PcmStream) -> Result<(), Errno>` | Stop now and close. Dropping an open `PcmStream` does this |

---

### random

**Module**: `ritzlib.random`

The OS CSPRNG, as a `Result`: Linux's `getrandom(2)`, or Harland's GetRandom
(232), the kernel's per-CPU ChaCha20 CSPRNG. Use it for query IDs, source
ports, keys and nonces; never for a seed an attacker may observe.

```ritz
import ritzlib.random

# Fill a 32-byte seed. On Harland Ok writes all 32; Again means this CPU
# has no RDSEED/RDRAND, and the kernel would not return weak bytes.
fn read_seed() -> i32
    var seed: [32]u8 = [0; 32]
    match getrandom(@seed)
        Ok(_) => 0
        Err(_) => 1
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `getrandom` | `fn(buf: Span<u8>) -> Result<u64, Errno>` | Fill `buf` from the OS CSPRNG; `Ok(bytes)`, or `Err(errno)`. Harland's `Again` means the CPU has no RDSEED/RDRAND: the kernel refuses weak bytes. A Linux short read is possible; Harland fills all of `buf` |
| `random_fill` | `fn(buf: Span<u8>) -> Result<(), Errno>` | Fill all of `buf`, finishing a short read from the next call; `Ok(())` means every byte was written, `Err(errno)` the call that failed. Use this when a partial fill is useless, as for a key |
| `random_nonzero_u32` | `fn() -> Result<u32, Errno>` | A u32 from the OS CSPRNG that is never 0, for seeding a generator whose zero state is stuck; a zero draw is drawn again. `Err` is `random_fill`'s |

---

### rand

**Module**: `ritzlib.rand`

Seedable pseudo-random generators: SplitMix64, xoshiro256** and MT19937,
behind the `Rng` trait. None is a CSPRNG; keys and nonces come from
`ritzlib.random`. `Mt19937` is bit-exact with CPython's `random`: a seed
reproduces `random.seed(n)` followed by `random.random()` or
`random.getrandbits(k)`.

```ritz
import ritzlib.rand { Rng, Xoshiro256StarStar }

# Roll a six-sided die from a reproducible stream.
fn roll() -> u64
    var rng = Xoshiro256StarStar.new(2024)
    rng.range(0, 6) + 1
```

| Item | Signature | Description |
|------|-----------|-------------|
| `SplitMix64.new` | `fn(seed: u64) -> SplitMix64` | A 64-bit-state generator |
| `Xoshiro256StarStar.new` | `fn(seed: u64) -> Xoshiro256StarStar` | State expanded from `seed` by SplitMix64 |
| `Xoshiro256StarStar.jump` | `fn(self: @&Xoshiro256StarStar)` | Advance 2^128 steps, to an independent stream |
| `Mt19937.new` | `fn(seed: u64) -> Mt19937` | As CPython's `random.seed(seed)` |
| `Mt19937.from_i64` | `fn(seed: i64) -> Mt19937` | As `new`, from the seed's magnitude |
| `Mt19937.from_words` | `fn(words: [u32]) -> Mt19937` | init_by_array over little-endian words |
| `Mt19937.getrandbits` | `fn(self: @&Mt19937, k: i64) -> u64` | CPython's `getrandbits(k)`, 1 <= k <= 64 |
| `Rng.next_u64` | `fn(self: @&Self) -> u64` | The next 64 bits |
| `Rng.next_u32` | `fn(self: @&Self) -> u32` | The next 32 bits |
| `Rng.fill` | `fn(self: @&Self, bytes: [u8])` | Fill bytes with little-endian words |
| `Rng.next_f64` | `fn(self: @&Self) -> f64` | A value in [0, 1), from 53 bits |
| `Rng.range` | `fn(self: @&Self, lo: u64, hi: u64) -> u64` | A value in `lo..hi`, without modulo bias |
| `shuffle` | `fn<T, R: Rng>(rng: @&R, items: [T])` | Fisher-Yates in place; the same state gives the same order |

---

### fs

**Module**: `ritzlib.fs`

High-level filesystem operations.

There is one path API, and every path is a `StrView`. A `"..."` literal is
already a StrView; a `String` passes `s.as_view()`; a C string passes
`strview_from_cstr(p)` (`ritzlib.cstr`). Every `Err` is an `Errno` (see [errno](#errno), which
fs re-exports): `NoEnt`, `Exist`, ..., or `Other(n)`; no fs function returns
a `-1` / `null` sentinel. A path of 4096 bytes or more fails with
`NameTooLong` without making a syscall.

**Targets.** `read_file`, `write_file`, `copy_file`, `stat` / `lstat`, the
path checks below, `file_size`, the path utilities and the mode helpers
compile for Linux and Harland (#4830, #4832); the rest is Linux-only.

**Path Checking** (lstat: a symlink is reported as itself, so `is_dir` of a
link to a directory is `false`):

| Function | Signature | Description |
|----------|-----------|-------------|
| `path_exists` | `fn(path: StrView) -> bool` | Anything exists at `path` (including a dangling symlink) |
| `is_dir` | `fn(path: StrView) -> bool` | Is directory? |
| `is_file` | `fn(path: StrView) -> bool` | Is regular file? |
| `is_symlink` | `fn(path: StrView) -> bool` | Is symlink? |
| `leads_to_dir` | `fn(path: StrView) -> bool` | Is a directory, or a symlink that leads to one (stat); `false` for a dangling link |
| `leads_to_file` | `fn(path: StrView) -> bool` | Is a regular file, or a symlink that leads to one (stat); `false` for a dangling link |
| `file_size` | `fn(path: StrView) -> Result<i64, Errno>` | Size in bytes (a symlink's own size) |

**Mode Helpers**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `mode_is_dir` | `fn(mode: i32) -> bool` | Check mode is directory |
| `mode_is_file` | `fn(mode: i32) -> bool` | Check mode is regular file |
| `mode_is_link` | `fn(mode: i32) -> bool` | Check mode is symlink |
| `mode_is_char` | `fn(mode: i32) -> bool` | Check mode is a character device |
| `mode_is_block` | `fn(mode: i32) -> bool` | Check mode is a block device |
| `mode_is_fifo` | `fn(mode: i32) -> bool` | Check mode is a FIFO |
| `mode_is_socket` | `fn(mode: i32) -> bool` | Check mode is a socket |

**stat / lstat**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `stat` | `fn(path: StrView) -> Result<Stat, Errno>` | Status of `path`, following symlinks |
| `lstat` | `fn(path: StrView) -> Result<Stat, Errno>` | Status of `path`; a symlink is reported as itself |

`Stat` is one type with a different record on each target (`ritzlib.sys`):
Linux's x86-64 `struct stat`, and Harland's [`harland.stat`](#harlandstat).
Code that builds for both reads it only through these methods; an `st_*`
field does not exist on Harland.

| Method | Returns | Linux | Harland |
|--------|---------|-------|---------|
| `kind()` | `StatKind` (`File`, `Dir`, `Symlink`, `CharDevice`, `BlockDevice`, `Fifo`, `Socket`, `Unknown`) | from the type bits | from the `FileKind` |
| `is_file()`, `is_dir()`, `is_symlink()` | `bool` | | |
| `byte_size()` | `i64` | `st_size` | 0 for a directory, console, pipe or pty |
| `permissions()` | `u32`, the 07777 bits | `st_mode & 07777` | the bits the file was made with (recorded, not enforced) |
| `type_mode()` | `i32`, Linux `st_mode` shape | `st_mode` | `kind_perm_mode(kind, perm)` |
| `link_count()` | `i64` | `st_nlink` | how many names the file has |
| `id()` | `Option<FileId>` (`device`, `inode`; `a.same(@b)`) | always `Some` | `None` until the namespace numbers its files |
| `same_file(@other)` | `bool`: one file under two names | | false when either has no id |
| `device()`, `inode()` | `i64` | `st_dev`, `st_ino` | the dataset; the inode or 0 |
| `owner_id()`, `group_id()` | `Option<i32>` | `Some(st_uid)`, `Some(st_gid)` | `None`: no owners |
| `mtime_sec()`, `mtime_nsec()` | `i64` | `st_mtime`, `st_mtime_ns` | the file clock |
| `atime_*()`, `ctime_*()` | `i64` | access, status change | the file clock again (one clock) |
| `rdevice()`, `block_count()`, `io_block()` | `i64` | `st_rdev`, `st_blocks`, `st_blksize` | 0; `size` in 512-byte blocks; 4096 |

`stat_kind_of_mode(mode)` and `stat_kind_of(kind)` are the two mappings
behind `kind()`, and `file_id(device, inode)` makes a `FileId` (`None` for
inode 0).

The path is a `StrView` and needn't be NUL-terminated, because it's copied
into a terminated buffer first. A missing file is `Err(NoEnt)`; a path of
4096 bytes or more gives `Err(NameTooLong)` without making a syscall.

```ritz
import ritzlib.errno { Errno }
import ritzlib.fs { lstat }
import ritzlib.result { Result }
import ritzlib.strview { StrView }
import ritzlib.sys { Stat }

fn regular_bytes(path: StrView) -> Result<i64, Errno>
    let st: Stat = lstat(path)?
    Ok(if st.is_file() then st.byte_size() else 0)
```

**Directory entries**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `dir_open` | `fn(path: StrView) -> Result<DirIter, Errno>` | Open a directory (`Err(NoEnt)`, `Err(NotDir)`, ...) |
| `dir_adopt` | `fn(fd: i32) -> Result<DirIter, Errno>` | Iterate a directory already open as `fd`, which the iterator closes |

**Methods** (`impl DirIter`, AGAST #4445):

| Method | Signature | Description |
|--------|-----------|-------------|
| `d.next()` | `fn() -> bool` | Advance; true if an entry is available, false at the end |
| `d.close()` | `fn()` | Close the fd and free the buffer early; a second close is a no-op. A dropped `DirIter` closes itself (`impl Drop`, AGAST #4928), so `close()` is only for releasing them before the end of scope |
| `d.entry()` | `fn() -> DirEntry` | Current entry after `d.next()` returns true |
| `d.next_entry()` | `fn() -> Option<DirEntry>` | Advance and return the next entry, `None` at the end |
| `d.entry_type()` | `fn() -> Option<u8>` | Type of the current entry (`DT_REG`, `DT_DIR`, ...), `None` if there is none |
| `d.entry_is_dir()` | `fn() -> bool` | Is the current entry a directory? |
| `d.entry_is_file()` | `fn() -> bool` | Is the current entry a regular file? |
| `d.entry_is_link()` | `fn() -> bool` | Is the current entry a symlink? |

```ritz
import ritzlib.sys
import ritzlib.fs
import ritzlib.strview

# Count regular files in `path` (0 if it can't be opened).
fn count_files(path: StrView) -> i64
    var dir: DirIter = match dir_open(path)
        Ok(d) => d
        Err(_) => return 0
    var n: i64 = 0
    while dir.next()
        let e: DirEntry = dir.entry()    # e.ino, e.kind, e.name: StrView
        if e.kind == DT_REG
            n += 1
    dir.close()
    n
```

`DirEntry.name` points into the iterator's buffer and doesn't include the NUL.
It is valid until the next `d.next()`/`d.next_entry()` or `d.close()` call.

**The raw `linux_dirent64` record** (what `DirIter` decodes):

```ritz
struct Dirent64
    d_ino: i64
    d_off: i64
    d_reclen: u16
    d_type: u8
```

**Dirent Types**: `DT_UNKNOWN`, `DT_FIFO`, `DT_CHR`, `DT_DIR`, `DT_BLK`, `DT_REG`, `DT_LNK`, `DT_SOCK`

**Path Utilities** (pure string work, no syscalls):

| Function | Signature | Description |
|----------|-----------|-------------|
| `path_join` | `fn(dir: StrView, name: StrView) -> String` | Join with exactly one `/`; an empty `dir` yields `name` |
| `path_basename` | `fn(path: StrView) -> StrView` | Final component (`"/a/b.txt"` -> `"b.txt"`) |
| `path_dirname` | `fn(path: StrView) -> StrView` | Before the last `/` (`"/a"`); `"/"` at top level, `"."` with no `/` |
| `path_extension` | `fn(path: StrView) -> StrView` | Extension without the dot (`"txt"`), or empty |
| `path_stem` | `fn(path: StrView) -> StrView` | `path` without its extension (`"/a/b"`) |

`path_basename`, `path_dirname`, `path_extension` and `path_stem` return views
into the input and don't allocate. A leading dot (`".gitignore"`) isn't an
extension.

**File Operations**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `read_file` | `fn(path: StrView) -> Result<String, Errno>` | Whole contents of a file |
| `read_file_capped` | `fn(path: StrView, max: i64) -> Result<String, Errno>` | Whole contents of a regular file of at most `max` bytes, for a file the program does not control: `Err(FBig)` past `max`, `Err(IsDir)` for a directory, `Err(Inval)` for a FIFO, device or socket, none of which is waited on; follows a symlink |
| `read_file_bytes_capped` | `fn(path: StrView, max: i64) -> Result<Vec<u8>, Errno>` | `read_file_capped` for binary contents, NULs included, with the same refusals |
| `write_file` | `fn(path: StrView, content: StrView) -> Result<i64, Errno>` | Create/truncate (0644) and write; `Ok` = bytes written |
| `write_file_bytes` | `fn(path: StrView, content: [u8]) -> Result<i64, Errno>` | `write_file` for binary content, NULs included; `Ok` = bytes written |
| `write_file_bytes_mode` | `fn(path: StrView, content: [u8], mode: i32) -> Result<i64, Errno>` | `write_file_bytes`, a new file made with permission bits `mode` (umask applies on Linux; Harland records bits only at creation) |
| `copy_file` | `fn(src: StrView, dest: StrView, mode: i32) -> Result<i64, Errno>` | Copy; `Ok` = bytes copied |
| `mkdir` | `fn(path: StrView, mode: i32) -> Result<i32, Errno>` | Create directory (`Ok(0)`; `Err(Exist)` if it exists) |
| `mkdir_all` | `fn(path: StrView) -> Result<(), Errno>` | `mkdir -p`: create `path` and every missing parent (0755); `Ok` if it is already a directory or a symlink to one, `Err(NotDir)` if it or a parent is something else |
| `mkdir_all_mode` | `fn(path: StrView, mode: i32) -> Result<(), Errno>` | `mkdir_all`, each directory it makes given permission bits `mode` less the creation mask (0777 leaves it to the umask) |
| `unlink` | `fn(path: StrView) -> Result<i32, Errno>` | Remove a non-directory (`Ok(0)`) |
| `rmdir` | `fn(path: StrView) -> Result<i32, Errno>` | Remove an empty directory (`Ok(0)`) |
| `list_dir` | `fn(path: StrView) -> Result<Vec<String>, Errno>` | A directory's names, without `.` and `..`; `Err(NotDir)` for a file |
| `temp_dir` | `fn() -> Result<StrView, Errno>` | The scratch directory: `$TMPDIR` if it is a directory by an absolute path, else `/tmp`; `Err(NoEnt)` if neither is |
| `temp_dir_from` | `fn(tmpdir: Option<StrView>) -> Result<StrView, Errno>` | `temp_dir`'s rule for a given `$TMPDIR` (`None`: unset) |

`mkdir`, `mkdir_all`, `unlink`, `rmdir`, `remove_dir_all`, `list_dir`, `temp_dir` and `cwd` work on Linux and Harland. Harland's
kernel gives a process `TMPDIR=/tmp`, a directory only RAM holds, unless its
spawn names another: a login's is a directory of its home, empty at login.

```ritz
import ritzlib.fs
import ritzlib.string
import ritzlib.result

# Write `text` to dir/name; 0 on success, else the errno's number.
fn save(dir: StrView, name: StrView, text: StrView) -> i32
    if not is_dir(dir)
        var made: Result<i32, Errno> = mkdir(dir, 493)    # 0755
        match made
            Ok(_) => pass
            Err(e) => return e.code()
    var path: String = path_join(dir, name)
    var r: Result<i64, Errno> = write_file(path.as_view(), text)
    match r
        Ok(_) => 0
        Err(e) => e.code()
```

**Paths, permissions, cwd** (AGAST #4637):

| Function | Signature | Description |
|----------|-----------|-------------|
| `access` | `fn(path: StrView, mode: i32) -> Result<(), Errno>` | `path` permits `mode`: `F_OK` (exists), or `R_OK` + `W_OK` + `X_OK` summed (real uid, as access(2)). Harland enforces no permission bits: an existing path permits every mode (AGAST #4959) |
| `chdir` | `fn(path: StrView) -> Result<(), Errno>` | Change the working directory |
| `cwd` | `fn() -> Result<String, Errno>` | The working directory, absolute; Linux and Harland |
| `rename` | `fn(from: StrView, to: StrView) -> Result<(), Errno>` | Move `from` to `to`, replacing a file there; `Err(Xdev)` across filesystems. Harland (syscall 82, AGAST #4959): files only (`Err(IsDir)`), EXDEV between /var and the rest |
| `chmod` | `fn(path: StrView, mode: i32) -> Result<(), Errno>` | Set permission bits (`493` = 0755) |
| `chown` | `fn(path: StrView, owner: u32, group: u32) -> Result<(), Errno>` | Set owner and group (`Err(Perm)` unless root or your own; `Err(NoSys)` on Harland) |
| `symlink` | `fn(target: StrView, link: StrView) -> Result<(), Errno>` | Create `link` pointing at `target` (which need not exist) |
| `hard_link` | `fn(existing: StrView, new_path: StrView) -> Result<(), Errno>` | Give the file at `existing` a second name, `new_path` (link(2)); `Err(Exist)` if `new_path` is taken. Harland has no link(2): `Err(NoSys)` |
| `creation_mask` | `fn() -> i32` | The process's umask: the permission bits a new file is made without. Harland has no permission bits: `0` |
| `set_creation_mask` | `fn(mask: i32) -> i32` | Make `mask` the process's umask and return the one it replaces, for the caller to put back. Harland has no permission bits: nothing changes, `0` |
| `read_link` | `fn(path: StrView) -> Result<String, Errno>` | A symlink's contents; `Err(Inval)` if `path` is not a symlink |
| `real_path` | `fn(path: StrView) -> Result<String, Errno>` | The absolute path with every link, `.` and `..` resolved, as realpath(3) gives it (a link is followed before a `..` after it); a relative `path` starts from the working directory. `Err(NoEnt)` for a missing name or an empty `path`, `Err(NotDir)` for a non-directory with more after it (a trailing `/` included), `Err(Loop)` after 40 links. Harland has no links: it checks each name exists |
| `set_times` | `fn(path: StrView, atime: FileTime, mtime: FileTime) -> Result<(), Errno>` | Set access/modification times (follows symlinks). Harland has no utimensat(2): `Err(NoSys)` |
| `birth_time` | `fn(path: StrView, follow: bool) -> Result<Option<i64>, Errno>` | When the file was created, in ns since the epoch (statx(2)'s btime); `None` when the file system records none. Harland: always `None` for an existing path |
| `fs_space` | `fn(path: StrView) -> Result<FsSpace, Errno>` | The space of the file system holding `path` (statfs(2)): `fs_type`, `block_size`, `fragment_size` (the unit of the counts), `blocks`, `free`, `available`, `files`, `files_free`. Harland has no statfs: `Err(NoSys)` |
| `remove_dir_all` | `fn(path: StrView) -> Result<(), Errno>` | Remove a directory and everything under it; symlinks are removed, never followed. `Err(NotDir)` for a file; the first other error stops the walk |
| `discard_file` | `fn(path: StrView)` | `unlink` with the error dropped on purpose: clean-up of a temporary file on a path that already has its own result |
| `discard_tree` | `fn(path: StrView)` | `remove_dir_all` with the error dropped on purpose, as `discard_file` |

`FileTime` is `Now`, `Omit` (leave it unchanged) or `At(ns)`, nanoseconds since
the Unix epoch; `touch` is `set_times(path, FileTime.Now, FileTime.Now)`.

```ritz
import ritzlib.fs
import ritzlib.string
import ritzlib.result

# Run in `dir`, then come back: 0, or the errno's number.
fn in_dir(dir: StrView) -> i32
    match cwd()
        Ok(home) =>
            match chdir(dir)
                Ok(_) => pass
                Err(e) => return e.code()
            # ... work relative to `dir` ...
            match chdir(home.as_view())
                Ok(_) => 0
                Err(e) => e.code()
        Err(e) => e.code()
```

---

### fs.temp

**Module**: `ritzlib.fs.temp`

Scratch paths that clean up after themselves (AGAST #5242). `TempDir` and
`TempFile` create an unpredictable name under `$TMPDIR` (else `/tmp`) and
remove it on `Drop`; a symlink inside a `TempDir` is removed, never followed,
so nothing outside the tree is touched. On Linux the directory is `0700` and
the file `0600`; Harland enforces no permission bits. A name collision retries
with fresh OS randomness, up to `TEMP_NAME_RETRIES` times.

| Item | Signature | Description |
|------|-----------|-------------|
| `TempDir.new` | `fn() -> Result<TempDir, Errno>` | A new scratch directory |
| `TempDir.new_in` | `fn(parent: StrView, prefix: StrView) -> Result<TempDir, Errno>` | A new directory under `parent` |
| `TempDir.path` | `fn(self: @TempDir) -> StrView` | The directory's path |
| `TempDir.keep` | `fn(self: TempDir) -> String` | Take the path and leave the tree in place |
| `TempFile.new` | `fn() -> Result<TempFile, Errno>` | A new scratch file (`O_EXCL`, `0600` on Linux) |
| `TempFile.new_in` | `fn(parent: StrView, prefix: StrView) -> Result<TempFile, Errno>` | A new file under `parent` |
| `TempFile.path` | `fn(self: @TempFile) -> StrView` | The file's path |
| `TempFile.read` / `read_exact` / `read_to_end` | as `Fd` | Read from the file |
| `TempFile.write` / `write_all` / `write_str` | as `Fd` | Write to the file |
| `TempFile.seek` | `fn(self: @TempFile, offset: i64, whence: i32) -> Result<i64, Errno>` | Move the position (`SEEK_*` from `ritzlib.fd`) |
| `TempFile.fsync` | `fn(self: @TempFile) -> Result<(), Errno>` | Flush to stable storage |
| `TempFile.persist` | `fn(self: TempFile, dest: StrView) -> Result<(), Errno>` | Rename into `dest`, disarming `Drop` |

There is no `Read`/`Write`/`Seek` trait in ritzlib: a `TempFile` exposes the
method surface of `Fd`, whose descriptor it owns.

```ritz
import ritzlib.fs { write_file, path_join }
import ritzlib.fs.temp { TempDir }
import ritzlib.string { String }

# Write a scratch file and let the tree remove itself; 0, or the errno's number.
fn scratch_roundtrip() -> i32
    let d: TempDir = match TempDir.new()
        Ok(x) => x
        Err(e) => return e.code()
    let file: String = path_join(d.path(), "note.txt")
    match write_file(file.as_view(), "hello")
        Ok(_) => 0
        Err(e) => e.code()
```

---

### fs.copy

**Module**: `ritzlib.fs.copy`

| Function | Signature | Description |
|----------|-----------|-------------|
| `copy_dir_all` | `fn(src: StrView, dest: StrView) -> Result<(), Errno>` | Copy a directory and everything under it into `dest`, made when missing; files keep their permission bits, symlinks are skipped; the first error stops the copy |

### fs.walk

**Module**: `ritzlib.fs.walk`

A recursive, sorted directory walk. `Walk.new(root)` yields every descendant of
`root` depth first, each as `Result<WalkEntry, WalkError>`; the root itself is
not yielded. Entries within a directory are byte-order sorted by default, so a
listing does not depend on the filesystem's order. A symlink is reported as
`Link` and not entered unless `follow_symlinks(true)`; a followed link back into
a directory on the current path is reported as `Loop` and never entered, so the
walk terminates. An unreadable directory is one `Unreadable` error after which
the walk continues with its siblings. `MAX_WALK_DEPTH` (64) caps the explicit
stack so a hostile deep tree cannot exhaust memory; the walk is iterative, so
depth does not grow the call stack.

**Builder options** (each consumes and returns the walk):

| Method | Effect |
|--------|--------|
| `follow_symlinks(on: bool)` | Enter directory symlinks; a loop is reported, not followed (default off) |
| `max_depth(n: i64)` | Yield nothing deeper than `n` (clamped to `0..MAX_WALK_DEPTH`; default `MAX_WALK_DEPTH`) |
| `sorted(on: bool)` | Sort each directory's names by byte order (default on) |
| `same_device(on: bool)` | Do not enter a directory on another device (default off) |

**Iteration**: `walk.next() -> Option<Result<WalkEntry, WalkError>>`.
`walk.skip_current_dir() -> bool` keeps the walk out of the directory the last
`next()` yielded (false when that entry was not a directory). A `WalkEntry`
carries `path` (the root as written joined with the relative path), `rel_path`,
`depth` (a direct child is 1) and `kind` (`File`, `Dir`, `Link`, `Other`, from
lstat). `WalkError.describe()` renders a variant as one line; it consumes the
error.

```ritz
import ritzlib.fs.walk
import ritzlib.io { eprintln }
import ritzlib.option
import ritzlib.result
import ritzlib.string
import ritzlib.strview { StrView }

# Print every regular file under `root`, one relative path per line; report an
# unreadable directory on stderr and keep walking.
fn list_files(root: StrView) -> i32
    var walk: Walk = Walk.new(root)
    loop
        match walk.next()
            Some(r) =>
                match r
                    Ok(e) =>
                        match e.kind
                            FileType.File =>
                                print("{e.rel_path.as_view()}\n")
                            _ => pass
                    Err(err) =>
                        eprintln("{err.describe().as_view()}\n")
            None => break
    0
```

---

### fs.atomic

**Module**: `ritzlib.fs.atomic`

Crash-safe whole-file replacement: git's `.lock` protocol. `LockFile.acquire`
creates `<path>.lock` with `O_CREAT|O_EXCL`; `commit` fsyncs the lock, renames
it over the target and fsyncs the target's directory, so a crash leaves either
the old file or the new one, never a torn one. Dropping a `LockFile` without
committing unlinks the lock and leaves the target as it was. `write_atomic` is
the whole sequence on Linux. `LockFile` is Linux-only; on Harland, whose
kernel commits a written file whole at its close,
`write_atomic` is a plain write with the same old-or-new guarantee.

| Item | Signature | Description |
|------|-----------|-------------|
| `LockFile.acquire` | `fn(path: StrView) -> Result<LockFile, LockError>` | Create and hold `<path>.lock`. `Err(Held)` when another writer has it; `Err(Failed(e))` for another create error |
| `LockFile.write_all` | `fn(self: @&LockFile, bytes: Span<u8>) -> Result<(), Errno>` | The `Write` trait: write the replacement's bytes into the lock |
| `LockFile.commit` | `fn(self: LockFile) -> Result<(), CommitError>` | fsync the lock, rename it over the target, fsync the directory; takes the lock. `Sync`, `Close` and `Rename` leave the target untouched; `SyncDir` means it is replaced but not durable |
| `write_atomic` | `fn(path: StrView, bytes: Span<u8>) -> Result<(), Errno>` | Acquire, write and commit. `Err(Exist)` while another writer holds it |
| `LockError.errno` | `fn(self: LockError) -> Errno` | `Held` is `Exist`; `Failed(e)` is `e` |
| `CommitError.errno` | `fn(self: CommitError) -> Errno` | The errno of the failed commit step |
| `LockError.describe` | `fn(self: @LockError) -> String` | One line for the user; `Failed(e)` carries `e`'s message |
| `CommitError.describe` | `fn(self: @CommitError) -> String` | One line naming the failed step and its errno's message |

A regular target's permission bits are carried to the replacement. A symlink
is replaced by a regular file at mode 0644 and its target is left untouched,
as git replaces the link.

```ritz
import ritzlib.errno { Errno }
import ritzlib.fs.atomic { LockFile, Write, write_atomic }
import ritzlib.result { Result }
import ritzlib.span { Span }
import ritzlib.strview { StrView }

# Replace `path` with `bytes`, or leave what was there: Err says why not.
fn save(path: StrView, bytes: Span<u8>) -> Result<(), Errno>
    write_atomic(path, bytes)

# The same, spelled out when the bytes are built in more than one piece.
fn save_streamed(path: StrView, first: Span<u8>, rest: Span<u8>) -> Result<(), Errno>
    var lock: LockFile = match LockFile.acquire(path)
        Ok(l) => l
        Err(e) => return Err(e.errno())
    lock.write_all(first)?
    lock.write_all(rest)?
    match lock.commit()
        Ok(_) => Ok(())
        Err(e) => Err(e.errno())
```

---

### config

**Module**: `ritzlib.config`

Configuration files, overrides first. `/etc` holds the image's defaults and
is read-only on Harland; a file is changed by one at the same path in
`/run/etc` (until reboot) or `/var/etc` (kept). A program names the `/etc`
path and gets the first of `/run/etc/<path>`, `/var/etc/<path>` and
`/etc/<path>` that exists, the same on Linux; removing an override brings
the default back. A path outside `/etc`, or one with a `..` in it, is read
as it is, so a path the user chose can go through the same call.

| Item | Signature | Description |
|------|-----------|-------------|
| `config_read` | `fn(path: StrView) -> Result<String, ConfigFileError>` | The winning file's whole contents |
| `config_read_layered` | `fn(path: StrView) -> Result<LayeredConfig, ConfigFileError>` | The winning file's `text`, and the `layer` it is from: a `ConfigLayer`, one of `Temporary` (`/run/etc`), `Persistent` (`/var/etc`), `Image` (`/etc`) and `Unlayered` (a path with no overrides) |
| `config_open` | `fn(path: StrView) -> Result<Fd, ConfigFileError>` | The winning file, open for reading |
| `config_find` | `fn(path: StrView) -> Result<String, ConfigFileError>` | The winning file's or directory's path |
| `config_names` | `fn(dir: StrView) -> Result<Vec<String>, ConfigFileError>` | The names in `dir` of every layer, each once, in byte order |
| `ConfigTree.under` | `fn(root: StrView) -> ConfigTree` | The three layers below `root`, with `find`, `open`, `read`, `read_layered` and `names`: a test's own tree |
| `ConfigFileError.errno` | `fn(self: ConfigFileError) -> Errno` | `NotFound` is `NoEnt`; `Unreadable(e)` is `e` |
| `ConfigFileError.message` | `fn(self: ConfigFileError) -> StrView` | The failure in words |

`NotFound` means no layer has the path. `Unreadable(e)` means the first
layer that has it could not be read: a broken override is an error, never
the default in disguise. Secrets and state (authd's accounts) are not
configuration and do not go through here.

```ritz
import ritzlib.config { config_read }
import ritzlib.errno { Errno }
import ritzlib.result { Result }
import ritzlib.string { String, string_from }

# This machine's name; `localhost` when no layer names one.
fn host_name() -> Result<String, Errno>
    match config_read("/etc/hostname")
        Ok(text) => Ok(string_from(text.as_view().trim()))
        Err(e) =>
            match e
                NotFound => Ok(string_from("localhost"))
                Unreadable(why) => Err(why)
```

---

### confined

**Module**: `ritzlib.confined`

Resolve, open and change untrusted relative paths under one directory: an
archive entry, a checkout, a URL path. A `ConfinedRoot` holds the directory's
fd and walks every name one component at a time with `openat(2)` and
`O_NOFOLLOW`, so neither `..` nor a symlink in the tree can carry an
operation outside it. The root closes when it drops. `remove`, `remove_dir`
and `symlink` rest on `unlinkat(2)` and `symlinkat(2)`, on Linux and Harland
alike: a link at the last name is removed, or refused with `Io(Exist)`,
never followed.

| Item | Signature | Description |
|------|-----------|-------------|
| `confined_root_open` | `fn(root: StrView) -> Result<ConfinedRoot, Errno>` | Open `root` as the directory names resolve under |
| `confined_root_with_deny` | `fn(root: StrView, deny: Span<StrView>) -> Result<ConfinedRoot, Errno>` | The same, refusing any component in `deny` (borrowed) |
| `ConfinedRoot.join` | `fn(self: @ConfinedRoot, rel: StrView) -> Result<String, ConfineError>` | The normal relative form, or `Absolute`, `Escape`, `Empty`, `Nul`, `Denied`, `TooLong` |
| `ConfinedRoot.open_file` | `fn(self: @ConfinedRoot, rel: StrView, flags: i32) -> Result<Fd, ConfineError>` | Open an existing file; `Symlink` for a link at the end |
| `ConfinedRoot.open_read` | `fn(self: @ConfinedRoot, rel: StrView) -> Result<Fd, ConfineError>` | Open an existing file read-only, with `open_file`'s errors |
| `ConfinedRoot.create` | `fn(self: @ConfinedRoot, rel: StrView, mode: i32) -> Result<Fd, ConfineError>` | Create or truncate for writing |
| `ConfinedRoot.create_new` | `fn(self: @ConfinedRoot, rel: StrView, mode: i32) -> Result<Fd, ConfineError>` | Create for writing; `Io(Exist)` if the name is taken |
| `ConfinedRoot.mkdir` | `fn(self: @ConfinedRoot, rel: StrView, mode: i32) -> Result<(), ConfineError>` | Create one directory under an existing parent |
| `ConfinedRoot.mkdir_all` | `fn(self: @ConfinedRoot, rel: StrView, mode: i32) -> Result<(), ConfineError>` | Create the directory and its missing parents |
| `ConfinedRoot.remove` | `fn(self: @ConfinedRoot, rel: StrView) -> Result<(), ConfineError>` | Remove a file or symlink (never its target); `Io(NoEnt)`, `Io(IsDir)` |
| `ConfinedRoot.remove_dir` | `fn(self: @ConfinedRoot, rel: StrView) -> Result<(), ConfineError>` | Remove an empty directory; `Io(NotEmpty)`, `Io(NotDir)` |
| `ConfinedRoot.remove_dir_all` | `fn(self: @ConfinedRoot, rel: StrView) -> Result<(), ConfineError>` | Remove a directory and everything in it, links themselves and never their targets; `Io(NoEnt)`, `Io(NotDir)` for a link or file at `rel`, `TooLong` past 128 levels |
| `ConfinedRoot.symlink` | `fn(self: @ConfinedRoot, rel: StrView, target: StrView) -> Result<(), ConfineError>` | Create a link holding `target`, which is only text; `Nul`, `Empty`, `TooLong`, `Io(Exist)` |
| `ConfinedRoot.close` | `fn(self: @&ConfinedRoot) -> Result<(), Errno>` | Close early; a second close is a no-op |
| `ConfineError.name` | `fn(self: @ConfineError) -> StrView` | The variant's name: `"Escape"`, `"Io"`, ... |
| `ConfineError.describe` | `fn(self: @ConfineError) -> String` | One line for the user; `Io(e)` is `e`'s message |

---

### fd

**Module**: `ritzlib.fd`

`Fd`, an owned file descriptor whose every fallible operation returns
`Result<_, Errno>` (AGAST #4637). Programs hold an `Fd`, never a bare `i32`
and a negative errno; the raw `sys_*` fd calls are the kernel-ABI layer under
it. `ritzlib.fd` re-exports `ritzlib.errno`, the `O_*` open flags, `LOCK_*`
and `Stat` from `ritzlib.sys`, and defines `SEEK_SET`, `SEEK_CUR`, `SEEK_END`.

**Targets** (#4832): the module compiles for Linux and Harland. On Harland
`fd_open` (a file `O_CREAT` makes gets `mode`), `read*`, `write*`, `seek`,
`stat` and `close` reach the kernel; `stat` of a file fd reports the file as
the fd opened it (a write fd's bytes land on close), and of fds 0-2 the
console (`S_IFCHR`). The nonblocking calls work on its pipes;
`set_nonblocking(true)` is `Err(Inval)` on the console and a pty, whose
reads always wait. `dup`, `dup_to`, `lock` and `sendfile` are `Err(NoSys)`
there, and `poll` is Linux-only (Harland: `ritzlib.timedread`). `pipe` reaches
Harland's pipe (29, #4955), whose fds also report `S_IFIFO`; on Linux it is
`pipe2(O_CLOEXEC)`, so a program `ritzlib.command` starts holds only the ends
it was given.

```ritz
struct Fd
    fd: i32            # -1 once closed

struct Pipe
    read: Fd
    write: Fd
```

**Ownership.** An `Fd` from `fd_open`, `pipe`, `dup` or `fd_adopt` owns its
descriptor; close it once with `close()`, which marks it closed (`raw()` is
`-1`), so a second close is `Ok(())` and closes nothing. An `impl Drop` will
close it automatically once Drop lands (#1854). `fd_stdin` / `fd_stdout` /
`fd_stderr` borrow the standard streams, and `fd_borrow` any number owned
elsewhere: never close those. A read or write
interrupted by a signal is retried, so `Err(Intr)` never escapes.

| Function | Signature | Description |
|----------|-----------|-------------|
| `fd_open` | `fn(path: StrView, flags: i32, mode: i32) -> Result<Fd, Errno>` | open(2): `O_RDONLY`, `O_WRONLY + O_CREAT + O_TRUNC`, ...; `mode` when created (`420` = 0644). `NameTooLong` at 4096 bytes, no syscall |
| `pipe` | `fn() -> Result<Pipe, Errno>` | A new pipe; both ends owned by the caller |
| `memfd_create` | `fn(name: StrView, flags: i32) -> Result<Fd, Errno>` | memfd_create(2): an anonymous in-memory file `name` (for `/proc` diagnostics), `flags` such as `MFD_CLOEXEC`; the StrView name is NUL-terminated for the syscall, a name over 255 bytes truncated. Linux. Harland returns `Err(Errno.NoSys)`. |
| `fd_stdin` / `fd_stdout` / `fd_stderr` | `fn() -> Fd` | The standard streams, borrowed |
| `fd_adopt` | `fn(raw: i32) -> Fd` | Own a raw descriptor (a socket, an inherited fd); `-1` gives a closed Fd |
| `fd_borrow` | `fn(raw: i32) -> Fd` | Use a raw descriptor someone else owns and closes (a `Socket`'s fd, a caller's number): never close it |
| `poll` | `fn(fds: Span<PollFd>, timeout_ms: i32) -> Result<i32, Errno>` | poll(2) on `PollFd { fd, events: POLLIN, revents: 0 }` entries: `Ok` = how many have events, `Ok(0)` on timeout (`-1` waits forever); a dead number is `POLLNVAL` in its revents; `Err(Intr)` on a signal. `PollFd.unwatched()` is an entry it skips, for a slot with nothing to wait for. Linux |

| Method | Signature | Description |
|--------|-----------|-------------|
| `f.read(buf)` | `fn(buf: Span<u8>) -> Result<i64, Errno>` | Up to `buf.len` bytes; `Ok(0)` at EOF |
| `f.read_exact(buf)` | `fn(buf: Span<u8>) -> Result<(), Errno>` | Fill all of `buf` across short reads; `Err(Io)` if EOF comes first |
| `f.read_full(buf)` | `fn(buf: Span<u8>) -> Result<i64, Errno>` | Fill `buf` across short reads or stop at EOF; `Ok` = bytes read, short only at EOF |
| `f.read_to_end(out)` | `fn(out: @&String) -> Result<i64, Errno>` | Append everything to EOF; `Ok` = bytes appended |
| `f.read_to_vec(v)` | `fn(v: @&Vec<u8>) -> Result<i64, Errno>` | The same into a `Vec<u8>`, for a parser to point a `Buffer` at; `Err(NoMem)` when `v` can't grow |
| `f.write(data)` | `fn(data: Span<u8>) -> Result<i64, Errno>` | One write(2); may be short |
| `f.write_all(data)` | `fn(data: Span<u8>) -> Result<(), Errno>` | Retry short writes; `Err(Pipe)` once the reader is gone (SIGPIPE ignored) |
| `f.write_str(s)` | `fn(s: StrView) -> Result<(), Errno>` | `write_all` of a StrView |
| `f.close()` | `fn() -> Result<(), Errno>` | Close and mark closed; a second close is `Ok(())` |
| `f.close_quiet()` | `fn()` | `close()` with the error dropped (close(2) releases the descriptor either way): for a caller with nothing to flush |
| `f.dup()` | `fn() -> Result<Fd, Errno>` | A new owned descriptor for the same open file |
| `f.write_errno(e)` | `fn(e: Errno) -> Result<i64, Errno>` | strerror(3)'s text for `e` in one write, no newline: Ok(bytes written); `Other(n)` gives `"Unknown error <n>"` |
| `f.dup_to(target)` | `fn(target: i32) -> Result<(), Errno>` | dup2(2): make descriptor `target` (e.g. `1`) this file; `f` stays open |
| `f.seek(offset, whence)` | `fn(offset: i64, whence: i32) -> Result<i64, Errno>` | lseek(2); `Ok` = new offset |
| `f.stat()` | `fn() -> Result<Stat, Errno>` | fstat(2) |
| `f.truncate(len)` | `fn(len: i64) -> Result<(), Errno>` | ftruncate(2) |
| `f.chmod(mode)` | `fn(mode: i32) -> Result<(), Errno>` | fchmod(2) |
| `f.lock(op)` | `fn(op: i32) -> Result<(), Errno>` | flock(2): `LOCK_SH`, `LOCK_EX`, `LOCK_UN`, `+ LOCK_NB` |
| `f.sendfile(out, offset, count)` | `fn(out: @Fd, offset: i64, count: i64) -> Result<i64, Errno>` | sendfile(2): up to `count` bytes of `f` from `offset` to `out`, in the kernel; `Ok` = bytes sent, `Ok(0)` at EOF; `f`'s own offset doesn't move |
| `f.set_nonblocking(on)` | `fn(on: bool) -> Result<(), Errno>` | Set or clear `O_NONBLOCK` (fcntl(2)), other flags kept; it belongs to the open file, so a dup changes too |
| `f.is_nonblocking()` | `fn() -> Result<bool, Errno>` | Is `O_NONBLOCK` set? |
| `f.can_read()` | `fn() -> Result<bool, Errno>` | Is it open for reading (`F_GETFL`)? False for a pipe's write end; `Err(BadF)` for no open file |
| `f.can_write()` | `fn() -> Result<bool, Errno>` | Is it open for writing? False for a pipe's read end; `Err(BadF)` for no open file |
| `f.try_read(buf)` | `fn(buf: Span<u8>) -> Result<TryRead, Errno>` | One read on a nonblocking Fd: `Ok(Data(n))`, `Ok(Eof)`, `Ok(WouldBlock)` (EAGAIN: poll for `POLLIN`), else `Err` (AGAST #4815) |
| `f.try_write(data)` | `fn(data: Span<u8>) -> Result<TryWrite, Errno>` | One write on a nonblocking Fd: `Ok(Wrote(n))`, possibly short, `Ok(WouldBlock)` when full (poll for `POLLOUT`); `Err(Pipe)` once the reader is gone, with SIGPIPE blocked or ignored |
| `f.raw()` | `fn() -> i32` | The number, for a kernel-ABI hand-off (poll, io_uring); ownership stays |
| `f.valid()` | `fn() -> bool` | Open? |
| `f.poll_readable()` | `fn() -> PollFd` | A poll entry waiting for this Fd to be readable; a closed Fd's (-1) is skipped by `poll` |
| `Pipe.closed()` | `fn() -> Pipe` | A pipe with both ends closed (-1): a slot to fill later, whose close closes nothing |
| `p.close()` (Pipe) | `fn() -> Result<(), Errno>` | Close both ends |
| `p.close_quiet()` (Pipe) | `fn()` | Close both ends, the errors dropped |

Every method on a closed `Fd` is `Err(BadF)` without a syscall.

```ritz
import ritzlib.fd
import ritzlib.string
import ritzlib.result

# The contents of `path` with a trailing line added, written back.
fn append_line(path: StrView, line: StrView) -> Result<(), Errno>
    match fd_open(path, O_RDWR + O_CREAT, 420)
        Ok(f) =>
            var file: Fd = f
            match file.seek(0, SEEK_END)
                Ok(_) => pass
                Err(e) =>
                    file.close()
                    return Err(e)
            let w: Result<(), Errno> = file.write_str(line)
            file.close()
            w
        Err(e) => Err(e)
```

---

### iovec

**Module**: `ritzlib.iovec`

Vectored I/O for efficient scatter/gather writes (zero-copy where possible).

```ritz
struct Iovec
    base: *u8      # Pointer to buffer
    len: u64       # Length of buffer

pub struct IoVecBuilder
    iovecs: [32]Iovec
    pool: [512]u8
    count: i32
    pool_used: i32
```

The builder's operations are methods (`impl IoVecBuilder`, AGAST #4445).
Every append returns `Result<i32, IovecError>`, written `R` below;
`IovecError` is `TooManyVecs` or `PoolFull`.

**Builder Operations**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.init()` | `fn()` | Initialize builder |
| `b.reset()` | `fn()` | Reset for reuse |
| `b.ptr()` | `fn() -> *Iovec` | Get iovec array |
| `b.count()` | `fn() -> i32` | Get count |

**Append Operations**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.append_span(s)` | `fn(s: Span<u8>) -> R` | Append span (zero-copy) |
| `b.append_static(s)` | `fn(s: StrView) -> R` | Append a view's bytes (zero-copy) |
| `b.append_bytes(data)` | `fn(data: Span<u8>) -> R` | Append bytes (zero-copy) |
| `b.append_str(s)` | `fn(s: Span<u8>) -> R` | Append a slice (zero-copy) |
| `b.append_copy(s)` | `fn(s: StrView) -> R` | Append (copy to pool) |
| `b.append_int(n)` | `fn(n: i64) -> R` | Append integer |
| `b.append_uint(n)` | `fn(n: u64) -> R` | Append unsigned int |
| `b.append_crlf()` | `fn() -> R` | Append CRLF |

**Utilities**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.write_all(fd)` | `fn(fd: @Fd) -> Result<(), Errno>` | Gather-write every entry, in order, with writev(2); resumes a short write, retries EINTR, `Err(Io)` if the kernel takes nothing |
| `b.total_len()` | `fn() -> i64` | Total bytes |
| `b.debug_print()` | `fn()` | Debug output |

---

## Networking

### net_record

**Module**: `ritzlib.net_record`

Harland's published network records (docs/RING2_NET.md). `net_info_into`
copies one NetInfo (`NET_INFO_BYTES`, 12) and `net_addr_into` one NetAddr
(`NET_ADDR_BYTES`, 432), the sizes `driver_abi/test/test_layout.ritz` pins. A shorter buffer is
`Err(Inval)` before the kernel writes. `net_exchange` returns the app's
exchange. `net_publish` and `net_publish_async` publish a record the
caller holds. No published record is the kernel's ENODEV, as `NoDev`.

**Targets**: Linux has no snapshot, no exchange and no publish. A buffer
long enough for the record, and `net_exchange`, `net_publish` and
`net_publish_async`, are `Err(NoSys)`. A short buffer is `Err(Inval)` on
either target.

```ritz
import ritzlib.net_record

fn read_link() -> i32
    var info: [NET_INFO_BYTES]u8 = [0; NET_INFO_BYTES]
    match net_info_into(@info)
        Ok(_) => 0
        Err(_) => 1
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `net_info_into` | `fn([u8]) -> Result<(), Errno>` | Copy the link record into the buffer. `Err(Inval)` under 12 bytes, `NoDev` while nothing is published, `Fault` when the buffer is not writable |
| `net_addr_into` | `fn([u8]) -> Result<(), Errno>` | Copy the address record into the buffer. `Err(Inval)` under 432 bytes, `NoDev` with no lease, `Fault` when the buffer is not writable |
| `net_exchange` | `fn() -> Result<CapHandle, Errno>` | The app's exchange with the network service. `NoDev` while no service is published. The generation may set the high bit |
| `net_publish` | `fn(u64) -> Result<(), Errno>` | Publish the record the handle names. `Err(Perm)` without a publish right on the link or the address object, `Err(Again)` while its generation is not yet stable |
| `net_publish_async` | `fn(u64) -> Result<(), Errno>` | Ask the kernel to publish and return without waiting. The call itself does not fail on Harland; a refused handle is reported on the service's next publish |

| Constant | Value | Description |
|----------|-------|-------------|
| `NET_INFO_BYTES` | `12` | The bytes of one NetInfo record |
| `NET_ADDR_BYTES` | `432` | The bytes of one NetAddr record |

```ritz
import ritzlib.net_record

fn publish_link(handle: u64) -> i32
    match net_publish(handle)
        Ok(_) => 0
        Err(_) => 1
```

### net_addr

**Module**: `ritzlib.net_addr`

IP addresses as values, parsed once at the edge and formatted only when
printed. IPv4 text is a dotted quad. IPv6 text follows RFC 5952 (lowercase,
the longest run of zero groups collapsed to `::`, the first on a tie, and a
single zero group left alone), and parsing follows RFC 4291 §2.2 including
an embedded IPv4 tail. A socket address may carry a numeric IPv6 scope
(`[fe80::1%2]:53`). A failure is an `AddrParseError` naming why; there is no
zero-address sentinel. These are core ritzlib values, so a kernel can use
them; a named zone is an OS interface lookup and is refused here.

```ritz
import ritzlib.net_addr
import ritzlib.result { Result }
import ritzlib.strview { StrView }

# The port of `1.2.3.4:53` or `[fe80::1%2]:53`.
fn port_of(text: StrView) -> Result<u16, AddrParseError>
    match SocketAddr.parse(text)
        Ok(a) => Ok(a.port())
        Err(e) => Err(e)

# Whether the text spells a loopback address in either family.
fn is_loopback(text: StrView) -> bool
    match IpAddr.parse(text)
        Ok(a) => a.is_loopback()
        Err(_) => false
```

**Types**: `Ipv4Addr` (four octets), `Ipv6Addr` (eight 16-bit groups),
`IpAddr` (`V4` or `V6`), `SocketAddr` (address, port, scope id).

| Method | Signature | Description |
|--------|-----------|-------------|
| `Ipv4Addr.parse(s)` | `fn(s: StrView) -> Result<Ipv4Addr, AddrParseError>` | Dotted quad; no leading zero |
| `Ipv6Addr.parse(s)` | `fn(s: StrView) -> Result<Ipv6Addr, AddrParseError>` | RFC 4291 §2.2, `::`, embedded IPv4 |
| `IpAddr.parse(s)` | `fn(s: StrView) -> Result<IpAddr, AddrParseError>` | Either family; a colon means IPv6 |
| `SocketAddr.parse(s)` | `fn(s: StrView) -> Result<SocketAddr, AddrParseError>` | `1.2.3.4:53`, `[::1]:53`, `[fe80::1%2]:53` |
| `Ipv4Addr.localhost()` | `fn() -> Ipv4Addr` | `127.0.0.1` |
| `Ipv6Addr.localhost()` | `fn() -> Ipv6Addr` | `::1` |
| `SocketAddr.localhost_v4(port)` | `fn(port: u16) -> SocketAddr` | `127.0.0.1:port` |
| `SocketAddr.localhost_v6(port)` | `fn(port: u16) -> SocketAddr` | `[::1]:port` |
| `addr.to_string()` | `fn() -> String` | The text form in a new `String` |
| `addr.write_into(out)` | `fn(out: @&String)` | Append the text form to a `String` |

**Predicates**: `is_unspecified`, `is_loopback`, `is_multicast`,
`is_link_local` on every address type; `is_private` on `Ipv4Addr`,
`is_unique_local` on `Ipv6Addr` (and on `IpAddr`, where the other family
yields `false`).

**Bytes and conversions**: `Ipv4Addr.octets`, `to_u32`, `from_u32`,
`from_octets`; `Ipv6Addr.segments`, `to_bytes`, `from_bytes`,
`from_segments`; `Ipv4Addr.to_ipv4_mapped`, `Ipv6Addr.is_ipv4_mapped` and
`to_ipv4_mapped`.

### net

**Module**: `ritzlib.net`

TCP/IP socket operations, plus AF_UNIX streams (`unix_listen`, `unix_accept`, `unix_connect`, `unix_socketpair`) and one-descriptor passing (`unix_send_fd`, `unix_recv_fd`). Every fallible function returns a `Result` whose
`Err` is a `ritzlib.errno` `Errno` (AGAST #4298; it was a positive `i32`
errno), and `net` re-exports `ritzlib.errno`. Compare with the raw numbers
via `e.code() == EINVAL`, or match the variant:

```ritz
import ritzlib.net

# A listener on 127.0.0.1:`port`, or the errno that stopped it.
fn open_listener(port: i32) -> Result<Socket, Errno>
    var sock: Socket = socket_tcp()?
    match sock.bind("127.0.0.1", port)
        Ok(_) => pass
        Err(e) =>
            sock.close()
            return Err(e)
    sock.listen(128)?
    Ok(sock)

# Whether something else already holds `port`.
fn port_taken(port: i32) -> bool
    match open_listener(port)
        Ok(s) =>
            var t: Socket = s
            t.close()
            false
        Err(e) => match e
            AddrInUse => true
            _ => false
```

**Constants**:
- Address families: `AF_INET` (2), `AF_INET6` (10)
- Socket types: `SOCK_STREAM` (TCP), `SOCK_DGRAM` (UDP), `SOCK_NONBLOCK`, `SOCK_CLOEXEC`
- Options: `SOL_SOCKET`, `SO_REUSEADDR`, `SO_REUSEPORT`, `TCP_NODELAY`
- Epoll: `EPOLLIN`, `EPOLLOUT`, `EPOLLERR`, `EPOLLHUP`, `EPOLLET`

**Structures**:

```ritz
import ritzlib.fd { Fd }
import ritzlib.net_addr { SocketAddr }

struct SockAddrIn
    family: i16
    port: u16
    addr: u32
    zero: [8]u8

struct Socket
    fd: i32
    family: i32
    socktype: i32

# The kernel's packed epoll_event: 12 bytes, data at offset 4.
[[packed]]
struct EpollEvent
    events: u32
    data: u64

# An epoll instance; owns its descriptor, which Drop closes.
pub struct Epoll
    fd: Fd

# One datagram from Socket.recv_from: its length and sender.
struct Datagram
    len: i64
    from: SocketAddr
```

**Byte Order**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `htons` | `fn(val: i32) -> u16` | Host to network (16-bit) |
| `ntohs` | `fn(val: u16) -> i32` | Network to host (16-bit) |
| `htonl` | `fn(val: i64) -> u32` | Host to network (32-bit) |
| `parse_ipv4` | `fn(s: StrView) -> Option<u32>` | Parse "127.0.0.1" (network order); `None` unless exactly four octets 0-255 |

**Socket Creation**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `socket_tcp` | `fn() -> Result<Socket, Errno>` | A TCP socket, or `Err(errno)` from socket(2) (e.g. `MFile`) |
| `socket_tcp_nonblock` | `fn() -> Result<Socket, Errno>` | A non-blocking TCP socket, or `Err(errno)` |
| `socket_udp` | `fn() -> Result<Socket, Errno>` | A UDP socket, or `Err(errno)` |
| `socket_tcp_for` | `fn(addr: @SocketAddr) -> Result<Socket, Errno>` | A TCP socket of `addr`'s family, IPv4 or IPv6 |
| `socket_tcp_nonblock_for` | `fn(addr: @SocketAddr) -> Result<Socket, Errno>` | `socket_tcp_for`, non-blocking, for `start_connect` |
| `socket_udp_for` | `fn(addr: @SocketAddr) -> Result<Socket, Errno>` | A UDP socket of `addr`'s family, IPv4 or IPv6 |
| `has_ipv6_loopback` | `fn() -> bool` | Whether this host can bind `[::1]`; false without IPv6 or with it disabled on `lo` (many containers) |
| `socket_from_raw` | `fn(fd: i32) -> Socket` | Adopt a TCP fd opened elsewhere (e.g. accepted by the io_uring runtime); the same fd, not a dup |
| `unix_listen` | `fn(path: StrView) -> Result<Fd, Errno>` | A listening AF_UNIX stream bound at `path`. A path longer than sun_path can hold is `Err(NameTooLong)` and no socket is opened; closing the Fd leaves the name in the filesystem |
| `unix_accept` | `fn(listener: @Fd) -> Result<Fd, Errno>` | The next connection queued on `listener`, or `Err(errno)` from accept(2) |
| `unix_connect` | `fn(path: StrView) -> Result<Fd, Errno>` | An AF_UNIX stream connected to the listener at `path`. A path longer than sun_path can hold is `Err(NameTooLong)` and no socket is opened |
| `unix_socketpair` | `fn() -> Result<UnixPair, Errno>` | Two connected AF_UNIX streams. A byte written to either end is read from the other; the caller owns both Fds and closes both. `Err` is socketpair(2)'s |
| `unix_send_fd` | `fn(sock: @Fd, payload: [u8], fd: @Fd) -> Result<i64, Errno>` | Send `payload` on `sock` with a duplicate of `fd`. An empty payload is `Err(Inval)` and nothing is sent. `fd` stays open. `Ok` is the payload byte count. `Err` is sendmsg(2)'s, other than a retried EINTR |
| `unix_recv_fd` | `fn(sock: @Fd, buf: [u8]) -> Result<UnixFdMsg, Errno>` | The next bytes on `sock` into `buf`, plus one SCM_RIGHTS descriptor in `UnixFdMsg.fd` when the message carried one. An empty `buf` is `Err(Inval)`. `Ok` with `n` 0 and `fd` None is a closed peer. A truncated control message is `Err(Inval)`. The caller closes a received fd |

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.valid()` | `fn() -> bool` | Holds an open fd (false once closed) |
| `s.close()` | `fn() -> Result<(), Errno>` | Close and set `fd = -1`; `Ok(())` if already closed, else `Err(errno)` from close(2) |
| `s.raw()` | `fn() -> i32` | The fd, for io_uring SQEs and other code that drives it directly; -1 once closed |
| `s.local_port()` | `fn() -> Result<i32, Errno>` | The bound port (host order), e.g. the kernel's pick for port 0; `Err(errno)` from getsockname(2) |
| `s.local_ip()` | `fn() -> Result<u32, Errno>` | The bound IPv4 address in network byte order (as `parse_ipv4` gives it), 0 for 0.0.0.0; `Err(errno)` from getsockname(2) |
| `s.shutdown(how)` | `fn(how: i32) -> Result<(), Errno>` | `SHUT_RD` / `SHUT_WR` / `SHUT_RDWR`; the fd stays open; `Err(errno)`, e.g. `NotConn` |

**Socket Options**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.set_opt_int(level, optname, value)` | `fn(level: i32, optname: i32, value: i32) -> Result<(), Errno>` | setsockopt with an int; `Err(errno)` |
| `s.get_opt_int(level, optname)` | `fn(level: i32, optname: i32) -> Result<i32, Errno>` | getsockopt of an int: what `set_opt_int` set; `Err(errno)` |
| `s.set_reuseaddr()` | `fn() -> Result<(), Errno>` | Enable SO_REUSEADDR |
| `s.set_reuseport()` | `fn() -> Result<(), Errno>` | Enable SO_REUSEPORT |
| `s.set_nodelay()` | `fn() -> Result<(), Errno>` | Disable Nagle |
| `s.set_io_timeout(timeout_ms)` | `fn(timeout_ms: i32) -> Result<(), Errno>` | SO_RCVTIMEO + SO_SNDTIMEO; 0 clears |
| `s.recv_timeout_ms()` / `s.send_timeout_ms()` | `fn() -> Result<i64, Errno>` | SO_RCVTIMEO / SO_SNDTIMEO in ms, 0 for none (rounded up to a kernel tick) |

**Server Operations**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.bind(addr, port)` | `fn(addr: StrView, port: i32) -> Result<(), Errno>` | Bind; `Err(Inval)` for a bad address, else `Err(errno)` |
| `s.bind_to(@at)` | `fn(at: @SocketAddr) -> Result<(), Errno>` | Bind to an IPv4 or IPv6 `SocketAddr`; `Err(Inval)` when not the socket's family, else `Err(errno)` |
| `s.listen(backlog)` | `fn(backlog: i32) -> Result<(), Errno>` | Start listening; `Err(errno)` |
| `s.accept()` | `fn() -> Result<Socket, Errno>` | Accept (blocking); `Err(errno)`, e.g. `Inval` if not listening |
| `s.accept_nonblock()` | `fn() -> Result<Socket, Errno>` | Accept without blocking (peer is non-blocking too); `Err(Again)` if none pending |

**Client Operations**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `s.connect(addr, port)` | `fn(addr: StrView, port: i32) -> Result<(), Errno>` | Connect; `Err(Inval)` for a bad address, else `Err(errno)` |
| `s.connect_timeout(addr, port, timeout_ms)` | `fn(addr: StrView, port: i32, timeout_ms: i32) -> Result<(), Errno>` | Connect within `timeout_ms`; `Err(Inval)` bad address, `Err(TimedOut)`, else `Err(errno)` |
| `s.connect_to_blocking(@to)` | `fn(to: @SocketAddr) -> Result<(), Errno>` | Connect to a `SocketAddr`, IPv4 or IPv6, as long as connect(2) waits; `Err(Inval)` when not the socket's family, else `Err(errno)` |
| `s.connect_to(@to, timeout_ms)` | `fn(to: @SocketAddr, timeout_ms: i32) -> Result<(), Errno>` | Connect to a `SocketAddr` within `timeout_ms`; `Err(Inval)` when not the socket's family, `Err(TimedOut)`, else `Err(errno)` |
| `s.start_connect(@to)` | `fn(to: @SocketAddr) -> Result<Connecting, Errno>` | Begin a connect on a non-blocking socket: `Ok(Connected)` or `Ok(InProgress)` (poll for `POLLOUT`, then `connect_result`) |
| `s.connect_result()` | `fn() -> Result<(), Errno>` | How an `InProgress` connect ended: `Ok(())`, or the errno SO_ERROR holds, e.g. `ConnRefused` |
| `s.set_blocking()` | `fn() -> Result<(), Errno>` | Clear O_NONBLOCK |
| `s.send_all(data)` | `fn(data: Span<u8>) -> Result<i64, Errno>` | Send every byte (retries short writes and EINTR) |
| `s.send_str(s)` | `fn(s: StrView) -> Result<i64, Errno>` | `s.send_all` for text |
| `s.recv_into(buf, max)` | `fn(buf: @&Vec<u8>, max: i64) -> Result<i64, Errno>` | Append up to `max` bytes; `Ok(0)` at EOF |
| `s.send(data)` | `fn(data: Span<u8>) -> Result<i64, Errno>` | Alias for `s.send_all(data)` |
| `s.recv(buf, max)` | `fn(buf: @&Vec<u8>, max: i64) -> Result<i64, Errno>` | Alias for `s.recv_into(buf, max)` |
| `s.send_to(data, to)` | `fn(data: Span<u8>, to: @SocketAddr) -> Result<i64, Errno>` | Send one UDP datagram to `to`, IPv4 or IPv6; `Err(Inval)` when not the socket's family |
| `s.recv_from(buf, max)` | `fn(buf: @&Vec<u8>, max: i64) -> Result<Datagram, Errno>` | Append one datagram and report its sender; with a receive timeout set, `Err(Again)` when it expires |

**Epoll Operations**:

| Method | Signature | Description |
|----------|-----------|-------------|
| `Epoll.new()` | `fn() -> Result<Epoll, Errno>` | A new epoll instance; Drop closes it |
| `ep.fd()` | `fn() -> @Fd` | The instance's descriptor, borrowed |
| `ep.add(fd, events)` | `fn(fd: @Fd, events: u32) -> Result<(), Errno>` | Watch fd (its number comes back in `EpollEvent.data`); `Err(Exist)` if already watched |
| `ep.del(fd)` | `fn(fd: @Fd) -> Result<(), Errno>` | Stop watching fd; `Err(NoEnt)` if not watched |
| `ep.modify(fd, events)` | `fn(fd: @Fd, events: u32) -> Result<(), Errno>` | Change events; `Err(NoEnt)` if not watched |
| `ep.wait(events, timeout_ms)` | `fn(events: Span<EpollEvent>, timeout_ms: i32) -> Result<i64, Errno>` | Fill the front of `events`: `Ok(ready fds)`, `Ok(0)` on timeout, `Err(errno)` e.g. `Intr`, `Inval` for an empty span |

---

### happy_eyeballs

**Module**: `ritzlib.happy_eyeballs`

Happy Eyeballs v2 (RFC 8305) for TCP: a name's addresses are interleaved so
the families alternate, starting with the first address's family (§4), and
connects are raced in that order, a new attempt every Connection Attempt
Delay (250 ms by default, held within 100 ms .. 2 s) or at once when the last
one fails. The first to connect wins; the others are closed.

```ritz
import ritzlib.happy_eyeballs { DialError, HappyEyeballs }
import ritzlib.net { Socket }
import ritzlib.net_addr { SocketAddr }
import ritzlib.result { Result }

# A socket to whichever of `addrs` answers first within five seconds.
fn dial(addrs: [SocketAddr]) -> Result<Socket, DialError>
    HappyEyeballs.new().with_timeout(5000).connect(addrs)
```

| Item | Signature | Description |
|------|-----------|-------------|
| `interleave` | `fn(addrs: [SocketAddr]) -> Vec<SocketAddr>` | The attempt order: families alternate from the first address's; each keeps its order |
| `clamp_attempt_delay` | `fn(delay_ms: i64) -> i64` | `delay_ms` within `MIN_ATTEMPT_DELAY_MS` (100) .. `MAX_ATTEMPT_DELAY_MS` (2000) |
| `HappyEyeballs.new()` | `fn() -> HappyEyeballs` | `DEFAULT_ATTEMPT_DELAY_MS` (250), no overall timeout |
| `he.with_attempt_delay(ms)` | `fn(delay_ms: i64) -> HappyEyeballs` | The Connection Attempt Delay, clamped |
| `he.with_timeout(ms)` | `fn(timeout_ms: i64) -> HappyEyeballs` | Bound the whole race |
| `he.connect(addrs)` | `fn(addrs: [SocketAddr]) -> Result<Socket, DialError>` | A blocking socket to the winner; `Err(NoAddresses)`, `Err(TimedOut)`, `Err(Failed(last errno))` or `Err(Poll(errno))` |
| `e.message()` | `fn() -> StrView` | A `DialError` in words |
| `e.errno()` | `fn() -> Errno` | A `DialError` as one errno: `Failed`/`Poll` carry theirs, `TimedOut` is `TimedOut`, `NoAddresses` is `Inval` |

---

### netif

**Module**: `ritzlib.netif`

The IPv4 addresses on this host's interfaces, as the kernel lists them for
`SIOCGIFCONF` (Linux). `interface_addrs` asks through a throwaway UDP socket,
retrying with a larger buffer while the kernel fills the one it was given,
and returns one `IfAddr` (an owned name and an `Ipv4Addr`) per address.
`parse_ifconf` is the pure half: it reads the kernel's 40-byte `ifreq`
records from bytes, skipping other families, nameless records and a short
tail.

```ritz
import ritzlib.gvec
import ritzlib.netif
import ritzlib.result { Result }
import ritzlib.string { String, string_new }
import ritzlib.strview { StrView }

# Every address on `name`, space-separated: "" when it has none.
fn addrs_of(name: StrView) -> Result<String, IfaceError>
    let found = interface_addrs()?
    var out = string_new()
    for i in 0..found.len()
        if found[i].name.as_view().eq(name)
            if out.len() > 0
                out.push(' ')
            found[i].addr.write_into(@&out)
    Ok(out)
```

| Item | Signature | Description |
|------|-----------|-------------|
| `interface_addrs()` | `fn() -> Result<Vec<IfAddr>, IfaceError>` | The host's IPv4 interfaces, in kernel order |
| `parse_ifconf(buf)` | `fn(buf: Span<u8>) -> Result<Vec<IfAddr>, IfaceError>` | The IPv4 records in an `ifconf` buffer |
| `IfAddr` | `struct { name: String, addr: Ipv4Addr }` | One address and its interface |
| `IfaceError` | `Socket(Errno)`, `Ioctl(Errno)`, `TooMany`, `OutOfMemory` | Why the list could not be read |
| `IFREQ_BYTES`, `IFNAME_MAX` | `i64` | 40 and 16: the record and name sizes |

### async_net

**Module**: `ritzlib.async_net`

TCP accept, send and receive through an io_uring the caller owns, one call
at a time: each submits one operation and returns with its result, so the
ring must have nothing else in flight. Sockets are [net](#net)'s `Socket`,
and the ring is [uring](#uring)'s `IoUring` (both `pub import`ed). Every call
borrows its socket.

| Function | Signature | Description |
|----------|-----------|-------------|
| `ring_accept` | `fn(ring: @&IoUring, server: @Socket) -> Result<Socket, Errno>` | Accept a connection on the listening `server`: the connected `Socket`, the caller's to close. `Err(Busy)` when the ring's submission queue is full, otherwise the errno of the submission or of the accept |
| `ring_send` | `fn(ring: @&IoUring, sock: @Socket, data: Span<u8>) -> Result<i64, Errno>` | Send `data`: the bytes sent, possibly fewer than `data.len` |
| `ring_recv` | `fn(ring: @&IoUring, sock: @Socket, buf: Span<u8>) -> Result<i64, Errno>` | Receive into `buf`: the bytes received, `Ok(0)` once the peer has closed |

---

### url

**Module**: `ritzlib.url`

URI references per RFC 3986, split into owned parts. `Url.parse` accepts an
absolute URI or a relative reference; `join` resolves a reference against a
base (§5.2, including `remove_dot_segments`); `normalise` lowercases the
scheme and host, drops default ports and uppercases percent-encoding
(§6.2.2). Every part is an owned `String`, so normalise rewrites each one
independently. `Host` has a `Name` variant for a reg-name and typed `Ipv4`
and `Ipv6` variants; an IP host is parsed by `net_addr` while the reference
is parsed, so its text is net_addr's canonical form. RFC 3986 IPvFuture and
RFC 6874 zone ids are refused, since neither names a plain address.

```ritz
import ritzlib.string
import ritzlib.url

# Resolve a redirect's relative Location against the URL that served it.
fn redirect(page: Url, location: StrView) -> Result<Url, UrlError>
    page.join(location)

fn main() -> i32
    match Url.parse("http://example.com/a/b")
        Ok(page) =>
            let base: Url = page.normalise()
            match redirect(base, "../c")
                Ok(next) =>
                    let text: String = next.to_string()
                    if text.as_view().eq("http://example.com/c")
                        return 0
                Err(_) => pass
        Err(_) => pass
    1
```

| Operation | Signature | Description |
|-----------|-----------|-------------|
| `Url.parse` | `fn(s: StrView) -> Result<Url, UrlError>` | Parse an absolute URI or a relative reference. Each error names and carries the malformed component |
| `u.join(ref)` | `fn(ref: StrView) -> Result<Url, UrlError>` | Resolve `ref` against `u` (RFC 3986 §5.2) |
| `u.normalise()` | `fn() -> Url` | §6.2.2 normal form: lower scheme/host, default port dropped, percent-encoding uppercased |
| `u.to_string()` | `fn() -> String` | The URL as text; an IPv6 host is bracketed. A path that would read as a host or a scheme gets a `/.` or `./` in front |
| `u.clone()` | `fn() -> Url` | An independent copy |
| `u.scheme()` / `u.userinfo()` / `u.query()` / `u.fragment()` | `fn() -> Option<StrView>` | The component, borrowed from `u`; `None` when absent |
| `u.host_name()` | `fn() -> Option<StrView>` | The reg-name host; `None` for an IP host or no authority |
| `u.host_addr()` | `fn() -> Option<IpAddr>` | The parsed IP host; `None` for a reg-name or no authority |
| `u.port()` | `fn() -> Option<u16>` | The port; `None` when absent or empty |
| `u.path()` | `fn() -> StrView` | The path (empty when absent) |
| `u.is_absolute()` / `u.has_authority()` | `fn() -> bool` | Whether the reference has a scheme / an authority |
| `u.host_is_ip()` | `fn() -> bool` | The host is an IP literal, not a name to resolve |
| `default_port(scheme)` | `fn(scheme: StrView) -> Option<u16>` | The scheme's default port: http 80, https 443, ws/wss, ftp 21 |
| `percent_encode(s, part)` | `fn(s: StrView, part: UrlComponent) -> String` | Encode for that component; `UrlComponent` is `RegName`, `UserInfo`, `Path`, `Query` or `Fragment` |
| `percent_decode(s)` | `fn(s: StrView) -> Result<String, UrlError>` | Decode every `%XX`; `Err(BadPercentEncoding)` for a malformed one |

`UrlError.describe()` renders the message `impl Display for UrlError` prints;
`impl Display for Url` prints `to_string()`.

---

## Async Runtime

### async.runtime

**Module**: `ritzlib.async.runtime`

Runs async fns as tasks on one thread. A task is a future its caller holds and
has handed to `spawn`. A task that cannot go on *parks*: it names what it
waits for (an fd a read or a write would not block on, a deadline, a wake from
another task) and its poll answers Pending. `run_spawned` and `block_on` poll
every task that is due and, when none is, wait in one `poll(2)` for the first
thing any task is parked on. Tasks whose deadlines have passed by then are
polled first, the earliest deadline first. The same module serves Linux and
Harland.

Waiting is for readiness: the kernel is never handed a buffer to fill later.
A task waits for one thing at a time; two waits at once are two tasks.
For a server that owns its sockets on an io_uring, use [async.tasks](#asynctasks).

```ritz
import ritzlib.async.runtime
import ritzlib.time

# Count down from `from`, one step every `gap`.
async fn count_down(from: i32, gap: Duration) -> i32
    var left: i32 = from
    while left > 0
        await pause(gap)
        left -= 1
    from

fn main() -> i32
    var rt: Runtime = Runtime.new()
    var quick = count_down(2, duration_ms(1))
    var slow = count_down(3, duration_ms(2))
    rt.spawn(@&quick)
    rt.spawn(@&slow)
    match rt.run_spawned()
        Ok(_) => pass
        Err(_) => return 1
    let a: i32 = await quick
    let b: i32 = await slow
    a + b - 5
```

**Poll sources** (LANGUAGE_SPEC §16.3): await these in an async fn. Each checks
what it waits for on every poll, so a task woken for any other reason checks
again and parks again.

| Function | Signature | Description |
|----------|-----------|-------------|
| `readable(fd)` | `fn(fd: @Fd) -> Option<()>` | Pending until a read of `fd` would not block: there is data, the stream has ended, or the read will fail. `fd` need not be non-blocking |
| `writable(fd)` | `fn(fd: @Fd) -> Option<()>` | Pending until a write to `fd` would not block |
| `readable_by(fd, deadline)` | `fn(fd: @Fd, deadline: Instant) -> Option<bool>` | `readable` with a time limit: `true` once readable, `false` once `deadline` has passed first |
| `writable_by(fd, deadline)` | `fn(fd: @Fd, deadline: Instant) -> Option<bool>` | `writable` with a time limit |
| `reached(deadline)` | `fn(deadline: Instant) -> Option<()>` | Pending until the clock reaches `deadline` |
| `any_ready(fds, deadline)` | `fn(fds: Span<PollFd>, deadline: Option<Instant>) -> Option<Result<i32, Errno>>` | `poll(2)` as a poll source: Pending until one of `fds` is ready for its `events` or `deadline` passes. `Ok(how many have a non-zero revents)`, `Ok(0)` at the deadline; `Err(Inval)` for more than `READY_SET_MAX` (8) fds. `fds` must outlive the wait: keep it in a struct the async fn borrows |
| `yielded()` | `fn() -> Option<()>` | Pending until the runtime's other tasks have had a turn: each one that is due, or whose fd or deadline was ready when this was awaited, has been polled once. For a task about to change what another task's next step depends on. Ready at once with no runtime running a task |

| Function | Signature | Description |
|----------|-----------|-------------|
| `pause(d)` | `async fn(d: Duration)` | Let `d` pass; other tasks run meanwhile |
| `read_when_ready(fd, buf, deadline)` | `async fn(fd: @Fd, buf: [u8], deadline: Option<Instant>) -> Result<i64, Errno>` | Up to `buf.len` bytes of `fd` once it has some, the other tasks running until then: `Ok(how many)`, `Ok(0)` at the end of the stream and for an empty `buf`. `Err(TimedOut)` when `deadline` passes with nothing to read, else the read's own errno. `fd` need not be non-blocking |
| `write_when_ready(fd, data, deadline)` | `async fn(fd: @Fd, data: [u8], deadline: Option<Instant>) -> Result<(), Errno>` | Write all of `data` to the non-blocking `fd`, waiting for room with the other tasks running. `Err(TimedOut)` when `deadline` passes first, with any part of `data` written; else the write's own errno: `Err(Pipe)` once the reader is gone, if SIGPIPE is blocked or ignored |
| `deadline_in(d)` | `fn(d: Duration) -> Instant` | The instant `d` from now, for `reached` and the `_by` sources |
| `spawn_task(f)` | `fn(f: @&Future) -> TaskId` | From inside a task: make the held future `f` a task of the runtime running this one. The caller keeps `f` alive until `finished`. With no runtime running, the program ends (status 101) |

| Method | Signature | Description |
|--------|-----------|-------------|
| `Runtime.new()` | `fn() -> Runtime` | A runtime with no tasks. It holds up to `SPAWN_MAX_TASKS` (64) and allocates nothing. Keep it where it is from its first `spawn` on: a `TaskId` points at it |
| `rt.spawn(f)` | `fn(f: @&Future) -> TaskId` | Make the held future `f` a task, due its first poll in the next run. The caller keeps it alive until that run returns and reads its result with `await`. A 65th unfinished task ends the program (status 101) |
| `rt.run_spawned()` | `fn() -> Result<(), TaskRunError>` | Run every task to its end. `Err(Stuck)` when every task that remains waits for a wake no task is left to give; `Err(Wait(errno))` when `poll(2)` fails. Unfinished tasks stay spawned |
| `rt.block_on(f)` | `fn(f: @&Future)` | Run `f` to its end, and the spawned tasks with it meanwhile; read the result with `await` (LARB R79). A wait that cannot end ends the program (status 101) |
| `rt.task_count()` | `fn() -> i32` | How many spawned tasks have not finished |
| `task.finished()` | `fn() -> Option<()>` | A poll source: Pending until the task `spawn` or `spawn_task` named has finished. One task waits for a given task at a time. For an unfinished task with no runtime running, the program ends (status 101) |

A poll that answers Pending without parking could never be polled again, so
`run_spawned` and `block_on` end the program (status 101, a message on stderr)
rather than hang (LARB R78).

**`await` in an ordinary fn** drives its future in place (LANGUAGE_SPEC
§16.2), so a wait it reaches cannot hand Pending up to anyone:

- With no runtime behind it, the wait blocks where it stands in `poll(2)`: the
  same async fn serves a caller that has no tasks, and does not spin. A wait
  for another task's wake cannot be served that way and ends the program
  (status 101).
- Under a task, the runtime's other tasks run until the wait is over, the
  waiting task's poll still on the stack beneath them. This is how a `Drop`, a
  function reached through a `fn` pointer, or a call that would make an async
  fn await itself waits without stopping the rest of the program. A task
  polled from inside such a wait that makes one of its own holds the outer one
  up until it returns, so neither may wait for the other; a wait no task is
  left to end ends the program (status 101).

**`TaskWaiter`** is where one task waits until another wakes it: the piece a new
poll source is built from ([async.queue](#asyncqueue) is one). The source
checks its own condition first and parks only to answer `None`; whoever makes
the condition true calls `wake`.

```ritz
import ritzlib.async.runtime

# Closed until a task opens it.
struct Gate
    open: bool
    waiter: TaskWaiter

# A poll source: Pending until the gate is open.
fn gate_open(g: @&Gate) -> Option<bool>
    if g.open
        return Some(true)
    g.waiter.park()
    None

async fn pass_gate(g: @&Gate) -> i32
    let through: bool = await gate_open(g)
    if through then 0 else 1

async fn open_gate(g: @&Gate) -> i32
    g.open = true
    g.waiter.wake()
    0

fn main() -> i32
    var gate: Gate = Gate { open: false, waiter: TaskWaiter.new() }
    var rt: Runtime = Runtime.new()
    var passer = pass_gate(@&gate)
    var opener = open_gate(@&gate)
    rt.spawn(@&passer)
    rt.spawn(@&opener)
    match rt.run_spawned()
        Ok(_) => pass
        Err(_) => return 1
    await passer
```

| Method | Signature | Description |
|--------|-----------|-------------|
| `TaskWaiter.new()` | `fn() -> TaskWaiter` | A waiter with no task parked |
| `w.park()` | `fn()` | Park the running task here until `wake`; the caller's poll source answers `None` next |
| `w.listen()` | `fn()` | Have `wake` make the running task due, without parking it: for a source that goes on to wait for an fd or a deadline as well |
| `w.wake()` | `fn()` | Make the task parked here due again, in the runtime it was spawned on: between two runs, the next run polls it. Nothing happens when none is, or when it has finished |

**Events `poll(2)` cannot report.** Some events are not an fd's: Harland's
network exchange is one. A program that has such a source says once how to
sleep for it, and the source parks with `park_outside` after checking its own
condition.

| Function | Signature | Description |
|----------|-----------|-------------|
| `set_outside_wait(wait)` | `fn(wait: fn(Span<PollFd>, i32))` | `wait(fds, timeout_ms)` returns when such an event may have happened, when one of `fds` is ready, or after the timeout (negative: no limit); returning early is allowed. The runtime calls it in place of `poll(2)` while any task is parked outside |
| `park_outside(deadline)` | `fn(deadline: Option<Instant>)` | Park the running task until the outside wait returns or `deadline` passes; with no task running, make that wait here. With no outside wait registered, the program ends (status 101) |

| Type | Variants | Description |
|------|----------|-------------|
| `TaskRunError` | `Stuck`, `Wait(Errno)` | Why `run_spawned` returned with tasks unfinished |
| `TaskId` | | A spawned task, for `finished` |

---

### async.queue

**Module**: `ritzlib.async.queue`

A queue between tasks: any task pushes, one task waits for the next item.
`push` never waits. `close` says no more will come: the taker is handed what
is queued, then `None`. The queue owns its items and drops the ones never
taken.

```ritz
import ritzlib.async.queue
import ritzlib.async.runtime

# The sum of everything pushed before the queue was closed.
async fn total(q: @&TaskQueue<i64>) -> i64
    var sum: i64 = 0
    var open: bool = true
    while open
        match await q.received()
            Some(n) =>
                sum += n
            None =>
                open = false
    sum

async fn feed(q: @&TaskQueue<i64>) -> i32
    var taken: i32 = 0
    for n in 1..4
        if q.push(n).is_ok()
            taken += 1
    q.close()
    taken

fn main() -> i32
    var q: TaskQueue<i64> = TaskQueue.new()
    var rt: Runtime = Runtime.new()
    var taker = total(@&q)
    var feeder = feed(@&q)
    rt.spawn(@&taker)
    rt.spawn(@&feeder)
    match rt.run_spawned()
        Ok(_) => pass
        Err(_) => return 1
    let sum: i64 = await taker
    if sum == 6 then 0 else 1
```

| Method | Signature | Description |
|--------|-----------|-------------|
| `TaskQueue.new()` | `fn() -> TaskQueue<T>` | An open, empty queue |
| `q.push(item)` | `fn(item: T) -> Result<(), TaskPushError>` | Add `item` at the back and wake the task waiting in `received`. `Err(Closed)` after `close`, `Err(NoMemory)` when the queue cannot grow; the item is dropped either way |
| `q.received()` | `fn() -> Option<Option<T>>` | A poll source: Pending while the queue is open and empty; ready with `Some(the front item)`, or with `None` once it is closed and empty. One task waits at a time |
| `q.take()` | `fn() -> Option<T>` | The front item, or `None` when nothing is queued now. Never waits |
| `q.close()` | `fn()` | No more items will come; what is queued is still handed over |
| `q.is_closed()` / `q.is_empty()` | `fn() -> bool` | Whether `close` was called / nothing is queued |
| `q.len()` | `fn() -> i64` | How many items wait to be taken |

| Type | Description |
|------|-------------|
| `TaskQueue<T>` | Items in arrival order, and the task waiting for the next one |
| `TaskPushError` | Why a push queued nothing: `Closed`, `NoMemory` |

---

### async.boxed

**Module**: `ritzlib.async.boxed`

An async fn's future in a heap block, as a type a program can name
(LANGUAGE_SPEC §16.6). A future is as large as everything its async fn keeps
across an `await` and can only be a local; a `BoxFuture<T>` is two pointers.
Use one to keep a future in a struct or a `Vec`, to return one, to let an async
fn await itself, or to keep a large, rare call out of its caller's future.

```ritz
import ritzlib.async.boxed { BoxFuture, box_future }
import ritzlib.async.runtime { Runtime, pause }
import ritzlib.gvec { Vec, vec_new }
import ritzlib.time { duration_ms }

async fn square(n: i32) -> i32
    await pause(duration_ms(1))
    n * n

fn main() -> i32
    var rt: Runtime = Runtime.new()
    var jobs: Vec<BoxFuture<i32>> = vec_new()
    for n in 1..4
        jobs.push(box_future(square(n as i32)))
    for i in 0..jobs.len()
        rt.spawn(jobs[i].future())
    match rt.run_spawned()
        Ok(_) => pass
        Err(_) => return 1
    var total: i32 = 0
    while jobs.len() > 0
        let job: BoxFuture<i32> = jobs.pop()
        total += await job.finish()
    total - 14
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `box_future(f(args))` | `-> BoxFuture<T>` | The future of that call of an async fn or async method `-> T`, built in a heap block. Nothing of it runs yet. Out of memory answers a box that is not `valid()`, the arguments dropped |

| Method | Signature | Description |
|--------|-----------|-------------|
| `b.finish()` | `async fn(self: BoxFuture<T>) -> T` | Run the future to its end, give its result and free the block. Takes the box |
| `b.future()` | `fn(self: @&BoxFuture<T>) -> @&Future` | The future, for `rt.spawn` or `rt.block_on`. Keep the box until the task has ended; moving it meanwhile is fine |
| `b.valid()` | `fn(self: @BoxFuture<T>) -> bool` | `false` when the heap had no room; don't finish or poll such a box |

---

### async.tasks

**Module**: `ritzlib.async.tasks`

Multi-task async executor with io_uring for concurrent servers.

**Constants**:
- `MAX_TASKS`: 256
- `TASK_BUFFER_SIZE`: 8192

**Task States**: `TASK_IDLE`, `TASK_WAITING`, `TASK_READY`

A task's handler is a `fn(@&Task) -> TaskStep`, run on the task's first poll and
on each completion of the I/O it submitted. It returns `TaskStep.Pending` once
it has submitted the I/O (or yield) that wakes it, or `TaskStep.Done` to finish
the task: the pool closes its fd and frees its slot (AGAST #4929).

A `Task` owns its connection as a `ritzlib.fd` `Fd` (`task.fd`; `task.fd.raw()`
for a kernel-ABI hand-off). A `TaskServer` borrows its listener's descriptor
(`listen_fd`) and never closes it: the caller closes the listener after
`free()` (AGAST #5021).

```ritz
import ritzlib.uring
import ritzlib.iovec
import ritzlib.fd
import ritzlib.time { Instant }

pub enum TaskStep
    Pending
    Done

struct Task
    id: i64
    state: i32
    fd: Fd
    io_result: i32
    handler: fn(@&Task) -> TaskStep
    handler_state: i32
    read_buf: [8192]u8
    write_buf: [8192]u8
    read_len: i32
    write_len: i32
    write_pos: i32
    user_data: *u8
    request_count: i32
    iov_builder: IoVecBuilder
    waiting_since: Instant
    idle_allowed: bool
    zc_inflight: bool

struct TaskPool
    tasks: [256]Task
    next_id: i64
    active_count: i32
    ring: *IoUring

struct TaskServer
    listen_fd: Fd
    pool: TaskPool
    ring: IoUring
    accept_user_data: i64
    running: i32
    shutdown_hook: fn() -> bool
    idle_timeout: i32
    idle_checked: Instant
    max_connections: i32
```

**Task Pool Operations**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `pool.init(ring)` | `fn(ring: @&IoUring)` | Initialize pool |
| `pool.spawn(fd, handler)` | `fn(fd:= Fd, handler: fn(@&Task) -> TaskStep) -> bool` | Spawn a task that owns `fd`; false (and `fd` closed) if the pool is full |
| `pool.complete(task)` | `fn(task: @&Task)` | Complete task |
| `pool.run()` | `fn() -> Result<(), Errno>` | Run all tasks until every one is Done |
| `pool.poll_ready()` | `fn()` | Run the handler of every READY task once, completing each one that is Done |
| `pool.alloc()` | `fn() -> Option<@&Task>` | A free task slot, or `None` if the pool is full |
| `pool.find(task_id)` | `fn(task_id: i64) -> Option<@&Task>` | A live task by its ID (`user_data`), or `None` |
| `pool.submit_recv(task)` | `fn(task: @&Task) -> bool` | Queue a recv into `task.read_buf`; false if no SQE was free |
| `pool.submit_send(task, len)` | `fn(task: @&Task, len: i32) -> bool` | Queue a send of `len` bytes of `task.write_buf` |
| `pool.submit_timeout(task, ts)` | `fn(task: @&Task, ts: @&KernelTimespec) -> bool` | Queue a relative timeout that wakes `task` (`io_result` is the kernel's code, e.g. -ETIME) |
| `pool.submit_nop(task)` | `fn(task: @&Task) -> bool` | Queue a NOP that wakes `task` on the next batch (a cooperative yield) |
| `pool.submit_send_buf(task, buf_sv)` | `fn(task: @&Task, buf_sv: Span<u8>) -> bool` | Send from an external buffer, valid until the CQE; short sends are the caller's to resume |
| `pool.submit_recv_buf(task, buf_sv)` | `fn(task: @&Task, buf_sv: Span<u8>) -> bool` | Recv into an external buffer, valid until the CQE |
| `pool.submit_sendv(task, iov)` | `fn(task: @&Task, iov: Span<Iovec>) -> bool` | Queue a vectored send |
| `pool.submit_send_zc(task, len)` | `fn(task: @&Task, len: i32) -> bool` | Zero-copy send from `task.write_buf`; the task is polled again once the kernel is done with the buffer (its NOTIF CQE), the send's result in `io_result` |
| `pool.submit_send_zc_buf(task, buf_sv)` | `fn(task: @&Task, buf_sv: Span<u8>) -> bool` | Zero-copy send from an external buffer, which must stay valid until the task is next polled (after the NOTIF CQE) |
| `pool.submit_splice(task, @src, off_in, len, splice_flags)` | `fn(task: @&Task, src: @Fd, off_in: i64, len: u32, splice_flags: i32) -> bool` | Splice `len` bytes from `src` (offset `off_in`, -1 for the file position) to the task's connection |

**Task I/O Operations**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `t.recv()` | `fn() -> bool` | Submit recv |
| `t.send(len)` | `fn(len: i32) -> bool` | Submit send |
| `t.sendv(iov)` | `fn(iov: Span<Iovec>) -> bool` | Submit writev |
| `t.sendv_builder()` | `fn() -> bool` | Send from IoVecBuilder |
| `t.send_zc(len)` | `fn(len: i32) -> bool` | Zero-copy send |
| `t.on_cqe(res, flags)` | `fn(res: i32, flags: i32)` | Take one of the task's CQEs: READY with `res` in `io_result`, except a zero-copy send's first CQE, which waits for its NOTIF |
| `t.splice(@src, off_in, len, splice_flags)` | `fn(src: @Fd, off_in: i64, len: u32, splice_flags: i32) -> bool` | Splice from `src` to the task's connection |
| `t.reset_for_recv()` | `fn() -> bool` | Reset for keep-alive |
| `t.allow_idle()` | `fn()` | Exempt the wait about to begin, or just begun, from the server's idle timeout: a subscriber, or a client between requests. It covers that one wait |
| `t.timeout(ts)` | `fn(ts: @&KernelTimespec) -> bool` | `pool.submit_timeout` for this task |
| `t.yield()` | `fn() -> bool` | `pool.submit_nop` for this task |
| `t.send_buf(buf)` | `fn(buf: Span<u8>) -> bool` | `pool.submit_send_buf` for this task |
| `t.recv_buf(buf)` | `fn(buf: Span<u8>) -> bool` | `pool.submit_recv_buf` for this task |
| `t.send_zc_buf(buf)` | `fn(buf: Span<u8>) -> bool` | `pool.submit_send_zc_buf` for this task |

**Server Operations**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `TaskServer.new(listener)` | `fn(listener: @Socket) -> Result<@&TaskServer, Errno>` | A server on the heap (~5MB) serving `listener`; free it with `srv.free()`. The caller keeps and closes `listener` |
| `srv.init(listener)` | `fn(listener: @Socket) -> Result<(), Errno>` | Initialize a server in place (one embedded in a larger struct) |
| `srv.destroy()` | `fn()` | Destroy server |
| `srv.run(handler)` | `fn(handler: fn(@&Task) -> TaskStep) -> Result<(), Errno>` | Run server until stopped; `Err` from submitting or waiting |
| `srv.run_multishot(handler)` | `fn(handler: fn(@&Task) -> TaskStep) -> Result<(), Errno>` | Run with multishot accept |
| `srv.stop()` | `fn()` | Stop server |
| `srv.set_shutdown_hook(hook)` | `fn(hook: fn() -> bool)` | Set a hook run once per loop iteration; `true` stops the server |
| `srv.set_idle_timeout(timeout_secs)` | `fn(timeout_secs: i32)` | Drop a connection whose handler has waited `timeout_secs` for one completion, unless it said `allow_idle`; 0 (the default) never does. The connection is shut down, so its recv completes with 0, or its send with an error, and the handler ends the task as it does for a client that left. Needs kernel 5.11; before that `run` is `Err(Inval)` |
| `srv.set_max_connections(max_conns)` | `fn(max_conns: i32)` | Set max connections |
| `srv.free()` | `fn()` | Free a heap-allocated TaskServer |
| `srv.submit_accept()` | `fn() -> bool` | Queue an accept |
| `srv.submit_accept_multishot()` | `fn() -> bool` | Queue one multishot accept (5.19+) that yields a CQE per connection |
| `srv.poll_tasks()` | `fn()` | Run the handler of every READY task |
| `srv.handle_accept(client, handler)` | `fn(client:= Socket, handler: fn(@&Task) -> TaskStep)` | Start a task for a new connection (closed if the server can't take it) |
| `srv.wake_task(task_id, result, flags)` | `fn(task_id: i64, result: i32, flags: i32)` | Hand a task its CQE (`t.on_cqe`) |
| `srv.check_idle()` | `fn() -> i32` | Shut down the connections that have waited out the idle timeout, leaving each slot to its handler; returns how many. `run` calls it once a second |

---

### async.blocking_fs

**Module**: `ritzlib.async.blocking_fs`

File calls with an `async fn` signature. Every one blocks the thread in a plain
syscall, so nothing overlaps. For I/O that suspends, use
[async.runtime](#asyncruntime) or [async.tasks](#asynctasks).

| Function | Signature | Description |
|----------|-----------|-------------|
| `async_open` | `async fn(path: StrView, flags: i32) -> Result<Fd, Errno>` | Open file: `Ok(its Fd)`, owned by the caller |
| `async_open3` | `async fn(path: StrView, flags: i32, mode: i32) -> Result<Fd, Errno>` | Open with mode |
| `async_read` | `async fn(f: @Fd, buf: Span<u8>) -> Result<i64, Errno>` | Read into `buf` from the borrowed `f`: `Ok(bytes)`, 0 at EOF |
| `async_write` | `async fn(f: @Fd, buf: Span<u8>) -> Result<i64, Errno>` | Write `buf` to the borrowed `f`: `Ok(bytes)` |
| `async_close` | `async fn(f:= Fd) -> Result<(), Errno>` | Close; takes the `Fd`, so it can't be used again |
| `async_read_file` | `async fn(path: StrView, buf: Span<u8>) -> Result<i64, Errno>` | Read the file into `buf`: `Ok(bytes)` |
| `async_write_file` | `async fn(path: StrView, buf: Span<u8>) -> Result<i64, Errno>` | Create/truncate (0644) and write all of `buf` |

---

### uring

**Module**: `ritzlib.uring`

Low-level io_uring bindings (Linux 5.1+).

**Opcodes**: `IORING_OP_NOP`, `IORING_OP_READV`, `IORING_OP_WRITEV`, `IORING_OP_READ`, `IORING_OP_WRITE`, `IORING_OP_ACCEPT`, `IORING_OP_CONNECT`, `IORING_OP_CLOSE`, `IORING_OP_SEND`, `IORING_OP_RECV`, `IORING_OP_SEND_ZC`, `IORING_OP_SPLICE`, `IORING_OP_TIMEOUT`

**Structures**:

```ritz
struct IoUringSqe
    opcode: u8
    flags: u8
    ioprio: u16
    fd: i32
    off: i64
    addr: i64
    len: i32
    rw_flags: i32
    user_data: i64
    # ... (64 bytes total)

struct IoUringCqe
    user_data: i64
    res: i32
    flags: i32

struct IoUring
    ring_fd: i32
    sq_head: *i32
    sq_tail: *i32
    sq_mask: i32
    sq_entries: i32
    sq_array: *i32
    sqes: *IoUringSqe
    cq_head: *i32
    cq_tail: *i32
    cq_mask: i32
    cq_entries: i32
    cqes: *IoUringCqe
    # ... plus the six mmap bookkeeping fields (sq_ring_ptr/size,
    #     cq_ring_ptr/size, sqes_ptr/size)
```

**Ring Operations**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `IoUring.new(entries)` | `fn(entries: i32) -> Result<IoUring, Errno>` | A ring of `entries` SQEs; `Err` from io_uring_setup(2) or a mapping |
| `ring.destroy()` | `fn()` | Destroy ring |
| `ring.get_sqe()` | `fn() -> Option<@&IoUringSqe>` | Get SQE (None when the ring is full) |
| `ring.sqe_submit()` | `fn()` | Advance SQ tail |
| `ring.submit()` | `fn() -> Result<i32, Errno>` | Submit pending SQEs: `Ok(count)`, `Ok(0)` with none pending (no syscall) |
| `ring.submit_and_wait(min_complete)` | `fn(min_complete: i32) -> Result<i32, Errno>` | Submit and wait for `min_complete` CQEs |
| `ring.submit_and_wait_for(min_complete, limit)` | `fn(min_complete: i32, limit: Duration) -> Result<i32, Errno>` | `submit_and_wait` for `limit` at most; `Ok` too when that passes first, with fewer CQEs to peek at. `Err(Inval)` before kernel 5.11 |
| `ring.peek_cqe()` | `fn() -> Option<@IoUringCqe>` | Peek CQE (None when none is ready) |
| `ring.wait_cqe()` | `fn() -> Option<@IoUringCqe>` | Wait for CQE |
| `ring.cqe_seen(cqe)` | `fn(cqe: @IoUringCqe)` | Mark CQE consumed |
| `ring.supports(op)` | `fn(op: u8) -> bool` | Whether the kernel implements opcode `op` (`IORING_REGISTER_PROBE`; false if the probe fails) |
| `ring.cleanup()` | `fn()` | Alias for `ring.destroy()` |

**One operation at a time**: each of these runs one operation on the ring and
returns with its result, the thread asleep in io_uring_enter(2) until then.
The ring must have nothing else queued or in flight; when the call returns,
the kernel no longer holds the caller's buffer. `Err(Busy)` when the
submission queue is full, otherwise the errno of the submission or of the
operation.

| Method | Signature | Description |
|--------|-----------|-------------|
| `ring.read(fd, buf, offset)` | `fn(fd: @Fd, buf: Span<u8>, offset: i64) -> Result<i64, Errno>` | Read into `buf`: the bytes read, `Ok(0)` at the end. `offset` is where in a file; 0 for a pipe or a socket |
| `ring.write(fd, data, offset)` | `fn(fd: @Fd, data: Span<u8>, offset: i64) -> Result<i64, Errno>` | Write `data`: the bytes written, possibly fewer than `data.len` |
| `ring.accept(listener)` | `fn(listener: @Fd) -> Result<Fd, Errno>` | Accept a connection on a listening socket: an `Fd` the caller owns and closes |
| `ring.close(fd)` | `fn(fd: Fd) -> Result<(), Errno>` | Close `fd`, taking it; `Ok(())` at once for one already closed. The descriptor is released on every path |

**SQE Preparation**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `sqe.prep_read(fd, buf, offset, user_data)` | `fn(fd: @Fd, buf: Span<u8>, offset: i64, user_data: i64)` | Prepare read |
| `sqe.prep_write(fd, buf, offset, user_data)` | `fn(fd: @Fd, buf: Span<u8>, offset: i64, user_data: i64)` | Prepare write |
| `sqe.prep_accept(fd, flags, user_data)` | `fn(fd: @Fd, flags: i32, user_data: i64)` | Prepare accept (no peer address) |
| `sqe.prep_accept_from(fd, peer, flags, user_data)` | `fn(fd: @Fd, peer: @&SockAddrStorage, flags: i32, user_data: i64)` | Accept, the kernel writing the peer's address and length into `peer` |
| `sqe.prep_accept_multishot(fd, flags, user_data)` | `fn(fd: @Fd, flags: i32, user_data: i64)` | Multishot accept (5.19+) |
| `sqe.prep_close(fd, user_data)` | `fn(fd: @Fd, user_data: i64)` | Prepare close |
| `sqe.prep_recv(fd, buf, flags, user_data)` | `fn(fd: @Fd, buf: Span<u8>, flags: i32, user_data: i64)` | Prepare recv |
| `sqe.prep_send(fd, buf, flags, user_data)` | `fn(fd: @Fd, buf: Span<u8>, flags: i32, user_data: i64)` | Prepare send |
| `sqe.prep_send_zc(fd, buf, flags, user_data)` | `fn(fd: @Fd, buf: Span<u8>, flags: i32, user_data: i64)` | Zero-copy send (6.0+): posts its result (`IORING_CQE_F_MORE`), then an `IORING_CQE_F_NOTIF` CQE once `buf` may be reused |
| `sqe.prep_readv(fd, iov, offset, user_data)` | `fn(fd: @Fd, iov: Span<Iovec>, offset: i64, user_data: i64)` | Vectored read |
| `sqe.prep_writev(fd, iov, offset, user_data)` | `fn(fd: @Fd, iov: Span<Iovec>, offset: i64, user_data: i64)` | Vectored write |
| `sqe.prep_splice(fd_out, off_out, fd_in, off_in, len, splice_flags, user_data)` | `fn(fd_out: @Fd, off_out: i64, fd_in: @Fd, off_in: i64, len: u32, splice_flags: i32, user_data: i64)` | Splice |
| `sqe.prep_timeout(ts, count, flags, user_data)` | `fn(ts: @KernelTimespec, count: u32, flags: u32, user_data: i64)` | Timeout |
| `sqe.prep_connect(fd, addr, user_data)` | `fn(fd: @Fd, addr: @SockAddrStorage, user_data: i64)` | Prepare connect to `addr` (`addr.len` bytes) |
| `sqe.prep_nop(user_data)` | `fn(user_data: i64)` | An immediate CQE with no work (a cooperative yield) |
| `sqe.prep_send_zc_report(fd, buf, flags, user_data)` | `fn(fd: @Fd, buf: Span<u8>, flags: i32, user_data: i64)` | `prep_send_zc` that asks the kernel to report whether zero-copy was used |

| Method | Signature | Description |
|--------|-----------|-------------|
| `cqe.get_data64()` | `fn() -> i64` | The CQE's `user_data` |

**Descriptors**: each `fd` is an `@Fd`; the SQE stores its number and the
caller keeps the `Fd`. After `prep_close` the ring closes the descriptor but
the `Fd` still holds its number: don't use or close it again.

**Lifetimes**: every `prep_*` that takes a buffer, iovec span, address or
timespec hands the kernel its address; the kernel reads or writes it after the
call returns. Keep it valid (not freed, not reused, not a stack temporary that
goes out of scope) until that SQE's CQE arrives. The span form makes the
length travel with the pointer; it can't check this lifetime (S-PTR-6).
`SockAddrStorage` (`ritzlib.net`) is 128 bytes plus its `len`;
`sockaddr_storage_new()` gives one ready for `prep_accept_from`.

---

## Process Management

### process

**Module**: `ritzlib.process`

Subprocess spawning with connected pipes. Every fn on a live `Process` takes
`@&Process` (they close fds and record the wait); `p.valid()` only reads
it (AGAST #3750). Every fallible fn returns `Result<T, Errno>` (`ritzlib.errno`,
which `ritzlib.process` re-exports), never `-1` or a negative errno (#4298).

```ritz
struct Process
    pid: i32
    stdin_fd: i32
    stdout_fd: i32
    stderr_fd: i32
    waited: i32

struct ProcessResult
    exit_code: i32
    signaled: i32
    signal: i32
```

**Spawning**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `spawn` | `fn(cmd: StrView, args: Span<StrView>) -> Result<Process, Errno>` | Spawn `cmd` (found by `find_command`) with `args` as argv[1..]; argv[0] is `cmd` as given. `Err` is an `Errno`: `NoEnt` not found, `Acces` not executable, `NoMem`, or a pipe/fork failure |
| `spawn_env` | `fn(cmd: StrView, args: Span<StrView>, env: Span<StrView>) -> Result<Process, Errno>` | `spawn`, but the child's environment is exactly `env` (`"KEY=VALUE"` views, nothing of ours merged in; an empty span is empty). `spawn` inherits ours |
| `spawn_env_merged` | `fn(cmd: StrView, args: Span<StrView>, env: Span<StrView>, stdin_fd: @Fd) -> Result<Process, Errno>` | `spawn_env`, but the child reads stdin from `stdin_fd` (dup'd; the caller still closes it; negative is `Err(BadF)`) and its stderr goes down the stdout pipe (`2>&1`), so `read_stdout_all` gets both in order. The `Process` has no stdin or stderr pipe. For test harnesses: `ritzlib.testlib`'s `exec_capture` (a binary's merged output) and `capture(body: fn() -> i32)` (a function's stdout and stderr, apart, from a forked child) |
| `spawn_env_stdin` | `fn(cmd: StrView, args: Span<StrView>, env: Span<StrView>, stdin_fd: @Fd) -> Result<Process, Errno>` | `spawn_env`, but the child reads stdin from `stdin_fd` (dup'd; the caller still closes it; negative is `Err(BadF)`) and keeps stdout and stderr on their separate pipes. For a harness comparing two programs' two outputs, where merging them would hide which differed. Use a regular file for `stdin_fd` (see `spawn_env_merged`) |
| `spawn_env_inherit` | `fn(cmd: StrView, args: Span<StrView>, env: Span<StrView>) -> Result<Process, Errno>` | `spawn_env`, but the child's stdin, stdout and stderr are inherited from this process instead of going to pipes; the `Process` has `pid` set and every fd `-1`, so there is nothing to read or write, only `wait`/`cleanup`. For a caller that pointed its own fd 0/1/2 at the files the child should use: the child writes there directly, in its own order, with no drain loop and no pipe buffer to fill |
| `spawn_env_files` | `fn(cmd: StrView, args: Span<StrView>, env: Span<StrView>, stdin_fd: @Fd, stdout_fd: @Fd, stderr_fd: @Fd, limits: @ChildLimits) -> Result<Process, Errno>` | `spawn_env`, but the child's fds 0-2 are the three caller-supplied fds (each `>= 0`, dup'd then closed; a negative one is `Err(BadF)`) and `limits` is applied before execve(2). The `Process` has no pipes; use `try_wait`/`wait`/`kill`. A harness points the three streams at scratch files, caps memory and CPU, and kills at its own deadline |
| `spawn_fn` | `fn(body: fn() -> i32) -> Result<Process, Errno>` | Fork, and run `body` in the child with stdin, stdout and stderr on pipes; the child exits with `body`'s value. The `Process` is used as `spawn`'s is (`close_stdin`, `read_stdout_all` / `read_stderr_all`, `wait`, `cleanup`). `ritzlib.testlib`'s `capture` is built on it |

**Child limits** (`spawn_env_files`'s `@ChildLimits`; a field is an `Rlimit`,
`Inherit` or `At(n)`):

| Method | Signature | Description |
|--------|-----------|-------------|
| `ChildLimits.none()` | `fn() -> ChildLimits` | Inherit every limit from the parent |
| `ChildLimits.with_caps(memory_bytes, cpu_seconds)` | `fn(memory_bytes: i64, cpu_seconds: i64) -> ChildLimits` | Cap the child's `RLIMIT_AS` and `RLIMIT_CPU` (a non-positive cap inherits that limit) and set `RLIMIT_CORE` to 0 |

A spawned child starts with an empty signal mask, whatever this process has
blocked (for a signalfd, say): the mask would otherwise survive execve(2)
(AGAST #4815).

| Method | Signature | Description |
|--------|-----------|-------------|
| `p.valid()` | `fn() -> bool` | Whether the spawn gave a live pid |

**Exec in place** (execve(2), for a program that forks and sets up the child
itself, or replaces itself):

| Function / Method | Signature | Description |
|----------|-----------|-------------|
| `exec_prepare` | `fn(path: StrView, args: Span<StrView>) -> Result<Exec, Errno>` | `path` (as given, no `$PATH` search) with argv `args` (`args[0]` is argv[0]) and this process's environment. Built before fork, so the child allocates nothing; dropping the `Exec` frees the arrays; `Err(NoMem)` |
| `ex.run()` | `fn() -> Errno` | execve(2); returns only on failure, with its `Errno` |

**I/O Operations**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `p.write_all(data)` | `fn(data: StrView) -> Result<i64, Errno>` | Write all of `data` to stdin (retries short writes and EINTR); `Ok(data.len)`, `Err(BadF)` once stdin is closed, `Err(Pipe)` once the child closed it |
| `p.close_stdin()` | `fn()` | Close stdin (EOF) |
| `p.stdin()` / `p.stdout()` / `p.stderr()` | `fn() -> Fd` | The parent's pipe ends, borrowed for `poll`, `try_read`, `try_write` (AGAST #4815): never close them, the `Process` does. A closed or absent pipe is a closed Fd. Fetch again after `close_stdin` |
| `p.set_nonblocking()` | `fn() -> Result<(), Errno>` | `O_NONBLOCK` on every open parent end; the child's ends stay blocking |
| `p.read_stdout(buf)` | `fn(buf: Span<u8>) -> Result<i64, Errno>` | Read up to `buf.len` bytes of stdout into `buf`: `Ok(n)`, `Ok(0)` at EOF, `Err(BadF)` once the pipe is closed |
| `p.read_stdout_all()` | `fn() -> Vec<u8>` | Read all stdout |
| `p.read_line()` | `fn() -> Vec<u8>` | Read line |
| `p.read_stderr(buf)` | `fn(buf: Span<u8>) -> Result<i64, Errno>` | `p.read_stdout` for stderr |
| `p.read_stderr_all()` | `fn() -> Vec<u8>` | Read all stderr |

**Lifecycle**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `p.wait()` | `fn() -> Result<ProcessResult, Errno>` | Close stdin and block until exit; `Err(Child)` if nothing is left to wait for (already waited), else `Err` from wait4 |
| `p.try_wait()` | `fn() -> Option<ProcessResult>` | The result if the child has exited (reaping it), else `None`; never blocks |
| `p.kill()` | `fn()` | Kill process |
| `p.close_pipes()` | `fn()` | Close all pipes |
| `p.cleanup()` | `fn()` | Full cleanup |

**Result Helpers**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `r.success()` | `fn() -> bool` | Exited normally with code 0? The code itself is `r.exit_code` |

**PATH Search**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `find_command` | `fn(name: StrView) -> Option<String>` | Search `$PATH`, or the standard dirs if it is unset or empty |
| `find_command_in` | `fn(name: StrView, path: StrView) -> Option<String>` | Search a `:`-separated dir list: first executable `dir/name`; an empty component is `.`; a name with `/` comes back as is |

Both are `ritzlib.command`'s, on Linux and Harland (AGAST #4959),
re-exported here; so is `ritzlib.os.user`'s `user_id`.

**fork / exec / wait / kill** (AGAST #4637). The bare primitives, for a caller
that needs the child itself (a daemon, a worker, a redirect `spawn` doesn't
cover). To run a program and read its output, use `spawn`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `fork` | `fn() -> Result<ForkResult, Errno>` | `Ok(Child)` in the new process, `Ok(Parent(pid))` in this one |
| `exec` | `fn(path: StrView, args: Span<StrView>) -> Errno` | execve(2) `path` (no `$PATH` search) with argv[0] = `path`, argv[1..] = `args`, our environment. Returns only on failure, with why |
| `wait_pid` | `fn(pid: i32) -> Result<ProcessResult, Errno>` | Block until child `pid` exits; `Err(Child)` if it isn't ours or was already reaped |
| `try_wait_pid` | `fn(pid: i32) -> Result<Option<ProcessResult>, Errno>` | `wait_pid` without blocking: `Ok(None)` while it runs |
| `kill` | `fn(pid: i32, sig: i32) -> Result<(), Errno>` | Send `sig` (0 checks the pid exists); `Err(Srch)` if there's no such process |
| `cpu_time` | `fn(pid: i32) -> Result<Duration, Errno>` | User plus system CPU time `pid` has used (its process CPU clock); time blocked or waiting for a CPU doesn't count. Readable until the process is reaped; `Err(Inval)` if `pid` names no process; `Err(NoSys)` on Harland |
| `signal_ignore` | `fn(signum: i32) -> Result<(), Errno>` | Ignore `signum` (SIG_IGN), e.g. SIGPIPE in a server; `Err(Inval)` for SIGKILL / SIGSTOP. Linux |
| `set_parent_death_signal` | `fn(sig: i32) -> Result<(), Errno>` | Deliver `sig` when this process's parent dies; `0` clears it. `Err(Inval)` when `sig` is not a signal number. Linux |
| `dumpable_state` | `fn() -> Result<Dumpable, Errno>` | The dumpable mode: `Off` (0), `User` (1) or `Root` (2). Linux |
| `set_dumpable` | `fn(enabled: bool) -> Result<(), Errno>` | `false` stops the core handler. Err is prctl(2)'s. Linux |
| `signalfd_create_for_shutdown` | `fn() -> Result<Fd, Errno>` | Block SIGTERM and SIGINT and return a nonblocking signalfd that reads them, for a poll loop's graceful shutdown; the caller owns the Fd. Linux |
| `signalfd_read` | `fn(fd: @Fd) -> Result<Option<i32>, Errno>` | The next signal from a signalfd: `Ok(Some(signo))`, `Ok(None)` when a nonblocking one has none pending. Linux |
| `process_id` | `fn() -> i32` | getpid(2) |
| `parent_process_id` | `fn() -> i32` | getppid(2). Linux |
| `user_id` | `fn() -> u32` | `ritzlib.os.user`'s (re-exported): getuid(2) on Linux; 0 on Harland, which has no users |

**SigSet** (AGAST #4691): signals 1..64 as the kernel's mask. `sigset_empty()`,
`sigset_of(sig)`; `s.add(sig)` (outside 1..64 is ignored), `s.contains(sig)`.
`s.block() -> Result<SigSet, Errno>` adds `s` to the blocked mask and
`s.set_mask()` replaces it, each `Ok` with the mask before.
`s.timed_wait(timeout_ms) -> Result<Option<i32>, Errno>` waits until one of
those signals is pending: `Some(ms)` waits that many milliseconds (`0`
polls), `None` has no deadline, `Ok(Some(signal))` when one is pending,
`Ok(None)` on timeout, `Err(Inval)` for a negative `ms`. Block the set
first. `s.signalfd(flags) -> Result<Fd, Errno>` (`SIGNALFD_NONBLOCK`,
`SIGNALFD_CLOEXEC`) reads the blocked signals as an Fd. Linux.

**RlimitKind** is one resource: `Cpu` (seconds), `Stack` (the main
thread's), `Core` and `AddressSpace` (bytes).

| Method | Signature | Description |
|--------|-----------|-------------|
| `k.set_both(value)` | `fn(value: i64) -> Result<(), Errno>` | Set that resource's soft and hard limit to `value`. `Err(Perm)` when the hard limit would rise. `Err(NoSys)` on Harland |

```ritz
import ritzlib.process
import ritzlib.fd
import ritzlib.sys { sys_exit }
import ritzlib.span
import ritzlib.result

# Run /bin/true with stdout redirected to `out`; its exit code, or -errno.
fn run_true_into(out: @Fd) -> i32
    match fork()
        Ok(fr) =>
            match fr
                Child =>
                    out.dup_to(1)
                    exec("/bin/true", span_empty<StrView>())
                    sys_exit(127)
                    0
                Parent(pid) =>
                    match wait_pid(pid)
                        Ok(r) => r.exit_code
                        Err(e) => -e.code()
        Err(e) => -e.code()
```

---

### futex

**Module**: `ritzlib.futex`

A shared futex word. `futex_wait_shared` blocks while the word is the
expected value. `futex_wake_shared` wakes waiters in any process. Neither
sets the private flag: a private wake would not reach another process.

**Targets**: Linux. Harland is `Err(NoSys)`.

```ritz
import ritzlib.futex

fn poke() -> i32
    var word: i32 = 0
    match futex_wake_shared(@word, 1)
        Ok(n) => n
        Err(_) => -1
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `futex_wait_shared` | `fn(word: @i32, expect: i32, timeout_ms: Option<i64>) -> Result<FutexWait, Errno>` | Block while `*word` is `expect`. `Some(ms)` waits that many milliseconds (0 polls); `None` has no deadline. `Ok(Woken)`, `Ok(Changed)` when the word differs, `Ok(TimedOut)` on the deadline. `Err(Inval)` for a negative ms. `Err(NoSys)` on Harland |
| `futex_wake_shared` | `fn(word: @i32, count: i32) -> Result<i32, Errno>` | Wake up to `count` waiters on `word`. `Ok` is how many woke. `Err(NoSys)` on Harland |

### sched

**Module**: `ritzlib.sched`

Giving up the CPU until the next turn. `sched_yield` lets another runnable
process run. The caller continues when its turn comes round, at once when
nothing else can run.

**Targets**: The kernel answers 0. Linux is `Err(NoSys)`.

```ritz
import ritzlib.sched

fn give_up() -> i32
    match sched_yield()
        Ok(_) => 0
        Err(_) => 1
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `sched_yield` | `fn() -> Result<(), Errno>` | Let another runnable process run. The kernel answers 0. `Err(NoSys)` on Linux |

### command

**Module**: `ritzlib.command` (Linux and Harland)

Start a program with its stdin, stdout and stderr taken from your fds
(AGAST #4955): the same API and behaviour on both targets, for a program
like ritz-lsp that runs a compiler and reads its output. `path` runs as given
(no `$PATH` search) with argv `args`, `args[0]` being argv[0]; a stream you
don't set is your own. The Fds are borrowed: close your copy of an end you
handed over, or the EOF never comes. The child holds only fds 0-2: on
Harland a child gets nothing else, on Linux `ritzlib.fd`'s `pipe` is
close-on-exec. A file fd is a stream on both: the child shares your open
file and its offset, as dup does.
On Linux the child starts with no signal blocked and SIGPIPE at its default,
whatever the caller set for itself: a caller that ignores SIGPIPE, so its own
writes to a gone reader are `Err(Pipe)`, does not pass that on.

| Function | Signature | Description |
|----------|-----------|-------------|
| `command` | `fn(path: StrView, args: Span<StrView>) -> Command` | A program to start, with your stdio, its argv borrowed from `args` |

| Method | Signature | Description |
|--------|-----------|-------------|
| `Command.new(path)` | `fn(path: StrView) -> Command` | A program to start with argv[0] `path`, the rest added by `arg` |
| `arg` | `fn(self: @&Command, text: StrView)` | Add `text` to the end of argv, after `command`'s `args`; the Command keeps its own copy |
| `current_dir` | `fn(self: @&Command, dir: StrView)` | Start the child in `dir`, leaving yours as it is; a relative program path is found there. `spawn` is `Err(NoEnt)` for a missing `dir`, `Err(NotDir)` for one that is not a directory. Linux changes directory in the forked child; Harland, whose children start in their parent's directory, changes yours for the moment of the spawn call and back (a Harland process is one thread) |
| `stdin_from` / `stdout_to` / `stderr_to` | `fn(self: @&Command, fd: @Fd)` | The child's fd 0, 1 or 2 is `fd` |
| `memory_limit` | `fn(self: @&Command, bytes: i64)` | Cap the child's address space (RLIMIT_AS, soft and hard) before it execs; a child that reaches it fails its next allocation. Linux only: Harland's `spawn` is `Err(NoSys)` with a limit set, so a capped child never runs uncapped |
| `in_job` | `fn(self: @&Command, job: @Job)` | Start the child in `job` (`ritzlib.job`) instead of the caller's own job; the caller holds it with `JOB_RIGHT_SPAWN`, else `spawn` is `Err(Perm)`, and `Err(Srch)` once the job has ended. Harland only: `Err(NoSys)` on Linux |
| `environment` | `fn(self: @&Command, entries: Span<StrView>)` | Give the child `entries` (`"KEY=VALUE"` views, alive until the spawn). On Linux that list replaces the caller's environment. On Harland the kernel places `TMPDIR` first: the supplied one, else `/tmp`; more than 64 entries is `Err(TooBig)` |
| `service` | `fn(self: @&Command)` | Mark the child as a service: Harland homes it on an AP no other marked service holds while there are enough, runs it ahead of the unmarked processes there and gives it the CPU as soon as it wakes. `spawn` is `Err(Perm)` without `JOB_RIGHT_SERVICE` on the child's job, and `Err(NoSys)` on Linux |
| `trace` | `fn(self: @&Command)` | Start the child under Harland's debug stub (`spawn_traced`): it stops before its first instruction for the debugger on COM2 (`projects/rdb/DESIGN.md`). Harland only: Linux's `spawn` is `Err(NoSys)` once traced; Harland's is `Err(Perm)` without `JOB_RIGHT_TRACE` on the root job, `Err(NoDev)` on a machine with no COM2 and `Err(Again)` while another program is traced |
| `controlling_terminal` | `fn(self: @&Command)` | Start the child in a session of its own with its stdin, which must be a terminal (a pty's slave), as its controlling terminal, so it gets the terminal's signals (SIGWINCH, Ctrl-C). A stdin that is not a terminal makes the child exit 127. Linux only: Harland's `spawn` is `Err(NoSys)` with it set |
| `own_group` | `fn(self: @&Command)` | Start the child as the leader of a group of its own, so `stop_group` kills what it starts with it. Linux calls setpgid(2) in the forked child. Harland's spawn makes a group with the child (`SPAWN_GROUP`): everything it starts stays in it, even after the child is collected, and it lends no authority (the child's rights are its parent's job's). `spawn` is `Err(Again)` when the kernel has no group to spare; the child never starts ungrouped |
| `own_tree` | `fn(self: @&Command)` | Start the child so that nothing it starts outlives a stop of it (`kill`, `stop`, `stop_group`) or the caller: for a tool a program runs for someone else. Harland: `own_group`, whose groups nest, with the group tied to the caller (`SPAWN_TIED`): the kernel ends it when the caller exits, however it exits. Linux's process groups don't: `own_group` puts the child out of reach of a kill of the caller's group, and a daemon leaves it with setsid(2). So there the child stays in the caller's group, under a keeper process (`ritzlib.linux.keeper`) that ends the whole tree, daemons included, when the child is stopped or the thread that spawned it ends, SIGKILL included. `pid()` is the keeper's, which exits with the child's code. A child that exits by itself leaves what it started running. A keeper that can't be set up (Linux before 5.9) exits 127, the program not run; `spawn` is `Err(NoSys)` on a kernel that lists no process's children (`CONFIG_PROC_CHILDREN`) |
| `run_as` | `fn(self: @&Command, user: u32, group: u32)` | Start the child as `user`, with `group` its only group: in the forked child, setgroups(2) to none, setgid(2), then setuid(2), before it execs. `spawn` is the `Errno` the first of them fails with (`Err(Perm)` unless the caller is root, `Err(Inval)` for an id the kernel refuses), reported down a close-on-exec pipe, with the program never run and the child collected. Linux only: Harland has no users, and its `spawn` is `Err(NoSys)` with it set |
| `spawn` | `fn(self: @Command) -> Result<Child, Errno>` | Start it: `Err(NoEnt)`, `Err(Acces)` for a program that can't run or a directory, a symlink to one included (Linux checks before forking), `Err(BadF)` for a closed stream fd, `Err(NoMem)` when an `arg` copy was not kept |
| `spawn_held` | `fn(self: @Command) -> Result<HeldChild, Errno>` | Make the child and hold it before its first instruction, so a tracer (`ritzlib.trace`) can attach first. `Err(Inval)` with `trace()` set, otherwise `spawn`'s errors. Harland only: `Err(NoSys)` on Linux |
| `pid` | `fn(self: @HeldChild) -> i32` | The held child's process id |
| `start` | `fn(self: HeldChild) -> Result<Child, Errno>` | Run it: the `Child`, to wait for as any other. `Err(Srch)` when something ended it while it was held. A `HeldChild` dropped unstarted is killed and collected; one whose parent exits is ended by the kernel |
| `pid` | `fn(self: @Child) -> i32` | The child's process id |
| `wait` | `fn(self: @&Child) -> Result<i32, Errno>` | Sleep until it exits: its exit code, 128 + n if signal n killed it; `Err(Child)` the second time |
| `try_wait` | `fn(self: @&Child) -> Result<Option<i32>, Errno>` | `wait` that never sleeps (AGAST #4959): `Ok(Some(code))` once it has exited (collected), `Ok(None)` while it runs; `Err(Child)` once collected |
| `wait_timeout` | `fn(self: @&Child, limit: Duration) -> Result<Option<i32>, Errno>` | Sleep until it exits or `limit` (`ritzlib.time`) has passed: `Ok(Some(code))` as `wait` gives it, collected; `Ok(None)` at the limit, the child still running and uncollected for `wait`, `kill` or `stop_group`; `Err(Child)` once collected. It looks 1 ms in, then at doubling intervals up to 16 ms. `rz test` on Harland bounds a test binary with it |
| `exited` | `fn(self: @&Child) -> Option<Result<i32, Errno>>` | `wait` as a poll source ([async.runtime](#asyncruntime)): `await child.exited()` is Pending while the child runs, then gives what `wait` gives. The exit itself wakes the awaiting task where it is an fd (`poll_exited`); elsewhere the task looks again every few milliseconds. The program's other tasks run meanwhile |
| `poll_exited` | `fn(self: @&Child) -> Option<PollFd>` | What to give `poll` or `any_ready` to learn of the exit beside other fds: readable from the exit on, until the child is collected (`try_wait`). `None` where a child's exit is no fd (Harland, Linux before 5.3) and once it is collected |
| `exited_by` | `fn(self: @&Child, deadline: Instant) -> Option<Result<Option<i32>, Errno>>` | `exited` with a time limit, as `try_wait` answers: `Ok(Some(code))` once it has exited, `Ok(None)` once `deadline` has passed first (the child still runs, nothing is collected) |
| `kill` | `fn(self: @Child) -> Result<(), Errno>` | Stop it (SIGKILL; Harland's kill, 92): `wait` then collects 137. `Err(Srch)` once it is collected. With `own_tree`, all it started ends too |
| `stop` | `fn(self: @&Child)` | Kill it and collect it, whatever its state: for giving up on a child |
| `stop_group` | `fn(self: @&Child)` | Kill its group, then `stop` it: with `own_group`, whatever it started dies too. Linux: SIGKILL to the process group, while the child is not collected (a reused pid is never signalled). Harland: `GroupKill` (0x212), also after the child is collected (pids are never reused), returning once all of it has exited. With `own_tree` on Linux, `stop`, which returns once the tree has ended. Without either, `stop` |

A bounded run polls the pipes and `try_wait` until a deadline, then `kill`s
and `wait`s: ritz-lsp's ritz1 check, on both targets. One with no pipes to
read is `wait_timeout`, then `stop_group` (or `kill`) on `None`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `wait_any` | `fn(children: @&Vec<Child>) -> Result<Exited, Errno>` | Sleep until whichever of `children` exits first and collect it, as its `wait` would: `Exited { index, code }` (the first in the set when several have exited), that child now waited. `Err(Child)` for an empty set or a collected child (or no child of yours); Harland's `WaitAny` (0x210) takes at most 64 (`Err(Inval)`). Linux polls a pidfd per child, or, with no pidfds (before 5.3, lx), `try_wait`s the set a millisecond apart. `rz build -jN` refills a slot with it |
| `end_process` | `fn(pid: i32) -> Result<(), Errno>` | End a process known only by its pid (a shell job, a typed pid), as `Child.kill` ends a child: SIGKILL on Linux, Harland's kill (92); its parent's `wait` collects 137. `Err(Inval)` for a pid under 1 (nothing sent: kill(2) reads those as groups), `Err(Srch)` for no process you may end (on Harland, neither your child nor in a job you hold KILL on), `Err(Perm)` on Linux for another user's. rzsh's `kill` |
| `end_group` | `fn(pid: i32) -> Result<(), Errno>` | End the group process `pid` leads, as `Child.stop_group` ends a child's: SIGKILL to process group `pid` on Linux; Harland's `GroupKill` (0x212), which only the process that spawned `pid` may make, and which returns once every process in the group has exited. `Err(Inval)` for a pid under 1, `Err(Srch)` when `pid` leads no group you may end |

| Function | Signature | Description |
|----------|-----------|-------------|
| `find_command` | `fn(name: StrView) -> Option<String>` | Search `$PATH`, or `/usr/local/bin:/usr/bin:/bin` and the sbin dirs if it is unset or empty (Harland's processes have no `PATH`: `/bin` is searched) |
| `find_command_in` | `fn(name: StrView, path: StrView) -> Option<String>` | Search a `:`-separated dir list: the first `dir/name` that `ritzlib.fs` `access(X_OK)` accepts; an empty component is `.`; a name with `/` comes back as is |

**Constants**:
- `COMMAND_DEFAULT_PATH` (`StrView`): the list `find_command` searches when `$PATH` is unset or empty; give it to `find_command_in` to search another environment the same way

```ritz
import ritzlib.command
import ritzlib.fd
import ritzlib.string
import ritzlib.span
import ritzlib.result

# /bin/echo's output through a pipe, or None if it could not run.
fn echo_hi() -> Option<String>
    var out: Pipe = match pipe()
        Ok(p) => p
        Err(_) => return None
    var cmd: Command = Command.new("/bin/echo")
    cmd.arg("hi")
    cmd.current_dir("/")
    cmd.stdout_to(@out.write)
    var child: Child = match cmd.spawn()
        Ok(c) => c
        Err(_) => return None
    out.write.close()                     # the child's exit is the EOF
    var text: String = string_new()
    out.read.read_to_end(@&text)          # "hi\n"
    out.read.close()
    match child.wait()
        Ok(code) =>
            if code == 0
                return Some(text)
        Err(_) => pass
    None
```

---

### pager

**Module**: `ritzlib.pager` (Linux)

Send stdout through a pager program, as git does. `open` applies git's
policy: page only when stdout is a terminal and a pager is available.
`$PAGER` names it, split into words by POSIX shell rules; when `$PAGER` is
unset, `less` is used if `$PATH` holds it. A command that is empty or `cat`
declines, as git's does, and a caller's `--no-pager` simply does not open one.
An active `Pager` owns the pager's stdin pipe: `write` sends bytes to it in
bounded chunks, and `finish` closes the pipe, waits and returns the pager's
exit status; dropping a `Pager` calls `finish`. When paging is declined, or
the pager cannot start, writes go straight to stdout and a start failure
prints one warning naming the command and the error. The child's environment
is the caller's plus `LESS=FRX` when it has none, and SIGPIPE is ignored once
a pager starts, so a pager the user quits makes the next write `EPIPE`, which
`write` treats as the pager being done. `Errno` comes with the import.

| Item | Signature | Description |
|------|-----------|-------------|
| `Pager.open` | `fn() -> Pager` | The pager for stdout by git's policy, reading `$PAGER`; inactive when paging would do nothing |
| `Pager.open_with` | `fn(command: StrView, is_tty: bool, env: Span<StrView>) -> Pager` | The same decision with its inputs given (`is_tty` forces or disables, `env` is the child's environment); never fails |
| `Pager.active` | `fn(self: @Pager) -> bool` | Whether a pager was started; an inactive one writes to stdout |
| `Pager.write` | `fn(self: @&Pager, data: Span<u8>) -> Result<(), Errno>` | Send bytes in bounded chunks, or to stdout when inactive; `EPIPE` is the pager quitting, not an error |
| `Pager.finish` | `fn(self: @&Pager) -> i32` | Close the pager's input, wait, and return its exit status (0 when none started) |

```ritz
import ritzlib.pager
import ritzlib.result
import ritzlib.span
import ritzlib.strview

# Send `text` through a pager when stdout is a terminal.
fn paged(text: StrView) -> Result<(), Errno>
    var pager: Pager = Pager.open()
    pager.write(span_from_strview(text))?
    pager.finish()
    Ok(())
```

---

### tty

**Module**: `ritzlib.tty` (Linux and Harland)

Whether a stream is a terminal, and the colour policy for one. `is_terminal`
is ioctl TCGETS on Linux and `tty_getattr` on Harland; a pipe, file, socket or
closed fd is false. `Stdout` is the one output stream a program should ask:
`Stdout.new()` caches the answer for fd 1 once, so layout and colour agree and
a redirect (`ls > f`) gets neither; `use_colour` reduces a `ColorChoice` to
whether colour belongs on it. `ColorChoice` is what a `--color` flag asks for,
parsed by `ColorChoice.parse` ("auto", "always", "never", else `None`).
`enabled` is git's decision per no-color.org: `Always` and `Never` win over
the environment, and `Auto` colours a terminal unless `NO_COLOR` is set and
not empty or `TERM` is `dumb`, and colours even a pipe when `CLICOLOR_FORCE`
is set and not zero. `enabled_with` is the same decision with the `ColorEnv`
switches passed in, so a test can state every row.

| Item | Signature | Description |
|------|-----------|-------------|
| `is_terminal` | `fn(fd: @Fd) -> bool` | Is `fd` a terminal? |
| `Stdout` | struct | Standard output with its terminal answer cached |
| `Stdout.new` | `fn() -> Stdout` | stdout (fd 1), asking once whether it is a terminal |
| `Stdout.with_terminal` | `fn(is_tty: bool) -> Stdout` | The stream whose terminal answer is given (a test states it) |
| `Stdout.is_terminal` | `fn(self: @Stdout) -> bool` | Is stdout a terminal? |
| `Stdout.use_colour` | `fn(self: @Stdout, choice: ColorChoice) -> bool` | The colour decision for stdout |
| `ColorChoice` | enum | `Auto`, `Always`, `Never` |
| `ColorChoice.parse` | `fn(text: StrView) -> Option<ColorChoice>` | The choice named by "auto", "always" or "never"; `None` otherwise |
| `ColorChoice.enabled` | `fn(self: @ColorChoice, is_tty: bool) -> bool` | The decision reading `NO_COLOR`, `CLICOLOR_FORCE` and `TERM` |
| `ColorChoice.enabled_with` | `fn(self: @ColorChoice, env: @ColorEnv, is_tty: bool) -> bool` | The decision with the switches given |
| `color_env` | `fn() -> ColorEnv` | The process environment's switches, to pass to `enabled_with` |
| `ColorEnv` | struct | `no_color`, `clicolor_force`, `term_dumb` |

```ritz
import ritzlib.option
import ritzlib.fd
import ritzlib.sys
import ritzlib.tty

[[test]]
fn test_tty_example() -> i32
    let forced: bool = match ColorChoice.parse("always")
        Some(choice) => choice.enabled(false)
        None => false
    assert forced, "always"
    let env = ColorEnv { no_color: true, clicolor_force: false, term_dumb: false }
    let auto: ColorChoice = ColorChoice.Auto
    assert not auto.enabled_with(@env, true)
    assert not is_terminal(@fd_adopt(-1))
    let pipe: Stdout = Stdout.with_terminal(false)
    assert not pipe.is_terminal(), "a pipe is not a terminal"
    assert pipe.use_colour(ColorChoice.Always), "always is the user's call"
    0
```

---

### input

**Module**: `ritzlib.input` (Harland)

One record from the kernel's input devices, in Linux's evdev encoding: a
`u16` type, a `u16` code and an `i32` value, eight bytes. `InputPoll`
separates "an event", "nothing waiting" and "no device", so a session reads
key events when the machine has a keyboard device and the console's byte
stream when it does not. A key code's meaning is the caller's.

A tablet or mouse sends its axes in packets that end with a `SYN_REPORT`
record. A `PointerTracker` folds them into `PointerUpdate`s: a tablet's
packet is one `MovedTo` (a position in its axis units, which
`input_axis_range` and `AxisRange.scale` turn into a pixel), a mouse's one
`MovedBy`, and a button or wheel record is an event at once.

| Item | Signature | Description |
|------|-----------|-------------|
| `InputEvent` | struct | `kind`, `code` and `value` of one record |
| `EV_SYN` / `EV_KEY` / `EV_REL` / `EV_ABS` | constants | The record types: a packet's end, a key or button, a relative axis, an absolute axis |
| `SYN_REPORT`, `ABS_X` / `ABS_Y`, `REL_X` / `REL_Y` / `REL_WHEEL`, `BTN_LEFT` / `BTN_RIGHT` / `BTN_MIDDLE` | constants | The codes a pointer sends |
| `KEY_PRESS` / `KEY_RELEASE` / `KEY_REPEAT` | constants | A key's states |
| `InputPoll` | enum | `Event(InputEvent)`, `Empty`, or `NoDevice` |
| `input_poll` | `fn() -> InputPoll` | The next record the devices have |
| `InputEvent.from_bytes` | `fn(raw: [8]u8) -> InputEvent` | Decode the device's little-endian record |
| `InputEvent.is_key` | `fn(self: @InputEvent) -> bool` | A key record (not an axis or a sync) |
| `InputEvent.is_press` | `fn(self: @InputEvent) -> bool` | A key that went down for the first time |
| `InputEvent.is_release` | `fn(self: @InputEvent) -> bool` | A key that went up |
| `PointerButton` | `enum: u16` | `Left`, `Right`, `Middle`, stored as their evdev codes |
| `PointerUpdate` | enum | `MovedTo { x, y }`, `MovedBy { dx, dy }`, `Pressed(PointerButton)`, `Released(PointerButton)`, `Wheel(i32)` (notches, positive away from the user) |
| `PointerTracker.new` | `fn() -> PointerTracker` | A tracker at (0, 0) with no packet begun |
| `PointerTracker.feed` | `fn(self: @&PointerTracker, e: InputEvent) -> Option<PointerUpdate>` | The update `e` completes; `None` inside a packet and for a record that is no pointer's. An axis a tablet's packet omits keeps its last value |
| `AxisRange` | struct | An absolute axis's `min` and `max`, both included |
| `AxisRange.scale` | `fn(self: @AxisRange, value: i32, extent: i32) -> i32` | `value` as a pixel in `0..extent`, rounded; clamped to the range; 0 for a one-value range or an empty screen |
| `input_axis_range` | `fn(axis: u16) -> Result<AxisRange, Errno>` | The tablet's range for `ABS_X` or `ABS_Y`; `Err(NoDev)` when no device reports the axis, `Err(Perm)` without the input capability |

```ritz
import ritzlib.option { Option }
import ritzlib.input {
    InputEvent, PointerTracker, PointerUpdate, AxisRange,
    EV_ABS, EV_SYN, ABS_X, ABS_Y, SYN_REPORT,
}

fn main() -> i32
    var pointer: PointerTracker = PointerTracker.new()
    pointer.feed(InputEvent { kind: EV_ABS, code: ABS_X, value: 32767 })
    pointer.feed(InputEvent { kind: EV_ABS, code: ABS_Y, value: 0 })
    let screen: AxisRange = AxisRange { min: 0, max: 32767 }
    match pointer.feed(InputEvent { kind: EV_SYN, code: SYN_REPORT, value: 0 })
        Some(update) =>
            match update
                MovedTo(x, y) => if screen.scale(x, 1920) == 1919 and y == 0 then 0 else 1
                MovedBy | Pressed | Released | Wheel => 2
        None => 3
```

---

### term

**Module**: `ritzlib.term` (Linux and Harland)

Terminal attributes and window size, each one call on a raw fd, as Results
(AGAST #4686). On Linux each is one ioctl(2); a fd that isn't a terminal is
`Err(Other(25))` (ENOTTY), the usual answer under a test harness or a pipe.
On Harland the flags are the kernel's three (TTY_ECHO, TTY_ICANON, TTY_ISIG,
via `ritzlib.termsession`) and the window size is `tty_getwinsize` /
`tty_setwinsize` (AGAST #5300). `Termios`, `Winsize` and `Errno` come with
the import; `Winsize` is on both targets.

A pty is a terminal a program makes for another to run on: the caller holds
the master and reads what the slave program writes, and a write to the
master is typed input for the slave. On Harland `pty_open` is one syscall
(`PtyOpen`, 96) returning both ends, since the namespace has no device
nodes; on Linux it is `/dev/ptmx` with the slave opened on demand. Prism's
session (AGAST #5299) is its first user.

| Function | Signature | Description |
|----------|-----------|-------------|
| `tcgetattr` | `fn(fd: @Fd) -> Result<Termios, Errno>` | Linux: the terminal attributes of `fd` (TCGETS) |
| `tcsetattr` | `fn(fd: @Fd, t: @Termios, when: TcsetWhen) -> Result<(), Errno>` | Linux: set them: `TcsetWhen.Now` (TCSETS), `.Drain` after pending output (TCSETSW), `.Flush` after a drain, discarding unread input (TCSETSF) |
| `make_raw` | `fn(fd: @Fd) -> Result<(), Errno>` | Raw mode for good: no echo, line editing or signal keys, a read returns each byte at once (Linux also clears IEXTEN, ICRNL, IXON; VMIN 1, VTIME 0). Nothing restores it: `ritzlib.termsession` for a mode given back |
| `termios_raw` | `fn(t: @Termios) -> Termios` | Linux: a copy of `t` with echo, line editing, signal keys, IEXTEN, ICRNL and IXON off, VMIN 1, VTIME 0 (`make_raw` and `termsession` set it) |
| `get_winsize` | `fn(fd: @Fd) -> Result<Winsize, Errno>` | Rows and columns of the terminal on `fd` (Linux TIOCGWINSZ; Harland a pty's own, the console 24x80) |
| `set_winsize` | `fn(fd: @Fd, ws: @Winsize) -> Result<(), Errno>` | Set them (Linux TIOCSWINSZ; on a pty master the slave's foreground group gets SIGWINCH. Harland: the pty's own; no signal yet) |
| `new_session` | `fn() -> Result<i32, Errno>` | setsid(2): a new session and process group led by this process, with no controlling terminal; `Ok(the session id)`, `Err(Perm)` for a group leader. A child about to take a pty as its terminal calls it first. Linux |
| `make_controlling_tty` | `fn(fd: @Fd) -> Result<(), Errno>` | Linux: make the terminal on `fd` this process's controlling terminal (TIOCSCTTY); a session leader with none only (`new_session`), else `Err(Perm)` |
| `pty_open` | `fn() -> Result<Pty, Errno>` | A new pseudo-terminal pair, both ends owned by the caller: `Pty { master: Fd, slave: Fd, number: u32 }`. On Linux the slave is opened on demand by `pty.open_slave()` (`slave` is closed until then); on Harland both ends are already open. AGAST #4819, #5300 |

**Methods** (`impl Pty`; call `pty.method(...)`):

| Method | Signature | Description |
|--------|-----------|-------------|
| `pty.master_fd()` | `fn() -> @Fd` | The master end (borrowed; the Pty owns it) |
| `pty.slave_fd()` | `fn() -> @Fd` | The slave end (borrowed; the Pty owns it) |
| `pty.open_slave()` | `fn() -> Result<Fd, Errno>` | Linux: open `/dev/pts/<number>` (not the controlling terminal), owned by the caller |
| `pty.slave_path()` | `fn() -> String` | Linux: `/dev/pts/<number>` |
| `pty.close()` | `fn() -> Result<(), Errno>` | Close both ends this Pty owns (Ok if already closed) |
| `pty.close_slave()` | `fn() -> Result<(), Errno>` | Close only the slave end (Ok if already closed). A spawn that gives the slave to its child's 0-2 takes its own references, so dropping this one lets the master see the child's end of input |

```ritz
import ritzlib.term
import ritzlib.fd { fd_stdin }
import ritzlib.sys { ECHO, ICANON }
import ritzlib.result

# Turn off echo and line editing on stdin; the old attributes to restore, or
# Err if stdin isn't a terminal.
fn enter_raw() -> Result<Termios, Errno>
    match tcgetattr(@fd_stdin())
        Ok(orig) =>
            var raw: Termios = orig
            raw.c_lflag = raw.c_lflag & (0xFFFFFFFF ^ (ECHO | ICANON))
            match tcsetattr(@fd_stdin(), @raw, TcsetWhen.Now)
                Ok(_) => Ok(orig)
                Err(e) => Err(e)
        Err(e) => Err(e)
```

---

### termsession

**Module**: `ritzlib.termsession` (Linux and Harland)

What a line editor or full-screen program needs from a terminal (AGAST #4814,
lifted from rzsh). Raw mode clears `ECHO ICANON ISIG IEXTEN ICRNL IXON` on
Linux and `TTY_ECHO | TTY_ICANON | TTY_ISIG` on Harland, so Ctrl-C reaches the
program as `Key.Ctrl('c')`. `Errno` comes with the import.

| Item | Signature | Description |
|------|-----------|-------------|
| `term_enter_raw` | `fn(fd: @Fd) -> Result<TermSession, Errno>` | Raw mode; the session restores the saved attributes when dropped. `.restore()`, `.resume()`, `.is_raw()`, `.fd()` |
| `term_state_raw` | `fn(fd: @Fd) -> Result<TermState, Errno>` | The same with no drop, for a module-level owner (a global is never dropped): restore it by hand |
| `term_echo_off` | `fn(fd: @Fd) -> Result<EchoOff, Errno>` | Echo off, line editing and signal keys kept, until the guard is dropped: a passphrase prompt. `.fd()`. Err(ENOTTY) for a pipe or file |
| `term_push_key_flags` | `fn(fd: @Fd, flags: u32) -> Result<KeyFlagsPushed, Errno>` | Ask the terminal for kitty keyboard reports with `flags` (`KEYS_*`) and query which it took (the answer reaches `KeyDecoder.key_flags`); the guard pops them when dropped |
| `KeyFlagsPushed.settle` | `fn(self: @&KeyFlagsPushed, input: i32, wait_ms: i32) -> Result<KeysSettled, Errno>` | Pop the flags now, query them, and read `input` one byte at a time, discarding it, up to the terminal's answer: a report it sent under the flags (the release of the key that quit) is read here, while the input is still raw, not by the shell after the program. `KeysSettled.Answered`, `.TimedOut` (no answer within `wait_ms`) or `.Ended` (input closed); Err when the pop or a read fails. The guard pops nothing more when dropped. Only for a terminal that answered the push's query: one that never answers costs the whole wait |
| `key_reader` | `fn(fd: @Fd) -> KeyReader` | `.read_key() -> Result<Key, InputEnd>`, one byte per read. `.poll_key(wait_ms: i32) -> Result<Option<Key>, InputEnd>`: the same, but `None` when no key starts within `wait_ms` (negative: wait as long as it takes), so a loop with other work (a player's pump) polls with 0. After an incomplete sequence it waits `escape_timeout_ms` (default `ESCAPE_TIMEOUT_MS`, 25) for the rest through `timedread.read_timeout`, so a lone ESC is `Key.Escape` without the next keystroke, on Linux and Harland. `.pressed() -> Option<Result<Key, InputEnd>>`: the same keys as a poll source for `await` in an async fn ([async.runtime](#asyncruntime)), the awaiting task parked between keys so the program's other tasks run. `.take_overruns() -> u32`: input bytes the terminal dropped since the last call (Harland's console with its 16 KiB queue full; 0 on Linux), for the program to report |
| `key_decoder` | `fn() -> KeyDecoder` | The byte-at-a-time decoder: `.feed(b) -> Option<Key>` (presses and repeats; a release is None), `.feed_event(b) -> Option<KeyReport>`, `.take_held()` / `.take_held_event()` (ESC then `x` is two keys), `.pending()`, `.flush()` (what a timeout does), `.reset()`, `.key_flags() -> Option<u32>` (the terminal's answer to `query_key_flags`, None until one arrives). Reads the kitty keyboard protocol's `ESC [ code ; mods : event u` reports and the same fields on the arrow, Home, End and `~` keys |
| `Key` | enum | `Char(u32)` (UTF-8 decoded), `Ctrl(u8)` (the lower-case letter), `Enter`, `Tab`, `Backspace`, `Escape`, arrows, `Home`, `End`, `PageUp`, `PageDown`, `Insert`, `Delete`, `F(u8)`, `PasteStart` and `PasteEnd` (around a paste, after `TermOut.mark_pastes`), `Mod(Modifier)` (`Shift`, `Ctrl`, `Alt`, `Logo` on their own: CSI u only), `Unknown`; `.eq(other)` |
| `KeyReport` | struct | `key: Key`, `mods: KeyMods` (`shift`, `alt`, `ctrl`, `logo`; `.any()`), `action: KeyTransition` (`Press`, `Repeat`, `Release`). A legacy sequence is a press with no modifiers (`KeyReport.press(key)`); a terminal sends repeats and releases only after the program writes `ESC [ > flags u` with flag 2, and pops them with `ESC [ < u` |
| `term_out` | `fn() -> TermOut` | A buffer of text and sequences: `.text`, `.cursor_up/down/left/right(n)`, `.cursor_column(c)`, `.cursor_to(row, col)`, `.clear_screen`, `.clear_to_eol`, `.save_cursor`, `.restore_cursor`, `.hide_cursor`, `.show_cursor`, `.enter_alt_screen`, `.leave_alt_screen`, `.style(Style)`, `.reset_style`, `.push_key_flags(KEYS_*)`, `.pop_key_flags`, `.query_key_flags` (the kitty keyboard protocol: `KEYS_DISAMBIGUATE`, `KEYS_REPORT_EVENTS`, `KEYS_REPORT_ALTERNATES`, `KEYS_ALL_AS_ESCAPES`, `KEYS_REPORT_TEXT`), `.as_view`, `.flush(fd: @Fd) -> Result<(), Errno>` |
| `style_plain` | `fn() -> Style` | `Style { fg, bg: Color, bold, italic, underline, reverse }`; `Color.Default`, `Color.Index(n)` (256 colors) or `Color.Rgb(r, g, b)` |

```ritz
import ritzlib.termsession
import ritzlib.fd { fd_stdin, fd_stdout }
import ritzlib.result

# Echo keys as text until Ctrl-Q; the terminal is restored on every return.
fn run() -> Result<(), Errno>
    let session: TermSession = term_enter_raw(@fd_stdin())?
    var reader: KeyReader = key_reader(@fd_stdin())
    var out: TermOut = term_out()
    while true
        match reader.read_key()
            Ok(key) =>
                if key.eq(Key.Ctrl('q'))
                    return Ok(())
                if key.eq(Key.Escape)
                    out.text("<esc>")
                else
                    out.text(".")
                out.flush(@fd_stdout())?
            Err(_) => return Ok(())
```

---

### term_palette

**Module**: `ritzlib.term_palette`

The colours a terminal draws with, VS Code's Dark+, each `0xRRGGBB`:
`TERM_ANSI_16` (the ANSI colours 0..7 and their bright pairs 8..15),
`TERM_FOREGROUND` and `TERM_BACKGROUND` (a cell with no colour of its own),
`TERM_CURSOR` and `TERM_SELECTION`. It imports nothing, so a kernel can use
it: Prism's terminals and Harland's framebuffer console both draw from it.

```ritz
import ritzlib.term_palette { TERM_ANSI_16, TERM_BACKGROUND }

[[test]]
fn test_term_palette_example() -> i32
    assert TERM_ANSI_16[1] == 0xCD3131         # red
    assert TERM_ANSI_16[9] == 0xF14C4C         # its bright pair
    assert TERM_BACKGROUND == 0x1E1E1E
    0
```

### timedread

**Module**: `ritzlib.timedread` (Linux and Harland)

"Wait at most N ms for input" as one `poll(2)` on both targets (AGAST #4829).
On Harland, fd 0 is the serial console and its `POLLIN` is the kernel's timed
console read; files are always ready. The timeout is monotonic. EINTR is
retried. `Errno` comes with the import.

| Item | Signature | Description |
|------|-----------|-------------|
| `wait_readable` | `fn(fd: @Fd, timeout_ms: i32) -> Result<bool, Errno>` | `Ok(true)` once a read would not block, `Ok(false)` when the timeout passed first; `timeout_ms < 0` waits as long as it takes, `0` does not wait. An Fd that names no open file, a closed one among them, is `Err(BadF)` |
| `wait_writable` | `fn(fd: @Fd, timeout_ms: i32) -> Result<bool, Errno>` | `wait_readable` for a write: `Ok(true)` once one would not block, or would fail because the other side is gone |
| `read_timeout` | `fn(fd: @Fd, buf: Span<u8>, timeout_ms: i32) -> Result<TimedRead, Errno>` | `wait_readable`, then one read: `TimedRead.Read(n)` (0: the input ended) or `TimedRead.TimedOut` with `buf` untouched |

```ritz
import ritzlib.timedread
import ritzlib.span { span_from_ptr }
import ritzlib.fd { fd_stdin }
import ritzlib.result

# The next byte on stdin, or None if nothing came within 25 ms.
fn byte_within_25ms() -> Result<Option<u8>, Errno>
    var buf: [1]u8
    match read_timeout(@fd_stdin(), span_from_ptr<u8>(@buf[0], 1), 25)?
        TimedRead.Read(n) => if n == 1 then Ok(Some(buf[0])) else Ok(None)
        TimedRead.TimedOut => Ok(None)
```

---

### console_hold

**Module**: `ritzlib.console_hold` (Harland; `Err(NoSys)` on Linux)

A password prompt on the text console shares its terminal with the session
that asked for it. While a process has a `ConsoleHold`, only its reads return
what is typed, as raw bytes with no echo and no Ctrl-C interrupt; every other
reader waits. Input typed before the hold, or left unread by it, is dropped.
It takes an INPUT capability with `CAP_RIGHT_ASSIGN`, which authd has on the
text console. The kernel ends the hold of a process that exits.

| Item | Signature | Description |
|------|-----------|-------------|
| `console_hold` | `fn(fd: @Fd) -> Result<ConsoleHold, Errno>` | Hold the console `fd` is, until the value is dropped. `Err(Busy)` while any process holds it, `Err(Perm)` without the capability, `Err(NotTy)` for another fd |

```ritz
import ritzlib.console_hold { ConsoleHold, console_hold }
import ritzlib.errno { Errno }
import ritzlib.fd { fd_stdin }
import ritzlib.result { Result }
import ritzlib.timedread { TimedRead, read_timeout }

# The next key typed within a second, which no other program sees.
fn secret_key() -> Result<u8, Errno>
    let hold: ConsoleHold = console_hold(@fd_stdin())?
    var key: [1]u8 = [0]
    match read_timeout(@fd_stdin(), @key, 1000)?
        Read(n) => if n == 1 then Ok(key[0]) else Err(Errno.Pipe)
        TimedOut => Err(Errno.TimedOut)
```

---

### argspec

**Module**: `ritzlib.argspec`

Command-line parsing, the idiomatic way (AGAST #1448).  It replaced the
`ritzlib.args` ArgParser API, deleted in #4046.  `examples/tier2_stdlib/77_args`
exercises every function.

Arguments are `StrView`s pointing into argv (nothing is copied), the spec is a
struct holding a `Vec<ArgFlag>`, lookups return `Option`, and parse failures
come back as `Result<_, ArgError>` rather than being printed by the parser.
A lookup `name` matches an option's long name, or its short name if it is one
byte (`"count"` or `"n"`).

**Arguments**: `pub fn main(args: Span<StrView>)` already has argv as views
(LANGUAGE_SPEC §5); `args.from(1)` is the arguments after the program name.
`args_from_argv` and `args_tail`, which built those from C's `argc`/`argv`,
went with that shape of `main` (AGAST #204).

| Function | Signature | Description |
|----------|-----------|-------------|
| `args_get` | `fn(args: @Span<StrView>, i: i64) -> Option<StrView>` | Bounds-checked element |

**Spec**:

| Method | Signature | Description |
|--------|-----------|-------------|
| `argspec_new` | `fn(program: StrView, about: StrView) -> ArgSpec` | Empty spec (free: it builds one) |
| `spec.switch` | `fn(short: u8, long: StrView, help: StrView)` | Boolean option (`short` 0 / `long` `""` to omit a form) |
| `spec.option` | `fn(short: u8, long: StrView, value_name: StrView, help: StrView, default: Option<StrView>)` | Option taking a value |
| `spec.positionals` | `fn(name: StrView, help: StrView, min: i64, max: i64)` | Accept min..max positionals (`ARGS_UNLIMITED` = no max); none without this call |
| `spec.stop_at_positional` | `fn()` | The first positional ends the options: it and everything after it (`-x`, `--` too) are positionals, for a command that runs another command (getopt's leading `+`) |
| `spec.negatable` | `fn()` | Every long option gains a `--no-<long>` form that takes it back: the switch reads false, the value `None`, `values` and `count` start over; the last form on the line wins |
| `spec.find` | `fn(name: StrView) -> Option<i64>` | Index of an option |
| `spec.parse` | `fn(args: Span<StrView>) -> Result<ParsedArgs, ArgError>` | Parse |
| `spec.print_help` | `fn()` | Usage, options and arguments on stdout |
| `spec.deinit` | `fn()` | Leave the spec empty; the compiler frees its slots at scope end (AGAST #2159) |

**Result** (a `ParsedArgs` shares the spec's storage; drop it first):

| Method | Signature | Description |
|--------|-----------|-------------|
| `p.switch` | `fn(name: StrView) -> bool` | Switch given? (false for value options) |
| `p.is_set` | `fn(name: StrView) -> bool` | Option given at all? |
| `p.value` | `fn(name: StrView) -> Option<StrView>` | Given value (the last, when repeated), else default, else None |
| `p.values` | `fn(name: StrView) -> Vec<StrView>` | Every value given for a repeatable option, in order; no default, empty for a switch or unknown name |
| `p.values_of` | `fn(names: [StrView]) -> Vec<ArgValue>` | Every value of any of `names`, interleaved in command-line order; each `ArgValue { which, value }` names its option by index into `names` |
| `p.chosen` | `fn(name: StrView) -> Option<bool>` | Which form came last: `Some(true)` the option, `Some(false)` its `--no-` form (a `negatable` spec), `None` when neither was given |
| `p.count` | `fn(name: StrView) -> i64` | How many times the option was given (`-vvv` is 3); 0 for an unknown name |
| `p.int` | `fn(name: StrView) -> Result<i64, ArgError>` | `p.value(name)` as an i64 |
| `p.positional` | `fn(i: i64) -> Option<StrView>` | i-th positional |
| `p.positionals` | `fn() -> Span<StrView>` | All positionals |
| `p.deinit` | `fn()` | Leave the result empty; the compiler frees its Vecs at scope end (AGAST #2159) |

**Errors**: `ArgError` is a struct `{ kind: ArgErrorKind, text: StrView, limit: i64 }`
with kinds `UnknownOption`, `MissingValue`, `UnexpectedValue`,
`MissingPositional`, `TooManyPositionals`, `NotANumber` and `NotSet`.
`spec.error_print(e)` writes `"<program>: <message>"` to stderr;
`spec.usage_error(e)` writes the same line and returns 1, the exit status of a
program that was called wrongly.
`arg_parse_i64(s: StrView) -> Result<i64, ArgError>` is the strict decimal
parser `p.int` uses (sign, digits, range-checked).

**Example**:
```ritz
import ritzlib.io
import ritzlib.option
import ritzlib.result
import ritzlib.strview
import ritzlib.span
import ritzlib.gvec
import ritzlib.argspec

fn run(p: ParsedArgs) -> i32
    var parsed = p
    if parsed.switch("verbose")
        prints("verbose\n")
    let count: i64 = match parsed.int("count")
        Ok(n) => n
        Err(e) => -1
    count as i32

pub fn main(args: Span<StrView>) -> i32
    var spec = argspec_new("myprogram", "Description")
    spec.switch('v', "verbose", "Enable verbose output")
    spec.option('n', "count", "NUM", "Number of items", Some("10"))
    spec.positionals("FILE", "Input file(s)", 0, ARGS_UNLIMITED)
    let status: i32 = match spec.parse(args.from(1))
        Ok(p) => run(p)
        Err(e) => spec.usage_error(@e)
    status
```

ritz1 compiles this module: `77_args` and the tier2 examples ported to it in
#1490 build and pass under ritz1_bootstrap and ritz1.

---

### os.env

**Module**: `ritzlib.os.env`

Environment variable access from any function, whatever `main`'s signature.
The first call reads the envp `_start` stored, or `/proc/self/environ` when
that pointer is null, and caches it. Every key and value is a zero-copy
`StrView` into that cache. On Harland the list starts with `TMPDIR`
(`/tmp` unless the spawn gave another); a spawn's other entries follow, and `env_get` returns the first match.

| Function | Signature | Description |
|----------|-----------|-------------|
| `env_get` | `fn(name: StrView) -> Option<StrView>` | Value of `name`, or `None` if unset |
| `env_get_p` | `fn(name: *StrView) -> Option<StrView>` | `env_get` taking the name by pointer |
| `env_get_or` | `fn(name: StrView, default: StrView) -> StrView` | Value of `name`, or `default` |
| `env_iter` | `fn() -> Span<StrView>` | Every `"KEY=VALUE"` entry, in order |

A get-or-die `env_must` helper deliberately does *not* live here: S-ERR-3 says
a library returns its failure to the caller, so only a program decides to
exit. A program that wants one writes it on top of `env_get` (see
`examples/tier4_applications/41_osenv`).

**Example**:
```ritz
import ritzlib.sys
import ritzlib.io
import ritzlib.option
import ritzlib.strview
import ritzlib.span
import ritzlib.os.env

fn show(o: Option<StrView>) -> i32
    match o
        Some(v) => prints(v)
        None => prints("(unset)")
    prints("\n")
    0

fn main() -> i32
    show(env_get("HOME"))
    let port: StrView = env_get_or("PORT", "8080")
    prints(port)
    prints("\n")
    let entries: Span<StrView> = env_iter()
    print("{entries.len} variables\n")
    0
```

There is no raw `**u8` envp accessor. To run a child with the current
environment, use `ritzlib.process`: `spawn`, or `exec_prepare` then `run` in a
forked child (AGAST #4648).


### os.user

**Module**: `ritzlib.os.user` (Linux and Harland, AGAST #4959)

| Function | Signature | Description |
|----------|-----------|-------------|
| `user_id` | `fn() -> u32` | This process's real user id: getuid(2) on Linux; 0 on Harland, which has no users |

### os.power

**Module**: `ritzlib.os.power` (Harland; refused on Linux)

| Function | Signature | Description |
|----------|-----------|-------------|
| `poweroff` | `fn() -> Errno` | Commit pending changes and request ACPI S5. Returns only on failure, including `Perm` without POWER and `NoSys` on Linux. |
| `reboot` | `fn() -> Errno` | Restart the machine: Harland's kernel saves what waits for the disk, wipes its cipher keys and resets. Returns only when it did not: `Perm` without the POWER capability (init, and the sessions of accounts granted `power`, hold it); `NoSys` on Linux, whose programs do not restart their host |

### os.uname

**Module**: `ritzlib.os.uname` (Linux)

uname(2) as a typed record. Each accessor returns a view of its field up to
the NUL; the views borrow the `Utsname`, which must outlive them. Harland
publishes the same facts as text (`/sys/boot/version`, `/etc/hostname`).

| Item | Signature | Description |
|------|-----------|-------------|
| `uname` | `fn() -> Result<Utsname, Errno>` | The running kernel's names (uname(2)) |
| `Utsname.sysname` | `fn(self: @Utsname) -> StrView` | The kernel's name: `Linux` |
| `Utsname.nodename` | `fn(self: @Utsname) -> StrView` | This host's node name |
| `Utsname.release` | `fn(self: @Utsname) -> StrView` | The kernel release |
| `Utsname.version` | `fn(self: @Utsname) -> StrView` | The kernel's build version |
| `Utsname.machine` | `fn(self: @Utsname) -> StrView` | The hardware name: `x86_64` |
| `Utsname.domainname` | `fn(self: @Utsname) -> StrView` | The NIS domain name |

```ritz
import ritzlib.os.uname { uname }

fn main() -> i32
    match uname()
        Ok(u) =>
            print("{u.sysname()} {u.release()}\n")
            0
        Err(e) =>
            eprint("uname: {e.message()}\n")
            1
```

---

## Mathematics

### math.bits

**Module**: `ritzlib.math.bits`

The IEEE-754 double primitives the elementary functions build on: read and
write a double's bits, classify it, copy a sign, scale by a power of two, and
the hardware square root (`sqrtsd`, correctly rounded). Nothing here calls
libm.

| Function | Signature | Description |
|----------|-----------|-------------|
| `f64_to_bits` | `fn(x: f64) -> u64` | The IEEE-754 bit pattern |
| `bits_to_f64` | `fn(bits: u64) -> f64` | The double with that pattern |
| `f32_to_bits` | `fn(x: f32) -> u32` | The single's IEEE-754 bit pattern |
| `bits_to_f32` | `fn(bits: u32) -> f32` | The single with that pattern |
| `is_nan` / `is_inf` / `is_finite` | `fn(x: f64) -> bool` | Classification |
| `signbit` | `fn(x: f64) -> bool` | True for negative zero too |
| `copysign` | `fn(x: f64, sign_src: f64) -> f64` | Magnitude of `x`, sign of `sign_src` |
| `scalbn` | `fn(x: f64, n: i64) -> f64` | `x * 2^n`, one rounding in the subnormal range |
| `sqrt` | `fn(x: f64) -> f64` | The square root; -0 gives -0, negatives give NaN |
| `high_word` / `low_word` | `fn(x: f64) -> i32` / `-> u32` | The two halves of the pattern |
| `with_high_word` | `fn(x: f64, word: u32) -> f64` | `x` with its high 32 bits replaced |
| `high_part` | `fn(x: f64) -> f64` | `x` with its low 32 bits cleared |

```ritz
import ritzlib.math.bits { f64_to_bits, sqrt }

fn main() -> i32
    if f64_to_bits(1.0) == 0x3FF0000000000000 and sqrt(4.0) == 2.0
        0
    else
        1
```

### math.f32

**Module**: `ritzlib.math.f32`

The single-precision helpers layout math needs. The roundings are the float
methods `x.trunc()`, `x.floor()`, `x.ceil()` and `x.round()`
([LANGUAGE_SPEC §7.11](LANGUAGE_SPEC.md#711-float-methods)) under a function's
name, so they are exact for every `f32`: NaN and the infinities pass through, a
zero keeps its sign (`ceil_f32(-0.5)` is `-0.0`), and a value of magnitude 2^23
or more is already an integer and comes back unchanged. `min_f32` and `max_f32` are IEEE
754 `minimumNumber` / `maximumNumber`: one NaN operand is ignored, and `-0.0`
orders below `+0.0`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `trunc_f32` / `floor_f32` / `ceil_f32` | `fn(x: f32) -> f32` | Round toward zero, down, up |
| `round_f32` | `fn(x: f32) -> f32` | Nearest integer, ties away from zero |
| `min_f32` / `max_f32` | `fn(a: f32, b: f32) -> f32` | The smaller / larger; NaN only when both are |
| `clamp_f32` | `fn(x: f32, lo: f32, hi: f32) -> f32` | `x` limited to `[lo, hi]`; `lo` wins when `lo > hi`; a NaN bound is no bound |

```ritz
import ritzlib.math.f32 { clamp_f32, floor_f32, round_f32 }

fn main() -> i32
    let width: f32 = clamp_f32(640.0, 120.0, 480.0)
    if width == 480.0 and floor_f32(-2.5) == -3.0 and round_f32(2.5) == 3.0
        0
    else
        1
```

### math.f64

**Module**: `ritzlib.math.f64`

`min_f64` and `max_f64`, with math.f32's IEEE 754 `minimumNumber` /
`maximumNumber` rules: one NaN operand is ignored, and `-0.0` orders below
`+0.0`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `min_f64` / `max_f64` | `fn(a: f64, b: f64) -> f64` | The smaller / larger; NaN only when both are |

```ritz
import ritzlib.math.f64 { max_f64 }

# The share of a light a surface facing it at `cosine` receives.
fn received(cosine: f64) -> f64
    max_f64(cosine, 0.0)

fn main() -> i32
    if received(-0.5) == 0.0 and received(0.75) == 0.75 then 0 else 1
```

### math.exp

**Module**: `ritzlib.math.exp`

The exponential and logarithm family for `f64`, ported from fdlibm / FreeBSD
msun and accurate to within one unit in the last place: `exp`, `exp2`,
`expm1`, `log`, `log2`, `log10` and `log1p`. Special values follow IEEE-754
and C Annex F: `exp(-inf)` is `+0`, `log(+0)` is `-inf`, and `log` of a
negative is NaN. `pow` is its own module.

| Function | Signature | Description |
|----------|-----------|-------------|
| `exp` | `fn(x: f64) -> f64` | `e^x` |
| `exp2` | `fn(x: f64) -> f64` | `2^x` |
| `expm1` | `fn(x: f64) -> f64` | `e^x - 1`, accurate for small `x` |
| `log` | `fn(x: f64) -> f64` | Natural logarithm |
| `log2` | `fn(x: f64) -> f64` | Base-2 logarithm |
| `log10` | `fn(x: f64) -> f64` | Base-10 logarithm |
| `log1p` | `fn(x: f64) -> f64` | `log(1 + x)`, accurate for small `x` |

```ritz
import ritzlib.math.exp { exp, log }

fn main() -> i32
    let e: f64 = exp(1.0)
    let l: f64 = log(e)
    if l > 0.999 and l < 1.001
        0
    else
        1
```

### math.pow

**Module**: `ritzlib.math.pow`

`pow(x, y)` = x^y, ported from fdlibm's `e_pow.c` and accurate to within one
unit in the last place. It has the whole special-case table: any x to the 0
is 1, 1 to any y is 1, a negative base with an odd integer exponent is
negative (and with a non-integer exponent is NaN), and the infinities follow
C Annex F. A half-integer exponent uses the hardware `sqrt`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `pow` | `fn(x: f64, y: f64) -> f64` | `x^y` |

```ritz
import ritzlib.math.pow { pow }

fn main() -> i32
    if pow(2.0, 10.0) == 1024.0 and pow(-2.0, 3.0) == -8.0
        0
    else
        1
```

### math.trig

**Module**: `ritzlib.math.trig`

Sine, cosine, tangent and their inverses for `f64`, ported from musl/FreeBSD
msun and accurate to within one unit in the last place over the whole range.
Arguments far beyond `2^20` are reduced with the Payne-Hanek method, so
`sin(1e300)` is as accurate as `sin(1.0)`; the reduction and the kernels are
private. Special values follow IEEE-754 and C Annex F: `sin(+-inf)` is NaN,
`atan(+-inf)` is `+-pi/2`, and `atan2` applies its signed-zero quadrant table.

| Function | Signature | Description |
|----------|-----------|-------------|
| `sin` | `fn(x: f64) -> f64` | Sine, in radians |
| `cos` | `fn(x: f64) -> f64` | Cosine, in radians |
| `tan` | `fn(x: f64) -> f64` | Tangent, in radians |
| `asin` | `fn(x: f64) -> f64` | Arc sine in `[-pi/2, pi/2]`; NaN outside `[-1, 1]` |
| `acos` | `fn(x: f64) -> f64` | Arc cosine in `[0, pi]`; NaN outside `[-1, 1]` |
| `atan` | `fn(x: f64) -> f64` | Arc tangent in `[-pi/2, pi/2]` |
| `atan2` | `fn(y: f64, x: f64) -> f64` | Angle of `(x, y)` in `[-pi, pi]`, with the signed-zero quadrants |

```ritz
import ritzlib.math.trig { atan2, sin }

fn main() -> i32
    if sin(0.0) == 0.0 and atan2(0.0, 1.0) == 0.0
        0
    else
        1
```

### math.hyperbolic

**Module**: `ritzlib.math.hyperbolic`

The hyperbolic functions for `f64`, ported from musl/FreeBSD msun and within
one unit in the last place: `sinh`, `cosh`, `tanh`, `asinh`, `acosh` and
`atanh`. They build on `ritzlib.math.exp` and `ritzlib.math.bits`. Special
values: `tanh(+-inf)` is `+-1`, `atanh(+-1)` is `+-inf`, and `acosh(x)` is
NaN for `x < 1`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `sinh` | `fn(x: f64) -> f64` | Hyperbolic sine |
| `cosh` | `fn(x: f64) -> f64` | Hyperbolic cosine |
| `tanh` | `fn(x: f64) -> f64` | Hyperbolic tangent |
| `asinh` | `fn(x: f64) -> f64` | Inverse hyperbolic sine |
| `acosh` | `fn(x: f64) -> f64` | Inverse hyperbolic cosine; NaN for `x < 1` |
| `atanh` | `fn(x: f64) -> f64` | Inverse hyperbolic tangent; `+-inf` at `+-1`, NaN beyond |

```ritz
import ritzlib.math.hyperbolic { cosh, tanh }

fn main() -> i32
    if cosh(0.0) == 1.0 and tanh(0.0) == 0.0
        0
    else
        1
```

---

## Utilities

### timer

**Module**: `ritzlib.timer` (Linux and Harland)

High-precision timing with nanosecond resolution. On Harland (syscall 94,
AGAST #4959) the monotonic clocks are the TSC since boot, and CLOCK_REALTIME
is the wall clock the CMOS RTC set at boot (AGAST #5172).

**Clock Types**: `CLOCK_REALTIME`, `CLOCK_MONOTONIC`, `CLOCK_PROCESS_CPUTIME_ID`, `CLOCK_THREAD_CPUTIME_ID`

```ritz
struct Timespec
    tv_sec: i64
    tv_nsec: i64

struct Timer
    start: Timespec
    end: Timespec

struct Stopwatch
    total_ns: i64
    count: i64
    running: i32
    start_ns: i64
```

**Time Functions**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `clock_gettime` | `fn(clock_id: i32) -> Result<Timespec, Errno>` | The time on `clock_id`; `Err(Inval)` for a clock the kernel doesn't have |
| `clock_set_realtime` | `fn(unix_ns: u64) -> Result<(), Errno>` | Harland: set CLOCK_REALTIME to `unix_ns` (needs `CAP_TYPE_CLOCK`); `Err(Perm)` without it |
| `now_nanos` | `fn() -> i64` | Current time in nanoseconds |
| `now_micros` | `fn() -> i64` | Current time in microseconds |
| `now_millis` | `fn() -> i64` | Current time in milliseconds |

**Timer**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `timer_new` | `fn() -> Timer` | A Timer with zero start and end (was `t.init()`) |

| Method | Signature | Description |
|--------|-----------|-------------|
| `t.start()` | `fn() -> Result<(), Errno>` | Start timer |
| `t.stop()` | `fn() -> Result<(), Errno>` | Stop timer |
| `t.elapsed_nanos()` | `fn() -> i64` | Get elapsed ns |
| `t.elapsed_micros()` | `fn() -> i64` | Get elapsed us |
| `t.elapsed_millis()` | `fn() -> i64` | Get elapsed ms |
| `t.elapsed_secs_x1000()` | `fn() -> i64` | Elapsed seconds x1000 (3 decimal places), truncated: the same value as `elapsed_millis()` |
| `t.print()` | `fn()` | Print human-readable |

**Stopwatch** (cumulative timing):

| Function | Signature | Description |
|----------|-----------|-------------|
| `stopwatch_new` | `fn() -> Stopwatch` | Stopped, nothing timed (was `sw.init()`) |

| Method | Signature | Description |
|--------|-----------|-------------|
| `sw.start()` | `fn() -> bool` | Start (false if already running) |
| `sw.stop()` | `fn() -> bool` | Stop (false if not running) |
| `sw.reset()` | `fn()` | Reset |
| `sw.total_nanos()` | `fn() -> i64` | Total ns |
| `sw.avg_nanos()` | `fn() -> i64` | Average ns |
| `sw.count()` | `fn() -> i64` | Number of samples |
| `sw.print()` | `fn()` | Print stats |

---

### instant

**Module**: `ritzlib.instant` (Linux and Harland)

A reading of `CLOCK_MONOTONIC`: nanoseconds since an origin the program never
sees, so a wall-clock change cannot move it. Linux reads the kernel's clock
and Harland its clock syscall's (the TSC since boot).
[time](#time) re-exports it for a program that already imports that.

| Method | Signature | Description |
|--------|-----------|-------------|
| `Instant.now()` | `fn() -> Instant` | The clock now (a static constructor) |
| `i.elapsed()` | `fn() -> Duration` | The time from `i` to now |
| `i.duration_since(earlier)` | `fn(earlier: Instant) -> Option<Duration>` | The time from `earlier` to `i`; `None` when `earlier` is later |
| `i.checked_add(d)` | `fn(d: Duration) -> Option<Instant>` | `i + d`; `None` when it leaves the clock's range |
| `i.saturating_add(d)` | `fn(d: Duration) -> Instant` | `i + d`, stopping at the latest instant there is (the earliest, for a negative `d`) when the sum leaves the clock's range |
| `i.checked_sub(d)` | `fn(d: Duration) -> Option<Instant>` | `i - d`; `None` when it leaves the clock's range |
| `a.compare(@b)` | `fn(other: @Instant) -> Ordering` | The total order (`Ord`) |

```ritz
import ritzlib.instant
import ritzlib.time { Duration, duration_ms, sleep }

# How long a 10 ms sleep actually took on the monotonic clock.
fn measure() -> Duration
    let start: Instant = Instant.now()
    sleep(duration_ms(10))
    start.elapsed()
```

`CpuInstant` reads the calling thread's CPU clock, `CLOCK_THREAD_CPUTIME_ID`,
instead: time spent blocked, asleep or waiting for a CPU does not count, nor,
on Harland, time a hypervisor kept its virtual CPU off a real one (KVM's
steal time; Linux leaves it out with paravirtual steal accounting). A busy
host stretches what an
`Instant` measures but not this, so it is the clock for a budget on the cost
of work, such as a test's.

| Method | Signature | Description |
|--------|-----------|-------------|
| `CpuInstant.now()` | `fn() -> CpuInstant` | The thread's CPU time now |
| `c.elapsed()` | `fn() -> Duration` | The CPU time the thread has used since `c` |
| `a.compare(@b)` | `fn(other: @CpuInstant) -> Ordering` | The total order (`Ord`) |

```ritz
import ritzlib.instant
import ritzlib.time { Duration }

# The CPU time `n` additions take, however busy the host is.
fn cost_of_sums(n: i64) -> Duration
    let start: CpuInstant = CpuInstant.now()
    var total: i64 = 0
    for i in 0..n
        total = total +% i
    start.elapsed()
```

---

### time

**Module**: `ritzlib.time`

`Duration`, `sleep` and the wall clock (AGAST #4637), so a program never
builds a nanosleep timespec array by hand. Harland has `Duration` and
`sleep` (its nanosleep, 93, AGAST #4959), and `now` is the wall clock its
CMOS RTC set at boot (AGAST #5172). For elapsed-time measurement use
[instant](#instant), the monotonic clock: the wall clock can jump.

| Function | Signature | Description |
|----------|-----------|-------------|
| `duration_ns` / `duration_us` / `duration_ms` / `duration_secs` | `fn(n: i64) -> Duration` | A Duration (held as nanoseconds) |
| `sleep` | `fn(d: Duration)` | Block at least `d`; a signal doesn't cut it short; `<= 0` returns at once |
| `sleep_ms` | `fn(ms: i64)` | `sleep(duration_ms(ms))` |
| `now` | `fn() -> Timeval` | Wall clock: `tv_sec`, `tv_usec` since the Unix epoch |
| `now_unix_secs` | `fn() -> u64` | `now()` in whole seconds; 0 before the epoch |
| `now_unix_ms` | `fn() -> i64` | `now()` in milliseconds |
| `now_unix_ns` | `fn() -> i64` | `now()` in nanoseconds |

| Method | Signature | Description |
|--------|-----------|-------------|
| `d.as_nanos()` / `as_micros()` / `as_millis()` / `as_secs()` | `fn() -> i64` | Converted, truncating toward zero |
| `d.as_secs_f64()` | `fn() -> f64` | The same as seconds, as an f64 |
| `d.checked_add(other)` / `checked_sub(other)` | `fn(other: Duration) -> Option<Duration>` | The sum / difference; `None` on overflow |
| `d.checked_mul(n)` | `fn(n: i64) -> Option<Duration>` | The product; `None` on overflow |

`Duration`'s `Display` writes the largest whole unit, up to three fraction
digits with trailing zeros trimmed: `1.5s`, `250ms`, `42ns`, `-1.5s`.

```ritz
import ritzlib.time

# Poll `ready` every 10 ms for up to `limit`; whether it became ready.
fn wait_until(ready: fn() -> bool, limit: Duration) -> bool
    var waited: i64 = 0
    while waited < limit.as_millis()
        if ready()
            return true
        sleep_ms(10)
        waited += 10
    ready()
```

---

### datetime

**Module**: `ritzlib.datetime`

Civil time with no time zone. `days_from_civil` and `civil_from_days` are
Hinnant's proleptic-Gregorian conversions over the range JavaScript's `Date`
covers (+/-100,000,000 days around 1970-01-01, astronomical year numbering so
year 0 is 1 BC); out-of-range input is a `Result`, never a wrapped value.
`UtcDateTime` converts to and from Unix seconds, reports a weekday and an ISO
8601 week, and formats; `UtcOffset` is a fixed offset, `-14:00..=+14:00`,
with no time-zone database. Text forms are RFC 3339 / ISO 8601 extended, the
RFC 9110 HTTP-date (IMF-fixdate and the two obsolete forms recipients must
accept), and git's raw and `--date=default` forms.

Nothing here reads a clock: `ritzlib.time`'s `now` supplies the instant.

```ritz
import ritzlib.datetime
import ritzlib.string

# The RFC 3339 text of a Unix second, in `offset`.
fn stamp(seconds: i64, offset: UtcOffset) -> Result<String, DateTimeError>
    let utc: UtcDateTime = UtcDateTime.from_unix(UnixTime { seconds: seconds, nanos: 0 })?
    utc.to_rfc3339(offset)

fn main() -> i32
    let offset: UtcOffset = match UtcOffset.from_parts(1, 30, OffsetSign.Plus)
        Ok(o) => o
        Err(_) => return 1
    match stamp(1700000000, offset)
        Ok(text) =>
            if text.as_view().eq("2023-11-14T23:43:20+01:30")
                return 0
        Err(_) => pass
    1
```

| Function | Signature | Description |
|----------|-----------|-------------|
| `is_leap_year` | `fn(year: i64) -> bool` | Proleptic Gregorian leap year, including year 0 and negatives |
| `days_from_civil` | `fn(year, month, day: i64) -> Result<i64, DateTimeError>` | Days from 1970-01-01; the first bad field is named |
| `civil_from_days` | `fn(days: i64) -> Result<CivilDate, DateTimeError>` | The date `days` from the epoch |
| `parse_rfc3339` | `fn(text: StrView) -> Result<UtcDateTime, DateTimeError>` | RFC 3339 / ISO 8601 extended, normalized to UTC |
| `parse_http_date` | `fn(text: StrView) -> Result<UtcDateTime, DateTimeError>` | IMF-fixdate, RFC 850 or asctime; all name UTC |
| `parse_git_date` | `fn(text: StrView) -> Result<GitDate, DateTimeError>` | git raw `<secs> <+hhmm>` or `--date=default` |

| Method | Signature | Description |
|--------|-----------|-------------|
| `UtcDateTime.from_unix(t)` | `fn(t: UnixTime) -> Result<UtcDateTime, DateTimeError>` | The UTC timestamp of an instant |
| `UtcDateTime.from_civil(date, time)` | `fn(date: CivilDate, time: ClockTime) -> Result<UtcDateTime, DateTimeError>` | A UTC timestamp from a civil date and time of day |
| `UtcOffset.zero()` | `fn() -> UtcOffset` | UTC itself |
| `UtcOffset.from_seconds(s)` | `fn(seconds: i64) -> Result<UtcOffset, DateTimeError>` | A fixed offset, `Err` past +/-14:00 |
| `UtcOffset.from_parts(h, m, sign)` | `fn(hours, minutes: i64, sign: OffsetSign) -> Result<UtcOffset, DateTimeError>` | An offset from `+hh:mm` fields |
| `t.to_unix()` | `fn() -> Result<UnixTime, DateTimeError>` | The instant the fields name |
| `t.weekday()` | `fn() -> Result<Weekday, DateTimeError>` | Monday-first; `w.short_name()` / `long_name()` give text |
| `t.iso_week()` | `fn() -> Result<IsoWeek, DateTimeError>` | ISO 8601 week-numbering year and week |
| `t.to_rfc3339(offset)` | `fn(offset: UtcOffset) -> Result<String, DateTimeError>` | `YYYY-MM-DDTHH:MM:SS[.nnnnnnnnn](Z\|+hh:mm)` |
| `t.to_imf_fixdate()` | `fn() -> Result<String, DateTimeError>` | `Www, DD Mon YYYY HH:MM:SS GMT` |
| `t.to_git_raw(offset)` / `t.to_git_default(offset)` | `fn(offset: UtcOffset) -> Result<String, DateTimeError>` | git's raw and `--date=default` forms |
| `o.as_seconds()` | `fn() -> i64` | The offset, positive east of Greenwich |
| `e.describe()` | `fn() -> String` | One line for a `DateTimeError` |

`DateTimeError` names each failure: `MonthOutOfRange`/`DayOutOfRange`/… carry
the value, `BadField(field, text)` names the field a parse failed on, and
`TooShort`/`TrailingText` cover a text of the wrong length.

---

### tz

**Module**: `ritzlib.tz`

IANA time zones: which offset from UTC was in effect at an instant, what the
zone called it, and which instant a wall-clock reading names.
`TimeZone.load` reads `/usr/share/zoneinfo/<name>` (`/share/zoneinfo/<name>`
on Harland) with the name confined to that directory (an absolute name, a `..` component or a symlink that leads
out is refused), `TimeZone.local` reads `$TZ` and then `/etc/localtime`, and
`TimeZone.utc` is fixed at zero. TZif v1, v2 and v3 files are parsed with
every count and index bounded by the file, so a hostile file is an `Err`;
past the last transition the v2/v3 footer's POSIX rules decide.
`TimeZone.from_posix` takes a `$TZ` string such as
`EST5EDT,M3.2.0,M11.1.0` on its own.

`offset_at` gives an `Offset` (seconds, abbreviation, DST flag).
`resolve_local` turns a wall reading back into an instant: `Unique`,
`Ambiguous` with both instants (Python's `fold`), or `Nonexistent` for a time
the clocks skipped. Harland's userland image ships the data at
`/share/zoneinfo` with `/etc/localtime`, so `load` and `local` work
there too; the confinement check uses a lexical gate and the opened file's
stat rather than `/proc`, which Harland lacks.

```ritz
import ritzlib.datetime
import ritzlib.tz

fn main() -> i32
    let zone: TimeZone = match TimeZone.from_posix("EST5EDT,M3.2.0,M11.1.0")
        Ok(z) => z
        Err(_) => return 1
    let offset: Offset = zone.offset_at(UnixTime { seconds: 1700000000, nanos: 0 })
    if offset.as_seconds() != -18000
        return 1
    if not offset.abbreviation().eq("EST")
        return 1
    0
```

| Function / method | Signature | Description |
|-------------------|-----------|-------------|
| `TimeZone.utc()` | `fn() -> TimeZone` | Fixed at offset 0, abbreviation `UTC` |
| `TimeZone.from_posix(text)` | `fn(text: StrView) -> Result<TimeZone, TzError>` | A POSIX TZ string, e.g. `EST5EDT,M3.2.0,M11.1.0` |
| `TimeZone.load(name)` | `fn(name: StrView) -> Result<TimeZone, TzError>` | `<name>` in the system's zoneinfo directory, confined |
| `TimeZone.load_in(dir, name)` | `fn(dir: StrView, name: StrView) -> Result<TimeZone, TzError>` | The same under `dir` |
| `TimeZone.load_file(path)` | `fn(path: StrView) -> Result<TimeZone, TzError>` | A trusted path such as `/etc/localtime` |
| `TimeZone.from_tz(text)` | `fn(text: StrView) -> Result<TimeZone, TzError>` | A `$TZ` value: `:name`, path, POSIX string or zone name |
| `TimeZone.local()` | `fn() -> Result<TimeZone, TzError>` | `$TZ`, else `/etc/localtime` |
| `TimeZone.parse(data)` | `fn(data: StrView) -> Result<TimeZone, TzError>` | An in-memory TZif file |
| `z.offset_at(t)` | `fn(t: UnixTime) -> Offset` | Offset, abbreviation and DST flag at `t` |
| `z.resolve_local(local)` | `fn(local: UnixTime) -> LocalResolution` | The instant(s) a wall reading names |
| `o.as_seconds()` | `fn() -> i64` | Seconds east of UTC |
| `o.is_dst()` | `fn() -> bool` | True under daylight saving time |
| `o.abbreviation()` | `fn() -> StrView` | The zone's name; views the `TimeZone` |
| `e.describe()` | `fn() -> String` | One line for a `TzError` |

`TzError` names each failure: an invalid or escaping name, an unreadable
file, a bad magic, version, count, type or abbreviation, an unsorted
transition, a malformed footer, and `BadPosix(PosixError)` for a TZ string.

---

### json

**Module**: `ritzlib.json`

JSON parsing and serialization. A document is a `Json`, an enum that owns its
parts and frees itself when its binding ends: there is nothing to free by hand.

```ritz
import ritzlib.json
import ritzlib.option
import ritzlib.result
import ritzlib.strview

fn port_of(input: StrView) -> i64
    match json_parse(input)
        Ok(root) =>
            match root.get_field("port")
                Some(v) =>
                    let r: @Json = v
                    match r.get_number()
                        Some(n) => n
                        None => 0 - 1
                None => 0 - 1
        Err(err) => 0 - 2    # err.kind, err.pos, err.message()
```

```text
enum Json
    Null
    Bool(bool)
    Number(i64)
    Str(String)
    Array(Vec<Json>)
    Object(Vec<JsonMember>)       # members in document order

struct JsonMember               # one "key": value pair
    key: String
    value: Json

enum JsonErrorKind
    UnexpectedChar, UnterminatedString, ExpectedColon, ExpectedBracket,
    ExpectedBrace, OutOfMemory, InvalidEscape, ControlChar,
    TooDeep,                    # more than MAX_JSON_DEPTH (256) open
    TrailingInput               # json_parse_whole: more than space after the value

struct JsonError
    kind: JsonErrorKind
    pos: i64                    # byte offset of the error in the input
```

**Parsing**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `json_parse` | `fn(input: StrView) -> Result<Json, JsonError>` | Parse the first JSON value in `input`; trailing input is ignored; `Err` with kind `TooDeep` past `MAX_JSON_DEPTH` nested arrays and objects |
| `json_parse_whole` | `fn(input: StrView) -> Result<Json, JsonError>` | Parse `input` as one JSON value, for text from outside: `Err` with kind `TrailingInput` when more than space follows it; otherwise as `json_parse` |

| Method | Signature | Description |
|--------|-----------|-------------|
| `err.message()` | `fn() -> StrView` | Text of the error kind; `impl Display for JsonError` prints it |

Error kinds: `UnterminatedString` (input ends inside a string),
`ExpectedColon` (key without `:`), `ExpectedBracket` / `ExpectedBrace` (array
or object without its closer), `InvalidEscape` and `ControlChar` (below),
`UnexpectedChar` for anything else, including empty input. A failed parse
frees what it had built.

Numbers are `i64`: the integer part, truncated toward zero and saturated at the
`i64` bounds; fraction digits are consumed and dropped.

Strings are decoded to UTF-8: `\n \t \r \b \f \/ \" \\` and `\uXXXX`, with a
surrogate pair combined into one 4-byte sequence. Bad hex digits, a short
`\u`, a surrogate without its other half, or any other escape (`\q`, `\x41`)
fail with `InvalidEscape` at the escape's backslash. `\u0000` is kept, in a
value and in an object key (keys are length-checked Strings, so `"a\u0000b"`
is not `"a"`). A raw control character (U+0000-U+001F) inside a string fails
with `ControlChar` at that byte: RFC 8259 requires them escaped. Tabs and
newlines between tokens are whitespace and stay legal.

**Building**: `Json.object()` is an object with no members, to fill with
`set_field`; `Json.text(s)` is a string value owning a copy of `s`. The
other values are their variants: `Json.Number(n)`, `Json.Bool(b)`,
`Json.Array(xs)`, `Json.Null`.

**Value Access** (lookups borrow from the document; a missing field, an
out-of-range index and a value of another kind are all `None`):

| Method | Signature | Description |
|--------|-----------|-------------|
| `v.get_field(key)` | `fn(key: StrView) -> Option<@Json>` | Object member; first of any duplicates |
| `v.set_field(key, value)` | `fn(key: StrView, value: Json) -> bool` | On `@&Json`: replace the member's value, or add one at the end; `false` (and no change) when `v` is not an object |
| `v.get_index(idx)` | `fn(idx: i64) -> Option<@Json>` | Array element |
| `v.get_string()` | `fn() -> Option<StrView>` | String value, borrowed from `v` |
| `v.string_field(key)` | `fn(key: StrView) -> Option<StrView>` | The string value of member `key`, borrowed; `None` when `v` is not an object, has no `key`, or it is not a string |
| `v.get_number()` | `fn() -> Option<i64>` | Number value |
| `v.number_field(key)` | `fn(key: StrView) -> Option<i64>` | The number value of member `key`; `None` when `v` is not an object, has no `key`, or it is not a number |
| `v.get_bool()` | `fn() -> Option<bool>` | Bool value |
| `v.is_null()` | `fn() -> bool` | Is `Null` |
| `v.is_array()` | `fn() -> bool` | Is an `Array`, empty or not |
| `v.is_object()` | `fn() -> bool` | Is an `Object`, empty or not |
| `v.items()` | `fn() -> Span<Json>` | Array elements; empty for any other value |
| `v.members()` | `fn() -> Span<JsonMember>` | Object members in order; empty for any other value |
| `v.array_len()` / `v.object_len()` | `fn() -> i64` | Element / member count; 0 for another kind |
| `v.clone()` | `fn() -> Json` | A deep copy, owned apart from `v` |

To take a value apart, `match *v` on `Array(xs)` / `Object(ms)`.

**Serialization**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `json_emit_bytes` | `fn(s: Span<u8>, buf: @&Vec<u8>)` | Emit `s[0..len)` as a string; control characters as `\b \f \n \r \t` or `\u00XX` |
| `json_emit_string` | `fn(s: StrView, buf: @&Vec<u8>)` | `json_emit_bytes` of a StrView |

| Method | Signature | Description |
|--------|-----------|-------------|
| `v.emit(buf)` | `fn(buf: @&Vec<u8>)` | Append the JSON text to buffer |
| `v.to_string()` | `fn() -> String` | JSON text; the caller owns it, and its `Drop` impl frees it at scope end |

---

### toml

**Module**: `ritzlib.toml`

TOML 1.0 parsing and deterministic writing. A document is a `TomlDocument`
whose `TomlValue` enum owns its parts and frees itself when its binding ends:
there is nothing to free by hand.

```ritz
import ritzlib.result
import ritzlib.string { String, string_new }
import ritzlib.strview
import ritzlib.toml

# The canonical TOML text of a known-good document.
fn canonical() -> String
    let doc: TomlDocument = match toml_parse("name = \"ritz\"\ncount = 3\n")
        Ok(d) => d
        Err(_) => return string_new()
    var out: String = string_new()
    match toml_write(@doc, @&out)
        Ok(_) => pass
        Err(_) =>
            out.clear()
    out
```

```text
struct TomlDocument
    entries: Vec<TomlEntry>       # the top-level table, in document order

struct TomlEntry                  # one `key = value` pair
    key: String
    value: TomlValue

enum TomlValue
    Text(String)                  # a string, or a datetime's lexeme
    Integer(i64)
    Float(f64)
    Boolean(bool)
    Array(Vec<TomlValue>)
    Table(Vec<TomlEntry>)
```

**Parsing**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `toml_parse` | `fn(input: StrView) -> Result<TomlDocument, TomlError>` | Parse TOML 1.0 core text: tables, arrays of tables, dotted and quoted keys, inline tables, arrays, basic and literal strings (single- and multi-line, with escapes), decimal/hex/octal/binary integers, floats, booleans and datetimes; `Err` with kind `TooDeep` for a value or header more than 256 tables and arrays deep |

| Method | Signature | Description |
|--------|-----------|-------------|
| `err.message()` | `fn() -> StrView` | Text of the error kind; `impl Display for TomlError` prints it |

`TomlError` carries `kind` (`TomlErrorKind`), a 1-based `line` and `column`,
and the byte `pos`. A datetime parses to `Text`: the lexical form is kept and
no calendar arithmetic is done.

**Value Access** (lookups borrow from the document; a missing field, an
out-of-range index and a value of another kind are all `None`):

| Method | Signature | Description |
|--------|-----------|-------------|
| `doc.get(key)` | `fn(key: StrView) -> Option<@TomlValue>` | Top-level value |
| `doc.entries()` | `fn() -> Span<TomlEntry>` | Top-level pairs, in order |
| `doc.len()` | `fn() -> i64` | Number of top-level pairs |
| `v.get_field(key)` | `fn(key: StrView) -> Option<@TomlValue>` | Table member |
| `v.get_index(idx)` | `fn(idx: i64) -> Option<@TomlValue>` | Array element |
| `v.get_string()` | `fn() -> Option<StrView>` | Text value, borrowed from `v` |
| `v.string_field(key)` | `fn(key: StrView) -> Option<StrView>` | The Text value of entry `key`, borrowed; `None` when `v` is not a table, has no `key`, or it is not Text |
| `v.get_integer()` / `v.get_float()` / `v.get_bool()` | `fn() -> Option<T>` | Scalar value of that kind |
| `v.items()` / `v.fields()` | `fn() -> Span<...>` | Array elements / table pairs; empty for another kind |
| `v.array_len()` / `v.table_len()` | `fn() -> i64` | Element / pair count; 0 for another kind |
| `v.is_table()` | `fn() -> bool` | Is a table |

To take a value apart, `match *v` on `Text` / `Integer` / `Float` /
`Boolean` / `Array(xs)` / `Table(es)`.

**Writing**:

| Function | Signature | Description |
|----------|-----------|-------------|
| `toml_write` | `fn(doc: @TomlDocument, out: @&String) -> Result<(), TomlWriteError>` | Append the TOML text of `doc` to `out`, which starts empty |

| Method | Signature | Description |
|--------|-----------|-------------|
| `v.write_into(out)` | `fn(out: @&String) -> Result<(), TomlWriteError>` | One value in value position: scalar, array or inline table |
| `v.equals(other)` | `fn(other: @TomlValue) -> bool` | Same value: text and arrays by contents (arrays in order), tables as maps, floats by bit pattern |
| `doc.equals(other)` | `fn(other: @TomlDocument) -> bool` | Same document under `v.equals` |

Output is deterministic: pairs keep their document order within each table,
the text is LF-only, and `toml_parse` reads it back to a document equal to the
one written. A small table (at most 4 pairs) with no table below it is written
inline (`key = { ... }`); every other table gets a `[table]` or
`[[array-of-tables]]` header. Strings are basic strings, with quotes,
backslashes and control characters escaped and non-ASCII left as UTF-8.
Floats keep a `.` or exponent so they read back as floats, including
`inf`, `-inf` and `nan`.

Comments are not part of the parsed value, so a rewrite does not preserve
them. `toml_write` refuses a table nested past 64 levels with
`TomlWriteError.TooDeep` instead of overflowing the stack, and reports a
failed append as `TomlWriteError.OutOfMemory`; `out` then holds a partial
prefix. `e.describe()` renders a `TomlWriteError` as one line (`String`).

---

### regex

**Module**: `ritzlib.regex`

Regular expressions that run in linear time: a Pike VM, so a search over n
bytes with a program of m instructions costs O(n * m) whatever the pattern.
Two dialects, differing in which operators take a backslash: `RegexSyntax.Vim`
(Vim's default 'magic': `\( \) \| \+ \? \=`) and `RegexSyntax.Extended`
(POSIX ERE: `( ) | + ?`). A third, `RegexSyntax.Gnu`, is what GNU's
`re_compile_pattern` reads by default (`\( \) \|` and bare `+ ?`; what
`tac -r` takes), matched as GNU matches it: leftmost-longest, `.` not a
newline, `^` and `$` at each line's ends, errors with glibc's messages.
Extended also takes what `grep -E` and ripgrep users write: counted repeats
`{n}` `{n,}` `{n,m}` (up to `REGEX_MAX_COUNT`, 255), `\b` `\B` word edges,
`\s` `\S` as any whitespace, a newline included, `(?:...)` groups that
number nothing, and the inline case flags `(?i)` / `(?-i)` (to the end of
the enclosing group) and `(?i:...)`.
Text is `[u8]` and read as UTF-8, a malformed byte being a unit of its own;
the module's header comment has the full syntax and where it follows Vim
rather than ERE.

```ritz
import ritzlib.option
import ritzlib.regex
import ritzlib.result
import ritzlib.span
import ritzlib.strview

fn first_number(line: StrView) -> i64
    match regex_compile("\\d\\+", RegexSyntax.Vim)
        Ok(re) =>
            match re.find_from(span_from_strview(line), 0)
                Some(m) => m.start
                None => 0 - 1
        Err(e) => 0 - 2    # e.message() is Vim's E-message, e.pos the offset
```

| Function | Signature | Description |
|---|---|---|
| `regex_compile` | `fn(pattern: StrView, syntax: RegexSyntax) -> Result<Regex, RegexError>` | Compile; an error carries Vim's message (`E54: Unmatched \(`) and its byte offset |
| `regex_compile_with` | `fn(pattern: StrView, syntax: RegexSyntax, case: RegexCase) -> Result<Regex, RegexError>` | Compile with `RegexCase.Ignore` (ASCII letters in either case, in literals and `[...]`; Vim's `'ignorecase'`) or `RegexCase.Respect` (`regex_compile`'s) |
| `regex_compile_words` | `fn(pattern: StrView, syntax: RegexSyntax, case: RegexCase) -> Result<Regex, RegexError>` | As `regex_compile_with`, matching only where no word character is just before or just after the match (`grep -w`, `rg -w`) |

| Method | Signature | Description |
|---|---|---|
| `re.find_from(text, from)` | `fn(text: [u8], from: i64) -> Option<RegexMatch>` | The leftmost match starting at or after `from` (leftmost-first, as Vim and Perl prefer) |
| `re.find_before(text, before)` | `fn(text: [u8], before: i64) -> Option<RegexMatch>` | The match with the last start before `before`, as Vim's `?` finds it |
| `re.match_at(text, at)` | `fn(text: [u8], at: i64) -> Option<RegexMatch>` | The match starting at `at` and nowhere else, chosen as `find_from` would |
| `re.is_match(text)` | `fn(text: [u8]) -> bool` | A match anywhere |
| `re.captures_from(text, from)` | `fn(text: [u8], from: i64) -> Option<RegexCaptures>` | `find_from`'s match with what each group matched |
| `re.groups()` | `fn() -> i64` | The groups `captures_from` reports: the pattern's, at most `REGEX_MAX_GROUPS` (9) |
| `caps.whole()` | `fn() -> RegexMatch` | The whole match |
| `caps.group(k)` | `fn(k: i64) -> Option<RegexMatch>` | Group k (1..=9, by opening paren; 0 the whole match); None when it took no part |
| `e.message()` | `fn() -> StrView` | Vim's message, spelled in the pattern's dialect; glibc's for `RegexSyntax.Gnu` |

`RegexMatch` is `{ start: i64, end: i64 }`, byte offsets. `^` and `$` hold at
the ends of the whole text, not of the part searched. A repeated group holds
its last pass, as in Vim (`\(\w\)*` over `abc`: group 1 is `c`); groups past
the ninth group without reporting.

```ritz
import ritzlib.option
import ritzlib.regex
import ritzlib.result
import ritzlib.span
import ritzlib.strview

# "key = value": where the value starts, the key matched in either case.
fn value_start(line: StrView) -> i64
    match regex_compile_with("^\\(key\\) *= *\\(.*\\)", RegexSyntax.Vim, RegexCase.Ignore)
        Ok(re) =>
            match re.captures_from(span_from_strview(line), 0)
                Some(caps) =>
                    match caps.group(2)
                        Some(m) => m.start
                        None => 0 - 1
                None => 0 - 1
        Err(e) => 0 - 2
```

### glob

**Module**: `ritzlib.glob`

Shell-style path patterns, matched against a whole path: `*` any run of code
points but `/`, `?` one but `/`, `[a-z]` / `[!...]` / `[^...]` a set (never
`/`), `**` as a whole segment any run of segments (`a/**/b` matches `a/b`
and `a/x/y/b`; `src/**` everything below `src`), `\c` a literal `c`. A
pattern never fails to compile: what isn't syntax is literal (a `[` with no
`]` too). Matching runs a state set, as `regex` does: O(len(path) *
len(pattern)), never backtracking.

```ritz
import ritzlib.glob

[[test]]
fn test_glob_example() -> i32
    assert glob_match("**/*.ritz", "src/core/a.ritz")
    assert not glob_match("*.ritz", "src/a.ritz")      # `*` stays in its segment
    let g = glob_compile("src/[a-c]*.ritz")             # once, for many paths
    assert g.matches("src/buffer.ritz") and not g.matches("src/editor.ritz")
    0
```

| Function | Signature | Description |
|---|---|---|
| `glob_match` | `fn(pattern: StrView, path: StrView) -> bool` | Compile and match once |
| `glob_compile` | `fn(pattern: StrView) -> Glob` | Compile, to match many paths |

**Methods** (`impl Glob`):

| Method | Signature | Description |
|--------|-----------|-------------|
| `g.matches(path)` | `fn(path: StrView) -> bool` | True when the pattern matches all of `path` |

`wildmatch` is the same module's other dialect, git's `wildmatch.c`. It reads
bytes, as `.gitignore`, `.gitattributes` and pathspecs do: `*` and `?` stop at
`/` under `WM_PATHNAME`, `**` is special only as a whole path component,
classes take POSIX names (`[[:alpha:]]`), `WM_CASEFOLD` folds ASCII case, and a
malformed pattern (an unclosed class, a trailing `\`) matches nothing at all.
It runs the same state set, so a pattern stays linear in the text.

```ritz
import ritzlib.glob { WM_CASEFOLD, WM_PATHNAME, wildmatch }

[[test]]
fn test_wildmatch_example() -> i32
    assert wildmatch("a/**/b", "a/x/b", WM_PATHNAME)      # `**/` spans segments
    assert not wildmatch("*.log", "a/b.log", WM_PATHNAME) # `*` stops at `/`
    assert wildmatch("*.LOG", "a.log", WM_CASEFOLD)
    0
```

| Function | Signature | Description |
|---|---|---|
| `wildmatch` | `fn(pattern: StrView, text: StrView, flags: u32) -> bool` | Compile and match once |
| `wildmatch_compile` | `fn(pattern: StrView, flags: u32) -> Wildmatch` | Compile, to match many texts |

Constants: `WM_PATHNAME` (`*`, `?` and classes stop at `/`) and `WM_CASEFOLD`
(ASCII case folding). **Methods** (`impl Wildmatch`): `w.matches(text)`, which
is false for a malformed pattern.

### shlex

**Module**: `ritzlib.shlex`

`split` reads a command line the way a POSIX shell splits words: single
quotes, double quotes (a backslash escapes `$`, `` ` ``, `"`, `\` or a
newline), a backslash outside quotes, and runs of space, tab, CR and LF.
`split_with_comments` also drops a `#` comment to end of line. Nothing is
expanded: `$x`, `` `cmd` `` and `*` come back as written. An unterminated
quote or a trailing backslash is a `ShlexError`, whose `describe()` names
the byte offset. `quote` makes one word safe to paste into `sh`; `shlex_join`
does that for an argv, so `split(shlex_join(words))` returns `words`.

```ritz
import ritzlib.gvec
import ritzlib.shlex
import ritzlib.string
import ritzlib.strview

[[test]]
fn test_shlex_example() -> i32
    match split("cat \"a b\" 'c d'")
        Ok(words) =>
            assert words.len() == 3
            assert words[0].eq("cat") and words[1].eq("a b") and words[2].eq("c d")
        Err(_) =>
            assert false, "a quoted line splits"
    assert quote("a b").eq("'a b'")
    var argv: [2]StrView = ["a b", "c"]
    assert shlex_join(@argv).eq("'a b' c")
    0
```

| Function | Signature | Description |
|---|---|---|
| `split` | `fn(s: StrView) -> Result<Vec<String>, ShlexError>` | POSIX words, no comments |
| `split_with_comments` | `fn(s: StrView) -> Result<Vec<String>, ShlexError>` | As `split`, `#` to newline is a comment |
| `quote` | `fn(s: StrView) -> String` | One word, escaped for `sh` |
| `shlex_join` | `fn(words: [StrView]) -> String` | An argv as one shell-safe line |

**Methods** (`impl ShlexError`):

| Method | Signature | Description |
|--------|-----------|-------------|
| `e.describe()` | `fn(self: ShlexError) -> String` | The failure as one line |

### plain_text

**Module**: `ritzlib.plain_text`

Text from outside that goes on a terminal or in a log. Plain text has no
control character (U+0000 to U+001F, DEL, and the C1 controls U+0080 to
U+009F; line ends and tabs are controls too) and no byte that is not UTF-8.

| Function | Signature | Description |
|---|---|---|
| `is_plain_text` | `fn(text: StrView) -> bool` | Nothing in it but characters to show |
| `plain_text` | `fn(text: StrView) -> String` | `text` with one `?` for each of the others |
| `is_plain_char` | `fn(cp: u32) -> bool` | One code point of `utf8_unit_at`'s is a character to show |

```ritz
import ritzlib.plain_text { is_plain_text, plain_text }

[[test]]
fn test_plain_text_example() -> i32
    assert is_plain_text("café")
    assert not is_plain_text("a\e[2J")
    assert plain_text("a\e[2J").eq("a?[2J")
    0
```

### utf8

**Module**: `ritzlib.utf8`

`utf8_unit_at(text, i)` decodes the code point starting at `text[i]` (`i`
below `text.len`): a `Utf8Unit { cp: u32, len: i64 }`. Well-formed is RFC
3629's (no overlongs, no surrogates, nothing past U+10FFFF); a byte that
doesn't start a well-formed sequence is a unit of length 1 with code point
`0xDC00 + byte` (Python's "surrogateescape"), so malformed text still steps
forward. `regex` and `glob` read text through it.
`utf8_count(text)` is the number of units in `text`: its code points when
it is well-formed, one per malformed byte otherwise.
`utf8_encode_cp(cp)` goes the other way without allocating: a
`Utf8Bytes { bytes: [4]u8, len: i64 }` whose first `len` bytes are `cp` in
UTF-8. A value past U+10FFFF is encoded as U+FFFD; a surrogate is written in
its three-byte WTF-8 form.

`Utf8Decoder.new()` decodes text that arrives a byte at a time, as a
terminal's does: `d.push(b)` is a `Utf8Step`, `Pending` inside a sequence
(which may span two writes), `Char(cp)` on its last byte, `Invalid` for a
byte no sequence starts with, and `Cut` for a byte that can't continue the
sequence before it. Each `Invalid` and `Cut` is one malformed sequence
(one U+FFFD, as the WHATWG decoder gives); after `Cut`, push the same byte
again.

```ritz
import ritzlib.span
import ritzlib.utf8

[[test]]
fn test_utf8_example() -> i32
    let text = span_from_strview("aé")
    let u = utf8_unit_at(text, 1)
    assert u.cp == 0xE9 and u.len == 2
    assert utf8_count(text) == 2
    let e = utf8_encode_cp(0xE9)
    assert e.len == 2 and e.bytes[0] == 0xC3 and e.bytes[1] == 0xA9
    var d = Utf8Decoder.new()
    var got: u32 = 0
    for b in text
        match d.push(b)
            Char(cp) => got = cp
            Pending | Invalid | Cut => pass
    assert got == 0xE9
    0
```

### suggest

**Module**: `ritzlib.suggest`

`edit_distance(a, b, max)` is the optimal-string-alignment form of the
Damerau-Levenshtein distance: one edit per byte inserted, deleted,
substituted or transposed with its neighbour. It returns `None` as soon as
the distance is known to exceed `max`, and needs O(min(n, m)) memory.
`edit_distance_chars` counts Unicode code points, so one accented letter or
one CJK character is one edit instead of its UTF-8 byte count.

`closest(input, candidates, max)` picks the nearest candidate, skipping one
equal to the input; ties keep the earlier candidate. `closest_cpython`
reproduces CPython's `Python/suggestions.c` — its costs (a case-only
substitution is `CASE_COST`, everything else `MOVE_COST`), its
`MAX_CANDIDATE_ITEMS` and `MAX_STRING_SIZE` limits, and its tie-breaking —
so a Ritz port of a "Did you mean" message chooses the same candidate. Pass
candidates in the order CPython would see them (a `dir()` is sorted).

```ritz
import ritzlib.strview
import ritzlib.suggest

[[test]]
fn test_suggest_example() -> i32
    let d: u32 = match edit_distance("kitten", "sitting", 5)
        Some(n) => n
        None => 0
    assert d == 3, "kitten/sitting"
    let commands: [3]StrView = ["start", "stash", "status"]
    let picked: StrView = match closest("stauts", @commands, 4)
        Some(s) => s
        None => ""
    assert picked.eq("status"), "the transposed word wins"
    let attrs: [2]StrView = ["blach", "bluc"]
    let chosen: StrView = match closest_cpython("bluch", @attrs)
        Some(s) => s
        None => ""
    assert chosen.eq("blach"), "CPython's substitution over elimination"
    0
```

| Item | Signature | Description |
|------|-----------|-------------|
| `edit_distance` | `fn(a: StrView, b: StrView, max: u32) -> Option<u32>` | Byte distance, None over `max` |
| `edit_distance_chars` | `fn(a: StrView, b: StrView, max: u32) -> Option<u32>` | Code-point distance, None over `max` |
| `closest` | `fn(input: StrView, candidates: [StrView], max: u32) -> Option<StrView>` | Nearest candidate in bytes; ties keep the earlier one |
| `closest_cpython` | `fn(input: StrView, candidates: [StrView]) -> Option<StrView>` | `Python/suggestions.c`'s choice |
| `MAX_CANDIDATE_ITEMS` | `const i64 = 750` | CPython's namespace cap |
| `MAX_STRING_SIZE` | `const i64 = 40` | CPython's candidate cap, after trimming |
| `MOVE_COST`, `CASE_COST` | `const i64 = 2`, `= 1` | CPython's edit costs |

### unicode

**Module**: `ritzlib.unicode`

Unicode 16.0.0 character properties, generated from the UCD files vendored
in `ucd/16.0.0`. Code points are `u32`, as in `ritzlib.utf8`. Failures are
`Option`, never a sentinel.

| Function | Signature | Description |
|----------|-----------|-------------|
| `general_category` | `fn(cp: u32) -> GeneralCategory` | The general category; `Cn` when unassigned |
| `is_id_start` | `fn(cp: u32) -> bool` | Unicode `ID_Start` (identifiers) |
| `is_id_continue` | `fn(cp: u32) -> bool` | Unicode `ID_Continue` |
| `is_xid_start` | `fn(cp: u32) -> bool` | Unicode `XID_Start` |
| `is_xid_continue` | `fn(cp: u32) -> bool` | Unicode `XID_Continue` |
| `is_white_space` | `fn(cp: u32) -> bool` | Unicode `White_Space` |
| `to_upper` / `to_lower` / `to_title` | `fn(cp: u32) -> u32` | Simple case mappings |
| `full_upper` / `full_lower` / `full_title` | `fn(cp: u32) -> Mapping` | Full mappings (one to three code points) |
| `case_fold` | `fn(cp: u32) -> Mapping` | Default full case folding (C + F) |
| `decimal_digit` | `fn(cp: u32) -> Option<u8>` | The `Nd` decimal value, or `None` |

`GeneralCategory` and its `abbreviation()` are in `ritzlib.unicode_categories`
and re-exported here. `ritzlib.unicode.ranges` has the tables' `Range { start, end }` and
`in_ranges(ranges: [Range], cp: u32) -> bool`, true when `cp` is inside one of the
ascending runs. A `Mapping` has `len()` and `get(i)`; a simple mapping
is a `Mapping` of length one. Locale- and context-sensitive mappings (Turkish
`i`, Lithuanian, final sigma) are not applied.

```ritz
import ritzlib.unicode
import ritzlib.unicode_categories
import ritzlib.strview

[[test]]
fn test_unicode_example() -> i32
    assert general_category(0x41) == GeneralCategory.Lu, "A is Lu"
    assert general_category(0x41).abbreviation().eq("Lu"), "and its abbreviation"
    assert to_upper(0x61) == 0x41, "simple mapping"
    assert is_id_start(0xE9), "e acute starts an identifier"
    assert not is_id_start(0x30), "a digit does not"
    let sharp = full_upper(0xDF)
    assert sharp.len() == 2, "sharp s expands"
    assert sharp.get(0) == 0x53 and sharp.get(1) == 0x53, "to SS"
    assert case_fold(0x41).get(0) == 0x61, "A folds to a"
    assert decimal_digit(0x660).unwrap_or(255) == 0, "Arabic-Indic zero"
    0
```

### unicode_normalization

**Module**: `ritzlib.unicode_normalization`

Unicode 16.0.0 normalization, UAX #15. `NormalizationForm` selects `Nfc`,
`Nfd`, `Nfkc` or `Nfkd`; `normalize(text, form)` borrows the text and
returns an owned `String`, and `nfc`, `nfd`, `nfkc`, `nfkd` are the four
forms. `is_normalized(text, form)` reads the text in one pass and allocates
nothing, using the Quick_Check tables to reject it as soon as a code point
cannot appear in that form. Hangul is composed and decomposed
algorithmically. Text that is not well-formed UTF-8 passes through
unchanged, byte for byte.

| Function | Signature | Description |
|----------|-----------|-------------|
| `normalize` | `fn(text: StrView, form: NormalizationForm) -> String` | `text` in `form` |
| `nfc` / `nfd` / `nfkc` / `nfkd` | `fn(text: StrView) -> String` | The four forms |
| `is_normalized` | `fn(text: StrView, form: NormalizationForm) -> bool` | Already normalized? No allocation |

```ritz
import ritzlib.string { String }
import ritzlib.unicode_normalization

[[test]]
fn test_unicode_normalization_example() -> i32
    let decomposed: String = nfd("é")
    assert decomposed.len() == 3, "e + combining acute is three bytes"
    let recomposed: String = nfc(decomposed.as_view())
    assert recomposed.eq("é"), "and recomposes"
    assert is_normalized("é", NormalizationForm.Nfc), "already NFC"
    assert not is_normalized(decomposed.as_view(), NormalizationForm.Nfc), "not NFC"
    let ascii: String = nfkc("①")
    assert ascii.eq("1"), "a compatibility character folds to ASCII"
    0
```

### unicode.grapheme

**Module**: `ritzlib.unicode.grapheme`

Extended grapheme clusters (UAX #29) over UTF-8 text, zero copy: each cluster
is a `StrView` into the caller's text. `graphemes(text)` returns a
`GraphemeIter`; `next()` yields the next cluster or `None` at the end. The
Unicode 16.0.0 rules keep emoji ZWJ sequences, regional-indicator flag pairs,
Hangul jamo syllables and Indic conjuncts together. `grapheme_class(cp)` is
the `GraphemeClass` (the `Grapheme_Cluster_Break` value; `Other` when
unlisted) of one code point.

```ritz
import ritzlib.unicode.grapheme { GraphemeIter, grapheme_class, graphemes }
import ritzlib.unicode.grapheme_tables { GraphemeClass }
import ritzlib.strview { StrView }

[[test]]
fn test_grapheme_example() -> i32
    var it: GraphemeIter = graphemes("á🇺🇸")
    var n: i64 = 0
    loop
        match it.next()
            Some(_) =>
                n += 1
            None => break
    assert n == 2, "a plus a combining mark, then a flag"
    assert grapheme_class(0x0D) == GraphemeClass.CR, "CR is its own class"
    0
```

### unicode.width

**Module**: `ritzlib.unicode.width`

Terminal cell widths, 0/1/2, from `East_Asian_Width`. `char_width(cp)` counts
one code point: combining marks (`Mn`, `Me`) and control or format characters
(`Cc`, `Cf`) are 0, `W` and `F` are 2, ambiguous `A` is 1, and the rest is 1.
`char_width_cjk` counts `A` as 2 instead. `str_width(text)` and
`str_width_cjk(text)` sum by grapheme cluster, so a combining mark adds no
cell and an emoji ZWJ sequence or a flag is one glyph. A cluster is as wide
as its widest code point; a pair of regional indicators is two cells.

```ritz
import ritzlib.unicode.width { char_width, char_width_cjk, str_width }

[[test]]
fn test_width_example() -> i32
    assert char_width(0x41) == 1, "A is one cell"
    assert char_width(0x0301) == 0, "a combining mark adds none"
    assert char_width(0x4E00) == 2, "a CJK ideograph is two"
    assert char_width(0x00A1) == 1, "an ambiguous mark is narrow by default"
    assert char_width_cjk(0x00A1) == 2, "and wide in a CJK context"
    assert str_width("á") == 1, "one letter and its mark"
    assert str_width("🇺🇸") == 2, "a flag is one double-width glyph"
    0
```

### utf16

**Module**: `ritzlib.utf16`

UTF-16 code units, the lone surrogates JS strings may hold, and WTF-8, the
generalised UTF-8 that carries them. `utf16_unit_at(units, i)` decodes one
position of a `[u16]` as `Utf16Unit.CodePoint(cp, len)` (a valid pair is one
code point of width 2) or `Utf16Unit.LoneSurrogate(unit)`, never hiding an
unpaired surrogate. `utf16_encode_cp(cp)` is the inverse, `None` for a value
that is not a code point. `utf8_to_utf16(text)` converts UTF-8 text (a byte
that starts no well-formed sequence becomes U+FFFD); `utf16_to_string` is
strict and `Err`s on a lone surrogate, `utf16_to_string_lossy` writes U+FFFD
instead. `utf16_to_wtf8` and `wtf8_to_utf16` round-trip every `[u16]`
losslessly, and `wtf8_concat` joins a high surrogate ending one string with a
low surrogate starting the next into one code point. `utf16_len(text)` counts
the units UTF-8 text occupies without allocating; `utf16_col(text, byte)`
counts the units before a byte offset and `byte_col(text, units)` finds the
byte offset of a UTF-16 column (a column inside a surrogate pair is the code
point's start; either past the end is the text's end).

```ritz
import ritzlib.gvec
import ritzlib.span
import ritzlib.utf16

[[test]]
fn test_utf16_example() -> i32
    let units = utf8_to_utf16("𝄞")
    assert units.len() == 2 and utf16_len("𝄞") == 2
    assert utf16_col("a😀b", 5) == 3
    assert byte_col("a😀b", 2) == 1
    let wire = utf16_to_wtf8(span_from_vec<u16>(@units))
    assert wire.len() == 4
    match utf16_to_string(span_from_vec<u16>(@units))
        Ok(s) =>
            assert s.eq("𝄞")
        Err(_) =>
            assert false, "the clef converts"
    0
```

### elf

**Module**: `ritzlib.elf`

Reads the symbol table of a little-endian ELF64 object file or executable,
and the bytes the file holds for a symbol. The image is untrusted: every table
it names is checked against the image's length before anything is read, so a
forged file is an `ElfError`, never an overread or a stop.

```ritz
pub enum ElfError
    TooShort       # smaller than an ELF64 header
    NotElf         # wrong magic
    NotElf64       # EI_CLASS is not ELFCLASS64
    BigEndian      # EI_DATA is not little-endian
    NoSections     # e_shoff / e_shnum are zero
    NoSymtab       # no SHT_SYMTAB section
    BadEntrySize   # a section header or symbol is not the size ELF64 gives it
    BadLink        # the symbol table's sh_link names no string table
    OutsideImage   # a table does not lie inside the image

pub enum ElfSymbolKind
    NoType
    Data
    Func
    Other(u8)

pub enum ElfBinding
    Local
    Global
    Weak
    Other(u8)

pub struct ElfSymbol
    name: StrView           # a view into the image; empty for an unnamed symbol
    kind: ElfSymbolKind
    binding: ElfBinding
    section: u16            # the section that defines it; 0 when undefined
    value: u64              # its address; in an object file, its offset in `section`
    size: u64               # the bytes it spans; 0 when the file does not say

pub struct ElfReader
    image: [u8]
    sections: [u8]
    symtab: [u8]
    strtab: [u8]
```

`NoSections` and `NoSymtab` mean a sound ELF64 file that has no symbols. The
reader and every name view the image, which must outlive them.

**Constants**: `ET_EXEC` and `ET_DYN`, the `e_type` of an executable and of a
shared object or PIE.

| Function | Signature | Description |
|----------|-----------|-------------|
| `elf_defined_symbols` | `fn(image: [u8]) -> Vec<StrView>` | The defined global and weak names, as an `ar` index lists them; empty for an image `ElfReader.open` refuses |
| `elf_starts_with_magic` | `fn(bytes: [u8]) -> bool` | True when `bytes` start with `\x7fELF`: meant as an ELF file, which only `ElfReader.open` says is sound |

| Method | Signature | Description |
|--------|-----------|-------------|
| `ElfReader.open` | `fn(image: [u8]) -> Result<ElfReader, ElfError>` | A reader over the image's first symbol table |
| `reader.symbol_count()` | `fn() -> i64` | Number of symbols |
| `reader.symbol(i)` | `fn(i: i64) -> Option<ElfSymbol>` | Symbol `i`; None out of range, or when its name does not end inside the string table |
| `reader.symbol_bytes(@symbol)` | `fn(symbol: @ElfSymbol) -> Option<[u8]>` | The `size` bytes the file holds for it (an initialized global's value, a function's code), a view into the image; None when undefined, absolute, in an `SHT_NOBITS` section such as `.bss`, or not wholly inside its section |
| `reader.print_test_functions()` | `fn()` | Print the global `test_*` functions |
| `symbol.is_function()` | `fn() -> bool` | Is it a function? |
| `symbol.is_global()` | `fn() -> bool` | Is its binding global (not weak)? |
| `symbol.is_defined()` | `fn() -> bool` | Does this image define it? |

---

### endian

**Module**: `ritzlib.endian`

Reads and writes multi-byte integers at a byte offset in a `Span<u8>`, and
appends them to a `Vec<u8>`, in the
byte order a wire or file format chose (AGAST #1858). The offset is
byte-addressed, so it need not be aligned (packed headers, ELF and MADT
records). An array fits the span slot as `@array`.

Every access is bounds-checked (AGAST #4644): one whose bytes do not all lie in
the span (`off < 0` or `off + width > s.len`) ends the program with status 101
and `endian: <width> bytes at offset <off> overrun a span of <len>`, through the
platform's fatal hook, as a missing hashmap key does
(`ritz0/tests/test_endian_bounds.py`).

| Function | Signature | Description |
|----------|-----------|-------------|
| `endian_read_u16_be` / `_le` | `fn(s: [u8], off: i64) -> u16` | Read a u16 in big / little endian |
| `endian_read_u32_be` / `_le` | `fn(s: [u8], off: i64) -> u32` | Read a u32 in big / little endian |
| `endian_read_u64_be` / `_le` | `fn(s: [u8], off: i64) -> u64` | Read a u64 in big / little endian |
| `endian_read_u32s_le` | `fn(s: [u8], off: i64, words: [u32])` | Fill `words` with the little-endian u32s from `off` on, one after another |
| `endian_write_u32s_le` | `fn(s: [u8], off: i64, words: [u32])` | Write `words` little endian from `off` on, one after another |
| `endian_write_u16_be` / `_le` | `fn(s: [u8], off: i64, v: u16)` | Write a u16 in big / little endian |
| `endian_write_u32_be` / `_le` | `fn(s: [u8], off: i64, v: u32)` | Write a u32 in big / little endian |
| `endian_write_u64_be` / `_le` | `fn(s: [u8], off: i64, v: u64)` | Write a u64 in big / little endian |
| `endian_write_int_le` | `fn(s: [u8], off: i64, v: i64, width: i64)` | Write the low `width` bytes (0 to 8) of `v`, little endian |
| `endian_push_u16_be` / `_le` | `fn(out: @&Vec<u8>, v: u16) -> bool` | Append a u16; false, with nothing appended, when `out` cannot grow |
| `endian_push_u32_be` / `_le` | `fn(out: @&Vec<u8>, v: u32) -> bool` | Append a u32 |
| `endian_push_u64_be` / `_le` | `fn(out: @&Vec<u8>, v: u64) -> bool` | Append a u64 |
| `endian_push_int_le` | `fn(out: @&Vec<u8>, v: i64, width: i64) -> bool` | Append the low `width` bytes (0 to 8) of `v`, little endian |

```ritz
import ritzlib.span
import ritzlib.endian

fn main() -> i32
    var b: [6]u8 = [0, 0, 0, 0, 0, 0]
    endian_write_u32_be(@b, 2, 0xdeadbeef)
    if endian_read_u32_be(@b, 2) == 0xdeadbeef
        0
    else
        1
```

Swapping the bytes of an integer value is the language's `x.swap_bytes()`
(`ritzlib/tests/test_bitops.ritz`), not this module.

---

### byte_reader

**Module**: `ritzlib.byte_reader`

A cursor over a borrowed byte run, for decoding a wire or file format field
by field. Each read takes the next field. When fewer bytes are left than the
field needs (or `take` is given a negative length) it returns `None` and
consumes nothing, and the decoder maps that to its own "truncated" error. A
field from `take` or `rest` is a view into the reader's bytes. Where
`endian`'s reads end the program on an overrun, these give `None`.

| Method | Signature | Description |
|--------|-----------|-------------|
| `ByteReader.new` | `fn(bytes: [u8]) -> ByteReader` | A reader at the start of `bytes`, which it borrows |
| `r.left()` | `fn(self: @ByteReader) -> i64` | How many bytes are not yet read |
| `r.take(n)` | `fn(self: @&ByteReader, n: i64) -> Option<[u8]>` | The next `n` bytes; `None` when fewer are left or `n < 0` |
| `r.rest()` | `fn(self: @&ByteReader) -> [u8]` | Everything not yet read, which is then consumed |
| `r.read_u8()` | `fn(self: @&ByteReader) -> Option<u8>` | The next byte |
| `r.read_u16_le()` / `_be` | `fn(self: @&ByteReader) -> Option<u16>` | The next two bytes in little / big endian |
| `r.read_u32_le()` / `_be` | `fn(self: @&ByteReader) -> Option<u32>` | The next four bytes |
| `r.read_u64_le()` / `_be` | `fn(self: @&ByteReader) -> Option<u64>` | The next eight bytes |

```ritz
import ritzlib.byte_reader { ByteReader }

fn main() -> i32
    let bytes: []u8 = [2, 0, 0xab, 0xcd]
    var r = ByteReader.new(@bytes)
    match r.read_u16_le()
        Some(n) =>
            match r.take(n as i64)
                Some(body) => if body.len == 2 and r.left() == 0 then 0 else 1
                None => 1
        None => 1
```

---

### snapshot

**Module**: `ritzlib.snapshot`

A tagged state snapshot in a buffer the caller owns. The writer stamps a
header (magic `RZSS`, format version, flags, producer build id) and then
records. Each record is a type tag, a body length and a body of tagged
fields. Encoding copies into that buffer and allocates nothing per record.
Decoding returns `Result<T, SnapError>` and never allocates either.

A reader skips a record type or a field tag it does not know, and leaves a
missing field at the default the caller stored in the slot. A field marked
required is refused with `SnapError.Missing`, which carries that field's
name. Version 0, a wrong magic, a type tag of 0, a field tag of 0 and a
kind byte that is not a `FieldKind` are `BadTag`. A buffer that ends inside
the header, a record or a field is `Truncated`. `MAX_SNAPSHOT_RECORDS`
records or a body longer than `MAX_SNAPSHOT_RECORD` is `CapExceeded`. A
declared length is checked against the cap before it is checked against the
bytes that remain. Flags in the header are ignored, and any version other
than 0 is accepted, so a nearby older or newer producer needs no migration
code for an added field.

Little-endian. Header (`SNAP_HEADER_LEN`, 16): `u32` magic, `u16` version,
`u16` flags, `u64` build. Record (`SNAP_RECORD_HEADER`, 6): `u16` type,
`u32` body length, body. Field (`SNAP_FIELD_HEADER`, 3): `u16` tag, `u8`
kind, then a `u64` (`FieldKind.Num`) or a `u32` length and that many bytes
(`FieldKind.Bytes`). `SnapRecord.body` and the writer's buffer view the
caller's bytes. `SnapError.Missing`'s name views the schema.

| Constant | Value | Description |
|----------|-------|-------------|
| `SNAP_MAGIC` | `0x53535A52` | The bytes `RZSS` |
| `SNAP_VERSION` | `1` | The version this module writes |
| `SNAP_HEADER_LEN` | `16` | Header size in bytes |
| `SNAP_RECORD_HEADER` | `6` | Type tag and body length |
| `SNAP_FIELD_HEADER` | `3` | Field tag and kind |
| `MAX_SNAPSHOT_RECORDS` | `4096` | Most records in one snapshot |
| `MAX_SNAPSHOT_RECORD` | `65536` | Most bytes in one record body |

| Function | Signature | Description |
|----------|-----------|-------------|
| `snap_writer` | `fn(buf: [u8], build: u64) -> Result<SnapWriter, SnapError>` | Stamp a header. `Truncated` when `buf` is shorter than the header |
| `snap_reader` | `fn(buf: [u8]) -> Result<SnapReader, SnapError>` | Open a snapshot. `Truncated` or `BadTag` |
| `snap_fields` | `fn(body: [u8], spec: [FieldSpec], slots: [FieldSlot]) -> Result<(), SnapError>` | Fill `slots` from `body`. `spec` and `slots` are one list (`CapExceeded` when their lengths differ) |

| Method | Signature | Description |
|--------|-----------|-------------|
| `FieldSlot.bytes` | `fn(self: @FieldSlot, body: [u8]) -> Option<[u8]>` | A Bytes field's payload, a view into the parsed `body` (`Some` of length 0 for a present, empty field); `None` when absent or outside `body` |
| `SnapError.describe` | `fn(self: @SnapError) -> String` | One line; `Missing` includes the field name |
| `SnapWriter.begin` | `fn(self: @&SnapWriter, type_tag: u16) -> Result<(), SnapError>` | Start a record. Tag 0 is `BadTag`; past the record cap is `CapExceeded` |
| `SnapWriter.end` | `fn(self: @&SnapWriter) -> Result<(), SnapError>` | Close the open record |
| `SnapWriter.put_num` | `fn(self: @&SnapWriter, tag: u16, value: u64) -> Result<(), SnapError>` | Write a `Num` field |
| `SnapWriter.put_bytes` | `fn(self: @&SnapWriter, tag: u16, data: [u8]) -> Result<(), SnapError>` | Copy a `Bytes` field |
| `SnapWriter.finish` | `fn(self: @&SnapWriter) -> Result<i64, SnapError>` | Bytes written, header included |
| `SnapReader.header` | `fn(self: @SnapReader) -> SnapHeader` | Version and build id |
| `SnapReader.next` | `fn(self: @&SnapReader) -> Result<Option<SnapRecord>, SnapError>` | The next record, or `None` at the end. An unknown type's body is not parsed |

```ritz
import ritzlib.snapshot
import ritzlib.span { span_from_ptr }

fn main() -> i32
    var buf: [64]u8 = [0; 64]
    var w = match snap_writer(@buf, 1)
        Ok(got) => got
        Err(_) => return 1
    match w.begin(1)
        Ok(_) => pass
        Err(_) => return 1
    match w.put_num(1, 7)
        Ok(_) => pass
        Err(_) => return 1
    let n: i64 = match w.finish()
        Ok(wrote) => wrote
        Err(_) => return 1
    var reader = match snap_reader(span_from_ptr<u8>(@buf[0], n))
        Ok(r) => r
        Err(_) => return 1
    let rec = match reader.next()
        Ok(item) =>
            match item
                Some(found) => found
                None => return 1
        Err(_) => return 1
    var spec: [1]FieldSpec = [
        FieldSpec { tag: 1, name: "n", required: true, kind: FieldKind.Num }
    ]
    var slots: [1]FieldSlot = [
        FieldSlot { present: false, num: 0, at: 0, len: 0 }
    ]
    match snap_fields(rec.body, @spec, @slots)
        Ok(_) => if slots[0].num == 7 then 0 else 1
        Err(_) => 1
```

---

### snapshot_record

**Module**: `ritzlib.snapshot_record`

A record type of a `ritzlib.snapshot` as one table, a `RecordSpec`: its
`tag`, its `name`, its `fields` by name (the field with tag `t` is
`fields[t - 1]`), which of them it `needs` (a bit each), and whether the
record is `required`. Readers decode by it, and `ritzlib.snapshot_schema`
describes it to another build. A new field goes at the end of the table, with
a default where it is read.

`Fields` holds the `MAX_FIELDS` (64) slots of one record. It is large: declare
it once and `load` each record into it.

| Function | Signature | Description |
|----------|-----------|-------------|
| `leading` | `fn(n: i64) -> u64` | A `needs` of the first `n` tags, `n` below `MAX_FIELDS` |
| `need` | `fn(tag: i64) -> u64` | A `needs` of one tag, 1 to `MAX_FIELDS` |
| `needs_tag` | `fn(needs: u64, tag: i64) -> bool` | Whether `needs` has `tag` |
| `put_u64` | `fn(w: @&SnapWriter, tag: i64, value: u64) -> Result<(), SnapError>` | Write a number |
| `put_flag` | `fn(w: @&SnapWriter, tag: i64, on: bool) -> Result<(), SnapError>` | Write a bool as 0 or 1 |
| `put_opt` | `fn(w: @&SnapWriter, tag: u16, value: Option<u64>) -> Result<(), SnapError>` | Write a number, or nothing for `None` |

| Method | Signature | Description |
|--------|-----------|-------------|
| `Fields.load` | `fn(self: @&Fields, body: [u8], record: @RecordSpec) -> Result<(), SnapError>` | Read `body`. `Missing` names a needed field it lacks; `CapExceeded` past `MAX_FIELDS` fields |
| `Fields.opt` | `fn(self: @Fields, tag: i64) -> Option<u64>` | A number, `None` when absent |
| `Fields.num` | `fn(self: @Fields, tag: i64, default: u64) -> u64` | A number, or `default` |
| `Fields.bytes` | `fn(self: @Fields, tag: i64, body: [u8]) -> Option<[u8]>` | Bytes out of `body`, `None` when absent or empty |

---

### snapshot_schema

**Module**: `ritzlib.snapshot_schema`

Whether a build can read the snapshot another build writes, asked before
there is one. Each side describes its records with `schema_put` into a
snapshot of `TAG_SCHEMA` records. A required record or field only one side has
is refused by name; an optional one is skipped or defaulted.

| Function | Signature | Description |
|----------|-----------|-------------|
| `schema_put` | `fn(w: @&SnapWriter, spec: RecordSpec) -> Result<(), SnapError>` | Describe one record type. `CapExceeded` when its field names don't fit |
| `schema_check` | `fn(live: [u8], own: [u8]) -> Result<SchemaMatch, SchemaRefusal>` | How a build described as `own` reads a state described as `live`: the fields `skipped` and `defaulted`. `Malformed`, `Unknown(item)` or `Missing(item)` |
| `SchemaRefusal.describe` | `fn(self: @SchemaRefusal) -> String` | One line naming the record or field |

---

### base64

**Module**: `ritzlib.base64`

RFC 4648 base64 for HTTP Basic auth, data: URLs and PEM tooling, with both the
standard (`+`/`/`) and URL-safe (`-`/`_`) alphabets, padded or unpadded.
Decoding is strict by default: an invalid character, wrong padding or
non-zero trailing bits is a `Base64Error` naming the byte offset.
`base64_decode_lenient` skips ASCII whitespace, so a PEM body decodes without
pre-processing. The value and character maps are computed arithmetically,
with no table indexed by a data byte, so decoding has no cache-timing channel
on key material (AGAST #5246).

| Function | Signature | Description |
|----------|-----------|-------------|
| `base64_encode` | `fn(data: [u8], alphabet: Alphabet) -> String` | Padded encode into a new String |
| `base64_encode_unpadded` | `fn(data: [u8], alphabet: Alphabet) -> String` | Encode with no '=' |
| `base64_encode_into` | `fn(out: [u8], data: [u8], alphabet: Alphabet) -> Result<i64, Base64Error>` | Padded encode into a buffer |
| `base64_decode` | `fn(text: StrView, alphabet: Alphabet) -> Result<Vec<u8>, Base64Error>` | Strict decode into a new Vec |
| `base64_decode_lenient` | `fn(text: StrView, alphabet: Alphabet) -> Result<Vec<u8>, Base64Error>` | Decode, skipping whitespace |
| `base64_decode_into` | `fn(out: [u8], text: StrView, alphabet: Alphabet) -> Result<i64, Base64Error>` | Strict decode into a buffer |
| `base64_encoded_len` | `fn(data_len: i64, padding: Padding) -> Result<i64, Base64Error>` | Characters a byte count encodes to |
| `base64_decoded_len` | `fn(text: StrView, alphabet: Alphabet) -> Result<i64, Base64Error>` | Bytes a text decodes to |

```ritz
import ritzlib.base64

fn main() -> i32
    let text = base64_encode("hello", Alphabet.Standard)
    match base64_decode_lenient(text.as_view(), Alphabet.Standard)
        Ok(bytes) => if bytes.len == 5 then 0 else 1
        Err(_) => 2
```

---

### hex

**Module**: `ritzlib.hex`

Lower- and upper-case hexadecimal for byte spans, with decoding that accepts
either case. A bad digit or an odd digit count is a typed `HexError` carrying
the byte offset; encode and decode each work into a new container or a
caller's buffer (AGAST #5246).

| Function | Signature | Description |
|----------|-----------|-------------|
| `hex_encode` | `fn(data: [u8]) -> String` | Lower-case hex into a new String |
| `hex_encode_upper` | `fn(data: [u8]) -> String` | Upper-case hex into a new String |
| `hex_encode_into` | `fn(out: [u8], data: [u8]) -> Result<i64, HexError>` | Lower-case hex into a buffer |
| `hex_encode_into_upper` | `fn(out: [u8], data: [u8]) -> Result<i64, HexError>` | Upper-case hex into a buffer |
| `hex_push_u64` | `fn(out: @&String, value: u64, min_digits: i64) -> bool` | A number in lower-case hex, zero-padded to `min_digits`, appended; false when `out` could not grow |
| `hex_push_u64_upper` | `fn(out: @&String, value: u64, min_digits: i64) -> bool` | `hex_push_u64` in upper case (`U+00E9`) |
| `hex_decode` | `fn(text: StrView) -> Result<Vec<u8>, HexError>` | Decode into a new Vec |
| `hex_decode_into` | `fn(out: [u8], text: StrView) -> Result<i64, HexError>` | Decode into a buffer |
| `hex_encoded_len` | `fn(data_len: i64) -> Result<i64, HexError>` | Characters a byte count encodes to |
| `hex_decoded_len` | `fn(text: StrView) -> Result<i64, HexError>` | Bytes a text decodes to |

```ritz
import ritzlib.hex

fn main() -> i32
    let text = hex_encode("hi")
    match hex_decode(text.as_view())
        Ok(bytes) => if bytes.len == 2 then 0 else 1
        Err(_) => 2
```

---

### math.round

`ritzlib.math.round` is the IEEE 754 binary64 core that needs no libc: rounding
to an integer, the exact remainders, decomposition, spacing, and the composite
`hypot` / `cbrt` / `fma`. `trunc`, `floor`, `ceil` and `round` are the float
methods of [LANGUAGE_SPEC §7.11](LANGUAGE_SPEC.md#711-float-methods) under a
function's name. Every result is exact where the operation is exact and
rounds once otherwise; infinities, NaN and signed zeros follow IEEE 754 / C
Annex F. It imports nothing, so it builds freestanding.

| Function | Signature | Result |
|---|---|---|
| `trunc`, `floor`, `ceil` | `fn(f64) -> f64` | Round toward zero, down, up |
| `round` | `fn(f64) -> f64` | Nearest integer, ties away from zero |
| `round_half_even` | `fn(f64) -> f64` | Nearest integer, ties to even |
| `fmod` | `fn(f64, f64) -> f64` | `x - trunc(x/y)*y`, sign of `x` |
| `remainder` | `fn(f64, f64) -> f64` | IEEE remainder, nearest quotient, ties to even |
| `frexp` | `fn(f64) -> Frexp` | `.frac` in [0.5, 1) and `.exp`, `x = frac * 2^exp` |
| `ldexp` | `fn(f64, i64) -> f64` | `x * 2^n`, correctly rounded |
| `modf` | `fn(f64) -> Modf` | `.integral` and `.fractional`, each signed like `x` |
| `nextafter` | `fn(f64, f64) -> f64` | The next f64 from `x` toward `y` |
| `ulp` | `fn(f64) -> f64` | Spacing at `x` |
| `hypot` | `fn(f64, f64) -> f64` | `sqrt(x^2 + y^2)` without intermediate overflow |
| `cbrt` | `fn(f64) -> f64` | Cube root, correctly rounded |
| `fma` | `fn(f64, f64, f64) -> f64` | `x*y + z` with a single rounding |

```ritz
import ritzlib.math.round { floor, cbrt, hypot }

fn main() -> i32
    let a: f64 = floor(-2.5)
    let b: f64 = cbrt(27.0)
    let c: f64 = hypot(3.0, 4.0)
    if a == -3.0 and b == 3.0 and c == 5.0
        0
    else
        1
```

`math.exp` (exp/log/pow) and `math.trig` are the transcendental layers on top
of the shared `math.bits` primitives (`frexp`, `ldexp`, `sqrt`).

---

### testlib

**Module**: `ritzlib.testlib`

What a test does besides call the code: scratch files, fixtures, byte
comparisons, and programs run with their output captured. The `expect_*`
functions are test helpers: a failure fails the calling test, at its own line,
so there is no `Result` to match. It re-exports `gvec`, `string`, `strview`,
`span`, `result` and `process`.

| Function | Signature | Description |
|----------|-----------|-------------|
| `expect_bytes` | `fn(got: [u8], want: [u8])` | `got` is `want`, byte for byte; reports the lengths, or the first pair of bytes, that differ |
| `expect_read` | `fn(path: StrView) -> String` | The file's bytes, owned by the caller |
| `expect_write` | `fn(path: StrView, text: StrView)` | Make `path` hold exactly `text` |
| `expect_fifo` | `fn(path: StrView)` | Make a named pipe at `path`, 0600; an entry already there fails the test. Linux only: Harland's pipes have no names |
| `expect_listener` | `fn() -> Socket` | A socket listening on a free loopback port (`local_port()` says which). Linux only, as the next two are |
| `expect_connect` | `fn(port: i32, io_timeout_ms: i32) -> Socket` | A connection to loopback `port` whose reads and writes give up after `io_timeout_ms`; waits up to 5 s for the server to listen |
| `expect_free_port` | `fn() -> i32` | A loopback port nothing listens on, for a server that takes its port as an option |
| `expect_fixture` | `fn(name: StrView) -> String` | The bytes of `test/fixtures/<name>`, from the package the test runs in |
| `expect_fixture_file` | `fn(stem: StrView, ext: StrView) -> String` | The bytes of `test/fixtures/<stem><ext>`, for a case with several files |
| `sandbox_path` | `fn(prefix: StrView, suffix: StrView) -> String` | A scratch path of this process's own under `$TMPDIR`; the test removes what it makes there |
| `sandbox_path_under` | `fn(dir: StrView, prefix: StrView, suffix: StrView) -> String` | `sandbox_path` in `dir` |
| `exec_capture` | `fn(bin: StrView, args: Span<StrView>, env: Span<StrView>, stdin: Span<u8>) -> Result<Captured, Errno>` | Run a program to its end on `stdin`, its stdout and stderr merged |
| `exec_capture_as` | `fn(bin: StrView, args: Span<StrView>, env: Span<StrView>, stdin: Span<u8>, user: u32, group: u32) -> Result<Captured, Errno>` | `exec_capture` with the child run as `user`, `group` its only group (`Command.run_as`), for a test running as root whose permission bits must bind the program. `Err(Perm)` unless the caller is root; `Err(NoSys)` on Harland. A child killed by signal n is `exit_code` 128 + n, with `signaled` 0 |
| `expect_exec` | `fn(bin: StrView, args: [StrView], env: [StrView], stdin: [u8]) -> Captured` | `exec_capture`, failing the test when the program does not start; its exit status is the caller's to check |
| `capture` | `fn(body: fn() -> i32) -> Result<Captured, Errno>` | Run a function in a forked child, its stdout and stderr apart |
| `expect_capture` | `fn(body: fn() -> i32, out: Span<u8>, err: Span<u8>)` | `body` returns 0 having written exactly `out` and `err` |
| `spawn_background` | `fn(program: @&Command) -> Result<Background, Errno>` | Start a server beside the test, in a process group of its own, on `/dev/null`. Dropping the `Background`, or the test dying, kills the group. `b.pid()` is its pid |
| `spawn_background_fn` | `fn(body: fn() -> i32) -> Result<BackgroundFn, Errno>` | Run a function in a forked child beside the test (a writer racing the test's reader). `b.wait()` gives how it ended, its value in `exit_code`. Dropping it collects the child, ending it first if it still runs, and on Linux the child is killed if the test dies. Its output is not read: a body that writes dies of SIGPIPE |
| `buf_eq` | `fn(a: Span<u8>, b: Span<u8>) -> bool` | Same length, same bytes |
| `buf_contains` | `fn(hay: Span<u8>, needle: Span<u8>) -> bool` | `needle` occurs in `hay` |
| `is_mapped` | `fn(addr: i64, len: i64) -> bool` | Every page of the range is mapped |

A `Captured` is the exit `status` and what was written:

| Method | Signature | Description |
|--------|-----------|-------------|
| `c.output` | `fn() -> Span<u8>` | What it wrote on stdout; a view of `c` |
| `c.err_output` | `fn() -> Span<u8>` | What it wrote on stderr |
| `c.says` | `fn(text: StrView) -> bool` | Is `text` somewhere in `c.output()`? |

```ritz
import ritzlib.fs { unlink }
import ritzlib.testlib

[[test]]
fn test_a_saved_file_reads_back() -> i32
    let path: String = sandbox_path("saved", ".txt")
    expect_write(path.as_view(), "two\nlines\n")
    let got: String = expect_read(path.as_view())
    let removed: bool = unlink(path.as_view()).is_ok()
    assert removed, "the scratch file goes away"
    expect_bytes(got.as_view().as_bytes(), "two\nlines\n".as_bytes())
    0
```

---

### testing

`ritzlib.testing` was removed by AGAST #1869. Its helpers (`assert_msg`,
`assert_eq_i64`, `assert_eq_i32`, `assert_not_null`, `assert_null`) are all the
`assert` statement now: a failing `assert a == b` prints both operands, and
`assert` works in any `[[test_helper]]` fn, reporting the calling test's line
(LANGUAGE_SPEC §17.1, §19.2). Tests are run by ritzunit.

```ritz
[[test_helper]]
fn expect_not_null(p: *u8)
    assert p != null, "want ptr"

[[test]]
fn test_addition() -> i32
    let got: i64 = 1 + 1
    assert got == 2, "sum"
    expect_not_null(c"x")
    0
```

---

## Quick Reference

### Import Patterns

```ritz
import ritzlib.sys         # Syscalls
import ritzlib.io          # Console I/O
import ritzlib.string      # String type
import ritzlib.gvec        # Vec<T>
import ritzlib.memory      # malloc/free, Allocator
import ritzlib.fs          # Filesystem
import ritzlib.net         # Networking
import ritzlib.async.tasks # Async server
```

### Common Patterns

**Reading a file**:
```ritz
import ritzlib.fs
import ritzlib.string
import ritzlib.io
import ritzlib.result

fn show_file(path: StrView) -> i32
    var r: Result<String, Errno> = read_file(path)
    match r
        Ok(content) =>
            prints(content.as_view())
            0
        Err(e) => e.code()
```

**Creating a TCP server**:
```ritz
import ritzlib.async_net

fn serve() -> Result<Socket, Errno>
    var srv: Socket = socket_tcp()?
    srv.set_reuseaddr()?
    srv.bind("0.0.0.0", 8080)?
    srv.listen(128)?
    srv.accept()
```

**Using Vec**:
```ritz
import ritzlib.gvec

fn vec_demo() -> i32
    var v: Vec<i32> = vec_new<i32>()
    v.push(42)
    let val: i32 = v.get(0)
    val
```

**Async server with io_uring**:
```ritz
import ritzlib.async.tasks
import ritzlib.net
import ritzlib.result

fn handle_connection(task: @&Task) -> TaskStep
    TaskStep.Done                       # or Pending, once it has submitted I/O

fn run_server(listener: @Socket) -> Result<(), Errno>
    let srv: @&TaskServer = TaskServer.new(listener)?
    let ran: Result<(), Errno> = srv.run(handle_connection)
    srv.free()
    ran
```

---

*This documentation covers ritzlib as of 2026-09-03. Every fenced `ritz` block
above is compiled against the real ritzlib by `tools/check_doc_examples.py` on
every build, so the examples cannot silently rot; the signature tables are
hand-checked against `ritzlib/*.ritz` and are not machine-verified, so the
source files remain the final authority.*
