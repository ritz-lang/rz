"""Reading ritz0's LLVM IR from tests.

Separate compilation (`--no-runtime`) keeps a private fn's external linkage but
gives its symbol its defining file's hash, `helper__1a2b3c4d` (AGAST #1858):
two files' private `be16`s are two symbols, not one defined twice.  A
`pub` fn's symbol is its name, as before.

Tests name a fn by its Ritz name.  These helpers match either form, so a test
does not depend on a private fn's symbol.  `__[0-9a-f]{8}` is the suffix; a
private fn in a single-file compile keeps its plain name on ritz0, while
ritz1 mangles every private free fn (AGAST #4356).

A method's symbol carries its type declaration's key instead,
`Writer_write__<16 hex>`, so two same-named types in different modules keep
two sets of methods.  The helpers match that suffix too.
"""

import re

SUFFIX = r'(?:__[0-9a-f]{8}(?:[0-9a-f]{8})?)?'


def symbol(name: str) -> str:
    """Regex source for the IR symbol of `name`: quoted or bare, with or
    without the `__<8 hex>` file hash or the `__<16 hex>` type key."""
    return r'@"?' + re.escape(name) + SUFFIX + r'"?'


def define(name: str) -> str:
    """Regex source for the `define ... @"name"(...)` line.  Not anchored, so
    it works with `re.search` and with `re.match`."""
    return r'define\b[^\n]*' + symbol(name) + r'\('


def strip(name: str) -> str:
    """The Ritz name of a captured IR symbol: its hash suffix off."""
    return re.sub(r'__[0-9a-f]{8}(?:[0-9a-f]{8})?$', '', name)


_INSTANCE_SYMBOL = re.compile(
    r'(@"?(?:[\w.]*\$[\w.$]*?|\w+__from))__[0-9a-f]{16}\b')


def plain_instances(ir: str) -> str:
    """`ir` with each generic instance, and each generated `E__from`, under its
    written name.  ritz1's symbol for one ends in 16 hex digits of a digest of
    its code (`Vec$u8_push__<16 hex>`), which a test of the name reads past."""
    return _INSTANCE_SYMBOL.sub(r"\1", ir)


def define_text(ir: str, name: str) -> str:
    """`name`'s whole `define ... { ... }` in `ir`, closing `}` included."""
    m = re.search(r'^define\b[^\n]*' + symbol(name) + r'\(.*?^\}',
                  ir, re.M | re.S)
    assert m, f"no definition of {name} in IR:\n{ir[:3000]}"
    return m.group(0)


_DEBUG_SUFFIX = re.compile(r" ?,? !dbg !\d+")
_DEBUG_BLOCK = re.compile(r"\n+!llvm\.[^\n]*.*\Z", re.S)


def without_debug(ir: str) -> str:
    """`ir` without the debug metadata: each instruction's `, !dbg !N` (and
    the `!dbg !N` on a `define` header) and the `!llvm.*` block at the module
    tail.  A test of the instruction shape reads through this; the metadata
    itself is test_debug_info.py's."""
    return _DEBUG_BLOCK.sub("\n", _DEBUG_SUFFIX.sub("", ir))


def define_rest(ir: str, name: str) -> str:
    """What the old `ir.split(f" @{name}(")[1].split("\\n}")[0]` gave: the
    rest of `name`'s `define` header, then its body, ending before the
    closing `}` line."""
    m = re.search(r'^define\b[^\n]*?' + symbol(name) + r'\(', ir, re.M)
    assert m, f"no definition of {name} in IR:\n{ir[:3000]}"
    return ir[m.end():].split("\n}", 1)[0]
