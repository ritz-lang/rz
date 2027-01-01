# Ownership, borrowing and release

Rules: STANDARD.md S-PTR-1..7, S-IMPL-3, S-OWN-1..4. Review items A4, A9, C8,
D3. Spec §13.

## Copy types and move-only types

A type is **move-only** when it implements `Drop`, or holds something that
does. `String`, `Vec<T>`, `Box<T>` and `HashMap` are. Everything else is a
**copy type**: integers, `bool`, pointers, references, `StrView`, `Span<T>`,
and any struct or enum built only from those. Using a copy type by value
copies it. Using a move-only value by value moves it, and the old binding is
dead until something is assigned to it again.

## A parameter says what the function does

| The function | Parameter | Call site |
|---|---|---|
| reads a small copy type (`i64`, `StrView`, a two-field struct) | `x: T` | `f(x)` |
| reads a struct it does not keep | `x: @T` | `f(@x)` |
| changes the caller's value | `x: @&T` | `f(@&x)` |
| takes ownership of a move-only value | `x: T` | `f(x)`, and `x` is gone |
| reads or writes a run of elements | `xs: [T]`, or `s: StrView` for text | `f(@array)`, `f(@vec)`, `f(text)` |

A receiver follows the same table: `self: @T` reads, `self: @&T` changes,
bare `self` consumes a move-only value or works on a copy. A method call
lends the receiver for you (`x.bump()`); nothing else borrows implicitly.

Don't write `x:= T` (it means exactly `x: T`) and don't write `x: *T` unless
the function is a syscall wrapper, an allocator, or a private function of the
type that owns the memory. A raw `self: *T` says nothing about what the method
does and lets a null in.

```ritz
import ritzlib.string { String, string_from }

struct Point
    x: i64
    y: i64

pub struct Label
    text: String
    at: Point

fn width(p: Point) -> i64                 # a small copy type: by value
    p.x

fn length(l: @Label) -> i64               # reads a struct it does not keep
    l.text.len()

fn move_to(l: @&Label, at: Point)         # changes the caller's value
    l.at = at

fn into_text(l: Label) -> String          # takes ownership: `l` moves in
    l.text

fn main() -> i32
    var l = Label { text: string_from("origin"), at: Point { x: 0, y: 0 } }
    move_to(@&l, Point { x: 3, y: 4 })
    let n = length(@l) + width(l.at)
    let text = into_text(l)               # `l` is gone after this line
    (n - 9 + text.len() - 6) as i32
```

## What a function returns

A value, a borrow of something the caller lent, or a view of it. Not a raw
`*T`, and never a reference to, or a view of, its own local or by-value
parameter.

- You computed it: return the value (a struct, a `String`, a `Vec`).
- It lives in something the caller lent you: `Option<@T>`, `Option<@&T>`, a
  `StrView`, a `[T]` (see `errors.md`, "A lookup that lends").
- It is one heap object with one owner: `Box<T>`.

## The borrow rules, as you meet them

Any number of `@x`, or exactly one `@&x`, and a borrow can't outlive the
owner. The compiler checks the first on *places*: `x`, `x.f`, `x[i]`.

| The compiler says | What happened | Do |
|---|---|---|
| ``use of moved value: `s` `` | you passed a `String`/`Vec` by value, then used it | lend it (`@s`), change the callee to take `@T`, or `s.clone()` if two owners are right |
| ``cannot borrow `v` as mutable - `v` is already borrowed as immutable`` | an `@v[i]`, a `Span` of `v` or a `for` through `v[i].f` is live while you `push` | copy what you need into a local first, or end the borrow's block |
| ``cannot borrow `x` as immutable - `x` is already borrowed as mutable`` | `put(@&x, get(@x))`: the arguments of one call are live together | `let v = get(@x)` on its own line |
| `cannot move out of a reference` | `*r` or `r.field` by value, of a move-only type; or a `for` binding over move-only elements, pushed or passed on | borrow it (`@r.field`), or have the owner hand it over (`v.pop()`, `v.remove(i)`) |
| `cannot move out of an array element` | `consume(a[i])` | `@a[i]`, or keep the items in a `Vec` and `pop`/`replace` |
| ``cannot return a reference to local `c` `` | `return @c` | return `c` |
| ``cannot return a view of parameter `t` `` (or ``of local `s` ``) | the value returned is, or holds, a view of the fn's own copy: `t.name.as_view()`, or a struct with `@args` in it | take `t: @T`, or return the owner (`String`, `Vec`). If the text came from elsewhere (a literal, a table), the callee lent `@s` should take a `StrView` |
| `` `x` may be unwritten: `x` has no initialiser `` | a path reaches this read without writing `x`; storing elements never writes an array | give the `var` a value (`[0; N]`, `T {}`), or write it on every path |
| ``` `args` borrows from `text`, which is dropped at F:L:C (end of match arm) ``` | a view (`s.as_view()`, `v[a..b]`, `@x`) is read after what it views ended with its block, arm or loop body, moved or was reassigned | `match @x` so the payload borrows in place, declare the owner in the outer block, or copy the text out (`string_from(v)`) |
| ``a store into a call's temporary is lost`` | `make().n = 2` | bind the call to a `var` first |

Disjoint fields don't overlap (`swap(@&c.x, @&c.y)` is fine); two indexes
always do. `@x` held in a raw `*T` is not a borrow, so nothing protects it.

