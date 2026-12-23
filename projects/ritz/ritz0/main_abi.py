"""The program entry ABI (docs/V1_ABI_CLEANUP.md, AGAST #200, #204).

There is one entry path. The runtime's only `_start`
(`runtime/ritz_start*.ll`, or the one ritz0 embeds) calls the C symbol
`main(argc, argv, envp)`. A user's `main` takes one of

    pub fn main()
    pub fn main(args: Span<StrView>)
    pub fn main(args: Span<StrView>, env: Span<StrView>)

each with or without `-> i32`. Where `-> i32` is left off, main returns 0.
`fn main() -> i32` *is* the C symbol: `_start`'s registers are simply
unused. Every other shape becomes `__ritz_main`, and this pass adds an
adapter `main(argc, argv, envp) -> i32`, written in Ritz
(`adapter_source`), that builds the spans and calls it. A `main` with no
return type takes the adapter even with no params, so it returns 0 under
both compilers (ritz1 used to emit `void @main` and exit with whatever was
in rax).

ritz1 does the same in ritz1/src/main_abi.ritz. Messages and the adapter
text are identical in both; test_main_abi.py holds them to that.

`main` must not be generic, `extern` or a declaration. Any other parameter
list or return type is refused (`check_main`). A `Span<StrView>` main must be
`pub`; `()` may leave `pub` off. C's `(argc: i32, argv: **u8)` and
`(argc, argv, envp)` were accepted until the workspace migrated (#203); #204
refuses them with MSG_C, which names the replacement. The adapter is the
only `main` with that signature, and it is generated after this check.
"""
from typing import List, Optional

import ritz_ast as rast

ADAPTED_NAME = "__ritz_main"


def display_name(name: str) -> str:
    """The name a diagnostic shows for fn `name`: the user wrote `main`, so an
    adapted main is `main`, not `__ritz_main` (AGAST #4018). ritz1's twin is
    diag.ritz's fn_display_name."""
    return "main" if name == ADAPTED_NAME else name


def fn_source_name(fn_def: rast.FnDef) -> str:
    """The name `fn_def`'s source gives it: a method's own (`m`, not its
    symbol `Box$i32_m`), a generic instance's without its type arguments, and
    `main` for an adapted main."""
    method = getattr(fn_def, 'declared_method', None)
    if method is not None:
        return method.name
    return display_name(fn_def.name.split("$", 1)[0])

MSG_SHAPE = ("`main` must take `()`, `(args: Span<StrView>)` or "
             "`(args: Span<StrView>, env: Span<StrView>)`")
MSG_C = ("`main` takes `Span<StrView>`, not C's `argc`/`argv`: "
         "write `pub fn main(args: Span<StrView>)`")
MSG_RET = "`main` must return `i32` or nothing"
MSG_PUB = "`main` taking `Span<StrView>` must be `pub`: write `pub fn main(...)`"
# A call to `main` in a program whose main took the adapter would bind to
# the adapter's `(argc, argv, envp)`, so it is refused at the call.
# ritz1's twin is call_check.ritz's cc_adapted_main.
MSG_CALL = "`main` is the program's entry point and cannot be called"

# The runtime half of the entry path, in Ritz: one `mmap` for the views,
# then a `strlen` per string. Added only for a main with params, so
# `main()` pays nothing. PROT_READ|PROT_WRITE is 3,
# MAP_PRIVATE|MAP_ANONYMOUS is 0x22. Linux x86_64's mmap is 9. Harland's
# Mmap is 0xB01. Both take these six arguments; Harland reads the first
# four (indium's span_args boots it in init's Tier-1 suite).
# RUNTIME_SOURCE is the Linux text. runtime_source() is what a compile emits.
RUNTIME_SOURCE = """\
fn __ritz_views(n: i64, p: **u8) -> Span<StrView>
    var r: i64 = 9
    var addr: i64 = 0
    var size: i64 = n * 16 + 16
    var prot: i64 = 3
    var flags: i64 = 34
    var fd: i64 = -1
    var off: i64 = 0
    asm x86_64 (inout r: rax, in addr: rdi, in size: rsi, in prot: rdx, in flags: r10, in fd: r8, in off: r9, clobber rcx, clobber r11):
        syscall
    var out: Span<StrView>
    out.ptr = null
    out.len = 0
    if r < 0
        return out
    let views: *StrView = r as *StrView
    var i: i64 = 0
    while i < n
        let s: *u8 = p[i]
        var k: i64 = 0
        while s[k] != 0
            k = k + 1
        views[i].ptr = s
        views[i].len = k
        i = i + 1
    out.ptr = views
    out.len = n
    out

fn __ritz_args(argc: i32, argv: **u8) -> Span<StrView>
    __ritz_views(argc as i64, argv)

fn __ritz_env(envp: **u8) -> Span<StrView>
    var n: i64 = 0
    if envp != null
        while envp[n] != null
            n = n + 1
    __ritz_views(n, envp)
"""

