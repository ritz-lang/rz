#!/usr/bin/env python3
"""Regenerate the object-operations differential fixture from CPython.

The reference is the pinned CPython 3.15.2 (docs/DESIGN.md section 1); the
interpreter that generated the file is named in its header. Every row is

    <op> TAB <arg>... TAB <expected>

and `expected` is what CPython produces for the same expression. The test
that consumes it is test/test_objects.ritz; run this from anywhere:

    python3 tools/gen_objects_goldens.py
"""

import math
import sys
from pathlib import Path

PIN = "3.15.2"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "test" / "objects" / "goldens.txt"

rows = []


def add(op, *fields):
    cells = [str(op)] + [str(f) for f in fields]
    for cell in cells:
        if "\t" in cell or "\n" in cell:
            raise SystemExit("a fixture field holds a tab or newline: %r" % (cell,))
    rows.append("\t".join(cells))


def ints(xs):
    return ",".join(str(x) for x in xs)


def scalar(value):
    """A tagged scalar: i:5, s:text, f:1.5, t:true, n:."""
    if value is None:
        return "n:"
    if isinstance(value, bool):
        return "t:" + ("true" if value else "false")
    if isinstance(value, int):
        return "i:" + str(value)
    if isinstance(value, float):
        return "f:" + repr(value)
    if isinstance(value, str):
        return "s:" + value
    raise SystemExit("cannot tag %r" % (value,))


def show_dict(pairs):
    return ",".join("%s=%s" % (scalar(k), scalar(v)) for k, v in pairs.items())


def error_name(exc):
    if isinstance(exc, TypeError):
        if "unhashable" in str(exc):
            return "TypeError: unhashable type"
        return "TypeError"
    if isinstance(exc, IndexError):
        return "IndexError"
    if isinstance(exc, KeyError):
        return "KeyError"
    if isinstance(exc, ValueError):
        return "ValueError"
    raise exc


def outcome(fn):
    try:
        return str(fn())
    except (TypeError, IndexError, KeyError, ValueError) as exc:
        return error_name(exc)


def bound(value):
    return "" if value is None else str(value)


def remove_first(xs, item):
    if item not in xs:
        raise ValueError("list.remove(x): x not in list")
    out = list(xs)
    out.remove(item)
    return out


def pop(xs, idx):
    n = len(xs)
    at = idx + n if idx < 0 else idx
    if at < 0 or at >= n:
        raise IndexError("pop index out of range")
    out = list(xs)
    return out[at], out[:at] + out[at + 1 :]


def insert_at(xs, idx, item):
    out = list(xs)
    out.insert(idx, item)
    return out


def show_parts(parts):
    return "<>" if not parts else "|".join(parts)


def list_index(xs, item, start, stop):
    n = len(xs)
    lo = 0 if start is None else (start + n if start < 0 else start)
    hi = n if stop is None else (stop + n if stop < 0 else stop)
    lo = max(0, min(n, lo))
    hi = max(0, min(n, hi))
    if lo > hi:
        lo = hi
    for i in range(lo, hi):
        if xs[i] == item:
            return i
    raise ValueError("%r is not in list" % (item,))


