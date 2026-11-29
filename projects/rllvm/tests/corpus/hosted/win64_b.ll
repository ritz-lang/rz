; The Win64 call ABI (DESIGN.md "UEFI"), callee side: each function is
; win64cc in an ELF module, so the pair links and runs on Linux. win64_a
; calls these and prints what comes back.
target triple = "x86_64-unknown-linux-gnu"

%Pair = type { i32, i32 }
%Mixed = type { i64, double }
%Three = type { i64, i64, i64 }
%Four = type { i64, i64, i64, i64 }
%D3 = type { double, double, double }

declare void @rt_hex(i64)
declare win64cc i64 @a_back(i64, i64, i64, i64, i64, i64)

; Positions 0-3 in rcx, rdx, r8, r9; 4 and 5 on the stack above the shadow.
define win64cc i64 @w_six(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e, i32 %f) {
entry:
  %b3 = mul i64 %b, 3
  %c5 = mul i64 %c, 5
  %d7 = mul i64 %d, 7
  %e11 = mul i64 %e, 11
  %fx = sext i32 %f to i64
  %f13 = mul i64 %fx, 13
  %s1 = add i64 %a, %b3
  %s2 = add i64 %s1, %c5
  %s3 = add i64 %s2, %d7
  %s4 = add i64 %s3, %e11
  %s5 = add i64 %s4, %f13
  ret i64 %s5
}

; cl, xmm1, r8d and r9d (the pair's two fields), then three stack slots.
define win64cc %Mixed @w_mixed(i8 %a, double %b, %Pair %c, float %d, i64 %e, double %f) {
entry:
  %ax = zext i8 %a to i64
  %c0 = extractvalue %Pair %c, 0
  %c1 = extractvalue %Pair %c, 1
  %c0x = zext i32 %c0 to i64
  %c1x = zext i32 %c1 to i64
  %c0s = shl i64 %c0x, 8
  %c1s = shl i64 %c1x, 20
  %es = shl i64 %e, 32
  %i1 = or i64 %ax, %c0s
  %i2 = or i64 %i1, %c1s
  %i3 = or i64 %i2, %es
  %dd = fpext float %d to double
  %d2 = fmul double %dd, 2.0
  %f4 = fmul double %f, 4.0
  %x1 = fadd double %b, %d2
  %x2 = fadd double %x1, %f4
  %r1 = insertvalue %Mixed undef, i64 %i3, 0
  %r2 = insertvalue %Mixed %r1, double %x2, 1
  ret %Mixed %r2
}

; rax, rdx, rcx.
define win64cc %Three @w_three(i64 %x) {
entry:
  %a = add i64 %x, 1
  %b = add i64 %x, 2
  %c = add i64 %x, 3
  %r1 = insertvalue %Three undef, i64 %a, 0
  %r2 = insertvalue %Three %r1, i64 %b, 1
  %r3 = insertvalue %Three %r2, i64 %c, 2
  ret %Three %r3
}

; Demoted: the hidden pointer in rcx shifts x to rdx and y to r8.
define win64cc %Four @w_four(i64 %x, i64 %y) {
entry:
  %s = add i64 %x, %y
  %p = mul i64 %x, %y
  %r1 = insertvalue %Four undef, i64 %x, 0
  %r2 = insertvalue %Four %r1, i64 %y, 1
  %r3 = insertvalue %Four %r2, i64 %s, 2
  %r4 = insertvalue %Four %r3, i64 %p, 3
  ret %Four %r4
}

; xmm0, xmm1, then st0.
define win64cc %D3 @w_d3(double %x) {
entry:
  %b = fmul double %x, 2.0
  %c = fmul double %x, 3.0
  %r1 = insertvalue %D3 undef, double %x, 0
  %r2 = insertvalue %D3 %r1, double %b, 1
  %r3 = insertvalue %D3 %r2, double %c, 2
  ret %D3 %r3
}

; A SysV callee may clobber rsi, rdi and xmm6-15, all of which this
; function's Win64 caller expects preserved.
define win64cc i64 @w_print(i64 %x) {
entry:
  call void @rt_hex(i64 %x)
  %r = mul i64 %x, 2
  ret i64 %r
}

; Calls back into win64_a through the Win64 ABI.
define win64cc i64 @w_callback(i64 %x) {
entry:
  %b = add i64 %x, 1
  %c = add i64 %x, 2
  %d = add i64 %x, 3
  %e = add i64 %x, 4
  %f = add i64 %x, 5
  %r = call win64cc i64 @a_back(i64 %x, i64 %b, i64 %c, i64 %d, i64 %e, i64 %f)
  ret i64 %r
}
