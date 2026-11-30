#!/usr/bin/env python3
"""Regenerate the value model's differential fixture from CPython.

The reference is the pinned CPython 3.15.2 (docs/DESIGN.md section 1). The
integer, float and tuple hash algorithms this fixture records have not changed
since 3.12, the oldest interpreter the tool accepts, and the version that
generated the file is written in its header.

Every row is

    <op> TAB <arg>... TAB <expected>

where `expected` is what CPython produces for the same expression. The test
that consumes it is test/test_value.ritz; run this from anywhere:

    python3 tools/gen_value_goldens.py
"""

import math
import sys
from pathlib import Path

PIN = "3.15.2"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "test" / "value" / "goldens.txt"

rows = []


def add(op, args, expected):
    rows.append("\t".join([op, *[str(a) for a in args], str(expected)]))


def boolean(value):
    return "true" if value else "false"


def number(value):
    return repr(float(value))


def hash_or_error(value):
    try:
        return str(hash(value))
    except TypeError:
        return "unhashable"


def truthy(value):
    return boolean(bool(value))


def main():
    if sys.version_info < (3, 12):
        sys.exit("gen_value_goldens: CPython 3.12 or newer is required")

    # Integer arithmetic across the 62/63-bit fixnum boundary, both ways.
    for a, b in [
        (-(2**62), 1),
        (2**62 - 1, 1),
        (2**62 - 1, 2),
        (-(2**62), -1),
        (2**62 - 1, -1),
        (2**62 - 2, 1),
        (-(2**62) + 1, -1),
        (2**53, 2**53),
        (-(2**53), -(2**53)),
        (2**31, 2**31),
        (7, -3),
    ]:
        add("int_add", [a, b], a + b)
        add("int_sub", [a, b], a - b)
        add("int_mul", [a, b], a * b)

    # Floor division and modulo, concentrating on negative operands.
    for a, b in [
        (-7, 2),
        (7, -2),
        (-7, -2),
        (-1, 2),
        (1, -2),
        (-(2**62), 3),
        (2**62 - 1, -3),
        (-(2**62), -(2**62)),
        (2**62 - 1, 2**62 - 1),
        (0, -5),
    ]:
        add("int_floordiv", [a, b], a // b)
        add("int_mod", [a, b], a % b)

    # True division always yields a float.
    for a, b in [(1, 2), (-7, 2), (2**62 - 1, 2), (-(2**62), 2), (1, 3), (6, 3)]:
        add("int_truediv", [a, b], number(a / b))

    # An integer mixed with a float, in both operation and comparison.
    for a, b in [(1, 2.5), (-(2**62), 0.5), (2**53 + 1, 0.0), (-7, 2.0)]:
        add("mixed_add", [a, number(b)], number(a + b))
    for a, b in [(1, 2.5), (-(2**62), 0.5), (2**53 + 1, 3.0), (-7, 2.0)]:
        add("mixed_floordiv", [a, number(b)], number(a // b))

    for a, b in [(1.5, 2.5), (1.0, 3.0), (-0.5, 0.25), (1e308, 1e308)]:
        add("float_add", [number(a), number(b)], number(a + b))
        add("float_sub", [number(a), number(b)], number(a - b))
        add("float_mul", [number(a), number(b)], number(a * b))
    for a, b in [(1.0, 3.0), (-7.0, 2.0), (7.0, -2.0), (1.0, 8.0)]:
        add("float_div", [number(a), number(b)], number(a / b))
    for a, b in [(-7.0, 2.0), (7.0, -2.0), (-7.0, -2.0), (-7.5, 2.0)]:
        add("float_floordiv", [number(a), number(b)], number(a // b))
        add("float_mod", [number(a), number(b)], number(a % b))

    # Presentation: fixed and scientific thresholds, signed zero, NaN, inf.
    for value in [
        0.0,
        -0.0,
        1.0,
        -1.0,
        1.5,
        0.1,
        1e15,
        1e16,
        1.5e16,
        1e-4,
        1e-5,
        123456789.123,
        5e-324,
        1.7976931348623157e308,
        math.inf,
        -math.inf,
        math.nan,
    ]:
        add("float_repr", [repr(value)], repr(value))

    # Equality across int, float and containers.
    for a, b in [
        (2**53 + 1, float(2**53)),
        (2**53, float(2**53)),
        (0, -0.0),
        (-1, -1.0),
        (2**62 - 1, float(2**62)),
        (2**62 - 1, float(2**62 - 1)),
    ]:
        add("int_eq_float", [a, number(b)], boolean(a == b))
    for a, b in [
        (math.nan, math.nan),
        (0.0, -0.0),
        (1.0, 1.0),
        (1.5, 1.5),
        (math.inf, math.inf),
    ]:
        add("float_eq", [number(a), number(b)], boolean(a == b))

    for a, b in [("abc", "abc"), ("abc", "abd"), ("", "")]:
        add("str_eq", [a, b], boolean(a == b))
        add("bytes_eq", [a, b], boolean(a.encode() == b.encode()))

    for a, b in [("1,2", "1,2"), ("1,2", "2,1"), ("", ""), ("1", ""), ("1,2,3", "1,2")]:
        add("tuple_eq", [a, b], boolean(tuple(map(int, filter(None, a.split(",")))) == tuple(map(int, filter(None, b.split(","))))))
        add("list_eq", [a, b], boolean(list(map(int, filter(None, a.split(",")))) == list(map(int, filter(None, b.split(","))))))
    add("tuple_vs_list", ["1,2", "1,2"], "false")

    def parse_dict(text):
        out = {}
        for pair in filter(None, text.split(",")):
            key, value = pair.split(":")
            out[int(key)] = int(value)
        return out

    for a, b in [("1:2,2:3", "1:2,2:3"), ("1:2", "3:2"), ("", ""), ("1:2,2:3", "2:3,1:2")]:
        add("dict_eq", [a, b], boolean(parse_dict(a) == parse_dict(b)))

    def parse_set(text):
        return set(map(int, filter(None, text.split(","))))

    for a, b in [("1,2,3", "3,2,1"), ("1,2", "1,2,3"), ("", ""), ("1,1,2", "1,2")]:
        add("set_eq", [a, b], boolean(parse_set(a) == parse_set(b)))

    # Hash values: ints, floats and tuples of them are reproducible.
    for value in [-1, 0, 1, 2, 2**61 - 1, 2**61, 2**62 - 1, -(2**62), -(2**61), 1234567890123456789]:
        add("hash_int", [value], hash(value))
    for value in [0.0, -0.0, 1.0, 1.5, -2.5, 1e300, -1e300, 1e-300, math.inf, -math.inf]:
        add("hash_float", [number(value)], hash(value))
    for value in [(1, 2), (1,), (), (1, 2, 3), (2**62 - 1, -(2**62)), (1, 2.5)]:
        text = ",".join(number(v) if isinstance(v, float) else str(v) for v in value)
        add("hash_tuple", [text], hash(value))

    # Truthiness.
    for value in [0, 1, -1, 2**62 - 1, -(2**62)]:
        add("truthy_int", [value], truthy(value))
    for value in [0.0, -0.0, 0.1, math.nan, math.inf]:
        add("truthy_float", [number(value)], truthy(value))
    for text in ["", "a", "0"]:
        add("truthy_str", [text], truthy(text))
        add("truthy_bytes", [text], truthy(text.encode()))
    for text in ["", "1", "1,2"]:
        add("truthy_tuple", [text], truthy(tuple(map(int, filter(None, text.split(","))))))
        add("truthy_list", [text], truthy(list(map(int, filter(None, text.split(","))))))
        add("truthy_set", [text], truthy(parse_set(text)))
    for text in ["", "1:2"]:
        add("truthy_dict", [text], truthy(parse_dict(text)))
    add("truthy_none", ["-"], "false")
    add("truthy_bool", ["false"], "false")
    add("truthy_bool", ["true"], "true")

    # Unhashable containers.
    add("unhashable_list", ["1,2"], hash_or_error([1, 2]))
    add("unhashable_dict", ["1:2"], hash_or_error({1: 2}))
    add("unhashable_set", ["1,2"], hash_or_error({1, 2}))

    header = [
        "# The value model's differential fixture.",
        "#",
        "# Reference: CPython %s (the pin); generated by CPython %s."
        % (PIN, sys.version.split()[0]),
        "# Regenerate with tools/gen_value_goldens.py. Each row is",
        "#   <op> TAB <arg>... TAB <expected>",
        "# and <expected> is what the same expression produces under CPython.",
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(header + rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
