target triple = "x86_64-unknown-linux-gnu"

@fmt = private constant [6 x i8] c"%lld\0A\00"
@anchor = global ptr @kept

define internal i64 @twin_a(i64 %n) noinline {
entry:
  %a = mul i64 %n, 3
  %b = mul i64 %a, 5
  %c = mul i64 %b, 7
  %d = mul i64 %c, 9
  %e = mul i64 %d, 11
  %f = add i64 %e, %n
  %g = mul i64 %f, 13
  %h = mul i64 %g, 15
  %i = mul i64 %h, 17
  %j = mul i64 %i, 19
  %k = mul i64 %j, 21
  %l = mul i64 %k, 23
  %m = mul i64 %l, 25
  %o = mul i64 %m, 27
  %p = mul i64 %o, 29
  %q = add i64 %p, 1
  %r = mul i64 %q, 31
  %s = mul i64 %r, 33
  ret i64 %s
}

define internal i64 @twin_b(i64 %n) noinline {
entry:
  %a = mul i64 %n, 3
  %b = mul i64 %a, 5
  %c = mul i64 %b, 7
  %d = mul i64 %c, 9
  %e = mul i64 %d, 11
  %f = add i64 %e, %n
  %g = mul i64 %f, 13
  %h = mul i64 %g, 15
  %i = mul i64 %h, 17
  %j = mul i64 %i, 19
  %k = mul i64 %j, 21
  %l = mul i64 %k, 23
  %m = mul i64 %l, 25
  %o = mul i64 %m, 27
  %p = mul i64 %o, 29
  %q = add i64 %p, 1
  %r = mul i64 %q, 31
  %s = mul i64 %r, 33
  ret i64 %s
}

define internal i64 @near(i64 %n) noinline {
entry:
  %a = mul i64 %n, 3
  %b = mul i64 %a, 5
  %c = mul i64 %b, 7
  %d = mul i64 %c, 9
  %e = mul i64 %d, 11
  %f = add i64 %e, %n
  %g = mul i64 %f, 13
  %h = mul i64 %g, 15
  %i = mul i64 %h, 17
  %j = mul i64 %i, 19
  %k = mul i64 %j, 21
  %l = mul i64 %k, 23
  %m = mul i64 %l, 25
  %o = mul i64 %m, 27
  %p = mul i64 %o, 29
  %q = add i64 %p, 1
  %r = mul i64 %q, 31
  %s = mul i64 %r, 35
  ret i64 %s
}

define internal i64 @unused(i64 %n) noinline {
entry:
  %a = mul i64 %n, 3
  %b = mul i64 %a, 5
  %c = mul i64 %b, 7
  %d = mul i64 %c, 9
  %e = mul i64 %d, 11
  %f = add i64 %e, %n
  %g = mul i64 %f, 13
  %h = mul i64 %g, 15
  %i = mul i64 %h, 17
  %j = mul i64 %i, 19
  %k = mul i64 %j, 21
  %l = mul i64 %k, 23
  %m = mul i64 %l, 25
  %o = mul i64 %m, 27
  %p = mul i64 %o, 29
  %q = add i64 %p, 1
  %r = mul i64 %q, 31
  %s = mul i64 %r, 37
  ret i64 %s
}

define internal i64 @kept(i64 %n) noinline {
entry:
  %a = mul i64 %n, 3
  %b = mul i64 %a, 5
  %c = mul i64 %b, 7
  %d = mul i64 %c, 9
  %e = mul i64 %d, 11
  %f = add i64 %e, %n
  %g = mul i64 %f, 13
  %h = mul i64 %g, 15
  %i = mul i64 %h, 17
  %j = mul i64 %i, 19
  %k = mul i64 %j, 21
  %l = mul i64 %k, 23
  %m = mul i64 %l, 25
  %o = mul i64 %m, 27
  %p = mul i64 %o, 29
  %q = add i64 %p, 1
  %r = mul i64 %q, 31
  %s = mul i64 %r, 39
  ret i64 %s
}

define i64 @mix(i64 %n) {
entry:
  %a = call i64 @twin_a(i64 %n)
  %b = call i64 @twin_b(i64 %n)
  %c = call i64 @near(i64 %n)
  %s1 = add i64 %a, %b
  %s2 = add i64 %s1, %c
  ret i64 %s2
}

declare i32 @printf(ptr, ...)

define i32 @main() {
entry:
  %r = call i64 @mix(i64 2)
  %w = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
