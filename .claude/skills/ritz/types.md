# Types, `match`, traits and generics

Rules: STANDARD.md S-MATCH-1..3, S-IMPL-1..3, S-NAME-2. Review items A11,
C9-C10, D1-D2. Spec §8-§12.

## Say it with a type

The type is where a design is right or wrong. A reviewer looks here first.

| Instead of | Write | Why |
|---|---|---|
| `kind: i32` with `KIND_*` constants and fields that only some kinds use | an `enum` whose variants carry their own data | a `match` must cover it; a variant can't have another's fields |
| `fn save(path: StrView, force: bool)` called as `save(p, true)` | an `enum Overwrite { Refuse, Force }` parameter | the call site says what it means; a third mode is one variant |
| two `bool` fields that can't both be true | one `enum` with the legal states | the illegal state has no spelling |
| `port: i64` where `-1` means "unset" | `port: Option<i64>` | absence is checked, not remembered |
| a `u8` from a wire or a register compared with constants | `enum Opcode: u8` and `Opcode.from(byte)` | an unknown byte is a `None` you must handle, not a silent default |
| `(i64, i64, bool)` with meaning by position | a `struct` with named fields | a tuple is for two things you destructure at once |
| a struct with every field `pub`-by-habit and invariants between them | a constructor that returns `Result<T, E>` or `Option<T>` | a literal zero-fills any field you forget, silently |
| parallel `Vec`s indexed together | one `Vec` of a struct | they can't get out of step |

```ritz
import ritzlib.option { Option }
import ritzlib.strview { StrView }

# The opcode byte of a frame, as the wire spells it. Stored as that byte.
pub enum Opcode: u8
    Text = 1
    Close = 8
    Ping = 9

impl Opcode
    pub fn name(self: Opcode) -> StrView
        match self                       # every variant; no `_`
            Text => "text"
            Close => "close"
            Ping => "ping"

# One decoded frame: each kind carries exactly what it has.
pub enum Frame
    Message(StrView)
    Heartbeat
    Shutdown
        code: u16
        reason: StrView

# The frame an opcode and payload make, or None for a byte that is no opcode.
pub fn decode(op: u8, payload: StrView) -> Option<Frame>
    let opcode: Opcode = Opcode.from(op)?
    match opcode
        Text => Some(Frame.Message(payload))
        Ping => Some(Frame.Heartbeat)
        Close => Some(Frame.Shutdown { code: 1000, reason: payload })

pub fn needs_reply(f: Frame) -> bool
    match f
        Heartbeat => true
        Message | Shutdown => false      # bare names test the variant alone

fn main() -> i32
    let ping: Opcode = Opcode.Ping
    let ping_name: StrView = ping.name()
    match decode(9, "")
        Some(f) => if needs_reply(f) and ping_name.eq("ping") then 0 else 1
        None => 2
```

Facts that shape these choices (§9, §10):

- A struct literal is the only way to make a struct, and a field it leaves
  out is zero. Nothing converts to a struct, and `as` does not convert one
  struct to another.
- An enum without a representation type is a one-byte tag plus its payload.
  `enum E: u8` is stored as that integer; `e as u8` reads it; `n as E` is
  refused; `E.from(n)` is an `Option<E>` (the module must import
  `ritzlib.option`).
- A bare variant (`Heartbeat`) works when exactly one enum in scope declares
  it; otherwise qualify it (`Frame.Heartbeat`). An arm is resolved against
  the scrutinee's enum, so arms stay bare.
- A named-field variant is built and matched by name (`Shutdown { code,
  reason }`) or by position (`Shutdown(c, _)`).

## `match`

1. **Name every variant** of an enum. A new variant then fails to compile at
   each `match` that has to handle it.
2. **`_` means "none of these"**: `false`, `None`, an empty name, `pass`. It
   never gives a real output. `_ => "add"` in a table from an operator to its
   opcode makes every variant the table forgot come out as an add, with no
   error. Variants with no output are listed together and give an error the
   caller reports.
3. **Each case is decided once.** No arm for a case an earlier `return`
   already handled; no condition re-tested in three checks in a row (test it
   once and nest the checks under it).
