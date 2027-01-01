#!/usr/bin/env python3
"""Random valid programs, compiled by every compiler and compared.

    program_fuzz.py run --seed S --count N [--jobs J] [--seconds T] [--out DIR]
    program_fuzz.py show SEED              print the program of one seed
    program_fuzz.py check FILE.ritz        what each compiler makes of a file
    program_fuzz.py reduce FILE.ritz       the smallest program that differs alike

A seed names one program.  It is well typed by construction: integers of every
width, floats, nested arrays, structs, generic structs, enums, tuples,
references, methods, traits, slices and `match`, in a few functions that print
what they compute.  ritz0, ritz1_bootstrap and ritz1 must agree on it: the
same stdout and exit status, or a refusal from all three.  A difference is
saved in DIR as `<seed>.ritz` with its verdicts, reduced beside it as
`<seed>.min.ritz`.

A program imports nothing, so a compile is one file and a difference is the
compiler's.  A checked operator may stop a program (exit 1): that is a result
like any other, and the text before it is compared.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

RITZ = Path(__file__).resolve().parent.parent
COMPILERS = {
    "ritz0": [sys.executable, str(RITZ / "ritz0" / "ritz0.py")],
    "ritz1_bootstrap": [str(RITZ / "ritz1" / "build" / "ritz1_bootstrap")],
    "ritz1": [str(RITZ / "ritz1" / "build" / "ritz1")],
}
START = RITZ / "runtime" / "ritz_start.x86_64.o"
COMPILE_SECONDS = 60
RUN_SECONDS = 10

# Prints a u64 and a newline with no import.
PRELUDE = """\
fn put(data: *u8, n: i64)
    let fd: i64 = 1
    var ret: i64 = 1
    asm x86_64 (inout ret: rax, in fd: rdi, in data: rsi, in n: rdx, clobber rcx, clobber r11):
        syscall

fn out(x: u64)
    var digits: [24]u8 = [0; 24]
    var at: i64 = 23
    digits[23] = 10
    var rest: u64 = x
    loop
        at -= 1
        digits[at] = (rest % 10) as u8 + 48
        rest = rest / 10
        if rest == 0
            break
    put(@digits[at], 24 - at)

