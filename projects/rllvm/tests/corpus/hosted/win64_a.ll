; The Win64 call ABI (DESIGN.md "UEFI"), caller side: main calls win64_b's
; win64cc functions and prints every value that comes back. It keeps ten
; integers and twelve doubles live across Win64 calls, which clang -O2
; holds in rsi, rdi and xmm6-15: the callee must preserve them.
target triple = "x86_64-unknown-linux-gnu"

%Pair = type { i32, i32 }
%Mixed = type { i64, double }
%Three = type { i64, i64, i64 }
%Four = type { i64, i64, i64, i64 }
%D3 = type { double, double, double }

@ints = global [10 x i64] [i64 1, i64 2, i64 3, i64 4, i64 5, i64 6, i64 7, i64 8, i64 9, i64 10]
; 1.0 to 12.0 as bit patterns: a float constant in data is outside the subset.
@dbls = global [12 x i64] [i64 4607182418800017408, i64 4611686018427387904, i64 4613937818241073152, i64 4616189618054758400, i64 4617315517961601024, i64 4618441417868443648, i64 4619567317775286272, i64 4620693217682128896, i64 4621256167635550208, i64 4621819117588971520, i64 4622382067542392832, i64 4622945017495814144]

declare void @rt_hex(i64)
declare win64cc i64 @w_six(i64, i64, i64, i64, i64, i32)
declare win64cc %Mixed @w_mixed(i8, double, %Pair, float, i64, double)
declare win64cc %Three @w_three(i64)
declare win64cc %Four @w_four(i64, i64)
declare win64cc %D3 @w_d3(double)
declare win64cc i64 @w_print(i64)
declare win64cc i64 @w_callback(i64)

; Called back from win64_b through the Win64 ABI.
define win64cc i64 @a_back(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e, i64 %f) {
entry:
  %b2 = mul i64 %b, 2
  %c3 = mul i64 %c, 3
  %d4 = mul i64 %d, 4
  %e5 = mul i64 %e, 5
  %f6 = mul i64 %f, 6
  %s1 = add i64 %a, %b2
  %s2 = add i64 %s1, %c3
  %s3 = add i64 %s2, %d4
  %s4 = add i64 %s3, %e5
  %s5 = add i64 %s4, %f6
  ret i64 %s5
}

define void @hexd(double %x) {
entry:
  %b = bitcast double %x to i64
  call void @rt_hex(i64 %b)
  ret void
}