def main():
    if sys.version_info < (3, 12):
        sys.exit("gen_objects_goldens: CPython 3.12 or newer is required")

    lists = [[], [1], [1, 2, 3], [3, 1, 2], [5, 5, 1], [-2, 0, 7], [2, 1, 2, 1, 2]]

    # ---- list ------------------------------------------------------------
    for xs in lists:
        add("list_len", ints(xs), len(xs))
        add("list_clear", ints(xs), "")
        add("list_sort", ints(xs), ints(sorted(xs)))
        add("list_count", ints(xs), 1, xs.count(1))
        add("list_count", ints(xs), 9, xs.count(9))
        for item in [-1, 0, 4]:
            add("list_append", ints(xs), item, ints(xs + [item]))
            add("list_remove", ints(xs), item, outcome(lambda: ints(remove_first(xs, item))))
        for idx in [-10, -1, 0, 1, 10]:
            try:
                item, rest = pop(xs, idx)
                add("list_pop", ints(xs), idx, item, ints(rest))
            except IndexError:
                add("list_pop", ints(xs), idx, "IndexError", "")
        for idx in [-10, -3, -1, 0, 1, 3, 10]:
            for item in [0, 9]:
                add("list_insert", ints(xs), idx, item, ints(insert_at(xs, idx, item)))
        for start, stop in [
            (None, None),
            (0, 2),
            (1, 3),
            (-2, None),
            (None, -1),
            (-10, 10),
            (3, 1),
            (2, 2),
        ]:
            for step in [1, 2, -1, -2, 0]:
                add(
                    "list_slice",
                    ints(xs),
                    bound(start),
                    bound(stop),
                    step,
                    outcome(lambda: ints(xs[start:stop:step])),
                )
        for item, start, stop in [
            (1, None, None),
            (1, 1, None),
            (1, None, 1),
            (9, None, None),
            (2, -2, None),
        ]:
            add(
                "list_index",
                ints(xs),
                item,
                bound(start),
                bound(stop),
                outcome(lambda: list_index(xs, item, start, stop)),
            )
    for key_name in ["neg", "abs", "mod3"]:
        funcs = {"neg": lambda x: -x, "abs": abs, "mod3": lambda x: x % 3}
        for xs in [[3, 1, 2, 1, 3], [-2, 5, 0, -7, 3]]:
            add("list_sort_key", ints(xs), key_name, ints(sorted(xs, key=funcs[key_name])))

    # ---- tuple -----------------------------------------------------------
    for xs in [[], [1], [1, 2, 3], [3, 1, 2], [5, 5, 1], [-2, 0, 7]]:
        t = tuple(xs)
        add("tuple_len", ints(xs), len(t))
        add("tuple_count", ints(xs), 1, t.count(1))
        add("tuple_count", ints(xs), 9, t.count(9))
        for idx in [-10, -1, 0, 1, 10]:
            try:
                add("tuple_index", ints(xs), idx, t[idx])
            except IndexError:
                add("tuple_index", ints(xs), idx, "IndexError")
        for start, stop in [(None, None), (0, 2), (1, 3), (-2, None), (None, -1), (-10, 10)]:
            for step in [1, 2, -1, -2, 0]:
                add(
                    "tuple_slice",
                    ints(xs),
                    bound(start),
                    bound(stop),
                    step,
                    outcome(lambda: ints(t[start:stop:step])),
                )
    for a, b in [([], []), ([1], [2]), ([1, 2], [3]), ([3, 1], [2, 4])]:
        add("tuple_concat", ints(a), ints(b), ints(a + b))

    # ---- dict ------------------------------------------------------------
    dicts = [
        {},
        {1: 10},
        {1: 10, 2: 20},
        {1: 10, 2: 20, 3: 30},
        {3: 30, 1: 10, 2: 20},
        {2: 20, 1: 10},
    ]
    for d in dicts:
        add("dict_keys", show_dict(d), ints(list(d.keys())))
        add("dict_values", show_dict(d), ints(list(d.values())))
        add("dict_items", show_dict(d), show_dict(d))
        add("dict_clear", show_dict(d), "")
        for key in [1, 2, 4]:
            add("dict_contains", show_dict(d), scalar(key), "true" if key in d else "false")
            add("dict_lookup", show_dict(d), scalar(key), outcome(lambda: scalar(d[key])))
            add("dict_get", show_dict(d), scalar(key), outcome(lambda: "None" if key not in d else scalar(d[key])))
            try:
                gone = d[key]
                rest = dict(d)
                del rest[key]
                add("dict_delete", show_dict(d), scalar(key), scalar(gone), show_dict(rest))
            except KeyError:
                add("dict_delete", show_dict(d), scalar(key), "KeyError", "")
        for key, value in [(1, 99), (2, 99), (4, 40), (0, 0)]:
            grown = dict(d)
            grown[key] = value
            add("dict_insert", show_dict(d), scalar(key), scalar(value), show_dict(grown))
    # 1 and 1.0 are one key: the value updates in place.
    add("dict_insert", show_dict({1: 10}), scalar(1.0), scalar(50), show_dict({1: 50}))
    add("dict_contains", show_dict({1: 10}), scalar(1.0), "true")
    add("dict_lookup", show_dict({1: 10}), scalar(1.0), scalar(10))
    # Deletion then reinsertion appends the key at the end.
    histories = [
        ([("p", 1, 10), ("p", 2, 20), ("p", 3, 30), ("d", 2, 0), ("p", 2, 40)]),
        ([("p", 1, 10), ("p", 2, 20), ("d", 1, 0), ("p", 1, 30)]),
        ([("p", 3, 1), ("p", 1, 2), ("p", 2, 3), ("d", 3, 0), ("p", 3, 4)]),
        ([("p", 1, 1), ("p", 2, 2), ("d", 1, 0), ("d", 2, 0), ("p", 2, 20), ("p", 1, 10)]),
    ]
    for history in histories:
        d = {}
        for entry in history:
            if entry[0] == "p":
                d[entry[1]] = entry[2]
            else:
                del d[entry[1]]
        text = ",".join(
            "p%d=%d" % (e[1], e[2]) if e[0] == "p" else "d%d" % (e[1],) for e in history
        )
        add("dict_order", text, show_dict(d))
    # Growing past CPython's small-table threshold keeps insertion order.
    grown = {}
    for i in range(40):
        grown[i] = i * i
    add("dict_bulk", 40, show_dict(grown))
    # A list, dict or set key is unhashable, even for a lookup.
    add("dict_unhashable", "1,2", "TypeError: unhashable type")
    add("dict_lookup_unhashable", show_dict({1: 10}), "TypeError: unhashable type")
    add("dict_delete_unhashable", show_dict({1: 10}), "TypeError: unhashable type")

    # ---- set -------------------------------------------------------------
    sets = [[], [1], [1, 2, 3], [3, 1, 2], [5, 5, 1], [-2, 0, 7]]
    for xs in sets:
        s = set(xs)
        add("set_len", ints(xs), len(s))
        add("set_clear", ints(xs), "")
        for item in [-1, 0, 4]:
            add("set_add", ints(xs), item, ints(sorted(s | {item})))
            add("set_discard", ints(xs), item, ints(sorted(s - {item})))
            add("set_contains", ints(xs), item, "true" if item in s else "false")
            if item in s:
                add("set_remove", ints(xs), item, ints(sorted(s - {item})))
            else:
                add("set_remove", ints(xs), item, "KeyError")
    for a, b in [
        ([], []),
        ([1, 2], [2, 3]),
        ([1, 2, 3], [3, 2, 1]),
        ([1], [2]),
        ([-2, 0, 7], [7, -2, 4]),
    ]:
        sa, sb = set(a), set(b)
        add("set_union", ints(a), ints(b), ints(sorted(sa | sb)))
        add("set_intersection", ints(a), ints(b), ints(sorted(sa & sb)))
        add("set_difference", ints(a), ints(b), ints(sorted(sa - sb)))
        add("set_symmetric_difference", ints(a), ints(b), ints(sorted(sa ^ sb)))
    add("set_unhashable", "1,2", "TypeError: unhashable type")

    # ---- str -------------------------------------------------------------
    texts = ["", "abc", "h\u00e9llo", "\u65e5\u672c\u8a9e", "a\u00e9\u65e5b", "banana"]
    for text in texts:
        add("str_len", text, len(text))
        for idx in [-7, -1, 0, 1, 3, 7]:
            try:
                add("str_index", text, idx, text[idx])
            except IndexError:
                add("str_index", text, idx, "IndexError")
        for start, stop in [(None, None), (0, 2), (1, 3), (-2, None), (None, -1), (-10, 10)]:
            for step in [1, 2, -1, -2, 0]:
                add(
                    "str_slice",
                    text,
                    bound(start),
                    bound(stop),
                    step,
                    outcome(lambda: text[start:stop:step]),
                )
        for needle in ["", "a", "an", "\u00e9", "\u65e5", "zz"]:
            for start, stop in [(None, None), (0, 3), (1, None), (-3, None), (2, 1)]:
                lo = 0 if start is None else start
                hi = len(text) if stop is None else stop
                add("str_find", text, needle, bound(start), bound(stop), text.find(needle, lo, hi))
    for text, sep in [
        ("", "x"),
        ("abc", "b"),
        ("aXbXc", "X"),
        ("xx", "x"),
        ("banana", "an"),
        ("h\u00e9llo", "\u00e9"),
        ("a\u00e9\u65e5b", "\u00e9"),
        ("abc", ""),
    ]:
        add("str_split", text, sep, outcome(lambda: "|".join(text.split(sep))))
    for sep, parts in [
        ("-", ["a", "b", "c"]),
        ("", ["a", "b"]),
        (",", []),
        (",", [""]),
        ("X", ["", ""]),
        ("-", ["a"]),
        ("-", ["a", ""]),
    ]:
        add("str_join", sep, show_parts(parts), sep.join(parts))
    # format: positional and automatic fields, conversions and a width spec
    templates = [
        ("{0} {1}", "i:7", "s:ab"),
        ("{} then {}", "i:7", "s:ab"),
        ("{1}-{0}", "i:7", "s:ab"),
        ("{{literal}}", "i:7", "s:ab"),
        ("{0!r}", "s:ab", "i:1"),
        ("{0!s}", "s:ab", "i:1"),
        ("{0:>5}", "i:42", "i:1"),
        ("{0:<5}|", "s:ab", "i:1"),
        ("{0:*^7}", "s:ab", "i:1"),
        ("{1:d}", "i:7", "i:8"),
        ("{0}", "f:1.5", "i:1"),
    ]
    args = {
        "i:7": 7,
        "s:ab": "ab",
        "i:1": 1,
        "i:42": 42,
        "i:8": 8,
        "f:1.5": 1.5,
    }
    for template, a0, a1 in templates:
        add("str_format", template, a0, a1, outcome(lambda: template.format(args[a0], args[a1])))
    add("str_format_missing", "{2}", "i:1", "i:2", "IndexError")
    add("str_format_bad_spec", "{0:q}", "i:1", "i:2", "ValueError")

    # ---- bytes -----------------------------------------------------------
    for data in ["", "abc", "banana", "aXbXc"]:
        b = data.encode()
        add("bytes_len", data, len(b))
        for idx in [-7, -1, 0, 1, 5, 7]:
            try:
                add("bytes_index", data, idx, b[idx])
            except IndexError:
                add("bytes_index", data, idx, "IndexError")
        for start, stop in [(None, None), (0, 2), (1, 3), (-2, None), (None, -1), (-10, 10)]:
            for step in [1, 2, -1, -2, 0]:
                add(
                    "bytes_slice",
                    data,
                    bound(start),
                    bound(stop),
                    step,
                    outcome(lambda: b[start:stop:step].decode("ascii")),
                )
        for needle in ["", "a", "an", "X", "zz"]:
            for start, stop in [(None, None), (0, 3), (1, None), (-3, None), (2, 1)]:
                lo = 0 if start is None else start
                hi = len(b) if stop is None else stop
                add("bytes_find", data, needle, bound(start), bound(stop), b.find(needle.encode(), lo, hi))
    for data, sep in [("", "x"), ("abc", "b"), ("aXbXc", "X"), ("xx", "x"), ("banana", "an"), ("abc", "")]:
        b = data.encode()
        s = sep.encode()
        add("bytes_split", data, sep, outcome(lambda: b"|".join(b.split(s)).decode("ascii")))
    for sep, parts in [("-", ["a", "b", "c"]), (",", []), (",", [""]), ("X", ["", ""]), ("-", ["a"])]:
        add(
            "bytes_join",
            sep,
            show_parts(parts),
            sep.encode().join(p.encode() for p in parts).decode("ascii"),
        )

    # ---- type ------------------------------------------------------------
    type_values = [
        ("int", 7, "int"),
        ("float", 1.5, "float"),
        ("str", "x", "str"),
        ("bytes", b"x", "bytes"),
        ("bool", True, "bool"),
        ("none", None, "NoneType"),
        ("tuple", (), "tuple"),
        ("list", [], "list"),
        ("dict", {}, "dict"),
        ("set", set(), "set"),
        ("function", lambda: 0, "function"),
    ]
    for tag, value, expected in type_values:
        add("type_name", tag, expected)

    header = [
        "# The object operations' differential fixture.",
        "#",
        "# Reference: CPython %s (the pin); generated by CPython %s."
        % (PIN, sys.version.split()[0]),
        "# Regenerate with tools/gen_objects_goldens.py. Each row is",
        "#   <op> TAB <arg>... TAB <expected>",
        "# and <expected> is what the same expression produces under CPython.",
        "# Int lists are comma-joined; tagged scalars are i:/f:/s:/t:/n:.",
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(header + rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
