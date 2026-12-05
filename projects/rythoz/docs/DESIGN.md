# Rythoz: a Python implementation in Ritz

Rythoz is Python written in Ritz, with CPython as its reference and CPython's
own test suite as the bar. It is a standalone application in the monorepo:
`projects/rythoz`, listed in `rz.toml`'s `[workspace.exclude]`, built and
tested by the builder matrix after merge, non-blocking, with failures filed in
AGAST (epic #5182, package card #5194). This document is the design; the code
lands one milestone at a time.

The governing rule is Ritz's own: no concessions. If Rythoz needs a thing,
the thing is built in Ritz or in ritzlib with tests, not worked around in
generated output. The design follows `.claude/skills/ritz/` — `design.md` for
where code lives and how it is shaped, `ownership.md` for values and handles,
`safety.md` for hostile input and integer arithmetic.

## 1. The pin, and what "compatible" means

**Pinned release: CPython 3.15.2** (released 2026-10-25, the current stable
3.x at the time of writing). The pin is one constant, `COMPAT_VERSION` in
`projects/rythoz/lib/compat.ritz`, which `sys.version` reports; a test fails
if the constant, the vendored `Lib`, and the binary's reported version
disagree.

Rythoz reports the emulated version in `sys.version_info` and `sys.version`,
because libraries branch on it, and reports its own identity in
`sys.implementation`:

```text
sys.version_info        -> (3, 15, 2, "final", 0)
sys.implementation      -> name="rythoz", cache_tag="rythoz-315",
                           version=<rythoz's own version>,
                           hexversion=<rythoz's own>
platform.python_implementation() -> "Rythoz"
```

"Compatible" means these three things, in order:

1. **Language and library semantics** of the 3.15 reference manual, with
   CPython's behaviour winning where the manual is silent. This includes the
   grammar additions the pin carries: `match`/`case` (PEP 634), f-strings
   (PEP 701), type parameters and the `type` statement (PEP 695), template
   strings (PEP 750), deferred annotations (PEP 649/749), bracketless
   `except` (PEP 758), unpacking in comprehensions (PEP 798) and `lazy`
   imports (PEP 810).
2. **`Lib/test` via `test.regrtest`**, unmodified, against the vendored
   `Lib/`. Its pass rate is the project's external scoreboard, tracked per
   milestone and never allowed to fall.
3. **Differential tests against the pinned CPython**, for everything the test
   suite does not pin down: same stdout, stderr (modulo addresses, `id()`,
   timings and paths), exit status, and exception type/message where code can
   observe them.

Not compatible, by design: CPython bytecode and `.pyc` files, the C ABI, the
in-memory object layout, and implementation limits that are not documented
behaviour. Rythoz gets its own bytecode magic (`rythoz-315`), never reads a
CPython `.pyc`, and never writes one a CPython could read.

## 2. Front end: grammar, lexer, AST, symbol tables, compiler

### 2.1 The grammar is generated, never hand-written

The parser is generated from `projects/rythoz/grammars/python.grammar` by the
Ritz parser generator (#5180). The generator starts as the byte-identical port
of `ritzgen_py` for the Ritz grammar; Python needs a PEG mode on top of that
BNF core. The required extensions are part of the YM1 cards, built in the
generator and its grammar, never in generated output (design.md, "No
Concessions", *generator* case):

- **Ordered choice and PEG lookahead.** Python's grammar is PEG (PEP 617):
  alternatives are tried in order, `?`, `*`, `+`, `&` (positive) and `!`
  (negative) lookahead. The generator emits a backtracking recogniser with
  memoisation at rule entry, so a rule is computed once per input position.
- **Left recursion with seed growing.** CPython's expression rules are left
  recursive. The generator implements the standard seed-growing algorithm;
  the grammar stays as written in CPython's `Grammar/python.gram`.
- **Soft keywords.** `match`, `case`, `_`, `type` and (3.15) `lazy` are
  identifiers except in the positions their grammar rule gives them. The
  lexer emits them as `NAME`; the generated parser retries them as keywords
  only at those positions.
- **`INDENT` / `DEDENT`.** The lexer, not the grammar, produces them. The
  grammar rules consume `INDENT`, `NEWLINE`, `DEDENT` and `ENDMARKER` like
  any other token.
- **f-strings and t-strings.** PEP 701 makes f-strings grammar, not a
  pre-pass: the tokenizer emits `FSTRING_START`, `FSTRING_MIDDLE`,
  `FSTRING_END` and ordinary tokens for each replacement field, with a mode
  stack so quotes may nest and reuse the opener (3.12+). PEP 750 adds the
  same for `t`-prefixed template strings. The grammar has explicit
  `fstring`/`tstring` rules; the mode stack is a lexer state, not a parser
  hack.
- **Token-precise positions.** Every node records `lineno`, `col_offset`,
  `end_lineno`, `end_col_offset`; `SyntaxError` and tracebacks depend on them.

### 2.2 Lexer

The tokenizer follows CPython's rules and emits a token stream with
`ENCODING`, `NEWLINE`, `INDENT`, `DEDENT`, `NAME`, `NUMBER`, `STRING`,
`FSTRING_*`/`TSTRING_*`, `OP`, `COMMENT` (skipped) and `ENDMARKER`:

- implicit line joining inside `()`, `[]`, `{}`; explicit `\` joining;
  blank and comment-only lines do not produce `INDENT`/`DEDENT`;
- a `coding:` cookie and a UTF-8 BOM; universal newlines; 3.15's UTF-8
  default for I/O (PEP 686) does not change source decoding;
- identifiers use Unicode `ID_Start`/`ID_Continue` (PEP 3131) and
  `XID_Start`/`XID_Continue` for normalization, from ritzlib's U1 tables
  (#5200);
- numeric literals in every base, underscores, imaginary and float forms;
  a decimal `int` literal is parsed straight into a `BigInt`, so a literal
  is never rounded through `i64`.

### 2.3 Nesting caps

The parser, the AST walker and the compiler recurse, and Ritz's stack is
finite. Three named limits bound hostile input, checked before recursing or
allocating (`safety.md`: cap every depth that comes from input):

| Limit | Value | What it mirrors |
|---|---|---|
| `MAX_PAREN_DEPTH` | 200 | CPython's tokenizer `MAXLEVEL`, `"too many nested parentheses"` |
| `MAX_INDENT` | 100 | CPython's tokenizer `MAXINDENT`, `"too many levels of indentation"` |
| `MAX_NEST_DEPTH` | 200 | AST/compiler recursion, below the Ritz stack budget for one request |

Exceeding a limit is a `SyntaxError` (or `IndentationError`) with CPython's
message shape, never a crash and never a stack overflow. `MAX_NEST_DEPTH` is
a single constant used by both parser and compiler, so a source file cannot
pass parsing and then exhaust the stack during code generation.

### 2.4 AST, symbol tables, compiler

- **AST.** Mirror CPython's `ast` node shapes and field names so `ast`,
  `ast.dump`, `compile(..., PyCF_ONLY_AST)` and tools built on them can work.
  This is a compatibility surface, not an implementation detail.
- **Symbol tables.** Implement CPython's scopes and bindings: module,
  function, lambda, class, comprehension; `global`/`nonlocal`; free and cell
  variables; the implicit `__class__` cell for zero-argument `super`; PEP 695
  type-parameter scopes. `symtable` is a thin view over this.
- **Compiler.** Emit Rythoz bytecode (section 3) with a code object carrying
  `co_code`, `co_consts`, `co_names`, `co_varnames`, `co_cellvars`,
  `co_freevars`, `co_exceptiontable`, `co_linetable` (PEP 626 line numbers),
  `co_flags`, `co_stacksize`, `co_filename` and `co_firstlineno`. Constant
  folding uses checked integer arithmetic and `BigInt`; a huge folded literal
  obeys `sys.set_int_max_str_digits` (default 4300 digits, the conversion
  limit exposed since 3.11).
- **Compile-time errors are diagnostics first.** A `SyntaxError` names the
  file, line, column and source text; the parser and compiler produce the
  same class of message as CPython for the same input. `Lib/test` asserts on
  many of these.

## 3. Virtual machine: the specialising adaptive interpreter

Rythoz targets the CPython 3.11+ execution model, not CPython's opcode
numbers. The bytecode is our own wordcode with the same *shape*; a CPython
`.pyc` is never accepted.

### 3.1 Wordcode and inline caches

- One instruction is a fixed-width code unit: opcode + argument, with
  `EXTENDED_ARG` for wide arguments. Each instruction may be followed by a
  fixed number of **inline-cache** code units, in the same code array.
- A code object carries an adaptive flag and a warm-up counter. The generic
  instruction runs first; after enough executions the VM rewrites it into a
  **specialised** instruction whose cache slots hold the type, descriptor or
  version it saw.
- **Version tags guard every cache.** A type, module dict and function carry a
  version; a cached entry names the versions it relied on. Mutating the type
  (adding an attribute, rebinding a method) bumps the version, and the entry
  fails its guard and deoptimises to the generic instruction. Correctness
  never depends on a cache hit.
- Tracebacks, `dis` and `sys.monitoring` report the *unspecialised*
  instruction, as CPython does, so behaviour is identical with quickening on
  or off. A test runs the same corpus with specialisation forced off and on
  and diffs the results.

### 3.2 Specialised families

The first families, each with its own cache layout and tests:

| Family | Specialisations |
|---|---|
| `BINARY_OP` | small-int `+ - * // % << >> & \| ^`, float arithmetic, `str` concat/repeat, sequence repeat, in-place variants |
| `COMPARE_OP` | small-int and float ordering, identity, `in`/`not in` on sequence and mapping |
| `LOAD_ATTR` / `STORE_ATTR` | instance slot by shape offset, data descriptor, class attribute, module attribute |
| `LOAD_GLOBAL` | module dict hit, builtins dict hit, missing |
| `LOAD_METHOD` / `CALL` | bound Python method, builtin/C function, class call, `**kwargs` path |
| `FOR_ITER` / `UNPACK_SEQUENCE` | list, tuple, iterator, sequence fast paths |
| `TO_BOOL` / `UNARY_NOT` | small int, container truthiness |
| `LOAD_FAST` / `STORE_FAST` | unboxed local when the frame can prove it (later; correctness first) |

The family list is data: a table in `lib/vm/families.ritz` names, for each
specialisation, its cache width, guard and deopt target. Adding one is a
table entry plus its generated handler, not a new branch in the interpreter
loop.

### 3.3 Frames, exceptions, generators

- **Frames.** A frame holds the code object, `localsplus` (arguments,
  locals, cell/free vars), a value stack, the instruction pointer and the
  generator state. There is no block stack: exceptions use tables.
- **Zero-cost exceptions.** Each code object carries a sorted table of
  `(start, end, target, depth, push_lasti)` ranges. Raising walks the table
  for the faulting offset; the handler restores the value-stack depth and,
  if the entry says so, pushes the faulting offset for the traceback. This
  replaces per-`try` bytecode and is what makes `try` free on the happy path.
- **The exception model.** `BaseException` hierarchy, `__cause__`,
  `__context__`, `__suppress_context__`, `add_note`, tracebacks with
  PEP 657 positions, `ExceptionGroup`/`except*`, `raise ... from ...`, and
  `RERAISE`/`PUSH_EXC_INFO`/`POP_EXCEPT` semantics as in 3.11+.
- **Generators and coroutines.** `RETURN_GENERATOR`, `YIELD_VALUE`, `SEND`,
  `GET_YIELD_FROM_ITER`, `CLEANUP_THROW`: a suspended generator's frame is a
  heap object with `gi_frame`, `send`, `throw`, `close`; `StopIteration` /
  `GeneratorExit` follow PEP 479 and PEP 342. `async`/`await` compile to the
  same machinery; `asyncio` is pure Python over `select`/`_socket` and comes
  with the platform milestone.
- **Threads.** One global interpreter lock per process, as in the pinned
  CPython. It is what makes plain refcounts safe and is a stated non-goal to
  remove (section 8). `_thread` and `threading` arrive with YM6.

## 4. Object model

### 4.1 Values: small integers immediate, everything else a heap handle

A Python value is one machine word. The low bits are a tag: tag 0 is a signed
small integer (the other 63 bits, so `-2**62 .. 2**62-1` never allocate);
every other tag names an object in the VM heap. `None`, `True`, `False`,
small-int interning and interned identifiers are immortal objects (PEP 683),
so their refcount never moves.

The rest of the runtime sees a typed view, not the raw word:

```ritz
# rythoz/src/value.ritz: the value and handle the interpreter passes.

# A heap object is named by a handle, never a raw pointer. The heap owns the
# object and `Heap.deref` rejects a handle whose slot has been freed.
pub struct ObjId
    index: u32
    kind: ObjKind             # a debug build checks this on deref

# One heap object's kind. The payload layout is the kind's own concern; a
# handle carries the kind so deref can reject a wrong or freed slot.
pub enum ObjKind: u8
    Int = 0
    Float = 1
    Str = 2
    Bytes = 3
    Tuple = 4
    List = 5
    Dict = 6
    Set = 7
    Function = 8
    Type = 9
    Generator = 10
    # ... one variant per heap kind

# A Python value: the fixnum range as an immediate, everything else through
# the heap. Python's `int` is the union: a `SmallInt` is an int too, and an
# arithmetic result that leaves the range is promoted to a heap `Int`.
pub enum Value
    SmallInt(i64)
    Heap(ObjId)
```

The bit layout lives in one module with its own tests; no other file shifts a
`Value`. `int` values outside the fixnum range are `BigInt` from ritzlib
(#5186), never a converted `i64`.

### 4.2 Types and attribute lookup

- A type object holds its name, bases, MRO, dict, flags and special-method
  slots. `MRO` is C3 linearisation, computed once and cached.
- Lookup is CPython's protocol: a data descriptor on the type, then the
  instance dict/shape, then a non-data descriptor or class attribute, then
  `__getattr__`; special methods are looked up on the type, never the
  instance. `__set_name__`, `__init_subclass__`, `__prepare__` and metaclass
  `type` are part of YM2.
- Instances with a `__dict__` use a **shape** (hidden class): a tree of
  transitions keyed by attribute name, shared by objects with the same
  attribute layout. Attributes live in the instance's storage slots; the
  `__dict__` view is materialised on demand, as CPython's key-sharing dict
  does. `LOAD_ATTR` caches the shape and slot offset, guarded by the shape's
  version.
- A `__slots__` class uses fixed slots and has no instance dict. `property`,
  `staticmethod`, `classmethod` and plain functions are descriptors.

### 4.3 Text, numbers, containers

- **`str`** uses PEP 393 compact representations: one of three character
  widths plus an ASCII flag, so a Latin-1 string costs one byte per code
  point. The hash is cached. A UTF-8 view is produced and cached at the
  boundaries that need it (I/O, paths, `sys.argv`), because Ritz itself is
  UTF-8. Case mapping, `casefold`, category tests and identifier properties
  come from ritzlib U1 (#5200); normalization is U2 (#5204). Iteration is
  over code points; indexing is O(1) on the compact representation.
- **`int`** is a `SmallInt` or ritzlib `BigInt` with Python's floor division,
  infinite two's-complement bitwise operations, checked shifts and
  `bit_length`, all in the one type. `bool` is a subtype of `int` with
  singleton `True`/`False`. No Python integer operation uses Ritz's trapping
  `+ - *`: the fast path checks overflow and promotes, or returns a
  `MemoryError`/`OverflowError` through the normal exception path.
- **`float`** is IEEE-754 binary64. `repr`/`str` is the shortest decimal that
  round-trips, and `float(string)` is correctly rounded, both from ritzlib F1
  (#5185); Rythoz supplies Python's presentation rules (fixed vs exponent
  thresholds) on top.
- **Containers.** `tuple` is immutable, `list` an over-allocated vector,
  `dict` insertion-ordered with CPython's compact index+entries layout,
  `set`/`frozenset` a hash table over the same hash/equality protocol.
  `bytes`, `bytearray` and `memoryview` are their own kinds; `memoryview`
  is needed for `_struct` and buffer-aware pure-Python code.
- **Functions and code.** A function object holds a code object, globals,
  defaults, keyword defaults, closure cells and (lazily, PEP 649) an
  annotation function. Classes are built by `__build_class__`; decorators,
  comprehensions (compiled as nested functions) and `yield` inside them follow
  CPython.

## 5. Memory: reference counting plus a cycle collector

Rythoz matches CPython's observable memory behaviour, because real code
depends on it: objects die when the last reference goes, `__del__` runs then,
and a cycle is collected by the cyclic GC, not leaked.

### 5.1 Object header and reference counting

```ritz
# rythoz/src/object.ritz: the header every heap object begins with.

# Immortal objects never reach zero and skip every refcount write.
pub const IMMORTAL_REFCOUNT: i64 = 0x7FFFFFFFFFFFFFFF

# Every heap object begins with this header. The type and kind decide how it
# is traced; the flags are the collector's and the finaliser's.
pub struct ObjHeader
    type_id: TypeId
    refcount: i64              # never allowed to overflow: an i64 count
    kind: ObjKind
    flags: ObjFlags

# Header state that outlives a single collector pass.
pub enum ObjFlags: u8
    Normal = 0
    Immortal = 1 << 0          # PEP 683: singletons, interned strings
    InCycle = 1 << 1           # marked by the collector in this pass
    Finalized = 1 << 2         # `__del__` has run (PEP 442)
```

- Every owned reference increments; every release decrements; the last
  decrement runs `tp_dealloc`, which drops the object's references, then
  returns the slot to its size class. The calling convention is explicit:
  the VM stack and locals own their values, a container owns its items, and a
  borrow exists only while its owner is live.
- **Immortal objects** (PEP 683) are the singletons, the interned small ints
  and interned identifiers; their refcount is never read or written.
- **Finalisation** follows CPython: `__del__` runs exactly once, during the
  decrement that reaches zero, in the same order a CPython program would see.
  Resurrection is allowed and handled by re-checking the refcount after the
  finalizer.
- Allocation goes through size-class arenas; a large object gets its own
  mapping. A failed allocation returns `MemoryError` through the exception
  path, never a process abort.

### 5.2 Arena handles

Following design.md §5 and ownership.md, the heap owns the objects and the
runtime refers to them by `ObjId` handles, not raw pointers: the slot table
is the single owner, handles are copy types, and every dereference checks
liveness. Ritz's own `Drop` is used for host-side data (the compiler's
strings and vectors); the Python heap's lifetime is the interpreter's, so it
is a type that owns its raw memory and exposes only safe operations. This is
also what lets the heap move to a different allocator, or a moving collector,
without touching the VM.

### 5.3 The cyclic collector

The 3.15 pin is significant here: 3.14 briefly shipped an incremental
collector and 3.15 reverted to the **generational** collector. Rythoz
implements the generational collector:

- three generations, threshold-driven promotion, the young generation
  collected most often;
- trial deletion over tracked container kinds (subtract the references the
  candidate set holds internally, find what remains unreachable, then drop
  them) — the CPython algorithm, not a naive mark-sweep that would break
  finalizer order;
- PEP 442 finalisation: `__del__` on a cycle runs during collection,
  resurrection works, and `gc.garbage` is not used for ordinary cycles;
- `gc.collect`, `gc.get_objects`, `gc.get_referrers`, `gc.freeze`,
  `gc.set_threshold`, and `_weakref` with callbacks.

The collector and the refcount paths are one subsystem: a test that disables
the collector and one that forces a collection after every allocation must
both pass the same corpus.

## 6. Standard library

### 6.1 Reuse CPython's pure-Python `Lib/`

Rythoz does not rewrite the standard library. It vendors CPython 3.15.2's
`Lib/` **verbatim**, under the PSF licence, at:

```text
projects/rythoz/vendor/cpython/
    PIN                 # 3.15.2, release URL, SHA-256 of the tarball
    LICENSE             # PSF-2.0, unmodified
    Lib/                # CPython 3.15.2's Lib, including Lib/test
    patches/            # local patches, one file each, with a reason
```

`tools/vendor_python.py` (a host tool) verifies `PIN`, unpacks the tarball,
applies `patches/` in order, and copies `Lib/`. It fails if the tree differs
from what it would produce; a `regen-check`-style test keeps vendoring
honest. `Lib/` is never hand-edited; a change is a patch file with a reason.
The plan is to keep patches at zero for as long as possible, and upstream
anything that is not Rythoz-specific.

The implementation ships those sources in the binary/installation exactly as
CPython ships them, so `inspect.getsource`, `linecache` and tracebacks over
stdlib code work.

### 6.2 The C modules, reimplemented in Ritz in priority order

CPython's `Lib/` imports C accelerator modules. Where CPython already has a
pure-Python fallback (for example `json`'s scanner, `pickle`, `datetime`,
`decimal`, `csv` has none), Rythoz uses it first so imports succeed; the
modules below are then implemented in Ritz so the acceleration and the
C-level semantics match. Priority is by how much `Lib/test` and ordinary
programs need them:

| Priority | Module | Ritz base | Milestone |
|---|---|---|---|
| 1 | builtins core (`object`, `type`, `super`, `getattr`, `iter`, exceptions, `__build_class__`), `sys`, `_imp` | VM | YM1-YM2 |
| 1 | `_io` (`FileIO`, `BytesIO`, `StringIO`, buffered/text wrappers) | `ritzlib.fd`, `io`, `buf` | YM2 |
| 1 | `_codecs` (`utf-8`, `latin-1`, `ascii`, `utf-16`) | `ritzlib.utf8` | YM2 |
| 1 | `_weakref` | VM + GC | YM3 |
| 2 | `posix`/`os`, `posixpath` over it | `ritzlib.sys`, `fs`, `process`, `path` | YM4 |
| 2 | `_collections` (`deque`) | `ritzlib.gvec`, `hashmap` | YM4 |
| 2 | `_struct` | Ritz over `int.to_bytes`/`memoryview` | YM4 |
| 2 | `_json` | `ritzlib.json`, with Python's exact error messages | YM4 |
| 2 | `math` | Ritz, libm only where a correctly-rounded primitive needs it (FFI boundary) | YM4 |
| 2 | `_time` | `ritzlib.time`, `sys` | YM4 |
| 2 | `_functools`, `itertools`, `_operator` | Ritz | YM4 |
| 2 | `unicodedata` | U1 (#5200), U2 (#5204) | YM4 |
| 2 | `_random` | `ritzlib.random` | YM4 |
| 3 | `_sre` | a backtracking SRE bytecode VM in Ritz (6.3) | YM4 |
| 3 | `_sha*`, `_hmac`, `_hashlib` | `projects/cryptosec` | YM5 |
| 3 | `_zlib` and gzip | `projects/squeeze` (deflate/inflate/zlib/gzip); bz2/lzma later | YM5 |
| 4 | `_socket`, `select`, `_ssl` | `ritzlib.net`, cryptosec | YM6 |
| 4 | `_thread` (GIL), `threading` then pure Python | VM | YM6 |
| 4 | `marshal` (our cache format is separate) | Ritz | YM4-YM5 |
| later / decision | `_datetime`, `_decimal`, `_sqlite3`, `_ctypes`, `_posixsubprocess`, `fcntl`, `termios`, `mmap`, `resource`, `pwd`/`grp` | pure-Python fallbacks first; `_ctypes` is a non-goal (8) | after YM5 |

### 6.3 `_sre`: not `ritzlib.regex`

`ritzlib.regex` is a Pike VM: linear time, no backtracking, and explicitly
no backreferences, lookaround, counted repeats or lazy quantifiers. Python's
`re` needs all of them, and CPython's own pure-Python `re` already parses
patterns and compiles them into **SRE bytecode** before calling `_sre`. So:

- **Decision: implement `_sre` as a backtracking SRE-bytecode VM in Ritz.**
  It executes the instruction set that the vendored `re._compiler` emits,
  with `SRE_Match`, `SRE_Pattern`, `SRE_Scanner`, groups, `lastindex` and the
  case-insensitive/locale/verbose flags. The Python-facing parser and
  compiler are CPython's, unmodified.
- `ritzlib.regex` stays the general-purpose engine for Ritz code (Vim/POSIX
  dialects, linear time). It is not extended with a backtracking tier: SRE
  bytecode is a different contract with different semantics, and encoding it
  into the Vim/ERE engine would be a second, worse copy of the same work.
  If a future Ritz API needs Python-syntax regex, it can reuse the `_sre`
  engine rather than grow a third.

### 6.4 Imports and the parse cache

- A native importer in Ritz implements finders and loaders: `sys.path`,
  `PYTHONPATH`, `PYTHONHOME`, `-I`, `.pth` later, namespace packages,
  `__init__.py`, `__main__` and `-m`.
- Source is parsed and compiled to our own cache format under
  `__pycache__/name.rythoz-315.pyc`; the header carries the Rythoz magic, the
  source mtime/size and the compile flags. A CPython `.pyc` is ignored, never
  read.
- The pure-Python `importlib` package is layered on the native core once the
  bootstrap modules exist, so `importlib`, `importlib.metadata` and
  `importlib.resources` work for vendored and user packages.

## 7. Building and validating

### 7.1 Package and build

`projects/rythoz` has one `[[bin]]` (`rythoz`), one `[[lib]]` for the
embeddable runtime (the VM, object model, heap and compiler), `lib/` and
`src/main.ritz`, tests under `test/`, and `docs/`. It is in
`[workspace.exclude]`; `./rz test --all` does not run it. The builder matrix
builds it inside the published builder image after every merge to main,
non-blocking; a failure files or updates one AGAST task tagged with the
epic, deduplicated by package and first failing test (#5194).

CLI: `rythoz [-c cmd | -m module | script.py | -]`, `--version`, `-X`
options, `-I`, and a REPL later. `sys.argv`, `sys.executable`,
`sys.path[0]` and `sys.flags` match CPython for the same invocation.

### 7.2 The three test lanes

1. **Unit and integration** in `projects/rythoz/test/`, run by
   `./rz test rythoz`: lexer/parser/AST/compiler golden tests, VM semantics,
   object-model tests, refcount and GC tests, and the stdlib accelerators.
2. **Differential** in `test/diff/`: each program runs under the pinned
   CPython and under Rythoz; stdout, the final stderr line (the exception
   type and message) and the exit status must agree, under a deadline and a
   memory cap. `test/diff/known-failures.toml` lists the programs expected to
   differ today, one entry per program citing the owning AGAST ticket; the
   list only shrinks, and a listed program that starts matching fails the
   run. A generator produces random valid programs from the grammar for the
   same comparison, which catches parser and compiler disagreements the
   curated corpus misses.
3. **Regrtest** (`Lib/test`) with the vendored sources: `rythoz-runner
   --libtest` runs `python -m test` per module, classifies pass/fail/skip,
   writes a JSON report and diffs it with a previous run. A versioned skip
   list names only platform/C-API features this design excludes or has not
   reached, each with a reason and the milestone that removes it. A
   pass-count ratchet never goes down; raising it is part of a milestone's
   done-when.

`rythoz --reference` runs the same lanes against CPython itself and
cross-checks every verdict with regrtest's JUnit report, so a harness bug
shows up as a disagreement rather than as a false pass.

Memory tests run under valgrind (and the builder image's sanitizers where
available): a leaked cycle, a double release or an object freed while a
handle lives fails the run. Performance is measured only from YM5, against
the same pinned CPython, as a ratio on a `pyperformance` subset — no absolute
numbers before the specialising interpreter is complete.

## 8. Explicit non-goals, and what would change to add each

These are out of scope until the milestones above are done. Each has a clear
entry point, so this is a parking place, not a wall.

- **CPython C extension API** (the `PyObject*` ABI: numpy, Cython, most
  third-party C accelerators). Rythoz objects are handles in a heap, not
  pointers with a CPython layout, so a C extension cannot be binary
  compatible. Adding it would require: a compatibility object layout and
  header, a GIL-preserving entry point, `PyArg_Parse*`/`PyBuildValue`,
  the buffer protocol, capsules, `PyTypeObject` slots, and extension-module
  importers. The alternative is the HPy API, which is designed to be
  implementation-independent; that is the recommended long-term direction if
  the compatibility pressure appears.
- **JIT.** The specialising interpreter is the performance baseline. Adding a
  JIT later means a uop/superinstruction layer above the bytecode, deopt
  metadata at guards, and executable memory (W^X mapping) — CPython's
  copy-and-patch design is the closest fit, with `projects/rllvm` as the
  option for a fuller backend. Nothing in the VM forbids it, because every
  optimisation is guarded and can deoptimise.
- **Free-threading** (PEP 703, no GIL). Plain refcounts are not thread-safe
  and the design relies on the GIL. Adding it would replace refcounting with
  atomic/biased reference counts or a tracing collector, make inline caches
  and version tags thread-safe, and change the finalisation protocol. One
  interpreter per process, with threads under a GIL, is the target.
- **CPython bytecode/`.pyc` compatibility** and **CPython memory layout**.
  Never a goal; the cache format and magic are ours.
- **`ctypes`/`cffi` and arbitrary native calls** until the C ABI question is
  decided; the stdlib tests that need them are on the skip list.

## 9. Milestones

Each milestone is a set of AGAST cards under epic #5182, with a done-when
that is measured, not asserted. The first cards listed are proposals for
Aaron to approve; names, not commitments.

### YM0 — Package and harness (card #5194)
- Done when: `./rz build rythoz` and `./rz test rythoz` pass; the builder
  matrix builds it after merge without gating; `rythoz --version` reports the
  3.15.2 pin; the vendoring tool reproduces `Lib/` from `PIN`.
- First cards: skeleton (X0, in flight), vendor tool and PIN, differential
  harness skeleton, regrtest runner skeleton.

### YM1 — Expressions, functions, control flow
- Lexer with `INDENT`/`DEDENT`, f-strings and PEP 695 type syntax; PEG mode
  in ritzgen; AST and symbol tables; a bytecode compiler and a core VM;
  `SmallInt`/`BigInt`, `float`, `str`, `bytes`, `list`, `tuple`, `dict`,
  `set`; functions, closures, comprehensions, `for`/`while`/`if`, `print`.
- Done when: the differential corpus of expressions, recursion, closures and
  comprehensions matches CPython; `test_grammar` (parser-selected cases) and
  the first `test_syntax` tests pass; parsing a deeply nested hostile file
  raises `SyntaxError` at the named cap.
- Status (audit #5769, ritz0 build, CPython 3.15.2): **not met**.

  | Criterion | Result |
  |---|---|
  | Differential corpus (`rythoz --diff`) | 14 programs: 0 pass, 14 xfail, 0 fail; all 14 parse, analyse and compile; none run (#5780) |
  | `test_grammar` | not run (needs #5780); `test_grammar.py` parses to line 1988, `await` (YM2) |
  | `test_syntax` | not run (needs #5780); `test_syntax.py` parses, compile stops at a bytes literal |
  | Hostile nesting cap | met: `test_parse.ritz` hostile cases, 24/24 pass |
  | Unit suite (`./rz test rythoz`) | 37 files, 509 tests pass |
  | ritz1_bootstrap build | fails, 11 files (#5666) |
- First cards: grammar file + PEG generator extension, tokenizer, AST,
  symtable, compiler, VM dispatch, integer arithmetic (uses #5186), float
  repr (uses #5185), string kind (uses #5200), builtins subset.

### YM2 — Classes, exceptions, generators
- Type objects and C3 MRO, descriptors, shapes, `__slots__`, metaclasses;
  exception tables and the full try/`except*` model; generators,
  `async`/`await`; `with`, decorators, `super`; `_io` and `_codecs`; the
  native importer enough to import pure-Python modules.
- Done when: `test_types`, `test_exceptions`, `test_generators`, `test_with`,
  `test_descr`, `test_super` and the pure-Python parts of `test_import` pass;
  a class-heavy differential corpus matches CPython.
- First cards: type object/MRO, attribute lookup and descriptors, shapes,
  exception tables, generator frames, import core, `_io`, `_codecs`.

### YM3 — Memory: refcounts, GC, weak references
- Refcount discipline across the VM and containers, immortal objects,
  generational cycle collector with PEP 442 finalisation, `_weakref`, `gc`.
- Done when: `test_gc`, `test_weakref`, the finaliser tests inside `test_gc`
  and the refcount stress corpus pass; valgrind reports no leaks or invalid frees over the
  differential corpus; collector-on and collector-off runs agree.
- First cards: header/refcount, raw allocator and size classes, cycle
  collector, finalizers/resurrection, weakrefs, `gc` module, leak harness.

### YM4 — Imports and the pure-Python standard library
- Full importer and parse cache; the priority-1 and priority-2 accelerators
  from 6.2; `_sre`; `unicodedata`; `datetime` on CPython's pure fallback.
- Done when: `test_io`, `test_os`, `test_json`, `test_struct`, `test_math`,
  `test_time`, `test_re`, `test_unicode`, `test_collections`, `test_datetime`
  pass; the regrtest pass-count ratchet reaches the YM4 target; the differential
  corpus includes stdlib-using programs.
- First cards: importer and cache, `posix`/`_io`, `_collections`, `_struct`,
  `_json`, `math`/`_time`, `_functools`/`itertools`/`_operator`, `_sre`,
  `unicodedata`.

### YM5 — The adaptive interpreter and the regrtest bar
- Quickening, the specialised families in 3.2, version-tag invalidation,
  deopt correctness, `sys.monitoring`/`dis` consistency. The generational GC
  and the new features of the pin (PEP 798, PEP 810, PEP 750) complete here.
- Done when: the full corpus passes with specialisation forced on and off;
  **regrtest ≥ 90% of non-skipped tests, zero crashes and zero hangs**, with
  the skip list and pass-count ratchet committed; the `pyperformance` subset
  is tracked as a ratio to CPython (a target number is an open decision).
- First cards: quickening counter, each specialisation family, version tags,
  deopt tests, `sys.monitoring`, regrtest skip-list policy, performance
  harness.

### YM6 — Platform and concurrency (proposed, after the bar)
- `_thread` and `threading` under the GIL, `select`/`_socket`, `_hashlib` and
  `_ssl` on cryptosec, `zlib` on squeeze; the remaining priority-4 modules.
- Done when: `test_threading`, `test_socket`, `test_select`, `test_hashlib`
  pass; a threaded differential corpus is clean under the GIL.

## 10. Open decisions for Aaron

1. **Pin lifetime.** Freeze at 3.15.2 until YM5, or re-pin at each 3.15.x
   bugfix? (Recommendation: 3.15.2 until YM5, then evaluate 3.16 and choose
   one version per major milestone.)
2. **The regrtest number.** Is 90% of non-skipped tests the YM5 bar, or is
   the target the full suite minus the documented skip list? The skip list
   needs your approval, because it defines "done".
3. **Vendoring.** Full `Lib/` including `Lib/test` (recommended: yes; the bar
   is the point), or a curated subset first? How much patch drift is
   acceptable before a module is reimplemented instead?
4. **`_sre`.** Confirm the SRE-bytecode VM over vendored `re._compiler`
   (section 6.3) rather than extending `ritzlib.regex` with a backtracking
   tier.
5. **Value representation.** Confirm the tagged 64-bit word with a 63-bit
   fixnum (section 4.1); the alternative is all-boxed values with an int
   cache, which is simpler and slower.
6. **Threading.** Confirm the GIL-only model until YM6, and whether
   free-threading is a later feature or permanently out of scope.
7. **C extension API.** Is numpy-class compatibility a goal at all? If yes,
   choose CPython-ABI emulation vs HPy before YM5, because it changes the
   object layout.
8. **Distribution.** One static binary in the builder image, or also an
   embeddable `librythoz` with a documented C-callable embedding API? The
   `[[lib]]` target is being built either way.
9. **Tracing and profiling.** Is `sys.settrace`/PEP 669 `sys.monitoring`
   needed before YM5 (some `Lib/test` tests use them), or are they on the
   skip list until after?
10. **`sqlite3`/`_ssl`/`_ctypes`.** Which of these become real goals after
    YM5, and which stay on the skip list forever?

## 11. References

- CPython 3.15.2: language reference, `Grammar/python.gram`, `Lib/test`,
  `Objects/`, `Python/bytecodes.c`, `Python/gc.c`.
- PEP 617 (PEG parser), 634 (match), 659 (adaptive interpreter), 683
  (immortal objects), 695 (type parameters), 701 (f-strings), 750 (t-strings),
  703 (free-threading), 798 (comprehension unpacking), 810 (lazy imports),
  442 (cycle finalisation), 393 (compact strings).
- Ritz rule book: `.claude/rules/ritz.md` and `.claude/skills/ritz/`;
  `projects/ritz/docs/STANDARD.md`, `LANGUAGE_SPEC.md`, `REVIEW.md`.
- Sibling epics and prerequisites: #5182 (Rythoz), #5194 (package X0),
  #5180 (Ritz parser generator), #5186 (BigInt P1), #5185 (float F1),
  #5200 (Unicode U1), #5204 (normalization U2), #5183 (z8, sharing the
  Unicode, BigInt, float and generator work).
