# Idiomatic Async Patterns in Ritz

This document describes the idiomatic patterns for async/await in Ritz: the
language's part first (patterns 1 to 3), then waiting and tasks on ritzlib's
runtime (patterns 4 to 8).

## Reference Example

See `examples/tier5_async/75_async_reference/src/main.ritz` for a complete program.

## Core Concepts

### Poll Encoding
A hand-written **poll source** (an `Option<T>`-returning call awaited
directly in an async fn) uses:
- `None` = Pending (operation not complete, will be resumed)
- `Some(v)` = Ready, and `await` is `v`: any T, an i32's `-1` and `-4096` included

No value is reserved: the status is the `Option`'s (AGAST #4558).  T comes
from the declared return type of the fn or method the source calls, so an
i64, pointer or struct source needs no cast (AGAST #4604).

### Future Generation
When you write:
```ritz
async fn my_func(x: i32) -> i32
    x + 1
```

The compiler generates:
- a `my_func$Future` struct (holds parameters and state)
- a `my_func$poll(*my_func$Future) -> bool` function (state machine); it
  returns `false` while Pending and `true` once finished, having written the
  result into the future's `__result` field (LARB R78)

`$` is not an identifier character, so neither name can be written in Ritz
source (AGAST #3606). They are implementation details: hold a future untyped
and drive it through the executor API (`future_poll(@&f)`, `block_on`).

## Pattern 1: Simple Async Function

```ritz
async fn add_values(a: i32, b: i32) -> i32
    a + b
```

Usage (the future's type is unspellable, so hold it untyped):
```ritz
var future = add_values(10, 32)
if future_poll(@&future)
    let result: i32 = future.__result
```

## Pattern 2: Async Calling Async (Chaining)

```ritz
async fn compute_base(x: i32) -> i32
    x * 3

async fn compute_derived(x: i32) -> i32
    let base: i32 = await compute_base(x)
    base + 10

async fn compute_final(x: i32) -> i32
    let derived: i32 = await compute_derived(x)
    derived * 2
```

The `await` keyword suspends until the inner async completes. The compiler handles state machine transitions automatically.

## Pattern 3: Multiple Sequential Awaits

```ritz
async fn pipeline(x: i32) -> i32
    let a: i32 = await step_a(x)
    let b: i32 = await step_b(a)
    let c: i32 = await step_c(b)
    c
```

Each `await` is a potential suspension point. The state machine tracks which await we're at.

## Pattern 4: Wait, Then Act

An `async fn` never blocks. It waits for the thing it needs on a poll source
of `ritzlib.async.runtime`, and then makes the call that can no longer block.
While it waits, the runtime runs the program's other tasks.

```ritz
import ritzlib.async.runtime { readable }
import ritzlib.errno { Errno }
import ritzlib.fd { Fd }
import ritzlib.result { Result }

# One read of `fd`, once it has something: the count, 0 at the end.
async fn read_some(fd: @Fd, buf: [u8]) -> Result<i64, Errno>
    await readable(fd)
    fd.read(buf)
```

| Poll source | Ready when |
|-------------|------------|
| `readable(@fd)` / `writable(@fd)` | a read / write of `fd` would not block |
| `readable_by(@fd, deadline)` / `writable_by(@fd, deadline)` | the same (`true`), or `deadline` passed first (`false`) |
| `reached(deadline)` | the clock reached `deadline` |
| `any_ready(fds, deadline)` | one of several fds is ready: poll(2) as a source |
| `task.finished()` | a spawned task has finished |
| `queue.received()` (`ritzlib.async.queue`) | an item was pushed, or the queue closed |
| `child.exited()` (`ritzlib.command`) | a child process has exited |

`pause(d)` is an async fn that lets `d` pass, and `deadline_in(d)` makes the
`Instant` the `_by` sources take. `fd` is a `ritzlib.fd` `Fd`, never a raw
descriptor number.

## Pattern 5: A Time Limit

**A poll source's call is evaluated again at every poll, arguments included.**
Compute the deadline once, before the `await`:

```ritz
# The read, or Err(TimedOut) when nothing arrives within `limit`.
async fn read_within(fd: @Fd, buf: [u8], limit: Duration) -> Result<i64, Errno>
    let end: Instant = deadline_in(limit)       # bound once
    let arrived: bool = await readable_by(fd, end)
    if not arrived
        return Err(Errno.TimedOut)
    fd.read(buf)
```

`await readable_by(fd, deadline_in(limit))` compiles and never times out: its
deadline moves forward at every poll. A test of a time limit bounds the time
taken, not only the answer.

## Pattern 6: Tasks

A task is a future the runtime runs beside the others, on one thread. The
caller keeps each future in a local until the run that polls it returns.

```ritz
fn main() -> i32
    var rt: Runtime = Runtime.new()
    var reading = read_loop(@&state)
    var ticking = tick(@&state)
    rt.spawn(@&reading)
    rt.spawn(@&ticking)
    match rt.run_spawned()              # both, to their ends
        Ok(_) => 0
        Err(_) => 1
```

From inside a task, `spawn_task(@&f)` starts another and `await
task.finished()` waits for it; that pair is a join. `rt.block_on(@&main_task)`
runs one future to its end with whatever it spawns.

Tasks hand each other values through a `TaskQueue<T>`: any task pushes, one
waits. `received()` gives `None` once the queue is closed and empty, which is
how the pushing side says it is done.

```ritz
async fn consume(lines: @&TaskQueue<String>, out: @&Vec<String>)
    loop
        match await lines.received()
            Some(line) => out.push(line)
            None => return
```

There is no cancellation and no `select` syntax. A task ends when its fn
returns, so the way to stop one is to tell it: a flag it reads between waits,
a closed queue, a `TaskWaiter` it listens on. Waiting for the first of
several things is one poll source that looks at each (a queue and a deadline,
several fds with `any_ready`), not a race between futures.

## Pattern 7: A Poll Source of Your Own

A poll source is an ordinary fn or method that returns `Option<T>`. On the
path that answers `None` it must have parked the task: it calls one of the
runtime's sources, or `TaskWaiter.park`. A task that answers pending without
parking would never be polled again, so the runtime ends the program (status
101) rather than spin.

```ritz
struct Gate
    open: bool
    waiter: TaskWaiter

impl Gate
    # A poll source: Pending until `release`.
    fn passed(self: @&Gate) -> Option<()>
        if self.open
            return Some(())
        self.waiter.park()
        None

    fn release(self: @&Gate)
        self.open = true
        self.waiter.wake()
```

## Pattern 8: Waiting in an Ordinary Function

An `await` outside an `async fn` drives its future where it stands. With no
runtime running, a wait it reaches blocks in poll(2): a test or a
command-line tool needs no runtime. Under a task, the runtime runs the other
tasks until that wait is over, so the program stays live.

Use it where a future cannot pass through:

- a `Drop` that must wait (close a connection politely);
- a function reached through a `fn` pointer, which cannot be async;
- a cycle of async fns that may block the tasks above it. An async fn cannot
  await itself, so one fn of the cycle is an ordinary fn that awaits the next
  in place. To suspend instead, keep every fn async and await the nested call
  through a box, `await box_future(run_turn(@&child)).finish()`
  (LANGUAGE_SPEC §16.6):

```ritz
async fn run_turn(session: @&Session) -> Outcome
    ...
    let result: ToolResult = run_tool(session, call)   # an ordinary call
    ...

# Ordinary, to break the cycle run_turn -> run_tool -> run_turn: a tool that
# starts a nested turn awaits it here.
fn run_tool(session: @&Session, call: @ToolCall) -> ToolResult
    ...
    let nested: Outcome = await run_turn(@&child)
    ...
```

Everywhere else, a function that waits is an `async fn`: the in-place wait
keeps its caller's poll on the stack for as long as it lasts.

## Async Methods and Async Trait Methods

An `async fn` in an impl is an async fn whose first parameter is its receiver
(LANGUAGE_SPEC §16.4): `await conn.read(buf)` suspends in an async fn and
drives the method's future in place outside one, and `var p = conn.read(buf)`
keeps the future for an executor. A trait may declare `async fn`, and then
every impl's method is async too; a generic `async fn serve<C: Conn>(c: @&C)`
awaits `c.read(..)` with static dispatch, one future per `C`. The generated
names are the same two suffixes on the method's flattened fn name.

Three rules to design around:

- The receiver of an awaited method must have a type the compiler can read
  where it stands: a local, a parameter, `self`, or a field path
  (`self.conn.read(..)`). Bind a call's result to a typed local first.
- An async fn cannot await itself, directly or through other async fns: its
  future would contain itself. Write the recursion as a loop, await the inner
  call through a box (§16.6), or break the cycle as Pattern 8 does.
- A local the future holds is dropped where its block is left, as in any fn
  (§16.5), and a future dropped before it finishes drops what it holds.
- Ownership goes through an `await` as through a call: a by-value argument of
  an awaited call is the callee's, and the value the `await` gives is owned
  by whatever takes it, once.

## Key Differences from Rust

1. **No Future trait** - Ritz uses generated `NAME$Future` structs and `NAME$poll` functions, which no source can name (AGAST #3606)
2. **No Pin** - Futures are regular stack values, kept in a local by whoever drives them
3. **One runtime, in the library** - `ritzlib.async.runtime` runs tasks on one
   thread over poll(2); there is no executor trait to implement
4. **Poll encoding** - A generated future's poll returns `bool`; a hand-written
   poll source returns `Option<T>`, `None` while waiting and `Some(v)` with
   its result, any T (AGAST #4558, #4604)
5. **`await` outside an async fn** - it drives the future in place (Pattern 8)
6. **No cancellation, no `select!`, no `join!`** - see Pattern 6

## Testing

A `[[test]] fn` is an ordinary fn, so it awaits in place and needs no
runtime for a single future. A test of tasks makes a `Runtime`, spawns them
and reads their results with `await` after `run_spawned`:
`ritzlib/tests/test_async_runtime.ritz` has the shapes (a task that parks
while another runs, a deadline, a queue between two tasks).

The reference example is `examples/tier5_async/75_async_reference`.

## Current Limitations

1. **No manual wrappers** - a hand-written future cannot be passed as
   `@&Future` (LARB R79, AGAST #4009); write a poll source and an `async fn`
   that awaits it.
2. **No async fn pointers and no dynamic dispatch** - a seam that must be
   swapped at run time is a trait with a type parameter, or an ordinary fn
   behind the pointer that awaits in place (Pattern 8).
3. **No async closures** - captured state goes in a struct the task borrows.
4. **A fixed task table** - a `Runtime` holds 64 tasks and allocates nothing.
