# z8 — a JavaScript engine in Ritz

z8 is the JavaScript engine that replaces `projects/sage`. Sage is 8.5k lines
of hand-written lexer, recursive-descent parser and tree-walking interpreter:
no bytecode, no garbage collector, no shapes, and ~44 C-style lines. z8 is a
generated parser over a grammar, a register bytecode VM over a precise tracing
heap, hidden shapes with inline caches, and [test262](https://github.com/tc39/test262)
as the bar. It is a standalone application in `projects/z8`, excluded from the
workspace regression sweep and built by the builder matrix after merge
(epic AGAST #5183).

This document is the design. It fixes the edition, the parser/generator
boundary, the VM and value model, the heap and collector, objects and caches,
the sage audit and Tempest embedding surface, the test bar, and the
milestones. It ends with the decisions that are still Aaron's.

Prerequisites, all separate cards: parser generator in Ritz (#5180),
shortest-round-trip `f64` formatting/parsing in ritzlib (#5185), BigInt in
ritzlib (#5186), Unicode character data (#5200) and normalization (#5204),
and the package skeleton (#5194). z8 does not reimplement any of them.

## 1. Target

**Edition: ECMAScript 2024 (15th edition)**, strict and sloppy, with Annex B
for web compatibility. Tempest runs scripts written for the web, and a browser
engine cannot refuse sloppy mode. `test262` tracks the current edition; Node
22 LTS is the differential reference.

| In scope by ZM3 | Out of scope initially |
|---|---|
| scripts and modules, `eval`, realms | ECMA-402 `Intl` (the `intl402` suite is not run) |
| numbers, BigInt, strings (UTF-16 semantics), symbols | `SharedArrayBuffer` and `Atomics` (single agent) |
| objects, arrays, functions, classes, proxies, reflect | WebAssembly and any JIT/tiered compilation |
| generators, `async`/`await`, promises, iterators | tail-call optimization (spec-optional; report a stack overflow) |
| `RegExp`, `Date` (UTC), `JSON`, `Math`, typed arrays | `Temporal`, decorators, explicit resource management (later editions) |
| `Map`/`Set`/`WeakMap`/`WeakSet`/`WeakRef`/`FinalizationRegistry` | `ShadowRealm`, `import defer`/`source` phases |
| `Reflect`, `Proxy` | locale-sensitive collation and case folding beyond Unicode default |

The engine is single-threaded and owns no locks. Host facilities — the clock,
the console, timers, the DOM, module fetching — are behind a `Host` trait
(`design.md`: keep I/O at the edge), so the VM's decisions are testable
without an OS. `console`, `setTimeout` and friends exist only when the embedder provides
them; the CLI provides the first two.

Non-goals: z8 is not an HTML/CSS/network stack (Tempest and lexis own those),
not a source-level transpiler, and not a place to add a second `Vec`, string
builder, number formatter or argument parser (`design.md` §1).

## 2. Shape

One job per module, phases separated (`design.md` §2). `parse` produces a
tree; `validate` rejects it; `compile` lowers it; the VM executes only
bytecode. No phase prints text to parse it back, and no generated file is
edited by hand.

| Module | Owns |
|---|---|
| `lib/lex.ritz` | source bytes → tokens, including the re-scan of `/` and a template continuation |
| `grammars/z8.grammar` | the grammar ritzgen generates the parser from (`tools/regen.sh`) |
| `lib/parse.ritz` | `parse_script`: source → `ParsedScript` (the `Ast` and its Program root) or a `ParseError` |
| `lib/js/` | the generated parser (`parser.ritz`, `tokens_gen.ritz`) and its host: the lexer bridge (`js_lex.ritz`, `lex_token.ritz`), the `Parser` and its handles (`ast.ritz`), the actions that build nodes (`ast_helpers.ritz`) |
| `lib/literal.ritz` | literal values: cooked string and template text, number literals, escaped identifiers |
| `lib/ast.ritz` | node enums and `NodeId`; `Ast` owns `Vec<Node>` and the `TextPool` |
| `lib/validate.ritz` | early errors over the AST; strict/sloppy, contexts, assignment targets |
| `lib/bytecode.ritz` | `Opcode`, `Insn`, `Function`, constant pool, jump patching |
| `lib/compile.ritz` | AST → `Function`; scope resolution, hoisting, TDZ, `yield`/`await` points |
| `lib/value.ritz` | `Value`, `ValueTag`, conversions, equality, ToPrimitive/ToNumber/ToString |
| `lib/heap.ritz` | object table, handles, roots, allocation, limits |
| `lib/gc.ritz` | mark-sweep, then generational; write barrier |
| `lib/object.ritz` | shapes, elements kinds, property stores, internal slots |
| `lib/ic.ritz` | inline-cache side table, states, invalidation |
| `lib/env.ritz` | environment records, scope chains, global object env |
| `lib/scope.ritz` | the runtime scope records the binding opcodes address by (depth, slot), with TDZ and `const` |
| `lib/fault.ritz` | `Completion`, `Fault` and the embedder's `EvalError` |
| `lib/convert.ritz` | ToPrimitive/ToNumber/ToString/ToPropertyKey, `==`/`===`, relational, `+` and the Number operators over the realm's values; runs user code through the `Machine` trait |
| `lib/vm.ritz` | dispatch loop, frames, calls and property access on one realm's intrinsics; the `Machine` `lib/convert.ritz` runs on |
| `lib/builtin/*.ritz` | one file per standard object family |
| `lib/native.ritz` | binds each builtin function object to the operation a call runs |
| `lib/regexp.ritz` | JS `RegExp` compile and backtracking executor |
| `lib/api.ritz` | `Engine`, `Realm`, `Host`, native functions, value handles; `run_script` validates, compiles and runs a program |
| `lib/stdio_host.ritz` | the `Host` the `z8` command runs with: stdout, wall clock, files, OS random |
| `src/main.ritz` | CLI: run a file, `--module`, `--version`, `--help` |
| `src/test262.ritz` | test262 runner and reporting |

Dependencies point down: z8 imports `ritzlib` and sibling libraries
(`ritzlib.float`, `ritzlib.bigint`, Unicode tables) and nothing imports z8
except Tempest, at cut-over. Tempest's `lib/sage_bridge.ritz` keeps its shape
and is renamed to `lib/z8_bridge.ritz` in ZM5.

## 3. Front end

### 3.1 Grammar and generator

The grammar is `grammars/z8.grammar`, in ritzgen's format (`%tokens`; rules
with `?`, `*`, `+`, lookahead and semantic actions `$N`;
`projects/ritz/tools/ritzgen/README.md`). `tools/regen.sh` generates
`lib/js/parser.ritz` and `lib/js/tokens_gen.ritz` from it, and `test.sh`
fails if the committed files drift. Each need below is met in the generator
or the grammar, never by editing generated output (`design.md` §4). The
parser pulls whole tokens from `lib/lex.ritz` through the `%lexer` host
(`lib/js/js_lex.ritz`); a rule's value is an i32 handle to a node, a list
or an operator tail (`lib/js/ast.ritz`), and operators that associate left
are read as an operand and a run of tails, so no operand is parsed twice.

| Need | Where it lands |
|---|---|
| **Ambiguous `/`** (`/regex/` vs division) and **`}`** (template continuation vs block end) | the lexer never guesses: it emits `Slash` / `RBrace`, and the parser calls `lex.rescan_regex(slash)` or `lex.rescan_template(rbrace)` when the grammar position says so. A token re-scan API in the generated lexer, plus the parser's own template-context stack. |
| **ASI** | every token carries `newline_before`; the parser's `semicolon()` implements the three spec rules and the restricted productions (`return`, `throw`, `break`, `continue`, `yield`, postfix `++`/`--`). Never inserted by the lexer. |
| **Cover grammars** | `( … )` parses to a cover node (arrow parameters *or* parenthesized expression); at `=>` it is reinterpreted as parameters, and a destructuring assignment is reinterpreted similarly. A bounded checkpoint in the parser covers `async (…) =>`; no general backtracking and no exponential path. The grammar's actions call helpers in `lib/parse.ritz`. |
| **Soft keywords** | `async`, `await`, `yield`, `let`, and `static` are matched by text and parser context, not as reserved `%tokens`; the generator gains a contextual-token matcher. |
| **Error recovery** | the generator's existing per-rule recovery is used only to report more than one `SyntaxError` per parse; it never invents an AST node. |
| **Depth cap** | the parser owns `enter()`/`leave()` around every recursive production; exceeding `MAX_PARSE_DEPTH` is a `SyntaxError`, never a native stack overflow (`safety.md`). |

### 3.2 Tokens, AST and ownership

Text is `StrView`; nothing is NUL-terminated and no `c""` appears in z8
(`STANDARD.md` S-TEXT-1). A token is a view into the source:

```ritz
import ritzlib.strview { StrView }

pub enum TokenKind: u8
    Eof = 0
    Identifier = 1
    Number = 2
    String = 3
    Slash = 4
    RBrace = 5
    Punct = 6

pub struct Token
    kind: TokenKind
    text: StrView           # a view into the source text
    line: i64
    column: i64
    newline_before: bool
```

The AST is an arena of nodes with copy-type handles (`ownership.md`,
"Handles instead of pointers"), as `Expr`/`Exprs` are in
`projects/razm/src/expr.ritz`:

```ritz
import ritzlib.gvec { Vec }

pub struct NodeId
    index: i64

pub enum Node
    NumberLiteral(f64)
    StringLiteral(i64)      # index into the TextPool
    Identifier(StrView)
    Binary(NodeId, NodeId)
    Call(NodeId, NodeId)
    # …one variant per production; a variant carries only its own data

pub struct Ast
    nodes: Vec<Node>
    texts: TextPool         # decoded literals/identifiers that need owning
    source: StrView         # every other view points here; source outlives Ast
```

`TextPool` is the pool razm keeps in `projects/razm/src/parse.ritz`: `String`s
are moved into one `Vec`, views are handed out, and a `Drop` impl drops each
element because a `Vec` frees its buffer, not its elements (`ownership.md`).
ZM0 promotes it to ritzlib rather than copying it into z8, and razm switches
to the ritzlib one (`design.md` §1: one implementation, two users). The source
must outlive the AST; the field comment on `source` says so. No node stores a
raw pointer or a reference, so moving an `Ast` never invalidates a node.

The parser returns `Result<Ast, SyntaxError>`; `SyntaxError` names the span
and the rule, and its message is a `StrView` (a static message or a view into
the source), never a formatted allocation per error:

```ritz
pub struct SyntaxError
    message: StrView
    start: i64
    end: i64
    line: i64
    column: i64
```

Caps, all named constants checked before allocating or recursing: source size,
parse depth, template nesting, identifier length, number of AST nodes. The
source is untrusted (`safety.md`: a length is a request for memory, a nested
structure is a request for stack).

### 3.3 Early errors

A separate `validate` pass over the AST, run before compilation, with the
strict-mode flag from the goal. It rejects, each with a span: duplicate lexical
declarations; assignment to a non-target; duplicate parameter names (strict,
arrow, or non-simple parameter list); `await`/`yield` outside their contexts;
`with` in strict code; legacy octal literals and escapes in strict code;
`delete` of an unqualified name in strict code; `break`/`continue` to an
absent label; `super` outside a method; `new.target` outside a function;
module-only syntax in scripts and vice versa; and label redeclaration. This
is where the spec's static semantics live; the grammar stays context-free.

## 4. Bytecode and VM

### 4.1 Register VM

z8 uses a **register-based** bytecode, not a stack VM. A stack VM is simpler to
generate, but it executes more instructions per source operation, and an inline
cache wants a stable operand slot to patch rather than a stack depth that moves.
A register frame also matches how the compiler already holds locals and
temporaries, and it is what sage's design promised and never built. Ignition
(the V8 interpreter this design follows) is register-based for the same reasons.

Each function has a fixed frame of `n_regs` slots. Instructions name registers
and a constant-pool index; control flow is byte offsets. The frame is a
`Vec<Value>` owned by the call frame, so a generator can suspend by copying it
into a heap object. The bytecode is data:

```ritz
pub enum Opcode: u8
    Nop = 0
    LoadUndefined = 1
    LoadConstant = 2
    Move = 3
    Add = 4
    Call = 5
    Return = 6
    Jump = 7
    Suspend = 8
    # …one variant per operation; `Opcode.from(byte)` is how a debugger reads it

pub struct Insn
    op: Opcode
    a: u16                  # destination/left register
    b: u16                  # right register or constant index
    c: u16                  # second source or jump target
    aux: u32                # feedback slot / inline-cache index / source offset
```

Dispatch is a `match` on `op` inside the loop, with the larger operations in
separate functions so the loop stays small. Ritz has no computed goto, so a
handler table (`const [fn(@&mut Vm, @Insn) -> Result<(), Fault>]`) is a ZM4
measurement, not a starting assumption. A jump target is patched when the
compiler emits the block; it is bounds-checked on entry because bytecode can
be corrupted only by an engine bug, not by the script.

### 4.2 Values

A JS value is a 24-byte struct at first: a tag, an `f64`, and a payload for
the heap-backed kinds. Numbers are `f64` throughout (`-0`, NaN payloads are
irrelevant; JS observes NaN as NaN). Smis and NaN-boxing are ZM4 optimizations,
not the design.

```ritz
pub struct Handle
    index: u32

pub enum ValueTag: u8
    Undefined = 0
    Null = 1
    Boolean = 2
    Number = 3
    String = 4
    Symbol = 5
    BigInt = 6
    Object = 7

pub struct Value
    tag: ValueTag
    number: f64           # meaningful for Number
    payload: Handle       # the heap object for String, Symbol, BigInt, Object
```

An enum with a payload would put the largest variant in every value and make
a `match` at every arithmetic operation; the tag-plus-fields struct keeps the
hot path a load and a compare. Constructors (`Value.from_number`,
`Value.from_bool`, `Value.from_string`) and checked accessors
(`as_number() -> Option<f64>`) live in `lib/value.ritz`; the VM never trusts a
tag it did not write.

Conversions implement the spec's abstract operations exactly: `ToPrimitive`,
`ToNumber` (including the empty string → `+0` and `""`-trimming rules),
`ToString`, `ToObject`, `ToBoolean`, `SameValue`, `SameValueZero`, `IsLooselyEqual`
and `IsStrictlyEqual`. Number formatting and parsing come from F1 (#5185):
its shortest-round-trip formatter for `Number.prototype.toString` and template
interpolation, and its `parse_f64` for literals and `Number(string)`. z8 must
not grow a second float formatter (`design.md` §1).

### 4.3 Completions and faults

A JS `throw` is a language value, not an engine failure, so the VM has a
completion type and a separate fault type. `catch`/`finally` match on
`Completion.Throw`; a `Result` error means the engine itself failed.

```ritz
pub enum Completion
    Normal(Value)
    Throw(Value)
    Return(Value)
    Break(Option<Handle>)      # label, interned; None for an unlabelled break
    Continue(Option<Handle>)

pub enum Fault
    OutOfMemory
    StackOverflow               # converted to a JS RangeError at the call site
    Internal(StrView)           # an engine invariant failed; never script input
```

`Vm::run` returns `Result<Completion, Fault>`. Every opcode that can throw
turns its `Completion.Throw` into an unwind to the nearest handler in the
current frame; the handler table is part of the compiled `Function`. Host
callbacks return the same `Completion` vocabulary, so a callback's exception
unwinds like any other JS call.

### 4.4 Closures as data

Ritz has no closures (`LANGUAGE_SPEC.md` §5.6), and the VM does not need them.
A JS function is a heap object that names compiled code and its captured
environment:

```ritz
pub struct Function
    code: Handle                # compiled Function
    env: Handle                 # the environment record captured at creation
    home_object: Option<Handle> # `super` and methods
    name: Handle                # interned string
    length: i64
    kind: FunctionKind
    strict: bool

pub enum FunctionKind
    Normal                      # callable and constructable
    Method                      # has `home_object`; callable, not constructable
    Arrow                       # lexical `this`; not constructable
    Generator
    Async
    AsyncGenerator
    Native                      # a host function, callable only
    NativeConstructor           # a host function, callable and constructable
```

`can_construct` is a method on `FunctionKind`, not a second field, so an
`Arrow` cannot be marked constructable by mistake and no `match` can disagree
with a flag. The interpreter is one Ritz loop, not one Ritz function per JS
function, so capture is explicit: a nested function's free variables are
resolved to environment slots at compile time and read through `env`. The VM
takes its host and its state as parameters on `Vm`, never a module-level `var`
(`design.md` §2: state is passed, not ambient).

### 4.5 Environments and realms

Environment records are heap objects, matching the spec's five kinds:

| Record | Holds |
|---|---|
| Declarative | a `Vec<Value>` of bindings, a parallel mutability/TDZ flag vector |
| Function | a declarative record plus `this`, `new.target`, `super` home |
| Object | the object whose properties are the bindings (global, `with`) |
| Global | the global object, the declarative part, and the var names |
| Module | the module's bindings and its `import`/`export` table |

A scope chain is a parent `Handle`. `let`/`const` bindings start in the TDZ
and throw `ReferenceError` when read; `var` hoists to the function record.
`this` is resolved by the function kind (arrow: lexical; method: receiver;
sloppy non-method: global object; call: `undefined` in strict).

A `Realm` owns its intrinsics, global object, global environment, module map
and job queues. Intrinsics are ordinary objects in the heap, so a second realm
is a second lookup table, not second copies of the engine. `$262.createRealm`
in the test262 harness therefore needs no special case. Realms do not share
objects; cross-realm identity is by object, never by intrinsic.

### 4.6 Generators, async and jobs

Generators, async functions and async generators are one mechanism. The
compiler emits `Suspend` at each `yield`/`await` with the resume point; the
`Generator` object stores a copy of the frame registers, the program counter
and the active `try` ranges, plus `state`/`done`. `next`,
`throw` and `return` restore the frame and continue at the stored point. Ritz's
own `async` is for host I/O and is not the VM's mechanism: the VM is an
explicit state machine over its own frames.

An async function is a generator driven by promise reactions. `await x`
suspends, attaches reactions to `x`, and returns a promise for the function's
result. The job queue is a FIFO `Vec<Job>` of promise jobs (microtasks); the
embedder calls `Engine.run_jobs()` to drain it and drives macrotasks (timers)
through `Host`. `queueMicrotask`, promise resolution and `await` all enqueue
there. Host promises (I/O) resolve only through the same queue, so ordering
matches the spec.

## 5. Heap and collector

### 5.1 Handles and the object table

The heap is an object table, not a forest of malloc'd nodes. A `Handle` is an
index into it; the entry says what the object is, its mark state, and its
payload. Nothing outside `lib/heap.ritz` and `lib/gc.ritz` sees an address.
This is the ownership rule at the scale of an interpreter, and it is what lets
a moving collector arrive later without changing any caller: a handle is not
an address.

The table starts as `Vec<HeapEntry>` with a free list. Entry kinds: string,
symbol, BigInt, function, shape, object, environment, array-buffer, promise,
generator, weak reference, realm. The payload is per-kind, in a typed side
vector or an enum; a `match` on the kind is the only way to read it.

### 5.2 Mark-sweep first

ZM1–ZM3 use a **non-moving precise mark-sweep**:

- Roots are enumerated, never guessed: every live call frame's registers, the
  environment records reachable from them, the global object and global
  environment, the realm's intrinsics table, the handle table (embedder
  roots), the job queue, and the weak/finalization lists. There is no native
  stack scan; the VM's live values are all in those structures.
- Marking is iterative with an explicit gray stack (`safety.md`: recursion has
  no tail-call elimination). Mark bits live in the entry.
- Sweeping walks the table, frees unmarked entries (dropping their payloads),
  and rebuilds a free list. Allocation is by size class; a growing table is
  fine, compaction is not a requirement of a correct collector.
- A `WeakRef`/`FinalizationRegistry` entry is not a root; it is cleared after
  marking and before sweeping, as the spec requires, and finalizers run as
  jobs.

As built, the realm's three stores (objects, strings, BigInts) each own a
`lib/heap` table, and a handle is a (slot, generation) pair in one of them.
Everything the realm holds once its intrinsics are installed is pinned:
permanent, a root of every collection, and outside the script's heap cap.
The machine adds the embedder's held values, the global lexical record
(a script's top-level `let`, `const` and `class`), every live frame (registers,
arguments, callee, `this`, `new.target`, its scope and its handlers'
scopes), and, through the objects it reaches, each closure's scope record,
home object and captured `this` and each suspended generator's parked frame.
A collection runs only where no Rust local holds a value those roots miss:
at an embedder call and between instructions of the outermost dispatch loop,
never inside a native that has called back into the machine.
`GcMode.Stress` collects at each of those points before anything allocates.
The end-of-script check abandons the frames, drops the held values,
collects, marks again, and reports a leak when a live entry is one the
realm's roots do not reach.

### 5.3 Generational in ZM4

ZM4 adds a nursery and an old generation: allocate in a young semi-space;
minor GC copies survivors and promotes by age; major GC mark-sweeps the old
generation. Every store of a heap reference into a heap object goes through a
write barrier that records old→young pointers in a card table or remembered
set. The object table's indirection means the copying collector updates the
entry, not every referring value, and a handle stays valid across a move.
Promotion and card scanning are measured against the ZM4 heap benchmark before
the mark-sweep collector is retired.

As built, the first generational collector does not move anything: the handle
table already gives every entry a stable name, so young and old are a bit in
the entry, not two spaces. Each store's table lists the entries allocated
since its last sweep (the nursery). Every change to an object goes through one
accessor in `lib/object.ritz`, and that accessor is the write barrier: an old
object is added to the table's remembered set before the caller can store a
young value in it. Strings and BigInts reference nothing and need no barrier.
A minor collection marks young entries only, from the machine's roots, the
remembered objects, every live scope record, the global lexical record and
every suspended generator's frame (records and frames are written in place,
with no barrier of their own, so all of them are roots until a major
collection frees them), then sweeps the
nursery and promotes every survivor; age one is the promotion age, so the
remembered set is empty after every collection. A major collection is the
mark-sweep of §5.2 and promotes what it keeps.

`GcMode.Generational`, the engine's and the CLI's default, runs a minor
collection when the nursery reaches 8192 entries or 4 MiB, and a major one
when the live entries or the live scope records double since the last major
collection, or a store is three quarters full. `GcMode.MarkSweep`
(`z8 --gc-mark-sweep`) runs only major collections, on the same doubling and
fullness triggers, for comparison. `GcMode.Stress` alternates a minor and a
major collection at every allocation point, so the corpus exercises the
barrier as well as the roots. `bench/RESULTS.md` holds the measurements.

### 5.4 Embedder safety

The boundary Tempest sees is `Handle` plus `Value`, never a raw pointer into
the heap. `Engine` validates a handle against its realm and generation before
use; a handle retired by `Engine.destroy()` or by a realm teardown is an
`EngineFault`, not undefined behaviour. A host callback cannot keep a
`Value` alive by copying it: the handle table entry is the root, and the host
releases it explicitly (`Engine.release(handle)`) or when the engine dies.
Allocation caps come from `Config` (`max_heap_bytes`, `max_stack_depth`,
`max_regexp_steps`) and are enforced before allocating, not after (`safety.md`).

## 6. Objects, shapes and inline caches

### 6.1 Objects

A JS object is one heap entry:

| Field | Meaning |
|---|---|
| `shape: Handle` | hidden class: property names, attributes, slot offsets |
| `slots: Vec<Value>` | fast properties, indexed by the shape's offset |
| `elements: Elements` | indexed properties, with a kind and a backing store |
| `dictionary: Option<PropertyMap>` | used after many properties or a delete |
| `prototype: Option<Handle>` | the prototype link |
| `extensible: bool` | `Object.isExtensible` |
| `internal: InternalSlots` | enum: ordinary, array length, function, bound, proxy, date, regexp, map, set, promise, generator, array-buffer, … |

`InternalSlots` is an enum so an array's `length` and a function's code cannot
be confused with ordinary properties, and a `match` covers every kind. A
property key is an interned string, a symbol, or an array index; the last has a
fast path and is never materialized as a string unless observed.

### 6.2 Hidden shapes

A shape is an immutable node in a tree: a base shape per prototype, then a
transition per `(property key, attributes)`. Adding a property walks or creates
a transition and gives the object the new shape; the compiler's property
access sites then cache `(shape, offset)`. Shapes are interned per realm and
shared by every object with the same layout. A shape is never mutated after
publication, so readers need no lock and a cache entry never points at a half
built shape.

Elements kinds parallel the shapes: packed, holey, double, object and
dictionary. Adding, deleting, growing and storing a different number kind
follow a transition table, so an array that stays homogeneous keeps its fast
path. Deleting a property or exceeding the dictionary threshold moves the
object to dictionary mode; that is a one-way transition and the IC treats it
as a miss.

### 6.3 Inline caches

Each property load/store/call site has a feedback slot, allocated by the
compiler in a per-`Function` side table keyed by `(FunctionId, pc)`. Bytecode
stays immutable and shareable; the feedback is separate data. An IC is one of:

| State | Contents |
|---|---|
| uninitialized | nothing |
| monomorphic | one `(shape, offset)` pair |
| polymorphic | up to `IC_MAX_POLY` (4) pairs, checked in order |
| megamorphic | no layout data; falls back to a runtime lookup |

A hit checks the receiver's shape, then reads the slot at the cached offset.
A miss calls the runtime operation and fills the slot (or widens it). Store
ICs also handle shape transitions: the cached transition names the target
shape, and the store first verifies the source shape. The cache is invalidated
when a prototype in the chain changes or when a shape is retired; a validity
cell on the prototype and on the shape map makes that a compare, not a walk.
Call ICs cache the function on the receiver's shape and the call mode (method,
getter, constructor), because JS calls are as hot as property loads.

As built, `lib/ic.ritz` holds each function's `Feedback`: the property key
each text constant names, interned on first use instead of at every access;
the shape-keyed sites of its named loads and stores (`GetProperty`,
`SetProperty`, `LoadGlobal`, `StoreGlobal`); and the callee cache of its call
sites. A load entry names a data slot of the receiver or of its direct
prototype; a prototype entry also records the prototype's shape, and a hit
checks it, because the receiver's shape fixes which object its prototype is
but not what that prototype holds. Deeper prototypes and accessors are not
cached. A store entry names an own writable data slot; a store that adds a
property takes the runtime path. Only fast-mode objects are cached: an object
in dictionary mode keeps its prototype's base shape, so its shape says nothing
about its properties. A shape is never changed or reused once made, so no
entry needs invalidating. A call site caches the closure it last called and
that closure's payload, which never changes once the function object is made;
a hit skips classifying the callee. A method call is a `GetProperty` (the
load site caches the method on the receiver's shape) followed by a call site
that caches the callee.

## 7. Builtins and prerequisites

| Capability | Source | Used for |
|---|---|---|
| shortest round-trip `f64` format/parse | ritzlib `float` (#5185) | number literals, `Number(string)`, `toString`, templates, `JSON` |
| arbitrary-precision integers | ritzlib `bigint` (#5186) | `BigInt`, `asIntN`/`asUintN`, `BigInt64Array`, exponentiation |
| Unicode properties and case | ritzlib Unicode tables (#5200) | identifiers, `\p{…}`, `toUpperCase`/`toLowerCase`, regex classes |
| normalization | ritzlib normalization (#5204) | `String.prototype.normalize`, `.normalize` in regex `u` mode |
| UTF-8 decoding | `ritzlib.utf8` | source decoding; conversion to UTF-16 code units at the string boundary |
| argument parsing | `ritzlib.argspec` | the CLI driver only |
| time | `ritzlib.time` | `Date.now`, `performance.now` through `Host` |

**Strings.** JS strings are sequences of UTF-16 code units, including lone
surrogates, and `.length`, `.charCodeAt`, indexing and `slice` are all in code
units. z8 stores a string as Latin-1 when every code unit is below 256 and as
UTF-16 otherwise (V8's two representations): ASCII-heavy source, JSON and
identifiers take one byte per unit, and the semantics stay exact. The lexer
decodes source UTF-8 (through `ritzlib.utf8`) into that representation for
string literals and identifiers, keeping the raw bytes for source spans. It
never uses Rust/C-style byte indexing on a JS string. (Open decision 4 below
if Aaron prefers the simpler always-UTF-16 representation.)

**RegExp.** JS regular expressions are not the Vim/POSIX dialect that
`ritzlib.regex` implements, and they need constructs its linear-time Pike VM
cannot express: back-references, lookbehind, named groups, `lastIndex`,
sticky/global state, and `u`/`v` code-point semantics over Unicode property
escapes. z8 therefore writes a **separate backtracking engine** in
`lib/regexp.ritz` rather than changing `ritzlib.regex`: its dialect and its
linear-time guarantee stay intact for text tooling, and the JS engine owns the
JS semantics. The regexp compiler emits its own small instruction stream; the
executor is an explicit backtracking stack, with `MAX_REGEXP_STEPS` and a
depth cap, because a script is untrusted and catastrophic backtracking is a
denial-of-service vector (`safety.md`). A pattern that provably cannot
backtrack may later get a linear-time fast path; that is an optimization, not
the contract. The decision is open (Open decision 3).

**Math.** `lib/builtin/math.ritz` is the ES2023 `Math` namespace over
`ritzlib.math` (`bits`, `exp`, `pow`, `trig`, `hyperbolic`, `round`): fdlibm /
musl algorithms in plain double precision, each within one ulp, with the IEEE
special values. z8 adds only what the standard defines differently from C:
`Math.pow`'s NaN for a NaN exponent and for `(±1) ** ±Infinity`,
`Math.round`'s ties toward +∞ with a signed zero, `max`/`min` ordering -0
below +0, `hypot` preferring Infinity over NaN after converting every
argument, and `fround`, `clz32` and `imul` through ToUint32.
`test/math/math.tsv` checks every function against pinned Node, exactly where
the standard fixes the result and within one ulp where it is
implementation-approximated. `Math.random` is xoshiro256** seeded from
`Host::random_seed`; the engine never picks a fixed seed itself (Open
decision 5, settled).

**Date.** `Date` is UTC-only at first: `Date.now`, construction from numbers
and strings, `toISOString`, UTC getters/setters. Local-time getters return UTC
until an IANA timezone database is available through `Host`; `Intl` is out of
scope. The spec lets the host choose the time zone, and a browser eventually
needs the real one.

**Modules.** `import`/`export` are grammar plus a loader interface, not a
network stack. The engine parses a module into a module record and asks
`Host::resolve(specifier, referrer)` for the URL/text; the embedder (Tempest)
owns fetching, import maps and caching. Top-level `await` is a suspend in the
module's evaluation. Dynamic `import()` returns a promise resolved by the same
loader.

**Other builtins** follow the standard library: `Object`/`Function`/`Array`/
`String`/`Number`/`Boolean`/`Symbol`/`BigInt`, `Error` and its subclasses,
`JSON`, `Map`/`Set`/`WeakMap`/`WeakSet`/`WeakRef`/`FinalizationRegistry`,
`ArrayBuffer`, typed arrays, `DataView`, `Promise`,
`Proxy`/`Reflect`, `Date`, `RegExp`, `Math`, `Iterator` helpers, and
`globalThis`. `Intl` is absent until ECMA-402 is a goal.

## 8. Sage audit and Tempest cut-over

### 8.1 What sage has

Sage is a working ES5-shaped subset: lexer, parser, AST, and a tree-walking
interpreter that runs `console.log(6 * 7)`. It has no bytecode, VM, GC, shapes
or modules, and it leaks everything.

| File | Lines | Role |
|---|---|---|
| `src/lexer.ritz` | 462 | hand-written lexer |
| `src/token.ritz` | 292 | token kinds |
| `src/parser.ritz` | 1124 | recursive-descent parser with ad-hoc arrow lookahead |
| `src/ast.ritz` | 596 | AST arena |
| `src/interp.ritz` | 2820 | tree-walking interpreter, builtins, scopes |
| `src/float.ritz` | 706 | correctly rounded string→f64 (replaced by F1) |
| `src/main.ritz` | 59 | CLI |
| `test/test_lexer.ritz`, `test_parser.ritz`, `test_interp.ritz` | 571 + 1430 + 507 | 174 `[[test]]` functions |
| `test.sh` | — | pins `sage t.js` → 42, and exit 1 on parse error or uncaught throw |

Sage's README says arrow functions are not yet supported (#4075), but the
lexer, parser and tests already contain them; the tests, not the README, are
the inventory. Its `float.ritz` is the one piece z8 should not re-derive: F1
moves that capability to ritzlib and sage's copy is deleted at cut-over.

### 8.2 What becomes z8's first test set

The 174 sage tests are the first regression corpus, not the bar. They are
ported as z8's own tests in three layers: lexer tests become tokenizer tests
(including the new re-scan paths); parser tests become AST-shape and
`SyntaxError` tests; interpreter tests become end-to-end `Engine.eval` tests.
The expected values are corrected to spec where sage's own output was
non-standard (notably number printing and `==`), and those corrections are
part of the port. `test.sh`'s CLI contract — `z8 file.js` runs, a parse error
or uncaught throw exits 1 and prints the error to stderr, no arguments is a
usage error — is preserved so Tempest and the old differential harness need
no change.

The sage tree stays in the monorepo as compiler-regression corpus after
cut-over; it is not deleted in the z8 change.

### 8.3 What Tempest uses, and what z8 must offer

Tempest's `lib/sage_bridge.ritz` is a stub today, but its shape is the
contract: a per-tab `SageContext`; `sage_execute` and `sage_eval`; a
`DomRequest`/`DomResult` vocabulary with a `DomCallback`; event dispatch by
handler id with an event struct; and timer polling. Tempest owns the DOM tree
and mediates every access; the engine never gets a DOM pointer.

z8's embedding API must therefore provide:

| Need | z8 surface |
|---|---|
| one context per tab | `Engine.new(host, config) -> Result<Engine, Fault>`; one `Realm` per engine |
| evaluate text, get a value | `Engine.eval_script(self: @&Engine, source: StrView) -> Result<Value, EvalError>`; `Engine.eval_module` for module goals |
| thrown vs engine error | `EvalError`: `Throw(Value)`, `Syntax(SyntaxError)`, `Fault(Fault)` |
| read a result | `Value` accessors (`as_number`, `as_bool`, `as_str`, `as_object`), `to_display_string` |
| create values / globals | `Engine.make_object`, `Engine.get_property`, `Engine.set_property`, `Engine.make_string`, `Engine.make_number` |
| call a JS function | `Engine.call(self: @&Engine, f: Value, this: Value, args: [Value]) -> Result<Value, EvalError>` |
| native methods (DOM) | `Engine.define_native(name, id)` makes a global function; a call runs the `Host` method `invoke_native(self: @&Self, id: NativeId, args: [HostValue]) -> Result<HostValue, NativeError>`, the host dispatching the id to its DOM code. A `HostValue` is a primitive, owned text or `Opaque` (any object), and a `NativeError` is thrown as a TypeError. No raw user pointer, and no object, crosses the language boundary. |
| timers / event loop | `Engine.run_jobs()`; `Host` receives macrotask requests (`setTimeout`, `setInterval`) and fires them back |
| teardown | `Engine.destroy` retires every handle; a stale handle is a fault, not a crash |
| strictness / limits | `Config { max_heap_bytes, max_stack_depth, max_regexp_steps, module_goal }` |

Sketch of the safe boundary (methods and error types are design-level; the
heap is owned by `Engine`):

```ritz
pub struct Engine<H: Host>
    heap: Heap
    realm: Handle
    host: H

pub enum EvalError
    Throw(Value)
    Syntax(SyntaxError)
    Fault(Fault)

pub struct NativeId
    index: u32

pub struct NativeCall
    this: Value
    args: [Value]           # borrowed for the call

pub enum NativeResult
    Value(Value)
    Throw(Value)
    Fault(Fault)

pub enum ModuleError
    Message(StrView)        # the host's reason, shown to the script

pub trait Host
    fn invoke_native(self: @&Self, id: NativeId, args: [HostValue]) -> Result<HostValue, NativeError>
    fn resolve(self: @&Self, spec: StrView, from: StrView) -> Result<String, ModuleError>
    fn now_ms(self: @Self) -> f64
```

`resolve` hands the module source to the engine as an owned `String`; the
module record owns it for the module's lifetime, so the AST's views stay valid
across host calls.

`Host` is a static trait (no `dyn`), so a test supplies a fake and the engine
monomorphizes once per host (`types.md`: traits are static). Tempest's bridge
implements it by matching `NativeId` to `sage_bridge`'s existing DOM
operations; the cut-over is mechanical, and z8 never imports Tempest.

Cut-over is ZM5. As built, Tempest's `lib/z8_bridge.ritz` defines its DOM
natives on the engine and builds `document`, elements and events in a
JavaScript prelude over them, so objects stay inside the engine and the
host sees only primitives and node ids; Tempest depends on z8 and no longer
on sage, and a z8 change that breaks the embedding breaks `./rz test
tempest`.

## 9. The bar: test262 and Node

### 9.1 test262

`test262` is pinned by repository URL, commit and tarball checksum in
`test262.lock`; `projects/z8/tools/fetch-test262.sh` fetches and verifies it,
and CI caches the result. It is not vendored: the suite changes and is large, and a
pin is more honest than a stale copy. The runner is `src/test262.ritz` (the
command line) over `lib/test262_run.ritz` (the suite walk, the child process
and the scheduler), with the format and verdict in `lib/test262.ritz` and the
report and exclusions in `lib/test262_report.ritz` and
`lib/test262_exclusions.ritz`; it is host code, not script code.

For each file the runner:

1. Splits the `/*--- … ---*/` YAML frontmatter with a small strict parser for
   the subset used (`includes`, `features`, `flags`, `negative`, `locale`).
   It does not depend on a general YAML library.
2. Selects modes: `onlyStrict` runs once strict; `noStrict` once sloppy; no
   flag runs both; `raw` skips the harness; `module` uses the module goal;
   `async` waits for `$DONE`.
3. Concatenates the harness files the test names (`sta.js`, `assert.js`,
   `propertyHelper.js`, `compareArray.js`, `asyncHelpers.js`,
   `doneprintHandle.js`) with the test source in a fresh realm.
4. Expects `negative` to produce a `SyntaxError` or the named error type in
   the named phase, and a non-negative test to complete without an uncaught
   throw. `$262` is provided: `evalScript`, `global`, `createRealm`,
   `detachArrayBuffer`, `gc` (a no-op that may trigger a full collection).
5. Classifies each test as pass, fail, or skip (a feature on the exclusion
   list), with a timeout and a per-test step budget. A crash of the process
   is a fail of that test, not of the run.

The summary reports counts per directory and per feature, and writes JSON for
the builder matrix. `--features`, `--dir`, `--jobs` (processes) and a
`--fail-fast` mode exist; `--jobs` is parallelism across processes, because
the engine is single-threaded. Exclusions live in `test262-exclusions.txt`,
one feature per line with the reason and the ticket that will remove it; an
exclusion with no ticket is an error in the runner's own self-test.

### 9.2 Node as differential reference

For tests whose expected behavior the spec leaves implementation-defined (or
where a failure needs triage), the runner can run the same harness + test under
a pinned Node 22 LTS and compare console output and the thrown error's
`name`/`message`. Node is a reference, not the bar: z8 passes when test262
passes, and a Node difference is evidence to read, not a verdict to copy.

### 9.3 Pass targets per milestone

| Milestone | test262 measure |
|---|---|
| ZM1 | sage's 174 tests ported and green; `language/expressions`, `language/functions`, `language/statements` smoke directories ≥ 50% |
| ZM2 | ES5-era directories ≥ 90%; no crash/timeout in the run. The directories and the measured rates are in [TEST262.md](TEST262.md) |
| ZM3 | ES2015+ directories ≥ 80%; modules, generators, promises, proxies individually ≥ 70% |
| ZM4 | no regression; GC/IC benchmarks recorded; full suite runs in the builder matrix within its time budget |
| ZM5 | Tempest cut-over complete; test262 is the regression bar for every later change |

Pass rates are measured and reported, never estimated in prose. A directory
that is not run is a skip with a reason, not a pass.

## 10. Milestones

Each milestone has a done-when that is a command's output, not a feeling. The
"first cards" are the order the work lands; they are named here, filed in
AGAST when the milestone starts, and not split out of this document.

### ZM0 — Foundation (now)

**Scope:** the package skeleton (#5194), this design, the Ritz parser
generator (#5180), ritzlib float (#5185), BigInt (#5186) and Unicode data
(#5200). Normalization (#5204) is needed before ZM3's
`String.prototype.normalize`, not here. No engine code that depends on a
prerequisite lands before it.

**Done when:** `./rz test z8` passes the skeleton; each prerequisite's own
gate is green; the grammar generator's output for the Ritz grammar is
byte-identical to `ritzgen_py`'s (#5180's bar).

**First cards:** skeleton; this document; prerequisites; the token enum and
lexer test corpus.

### ZM1 — Expressions, functions, objects

**Scope:** generated lexer and parser with the extensions in §3; validator;
AST arena; bytecode compiler; register VM; values and conversions; the
non-moving heap and mark-sweep GC; objects with shapes for properties;
control flow including `throw`/`try`/`catch`/`finally`; arrays and objects;
`Object`/`Function`/`Array`/`String`/`Number`/`Boolean`/`Error`/`console`;
sloppy and strict functions; closures; the CLI.

**Done when:** the 174 sage tests ported and green through z8, with its float
tests moved to F1's suite; a small hand-written ES5 suite (arithmetic,
coercion, closures, `try`/`catch`, property order) passes; a deliberate GC
stress script allocates and collects without a leak under `z8 --gc-stress`;
`z8 file.js` matches sage's exit-code contract.

**First cards:** tokens and lexer re-scan; grammar and generated parser; AST
and arena; validator; bytecode and compiler for expressions/statements;
VM dispatch and calls; heap and mark-sweep; objects/shapes; value conversions;
the CLI.

### ZM2 — Full ES5 and the test262 subset

**Scope:** getters/setters, property descriptors, `Object` completeness,
`Array` methods, `String` methods (UTF-16-correct), `JSON`, `Math`, `Date`
(UTC), `RegExp` (the new engine), `try`/`finally` edge cases, Annex B where web compatibility needs it, and the
test262 runner. `for-in`, labels, `switch`, `with` in sloppy code.

**Done when:** ES5-era test262 directories ≥ 90%; `z8 --test262` runs the
pinned suite in the builder matrix and reports counts; no test crashes the
process.

**First cards:** property descriptors and accessors; array/string/JSON
builtins; RegExp compiler and executor; Date; test262 frontmatter and harness
runner; exclusions file.

### ZM3 — ES2015 and later

**Scope:** `let`/`const` TDZ, destructuring, default/rest/spread, template
literals, classes and `super`, symbols, iterators/generators, promises and
async/await, modules, `Map`/`Set`/`WeakMap`/`WeakSet`, typed arrays and
`ArrayBuffer`/`DataView`, `Proxy`/`Reflect`, `Symbol.iterator` and the
iteration protocols, `WeakRef`/`FinalizationRegistry`,
`String.prototype.normalize` (U2).

**Done when:** ES2015+ directories ≥ 80%; modules pass their directory;
top-level await works; a Tempest-sized script (a page with DOM callbacks and
promises) runs through the embedding API.

**First cards:** TDZ and destructuring; classes; iterators and generators;
promises and jobs; modules and the loader interface; typed arrays; proxies.

### ZM4 — GC and inline caches (performance)

**Scope:** generational collection with write barriers; inline caches for
loads, stores and calls; shape/elements-kind tuning; value representation
measurement (NaN boxing only if it wins); bytecode dispatch measurement; a
benchmark harness and memory accounting.

**Done when:** a fixed benchmark set (recursion, property access, array
loops, string building, JSON round-trip) runs within the factor Aaron sets in
Open decision 13, measured against pinned Node 22; the numbers are committed
under `bench/`; and a GC stress run keeps live-heap growth bounded. No
regression in ZM1–ZM3 results.

**First cards:** write barrier and minor GC; load/store/call ICs;
megamorphic fallback; benchmark harness; heap accounting. These have landed:
`bench/run.sh` runs the fixed set against pinned Node with
`z8 --heap-stats` accounting, and `bench/RESULTS.md` records the numbers.

### ZM5 — Tempest cut-over

**Scope:** `lib/z8_bridge.ritz`; the `Host` implementation for the DOM,
events, timers and module fetching; Tempest's `ritz.toml` switched to z8;
the real-page smoke test; sage frozen as corpus.

**Done when:** `./rz test tempest` passes against z8; a page's scripts
mutate the DOM and dispatch events through the bridge; tempest no longer
imports sage; `./rz test sage` still passes as a frozen corpus.

**First cards:** bridge surface; DOM `NativeId` dispatch; event and timer
integration; the cut-over in `projects/tempest/ritz.toml`; the page smoke
test.

## 11. Open decisions for Aaron

1. **Edition and sloppy mode.** Recommendation: ECMAScript 2024, strict and
   sloppy with Annex B, because Tempest runs the web. Alternative: target
   ES2023 and add the 2024 deltas later; either is a small change if chosen
   before ZM2.
2. **VM dispatch.** Recommendation: start with a `match` loop and measure a
   handler table at ZM4. No decision needed unless ZM1's numbers are already
   unacceptable.
3. **RegExp engine placement.** Recommendation: a separate backtracking
   engine in z8 (§7), keeping `ritzlib.regex`'s dialect and linear-time
   guarantee intact. Alternative: add a backtracking tier to `ritzlib.regex`,
   which makes one engine serve two languages and weakens its guarantee.
4. **String representation.** Recommendation: Latin-1/UTF-16 union (§7).
   Alternative: always UTF-16 — simpler, twice the memory for ASCII.
5. **Math transcendentals.** Settled: ritzlib gained `ritzlib.math` (exp/log/
   pow, trigonometric and hyperbolic, rounding and decomposition) with
   spec edge-case tests, and z8's `Math` is built on it (§7). No function is
   excluded from test262.
6. **Date and time zones.** Recommendation: UTC-only through ZM3, with an
   IANA database and `Host` time-zone API before ZM5. Alternative: pull the
   time-zone card into ZM2 if Tempest needs local time early.
7. **test262 pin.** Recommendation: tarball + checksum fetched by
   `projects/z8/tools/fetch-test262.sh`, cached in CI, not vendored.
   Alternative: a git submodule, which pins the commit but adds submodule
   handling to every checkout.
8. **Sage's fate.** Recommendation: freeze sage at cut-over as a regression
   corpus and keep its 174 tests as z8's ported suite; do not delete it in
   the z8 change.
9. **Modules in the browser.** Recommendation: the engine exposes a loader
   interface and Tempest owns fetching, import maps and caching (§7). If
   Aaron wants z8 to own an HTTP-backed loader, that is a separate card and
   a network dependency the engine should not have.
10. **`Intl`.** Recommendation: out of scope until after ZM5; the
    `intl402` suite is not run and the exclusion names the eventual ECMA-402
    card. A browser will need it eventually; saying so now is better than
    discovering it at cut-over.
11. **Parser checkpoint breadth.** Recommendation: the cover-grammar plus
    bounded-checkpoint design in §3.1, not general backtracking. A general
    PEG-style parser is attractive and would make some productions easy, but
    it makes error messages and performance worse and is a bigger generator
    change than JS needs.
12. **Realms.** Recommendation: support multiple realms from ZM1 (they are a
    lookup-table split, not a second engine) so `$262.createRealm` and
    iframes are not retrofits. Alternative: one realm until ZM3, with
    `$262.createRealm` skipped.
13. **ZM4 performance bar.** Recommendation: a factor per benchmark (for
    example, interpreter within 5x of pinned Node 22 on the fixed set),
    recorded with the measurement, not one global number. Aaron sets the
    factor when ZM4 starts; until then it is a goal, not a merge gate.