"""

# What a seed may leave out of its program, so one difference that a feature
# always meets doesn't hide the others.
FEATURES = ["nested", "generic", "generic-array", "tuple", "enum", "float", "const",
            "negative-const", "trait", "method", "slice", "generic-fn", "array-ref",
            "inline-if", "match"]

INTS = ["i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64"]
FLOATS = ["f32", "f64"]


def bits(t: str) -> int:
    return int(t[1:])


def signed(t: str) -> bool:
    return t[0] == "i"


# --- Types ------------------------------------------------------------------
# A type is its spelling for a scalar, or one of these.

@dataclass(frozen=True)
class Array:
    n: int
    of: object

    def __str__(self):
        return f"[{self.n}]{self.of}"


@dataclass(frozen=True)
class Struct:
    name: str
    fields: tuple           # (name, type) pairs, substituted at an instance

    def __str__(self):
        return self.name


@dataclass(frozen=True)
class Enum:
    name: str
    variants: tuple         # (name, payload types) pairs

    def __str__(self):
        return self.name


@dataclass(frozen=True)
class Tuple:
    of: tuple

    def __str__(self):
        return "(" + ", ".join(map(str, self.of)) + ")"


def is_int(t) -> bool:
    return isinstance(t, str) and t in INTS


@dataclass
class Var:
    name: str
    type: object
    mutable: bool
    ref: str = ""           # "", "@" or "@&": how the name reaches its value


@dataclass
class Fn:
    name: str
    params: list            # (ref, type) pairs
    ret: object


@dataclass
class Program:
    rng: random.Random
    lines: list = field(default_factory=list)
    structs: list = field(default_factory=list)
    generics: list = field(default_factory=list)
    enums: list = field(default_factory=list)
    fns: list = field(default_factory=list)
    methods: list = field(default_factory=list)   # (type, name, ref, param type, ret)
    traits: dict = field(default_factory=dict)    # trait method -> the types with an impl
    consts: list = field(default_factory=list)
    next: int = 0
    has: set = field(default_factory=lambda: set(FEATURES))

    def name(self, prefix: str) -> str:
        self.next += 1
        return f"{prefix}{self.next}"


class Gen:
    """The body of one function: what is in scope, and the lines so far."""

    def __init__(self, p: Program, ret=None):
        self.p, self.rng, self.ret = p, p.rng, ret
        self.vars: list = []
        self.lines: list = []
        self.depth = 1
        self.loops = 0

    def emit(self, text: str):
        self.lines.append("    " * self.depth + text)

    def pick(self, xs):
        return self.rng.choice(xs)

    def chance(self, p: float) -> bool:
        return self.rng.random() < p

    # --- places and values ---

    def places(self, v: Var):
        """Every (path, type) a place rooted at `v` can name, indexes drawn."""
        out, todo = [(f"*{v.name}" if v.ref else v.name, v.type)], []
        path, t = v.name, v.type
        if v.ref and not isinstance(t, Struct):
            path = f"(*{v.name})"
        while True:
            if isinstance(t, Struct):
                todo += [(f"{path}.{f}", ft) for f, ft in t.fields]
            elif isinstance(t, Array):
                todo.append((f"{path}[{self.index(t.n)}]", t.of))
            elif isinstance(t, Tuple):
                todo += [(f"{path}.{i}", x) for i, x in enumerate(t.of)]
            if not todo:
                return out
            path, t = todo.pop()
            out.append((path, t))

    def index(self, n: int) -> str:
        """An index in 0..n: a literal, or a variable cut to the range."""
        ints = [v for v in self.vars if is_int(v.type)]
        if ints and self.chance(0.4):
            v = self.pick(ints)
            at = f"*{v.name}" if v.ref else v.name
            if signed(v.type):
                mask = (1 << (bits(v.type) - 1)) - 1
                return f"(({at} & {mask}) % {n})"
            return f"({at} % {n})"
        return str(self.rng.randrange(n))

    def readable(self, t):
        return [path for v in self.vars for path, pt in self.places(v) if pt == t]

    def writable(self, t=None):
        return [(path, pt) for v in self.vars if v.mutable
                for path, pt in self.places(v) if t is None or pt == t]

    def literal(self, t, bare: bool = False) -> str:
        """A literal of `t`: suffixed, unless its slot gives it the type."""
        if t == "bool":
            return self.pick(["true", "false"])
        if t in FLOATS:
            x = f"{self.rng.randrange(0, 64)}.{self.pick(['0', '5', '25', '75'])}"
            return x if t == "f64" or bare else f"({x} as f32)"
        w = bits(t)
        hi = (1 << (w - 1)) - 1 if signed(t) else (1 << w) - 1
        n = self.pick([0, 1, 2, 3, self.rng.randrange(0, 128), hi, hi - 1,
                       self.rng.randrange(0, hi + 1)])
        n = min(n, hi)
        text = str(n) if bare else f"{n}{t}"
        return f"(-{text})" if signed(t) and n and self.chance(0.3) else text

    def value(self, t, depth: int = 0) -> str:
        """An expression of type `t`."""
        seen = self.readable(t)
        if seen and self.chance(0.45 if depth < 2 else 0.8):
            return self.pick(seen)
        if depth < 3 and self.chance(0.12):
            made = self.call(t, depth)
            if made:
                return made
        if depth < 3 and "inline-if" in self.p.has and self.chance(0.06):
            return self.inline_if(t, depth)
        if is_int(t):
            return self.integer(t, depth)
        if t in FLOATS:
            return self.floating(t, depth)
        if t == "bool":
            return self.boolean(depth)
        if isinstance(t, Array):
            if is_scalar(t.of) and self.chance(0.3):
                return f"[ {self.value(t.of, 3)}; {t.n}]"
            return "[ " + ", ".join(self.value(t.of, depth + 1) for _ in range(t.n)) + "]"
        if isinstance(t, Struct):
            names = list(t.fields)
            if self.chance(0.2):
                self.rng.shuffle(names)
            return f"{t.name} {{ " + ", ".join(
                f"{f}: {self.value(ft, depth + 1)}" for f, ft in names) + " }"
        if isinstance(t, Tuple):
            return "(" + ", ".join(self.value(x, depth + 1) for x in t.of) + ")"
        name, payload = self.pick(t.variants)
        if not payload:
            return f"{t.name}.{name}"
        return f"{t.name}.{name}(" + ", ".join(self.value(x, depth + 1) for x in payload) + ")"

    def floats(self) -> list:
        return FLOATS if "float" in self.p.has else []

    def inline_if(self, t, depth: int) -> str:
        return (f"(if {self.boolean(depth + 1)} then {self.value(t, depth + 1)} "
                f"else {self.value(t, depth + 1)})")

    def integer(self, t: str, depth: int) -> str:
        if depth >= 3:
            return self.literal(t)
        kind = self.rng.randrange(12)
        a = lambda: self.value(t, depth + 1)  # noqa: E731
        if kind < 3:
            return self.literal(t)
        if kind < 6:
            return f"({a()} {self.pick(['+%', '-%', '*%'])} {a()})"
        if kind < 7:
            return f"({a()} {self.pick(['&', '|', '^'])} {a()})"
        if kind < 8:
            return f"({a()} {self.pick(['<<', '>>'])} {self.rng.randrange(bits(t))})"
        if kind < 9:
            by = self.rng.randrange(1, 100)
            return f"({a()} {self.pick(['/', '%'])} {by})"
        if kind < 10:
            op = self.pick(["+", "-", "*"]) if signed(t) else self.pick(["+", "*"])
            return f"(({a()} & 7) {op} ({a()} & 7))"
        other = self.pick([x for x in INTS + self.floats() + ["bool"] if x != t])
        return f"({self.value(other, depth + 1)} as {t})"

    def floating(self, t: str, depth: int) -> str:
        if depth >= 3 or self.chance(0.4):
            return self.literal(t)
        if self.chance(0.3):
            return f"({self.value(self.pick(INTS + [x for x in FLOATS if x != t]), depth + 1)} as {t})"
        if self.chance(0.15):
            return f"(-{self.value(t, depth + 1)})"
        return (f"({self.value(t, depth + 1)} {self.pick(['+', '-', '*'])} "
                f"{self.value(t, depth + 1)})")

    def boolean(self, depth: int) -> str:
        if depth >= 3:
            return self.literal("bool")
        kind = self.rng.randrange(8)
        if kind < 5:
            t = self.pick(INTS + self.floats())
            op = self.pick(["==", "!=", "<", "<=", ">", ">="])
            return f"({self.value(t, depth + 1)} {op} {self.value(t, depth + 1)})"
        if kind < 6:
            return f"(not {self.value('bool', depth + 1)})"
        if kind < 7:
            t = self.pick(INTS)
            return (f"({self.value(t, 3)} <= {self.value(t, depth + 1)} "
                    f"{self.pick(['<', '<='])} {self.value(t, 3)})")
        return (f"({self.value('bool', depth + 1)} {self.pick(['and', 'or'])} "
                f"{self.value('bool', depth + 1)})")

    # --- calls ---

    def argument(self, ref: str, t, depth: int):
        """An argument for a parameter `ref t`, or None when nothing fits."""
        if not ref:
            return self.value(t, depth + 1)
        if ref == "@&":
            slots = [x for x, _ in self.writable(t)]
        else:
            slots = self.readable(t)
        slots = [x for x in slots if x[0] != "K"]   # a const has no address
        if not slots:
            return None
        place = self.pick(slots)
        return f"{ref}{place}"

    def call(self, t, depth: int):
        """A call of something that returns `t`, or None."""
        sites = [("fn", f) for f in self.p.fns if f.ret == t]
        sites += [("method", m) for m in self.p.methods if m[4] == t and self.vars]
        for name, (ret_of, types) in self.p.traits.items():
            sites += [("trait", (name, x)) for x in types if ret_of(x) == t]
        if not sites:
            return None
        kind, f = self.pick(sites)
        if kind == "fn":
            # One exclusive borrow, and nothing else reads what it lends.
            args, lent = [], sum(1 for r, _ in f.params if r == "@&")
            if lent and depth > 0:
                return None
            for ref, pt in f.params:
                arg = self.argument(ref, pt, depth) if not lent or ref == "@&" else (
                    self.fresh(pt) if not ref else None)
                if arg is None:
                    return None
                args.append(arg)
            return f"{f.name}({', '.join(args)})"
        if kind == "trait":
            name, rt = f
            here = self.readable(rt)
            simple = [x for x in here if x[0] not in "*(K"]
            return f"{self.pick(simple)}.{name}()" if simple else None
        rt, name, ref, pt, _ = f
        here = ([x for x, _ in self.writable(rt)] if ref == "@&" else self.readable(rt))
        here = [x for x in here if not x.startswith("*") and not x.startswith("(")]
        if not here or (ref == "@&" and depth > 0):
            return None
        arg = self.fresh(pt) if ref == "@&" else self.value(pt, depth + 1)
        return f"{self.pick(here)}.{name}({arg})"

    def fresh(self, t) -> str:
        """A value of `t` that reads no variable: safe beside an `@&`."""
        kept, self.vars = self.vars, []
        out = self.value(t, 2)
        self.vars = kept
        return out

    # --- statements ---

    def declare(self, t, mutable=None):
        mutable = self.chance(0.6) if mutable is None else mutable
        bare = is_scalar(t) and self.chance(0.2)
        value = self.literal(t, True) if bare else self.value(t)
        name = self.p.name("v")
        typed = f": {t}"
        if self.chance(0.15) and not is_scalar(t) and not isinstance(t, (Array, Tuple)):
            typed = ""
        self.emit(f"{'var' if mutable else 'let'} {name}{typed} = {value}")
        self.vars.append(Var(name, t, mutable))

    def show(self, path: str, t):
        """Print every scalar in the value at `path`."""
        if is_int(t):
            self.emit(f"out({path} as u64)")
        elif t == "bool":
            self.emit(f"out({path} as u64)")
        elif t in FLOATS:
            self.emit(f"out(({path} * 4.0) as i64 as u64)")
        elif isinstance(t, Struct):
            for f, ft in t.fields:
                self.show(f"{path}.{f}", ft)
        elif isinstance(t, Tuple):
            for i, x in enumerate(t.of):
                self.show(f"{path}.{i}", x)
        elif isinstance(t, Array):
            if self.chance(0.5):
                at = self.p.name("at")
                self.emit(f"for {at} in 0..{t.n}")
                self.depth += 1
                self.show(f"{path}[{at}]", t.of)
                self.depth -= 1
            else:
                for i in range(t.n):
                    self.show(f"{path}[{i}]", t.of)
        else:
            self.match(path, t, lambda: None)

    def match(self, path: str, t: Enum, body):
        self.emit(f"match {path}")
        self.depth += 1
        for i, (name, payload) in enumerate(t.variants):
            bound = [self.p.name("b") if self.chance(0.85) else "_" for _ in payload]
            spelled = f"{t.name}.{name}" if self.chance(0.3) else name
            self.emit(f"{spelled}{'(' + ', '.join(bound) + ')' if payload else ''} =>")
            self.depth += 1
            mark = len(self.vars)
            self.emit(f"out({i})")
            for b, bt in zip(bound, payload):
                if b != "_":
                    self.vars.append(Var(b, bt, False))
                    self.show(b, bt)
            body()
            del self.vars[mark:]
            self.depth -= 1
        self.depth -= 1

    def block(self, n: int):
        self.depth += 1
        mark, before = len(self.vars), len(self.lines)
        for _ in range(n):
            self.statement()
        if len(self.lines) == before:
            self.emit("pass")
        del self.vars[mark:]
        self.depth -= 1

    def statement(self):
        if self.depth > 4 or len(self.lines) > 60:
            return self.assign()
        kind = self.rng.randrange(100)
        if kind < 25:
            self.declare(self.any_type())
        elif kind < 50:
            self.assign()
        elif kind < 60:
            self.emit(f"if {self.boolean(0)}")
            self.block(self.rng.randrange(1, 4))
            if self.chance(0.5):
                self.emit("else")
                self.block(self.rng.randrange(1, 3))
        elif kind < 68:
            at = self.p.name("at")
            lo = self.rng.randrange(0, 3)
            self.emit(f"for {at} in {lo}..{self.pick(['', '='])}{lo + self.rng.randrange(0, 5)}")
            self.vars.append(Var(at, "i64", False))
            self.loops += 1
            self.block(self.rng.randrange(1, 3))
            self.loops -= 1
            self.vars.pop()
        elif kind < 73:
            self.each()
        elif kind < 78:
            count = self.p.name("w")
            self.emit(f"var {count}: {self.pick(INTS)} = {self.rng.randrange(1, 6)}")
            self.emit(f"while {count} > 0")
            self.depth += 1
            self.emit(f"{count} -= 1")
            self.depth -= 1
            self.loops += 1
            self.block(self.rng.randrange(1, 3))
            self.loops -= 1
        elif kind < 84:
            enums = [(path, t) for v in self.vars for path, t in self.places(v)
                     if isinstance(t, Enum)]
            if enums:
                path, t = self.pick(enums)
                self.match(path, t, lambda: self.chance(0.4) and self.assign())
            else:
                self.assign()
        elif kind < 88 and "match" in self.p.has:
            self.match_int()
        elif kind < 92:
            self.lend()
        elif kind < 95:
            self.destructure()
        elif kind < 97 and self.loops:
            self.emit(f"if {self.boolean(1)}")
            self.depth += 1
            self.emit(self.pick(["break", "continue"]))
            self.depth -= 1
        else:
            seen = [(path, t) for v in self.vars for path, t in self.places(v)]
            if seen:
                path, t = self.pick(seen)
                self.show(f"({path})" if path.startswith("*") else path, t)

    def any_type(self):
        return any_type(self.p, self.rng)

    def assign(self):
        slots = self.writable()
        if not slots:
            return self.declare(self.any_type(), True)
        path, t = self.pick(slots)
        if is_int(t) and self.chance(0.3):
            self.emit(f"{path} {self.pick(['+%=', '-%=', '*%='])} {self.value(t)}")
        elif t in FLOATS and self.chance(0.3):
            self.emit(f"{path} {self.pick(['+=', '-=', '*='])} {self.value(t)}")
        else:
            self.emit(f"{path} = {self.value(t)}")

    def each(self):
        """A `for` over the elements of an array or of a slice of one."""
        arrays = [(path, t) for v in self.vars for path, t in self.places(v)
                  if isinstance(t, Array) and not path.startswith("(")]
        if not arrays:
            return self.assign()
        path, t = self.pick(arrays)
        x = self.p.name("x")
        sliced = "slice" in self.p.has and self.chance(0.4) and not isinstance(t.of, Tuple)
        if sliced:
            self.emit("if true")
            self.depth += 1
            lo, span = self.rng.randrange(0, t.n), self.p.name("s")
            self.emit(f"let {span}: [ {t.of}] = @{path}")
            path = f"{span}[{lo}..{self.rng.randrange(lo, t.n + 1)}]"
        self.emit(f"for {x} in {path}")
        self.vars.append(Var(x, t.of, False))
        self.depth += 1
        self.show(x, t.of)
        self.depth -= 2 if sliced else 1
        self.vars.pop()

    def match_int(self):
        t = self.pick(INTS)
        self.emit(f"match {self.value(t, 1)}")
        self.depth += 1
        for n in sorted(self.rng.sample(range(0, 9), self.rng.randrange(1, 4))):
            self.emit(f"{n} =>")
            self.block(1)
        self.emit("_ =>")
        self.block(1)
        self.depth -= 1

    def lend(self):
        """A reference in its own block, read or written there."""
        t = self.any_type()
        slots = self.writable(t)
        if not slots:
            return self.assign()
        path = self.pick(slots)[0]
        name, how = self.p.name("r"), self.pick(["@", "@&"])
        self.emit("if true")
        self.depth += 1
        self.emit(f"let {name}: {how}{t} = {how}{path}")
        kept, self.vars = self.vars, [Var(name, t, how == "@&", how)]
        if how == "@&":
            self.assign()
        self.show(f"(*{name})" if not isinstance(t, Struct) else name, t)
        self.vars = kept
        self.depth -= 1

    def destructure(self):
        a, b = self.any_type(), self.pick(INTS)
        x, y, both = self.p.name("d"), self.p.name("d"), self.p.name("d")
        self.emit(f"let {both}: ({a}, {b}) = ({self.value(a, 1)}, {self.value(b, 1)})")
        self.emit(f"let ({x}, {y}) = {both}")
        self.vars += [Var(x, a, False), Var(y, b, False)]


def is_scalar(t) -> bool:
    return isinstance(t, str)


def scalar(p: Program, rng) -> str:
    floats = FLOATS if "float" in p.has else []
    return rng.choice(INTS * 3 + floats * 2 + ["bool"] * 2)


def any_type(p: Program, rng, depth: int = 0):
    kind = rng.randrange(20)
    if kind < 9 or depth > 1:
        return scalar(p, rng)
    if kind < 12:
        of = any_type(p, rng, depth + 1)
        if isinstance(of, Array) and "nested" not in p.has:
            of = of.of
        return Array(rng.randrange(1, 5), of)
    if kind < 13 and "tuple" in p.has:
        return Tuple((any_type(p, rng, 2), any_type(p, rng, 2)))
    if kind < 15 and p.generics:
        return instance(p, rng)
    if kind < 17 and p.enums:
        return rng.choice(p.enums)
    return rng.choice(p.structs) if p.structs else scalar(p, rng)


def instance(p: Program, rng) -> Struct:
    name, params, fields = rng.choice(p.generics)
    some = [scalar(p, rng), scalar(p, rng)] + p.structs[:1]
    if "generic-array" in p.has:
        some.append(Array(2, scalar(p, rng)))
    args = {x: rng.choice(some) for x in params}

    def at(t):
        if isinstance(t, Array):
            return Array(t.n, at(t.of))
        return args.get(t, t)
    return Struct(f"{name}<{', '.join(str(args[x]) for x in params)}>",
                  tuple((f, at(t)) for f, t in fields))


def declare_types(p: Program):
    rng, w = p.rng, p.lines.append
    for _ in range(rng.randrange(1, 4)):
        name = p.name("S")
        fields = tuple((f"f{i}", any_type(p, rng)) for i in range(rng.randrange(1, 5)))
        w(f"struct {name}")
        for f, t in fields:
            w(f"    {f}: {t}")
        w("")
        p.structs.append(Struct(name, fields))
    for _ in range(rng.randrange(0, 3) if "generic" in p.has else 0):
        name, params = p.name("G"), ["T", "U"][:rng.randrange(1, 3)]
        fields = []
        for i in range(rng.randrange(1, 4)):
            t = rng.choice(params + params + [scalar(p, rng)])
            fields.append((f"g{i}", Array(rng.randrange(1, 4), t) if rng.random() < 0.3 else t))
        for x in params:
            if not any(x == t or isinstance(t, Array) and t.of == x for _, t in fields):
                fields.append((f"g{len(fields)}", x))
        w(f"struct {name}<{', '.join(params)}>")
        for f, t in fields:
            w(f"    {f}: {t}")
        w("")
        p.generics.append((name, params, fields))
    for _ in range(rng.randrange(1, 3) if "enum" in p.has else 0):
        name = p.name("E")
        variants = tuple((p.name("V"), tuple(payload_type(p, rng)
                                              for _ in range(rng.randrange(0, 3))))
                         for _ in range(rng.randrange(2, 5)))
        w(f"enum {name}")
        for v, payload in variants:
            w(f"    {v}" + (f"({', '.join(map(str, payload))})" if payload else ""))
        w("")
        p.enums.append(Enum(name, variants))


def payload_type(p: Program, rng):
    """A type a variant can carry: nested arrays are AGAST #7514's."""
    t = any_type(p, rng)
    while isinstance(t, Tuple) or isinstance(t, Array) and not is_scalar(t.of):
        t = any_type(p, rng)
    return t