A view in a local, in a field of a local, or in an `Option` or tuple is
followed to every read, and to a `return` or tail that would take it out of
the function without its owner: return the owner, own the text
(`BadPid(String)`, not a `StrView` of a local), or let the caller hold what
is viewed. Not checked, so on you: a view stored through a
reference or pointer or in a global, one a callee keeps (`names.push(s.as_view())`),
a returned view that a call with several arguments may have made, and anything
that went through `as`. When a struct holds a view or a reference,
the comment on the field says what must outlive it.

## Release: `Drop`, then `defer`, never by hand

A type that owns something implements `Drop`; the compiler calls it once, at
the end of the owner's scope, on every exit. Cleanup that has no `Drop` type
goes in a `defer` on the line after the acquire. It runs on every exit too, in
reverse order, after the return value is evaluated.

```ritz
import ritzlib.bump
import ritzlib.fd
import ritzlib.option { Option }

# A scratch arena that releases itself.
pub struct Scratch
    arena: BumpArena

pub fn scratch_new(size: i64) -> Option<Scratch>
    let arena: BumpArena = arena_new(size)?
    Some(Scratch { arena: arena })

impl Drop for Scratch
    fn drop(self: @&Scratch)
        self.arena.destroy()

# The first byte of a file. `Fd` has no Drop yet, so the close is deferred.
pub fn first_byte(path: StrView) -> Result<u8, Errno>
    var file: Fd = fd_open(path, O_RDONLY, 0)?
    defer file.close()
    var buf: [1]u8 = [0]
    file.read_exact(@buf)?          # on Err the file is still closed
    Ok(buf[0])
```

- Don't call `s.deinit()` / `v.deinit()` on a binding, and never call `drop`:
  the compiler's call would release it a second time.
- Don't repeat cleanup before each `return`. If you see the same release on
  three lines, it is a missing `defer` or a missing `Drop`.
- `malloc`, `free`, `heap_alloc`, `mmap` appear only inside the type that owns
  the memory. Everyone else uses `String`, `Vec<T>`, `Box<T>` or a `BumpArena`.
- A global can't hold a `Drop` type. Hold a pointer, allocated once.

**A `Vec` owns its elements.** Dropping a `Vec<String>` (or a `Vec` of any
type that owns something) drops each element, then frees the buffer; `clear`,
`truncate`, `set` and a store `v[i] = x` drop what they discard, so store only
over a slot that holds a value. A type holding one needs no `Drop`
of its own for it. An element leaves the Vec only by moving out (`pop`,
`remove`, `replace`); `v.get(i)` of a move-only element is refused, since the
copy would be a second owner: borrow `@v[i]` instead.

```ritz
import ritzlib.gvec { Vec, vec_new }
import ritzlib.option { Option }
import ritzlib.string { String, string_from }
import ritzlib.strview { StrView }

# Owned lines. The views `get` hands out live as long as the Lines does.
pub struct Lines
    items: Vec<String>

pub fn lines_new() -> Lines
    Lines { items: vec_new<String>() }

impl Lines
    pub fn push(self: @&Lines, text: StrView)
        self.items.push(string_from(text))

    pub fn get(self: @Lines, i: i64) -> Option<StrView>
        if i < 0 or i >= self.items.len
            return None
        Some(self.items[i].as_view())

fn main() -> i32
    var lines = lines_new()
    lines.push("first")
    match lines.get(0)
        Some(text) => (text.len - 5) as i32
        None => 1
```

## Handles instead of pointers

A tree, a graph or a table of things that refer to each other does not need
pointers or references between its nodes. Keep the nodes in one `Vec` that a
single struct owns, and refer to a node by a small copy-type handle. Nothing
dangles, the nodes are one allocation, and every type that holds a handle
stays a copy type.

```ritz
import ritzlib.gvec { Vec, vec_new }

# A handle to one node: a copy type, stored and passed freely.
pub struct NodeId
    index: i64

pub enum Node
    Leaf(i64)
    Add(NodeId, NodeId)

# Owns every node of one expression.
pub struct Tree
    nodes: Vec<Node>

pub fn tree_new() -> Tree
    Tree { nodes: vec_new<Node>() }

impl Tree
    pub fn add(self: @&Tree, node: Node) -> NodeId
        self.nodes.push(node)
        NodeId { index: self.nodes.len - 1 }

    pub fn eval(self: @Tree, id: NodeId) -> i64
        match self.nodes[id.index]
            Leaf(n) => n
            Add(a, b) => self.eval(a) + self.eval(b)

fn main() -> i32
    var t = tree_new()
    let two = t.add(Node.Leaf(2))
    let three = t.add(Node.Leaf(3))
    let sum = t.add(Node.Add(two, three))
    (t.eval(sum) - 5) as i32
```

This is `Expr` and `Exprs` in `projects/razm/src/expr.ritz`.

## Raw pointers

`*T`, `null`, pointer arithmetic, `ptr_read<T>(p)` and `as` between pointer
types belong in four places: a syscall or `extern fn` wrapper, an allocator,
the private functions of a type that owns raw memory, and hardware (MMIO,
`asm`). There, mark the function so the conformance report can count it, with
a reason a reviewer can check:

```text
# standard-exempt: raw-ptr-param, ptr-len-param: the write(2) syscall ABI
pub fn sys_write(fd: i32, buf: *u8, n: i64) -> i64
```

Outside those places a raw pointer is a finding. `(*p).field` is noise even
where a pointer is right: `p.field` reaches through any number of pointer
levels.
