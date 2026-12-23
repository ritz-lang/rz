

@LEVELS
def test_a_header_that_keeps_a_double_copies_it_each_trip(rllvm_bin, tmp_path, level):
    """A double phi lives in a slot the header fills, so the jump goes there."""
    text = HEAD + PRINTF + """
define i64 @f(i64 %n) noinline {
entry:
  br label %head
head:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %d = phi double [ 1.5, %entry ], [ %d1, %body ]
  %in = icmp slt i64 %i, %n
  br i1 %in, label %body, label %out
body:
  %d1 = fadd double %d, %d
  %i1 = add i64 %i, 1
  br label %head
out:
  %r = fptosi double %d to i64
  ret i64 %r
}
""" + main_of("@f(i64 0)", "@f(i64 1)", "@f(i64 5)")
    same_as_clang(rllvm_bin, tmp_path, "double", text, level)


@LEVELS
def test_an_exit_past_the_next_block_is_jumped_to(rllvm_bin, tmp_path, level):
    text = HEAD + PRINTF + """
define i64 @f(i64 %n, i64 %k) noinline {
entry:
  br label %head
head:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %in = icmp slt i64 %i, %n
  br i1 %in, label %body, label %out
body:
  store volatile i64 %i, ptr @seen
  %i1 = add i64 %i, 1
  br label %head
odd:
  store volatile i64 55, ptr @seen
  br label %last
out:
  %o = and i64 %k, 1
  %z = icmp eq i64 %o, 0
  br i1 %z, label %last, label %odd
last:
  %s = load volatile i64, ptr @seen
  ret i64 %s
}
@seen = global i64 0
""" + main_of("@f(i64 3, i64 2)", "@f(i64 3, i64 1)", "@f(i64 9, i64 0)")
    same_as_clang(rllvm_bin, tmp_path, "past", text, level)


# Two parts of one or, each read once, that are not one rotate.
NOT_ROTATES = {
    "values": ("shl i64 %x, 8", "lshr i64 %y, 56"),
    "amounts": ("shl i64 %x, 8", "lshr i64 %x, 55"),
    "both-left": ("shl i64 %x, 8", "shl i64 %x, 56"),
    "signed": ("shl i64 %x, 8", "ashr i64 %x, 56"),
}


@pytest.mark.parametrize("parts", NOT_ROTATES)
def test_a_pair_that_is_not_a_rotate(rllvm_bin, tmp_path, parts):
    left, right = NOT_ROTATES[parts]
    text = HEAD + PRINTF + f"""
define i64 @f(i64 %x, i64 %y) noinline {{
entry:
  %a = {left}
  %b = {right}
  %r = or i64 %a, %b
  ret i64 %r
}}
""" + main_of("@f(i64 -7046029254386353131, i64 -2)", "@f(i64 81985529216486895, i64 -9223372036854775807)")
    same_as_clang(rllvm_bin, tmp_path, parts, text)


# Where the last `and` or `or` did not set the flags the branch needs.
STALE = {
    # A block two paths reach: %q comes from the one that did no `and`.
    "label": """
  %c = icmp ult i64 %y, 100
  br i1 %c, label %mask, label %other
other:
  %q = mul i64 %y, %x
  br label %join
mask:
  %m = and i64 %x, 12
  br label %join
join:
  %p = phi i64 [ %q, %other ], [ %m, %mask ]
  %z = icmp eq i64 %p, 0""",
    # The difference sets the flags after the `and`.
    "between": """
  %p = and i64 %x, 12
  %d = sub i64 %y, %x
  store volatile i64 %d, ptr @seen
  %z = icmp eq i64 %p, 0""",
    # Another register is the one compared.
    "register": """
  %m = and i64 %x, 12
  store volatile i64 %y, ptr @seen
  %p = or i64 %m, 1
  %z = icmp eq i64 %y, 0""",
    # The low half is zero, the whole is not.
    "width": """
  %p = and i64 %x, -16
  %t = trunc i64 %p to i32
  %z = icmp eq i32 %t, 0""",
}


@pytest.mark.parametrize("level", ["-O0", "-O1", "-O2"])
@pytest.mark.parametrize("why", STALE)
def test_flags_that_say_something_else_are_not_used(rllvm_bin, tmp_path, why, level):
    text = HEAD + PRINTF + f"""
@seen = global i64 0
define i64 @f(i64 %x, i64 %y) noinline {{
entry:{STALE[why]}
  br i1 %z, label %none, label %some
none:
  ret i64 -1
some:
  ret i64 %p
}}
""" + main_of("@f(i64 4, i64 4)", "@f(i64 3, i64 9)", "@f(i64 0, i64 700)", "@f(i64 7, i64 0)",
              "@f(i64 4294967296, i64 1)", "@f(i64 5, i64 300)", "@f(i64 4, i64 700)", "@f(i64 3, i64 3)")
    same_as_clang(rllvm_bin, tmp_path, why, text, level)


# A sum beside a bound that is not the sum's own.
OTHER_BOUNDS = {
    "step": ("add i64 %x, 3", "sgt i64 %x, 9223372036854775802"),
    "value": ("add i64 %y, 5", "sgt i64 %x, 9223372036854775802"),
    "direction": ("add i64 %x, -9223372036854775806", "sgt i64 %x, -3"),
    "down": ("add i64 %x, 9223372036854775805", "slt i64 %x, -3"),
}


@pytest.mark.parametrize("bound", OTHER_BOUNDS)
def test_a_bound_of_another_sum_is_compared_as_it_is(rllvm_bin, tmp_path, bound):
    add, cmp = OTHER_BOUNDS[bound]
    text = HEAD + PRINTF + f"""
define i64 @f(i64 %x, i64 %y) noinline {{
entry:
  %s = {add}
  %z = icmp {cmp}
  br i1 %z, label %past, label %in
past:
  ret i64 %x
in:
  ret i64 %s
}}
""" + main_of(*[f"@f(i64 {x}, i64 {y})" for x in (0, 1, -1, -2, -3, -4, 9223372036854775807, 9223372036854775802,
                                                 9223372036854775803, 9223372036854775804, -9223372036854775808)
                for y in (0, 9223372036854775806)])
    same_as_clang(rllvm_bin, tmp_path, bound, text)