def finish(p: Program, head: str, g: Gen, tail=None):
    p.lines.append(head)
    p.lines += g.lines
    if tail is not None:
        p.lines.append("    " + tail)
    p.lines.append("")


def declare_fns(p: Program):
    rng = p.rng
    for _ in range(rng.randrange(1, 5)):
        params = [(rng.choice(["", "", "@", "@&"]), any_type(p, rng))
                  for _ in range(rng.randrange(1, 4))]
        if "array-ref" not in p.has:
            params = [("" if isinstance(t, Array) else r, t) for r, t in params]
        fn = Fn(p.name("fn"), params, any_type(p, rng))
        g = Gen(p, fn.ret)
        g.vars = [Var(p.name("p"), t, r == "@&", r) for r, t in params]
        head = ", ".join(f"{v.name}: {v.ref}{v.type}" for v in g.vars)
        for _ in range(rng.randrange(0, 5)):
            g.statement()
        if g.chance(0.3):
            g.emit(f"if {g.boolean(1)}")
            g.emit(f"    return {g.value(fn.ret, 1)}")
        finish(p, f"fn {fn.name}({head}) -> {fn.ret}", g, g.value(fn.ret, 1))
        p.fns.append(fn)
    if "generic-fn" in p.has:
        generic_fn(p)
    for s in p.structs:
        if "method" in p.has:
            methods(p, s)
    if "trait" in p.has:
        trait(p)


