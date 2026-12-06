; Twins the size pass must not fold: the bodies match and only the ABI differs.
; @win is @sysv with win64cc. The 5th SysV argument is a register (5) and the
; 5th Win64 argument is on the stack (50). Folding @win into @sysv returns
; 35 from that pair instead of 55, and main's exit status moves by 20.
; byval, sret, byval align, a byval operand and target-features are the
; same kind of twin. main returns 140 when every one is honored.
target triple = "x86_64-unknown-linux-gnu"

%Pair = type { i64, i64 }

@box = global i64 11

define internal i64 @sysv(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e) noinline {
entry:
  ret i64 %e
}

define internal win64cc i64 @win(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e) noinline {
entry:
  ret i64 %e
}

define internal i64 @plain_p(ptr %p) noinline {
entry:
  %v = load i64, ptr %p
  store i64 0, ptr %p
  ret i64 %v
}

define internal i64 @byval_p(ptr byval(i64) align 8 %p) noinline {
entry:
  %v = load i64, ptr %p
  store i64 0, ptr %p
  ret i64 %v
}

define internal i64 @align8(ptr byval(i64) align 8 %p) noinline {
entry:
  %v = load i64, ptr %p
  ret i64 %v
}

define internal i64 @align32(ptr byval(i64) align 32 %p) noinline {
entry:
  %v = load i64, ptr %p
  ret i64 %v
}

define internal i64 @via8() noinline {
entry:
  %r = call i64 @align8(ptr byval(i64) align 8 @box)
  ret i64 %r
}

define internal i64 @via32() noinline {
entry:
  %r = call i64 @align8(ptr byval(i64) align 32 @box)
  ret i64 %r
}

define internal void @plain_fill(ptr %r, i64 %x) noinline {
entry:
  %p1 = getelementptr %Pair, ptr %r, i64 0, i32 1
  store i64 %x, ptr %r
  %y = add i64 %x, 1
  store i64 %y, ptr %p1
  ret void
}

define internal void @sret_fill(ptr sret(%Pair) %r, i64 %x) noinline {
entry:
  %p1 = getelementptr %Pair, ptr %r, i64 0, i32 1
  store i64 %x, ptr %r
  %y = add i64 %x, 1
  store i64 %y, ptr %p1
  ret void
}

define internal i64 @feat_a() noinline {
entry:
  ret i64 3
}

define internal i64 @feat_b() noinline "target-features"="+aes" {
entry:
  ret i64 3
}

define i32 @main() {
entry:
  %a = call i64 @sysv(i64 1, i64 2, i64 3, i64 4, i64 5)
  %b = call win64cc i64 @win(i64 10, i64 20, i64 30, i64 40, i64 50)
  %sum = add i64 %a, %b
  %bp = call i64 @byval_p(ptr byval(i64) align 8 @box)
  %left = load i64, ptr @box
  %v8 = call i64 @via8()
  %v32 = call i64 @via32()
  %a32 = call i64 @align32(ptr byval(i64) align 32 @box)
  %mem = alloca %Pair
  call void @sret_fill(ptr sret(%Pair) %mem, i64 8)
  %field = load i64, ptr %mem
  %mem2 = alloca %Pair
  call void @plain_fill(ptr %mem2, i64 4)
  %pf = getelementptr %Pair, ptr %mem2, i64 0, i32 1
  %pfield = load i64, ptr %pf
  %fa = call i64 @feat_a()
  %fb = call i64 @feat_b()
  %pl = call i64 @plain_p(ptr @box)
  %acc = add i64 %sum, %bp
  %acc2 = add i64 %acc, %left
  %acc3 = add i64 %acc2, %v8
  %acc4 = add i64 %acc3, %v32
  %acc5 = add i64 %acc4, %a32
  %acc6 = add i64 %acc5, %field
  %acc7 = add i64 %acc6, %pfield
  %acc8 = add i64 %acc7, %fa
  %acc9 = add i64 %acc8, %fb
  %acc10 = add i64 %acc9, %pl
  %t = trunc i64 %acc10 to i32
  ret i32 %t
}