4. **An `if`/`else if` chain of `==` on an enum is a `match`** that lost its
   exhaustiveness check.
5. A payload pattern binds names; it does not match values. To branch on the
   payload, `match` it in the arm. Nested matches are normal Ritz:
   `projects/razm/src/expr.ritz` is full of them.

## Data belongs in a table

A fixed mapping is a module-level `const` array, not a chain of `if`s or a
`match` with twenty arms that differ only in their literals. It lives in
read-only data, costs nothing to build, and is one line to extend.

```ritz
import ritzlib.option { Option }
import ritzlib.strview { StrView }

struct Unit
    suffix: StrView
    bytes: i64

const UNITS: [3]Unit = [
    Unit { suffix: "k", bytes: 1024 },
    Unit { suffix: "m", bytes: 1048576 },
    Unit { suffix: "g", bytes: 1073741824 }
]

# The multiplier a size suffix names.
pub fn unit_bytes(suffix: StrView) -> Option<i64>
    for u in UNITS
        if u.suffix.eq(suffix)
            return Some(u.bytes)
    None

fn main() -> i32
    (unit_bytes("m").unwrap_or(0) - 1048576) as i32
```

`projects/razm/src/parse.ritz` (`MNEMONICS`) and `src/insn.ritz` (the register
name tables) are the model.

## Methods

A public operation on a type the module declares is a method in its `impl`,
called `x.verb()`: not a free `type_verb(x: @Type)`. Method syntax reaches
only methods. A free function is right for a constructor (`tree_new()`), for
an operation over several types, and for a generic helper, since a method
can't have type parameters of its own. An `impl` lives in the file that
declares the type and covers every instance: `impl<T> Stack<T>`, never
`impl Stack<u8>`.

## Traits and generics

Traits are static: no `dyn`, no trait objects, no runtime polymorphism. A
trait earns its place when there are two implementations, and the usual
second one is a test's fake. That is how code that touches a disk, a socket
or a register gets tested.

```ritz
import ritzlib.errno { Errno }
import ritzlib.result { Result }

# Where bytes go. The real one writes a file; a test's counts them.
pub trait Sink
    fn put(self: @&Self, data: [u8]) -> Result<(), Errno>

pub struct Counting
    bytes: i64

impl Sink for Counting
    fn put(self: @&Counting, data: [u8]) -> Result<(), Errno>
        self.bytes += data.len
        Ok(())

# One line to any Sink.
pub fn write_line<S: Sink>(out: @&S, text: [u8]) -> Result<(), Errno>
    out.put(text)?
    out.put("\n")

[[test]]
fn test_write_line_adds_one_newline() -> i32
    var sink = Counting { bytes: 0 }
    match write_line(@&sink, "abc")
        Ok(_) =>
            assert sink.bytes == 4, "3 bytes and the newline"
        Err(_) =>
            assert false, "Counting never fails"
    0
```

`projects/buddhafinger/src/platform/save.ritz` (`SaveIo`) and
`projects/harland/nic/src/e1000e.ritz` (`Regs`) are this pattern at full size.

- `+`, `-`, `*` and unary `-` work on a struct with `impl Add`, `Sub`, `Mul` or
  `Neg` (§7.13): `fn add(self: @V, other: @V) -> V`. The left operand picks the
  impl, so it is `v * 2.0`, never `2.0 * v`. For vectors, matrices, money and big
  numbers, where the operator means what it means on a number.
- A bound is written `<T: Sink>` or `<K: Hash + Eq, V>`. There is no `where`.
- A trait with one implementation and no fake is speculation: write the
  struct, and add the trait when the second implementation exists.
- Generics are monomorphised: each instance is its own code. A generic
  function that only ever sees one type is a plain function.
- For "one of several kinds" at run time, use an `enum`, not a trait.
- A callback is a named function passed as `fn(A) -> B`; what a closure would
  have captured is a struct the function takes as a parameter.
- `type Name = Existing` is an alias, not a new type. For a distinct type,
  wrap it in a one-field struct (`struct NodeId { index: i64 }`).