def generic_fn(p: Program):
    """`pick<T>` and an array of a T, called at a few instances."""
    rng, name = p.rng, p.name("gen")
    p.lines += [f"fn {name}<T>(a: T, b: T, first: bool) -> T",
                "    let both: [2]T = [a, b]",
                "    if first then both[0] else both[1]", ""]
    for _ in range(3):
        t = any_type(p, rng)
        p.fns.append(Fn(name, [("", t), ("", t), ("", "bool")], t))


def methods(p: Program, s: Struct):
    rng = p.rng
    p.lines.append(f"impl {s.name}")
    made = []
    for _ in range(rng.randrange(1, 3)):
        ref, pt, ret = rng.choice(["@", "@&", ""]), any_type(p, rng), any_type(p, rng)
        name = p.name("m")
        g = Gen(p, ret)
        g.depth = 2
        g.vars = [Var("self", s, ref == "@&", ref), Var(p.name("p"), pt, False)]
        for _ in range(rng.randrange(0, 3)):
            g.statement()
        self_t = f"{ref}{s.name}" if ref else s.name
        p.lines.append(f"    fn {name}(self: {self_t}, {g.vars[1].name}: {pt}) -> {ret}")
        p.lines += g.lines
        p.lines += ["        " + g.value(ret, 1), ""]
        made.append((s, name, ref, pt, ret))
    p.methods += made


