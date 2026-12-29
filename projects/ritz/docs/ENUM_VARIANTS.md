# Enum Variants

**Status**: design accepted, implementation in progress (AGAST #1282)
**Applies to**: ritz0 (Python bootstrap) and ritz1 (self-hosted)

This document specifies the three declaration forms for enum variants, the
memory layout they share, and the pattern-matching rules that bind their
payloads. It also records the central design decision — *struct-style variants
are sugar, not a distinct kind* — together with the alternative that was
rejected.

---

## 1. The three forms

```ritz
pub enum BrowserToTabMsg
    # (a) bare / unit variant — no payload
    Stop

    # (b) tuple variant — positional payload
    Reload(i32)

    # (c) struct variant — named payload, indented block
    SetViewport
        width: u32
        height: u32
```

All three are the same construct with different amounts of syntax. A variant
has an ordered list of payload fields; the forms differ only in whether that
list is empty, written positionally, or written with names.

### Why an indented block rather than braces

Ritz is indentation-based, and every *declaration* in the language already
introduces its members with an indented block — `struct`, `trait`, `impl`, and
the enum body itself. Struct variants follow that rule, so a struct variant's
field block is lexically identical to a `struct` field block:

```ritz
struct Viewport          pub enum Msg
    width: u32               SetViewport
    height: u32                  width: u32
                                 height: u32
```

Braces were considered and rejected *for declarations*. Note that this is not
an argument that braces are un-Ritzy in general: `Point { x: 1, y: 2 }` is
already the struct **literal** syntax. The split is deliberate and consistent —

| Position | Syntax | Precedent |
|---|---|---|
| Declaring fields | indented block | `struct`, `trait`, `impl` |
| Constructing a value | `Name { field: value }` | struct literals |

so a struct variant declares like a `struct` and (optionally, see §4)
constructs like one. Importing Rust's `Navigate { url: String }` *declaration*
form would have been the only brace-delimited declaration block in the
language.

---

## 2. Decision: named fields are sugar

> **A struct variant is a tuple variant whose fields also have names.**

`SetViewport { width: u32, height: u32 }` and `SetViewport(u32, u32)` produce
**the same tag, the same payload layout, and the same ABI**. The names are
retained in the AST for pattern matching, construction, diagnostics and
metadata, but they do not create a new kind of variant and they do not change a
single byte of the emitted representation.

Consequences:

- Positional patterns work on struct variants: `SetViewport(w, h)`.
- Named patterns work (§4) and are the recommended form for 3+ fields.
- Field **order** is significant, because it defines the payload layout.
  Reordering fields in a declaration is an ABI break, exactly as it is for a
  `struct`.

### Rationale

1. **The codebase already assumes it.** `projects/tempest/lib/ipc.ritz`
   declares struct-style variants while `lib/tab_renderer.ritz:100` matches
   them positionally (`Navigate(url)`, `SetViewport(width, height)`). Under the
   sugar reading, tempest compiles as written on both sides. Nothing had ever
   compiled this code, so the inconsistency was never reconciled; sugar
   reconciles it in the direction that requires no rewrite.
2. **Precedent in this repo.** AGAST #1285 made `[T]` sugar for `Span<T>`
   rather than introducing a parallel slice type. Same instinct: prefer a
   surface form that lowers onto an existing representation over a second
   representation that must be kept in sync forever.
3. **Two compilers must agree.** Ritz is self-hosting; every representational
   choice has to be implemented twice and stay bit-identical. Sugar has no
   representation of its own, so there is nothing to diverge. A distinct kind
   would double the layout, construction and match-lowering surface in both
   ritz0 and ritz1.
4. **It is the smaller change.** Under sugar, `Variant.fields` stays a
   positional `List[Type]` and gains an optional parallel list of names. Every
   existing consumer — layout, monomorphization, metadata, match lowering —
   keeps working untouched.

### Rejected alternative: struct variants as a distinct kind

Under this reading, `SetViewport { .. }` could only be matched by naming its
fields; `SetViewport(w, h)` would be a type error, and the compiler would track
"tuple variant" and "struct variant" as separate cases through every pass.

It is arguably cleaner — it makes field names load-bearing rather than
decorative, and it prevents positional matching on a variant whose author
intended names to be the interface. It is what Rust does.

Rejected because:

- It requires rewriting every struct-variant match arm in tempest, which
  substantially defeats the stated purpose of implementing the feature rather
  than rewriting the calling code.
- It doubles the implementation surface in *both* compilers, and ritz1 is
  significantly behind ritz0 on enums already (§6). Adding a second variant
  kind to a compiler that currently discards payload types entirely is the
  wrong order of operations.
- The strictness it buys can be added later as a lint or an opt-in check
  without changing the representation. Going from sugar to distinct is a
  compatible tightening; going the other way is not.

---

## 3. Memory layout

An enum value is a tag followed by a payload buffer sized for the largest
variant, in a packed struct:

```
<{ i8 tag, [pad x i8]?, [max_payload/W x iW] data }>
    index 0    index 1        index 1 or 2
```

- **Tag** is `i8` at struct index 0. The tag value is the variant's
  ordinal in the declaration — first variant is 0. The one exception is a
  fieldless enum with a representation type (`enum E: i32`, LANGUAGE_SPEC
  §10.1, AGAST #4574): its body is `{ i32 }` (the repr type), holding the
  variant's discriminant rather than its ordinal.
- **Padding** is present only when the payload needs alignment greater than 1.
  Its width is `(max_align - (1 % max_align)) % max_align`, i.e. enough to push
  the data buffer to `max_align`. When present the data buffer is at index 2,
  otherwise index 1.
- **Data** is `[max_payload/W x iW]`, where `max_payload` is the maximum over
  all variants of that variant's total field size (§3.1) and the word `W` is
  the largest power of two dividing both `max_payload` and `max_align`, so the
  words cover the payload exactly. `Option<i64>` is
  `<{ i8, [7 x i8], [1 x i64] }>`; a 5-byte payload that is 4-aligned stays
  `[5 x i8]`. Typed words let -O2 store a payload as words, which the load
  that reads it back can forward from; byte stores it could not.
- **Packed**: the enum is 1-aligned, so its size is exactly
  `1 + pad + max_payload` and a struct places it right after a byte. A struct
  field that holds an enum, an array of enums and an enum nested in another's
  payload are laid out from those bytes, not from the words' alignment.
- An enum whose variants are all bare lowers to `{ i8 }` with no data buffer.

Payloads are stored inline, by value; enum values are passed and returned by
value.

### 3.1 Field offsets within the payload

Fields are laid out in declaration order, each at the next offset that
satisfies its own alignment:

```
offset = 0
for field in variant.fields:
    offset = align_up(offset, align_of(field))
    place field at offset
    offset += size_of(field)
variant_size = align_up(offset, max_align_of_variant)
```

Interior alignment padding is **required**. A naive running sum
(`offset += size`) places, for example, the `String` in

```ritz
ConsoleLog
    level: i32
    message: String
```

at byte offset 4, where `String` needs 8-byte alignment. The emitter bitcasts
the payload buffer to a typed pointer and loads through it, so LLVM is entitled
to assume natural alignment; a misaligned load there is undefined behaviour,
not merely slow.

Construction and pattern binding compute these offsets with the *same* routine.
Any divergence between the two silently reads a field from the wrong address,
so they must stay in lockstep.

### 3.2 Worked example

```ritz
pub enum Msg
    Stop                     # tag 0, 0 bytes
    Reload(i32)              # tag 1, 4 bytes
    ConsoleLog               # tag 2
        level: i32           #   offset 0, 4 bytes
        message: String      #   offset 8 (aligned up from 4), 24 bytes
```

`max_align` = 8 (String), `max_payload` = 32 (ConsoleLog), so:

```llvm
%enum.Msg = type <{ i8, [7 x i8], [4 x i64] }>   ; 40 bytes
```

`ConsoleLog` is constructed by storing tag `2` at index 0, then `level` at data
offset 0 and `message` at data offset 8.

### 3.3 Payload buffer GEP — a standing trap

The data buffer is an array of words, so a field's byte offset is taken on an
`i8*` view of it (ritz0's `_enum_payload_at`; ritz1 GEPs `i8` from field 2):

```llvm
; correct — byte `offset` within the buffer
%bytes = bitcast [N x i64]* %data to i8*
getelementptr i8, i8* %bytes, i32 <offset>

; WRONG — strides by whole words; byte offset becomes 8*<offset>
getelementptr [N x i64], [N x i64]* %data, i32 0, i32 <offset>

; WRONG — strides by the whole array; byte offset becomes 8*N*<offset>
getelementptr [N x i64], [N x i64]* %data, i32 <offset>
```

The single-index form was the pre-existing bug that made every variant with
more than one field silently corrupt the stack (see §6). It is offset-0-correct,
so single-field variants — the only kind ritzlib uses — masked it completely.

---

## 4. Pattern matching

A variant pattern binds payload fields to names in the arm body. All three
forms below are accepted; which are available depends on how the variant was
declared.

```ritz
match msg
    # bare variant — no binding
    Stop => stop_loading(renderer)

    # positional binding — available for tuple AND struct variants
    SetViewport(width, height) => set_viewport(renderer, width, height)

    # named binding — struct variants only
    ConsoleLog { level, message } => log(renderer, level, @message)

    # wildcards discard a field without binding it
    Reload(_) => reload(renderer, 0)
```

Rules:

- **Positional patterns** bind by position and are valid for any variant with a
  payload, struct-declared or not. Arity must match the variant's field count.
- **Named patterns** are valid only for struct-declared variants. Each named
  field must exist on the variant. Order does not matter; naming a subset is
  permitted only via an explicit `..` rest pattern (not yet implemented — until
  then, all fields must be named). Each field is named once (AGAST #4187).
- Bindings are introduced by value into the arm's scope and removed at the end
  of the arm.
- A bare `IDENT` pattern that is not a known variant of the scrutinee's enum is
  a catch-all binding, as today.

Qualified forms (`Msg.SetViewport(w, h)`) follow the same rules.

---

## 5. Construction

```ritz
let a = SetViewport(640, 480)                    # positional
let b = SetViewport { width: 640, height: 480 }  # named (struct variants only)
let q = Msg.SetViewport { height: 480, width: 640 }  # named, qualified
let c = Msg.Stop                                 # bare
```

Named construction reuses the existing struct-literal syntax and is checked the
same way as a named pattern: every field must be present exactly once. Both
forms lower to identical IR: every compiler rewrites the named form into the
positional one (ritz0 `named_variants.py`, ritz1 `named_variants.ritz`, AGAST
#4187), so the values are evaluated in field order. The qualified literal
`Msg.SetViewport { .. }` (AGAST #4275) becomes `Msg.SetViewport(640, 480)`
the same way; its errors are the unqualified form's, located at `Msg`. It is
a literal only when a `name:` follows the brace, so a field access is never
taken for one.

---

## 6. Compiler status and the ritz0/ritz1 parity gap

The two compilers are **not** at the same level on enums, and this feature is
gated on closing part of that gap.

| Capability | ritz0 | ritz1 |
|---|---|---|
| Bare variants | yes | yes |
| Single-field tuple variants | yes | yes; user enums construct (`Holds(x)`, unqualified) and bind them since #1797 |
| Multi-field tuple variants | parser yes; **emitter miscompiled** (fixed, §3.3) | yes (#1295): every field constructed and bound at its ritz0 offset |
| Struct variants | yes; named patterns and construction since #4187, qualified construction since #4275 | parsed and laid out (#1797); constructed and matched positionally (#1295) and by name, `V { a: 1 }` / `V { a } =>` (#4187), `E.V { a: 1 }` (#4275) |
| Payload types retained by parser | yes | yes, in each `EnumDef`'s variants (#1797, #3994) |
| Enum AST node | yes (`EnumDef`/`Variant`) | yes (`EnumDef`/`EnumVariant`, `Module.enums`, #3994) |
| Payload sizing | exact, per enum | Result/Option: exact, ritz0's `<{ i8, [P x i8], [N/W x iW] }>` from the mangled type arguments (#1898; a fixed `[144 x i8]` before). Non-generic user enums: the same ritz0 layout from the recorded variant fields (#1797); all-unit stays `{ i8 }` |
| Payload load | per-field, typed | per-field at its offset in field 2 (#1295); scalars at their own width (#1898) |
| Match bindings per pattern | N | N (#1295), names or `_`; no literals in fields |
| Generic enum specialization | yes | instances from a typed slot (#2422); `Slot<T>` struct variants run |

Three pre-existing defects were found while surveying, all masked by the fact
that no code in the repo had ever used a variant with more than one field:

1. **ritz0 payload GEP** (§3.3) — single-index GEP on the buffer. Every field
   after the first was written and read `N × offset` bytes outside the enum.
   Both tests and construction agreed on the wrong address, so values sometimes
   survived while adjacent stack was destroyed. *Fixed.*
2. **ritz0 interior alignment** (§3.1) — offsets were a naive running sum, so a
   field needing 8-byte alignment after an `i32` was misaligned.
3. **ritz1 fixed payload bound** — *(fixed for Result/Option by AGAST #1898,
   which computes ritz0's exact layout from the mangled type arguments)*
   `TAGGED_ENUM_PAYLOAD_BYTES = 32` was a
   conservative bound chosen when payloads were single scalars. tempest's
   `FetchRequest` (u64 + String + i32 + Vec + Vec = 84 bytes) overflows it.
   ritz1 must compute exact sizes, which requires the parser to stop discarding
   variant payload types. *(User enums: AGAST #1797, which records them.)*

The regression matrix runs every case against ritz0, ritz1 and
ritz1. Since AGAST #1295, `test_issue_struct_enum_variants` and
`test_issue_enum_multi_field_tuple` pass on all three, the latter pinning each
field's byte offset to ritz0's.

How ritz1 does it (#1295): the grammar records every payload type
(`variant_type`) and every pattern binding (`pattern_binds`). A *variant
selector*, `vi + k * VARIANT_FIELD_STRIDE`, names field k of variant vi to the
payload helpers, which lay the field out with `variant_field_offset`, the same
walk that sizes the enum. Passes written for the single `Some(v)` binding run
once per binding through `arm_select_bind`. The enum itself is an `EnumDef`
node under `Module.enums` (#3994); the parser builds it and the import merge
appends to it, so declaration order is the index order every accessor uses.

---

## 7. Related issues

- **#1291** — nested variant patterns. Out of spec (LARB R76): a variant's
  payload pattern is a name or `_`, and all three compilers refuse
  `Ok(Simple(x))` and `Some(0)` at the inner pattern (#4001).
- **#1279** — incremental-cache staleness. `ritz1`'s `.ll` cache keys on source
  content plus a compiler fingerprint; see `docs/STALE_LL_CACHE_TRAP.md`. Any
  emitter change invalidates it, but always confirm with a clean
  `rm -rf ritz1/build` before believing a matrix result.
