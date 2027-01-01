# `async` and `await`

Spec §16; `projects/ritz/docs/async_patterns.md`. The older
`ASYNC_DESIGN.md`, `ASYNC_TRUE_DESIGN.md` and `CONCURRENCY.md` describe a
`Future` trait and a `Poll<T>` that do not exist: don't write from them.

## The model in seven lines

- `async fn` lowers to a state machine, its **future**. Nothing runs until it
  is awaited or driven.
- **Calling an `async fn` needs `await`**, whatever its body does. A bare call
  as a statement is refused; `var p = f(x)` keeps the future.
- `await` works outside an `async fn` too: there it drives the future to
  completion in place.
- **A method can be async**: an `async fn` in an impl is an async fn whose
  first parameter is its receiver, called `await recv.m(x)`. A trait can
  declare one, and then every impl's is async too; dispatch stays static.
- A **poll source** is an ordinary function returning `Option<T>`: `None` is
  pending, `Some(v)` is ready. Only an `async fn` can await one.
- There is no `Future` trait, no `Poll<T>`, no `spawn`/`join`/`select`
  syntax. An executor takes `@&Future` (the built-in, by reference only) and
  drives it with `future_poll(f) -> bool`; the result is read with `await p`.
- ritzlib's runtime, `ritzlib.async.runtime`, runs futures as **tasks** on
  one thread (`rt.spawn(@&p)`, `rt.run_spawned()`, `rt.block_on(@&p)`,
  `spawn_task`). A task that must wait parks on a poll source of the runtime
  and the others run: `readable(@fd)`, `writable(@fd)`, `reached(deadline)`,
  `pause(d)`, `yielded()`, `task.finished()`, a `TaskQueue<T>`
  (`ritzlib.async.queue`). `read_when_ready(@fd, buf, deadline)` and
  `write_when_ready(@fd, data, deadline)` are the wait and the call in one.

```ritz
import ritzlib.errno { Errno }
import ritzlib.result { Result }

var g_polls: i32 = 0

# A poll source: pending twice, then ready.
fn tick() -> Option<i32>
    g_polls += 1
    if g_polls < 3
        return None
    Some(7)

# An async trait method: every impl's `read` is async too.
trait Reader
    async fn read(self: @&Self) -> Result<i32, Errno>

struct Fixed
    left: i32

impl Reader for Fixed
    async fn read(self: @&Fixed) -> Result<i32, Errno>
        if self.left == 0
            return Err(Errno.Inval)
        let t: i32 = await tick()           # suspends while tick() is None
        self.left -= 1
        Ok(t)

# Static dispatch: one future per `R` this is used with.
async fn read_two<R: Reader>(r: @&R) -> Result<i32, Errno>
    let a: i32 = (await r.read())?          # `?` on what the await gives
    let b: i32 = (await r.read())?
    Ok(a + b)

fn main() -> i32
    var f: Fixed = Fixed { left: 2 }
    match await read_two(@&f)               # outside an async fn: runs to completion
        Ok(v) => v - 14
        Err(_) => 1
```

## Tasks

```ritz
import ritzlib.async.runtime { Runtime, deadline_in, pause, reached }
import ritzlib.instant { Instant }
import ritzlib.time { duration_ms }

struct Count
    n: i32
    done: bool

# One task: tick until told to stop.
async fn tick(count: @&Count)
    while not count.done
        await pause(duration_ms(1))
        count.n += 1

# Another: wait for a deadline, then stop the first.
async fn stop_after(count: @&Count, ms: i64)
    let end: Instant = deadline_in(duration_ms(ms))     # bound once, before the await
    await reached(end)
    count.done = true

fn main() -> i32
    var count: Count = Count { n: 0, done: false }
    var rt: Runtime = Runtime.new()
    var ticking = tick(@&count)             # the caller keeps each future alive
    var stopping = stop_after(@&count, 20)
    rt.spawn(@&ticking)
    rt.spawn(@&stopping)
    match rt.run_spawned()                  # runs both to their ends
        Ok(_) => if count.n > 0 then 0 else 1
        Err(_) => 2
```

## Rules of thumb

- **Type the locals that live across an `await`.** They are stored in the
  future, so the compiler needs their type before it lowers the function. A
  literal, a parameter, a cast or a call's result is inferred; a struct field
  or a method call is not: write `let a: i32 = p.a`. `let _ = v` keeps
  nothing and needs no type.
- **Errors work as everywhere else**: an `async fn` returns `Result<T, E>`,
  and the caller writes `(await f())?`.
- **`defer` runs at every exit of its block**, awaits in between included. A
  deferred statement can't itself `await`.
- **A borrowed parameter stays borrowed** for as long as the future lives, so
  the caller's value must outlive it. A method's receiver is one.
- **Await a method on a receiver the compiler can type where it stands**: a
  local, a parameter, `self`, or a field path (`self.inner.next()`). Bind
  anything else to a typed local first. An arm's payload binding counts
  (`Plain(a) => await a.read(n)`), and a `match @&place` whose arms await
  wants its place typed the same way.
- **An `async fn` can't await itself**, directly or through others: its
  future would contain itself. Write the recursion as a loop, or await the
  inner call through a box: `await box_future(walk(child)).finish()`.
- **Drops run where the block is left**, as in any fn, awaits in between
  included. A future dropped before it finishes drops the locals it holds,
  then its by-value parameters (§16.5).
- **An awaited value moves like a call's**: `await send(buf)` takes `buf`,
  and what the `await` gives is its taker's, or a temporary dropped once.
- **Keep the future in a local, or box it.** A future has no nameable type.
  For a struct field, a `Vec` or a return value, `box_future(f(x))`
  (`ritzlib.async.boxed`, §16.6) builds it on the heap as a `BoxFuture<T>`:
  `await b.finish()` takes the box and gives the result, `rt.spawn(b.future())`
  runs it as a task. Box a large call made rarely, too: its caller's future
  then holds two pointers for it.
- **Never read a future's or the runtime's internals** (`__result`, `__state`,
  `waker_io_result`). `await p` is how a result is read.
- **Don't block in an `async fn`**: no blocking `read`, no `sleep`, no busy
  loop. Wait on a poll source of the runtime (`await readable(@fd)`), then
  make the call that can no longer block; for a read or a whole write of an
  fd, `await read_when_ready(..)` / `await write_when_ready(..)` do both.
- **A poll source's call is evaluated again at every poll**, arguments
  included. Compute a deadline into a `let` before the `await`:
  `await readable_by(@fd, deadline_in(d))` moves its deadline at every poll
  and never times out.
- **A poll source that answers `None` must have parked**: it calls one of the
  runtime's sources or `TaskWaiter.park` on that path. A task that answers
  pending without parking ends the program (status 101) rather than spin.
- **An `await` in an ordinary fn under a task does not stop the others**: the
  runtime runs them until that wait is over. It is how a `Drop`, a fn behind a
  `fn` pointer and the ordinary fn that breaks a cycle wait. With no runtime
  running it blocks in poll(2).

`projects/ritz/ritzlib/async/queue.ritz`,
`projects/ritz/ritzlib/tests/test_async_runtime.ritz` and
`projects/ritz/examples/tier5_async/` are the code to read.