def trait(p: Program):
    rng, name, method = p.rng, p.name("Tr"), p.name("tm")
    p.lines += [f"trait {name}", f"    fn {method}(self: @Self) -> i64", ""]
    types = rng.sample(INTS, 2) + p.structs[:1]
    for t in types:
        g = Gen(p, "i64")
        g.depth = 2
        g.vars = [Var("self", t, False, "@")]
        p.lines += [f"impl {name} for {t}", f"    fn {method}(self: @{t}) -> i64",
                    "        " + g.value("i64", 0), ""]
    p.traits[method] = (lambda _t: "i64", types)


def program(seed: int) -> str:
    """The program `seed` names."""
    p = Program(random.Random(seed))
    p.has = {x for x in FEATURES if p.rng.random() < 0.5}
    declare_types(p)
    for _ in range(p.rng.randrange(1, 3) if "const" in p.has else 0):
        t = p.rng.choice(INTS)
        name = p.name("K")
        value = Gen(p).literal(t, True).strip("()")
        if "negative-const" not in p.has:
            value = value.lstrip("-")
        p.lines += [f"const {name}: {t} = {value}", ""]
        p.consts.append(Var(name, t, False))
    declare_fns(p)
    tests = []
    for _ in range(p.rng.randrange(2, 6)):
        g = Gen(p)
        g.vars = list(p.consts)
        for _ in range(p.rng.randrange(4, 12)):
            g.statement()
        for v in [v for v in g.vars if v not in p.consts][-6:]:
            g.show(v.name, v.type)
        name = p.name("test")
        finish(p, f"fn {name}()", g)
        tests.append(name)
    p.lines += ["pub fn main() -> i32"] + [f"    {t}()" for t in tests] + ["    0"]
    return PRELUDE + "\n".join(p.lines) + "\n"


