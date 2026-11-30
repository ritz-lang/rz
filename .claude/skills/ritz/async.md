# `async` and `await`

Spec §16; `projects/ritz/docs/async_patterns.md`. The older
`ASYNC_DESIGN.md`, `ASYNC_TRUE_DESIGN.md` and `CONCURRENCY.md` describe a
`Future` trait and a `Poll<T>` that do not exist: don't write from them.

## The model in six lines

- `async fn` lowers to a state machine, its **future**. Nothing runs until it
  is awaited or driven.
- **Calling an `async fn` needs `await`**, whatever its body does. A bare call
  as a statement is refused; `var p = f(x)` keeps the future.
- `await` works outside an `async fn` too: there it drives the future to
  completion in place.
- A **poll source** is an ordinary function returning `Option<T>`: `None` is
  pending, `Some(v)` is ready. Only an `async fn` can await one.
- There is no `Future` trait, no `Poll<T>`, no `spawn`/`join`/`select`
  syntax. An executor takes `@&Future` (the built-in, by reference only) and
  drives it with `future_poll(f) -> bool`; the result is read with `await p`.
- ritzlib's runtime is single-threaded over io_uring:
  `ritzlib.async.runtime` (`Runtime.new()`, `rt.block_on(@&p)`, `rt.spawn`,
  `rt.run_spawned()`) and `ritzlib.async.tasks`.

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

async fn twice(x: i32) -> i32
    x * 2

async fn checked(x: i32) -> Result<i32, Errno>
    if x < 0
        return Err(Errno.Inval)
    Ok(x)

async fn work(n: i32) -> Result<i32, Errno>
    let t: i32 = await tick()           # suspends while tick() is None
    let d: i32 = await twice(n)
    let c: i32 = (await checked(d))?    # `?` on what the await gives
    Ok(t + c)

fn main() -> i32
    match await work(4)                 # outside an async fn: runs to completion
        Ok(v) => v - 15
        Err(_) => 1
```

## Rules of thumb

- **Type the locals that live across an `await`.** They are stored in the
  future, so the compiler needs their type before it lowers the function. A
  literal, a parameter, a cast or a call's result is inferred; a struct field
  or a method call is not: write `let a: i32 = p.a`.
- **Errors work as everywhere else**: an `async fn` returns `Result<T, E>`,
  and the caller writes `(await f())?`.
- **`defer` runs at every exit of its block**, awaits in between included. A
  deferred statement can't itself `await`.
- **A borrowed parameter stays borrowed** for as long as the future lives, so
  the caller's value must outlive it.
- **Keep the future in a local.** A future has no nameable type, so it can't
  be a struct field or an array element by value; store an `@&Future` to it.
- **Never read a future's or the runtime's internals** (`__result`, `__state`,
  `waker_io_result`). `await p` is how a result is read.
- **Don't block in an `async fn`**: no blocking `read`, no `sleep`, no busy
  loop. Wait through the runtime's operations.
- A poll that answers pending must have arranged to be woken. Otherwise the
  future never finishes, and `block_on` fails loudly rather than spin.

`projects/ritz/ritzlib/async/blocking_fs.ritz` and
`projects/ritz/examples/tier5_async/` are the code to read.