define i32 @main() {
entry:
  %six = call win64cc i64 @w_six(i64 1, i64 2, i64 3, i64 4, i64 5, i32 -6)
  call void @rt_hex(i64 %six)
  %mx = call win64cc %Mixed @w_mixed(i8 171, double 1.5, %Pair { i32 205, i32 239 }, float 2.5, i64 7, double 0.25)
  %mx0 = extractvalue %Mixed %mx, 0
  %mx1 = extractvalue %Mixed %mx, 1
  call void @rt_hex(i64 %mx0)
  call void @hexd(double %mx1)
  %t = call win64cc %Three @w_three(i64 100)
  %t0 = extractvalue %Three %t, 0
  %t1 = extractvalue %Three %t, 1
  %t2 = extractvalue %Three %t, 2
  call void @rt_hex(i64 %t0)
  call void @rt_hex(i64 %t1)
  call void @rt_hex(i64 %t2)
  %f = call win64cc %Four @w_four(i64 6, i64 7)
  %f0 = extractvalue %Four %f, 0
  %f1 = extractvalue %Four %f, 1
  %f2 = extractvalue %Four %f, 2
  %f3 = extractvalue %Four %f, 3
  call void @rt_hex(i64 %f0)
  call void @rt_hex(i64 %f1)
  call void @rt_hex(i64 %f2)
  call void @rt_hex(i64 %f3)
  %d = call win64cc %D3 @w_d3(double 1.25)
  %d0 = extractvalue %D3 %d, 0
  %d1 = extractvalue %D3 %d, 1
  %d2 = extractvalue %D3 %d, 2
  call void @hexd(double %d0)
  call void @hexd(double %d1)
  call void @hexd(double %d2)
  %cb = call win64cc i64 @w_callback(i64 10)
  call void @rt_hex(i64 %cb)
  %ip0 = getelementptr [10 x i64], ptr @ints, i64 0, i64 0
  %i0 = load volatile i64, ptr %ip0
  %ip1 = getelementptr [10 x i64], ptr @ints, i64 0, i64 1
  %i1 = load volatile i64, ptr %ip1
  %ip2 = getelementptr [10 x i64], ptr @ints, i64 0, i64 2
  %i2 = load volatile i64, ptr %ip2
  %ip3 = getelementptr [10 x i64], ptr @ints, i64 0, i64 3
  %i3 = load volatile i64, ptr %ip3
  %ip4 = getelementptr [10 x i64], ptr @ints, i64 0, i64 4
  %i4 = load volatile i64, ptr %ip4
  %ip5 = getelementptr [10 x i64], ptr @ints, i64 0, i64 5
  %i5 = load volatile i64, ptr %ip5
  %ip6 = getelementptr [10 x i64], ptr @ints, i64 0, i64 6
  %i6 = load volatile i64, ptr %ip6
  %ip7 = getelementptr [10 x i64], ptr @ints, i64 0, i64 7
  %i7 = load volatile i64, ptr %ip7
  %ip8 = getelementptr [10 x i64], ptr @ints, i64 0, i64 8
  %i8 = load volatile i64, ptr %ip8
  %ip9 = getelementptr [10 x i64], ptr @ints, i64 0, i64 9
  %i9 = load volatile i64, ptr %ip9
  %dp0 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 0
  %v0 = load volatile double, ptr %dp0
  %dp1 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 1
  %v1 = load volatile double, ptr %dp1
  %dp2 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 2
  %v2 = load volatile double, ptr %dp2
  %dp3 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 3
  %v3 = load volatile double, ptr %dp3
  %dp4 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 4
  %v4 = load volatile double, ptr %dp4
  %dp5 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 5
  %v5 = load volatile double, ptr %dp5
  %dp6 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 6
  %v6 = load volatile double, ptr %dp6
  %dp7 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 7
  %v7 = load volatile double, ptr %dp7
  %dp8 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 8
  %v8 = load volatile double, ptr %dp8
  %dp9 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 9
  %v9 = load volatile double, ptr %dp9
  %dp10 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 10
  %v10 = load volatile double, ptr %dp10
  %dp11 = getelementptr [12 x i64], ptr @dbls, i64 0, i64 11
  %v11 = load volatile double, ptr %dp11
  %pr = call win64cc i64 @w_print(i64 3)
  %pr2 = call win64cc i64 @w_print(i64 %pr)
  %prd = sitofp i64 %pr2 to double
  %ix0 = xor i64 %i0, %pr2
  %im0 = mul i64 %pr2, 3
  %is0 = add i64 %im0, %ix0
  %ix1 = xor i64 %i1, %pr2
  %im1 = mul i64 %is0, 3
  %is1 = add i64 %im1, %ix1
  %ix2 = xor i64 %i2, %pr2
  %im2 = mul i64 %is1, 3
  %is2 = add i64 %im2, %ix2
  %ix3 = xor i64 %i3, %pr2
  %im3 = mul i64 %is2, 3
  %is3 = add i64 %im3, %ix3
  %ix4 = xor i64 %i4, %pr2
  %im4 = mul i64 %is3, 3
  %is4 = add i64 %im4, %ix4
  %ix5 = xor i64 %i5, %pr2
  %im5 = mul i64 %is4, 3
  %is5 = add i64 %im5, %ix5
  %ix6 = xor i64 %i6, %pr2
  %im6 = mul i64 %is5, 3
  %is6 = add i64 %im6, %ix6
  %ix7 = xor i64 %i7, %pr2
  %im7 = mul i64 %is6, 3
  %is7 = add i64 %im7, %ix7
  %ix8 = xor i64 %i8, %pr2
  %im8 = mul i64 %is7, 3
  %is8 = add i64 %im8, %ix8
  %ix9 = xor i64 %i9, %pr2
  %im9 = mul i64 %is8, 3
  %is9 = add i64 %im9, %ix9
  call void @rt_hex(i64 %is9)
  %dw0 = fmul double %v0, %prd
  %dm0 = fmul double 0.0, 0.5
  %ds0 = fadd double %dm0, %dw0
  %dw1 = fmul double %v1, %prd
  %dm1 = fmul double %ds0, 0.5
  %ds1 = fadd double %dm1, %dw1
  %dw2 = fmul double %v2, %prd
  %dm2 = fmul double %ds1, 0.5
  %ds2 = fadd double %dm2, %dw2
  %dw3 = fmul double %v3, %prd
  %dm3 = fmul double %ds2, 0.5
  %ds3 = fadd double %dm3, %dw3
  %dw4 = fmul double %v4, %prd
  %dm4 = fmul double %ds3, 0.5
  %ds4 = fadd double %dm4, %dw4
  %dw5 = fmul double %v5, %prd
  %dm5 = fmul double %ds4, 0.5
  %ds5 = fadd double %dm5, %dw5
  %dw6 = fmul double %v6, %prd
  %dm6 = fmul double %ds5, 0.5
  %ds6 = fadd double %dm6, %dw6
  %dw7 = fmul double %v7, %prd
  %dm7 = fmul double %ds6, 0.5
  %ds7 = fadd double %dm7, %dw7
  %dw8 = fmul double %v8, %prd
  %dm8 = fmul double %ds7, 0.5
  %ds8 = fadd double %dm8, %dw8
  %dw9 = fmul double %v9, %prd
  %dm9 = fmul double %ds8, 0.5
  %ds9 = fadd double %dm9, %dw9
  %dw10 = fmul double %v10, %prd
  %dm10 = fmul double %ds9, 0.5
  %ds10 = fadd double %dm10, %dw10
  %dw11 = fmul double %v11, %prd
  %dm11 = fmul double %ds10, 0.5
  %ds11 = fadd double %dm11, %dw11
  call void @hexd(double %ds11)
  ret i32 0
}