# --- Verdicts ---------------------------------------------------------------

def first_error(text: str) -> str:
    """A refusal's first line without what names this program in it."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    line = next((ln for ln in lines if "rror" in ln), lines[-1] if lines else "no message")
    line = re.sub(r"\S*\.(ritz|ll):\d+:\d+:?", "", line)
    line = re.sub(r"/\S*/", "", line)
    line = re.sub(r"\b([A-Za-z]{1,4})\d+\b", r"\1#", line)
    line = re.sub(r"%[\w.\"]+", "%#", line)
    return re.sub(r"\d+", "#", line).strip()[:200]


def verdicts(source: str, work: Path, opt: str = "-O0") -> dict:
    """What each compiler makes of `source`: (kind, detail) by compiler.

    The kinds are `runs`, `refused`, `bad-ir` (clang refuses the output),
    `crash` (the compiler died) and `hang`.
    """
    src, out, built = work / "p.ritz", {}, {}
    src.write_text(source)
    env = {**os.environ, "RITZ_PATH": str(RITZ)}
    for name, cmd in COMPILERS.items():
        ll = work / f"{name}.ll"
        ll.unlink(missing_ok=True)
        try:
            r = subprocess.run([*cmd, str(src), "-o", str(ll)], capture_output=True,
                               text=True, errors="replace", timeout=COMPILE_SECONDS, env=env)
        except subprocess.TimeoutExpired:
            out[name] = ("hang", "compiler")
            continue
        if r.returncode != 0:
            dead = r.returncode < 0 or "Traceback" in r.stderr or "unreachable:" in r.stderr
            stopped = "integer overflow" in r.stderr and ".ritz1" in r.stderr
            out[name] = ("crash" if dead or stopped else "refused",
                         first_error(r.stderr or r.stdout))
            continue
        text = ll.read_text()
        same = next((n for n, seen in built.items() if seen == text), None)
        built[name] = text
        out[name] = out[same] if same else run_ir(ll, work / name, opt)
    return out


def run_ir(ll: Path, exe: Path, opt: str) -> tuple:
    # ritz0's file carries its own _start; ritz1's links the runtime's.
    start = [] if re.search(r'^define .*@"?_start"?\(', ll.read_text(), re.M) else [str(START)]
    r = subprocess.run(["clang", "-w", opt, *start, str(ll), "-o", str(exe), "-nostdlib"],
                       capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        return ("bad-ir", first_error(r.stderr))
    try:
        r = subprocess.run([str(exe)], capture_output=True, timeout=RUN_SECONDS)
    except subprocess.TimeoutExpired:
        return ("hang", "program")
    return ("runs", f"exit {r.returncode}: " + r.stdout.decode(errors="replace"))


def differs(v: dict) -> bool:
    """True unless all agree; refusals agree whatever their words."""
    if any(kind in ("crash", "bad-ir") for kind, _ in v.values()):
        return True
    return len({(k, "" if k == "refused" else d) for k, d in v.values()}) > 1


def signature(v: dict) -> tuple:
    """What a reduction must keep: each kind, and the words of each refusal."""
    runs = [d for k, d in v.values() if k == "runs"]
    return tuple((n, k, runs.index(d) if k == "runs" else d) for n, (k, d) in v.items())


# --- Reduction --------------------------------------------------------------

def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip())


def block_end(lines: list, i: int) -> int:
    """One past the block that line `i` opens."""
    j = i + 1
    while j < len(lines) and (not lines[j].strip() or indent_of(lines[j]) > indent_of(lines[i])):
        j += 1
    return j


def groups(line: str):
    """The spans of the parenthesised parts of `line`, outermost first."""
    stack, out = [], []
    for i, c in enumerate(line):
        if c == "(":
            stack.append(i)
        elif c == ")" and stack:
            out.append((stack.pop(), i + 1))
    return sorted(out)


def simpler(line: str):
    """Shorter versions of one line."""
    for a, b in groups(line):
        inner = line[a + 1:b - 1]
        if a and (line[a - 1].isalnum() or line[a - 1] in "_>"):
            continue
        for new in ("0", "1", "true", "false", "1.0"):
            if len(new) < b - a:
                yield line[:a] + new + line[b:]
        depth = 0
        for i, c in enumerate(inner):
            depth += (c in "([{") - (c in ")]}")
            if depth == 0 and c == " ":
                word = inner[i + 1:].split(" ", 1)
                if len(word) == 2 and re.fullmatch(r"[-+*/%&|^<>=!]+|and|or", word[0]):
                    yield line[:a] + inner[:i] + line[b:]
                    yield line[:a] + word[1] + line[b:]
    m = re.match(r"(\s*(?:let|var) \w+: (?:[iu]\d+)) = (?!0$).+", line)
    if m:
        yield m.group(1) + " = 0"


def reduce(source: str, work: Path, opt: str, seconds: float = 120) -> str:
    """The smallest program found whose signature is `source`'s."""
    want, end = signature(verdicts(source, work, opt)), time.time() + seconds
    head = PRELUDE if source.startswith(PRELUDE) else ""
    lines = source[len(head):].splitlines()

    def keeps(candidate: list) -> bool:
        return (time.time() < end
                and signature(verdicts(head + "\n".join(candidate) + "\n", work, opt)) == want)

    changed = True
    while changed and time.time() < end:
        changed, i = False, 0
        while i < len(lines):
            j = block_end(lines, i)
            tries = [lines[:i] + lines[j:]]
            if j > i + 1:
                body = [ln[4:] for ln in lines[i + 1:j]]
                tries.append(lines[:i] + body + lines[j:])
            for t in tries:
                if keeps(t):
                    lines, changed = t, True
                    break
            else:
                i += 1
        for i in range(len(lines)):
            again = True
            while again and time.time() < end:
                again = False
                for new in simpler(lines[i]):
                    t = lines[:i] + [new] + lines[i + 1:]
                    if new != lines[i] and keeps(t):
                        lines, changed, again = t, True, True
                        break
    return head + "\n".join(lines) + "\n"


