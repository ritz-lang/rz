# Idiomatic Async Patterns in Ritz

This document describes the idiomatic patterns for async/await in Ritz. These patterns should be used in Valet and other async applications.

## Reference Example

See `examples/75_async_reference/src/main.ritz` for the gold standard implementation with 7 passing tests.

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

## Pattern 4: Async I/O with io_uring (CRITICAL FOR VALET)

This is the pattern Valet should use for socket operations:

### Step 1: State Struct
```ritz
struct IoReadState
    rt: *Runtime
    fd: Fd          # borrowed: its owner closes it
    buf: Span<u8>
```

### Step 2: Poll Function
`rt.poll_read` submits the read and returns `None` (Pending); once `block_on`
has seen the completion, the next call returns `Some(result)`, whatever the
value (0 at EOF, -1 for -EPERM). Do not read `rt.waker_io_result` yourself:
before AGAST #2328 the examples did, and a result of 0 looked like "none yet".

```ritz
fn io_read_source(state: *IoReadState) -> Option<i32>
    return state.rt.poll_read(@state.fd, state.buf, 0)
```

### Step 3: Async Wrapper
```ritz
async fn do_async_read(state: *IoReadState) -> i32
    let result: i32 = await io_read_source(state)
    result
```

### Step 4: Usage with Runtime (LARB R79)

The future is compiler-generated, so it is passed to `block_on` through the
nominal `@&Future`; no hand-written poll wrapper can be substituted. Read the
result with `await p`.

```ritz
fn main() -> i32
    var rt: Runtime = match Runtime.new()
        Ok(r) => r
        Err(_) => return 1
    var ends: Pipe = match pipe()
        Ok(p) => p
        Err(_) => return 1
    ends.write.write_str("hi")

    var buffer: [64]u8
    var state: IoReadState
    state.rt = @rt
    state.fd = ends.read
    state.buf = Span<u8> { ptr: @buffer[0], len: 64 }

    var p = do_async_read(@state)
    rt.block_on(@&p)
    let result: i32 = await p

    ends.close()
    rt.destroy()
    result
```

## Available Async I/O Primitives

From `ritzlib/async/runtime.ritz`:

| Function | Purpose |
|----------|---------|
| `rt.poll_read(@fd, buf, offset) -> Option<i32>` | Async file/pipe read (poll source) |
| `rt.poll_write(@fd, buf, offset) -> Option<i32>` | Async file/pipe write (poll source) |
| `rt.read(@fd, buf, offset) -> Result<i64, Errno>` | Submit a read and wait |
| `rt.write(@fd, buf, offset) -> Result<i64, Errno>` | Submit a write and wait |
| `rt.close(fd) -> Result<(), Errno>` | Close on the ring; takes the `Fd` |

`fd` is a `ritzlib.fd` `Fd`, never a raw descriptor number (AGAST #5016).

For sockets, use the `task_*` operations in `ritzlib/async/tasks.ritz`.

## Valet Refactoring Guide

### Current (Manual State Machine - BAD)
```ritz
fn connection_handler(task: *Task) -> i32
    match task.handler_state
        0 =>
            task_recv(task)
            task.handler_state = 1
            return -1
        1 =>
            # Process and send
            task_send(task, response)
            task.handler_state = 2
            return -1
        2 =>
            return 0
    return 0
```

### Target (Idiomatic Async - GOOD)
```ritz
async fn connection_handler(state: *ConnectionState) -> i32
    let bytes_read: i32 = await do_async_recv(state)
    if bytes_read <= 0
        return bytes_read

    process_request(state)

    let bytes_sent: i32 = await do_async_send(state)
    bytes_sent
```

## Key Differences from Rust

1. **No Future trait** - Ritz uses generated `NAME$Future` structs and `NAME$poll` functions, which no source can name (AGAST #3606)
2. **No Pin** - Futures are regular stack values
3. **No async runtime** - Use `block_on` with `Runtime` directly
4. **Poll encoding** - A generated future's poll returns `bool`; a hand-written
   poll source returns `Option<T>`, `None` while waiting and `Some(v)` with
   its result, any T (AGAST #4558, #4604)

## Testing

Run the reference example:
```bash
cd examples/75_async_reference
../../ritz build
./async_reference
```

Expected output:
```
=== Async Reference Tests ===
Demonstrating idiomatic async Ritz patterns

test_simple_async... OK
test_async_with_await... OK
test_async_chain... OK
test_sequential_awaits... OK
test_await_in_sync... OK
test_block_on... OK
test_async_io... OK

All async reference tests PASSED!

This is the GOLD STANDARD for async Ritz code.
Valet and other async apps should follow these patterns.
```

## Roadmap: spawn / join / select

These primitives are planned to complete the async story:

### `spawn()` - Planned (Priority 1)

Fire-and-forget concurrent task creation:

```ritz
# Target API:
fn spawn(pool: *TaskPool, future_ptr: *u8, poll_fn: fn(*u8) -> i32)

# Usage:
spawn(&pool, &my_future as *u8, my_poll_fn)
```

**Implementation**: Wire `async fn` futures to existing `TaskPool.spawn_task()`.
Infrastructure exists in `async/tasks.ritz`, needs adapter layer.

**Effort**: 1-2 days

### `join()` - Planned (Priority 2)

Wait for multiple futures, return when ALL complete:

```ritz
# Target API:
async fn join2(a: *Future, b: *Future) -> (i32, i32)

# Usage:
let (res_a, res_b) = await join2(&future_a, &future_b)
```

**Implementation**: Pure library code. `JoinFuture` struct polls all children,
returns Ready only when all children are Ready.

**Effort**: 1 day

### `select()` - Planned (Priority 3)

Wait for multiple futures, return when ANY completes:

```ritz
# Target API:
async fn select2(a: *Future, b: *Future) -> SelectResult

# Usage - timeout pattern:
match await select2(&recv_future, &timeout_future)
    0 => # recv completed first
    1 => # timeout fired

# Usage - graceful shutdown:
match await select2(&work_future, &shutdown_signal)
    0 => # work done
    1 => # shutdown requested
```

**Implementation**: More complex due to cancellation semantics.
When one future wins, others must be cancelled. io_uring has `IORING_OP_CANCEL`
for in-flight I/O operations.

**Effort**: 3-5 days

### Target: Idiomatic Valet

With these primitives, Valet's connection handler becomes:

```ritz
async fn handle_connection(ctx: &mut ConnContext) -> i32
    loop
        # select: either recv data OR timeout after 30s
        match await select(do_recv(ctx), timeout(30))
            0 =>
                let req = parse_request(ctx)
                let resp = process(req)
                await do_send(ctx, resp)
            1 =>
                return 0  # Idle timeout

fn main() -> i32
    let server = listen(8080)
    loop
        let client_fd = await async_accept(server)
        var ctx = new_context(client_fd)
        spawn handle_connection(&mut ctx)
```

**Note**: Using `&mut ConnContext` instead of `*ConnContext` because:
- Borrow checker ensures no aliasing or use-after-free
- References are always valid (no null checks)
- Clear intent that the function mutates the context
- More idiomatic Ritz

Compare to the current 100+ line manual state machine. This is the goal.

## Current Limitations

1. **No manual wrappers** - `block_on(@rt, @&p)` drives a compiler-generated
   future and `await p` reads its result; a hand-written future cannot be
   passed as `@&Future` (LARB R79, AGAST #4009). See
   `examples/tier5_async/64_async_io`.
2. **No tuple returns** - `join()` will need struct returns until tuples are implemented
3. **No async closures** - Must use explicit state structs for now
