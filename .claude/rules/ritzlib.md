---
paths:
  - "projects/ritz/ritzlib/**/*.ritz"
---

# Working in ritzlib

Loads when you touch `projects/ritz/ritzlib`. ritzlib is the standard
library and the reference for what idiomatic Ritz looks like: every other
project copies it. It is at zero violations on the conformance report; keep
it there. The core card (`.claude/rules/ritz.md`) applies in full.

```bash
cd projects/ritz
python3 tools/standard_report.py                 # ritzlib, one row per rule
python3 tools/standard_report.py --list <key>    # every site of one rule
make tools-ratchets                              # the pins: they only go down
```

## Adding or changing an API

1. **Text in is a `StrView`, bytes are a `[u8]`, failure is a `Result<T, E>`,
   absence is an `Option<T>`.** No `*u8` + length, no status integer, no
   out-parameter, no `null` return, no new `*_cstr` helper.
2. **An operation on a type this module declares is a method** in its `impl`.
   Constructors may stay free (`vec_new<T>()`, `string_from`): they build a
   value, they don't take one.
3. **A doc comment on every `pub` item**: what it does, each `Err` and when
   `None`, who owns the result. The module's first line is its one-line
   description; `tools/ritzlib_modules.py` holds the README table to it.
4. **A test** in `ritzlib/tests/test_<module>.ritz` that calls it, written
   first, including each failure it can return.
5. **`docs/STDLIB_REFERENCE.md`** gets the entry. Its examples are compiled,
   so a signature change you forget there fails the build.
6. **Port every caller in the same commit** when a signature changes:
   `grep -rn "<name>(" projects/` and fix each one. No compatibility shim
   left behind, no second name for the old shape.
7. **It builds on all three compilers.** `make -C projects/ritz matrix`
   before you push; ritz0 accepting it is not enough.

## The two layers

`tools/ritzlib_layers.py` enforces them in `make tools-unit`.

- **Core**: `bump`, `cmp`, `drop`, `fmt.digits`, `gvec`, `hash`, `hashmap`, `memory`,
  `option`, `ptr`, `result`, `span`, `str`, `string`, `strview`. A core
  module imports only core modules, so a kernel can use it. It reaches the
  platform only through the `ritz_platform_*` hooks.
- **Bare**, the heap-free part of core: `cmp`, `fmt.digits`, `option`,
  `result`, `strview`. These import only each other.
- Everything else is **hosted** and may use `sys`, `fs`, `net`, `uring`.

A new import from a core module into a hosted one is a reject, however
convenient.

## The three tiers

Core, bare and hosted say what a module may import. The three tiers
are a different cut: who may call what on a hosted target
(Linux, Windows, Harland for a native program). POSIX_PERSONALITY.md §5.2 is
the same table.

- **Portable API**: `ritzlib.fs`, `io`, `process`, `time`, `net`, `random`,
  `path`, and the other modules whose signatures match on every target.
  Applications import these.
- **Platform backend**: `ritzlib.sys` and the `[[target_os]]` code behind
  the portable API. Linux numbers on Linux, the Harland ABI on Harland,
  and on Windows kernel32 through `ritzlib.windows.nt`: there `syscall0..6`
  are functions that call it and answer as a Unix kernel would. Ritzlib
  only.
- **Platform-only extras**: `ritzlib.harland.*`, `ritzlib.linux.*` and
  `ritzlib.windows.*`, each gated by `[[target_os]]`. Programs that are
  deliberately not portable.

Application code does not call `syscall0`..`syscall6` or
`__syscall0`..`__syscall6`, and it does not name a raw `SYS_*` constant
from `ritzlib/sys.ritz`. `tools/test_raw_syscall.py` (collected by
`make tools-unit`) fails when a file outside ritzlib newly does either,
and the allowlist only shrinks. Nor does it write `asm`: `ritzlib.cpu`
holds the TSC, CPUID, `pause` and the optimisation barriers, and
`tools/check_duplicates.py` fails on an `asm` block outside ritzlib, the
kernel and the compilers. Both read `tools/raw_allowlist.py`, the
exceptions with their reasons.

## The raw boundary

`sys.ritz`, `net.ritz` and `uring.ritz` hold the raw `sys_*` calls: they take
raw pointers and return the kernel's integer, and they are marked
`standard-exempt-file(sys_*)`. Everything above converts, once:

- an errno becomes a `Result<T, Errno>` at the wrapper that made the call
  (`errno_check`, and the helpers in `fd.ritz`);
- a path arrives as a `StrView` and the wrapper makes the NUL-terminated
  copy; no caller passes `c"..."`;
- a kernel out-pointer (`pipe(2)`'s fds) becomes a returned struct (`Pipe`).

App code never calls a `sys_*` function. If it would have to, the wrapper is
what is missing: add it here.

## Exemptions

A raw pointer, a status return or an allocation that is right by nature is
marked where it is, with the counting rule and a reason a reviewer can check:

```text
# standard-exempt: raw-ptr-param, ptr-len-param: the write(2) syscall ABI
pub fn sys_write(fd: i32, buf: *u8, n: i64) -> i64
```

- The comment goes directly above the `fn`. A whole-module exemption is
  `# standard-exempt-file: <keys>: <reason>` in the file's leading comment.
- An unknown key or a reason under 12 characters counts as
  `exempt-malformed`, which is pinned at zero.
- Exempting an API does not bless its callers: `tools/test_standard_callers.py`
  pins how many call sites outside ritzlib use each exempt function, and that
  pin only goes down. Raise it only in the commit that newly exempts the
  function, naming it. The `c"` pin never rises.
- An exemption is not a way to ship C. If the function could take a `StrView`
  or return a `Result`, it does.

## A library does not end the program

Return the failure. `sys_exit` appears in ritzlib in two places only, each
exempt with its reason: a forked child before `exec`, and `m[k]` on a missing
key, which the language says must not return (status 101). "Get or die"
helpers belong to programs.