# --- Campaign ---------------------------------------------------------------

def one(seed: int):
    """(seed, optimisation, verdicts) of one program."""
    opt = "-O2" if seed % 4 == 0 else "-O0"
    with tempfile.TemporaryDirectory(prefix="program-fuzz-") as d:
        return seed, opt, verdicts(program(seed), Path(d), opt)


def save(out: Path, seed: int, opt: str, v: dict, reduced: bool):
    source = program(seed)
    (out / f"{seed}.ritz").write_text(source)
    (out / f"{seed}.json").write_text(json.dumps({"opt": opt, "verdicts": v}, indent=1))
    if reduced:
        with tempfile.TemporaryDirectory(prefix="program-fuzz-") as d:
            (out / f"{seed}.min.ritz").write_text(reduce(source, Path(d), opt))


def shape(v: dict) -> str:
    """The name a difference is counted under."""
    return "; ".join(f"{n} {k}" + (f" ({d})" if k != "runs" else "") for n, (k, d) in v.items())


def run(args) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    end = time.time() + args.seconds if args.seconds else float("inf")
    done, refused, shapes, why = 0, 0, {}, {}
    seeds = iter(range(args.seed, args.seed + args.count))
    with ProcessPoolExecutor(args.jobs) as pool:
        while time.time() < end:
            batch = [s for _, s in zip(range(args.jobs * 8), seeds)]
            if not batch:
                break
            for seed, opt, v in pool.map(one, batch):
                done += 1
                if differs(v):
                    name = shape(v)
                    shapes.setdefault(name, []).append(seed)
                    if len(shapes[name]) <= args.keep:
                        pool.submit(save, out, seed, opt, v, not args.no_reduce)
                elif v["ritz0"][0] == "refused":
                    refused += 1
                    why[v["ritz0"][1]] = why.get(v["ritz0"][1], 0) + 1
    print(json.dumps({"seed": args.seed, "programs": done, "refused_by_all": refused,
                      "why": dict(sorted(why.items(), key=lambda x: -x[1])[:12]),
                      "differences": {k: [len(s), s[:5]] for k, s in shapes.items()}}))
    return 1 if shapes else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--seed", type=int, default=1)
    r.add_argument("--count", type=int, default=1000)
    r.add_argument("--jobs", type=int, default=4)
    r.add_argument("--seconds", type=float, default=0)
    r.add_argument("--out", required=True)
    r.add_argument("--keep", type=int, default=2, help="programs saved per kind of difference")
    r.add_argument("--no-reduce", action="store_true")
    sub.add_parser("show").add_argument("seed", type=int)
    for name in ("check", "reduce"):
        c = sub.add_parser(name)
        c.add_argument("file")
        c.add_argument("--opt", default="-O0")
    args = ap.parse_args()
    if args.cmd == "run":
        return run(args)
    if args.cmd == "show":
        print(program(args.seed), end="")
        return 0
    source = Path(args.file).read_text()
    with tempfile.TemporaryDirectory(prefix="program-fuzz-") as d:
        if args.cmd == "reduce":
            print(reduce(source, Path(d), args.opt), end="")
            return 0
        v = verdicts(source, Path(d), args.opt)
    for name, (kind, detail) in v.items():
        print(f"{name}: {kind} {detail!r}")
    return 1 if differs(v) else 0


if __name__ == "__main__":
    sys.exit(main())