_MMAP_LINUX = "    var r: i64 = 9\n"
_MMAP_HARLAND = "    var r: i64 = 0xB01\n"


def runtime_source(target_os: str) -> str:
    """The span runtime for `target_os`. Linux keeps mmap 9. Harland uses
    Mmap, 0xB01. Every other line is RUNTIME_SOURCE."""
    if target_os == "harland":
        return RUNTIME_SOURCE.replace(_MMAP_LINUX, _MMAP_HARLAND, 1)
    return RUNTIME_SOURCE


def _is_named(ty: rast.Type, name: str) -> bool:
    return isinstance(ty, rast.NamedType) and ty.name == name and not ty.args


def _is_span_strview(ty: rast.Type) -> bool:
    return (isinstance(ty, rast.NamedType) and ty.name == "Span"
            and len(ty.args) == 1 and _is_named(ty.args[0], "StrView"))


def _is_ptr_ptr_u8(ty: rast.Type) -> bool:
    return (isinstance(ty, rast.PtrType) and isinstance(ty.inner, rast.PtrType)
            and _is_named(ty.inner.inner, "u8"))


def returns_value(fn: rast.FnDef) -> bool:
    """`-> void` is no return type, as ritz1 parses it and as the emitter's
    `_is_procedure` already reads it."""
    return fn.ret_type is not None and not _is_named(fn.ret_type, "void")


def shape(fn: rast.FnDef) -> Optional[str]:
    """'unit' for `()`, 'span' for a Ritz-native param list, 'c' for C's
    refused `(argc: i32, argv: **u8[, envp: **u8])`, None for anything
    else."""
    types = [p.type for p in fn.params]
    if not types:
        return "unit"
    if all(_is_span_strview(t) for t in types) and len(types) <= 2:
        return "span"
    if (len(types) in (2, 3) and _is_named(types[0], "i32")
            and all(_is_ptr_ptr_u8(t) for t in types[1:])):
        return "c"
    return None


def find_main(module: rast.Module) -> Optional[rast.FnDef]:
    for item in module.items:
        if isinstance(item, rast.FnDef) and item.name == "main":
            return item
    return None


def check_main(fn: rast.FnDef) -> List[str]:
    """The entry-ABI errors for this `main`, `file:line:col: error: ...`."""
    sp = fn.span
    where = f"{sp.file}:{sp.line}:{sp.column}: error: "
    kind = shape(fn)
    if kind is None or fn.type_params or fn.is_extern or fn.is_decl:
        return [where + MSG_SHAPE]
    if kind == "c":
        return [where + MSG_C]
    if returns_value(fn) and not _is_named(fn.ret_type, "i32"):
        return [where + MSG_RET]
    if kind == "span" and not fn.is_pub:
        return [where + MSG_PUB]
    return []


def needs_adapter(fn: rast.FnDef) -> bool:
    return shape(fn) == "span" or not returns_value(fn)


SPAN_ARGS = ("__ritz_args(argc, argv)", "__ritz_env(envp)")


def adapter_source(fn: rast.FnDef) -> str:
    """The `main` the C entry calls: it calls `__ritz_main` (the user's
    main) with the spans it takes, and returns its i32, or 0 if it returns
    nothing."""
    args = SPAN_ARGS[:len(fn.params)]
    returns = returns_value(fn)
    call = f"{ADAPTED_NAME}({', '.join(args)})"
    body = f"    return {call}\n" if returns else f"    {call}\n    0\n"
    return "pub fn main(argc: i32, argv: **u8, envp: **u8) -> i32\n" + body


def lower_main(module: rast.Module, source_path: str,
               target_os: str = "linux") -> List[str]:
    """Check this file's `main`. If it needs the adapter, rename it and add
    the adapter (plus the span runtime for a Span main) to `module`. Returns
    the errors; the module is unchanged when there are any.

    An `async fn main` is left alone: the emitter gives it its own
    synchronous wrapper."""
    fn = find_main(module)
    if fn is None or fn.is_async:
        return []
    errors = check_main(fn)
    if errors or not needs_adapter(fn):
        return errors
    from module_interface import parse_source_tokens
    text = adapter_source(fn)
    if fn.params:
        text += "\n" + runtime_source(target_os)
    _, generated = parse_source_tokens(text, source_path)
    fn.name = ADAPTED_NAME
    module.items.extend(generated.items)
    return []
