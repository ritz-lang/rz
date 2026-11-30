# Failure and absence

Rules: STANDARD.md S-RESULT-1..3, S-OPTION-1, S-ERR-1..4, S-BOOL-2. Review
items A5-A8, C5-C7. Spec §14.

## Pick the return type from what can happen

| The function | Returns |
|---|---|
| always has an answer | `T` |
| answers yes or no | `bool` |
| may have nothing to give (a lookup, a search, the next item) | `Option<T>` |
| can fail in a way the caller acts on | `Result<T, E>` |
| can fail and has nothing to give on success | `Result<(), E>` |

Never: an `i32` or `i64` status, `-1` or `0` or `null` standing for "failed" in
the success type, a `bool` that means "it worked" when there is more than one
way not to, or a result written through a parameter beside a status. The one
sentinel in ritzlib is "the index, or the length when there is none"
(`s.find`), which is a position and not an error; new code returns `Option`.

## Design the error type

`E` is an `enum` with one variant per failure the caller might treat
differently. A variant carries what a message needs: the offending text, the
inner error, the step. Give the type a method that renders it, so every caller
prints the same words.

```ritz
import ritzlib.errno { Errno }
import ritzlib.fs { read_file }
import ritzlib.result { Result }
import ritzlib.span { Span }
import ritzlib.string { String, string_new }
import ritzlib.strview { StrView }

const EXIT_FAILED: i32 = 1

# Why a config did not give a port.
pub enum ConfigError
    Unreadable(Errno)           # the file could not be read
    MissingKey(StrView)         # the key that must be there
    BadPort(StrView)            # the text that is not a port

impl ConfigError
    pub fn describe(self: ConfigError) -> String
        var out: String = string_new()
        match self
            Unreadable(e) => format_into(@&out, "cannot read it: {e.message()}")
            MissingKey(key) => format_into(@&out, "no `{key}` line")
            BadPort(text) => format_into(@&out, "`{text}` is not a port")
        out

fn port_of(text: StrView) -> Result<i64, ConfigError>
    match text.parse_i64()
        Some(n) => if n >= 1 and n <= 65535 then Ok(n) else Err(ConfigError.BadPort(text))
        None => Err(ConfigError.BadPort(text))

# The config file's text. The Errno is wrapped, so the caller sees one error type.
pub fn read_config(path: StrView) -> Result<String, ConfigError>
    match read_file(path)
        Ok(text) => Ok(text)
        Err(e) => Err(ConfigError.Unreadable(e))

# The port in a `port = N` config. Errors view `config`, which the caller owns.
pub fn port_from(config: StrView) -> Result<i64, ConfigError>
    let pair = match config.trim().split_once('=')
        Some(p) => p
        None => return Err(ConfigError.MissingKey("port"))
    if not pair.before.trim().eq("port")
        return Err(ConfigError.MissingKey("port"))
    let port: i64 = port_of(pair.after.trim())?       # same E: `?` passes it on
    Ok(port)

pub fn main(args: Span<StrView>) -> i32
    if args.len < 2
        eprint("usage: portof FILE\n")
        return EXIT_FAILED
    let text: String = match read_config(args[1])
        Ok(t) => t
        Err(e) =>
            eprint("portof: {args[1]}: {e.describe().as_view()}\n")
            return EXIT_FAILED
    match port_from(text.as_view())
        Ok(port) =>
            print("{port}\n")
            0
        Err(e) =>
            eprint("portof: {e.describe().as_view()}\n")
            EXIT_FAILED
```

What to copy from it:

- **`?` when the error only passes through** and the enclosing function
  returns the same `E`. It works on `Option` in a function returning `Option`.
- **`match` to convert**, wrapping the inner error in a variant of the outer
  one (`Err(e) => Err(ConfigError.Unreadable(e))`). `?` does not convert, and
  there is no `map_err`. Throwing the inner error away (`Err(_) =>
  Err(ConfigError.Failed)`) is a finding: the caller can no longer say why.
- **`let x = match r` with `return` in the `Err` arm** to keep the happy path
  unindented.
- **Only `main` decides to exit**, and it prints to stderr and returns a named
  status. A library returns its failure; it never calls `sys_exit`, never
  prints the error itself, and never `assert`s (that is for tests, and the
  compiler refuses it elsewhere).
- **An error that views text must not outlive that text.** `port_from`'s
  errors view `config`, so `main` keeps `text` alive while it reports them. If
  the text is a local of the function that fails, the error carries a `String`,
  a number or nothing.

When every failure shares the same context, use a struct with a `kind` enum
inside, as `projects/razm/src/expr.ritz` does (`ExprError { kind, sym, op }`)
and as its parser does (`ParseError { line, what }`). Syscall wrappers in
ritzlib already return `Result<T, Errno>`; an `Errno` has `.message()`,
`.name()` and `.code()`. Above ritzlib, nothing sees a raw `-errno`.

## Reading an `Option` or a `Result`

| Instead of | Write |
|---|---|
| `Err(e) => return Err(e)` in a `match` whose `Ok` arm just yields the value | `let v = f()?` |
| `if r.is_err()` ... then `r.unwrap()` | `match r`, or `?` |
| `match o` with `Some(v) => v` and `None => 0` | `o.unwrap_or(0)` |
| `o.unwrap()` outside a test | `match`, `?` or `unwrap_or`. `unwrap` on `None`/`Err` kills the process with an illegal instruction and no message |
| `Err(_) => pass` | handle it, or propagate it. A swallowed error needs a comment saying why nothing can be done |
| `if o.is_some()` followed by a `match o` | the `match` alone |
| `Some(Ok(x)) =>`, `Err(ParseError.Empty) =>` | bind the payload, then `match` it in the arm: a payload pattern is a name or `_` |
| `fn find(..) -> *Node` returning `null` | `-> Option<@Node>` (or `Option<@&Node>` to change it) |
| `fn parse(s: StrView, out: @&i64) -> bool` | `-> Option<i64>` or `-> Result<i64, ParseError>` |
| `fn open(..) -> i32` returning `-errno` | `-> Result<Fd, Errno>`, converting at the wrapper that made the syscall |

`[[must_use]]` goes on a function whose result the caller has to look at when
it is not already a `Result` the caller will `match`: the compiler then
refuses a call that drops it. A discarded `Result` is not refused today, so
read the call sites you add.

## A lookup that lends

```ritz
import ritzlib.gvec { Vec, vec_new }
import ritzlib.option { Option }
import ritzlib.strview { StrView }

struct Entry
    name: StrView
    hits: i64

pub struct Table
    entries: Vec<Entry>

pub fn table_new() -> Table
    Table { entries: vec_new<Entry>() }

impl Table
    pub fn add(self: @&Table, name: StrView)
        self.entries.push(Entry { name: name, hits: 0 })

    # The entry named `name`, lent mutably, or None.
    pub fn find(self: @&Table, name: StrView) -> Option<@&Entry>
        for i in 0..self.entries.len
            if self.entries[i].name.eq(name)
                return Some(@&self.entries[i])
        None

fn main() -> i32
    var t = table_new()
    t.add("a")
    match t.find("a")
        Some(e) =>
            e.hits += 1
        None => pass
    match t.find("missing")
        Some(_) => 1
        None => 0
```

The caller must `match`, so "not found" can't be forgotten the way a null
check can, and there is no `(*p).field`.
