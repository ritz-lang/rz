"""The optimizer names the values and blocks it adds, and the input may have
used any name already: the two never clash."""

from __future__ import annotations

import pytest

from test_leaf import main_of
from test_regs import HEAD, PRINTF, same_as_clang

LEVELS = pytest.mark.parametrize("level", ["-O1", "-O2", "-Os"])
COUNT = 300     # blocks, past every number the optimizer reaches in these modules


# A product by 3 or 4 becomes a new value, ahead of a read of `%NAME`.
CLASHES = {
    "value": """
define i64 @f(i64 %a, i64 %b) noinline {
entry:
  %p = mul i64 %a, 3
  %q = mul i64 %a, 4
  %NAME = add i64 %a, 1
  %s = mul i64 %NAME, 7
  %t = mul i64 %s, 7
  ret i64 %t
}
""",
    "parameter": """
define i64 @f(i64 %NAME, i64 %a) noinline {
entry:
  %p = mul i64 %a, 3
  %q = mul i64 %p, %NAME
  ret i64 %q
}
""",
}


@LEVELS
@pytest.mark.parametrize("clash", CLASHES)
@pytest.mark.parametrize("prefix", ["o", "oo", '"o'])
def test_a_new_value_never_takes_a_name_of_the_input(rllvm_bin, tmp_path, prefix, clash, level):
    """One module for each number the optimizer may pick."""
    end = '"' if prefix.startswith('"') else ""
    for n in range(24):
        text = HEAD + PRINTF + CLASHES[clash].replace("NAME", f"{prefix}{n}{end}") + main_of("@f(i64 3, i64 5)")
        same_as_clang(rllvm_bin, tmp_path, f"clash{n}", text, level)


@LEVELS
@pytest.mark.parametrize("prefix", ["b", "o", "oo"])
def test_a_new_block_never_takes_a_name_of_the_input(rllvm_bin, tmp_path, prefix, level):
    """Every block calls a function that is inlined with blocks of its own."""
    blocks = []
    for k in range(COUNT):
        after = f"{prefix}{k + 1}" if k + 1 < COUNT else "done"
        blocks.append(f"""{prefix}{k}:
  %v{k} = call i64 @step(i64 {f'%v{k - 1}' if k else '%x'})
  %c{k} = icmp eq i64 %v{k}, {k}
  br i1 %c{k}, label %early, label %{after}""")
    text = HEAD + PRINTF + """
@seen = global i64 0
define internal i64 @step(i64 %x) alwaysinline {
entry:
  %odd = and i64 %x, 1
  %c = icmp eq i64 %odd, 0
  br i1 %c, label %half, label %triple
half:
  store volatile i64 %x, ptr @seen
  %h = lshr i64 %x, 1
  ret i64 %h
triple:
  %t = mul i64 %x, 3
  %u = add i64 %t, 1
  ret i64 %u
}
define i64 @f(i64 %x) noinline {
entry:
  br label %""" + f"{prefix}0\n" + "\n".join(blocks) + f"""
early:
  ret i64 -1
done:
  ret i64 %v{COUNT - 1}
}}
"""
    same_as_clang(rllvm_bin, tmp_path, "blocks", text + main_of("@f(i64 27)", "@f(i64 1000003)"), level)
