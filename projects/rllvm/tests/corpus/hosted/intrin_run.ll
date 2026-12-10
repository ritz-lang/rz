; ModuleID = 'ritz1_output'
target triple = "x86_64-unknown-linux-gnu"

%Span$u8 = type {ptr, i64}
%StrView = type {ptr, i64}




@ROUND_F64 = internal constant [12 x i64] [i64 0, i64 -9223372036854775808, i64 4600877379321698714, i64 -4622494657533077094, i64 4602678819172646912, i64 -4620693217682128896, i64 -4613937818241073152, i64 4612811918334230528, i64 -4382002437431492609, i64 9218868437227405312, i64 -4503599627370496, i64 -2251799813685248]
@ROUND_F32 = internal constant [12 x i32] [i32 0, i32 2147483648, i32 1053609165, i32 3201092813, i32 1056964608, i32 3204448256, i32 3217031168, i32 1075838976, i32 3405774847, i32 2139095040, i32 4286578688, i32 4290772992]
@SAT_F64 = internal constant [24 x i64] [i64 9221120237041090560, i64 9218868437227405312, i64 -4503599627370496, i64 -9223372036854775808, i64 -4584664420663164928, i64 -4584664420663164927, i64 4638637247447433216, i64 4638637247447433217, i64 -4548635623644200960, i64 -4548635623644200959, i64 4674736138332667904, i64 4674736138332667905, i64 -4476578029606273024, i64 -4476578029606273023, i64 4746794007244308480, i64 4746794007244308481, i64 -4332462841530417152, i64 -4332462841530417151, i64 4890909195324358656, i64 4890909195324358655, i64 4643176031446892544, i64 4679239875398991872, i64 4751297606873776128, i64 4895412794951729152]
@SAT_F32 = internal constant [20 x i32] [i32 2143289344, i32 2139095040, i32 4286578688, i32 2147483648, i32 3271557120, i32 3271557121, i32 1123942400, i32 1123942401, i32 3338665984, i32 3338665985, i32 1191181824, i32 1191181825, i32 3472883712, i32 3472883713, i32 1325400064, i32 1325400063, i32 1132396544, i32 1199570688, i32 1333788672, i32 1602224128]

define void @say__36f560f7(%StrView %s.arg) alignstack(16) "no-builtins" !dbg !6 {
entry:
  %.1 = alloca %StrView, !dbg !7
  store %StrView %s.arg, ptr %.1, !dbg !7
  %.2 = getelementptr %StrView, ptr %.1, i32 0, i32 0, !dbg !8
  %.3 = load ptr, ptr %.2, !dbg !8
  %.4 = getelementptr %StrView, ptr %.1, i32 0, i32 1, !dbg !8
  %.5 = load i64, ptr %.4, !dbg !8
  %.6 = call i64 @rt_write(ptr %.3, i64 %.5), !dbg !8
  ret void, !dbg !8
}

define void @put__36f560f7(i64 %v.arg) alignstack(16) "no-builtins" !dbg !9 {
entry:
  %.1 = alloca i64, !dbg !10
  store i64 %v.arg, ptr %.1, !dbg !10
  %.2 = load i64, ptr %.1, !dbg !11
  call void @rt_hex(i64 %.2), !dbg !11
  ret void, !dbg !11
}

define i8 @sadd8__36f560f7(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !12 {
entry:
  %.1 = alloca i8, !dbg !13
  %.2 = alloca i8, !dbg !13
  store i8 %a.arg, ptr %.1, !dbg !13
  store i8 %b.arg, ptr %.2, !dbg !13
  %.3 = load i8, ptr %.1, !dbg !14
  %.4 = sext i8 %.3 to i64
  %.5 = load i8, ptr %.2, !dbg !14
  %.6 = sext i8 %.5 to i64
  %.7 = trunc i64 %.4 to i8, !dbg !14
  %.8 = trunc i64 %.6 to i8, !dbg !14
  %.9 = call { i8, i1 } @llvm.sadd.with.overflow.i8(i8 %.7, i8 %.8), !dbg !14
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !14
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !14
  br i1 %.11, label %L0, label %L1, !dbg !14
L0:
  call void @__ritz_overflow_trap(ptr @.str.0, i64 46), !dbg !14
  unreachable, !dbg !14
L1:
  %.12 = sext i8 %.10 to i64, !dbg !14
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !14
}

define i8 @ssub8__36f560f7(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !15 {
entry:
  %.1 = alloca i8, !dbg !16
  %.2 = alloca i8, !dbg !16
  store i8 %a.arg, ptr %.1, !dbg !16
  store i8 %b.arg, ptr %.2, !dbg !16
  %.3 = load i8, ptr %.1, !dbg !17
  %.4 = sext i8 %.3 to i64
  %.5 = load i8, ptr %.2, !dbg !17
  %.6 = sext i8 %.5 to i64
  %.7 = trunc i64 %.4 to i8, !dbg !17
  %.8 = trunc i64 %.6 to i8, !dbg !17
  %.9 = call { i8, i1 } @llvm.ssub.with.overflow.i8(i8 %.7, i8 %.8), !dbg !17
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !17
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !17
  br i1 %.11, label %L0, label %L1, !dbg !17
L0:
  call void @__ritz_overflow_trap(ptr @.str.1, i64 46), !dbg !17
  unreachable, !dbg !17
L1:
  %.12 = sext i8 %.10 to i64, !dbg !17
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !17
}

define i8 @smul8__36f560f7(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !18 {
entry:
  %.1 = alloca i8, !dbg !19
  %.2 = alloca i8, !dbg !19
  store i8 %a.arg, ptr %.1, !dbg !19
  store i8 %b.arg, ptr %.2, !dbg !19
  %.3 = load i8, ptr %.1, !dbg !20
  %.4 = sext i8 %.3 to i64
  %.5 = load i8, ptr %.2, !dbg !20
  %.6 = sext i8 %.5 to i64
  %.7 = trunc i64 %.4 to i8, !dbg !20
  %.8 = trunc i64 %.6 to i8, !dbg !20
  %.9 = call { i8, i1 } @llvm.smul.with.overflow.i8(i8 %.7, i8 %.8), !dbg !20
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !20
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !20
  br i1 %.11, label %L0, label %L1, !dbg !20
L0:
  call void @__ritz_overflow_trap(ptr @.str.2, i64 46), !dbg !20
  unreachable, !dbg !20
L1:
  %.12 = sext i8 %.10 to i64, !dbg !20
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !20
}

define i8 @uadd8__36f560f7(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !21 {
entry:
  %.1 = alloca i8, !dbg !22
  %.2 = alloca i8, !dbg !22
  store i8 %a.arg, ptr %.1, !dbg !22
  store i8 %b.arg, ptr %.2, !dbg !22
  %.3 = load i8, ptr %.1, !dbg !23
  %.4 = zext i8 %.3 to i64
  %.5 = load i8, ptr %.2, !dbg !23
  %.6 = zext i8 %.5 to i64
  %.7 = trunc i64 %.4 to i8, !dbg !23
  %.8 = trunc i64 %.6 to i8, !dbg !23
  %.9 = call { i8, i1 } @llvm.uadd.with.overflow.i8(i8 %.7, i8 %.8), !dbg !23
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !23
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !23
  br i1 %.11, label %L0, label %L1, !dbg !23
L0:
  call void @__ritz_overflow_trap(ptr @.str.3, i64 46), !dbg !23
  unreachable, !dbg !23
L1:
  %.12 = zext i8 %.10 to i64, !dbg !23
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !23
}

define i8 @usub8__36f560f7(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !24 {
entry:
  %.1 = alloca i8, !dbg !25
  %.2 = alloca i8, !dbg !25
  store i8 %a.arg, ptr %.1, !dbg !25
  store i8 %b.arg, ptr %.2, !dbg !25
  %.3 = load i8, ptr %.1, !dbg !26
  %.4 = zext i8 %.3 to i64
  %.5 = load i8, ptr %.2, !dbg !26
  %.6 = zext i8 %.5 to i64
  %.7 = trunc i64 %.4 to i8, !dbg !26
  %.8 = trunc i64 %.6 to i8, !dbg !26
  %.9 = call { i8, i1 } @llvm.usub.with.overflow.i8(i8 %.7, i8 %.8), !dbg !26
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !26
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !26
  br i1 %.11, label %L0, label %L1, !dbg !26
L0:
  call void @__ritz_overflow_trap(ptr @.str.4, i64 46), !dbg !26
  unreachable, !dbg !26
L1:
  %.12 = zext i8 %.10 to i64, !dbg !26
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !26
}

define i8 @umul8__36f560f7(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !27 {
entry:
  %.1 = alloca i8, !dbg !28
  %.2 = alloca i8, !dbg !28
  store i8 %a.arg, ptr %.1, !dbg !28
  store i8 %b.arg, ptr %.2, !dbg !28
  %.3 = load i8, ptr %.1, !dbg !29
  %.4 = zext i8 %.3 to i64
  %.5 = load i8, ptr %.2, !dbg !29
  %.6 = zext i8 %.5 to i64
  %.7 = trunc i64 %.4 to i8, !dbg !29
  %.8 = trunc i64 %.6 to i8, !dbg !29
  %.9 = call { i8, i1 } @llvm.umul.with.overflow.i8(i8 %.7, i8 %.8), !dbg !29
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !29
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !29
  br i1 %.11, label %L0, label %L1, !dbg !29
L0:
  call void @__ritz_overflow_trap(ptr @.str.5, i64 46), !dbg !29
  unreachable, !dbg !29
L1:
  %.12 = zext i8 %.10 to i64, !dbg !29
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !29
}

define i16 @sadd16__36f560f7(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !30 {
entry:
  %.1 = alloca i16, !dbg !31
  %.2 = alloca i16, !dbg !31
  store i16 %a.arg, ptr %.1, !dbg !31
  store i16 %b.arg, ptr %.2, !dbg !31
  %.3 = load i16, ptr %.1, !dbg !32
  %.4 = sext i16 %.3 to i64
  %.5 = load i16, ptr %.2, !dbg !32
  %.6 = sext i16 %.5 to i64
  %.7 = trunc i64 %.4 to i16, !dbg !32
  %.8 = trunc i64 %.6 to i16, !dbg !32
  %.9 = call { i16, i1 } @llvm.sadd.with.overflow.i16(i16 %.7, i16 %.8), !dbg !32
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !32
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !32
  br i1 %.11, label %L0, label %L1, !dbg !32
L0:
  call void @__ritz_overflow_trap(ptr @.str.6, i64 46), !dbg !32
  unreachable, !dbg !32
L1:
  %.12 = sext i16 %.10 to i64, !dbg !32
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !32
}

define i16 @ssub16__36f560f7(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !33 {
entry:
  %.1 = alloca i16, !dbg !34
  %.2 = alloca i16, !dbg !34
  store i16 %a.arg, ptr %.1, !dbg !34
  store i16 %b.arg, ptr %.2, !dbg !34
  %.3 = load i16, ptr %.1, !dbg !35
  %.4 = sext i16 %.3 to i64
  %.5 = load i16, ptr %.2, !dbg !35
  %.6 = sext i16 %.5 to i64
  %.7 = trunc i64 %.4 to i16, !dbg !35
  %.8 = trunc i64 %.6 to i16, !dbg !35
  %.9 = call { i16, i1 } @llvm.ssub.with.overflow.i16(i16 %.7, i16 %.8), !dbg !35
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !35
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !35
  br i1 %.11, label %L0, label %L1, !dbg !35
L0:
  call void @__ritz_overflow_trap(ptr @.str.7, i64 46), !dbg !35
  unreachable, !dbg !35
L1:
  %.12 = sext i16 %.10 to i64, !dbg !35
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !35
}

define i16 @smul16__36f560f7(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !36 {
entry:
  %.1 = alloca i16, !dbg !37
  %.2 = alloca i16, !dbg !37
  store i16 %a.arg, ptr %.1, !dbg !37
  store i16 %b.arg, ptr %.2, !dbg !37
  %.3 = load i16, ptr %.1, !dbg !38
  %.4 = sext i16 %.3 to i64
  %.5 = load i16, ptr %.2, !dbg !38
  %.6 = sext i16 %.5 to i64
  %.7 = trunc i64 %.4 to i16, !dbg !38
  %.8 = trunc i64 %.6 to i16, !dbg !38
  %.9 = call { i16, i1 } @llvm.smul.with.overflow.i16(i16 %.7, i16 %.8), !dbg !38
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !38
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !38
  br i1 %.11, label %L0, label %L1, !dbg !38
L0:
  call void @__ritz_overflow_trap(ptr @.str.8, i64 46), !dbg !38
  unreachable, !dbg !38
L1:
  %.12 = sext i16 %.10 to i64, !dbg !38
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !38
}

define i16 @uadd16__36f560f7(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !39 {
entry:
  %.1 = alloca i16, !dbg !40
  %.2 = alloca i16, !dbg !40
  store i16 %a.arg, ptr %.1, !dbg !40
  store i16 %b.arg, ptr %.2, !dbg !40
  %.3 = load i16, ptr %.1, !dbg !41
  %.4 = zext i16 %.3 to i64
  %.5 = load i16, ptr %.2, !dbg !41
  %.6 = zext i16 %.5 to i64
  %.7 = trunc i64 %.4 to i16, !dbg !41
  %.8 = trunc i64 %.6 to i16, !dbg !41
  %.9 = call { i16, i1 } @llvm.uadd.with.overflow.i16(i16 %.7, i16 %.8), !dbg !41
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !41
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !41
  br i1 %.11, label %L0, label %L1, !dbg !41
L0:
  call void @__ritz_overflow_trap(ptr @.str.9, i64 46), !dbg !41
  unreachable, !dbg !41
L1:
  %.12 = zext i16 %.10 to i64, !dbg !41
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !41
}

define i16 @usub16__36f560f7(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !42 {
entry:
  %.1 = alloca i16, !dbg !43
  %.2 = alloca i16, !dbg !43
  store i16 %a.arg, ptr %.1, !dbg !43
  store i16 %b.arg, ptr %.2, !dbg !43
  %.3 = load i16, ptr %.1, !dbg !44
  %.4 = zext i16 %.3 to i64
  %.5 = load i16, ptr %.2, !dbg !44
  %.6 = zext i16 %.5 to i64
  %.7 = trunc i64 %.4 to i16, !dbg !44
  %.8 = trunc i64 %.6 to i16, !dbg !44
  %.9 = call { i16, i1 } @llvm.usub.with.overflow.i16(i16 %.7, i16 %.8), !dbg !44
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !44
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !44
  br i1 %.11, label %L0, label %L1, !dbg !44
L0:
  call void @__ritz_overflow_trap(ptr @.str.10, i64 46), !dbg !44
  unreachable, !dbg !44
L1:
  %.12 = zext i16 %.10 to i64, !dbg !44
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !44
}

define i16 @umul16__36f560f7(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !45 {
entry:
  %.1 = alloca i16, !dbg !46
  %.2 = alloca i16, !dbg !46
  store i16 %a.arg, ptr %.1, !dbg !46
  store i16 %b.arg, ptr %.2, !dbg !46
  %.3 = load i16, ptr %.1, !dbg !47
  %.4 = zext i16 %.3 to i64
  %.5 = load i16, ptr %.2, !dbg !47
  %.6 = zext i16 %.5 to i64
  %.7 = trunc i64 %.4 to i16, !dbg !47
  %.8 = trunc i64 %.6 to i16, !dbg !47
  %.9 = call { i16, i1 } @llvm.umul.with.overflow.i16(i16 %.7, i16 %.8), !dbg !47
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !47
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !47
  br i1 %.11, label %L0, label %L1, !dbg !47
L0:
  call void @__ritz_overflow_trap(ptr @.str.11, i64 46), !dbg !47
  unreachable, !dbg !47
L1:
  %.12 = zext i16 %.10 to i64, !dbg !47
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !47
}

define i32 @sadd32__36f560f7(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !48 {
entry:
  %.1 = alloca i32, !dbg !49
  %.2 = alloca i32, !dbg !49
  store i32 %a.arg, ptr %.1, !dbg !49
  store i32 %b.arg, ptr %.2, !dbg !49
  %.3 = load i32, ptr %.1, !dbg !50
  %.4 = sext i32 %.3 to i64
  %.5 = load i32, ptr %.2, !dbg !50
  %.6 = sext i32 %.5 to i64
  %.7 = trunc i64 %.4 to i32, !dbg !50
  %.8 = trunc i64 %.6 to i32, !dbg !50
  %.9 = call { i32, i1 } @llvm.sadd.with.overflow.i32(i32 %.7, i32 %.8), !dbg !50
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !50
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !50
  br i1 %.11, label %L0, label %L1, !dbg !50
L0:
  call void @__ritz_overflow_trap(ptr @.str.12, i64 46), !dbg !50
  unreachable, !dbg !50
L1:
  %.12 = sext i32 %.10 to i64, !dbg !50
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !50
}

define i32 @ssub32__36f560f7(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !51 {
entry:
  %.1 = alloca i32, !dbg !52
  %.2 = alloca i32, !dbg !52
  store i32 %a.arg, ptr %.1, !dbg !52
  store i32 %b.arg, ptr %.2, !dbg !52
  %.3 = load i32, ptr %.1, !dbg !53
  %.4 = sext i32 %.3 to i64
  %.5 = load i32, ptr %.2, !dbg !53
  %.6 = sext i32 %.5 to i64
  %.7 = trunc i64 %.4 to i32, !dbg !53
  %.8 = trunc i64 %.6 to i32, !dbg !53
  %.9 = call { i32, i1 } @llvm.ssub.with.overflow.i32(i32 %.7, i32 %.8), !dbg !53
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !53
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !53
  br i1 %.11, label %L0, label %L1, !dbg !53
L0:
  call void @__ritz_overflow_trap(ptr @.str.13, i64 46), !dbg !53
  unreachable, !dbg !53
L1:
  %.12 = sext i32 %.10 to i64, !dbg !53
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !53
}

define i32 @smul32__36f560f7(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !54 {
entry:
  %.1 = alloca i32, !dbg !55
  %.2 = alloca i32, !dbg !55
  store i32 %a.arg, ptr %.1, !dbg !55
  store i32 %b.arg, ptr %.2, !dbg !55
  %.3 = load i32, ptr %.1, !dbg !56
  %.4 = sext i32 %.3 to i64
  %.5 = load i32, ptr %.2, !dbg !56
  %.6 = sext i32 %.5 to i64
  %.7 = trunc i64 %.4 to i32, !dbg !56
  %.8 = trunc i64 %.6 to i32, !dbg !56
  %.9 = call { i32, i1 } @llvm.smul.with.overflow.i32(i32 %.7, i32 %.8), !dbg !56
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !56
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !56
  br i1 %.11, label %L0, label %L1, !dbg !56
L0:
  call void @__ritz_overflow_trap(ptr @.str.14, i64 46), !dbg !56
  unreachable, !dbg !56
L1:
  %.12 = sext i32 %.10 to i64, !dbg !56
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !56
}

define i32 @uadd32__36f560f7(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !57 {
entry:
  %.1 = alloca i32, !dbg !58
  %.2 = alloca i32, !dbg !58
  store i32 %a.arg, ptr %.1, !dbg !58
  store i32 %b.arg, ptr %.2, !dbg !58
  %.3 = load i32, ptr %.1, !dbg !59
  %.4 = zext i32 %.3 to i64
  %.5 = load i32, ptr %.2, !dbg !59
  %.6 = zext i32 %.5 to i64
  %.7 = trunc i64 %.4 to i32, !dbg !59
  %.8 = trunc i64 %.6 to i32, !dbg !59
  %.9 = call { i32, i1 } @llvm.uadd.with.overflow.i32(i32 %.7, i32 %.8), !dbg !59
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !59
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !59
  br i1 %.11, label %L0, label %L1, !dbg !59
L0:
  call void @__ritz_overflow_trap(ptr @.str.15, i64 46), !dbg !59
  unreachable, !dbg !59
L1:
  %.12 = zext i32 %.10 to i64, !dbg !59
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !59
}

define i32 @usub32__36f560f7(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !60 {
entry:
  %.1 = alloca i32, !dbg !61
  %.2 = alloca i32, !dbg !61
  store i32 %a.arg, ptr %.1, !dbg !61
  store i32 %b.arg, ptr %.2, !dbg !61
  %.3 = load i32, ptr %.1, !dbg !62
  %.4 = zext i32 %.3 to i64
  %.5 = load i32, ptr %.2, !dbg !62
  %.6 = zext i32 %.5 to i64
  %.7 = trunc i64 %.4 to i32, !dbg !62
  %.8 = trunc i64 %.6 to i32, !dbg !62
  %.9 = call { i32, i1 } @llvm.usub.with.overflow.i32(i32 %.7, i32 %.8), !dbg !62
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !62
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !62
  br i1 %.11, label %L0, label %L1, !dbg !62
L0:
  call void @__ritz_overflow_trap(ptr @.str.16, i64 46), !dbg !62
  unreachable, !dbg !62
L1:
  %.12 = zext i32 %.10 to i64, !dbg !62
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !62
}

define i32 @umul32__36f560f7(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !63 {
entry:
  %.1 = alloca i32, !dbg !64
  %.2 = alloca i32, !dbg !64
  store i32 %a.arg, ptr %.1, !dbg !64
  store i32 %b.arg, ptr %.2, !dbg !64
  %.3 = load i32, ptr %.1, !dbg !65
  %.4 = zext i32 %.3 to i64
  %.5 = load i32, ptr %.2, !dbg !65
  %.6 = zext i32 %.5 to i64
  %.7 = trunc i64 %.4 to i32, !dbg !65
  %.8 = trunc i64 %.6 to i32, !dbg !65
  %.9 = call { i32, i1 } @llvm.umul.with.overflow.i32(i32 %.7, i32 %.8), !dbg !65
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !65
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !65
  br i1 %.11, label %L0, label %L1, !dbg !65
L0:
  call void @__ritz_overflow_trap(ptr @.str.17, i64 46), !dbg !65
  unreachable, !dbg !65
L1:
  %.12 = zext i32 %.10 to i64, !dbg !65
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !65
}

define i64 @sadd64__36f560f7(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !66 {
entry:
  %.1 = alloca i64, !dbg !67
  %.2 = alloca i64, !dbg !67
  store i64 %a.arg, ptr %.1, !dbg !67
  store i64 %b.arg, ptr %.2, !dbg !67
  %.3 = load i64, ptr %.1, !dbg !68
  %.4 = load i64, ptr %.2, !dbg !68
  %.5 = call { i64, i1 } @llvm.sadd.with.overflow.i64(i64 %.3, i64 %.4), !dbg !68
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !68
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !68
  br i1 %.7, label %L0, label %L1, !dbg !68
L0:
  call void @__ritz_overflow_trap(ptr @.str.18, i64 46), !dbg !68
  unreachable, !dbg !68
L1:
  ret i64 %.6, !dbg !68
}

define i64 @ssub64__36f560f7(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !69 {
entry:
  %.1 = alloca i64, !dbg !70
  %.2 = alloca i64, !dbg !70
  store i64 %a.arg, ptr %.1, !dbg !70
  store i64 %b.arg, ptr %.2, !dbg !70
  %.3 = load i64, ptr %.1, !dbg !71
  %.4 = load i64, ptr %.2, !dbg !71
  %.5 = call { i64, i1 } @llvm.ssub.with.overflow.i64(i64 %.3, i64 %.4), !dbg !71
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !71
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !71
  br i1 %.7, label %L0, label %L1, !dbg !71
L0:
  call void @__ritz_overflow_trap(ptr @.str.19, i64 46), !dbg !71
  unreachable, !dbg !71
L1:
  ret i64 %.6, !dbg !71
}

define i64 @smul64__36f560f7(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !72 {
entry:
  %.1 = alloca i64, !dbg !73
  %.2 = alloca i64, !dbg !73
  store i64 %a.arg, ptr %.1, !dbg !73
  store i64 %b.arg, ptr %.2, !dbg !73
  %.3 = load i64, ptr %.1, !dbg !74
  %.4 = load i64, ptr %.2, !dbg !74
  %.5 = call { i64, i1 } @llvm.smul.with.overflow.i64(i64 %.3, i64 %.4), !dbg !74
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !74
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !74
  br i1 %.7, label %L0, label %L1, !dbg !74
L0:
  call void @__ritz_overflow_trap(ptr @.str.20, i64 46), !dbg !74
  unreachable, !dbg !74
L1:
  ret i64 %.6, !dbg !74
}

define i64 @uadd64__36f560f7(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !75 {
entry:
  %.1 = alloca i64, !dbg !76
  %.2 = alloca i64, !dbg !76
  store i64 %a.arg, ptr %.1, !dbg !76
  store i64 %b.arg, ptr %.2, !dbg !76
  %.3 = load i64, ptr %.1, !dbg !77
  %.4 = load i64, ptr %.2, !dbg !77
  %.5 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.3, i64 %.4), !dbg !77
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !77
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !77
  br i1 %.7, label %L0, label %L1, !dbg !77
L0:
  call void @__ritz_overflow_trap(ptr @.str.21, i64 46), !dbg !77
  unreachable, !dbg !77
L1:
  ret i64 %.6, !dbg !77
}

define i64 @usub64__36f560f7(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !78 {
entry:
  %.1 = alloca i64, !dbg !79
  %.2 = alloca i64, !dbg !79
  store i64 %a.arg, ptr %.1, !dbg !79
  store i64 %b.arg, ptr %.2, !dbg !79
  %.3 = load i64, ptr %.1, !dbg !80
  %.4 = load i64, ptr %.2, !dbg !80
  %.5 = call { i64, i1 } @llvm.usub.with.overflow.i64(i64 %.3, i64 %.4), !dbg !80
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !80
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !80
  br i1 %.7, label %L0, label %L1, !dbg !80
L0:
  call void @__ritz_overflow_trap(ptr @.str.22, i64 46), !dbg !80
  unreachable, !dbg !80
L1:
  ret i64 %.6, !dbg !80
}

define i64 @umul64__36f560f7(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !81 {
entry:
  %.1 = alloca i64, !dbg !82
  %.2 = alloca i64, !dbg !82
  store i64 %a.arg, ptr %.1, !dbg !82
  store i64 %b.arg, ptr %.2, !dbg !82
  %.3 = load i64, ptr %.1, !dbg !83
  %.4 = load i64, ptr %.2, !dbg !83
  %.5 = call { i64, i1 } @llvm.umul.with.overflow.i64(i64 %.3, i64 %.4), !dbg !83
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !83
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !83
  br i1 %.7, label %L0, label %L1, !dbg !83
L0:
  call void @__ritz_overflow_trap(ptr @.str.23, i64 46), !dbg !83
  unreachable, !dbg !83
L1:
  ret i64 %.6, !dbg !83
}

define void @overflow_rows__36f560f7() alignstack(16) "no-builtins" !dbg !84 {
entry:
  %.1 = getelementptr [15 x i8], ptr @.str.24, i64 0, i64 0, !dbg !85
  %.2 = insertvalue %Span$u8 undef, ptr %.1, 0, !dbg !85
  %.3 = insertvalue %Span$u8 %.2, i64 14, 1, !dbg !85
  %.4 = extractvalue %Span$u8 %.3, 0, !dbg !85
  %.5 = extractvalue %Span$u8 %.3, 1, !dbg !85
  %.6 = insertvalue %StrView undef, ptr %.4, 0, !dbg !85
  %.7 = insertvalue %StrView %.6, i64 %.5, 1, !dbg !85
  call void @say__36f560f7(%StrView %.7), !dbg !85
  %.8 = add i64 0, 0, !dbg !86
  %.9 = add i64 0, 0, !dbg !86
  %.10 = trunc i64 %.8 to i8, !dbg !86
  %.11 = trunc i64 %.9 to i8, !dbg !86
  %.12 = call i8 @sadd8__36f560f7(i8 %.10, i8 %.11), !dbg !86
  %.13 = sext i8 %.12 to i64
  %.14 = trunc i64 %.13 to i8, !dbg !86
  %.15 = sext i8 %.14 to i64, !dbg !86
  call void @put__36f560f7(i64 %.15), !dbg !86
  %.16 = add i64 0, 126, !dbg !87
  %.17 = add i64 0, 1, !dbg !87
  %.18 = trunc i64 %.16 to i8, !dbg !87
  %.19 = trunc i64 %.17 to i8, !dbg !87
  %.20 = call i8 @sadd8__36f560f7(i8 %.18, i8 %.19), !dbg !87
  %.21 = sext i8 %.20 to i64
  %.22 = trunc i64 %.21 to i8, !dbg !87
  %.23 = sext i8 %.22 to i64, !dbg !87
  call void @put__36f560f7(i64 %.23), !dbg !87
  %.24 = add i64 0, 127, !dbg !88
  %.25 = sub i64 0, %.24, !dbg !88
  %.26 = add i64 0, 1, !dbg !88
  %.27 = sub i64 0, %.26, !dbg !88
  %.28 = trunc i64 %.25 to i8, !dbg !88
  %.29 = trunc i64 %.27 to i8, !dbg !88
  %.30 = call i8 @sadd8__36f560f7(i8 %.28, i8 %.29), !dbg !88
  %.31 = sext i8 %.30 to i64
  %.32 = trunc i64 %.31 to i8, !dbg !88
  %.33 = sext i8 %.32 to i64, !dbg !88
  call void @put__36f560f7(i64 %.33), !dbg !88
  %.34 = add i64 0, 127, !dbg !89
  %.35 = add i64 0, 128, !dbg !89
  %.36 = sub i64 0, %.35, !dbg !89
  %.37 = trunc i64 %.34 to i8, !dbg !89
  %.38 = trunc i64 %.36 to i8, !dbg !89
  %.39 = call i8 @sadd8__36f560f7(i8 %.37, i8 %.38), !dbg !89
  %.40 = sext i8 %.39 to i64
  %.41 = trunc i64 %.40 to i8, !dbg !89
  %.42 = sext i8 %.41 to i64, !dbg !89
  call void @put__36f560f7(i64 %.42), !dbg !89
  %.43 = add i64 0, 1, !dbg !90
  %.44 = sub i64 0, %.43, !dbg !90
  %.45 = add i64 0, 127, !dbg !90
  %.46 = trunc i64 %.44 to i8, !dbg !90
  %.47 = trunc i64 %.45 to i8, !dbg !90
  %.48 = call i8 @ssub8__36f560f7(i8 %.46, i8 %.47), !dbg !90
  %.49 = sext i8 %.48 to i64
  %.50 = trunc i64 %.49 to i8, !dbg !90
  %.51 = sext i8 %.50 to i64, !dbg !90
  call void @put__36f560f7(i64 %.51), !dbg !90
  %.52 = add i64 0, 126, !dbg !91
  %.53 = add i64 0, 1, !dbg !91
  %.54 = sub i64 0, %.53, !dbg !91
  %.55 = trunc i64 %.52 to i8, !dbg !91
  %.56 = trunc i64 %.54 to i8, !dbg !91
  %.57 = call i8 @ssub8__36f560f7(i8 %.55, i8 %.56), !dbg !91
  %.58 = sext i8 %.57 to i64
  %.59 = trunc i64 %.58 to i8, !dbg !91
  %.60 = sext i8 %.59 to i64, !dbg !91
  call void @put__36f560f7(i64 %.60), !dbg !91
  %.61 = add i64 0, 1, !dbg !92
  %.62 = sub i64 0, %.61, !dbg !92
  %.63 = add i64 0, 127, !dbg !92
  %.64 = trunc i64 %.62 to i8, !dbg !92
  %.65 = trunc i64 %.63 to i8, !dbg !92
  %.66 = call i8 @smul8__36f560f7(i8 %.64, i8 %.65), !dbg !92
  %.67 = sext i8 %.66 to i64
  %.68 = trunc i64 %.67 to i8, !dbg !92
  %.69 = sext i8 %.68 to i64, !dbg !92
  call void @put__36f560f7(i64 %.69), !dbg !92
  %.70 = add i64 0, 128, !dbg !93
  %.71 = sub i64 0, %.70, !dbg !93
  %.72 = add i64 0, 1, !dbg !93
  %.73 = trunc i64 %.71 to i8, !dbg !93
  %.74 = trunc i64 %.72 to i8, !dbg !93
  %.75 = call i8 @smul8__36f560f7(i8 %.73, i8 %.74), !dbg !93
  %.76 = sext i8 %.75 to i64
  %.77 = trunc i64 %.76 to i8, !dbg !93
  %.78 = sext i8 %.77 to i64, !dbg !93
  call void @put__36f560f7(i64 %.78), !dbg !93
  %.79 = add i64 0, 254, !dbg !94
  %.80 = add i64 0, 1, !dbg !94
  %.81 = trunc i64 %.79 to i8, !dbg !94
  %.82 = trunc i64 %.80 to i8, !dbg !94
  %.83 = call i8 @uadd8__36f560f7(i8 %.81, i8 %.82), !dbg !94
  %.84 = zext i8 %.83 to i64
  %.85 = trunc i64 %.84 to i8, !dbg !94
  %.86 = zext i8 %.85 to i64, !dbg !94
  call void @put__36f560f7(i64 %.86), !dbg !94
  %.87 = add i64 0, 1, !dbg !95
  %.88 = add i64 0, 1, !dbg !95
  %.89 = trunc i64 %.87 to i8, !dbg !95
  %.90 = trunc i64 %.88 to i8, !dbg !95
  %.91 = call i8 @usub8__36f560f7(i8 %.89, i8 %.90), !dbg !95
  %.92 = zext i8 %.91 to i64
  %.93 = trunc i64 %.92 to i8, !dbg !95
  %.94 = zext i8 %.93 to i64, !dbg !95
  call void @put__36f560f7(i64 %.94), !dbg !95
  %.95 = add i64 0, 15, !dbg !96
  %.96 = add i64 0, 17, !dbg !96
  %.97 = trunc i64 %.95 to i8, !dbg !96
  %.98 = trunc i64 %.96 to i8, !dbg !96
  %.99 = call i8 @umul8__36f560f7(i8 %.97, i8 %.98), !dbg !96
  %.100 = zext i8 %.99 to i64
  %.101 = trunc i64 %.100 to i8, !dbg !96
  %.102 = zext i8 %.101 to i64, !dbg !96
  call void @put__36f560f7(i64 %.102), !dbg !96
  %.103 = add i64 0, 32766, !dbg !97
  %.104 = add i64 0, 1, !dbg !97
  %.105 = trunc i64 %.103 to i16, !dbg !97
  %.106 = trunc i64 %.104 to i16, !dbg !97
  %.107 = call i16 @sadd16__36f560f7(i16 %.105, i16 %.106), !dbg !97
  %.108 = sext i16 %.107 to i64
  %.109 = trunc i64 %.108 to i16, !dbg !97
  %.110 = sext i16 %.109 to i64, !dbg !97
  call void @put__36f560f7(i64 %.110), !dbg !97
  %.111 = add i64 0, 32767, !dbg !98
  %.112 = sub i64 0, %.111, !dbg !98
  %.113 = add i64 0, 1, !dbg !98
  %.114 = sub i64 0, %.113, !dbg !98
  %.115 = trunc i64 %.112 to i16, !dbg !98
  %.116 = trunc i64 %.114 to i16, !dbg !98
  %.117 = call i16 @sadd16__36f560f7(i16 %.115, i16 %.116), !dbg !98
  %.118 = sext i16 %.117 to i64
  %.119 = trunc i64 %.118 to i16, !dbg !98
  %.120 = sext i16 %.119 to i64, !dbg !98
  call void @put__36f560f7(i64 %.120), !dbg !98
  %.121 = add i64 0, 1, !dbg !99
  %.122 = sub i64 0, %.121, !dbg !99
  %.123 = add i64 0, 32767, !dbg !99
  %.124 = trunc i64 %.122 to i16, !dbg !99
  %.125 = trunc i64 %.123 to i16, !dbg !99
  %.126 = call i16 @ssub16__36f560f7(i16 %.124, i16 %.125), !dbg !99
  %.127 = sext i16 %.126 to i64
  %.128 = trunc i64 %.127 to i16, !dbg !99
  %.129 = sext i16 %.128 to i64, !dbg !99
  call void @put__36f560f7(i64 %.129), !dbg !99
  %.130 = add i64 0, 1, !dbg !100
  %.131 = sub i64 0, %.130, !dbg !100
  %.132 = add i64 0, 32767, !dbg !100
  %.133 = trunc i64 %.131 to i16, !dbg !100
  %.134 = trunc i64 %.132 to i16, !dbg !100
  %.135 = call i16 @smul16__36f560f7(i16 %.133, i16 %.134), !dbg !100
  %.136 = sext i16 %.135 to i64
  %.137 = trunc i64 %.136 to i16, !dbg !100
  %.138 = sext i16 %.137 to i64, !dbg !100
  call void @put__36f560f7(i64 %.138), !dbg !100
  %.139 = add i64 0, 65534, !dbg !101
  %.140 = add i64 0, 1, !dbg !101
  %.141 = trunc i64 %.139 to i16, !dbg !101
  %.142 = trunc i64 %.140 to i16, !dbg !101
  %.143 = call i16 @uadd16__36f560f7(i16 %.141, i16 %.142), !dbg !101
  %.144 = zext i16 %.143 to i64
  %.145 = trunc i64 %.144 to i16, !dbg !101
  %.146 = zext i16 %.145 to i64, !dbg !101
  call void @put__36f560f7(i64 %.146), !dbg !101
  %.147 = add i64 0, 65535, !dbg !102
  %.148 = add i64 0, 65535, !dbg !102
  %.149 = trunc i64 %.147 to i16, !dbg !102
  %.150 = trunc i64 %.148 to i16, !dbg !102
  %.151 = call i16 @usub16__36f560f7(i16 %.149, i16 %.150), !dbg !102
  %.152 = zext i16 %.151 to i64
  %.153 = trunc i64 %.152 to i16, !dbg !102
  %.154 = zext i16 %.153 to i64, !dbg !102
  call void @put__36f560f7(i64 %.154), !dbg !102
  %.155 = add i64 0, 255, !dbg !103
  %.156 = add i64 0, 257, !dbg !103
  %.157 = trunc i64 %.155 to i16, !dbg !103
  %.158 = trunc i64 %.156 to i16, !dbg !103
  %.159 = call i16 @umul16__36f560f7(i16 %.157, i16 %.158), !dbg !103
  %.160 = zext i16 %.159 to i64
  %.161 = trunc i64 %.160 to i16, !dbg !103
  %.162 = zext i16 %.161 to i64, !dbg !103
  call void @put__36f560f7(i64 %.162), !dbg !103
  %.163 = add i64 0, 2147483646, !dbg !104
  %.164 = add i64 0, 1, !dbg !104
  %.165 = trunc i64 %.163 to i32, !dbg !104
  %.166 = trunc i64 %.164 to i32, !dbg !104
  %.167 = call i32 @sadd32__36f560f7(i32 %.165, i32 %.166), !dbg !104
  %.168 = sext i32 %.167 to i64
  %.169 = trunc i64 %.168 to i32, !dbg !104
  %.170 = sext i32 %.169 to i64, !dbg !104
  call void @put__36f560f7(i64 %.170), !dbg !104
  %.171 = add i64 0, 2147483647, !dbg !105
  %.172 = sub i64 0, %.171, !dbg !105
  %.173 = add i64 0, 1, !dbg !105
  %.174 = sub i64 0, %.173, !dbg !105
  %.175 = trunc i64 %.172 to i32, !dbg !105
  %.176 = trunc i64 %.174 to i32, !dbg !105
  %.177 = call i32 @sadd32__36f560f7(i32 %.175, i32 %.176), !dbg !105
  %.178 = sext i32 %.177 to i64
  %.179 = trunc i64 %.178 to i32, !dbg !105
  %.180 = sext i32 %.179 to i64, !dbg !105
  call void @put__36f560f7(i64 %.180), !dbg !105
  %.181 = add i64 0, 1, !dbg !106
  %.182 = sub i64 0, %.181, !dbg !106
  %.183 = add i64 0, 2147483647, !dbg !106
  %.184 = trunc i64 %.182 to i32, !dbg !106
  %.185 = trunc i64 %.183 to i32, !dbg !106
  %.186 = call i32 @ssub32__36f560f7(i32 %.184, i32 %.185), !dbg !106
  %.187 = sext i32 %.186 to i64
  %.188 = trunc i64 %.187 to i32, !dbg !106
  %.189 = sext i32 %.188 to i64, !dbg !106
  call void @put__36f560f7(i64 %.189), !dbg !106
  %.190 = add i64 0, 1, !dbg !107
  %.191 = sub i64 0, %.190, !dbg !107
  %.192 = add i64 0, 2147483647, !dbg !107
  %.193 = trunc i64 %.191 to i32, !dbg !107
  %.194 = trunc i64 %.192 to i32, !dbg !107
  %.195 = call i32 @smul32__36f560f7(i32 %.193, i32 %.194), !dbg !107
  %.196 = sext i32 %.195 to i64
  %.197 = trunc i64 %.196 to i32, !dbg !107
  %.198 = sext i32 %.197 to i64, !dbg !107
  call void @put__36f560f7(i64 %.198), !dbg !107
  %.199 = add i64 0, 46340, !dbg !108
  %.200 = add i64 0, 46340, !dbg !108
  %.201 = trunc i64 %.199 to i32, !dbg !108
  %.202 = trunc i64 %.200 to i32, !dbg !108
  %.203 = call i32 @smul32__36f560f7(i32 %.201, i32 %.202), !dbg !108
  %.204 = sext i32 %.203 to i64
  %.205 = trunc i64 %.204 to i32, !dbg !108
  %.206 = sext i32 %.205 to i64, !dbg !108
  call void @put__36f560f7(i64 %.206), !dbg !108
  %.207 = add i64 0, 4294967294, !dbg !109
  %.208 = add i64 0, 1, !dbg !109
  %.209 = trunc i64 %.207 to i32, !dbg !109
  %.210 = trunc i64 %.208 to i32, !dbg !109
  %.211 = call i32 @uadd32__36f560f7(i32 %.209, i32 %.210), !dbg !109
  %.212 = zext i32 %.211 to i64
  %.213 = trunc i64 %.212 to i32, !dbg !109
  %.214 = zext i32 %.213 to i64, !dbg !109
  call void @put__36f560f7(i64 %.214), !dbg !109
  %.215 = add i64 0, 1, !dbg !110
  %.216 = add i64 0, 0, !dbg !110
  %.217 = trunc i64 %.215 to i32, !dbg !110
  %.218 = trunc i64 %.216 to i32, !dbg !110
  %.219 = call i32 @usub32__36f560f7(i32 %.217, i32 %.218), !dbg !110
  %.220 = zext i32 %.219 to i64
  %.221 = trunc i64 %.220 to i32, !dbg !110
  %.222 = zext i32 %.221 to i64, !dbg !110
  call void @put__36f560f7(i64 %.222), !dbg !110
  %.223 = add i64 0, 65535, !dbg !111
  %.224 = add i64 0, 65537, !dbg !111
  %.225 = trunc i64 %.223 to i32, !dbg !111
  %.226 = trunc i64 %.224 to i32, !dbg !111
  %.227 = call i32 @umul32__36f560f7(i32 %.225, i32 %.226), !dbg !111
  %.228 = zext i32 %.227 to i64
  %.229 = trunc i64 %.228 to i32, !dbg !111
  %.230 = zext i32 %.229 to i64, !dbg !111
  call void @put__36f560f7(i64 %.230), !dbg !111
  %.231 = add i64 0, 9223372036854775806, !dbg !112
  %.232 = add i64 0, 1, !dbg !112
  %.233 = call i64 @sadd64__36f560f7(i64 %.231, i64 %.232), !dbg !112
  call void @put__36f560f7(i64 %.233), !dbg !112
  %.234 = add i64 0, 9223372036854775807, !dbg !113
  %.235 = sub i64 0, %.234, !dbg !113
  %.236 = add i64 0, 1, !dbg !113
  %.237 = sub i64 0, %.236, !dbg !113
  %.238 = call i64 @sadd64__36f560f7(i64 %.235, i64 %.237), !dbg !113
  call void @put__36f560f7(i64 %.238), !dbg !113
  %.239 = add i64 0, 1, !dbg !114
  %.240 = sub i64 0, %.239, !dbg !114
  %.241 = add i64 0, 9223372036854775807, !dbg !114
  %.242 = call i64 @ssub64__36f560f7(i64 %.240, i64 %.241), !dbg !114
  call void @put__36f560f7(i64 %.242), !dbg !114
  %.243 = add i64 0, 1, !dbg !115
  %.244 = sub i64 0, %.243, !dbg !115
  %.245 = add i64 0, 9223372036854775807, !dbg !115
  %.246 = call i64 @smul64__36f560f7(i64 %.244, i64 %.245), !dbg !115
  call void @put__36f560f7(i64 %.246), !dbg !115
  %.247 = add i64 0, 3037000499, !dbg !116
  %.248 = add i64 0, 3037000499, !dbg !116
  %.249 = call i64 @smul64__36f560f7(i64 %.247, i64 %.248), !dbg !116
  call void @put__36f560f7(i64 %.249), !dbg !116
  %.250 = add i64 0, -2, !dbg !117
  %.251 = add i64 0, 1, !dbg !117
  %.252 = call i64 @uadd64__36f560f7(i64 %.250, i64 %.251), !dbg !117
  call void @rt_hex(i64 %.252), !dbg !117
  %.253 = add i64 0, 1, !dbg !118
  %.254 = add i64 0, 1, !dbg !118
  %.255 = call i64 @usub64__36f560f7(i64 %.253, i64 %.254), !dbg !118
  call void @rt_hex(i64 %.255), !dbg !118
  %.256 = add i64 0, 4294967295, !dbg !119
  %.257 = add i64 0, 4294967297, !dbg !119
  %.258 = call i64 @umul64__36f560f7(i64 %.256, i64 %.257), !dbg !119
  call void @rt_hex(i64 %.258), !dbg !119
  ret void, !dbg !119
}

define void @rot8__36f560f7(i8 %x.arg, i8 %n.arg) alignstack(16) "no-builtins" !dbg !120 {
entry:
  %.1 = alloca i8, !dbg !121
  %.2 = alloca i8, !dbg !121
  store i8 %x.arg, ptr %.1, !dbg !121
  store i8 %n.arg, ptr %.2, !dbg !121
  %.3 = load i8, ptr %.1, !dbg !122
  %.4 = zext i8 %.3 to i64
  %.5 = trunc i64 %.4 to i8, !dbg !122
  %.6 = load i8, ptr %.2, !dbg !122
  %.7 = zext i8 %.6 to i64
  %.8 = trunc i64 %.7 to i8, !dbg !122
  %.9 = call i8 @llvm.fshl.i8(i8 %.5, i8 %.5, i8 %.8), !dbg !122
  %.10 = zext i8 %.9 to i64, !dbg !122
  call void @rt_hex(i64 %.10), !dbg !122
  %.11 = load i8, ptr %.1, !dbg !123
  %.12 = zext i8 %.11 to i64
  %.13 = trunc i64 %.12 to i8, !dbg !123
  %.14 = load i8, ptr %.2, !dbg !123
  %.15 = zext i8 %.14 to i64
  %.16 = trunc i64 %.15 to i8, !dbg !123
  %.17 = call i8 @llvm.fshr.i8(i8 %.13, i8 %.13, i8 %.16), !dbg !123
  %.18 = zext i8 %.17 to i64, !dbg !123
  call void @rt_hex(i64 %.18), !dbg !123
  ret void, !dbg !123
}

define void @rot16__36f560f7(i16 %x.arg, i16 %n.arg) alignstack(16) "no-builtins" !dbg !124 {
entry:
  %.1 = alloca i16, !dbg !125
  %.2 = alloca i16, !dbg !125
  store i16 %x.arg, ptr %.1, !dbg !125
  store i16 %n.arg, ptr %.2, !dbg !125
  %.3 = load i16, ptr %.1, !dbg !126
  %.4 = zext i16 %.3 to i64
  %.5 = trunc i64 %.4 to i16, !dbg !126
  %.6 = load i16, ptr %.2, !dbg !126
  %.7 = zext i16 %.6 to i64
  %.8 = trunc i64 %.7 to i16, !dbg !126
  %.9 = call i16 @llvm.fshl.i16(i16 %.5, i16 %.5, i16 %.8), !dbg !126
  %.10 = zext i16 %.9 to i64, !dbg !126
  call void @rt_hex(i64 %.10), !dbg !126
  %.11 = load i16, ptr %.1, !dbg !127
  %.12 = zext i16 %.11 to i64
  %.13 = trunc i64 %.12 to i16, !dbg !127
  %.14 = load i16, ptr %.2, !dbg !127
  %.15 = zext i16 %.14 to i64
  %.16 = trunc i64 %.15 to i16, !dbg !127
  %.17 = call i16 @llvm.fshr.i16(i16 %.13, i16 %.13, i16 %.16), !dbg !127
  %.18 = zext i16 %.17 to i64, !dbg !127
  call void @rt_hex(i64 %.18), !dbg !127
  ret void, !dbg !127
}

define void @rot32__36f560f7(i32 %x.arg, i32 %n.arg) alignstack(16) "no-builtins" !dbg !128 {
entry:
  %.1 = alloca i32, !dbg !129
  %.2 = alloca i32, !dbg !129
  store i32 %x.arg, ptr %.1, !dbg !129
  store i32 %n.arg, ptr %.2, !dbg !129
  %.3 = load i32, ptr %.1, !dbg !130
  %.4 = zext i32 %.3 to i64
  %.5 = trunc i64 %.4 to i32, !dbg !130
  %.6 = load i32, ptr %.2, !dbg !130
  %.7 = zext i32 %.6 to i64
  %.8 = trunc i64 %.7 to i32, !dbg !130
  %.9 = call i32 @llvm.fshl.i32(i32 %.5, i32 %.5, i32 %.8), !dbg !130
  %.10 = zext i32 %.9 to i64, !dbg !130
  call void @rt_hex(i64 %.10), !dbg !130
  %.11 = load i32, ptr %.1, !dbg !131
  %.12 = zext i32 %.11 to i64
  %.13 = trunc i64 %.12 to i32, !dbg !131
  %.14 = load i32, ptr %.2, !dbg !131
  %.15 = zext i32 %.14 to i64
  %.16 = trunc i64 %.15 to i32, !dbg !131
  %.17 = call i32 @llvm.fshr.i32(i32 %.13, i32 %.13, i32 %.16), !dbg !131
  %.18 = zext i32 %.17 to i64, !dbg !131
  call void @rt_hex(i64 %.18), !dbg !131
  ret void, !dbg !131
}

define void @rot64__36f560f7(i64 %x.arg, i64 %n.arg) alignstack(16) "no-builtins" !dbg !132 {
entry:
  %.1 = alloca i64, !dbg !133
  %.2 = alloca i64, !dbg !133
  store i64 %x.arg, ptr %.1, !dbg !133
  store i64 %n.arg, ptr %.2, !dbg !133
  %.3 = load i64, ptr %.1, !dbg !134
  %.4 = load i64, ptr %.2, !dbg !134
  %.5 = call i64 @llvm.fshl.i64(i64 %.3, i64 %.3, i64 %.4), !dbg !134
  call void @rt_hex(i64 %.5), !dbg !134
  %.6 = load i64, ptr %.1, !dbg !135
  %.7 = load i64, ptr %.2, !dbg !135
  %.8 = call i64 @llvm.fshr.i64(i64 %.6, i64 %.6, i64 %.7), !dbg !135
  call void @rt_hex(i64 %.8), !dbg !135
  ret void, !dbg !135
}

define void @rotate_rows__36f560f7() alignstack(16) "no-builtins" !dbg !136 {
entry:
  %.8 = alloca [6 x i8], !dbg !138
  %.27 = alloca i64, !dbg !139
  %.41 = alloca [6 x i16], !dbg !141
  %.60 = alloca i64, !dbg !142
  %.74 = alloca [6 x i32], !dbg !144
  %.93 = alloca i64, !dbg !145
  %.107 = alloca [6 x i64], !dbg !147
  %.120 = alloca i64, !dbg !148
  %.1 = getelementptr [11 x i8], ptr @.str.25, i64 0, i64 0, !dbg !137
  %.2 = insertvalue %Span$u8 undef, ptr %.1, 0, !dbg !137
  %.3 = insertvalue %Span$u8 %.2, i64 10, 1, !dbg !137
  %.4 = extractvalue %Span$u8 %.3, 0, !dbg !137
  %.5 = extractvalue %Span$u8 %.3, 1, !dbg !137
  %.6 = insertvalue %StrView undef, ptr %.4, 0, !dbg !137
  %.7 = insertvalue %StrView %.6, i64 %.5, 1, !dbg !137
  call void @say__36f560f7(%StrView %.7), !dbg !137
  %.9 = add i64 0, 0, !dbg !138
  %.10 = getelementptr [6 x i8], ptr %.8, i64 0, i64 0, !dbg !138
  %.11 = trunc i64 %.9 to i8, !dbg !138
  store i8 %.11, ptr %.10, !dbg !138
  %.12 = add i64 0, 1, !dbg !138
  %.13 = getelementptr [6 x i8], ptr %.8, i64 0, i64 1, !dbg !138
  %.14 = trunc i64 %.12 to i8, !dbg !138
  store i8 %.14, ptr %.13, !dbg !138
  %.15 = add i64 0, 7, !dbg !138
  %.16 = getelementptr [6 x i8], ptr %.8, i64 0, i64 2, !dbg !138
  %.17 = trunc i64 %.15 to i8, !dbg !138
  store i8 %.17, ptr %.16, !dbg !138
  %.18 = add i64 0, 8, !dbg !138
  %.19 = getelementptr [6 x i8], ptr %.8, i64 0, i64 3, !dbg !138
  %.20 = trunc i64 %.18 to i8, !dbg !138
  store i8 %.20, ptr %.19, !dbg !138
  %.21 = add i64 0, 9, !dbg !138
  %.22 = getelementptr [6 x i8], ptr %.8, i64 0, i64 4, !dbg !138
  %.23 = trunc i64 %.21 to i8, !dbg !138
  store i8 %.23, ptr %.22, !dbg !138
  %.24 = add i64 0, 15, !dbg !138
  %.25 = getelementptr [6 x i8], ptr %.8, i64 0, i64 5, !dbg !138
  %.26 = trunc i64 %.24 to i8, !dbg !138
  store i8 %.26, ptr %.25, !dbg !138
  %.28 = add i64 0, 0, !dbg !139
  store i64 %.28, ptr %.27, !dbg !139
  br label %L0, !dbg !139
L0:
  %.29 = load i64, ptr %.27, !dbg !139
  %.30 = add i64 0, 6, !dbg !139
  %.31 = icmp slt i64 %.29, %.30, !dbg !139
  br i1 %.31, label %L1, label %L3, !dbg !139
L1:
  %.32 = add i64 0, 129, !dbg !140
  %.33 = load i64, ptr %.27, !dbg !140
  %.34 = getelementptr [6 x i8], ptr %.8, i64 0, i64 %.33, !dbg !140
  %.35 = load i8, ptr %.34, !dbg !140
  %.36 = zext i8 %.35 to i64
  %.37 = trunc i64 %.32 to i8, !dbg !140
  %.38 = trunc i64 %.36 to i8, !dbg !140
  call void @rot8__36f560f7(i8 %.37, i8 %.38), !dbg !140
  br label %L2, !dbg !140
L2:
  %.39 = load i64, ptr %.27, !dbg !140
  %.40 = add i64 %.39, 1, !dbg !140
  store i64 %.40, ptr %.27, !dbg !140
  br label %L0, !dbg !140
L3:
  %.42 = add i64 0, 0, !dbg !141
  %.43 = getelementptr [6 x i16], ptr %.41, i64 0, i64 0, !dbg !141
  %.44 = trunc i64 %.42 to i16, !dbg !141
  store i16 %.44, ptr %.43, !dbg !141
  %.45 = add i64 0, 1, !dbg !141
  %.46 = getelementptr [6 x i16], ptr %.41, i64 0, i64 1, !dbg !141
  %.47 = trunc i64 %.45 to i16, !dbg !141
  store i16 %.47, ptr %.46, !dbg !141
  %.48 = add i64 0, 15, !dbg !141
  %.49 = getelementptr [6 x i16], ptr %.41, i64 0, i64 2, !dbg !141
  %.50 = trunc i64 %.48 to i16, !dbg !141
  store i16 %.50, ptr %.49, !dbg !141
  %.51 = add i64 0, 16, !dbg !141
  %.52 = getelementptr [6 x i16], ptr %.41, i64 0, i64 3, !dbg !141
  %.53 = trunc i64 %.51 to i16, !dbg !141
  store i16 %.53, ptr %.52, !dbg !141
  %.54 = add i64 0, 17, !dbg !141
  %.55 = getelementptr [6 x i16], ptr %.41, i64 0, i64 4, !dbg !141
  %.56 = trunc i64 %.54 to i16, !dbg !141
  store i16 %.56, ptr %.55, !dbg !141
  %.57 = add i64 0, 31, !dbg !141
  %.58 = getelementptr [6 x i16], ptr %.41, i64 0, i64 5, !dbg !141
  %.59 = trunc i64 %.57 to i16, !dbg !141
  store i16 %.59, ptr %.58, !dbg !141
  %.61 = add i64 0, 0, !dbg !142
  store i64 %.61, ptr %.60, !dbg !142
  br label %L4, !dbg !142
L4:
  %.62 = load i64, ptr %.60, !dbg !142
  %.63 = add i64 0, 6, !dbg !142
  %.64 = icmp slt i64 %.62, %.63, !dbg !142
  br i1 %.64, label %L5, label %L7, !dbg !142
L5:
  %.65 = add i64 0, 32769, !dbg !143
  %.66 = load i64, ptr %.60, !dbg !143
  %.67 = getelementptr [6 x i16], ptr %.41, i64 0, i64 %.66, !dbg !143
  %.68 = load i16, ptr %.67, !dbg !143
  %.69 = zext i16 %.68 to i64
  %.70 = trunc i64 %.65 to i16, !dbg !143
  %.71 = trunc i64 %.69 to i16, !dbg !143
  call void @rot16__36f560f7(i16 %.70, i16 %.71), !dbg !143
  br label %L6, !dbg !143
L6:
  %.72 = load i64, ptr %.60, !dbg !143
  %.73 = add i64 %.72, 1, !dbg !143
  store i64 %.73, ptr %.60, !dbg !143
  br label %L4, !dbg !143
L7:
  %.75 = add i64 0, 0, !dbg !144
  %.76 = getelementptr [6 x i32], ptr %.74, i64 0, i64 0, !dbg !144
  %.77 = trunc i64 %.75 to i32, !dbg !144
  store i32 %.77, ptr %.76, !dbg !144
  %.78 = add i64 0, 1, !dbg !144
  %.79 = getelementptr [6 x i32], ptr %.74, i64 0, i64 1, !dbg !144
  %.80 = trunc i64 %.78 to i32, !dbg !144
  store i32 %.80, ptr %.79, !dbg !144
  %.81 = add i64 0, 31, !dbg !144
  %.82 = getelementptr [6 x i32], ptr %.74, i64 0, i64 2, !dbg !144
  %.83 = trunc i64 %.81 to i32, !dbg !144
  store i32 %.83, ptr %.82, !dbg !144
  %.84 = add i64 0, 32, !dbg !144
  %.85 = getelementptr [6 x i32], ptr %.74, i64 0, i64 3, !dbg !144
  %.86 = trunc i64 %.84 to i32, !dbg !144
  store i32 %.86, ptr %.85, !dbg !144
  %.87 = add i64 0, 33, !dbg !144
  %.88 = getelementptr [6 x i32], ptr %.74, i64 0, i64 4, !dbg !144
  %.89 = trunc i64 %.87 to i32, !dbg !144
  store i32 %.89, ptr %.88, !dbg !144
  %.90 = add i64 0, 63, !dbg !144
  %.91 = getelementptr [6 x i32], ptr %.74, i64 0, i64 5, !dbg !144
  %.92 = trunc i64 %.90 to i32, !dbg !144
  store i32 %.92, ptr %.91, !dbg !144
  %.94 = add i64 0, 0, !dbg !145
  store i64 %.94, ptr %.93, !dbg !145
  br label %L8, !dbg !145
L8:
  %.95 = load i64, ptr %.93, !dbg !145
  %.96 = add i64 0, 6, !dbg !145
  %.97 = icmp slt i64 %.95, %.96, !dbg !145
  br i1 %.97, label %L9, label %L11, !dbg !145
L9:
  %.98 = add i64 0, 2147483649, !dbg !146
  %.99 = load i64, ptr %.93, !dbg !146
  %.100 = getelementptr [6 x i32], ptr %.74, i64 0, i64 %.99, !dbg !146
  %.101 = load i32, ptr %.100, !dbg !146
  %.102 = zext i32 %.101 to i64
  %.103 = trunc i64 %.98 to i32, !dbg !146
  %.104 = trunc i64 %.102 to i32, !dbg !146
  call void @rot32__36f560f7(i32 %.103, i32 %.104), !dbg !146
  br label %L10, !dbg !146
L10:
  %.105 = load i64, ptr %.93, !dbg !146
  %.106 = add i64 %.105, 1, !dbg !146
  store i64 %.106, ptr %.93, !dbg !146
  br label %L8, !dbg !146
L11:
  %.108 = add i64 0, 0, !dbg !147
  %.109 = getelementptr [6 x i64], ptr %.107, i64 0, i64 0, !dbg !147
  store i64 %.108, ptr %.109, !dbg !147
  %.110 = add i64 0, 1, !dbg !147
  %.111 = getelementptr [6 x i64], ptr %.107, i64 0, i64 1, !dbg !147
  store i64 %.110, ptr %.111, !dbg !147
  %.112 = add i64 0, 63, !dbg !147
  %.113 = getelementptr [6 x i64], ptr %.107, i64 0, i64 2, !dbg !147
  store i64 %.112, ptr %.113, !dbg !147
  %.114 = add i64 0, 64, !dbg !147
  %.115 = getelementptr [6 x i64], ptr %.107, i64 0, i64 3, !dbg !147
  store i64 %.114, ptr %.115, !dbg !147
  %.116 = add i64 0, 65, !dbg !147
  %.117 = getelementptr [6 x i64], ptr %.107, i64 0, i64 4, !dbg !147
  store i64 %.116, ptr %.117, !dbg !147
  %.118 = add i64 0, 127, !dbg !147
  %.119 = getelementptr [6 x i64], ptr %.107, i64 0, i64 5, !dbg !147
  store i64 %.118, ptr %.119, !dbg !147
  %.121 = add i64 0, 0, !dbg !148
  store i64 %.121, ptr %.120, !dbg !148
  br label %L12, !dbg !148
L12:
  %.122 = load i64, ptr %.120, !dbg !148
  %.123 = add i64 0, 6, !dbg !148
  %.124 = icmp slt i64 %.122, %.123, !dbg !148
  br i1 %.124, label %L13, label %L15, !dbg !148
L13:
  %.125 = add i64 0, -9223372036854775807, !dbg !149
  %.126 = load i64, ptr %.120, !dbg !149
  %.127 = getelementptr [6 x i64], ptr %.107, i64 0, i64 %.126, !dbg !149
  %.128 = load i64, ptr %.127, !dbg !149
  call void @rot64__36f560f7(i64 %.125, i64 %.128), !dbg !149
  br label %L14, !dbg !149
L14:
  %.129 = load i64, ptr %.120, !dbg !149
  %.130 = add i64 %.129, 1, !dbg !149
  store i64 %.130, ptr %.120, !dbg !149
  br label %L12, !dbg !149
L15:
  ret void, !dbg !149
}

define void @bits8__36f560f7(i8 %x.arg) alignstack(16) "no-builtins" !dbg !150 {
entry:
  %.1 = alloca i8, !dbg !151
  store i8 %x.arg, ptr %.1, !dbg !151
  %.2 = load i8, ptr %.1, !dbg !152
  %.3 = zext i8 %.2 to i64
  %.4 = trunc i64 %.3 to i8, !dbg !152
  %.5 = call i8 @llvm.ctlz.i8(i8 %.4, i1 false), !dbg !152
  %.6 = zext i8 %.5 to i64, !dbg !152
  call void @rt_hex(i64 %.6), !dbg !152
  %.7 = load i8, ptr %.1, !dbg !153
  %.8 = zext i8 %.7 to i64
  %.9 = trunc i64 %.8 to i8, !dbg !153
  %.10 = call i8 @llvm.cttz.i8(i8 %.9, i1 false), !dbg !153
  %.11 = zext i8 %.10 to i64, !dbg !153
  call void @rt_hex(i64 %.11), !dbg !153
  %.12 = load i8, ptr %.1, !dbg !154
  %.13 = zext i8 %.12 to i64
  %.14 = trunc i64 %.13 to i8, !dbg !154
  %.15 = call i8 @llvm.ctpop.i8(i8 %.14), !dbg !154
  %.16 = zext i8 %.15 to i64, !dbg !154
  call void @rt_hex(i64 %.16), !dbg !154
  ret void, !dbg !154
}

define void @bits16__36f560f7(i16 %x.arg) alignstack(16) "no-builtins" !dbg !155 {
entry:
  %.1 = alloca i16, !dbg !156
  store i16 %x.arg, ptr %.1, !dbg !156
  %.2 = load i16, ptr %.1, !dbg !157
  %.3 = zext i16 %.2 to i64
  %.4 = trunc i64 %.3 to i16, !dbg !157
  %.5 = call i16 @llvm.ctlz.i16(i16 %.4, i1 false), !dbg !157
  %.6 = zext i16 %.5 to i64, !dbg !157
  call void @rt_hex(i64 %.6), !dbg !157
  %.7 = load i16, ptr %.1, !dbg !158
  %.8 = zext i16 %.7 to i64
  %.9 = trunc i64 %.8 to i16, !dbg !158
  %.10 = call i16 @llvm.cttz.i16(i16 %.9, i1 false), !dbg !158
  %.11 = zext i16 %.10 to i64, !dbg !158
  call void @rt_hex(i64 %.11), !dbg !158
  %.12 = load i16, ptr %.1, !dbg !159
  %.13 = zext i16 %.12 to i64
  %.14 = trunc i64 %.13 to i16, !dbg !159
  %.15 = call i16 @llvm.ctpop.i16(i16 %.14), !dbg !159
  %.16 = zext i16 %.15 to i64, !dbg !159
  call void @rt_hex(i64 %.16), !dbg !159
  ret void, !dbg !159
}

define void @bits32__36f560f7(i32 %x.arg) alignstack(16) "no-builtins" !dbg !160 {
entry:
  %.1 = alloca i32, !dbg !161
  store i32 %x.arg, ptr %.1, !dbg !161
  %.2 = load i32, ptr %.1, !dbg !162
  %.3 = zext i32 %.2 to i64
  %.4 = trunc i64 %.3 to i32, !dbg !162
  %.5 = call i32 @llvm.ctlz.i32(i32 %.4, i1 false), !dbg !162
  %.6 = zext i32 %.5 to i64, !dbg !162
  call void @rt_hex(i64 %.6), !dbg !162
  %.7 = load i32, ptr %.1, !dbg !163
  %.8 = zext i32 %.7 to i64
  %.9 = trunc i64 %.8 to i32, !dbg !163
  %.10 = call i32 @llvm.cttz.i32(i32 %.9, i1 false), !dbg !163
  %.11 = zext i32 %.10 to i64, !dbg !163
  call void @rt_hex(i64 %.11), !dbg !163
  %.12 = load i32, ptr %.1, !dbg !164
  %.13 = zext i32 %.12 to i64
  %.14 = trunc i64 %.13 to i32, !dbg !164
  %.15 = call i32 @llvm.ctpop.i32(i32 %.14), !dbg !164
  %.16 = zext i32 %.15 to i64, !dbg !164
  call void @rt_hex(i64 %.16), !dbg !164
  ret void, !dbg !164
}

define void @bits64__36f560f7(i64 %x.arg) alignstack(16) "no-builtins" !dbg !165 {
entry:
  %.1 = alloca i64, !dbg !166
  store i64 %x.arg, ptr %.1, !dbg !166
  %.2 = load i64, ptr %.1, !dbg !167
  %.3 = call i64 @llvm.ctlz.i64(i64 %.2, i1 false), !dbg !167
  call void @rt_hex(i64 %.3), !dbg !167
  %.4 = load i64, ptr %.1, !dbg !168
  %.5 = call i64 @llvm.cttz.i64(i64 %.4, i1 false), !dbg !168
  call void @rt_hex(i64 %.5), !dbg !168
  %.6 = load i64, ptr %.1, !dbg !169
  %.7 = call i64 @llvm.ctpop.i64(i64 %.6), !dbg !169
  call void @rt_hex(i64 %.7), !dbg !169
  ret void, !dbg !169
}

define void @count_rows__36f560f7() alignstack(16) "no-builtins" !dbg !170 {
entry:
  %.8 = alloca [5 x i8], !dbg !172
  %.24 = alloca i64, !dbg !173
  %.36 = alloca [5 x i16], !dbg !175
  %.52 = alloca i64, !dbg !176
  %.64 = alloca [5 x i32], !dbg !178
  %.80 = alloca i64, !dbg !179
  %.92 = alloca [5 x i64], !dbg !181
  %.103 = alloca i64, !dbg !182
  %.1 = getelementptr [17 x i8], ptr @.str.26, i64 0, i64 0, !dbg !171
  %.2 = insertvalue %Span$u8 undef, ptr %.1, 0, !dbg !171
  %.3 = insertvalue %Span$u8 %.2, i64 16, 1, !dbg !171
  %.4 = extractvalue %Span$u8 %.3, 0, !dbg !171
  %.5 = extractvalue %Span$u8 %.3, 1, !dbg !171
  %.6 = insertvalue %StrView undef, ptr %.4, 0, !dbg !171
  %.7 = insertvalue %StrView %.6, i64 %.5, 1, !dbg !171
  call void @say__36f560f7(%StrView %.7), !dbg !171
  %.9 = add i64 0, 0, !dbg !172
  %.10 = getelementptr [5 x i8], ptr %.8, i64 0, i64 0, !dbg !172
  %.11 = trunc i64 %.9 to i8, !dbg !172
  store i8 %.11, ptr %.10, !dbg !172
  %.12 = add i64 0, 1, !dbg !172
  %.13 = getelementptr [5 x i8], ptr %.8, i64 0, i64 1, !dbg !172
  %.14 = trunc i64 %.12 to i8, !dbg !172
  store i8 %.14, ptr %.13, !dbg !172
  %.15 = add i64 0, 128, !dbg !172
  %.16 = getelementptr [5 x i8], ptr %.8, i64 0, i64 2, !dbg !172
  %.17 = trunc i64 %.15 to i8, !dbg !172
  store i8 %.17, ptr %.16, !dbg !172
  %.18 = add i64 0, 255, !dbg !172
  %.19 = getelementptr [5 x i8], ptr %.8, i64 0, i64 3, !dbg !172
  %.20 = trunc i64 %.18 to i8, !dbg !172
  store i8 %.20, ptr %.19, !dbg !172
  %.21 = add i64 0, 85, !dbg !172
  %.22 = getelementptr [5 x i8], ptr %.8, i64 0, i64 4, !dbg !172
  %.23 = trunc i64 %.21 to i8, !dbg !172
  store i8 %.23, ptr %.22, !dbg !172
  %.25 = add i64 0, 0, !dbg !173
  store i64 %.25, ptr %.24, !dbg !173
  br label %L0, !dbg !173
L0:
  %.26 = load i64, ptr %.24, !dbg !173
  %.27 = add i64 0, 5, !dbg !173
  %.28 = icmp slt i64 %.26, %.27, !dbg !173
  br i1 %.28, label %L1, label %L3, !dbg !173
L1:
  %.29 = load i64, ptr %.24, !dbg !174
  %.30 = getelementptr [5 x i8], ptr %.8, i64 0, i64 %.29, !dbg !174
  %.31 = load i8, ptr %.30, !dbg !174
  %.32 = zext i8 %.31 to i64
  %.33 = trunc i64 %.32 to i8, !dbg !174
  call void @bits8__36f560f7(i8 %.33), !dbg !174
  br label %L2, !dbg !174
L2:
  %.34 = load i64, ptr %.24, !dbg !174
  %.35 = add i64 %.34, 1, !dbg !174
  store i64 %.35, ptr %.24, !dbg !174
  br label %L0, !dbg !174
L3:
  %.37 = add i64 0, 0, !dbg !175
  %.38 = getelementptr [5 x i16], ptr %.36, i64 0, i64 0, !dbg !175
  %.39 = trunc i64 %.37 to i16, !dbg !175
  store i16 %.39, ptr %.38, !dbg !175
  %.40 = add i64 0, 1, !dbg !175
  %.41 = getelementptr [5 x i16], ptr %.36, i64 0, i64 1, !dbg !175
  %.42 = trunc i64 %.40 to i16, !dbg !175
  store i16 %.42, ptr %.41, !dbg !175
  %.43 = add i64 0, 32768, !dbg !175
  %.44 = getelementptr [5 x i16], ptr %.36, i64 0, i64 2, !dbg !175
  %.45 = trunc i64 %.43 to i16, !dbg !175
  store i16 %.45, ptr %.44, !dbg !175
  %.46 = add i64 0, 65535, !dbg !175
  %.47 = getelementptr [5 x i16], ptr %.36, i64 0, i64 3, !dbg !175
  %.48 = trunc i64 %.46 to i16, !dbg !175
  store i16 %.48, ptr %.47, !dbg !175
  %.49 = add i64 0, 21845, !dbg !175
  %.50 = getelementptr [5 x i16], ptr %.36, i64 0, i64 4, !dbg !175
  %.51 = trunc i64 %.49 to i16, !dbg !175
  store i16 %.51, ptr %.50, !dbg !175
  %.53 = add i64 0, 0, !dbg !176
  store i64 %.53, ptr %.52, !dbg !176
  br label %L4, !dbg !176
L4:
  %.54 = load i64, ptr %.52, !dbg !176
  %.55 = add i64 0, 5, !dbg !176
  %.56 = icmp slt i64 %.54, %.55, !dbg !176
  br i1 %.56, label %L5, label %L7, !dbg !176
L5:
  %.57 = load i64, ptr %.52, !dbg !177
  %.58 = getelementptr [5 x i16], ptr %.36, i64 0, i64 %.57, !dbg !177
  %.59 = load i16, ptr %.58, !dbg !177
  %.60 = zext i16 %.59 to i64
  %.61 = trunc i64 %.60 to i16, !dbg !177
  call void @bits16__36f560f7(i16 %.61), !dbg !177
  br label %L6, !dbg !177
L6:
  %.62 = load i64, ptr %.52, !dbg !177
  %.63 = add i64 %.62, 1, !dbg !177
  store i64 %.63, ptr %.52, !dbg !177
  br label %L4, !dbg !177
L7:
  %.65 = add i64 0, 0, !dbg !178
  %.66 = getelementptr [5 x i32], ptr %.64, i64 0, i64 0, !dbg !178
  %.67 = trunc i64 %.65 to i32, !dbg !178
  store i32 %.67, ptr %.66, !dbg !178
  %.68 = add i64 0, 1, !dbg !178
  %.69 = getelementptr [5 x i32], ptr %.64, i64 0, i64 1, !dbg !178
  %.70 = trunc i64 %.68 to i32, !dbg !178
  store i32 %.70, ptr %.69, !dbg !178
  %.71 = add i64 0, 2147483648, !dbg !178
  %.72 = getelementptr [5 x i32], ptr %.64, i64 0, i64 2, !dbg !178
  %.73 = trunc i64 %.71 to i32, !dbg !178
  store i32 %.73, ptr %.72, !dbg !178
  %.74 = add i64 0, 4294967295, !dbg !178
  %.75 = getelementptr [5 x i32], ptr %.64, i64 0, i64 3, !dbg !178
  %.76 = trunc i64 %.74 to i32, !dbg !178
  store i32 %.76, ptr %.75, !dbg !178
  %.77 = add i64 0, 1431655765, !dbg !178
  %.78 = getelementptr [5 x i32], ptr %.64, i64 0, i64 4, !dbg !178
  %.79 = trunc i64 %.77 to i32, !dbg !178
  store i32 %.79, ptr %.78, !dbg !178
  %.81 = add i64 0, 0, !dbg !179
  store i64 %.81, ptr %.80, !dbg !179
  br label %L8, !dbg !179
L8:
  %.82 = load i64, ptr %.80, !dbg !179
  %.83 = add i64 0, 5, !dbg !179
  %.84 = icmp slt i64 %.82, %.83, !dbg !179
  br i1 %.84, label %L9, label %L11, !dbg !179
L9:
  %.85 = load i64, ptr %.80, !dbg !180
  %.86 = getelementptr [5 x i32], ptr %.64, i64 0, i64 %.85, !dbg !180
  %.87 = load i32, ptr %.86, !dbg !180
  %.88 = zext i32 %.87 to i64
  %.89 = trunc i64 %.88 to i32, !dbg !180
  call void @bits32__36f560f7(i32 %.89), !dbg !180
  br label %L10, !dbg !180
L10:
  %.90 = load i64, ptr %.80, !dbg !180
  %.91 = add i64 %.90, 1, !dbg !180
  store i64 %.91, ptr %.80, !dbg !180
  br label %L8, !dbg !180
L11:
  %.93 = add i64 0, 0, !dbg !181
  %.94 = getelementptr [5 x i64], ptr %.92, i64 0, i64 0, !dbg !181
  store i64 %.93, ptr %.94, !dbg !181
  %.95 = add i64 0, 1, !dbg !181
  %.96 = getelementptr [5 x i64], ptr %.92, i64 0, i64 1, !dbg !181
  store i64 %.95, ptr %.96, !dbg !181
  %.97 = add i64 0, -9223372036854775808, !dbg !181
  %.98 = getelementptr [5 x i64], ptr %.92, i64 0, i64 2, !dbg !181
  store i64 %.97, ptr %.98, !dbg !181
  %.99 = add i64 0, -1, !dbg !181
  %.100 = getelementptr [5 x i64], ptr %.92, i64 0, i64 3, !dbg !181
  store i64 %.99, ptr %.100, !dbg !181
  %.101 = add i64 0, 6148914691236517205, !dbg !181
  %.102 = getelementptr [5 x i64], ptr %.92, i64 0, i64 4, !dbg !181
  store i64 %.101, ptr %.102, !dbg !181
  %.104 = add i64 0, 0, !dbg !182
  store i64 %.104, ptr %.103, !dbg !182
  br label %L12, !dbg !182
L12:
  %.105 = load i64, ptr %.103, !dbg !182
  %.106 = add i64 0, 5, !dbg !182
  %.107 = icmp slt i64 %.105, %.106, !dbg !182
  br i1 %.107, label %L13, label %L15, !dbg !182
L13:
  %.108 = load i64, ptr %.103, !dbg !183
  %.109 = getelementptr [5 x i64], ptr %.92, i64 0, i64 %.108, !dbg !183
  %.110 = load i64, ptr %.109, !dbg !183
  call void @bits64__36f560f7(i64 %.110), !dbg !183
  br label %L14, !dbg !183
L14:
  %.111 = load i64, ptr %.103, !dbg !183
  %.112 = add i64 %.111, 1, !dbg !183
  store i64 %.112, ptr %.103, !dbg !183
  br label %L12, !dbg !183
L15:
  ret void, !dbg !183
}

define i16 @swap16__36f560f7(i16 %x.arg) alignstack(16) "no-builtins" !dbg !184 {
entry:
  %.1 = alloca i16, !dbg !185
  store i16 %x.arg, ptr %.1, !dbg !185
  %.2 = load i16, ptr %.1, !dbg !186
  %.3 = zext i16 %.2 to i64
  %.4 = trunc i64 %.3 to i16, !dbg !186
  %.5 = call i16 @llvm.bswap.i16(i16 %.4), !dbg !186
  %.6 = zext i16 %.5 to i64, !dbg !186
  %.7 = trunc i64 %.6 to i16
  ret i16 %.7, !dbg !186
}

define i32 @swap32__36f560f7(i32 %x.arg) alignstack(16) "no-builtins" !dbg !187 {
entry:
  %.1 = alloca i32, !dbg !188
  store i32 %x.arg, ptr %.1, !dbg !188
  %.2 = load i32, ptr %.1, !dbg !189
  %.3 = zext i32 %.2 to i64
  %.4 = trunc i64 %.3 to i32, !dbg !189
  %.5 = call i32 @llvm.bswap.i32(i32 %.4), !dbg !189
  %.6 = zext i32 %.5 to i64, !dbg !189
  %.7 = trunc i64 %.6 to i32
  ret i32 %.7, !dbg !189
}

define i64 @swap64__36f560f7(i64 %x.arg) alignstack(16) "no-builtins" !dbg !190 {
entry:
  %.1 = alloca i64, !dbg !191
  store i64 %x.arg, ptr %.1, !dbg !191
  %.2 = load i64, ptr %.1, !dbg !192
  %.3 = call i64 @llvm.bswap.i64(i64 %.2), !dbg !192
  ret i64 %.3, !dbg !192
}

define void @bswap_rows__36f560f7() alignstack(16) "no-builtins" !dbg !193 {
entry:
  %.1 = getelementptr [7 x i8], ptr @.str.27, i64 0, i64 0, !dbg !194
  %.2 = insertvalue %Span$u8 undef, ptr %.1, 0, !dbg !194
  %.3 = insertvalue %Span$u8 %.2, i64 6, 1, !dbg !194
  %.4 = extractvalue %Span$u8 %.3, 0, !dbg !194
  %.5 = extractvalue %Span$u8 %.3, 1, !dbg !194
  %.6 = insertvalue %StrView undef, ptr %.4, 0, !dbg !194
  %.7 = insertvalue %StrView %.6, i64 %.5, 1, !dbg !194
  call void @say__36f560f7(%StrView %.7), !dbg !194
  %.8 = add i64 0, 4660, !dbg !195
  %.9 = trunc i64 %.8 to i16, !dbg !195
  %.10 = call i16 @swap16__36f560f7(i16 %.9), !dbg !195
  %.11 = zext i16 %.10 to i64
  %.12 = trunc i64 %.11 to i16, !dbg !195
  %.13 = zext i16 %.12 to i64, !dbg !195
  call void @rt_hex(i64 %.13), !dbg !195
  %.14 = add i64 0, 305419896, !dbg !196
  %.15 = trunc i64 %.14 to i32, !dbg !196
  %.16 = call i32 @swap32__36f560f7(i32 %.15), !dbg !196
  %.17 = zext i32 %.16 to i64
  %.18 = trunc i64 %.17 to i32, !dbg !196
  %.19 = zext i32 %.18 to i64, !dbg !196
  call void @rt_hex(i64 %.19), !dbg !196
  %.20 = add i64 0, 81985529216486895, !dbg !197
  %.21 = call i64 @swap64__36f560f7(i64 %.20), !dbg !197
  call void @rt_hex(i64 %.21), !dbg !197
  ret void, !dbg !197
}

define double @f64_of__36f560f7(i64 %bits.arg) alignstack(16) "no-builtins" !dbg !198 {
entry:
  %.1 = alloca i64, !dbg !199
  %.2 = alloca i64, !dbg !200
  %.4 = alloca ptr, !dbg !201
  store i64 %bits.arg, ptr %.1, !dbg !199
  %.3 = load i64, ptr %.1, !dbg !200
  store i64 %.3, ptr %.2, !dbg !200
  store ptr %.2, ptr %.4, !dbg !201
  %.5 = load ptr, ptr %.4, !dbg !202
  %.6 = load double, ptr %.5, !dbg !202
  ret double %.6, !dbg !202
}

define i64 @f64_bits__36f560f7(double %x.arg) alignstack(16) "no-builtins" !dbg !203 {
entry:
  %.1 = alloca double, !dbg !204
  %.2 = alloca double, !dbg !205
  %.4 = alloca ptr, !dbg !206
  store double %x.arg, ptr %.1, !dbg !204
  %.3 = load double, ptr %.1, !dbg !205
  store double %.3, ptr %.2, !dbg !205
  store ptr %.2, ptr %.4, !dbg !206
  %.5 = load ptr, ptr %.4, !dbg !207
  %.6 = load i64, ptr %.5, !dbg !207
  ret i64 %.6, !dbg !207
}

define float @f32_of__36f560f7(i32 %bits.arg) alignstack(16) "no-builtins" !dbg !208 {
entry:
  %.1 = alloca i32, !dbg !209
  %.2 = alloca i32, !dbg !210
  %.6 = alloca ptr, !dbg !211
  store i32 %bits.arg, ptr %.1, !dbg !209
  %.3 = load i32, ptr %.1, !dbg !210
  %.4 = zext i32 %.3 to i64
  %.5 = trunc i64 %.4 to i32
  store i32 %.5, ptr %.2, !dbg !210
  store ptr %.2, ptr %.6, !dbg !211
  %.7 = load ptr, ptr %.6, !dbg !212
  %.8 = load float, ptr %.7, !dbg !212
  ret float %.8, !dbg !212
}

define i64 @f32_bits__36f560f7(float %x.arg) alignstack(16) "no-builtins" !dbg !213 {
entry:
  %.1 = alloca float, !dbg !214
  %.2 = alloca float, !dbg !215
  %.4 = alloca ptr, !dbg !216
  store float %x.arg, ptr %.1, !dbg !214
  %.3 = load float, ptr %.1, !dbg !215
  store float %.3, ptr %.2, !dbg !215
  store ptr %.2, ptr %.4, !dbg !216
  %.5 = load ptr, ptr %.4, !dbg !217
  %.6 = load i32, ptr %.5, !dbg !217
  %.7 = zext i32 %.6 to i64, !dbg !217
  %.8 = trunc i64 %.7 to i32, !dbg !217
  %.9 = zext i32 %.8 to i64, !dbg !217
  ret i64 %.9, !dbg !217
}

define double @abs64__36f560f7(double %x.arg) alignstack(16) "no-builtins" !dbg !218 {
entry:
  %.1 = alloca double, !dbg !219
  store double %x.arg, ptr %.1, !dbg !219
  %.2 = load double, ptr %.1, !dbg !220
  %.3 = call double @llvm.fabs.f64(double %.2), !dbg !220
  ret double %.3, !dbg !220
}

define float @abs32__36f560f7(float %x.arg) alignstack(16) "no-builtins" !dbg !221 {
entry:
  %.1 = alloca float, !dbg !222
  store float %x.arg, ptr %.1, !dbg !222
  %.2 = load float, ptr %.1, !dbg !223
  %.3 = call float @llvm.fabs.f32(float %.2), !dbg !223
  ret float %.3, !dbg !223
}

define void @fabs_rows__36f560f7() alignstack(16) "no-builtins" !dbg !224 {
entry:
  %.8 = alloca [4 x i64], !dbg !226
  %.17 = alloca i64, !dbg !227
  %.22 = alloca double, !dbg !228
  %.32 = alloca [4 x i32], !dbg !230
  %.45 = alloca i64, !dbg !231
  %.50 = alloca float, !dbg !232
  %.1 = getelementptr [6 x i8], ptr @.str.28, i64 0, i64 0, !dbg !225
  %.2 = insertvalue %Span$u8 undef, ptr %.1, 0, !dbg !225
  %.3 = insertvalue %Span$u8 %.2, i64 5, 1, !dbg !225
  %.4 = extractvalue %Span$u8 %.3, 0, !dbg !225
  %.5 = extractvalue %Span$u8 %.3, 1, !dbg !225
  %.6 = insertvalue %StrView undef, ptr %.4, 0, !dbg !225
  %.7 = insertvalue %StrView %.6, i64 %.5, 1, !dbg !225
  call void @say__36f560f7(%StrView %.7), !dbg !225
  %.9 = add i64 0, -9223372036854775808, !dbg !226
  %.10 = getelementptr [4 x i64], ptr %.8, i64 0, i64 0, !dbg !226
  store i64 %.9, ptr %.10, !dbg !226
  %.11 = add i64 0, 9221120237041090560, !dbg !226
  %.12 = getelementptr [4 x i64], ptr %.8, i64 0, i64 1, !dbg !226
  store i64 %.11, ptr %.12, !dbg !226
  %.13 = add i64 0, 9218868437227405312, !dbg !226
  %.14 = getelementptr [4 x i64], ptr %.8, i64 0, i64 2, !dbg !226
  store i64 %.13, ptr %.14, !dbg !226
  %.15 = add i64 0, -4503599627370496, !dbg !226
  %.16 = getelementptr [4 x i64], ptr %.8, i64 0, i64 3, !dbg !226
  store i64 %.15, ptr %.16, !dbg !226
  %.18 = add i64 0, 0, !dbg !227
  store i64 %.18, ptr %.17, !dbg !227
  br label %L0, !dbg !227
L0:
  %.19 = load i64, ptr %.17, !dbg !227
  %.20 = add i64 0, 4, !dbg !227
  %.21 = icmp slt i64 %.19, %.20, !dbg !227
  br i1 %.21, label %L1, label %L3, !dbg !227
L1:
  %.23 = load i64, ptr %.17, !dbg !228
  %.24 = getelementptr [4 x i64], ptr %.8, i64 0, i64 %.23, !dbg !228
  %.25 = load i64, ptr %.24, !dbg !228
  %.26 = call double @f64_of__36f560f7(i64 %.25), !dbg !228
  store double %.26, ptr %.22, !dbg !228
  %.27 = load double, ptr %.22, !dbg !229
  %.28 = call double @abs64__36f560f7(double %.27), !dbg !229
  %.29 = call i64 @f64_bits__36f560f7(double %.28), !dbg !229
  call void @rt_hex(i64 %.29), !dbg !229
  br label %L2, !dbg !229
L2:
  %.30 = load i64, ptr %.17, !dbg !229
  %.31 = add i64 %.30, 1, !dbg !229
  store i64 %.31, ptr %.17, !dbg !229
  br label %L0, !dbg !229
L3:
  %.33 = add i64 0, 2147483648, !dbg !230
  %.34 = getelementptr [4 x i32], ptr %.32, i64 0, i64 0, !dbg !230
  %.35 = trunc i64 %.33 to i32, !dbg !230
  store i32 %.35, ptr %.34, !dbg !230
  %.36 = add i64 0, 2143289344, !dbg !230
  %.37 = getelementptr [4 x i32], ptr %.32, i64 0, i64 1, !dbg !230
  %.38 = trunc i64 %.36 to i32, !dbg !230
  store i32 %.38, ptr %.37, !dbg !230
  %.39 = add i64 0, 2139095040, !dbg !230
  %.40 = getelementptr [4 x i32], ptr %.32, i64 0, i64 2, !dbg !230
  %.41 = trunc i64 %.39 to i32, !dbg !230
  store i32 %.41, ptr %.40, !dbg !230
  %.42 = add i64 0, 4286578688, !dbg !230
  %.43 = getelementptr [4 x i32], ptr %.32, i64 0, i64 3, !dbg !230
  %.44 = trunc i64 %.42 to i32, !dbg !230
  store i32 %.44, ptr %.43, !dbg !230
  %.46 = add i64 0, 0, !dbg !231
  store i64 %.46, ptr %.45, !dbg !231
  br label %L4, !dbg !231
L4:
  %.47 = load i64, ptr %.45, !dbg !231
  %.48 = add i64 0, 4, !dbg !231
  %.49 = icmp slt i64 %.47, %.48, !dbg !231
  br i1 %.49, label %L5, label %L7, !dbg !231
L5:
  %.51 = load i64, ptr %.45, !dbg !232
  %.52 = getelementptr [4 x i32], ptr %.32, i64 0, i64 %.51, !dbg !232
  %.53 = load i32, ptr %.52, !dbg !232
  %.54 = zext i32 %.53 to i64
  %.55 = trunc i64 %.54 to i32, !dbg !232
  %.56 = call float @f32_of__36f560f7(i32 %.55), !dbg !232
  store float %.56, ptr %.50, !dbg !232
  %.57 = load float, ptr %.50, !dbg !233
  %.58 = call float @abs32__36f560f7(float %.57), !dbg !233
  %.59 = call i64 @f32_bits__36f560f7(float %.58), !dbg !233
  call void @rt_hex(i64 %.59), !dbg !233
  br label %L6, !dbg !233
L6:
  %.60 = load i64, ptr %.45, !dbg !233
  %.61 = add i64 %.60, 1, !dbg !233
  store i64 %.61, ptr %.45, !dbg !233
  br label %L4, !dbg !233
L7:
  ret void, !dbg !233
}

define void @round64__36f560f7(double %x.arg) alignstack(16) "no-builtins" !dbg !234 {
entry:
  %.1 = alloca double, !dbg !235
  store double %x.arg, ptr %.1, !dbg !235
  %.2 = load double, ptr %.1, !dbg !236
  %.3 = call double @llvm.fabs.f64(double %.2), !dbg !236
  %.4 = fcmp uge double %.3, 4503599627370496.0, !dbg !236
  %.5 = select i1 %.4, double 0.0, double %.2, !dbg !236
  %.6 = fptosi double %.5 to i64, !dbg !236
  %.7 = sitofp i64 %.6 to double, !dbg !236
  %.8 = fcmp ogt double %.7, %.5, !dbg !236
  %.9 = fsub double %.7, 1.0, !dbg !236
  %.10 = select i1 %.8, double %.9, double %.7, !dbg !236
  %.11 = call double @llvm.copysign.f64(double %.10, double %.2), !dbg !236
  %.12 = select i1 %.4, double %.2, double %.11, !dbg !236
  %.13 = call i64 @f64_bits__36f560f7(double %.12), !dbg !236
  call void @rt_hex(i64 %.13), !dbg !236
  %.14 = load double, ptr %.1, !dbg !237
  %.15 = call double @llvm.fabs.f64(double %.14), !dbg !237
  %.16 = fcmp uge double %.15, 4503599627370496.0, !dbg !237
  %.17 = select i1 %.16, double 0.0, double %.14, !dbg !237
  %.18 = fptosi double %.17 to i64, !dbg !237
  %.19 = sitofp i64 %.18 to double, !dbg !237
  %.20 = fcmp olt double %.19, %.17, !dbg !237
  %.21 = fadd double %.19, 1.0, !dbg !237
  %.22 = select i1 %.20, double %.21, double %.19, !dbg !237
  %.23 = call double @llvm.copysign.f64(double %.22, double %.14), !dbg !237
  %.24 = select i1 %.16, double %.14, double %.23, !dbg !237
  %.25 = call i64 @f64_bits__36f560f7(double %.24), !dbg !237
  call void @rt_hex(i64 %.25), !dbg !237
  %.26 = load double, ptr %.1, !dbg !238
  %.27 = call double @llvm.fabs.f64(double %.26), !dbg !238
  %.28 = fcmp uge double %.27, 4503599627370496.0, !dbg !238
  %.29 = select i1 %.28, double 0.0, double %.27, !dbg !238
  %.30 = fptosi double %.29 to i64, !dbg !238
  %.31 = sitofp i64 %.30 to double, !dbg !238
  %.32 = fsub double %.29, %.31, !dbg !238
  %.33 = fcmp oge double %.32, 0.5, !dbg !238
  %.34 = fadd double %.31, 1.0, !dbg !238
  %.35 = select i1 %.33, double %.34, double %.31, !dbg !238
  %.36 = call double @llvm.copysign.f64(double %.35, double %.26), !dbg !238
  %.37 = select i1 %.28, double %.26, double %.36, !dbg !238
  %.38 = call i64 @f64_bits__36f560f7(double %.37), !dbg !238
  call void @rt_hex(i64 %.38), !dbg !238
  %.39 = load double, ptr %.1, !dbg !239
  %.40 = call double @llvm.fabs.f64(double %.39), !dbg !239
  %.41 = fcmp uge double %.40, 4503599627370496.0, !dbg !239
  %.42 = select i1 %.41, double 0.0, double %.39, !dbg !239
  %.43 = fptosi double %.42 to i64, !dbg !239
  %.44 = sitofp i64 %.43 to double, !dbg !239
  %.45 = call double @llvm.copysign.f64(double %.44, double %.39), !dbg !239
  %.46 = select i1 %.41, double %.39, double %.45, !dbg !239
  %.47 = call i64 @f64_bits__36f560f7(double %.46), !dbg !239
  call void @rt_hex(i64 %.47), !dbg !239
  ret void, !dbg !239
}

define void @round32__36f560f7(float %x.arg) alignstack(16) "no-builtins" !dbg !240 {
entry:
  %.1 = alloca float, !dbg !241
  store float %x.arg, ptr %.1, !dbg !241
  %.2 = load float, ptr %.1, !dbg !242
  %.3 = call float @llvm.fabs.f32(float %.2), !dbg !242
  %.4 = fcmp uge float %.3, 8388608.0, !dbg !242
  %.5 = select i1 %.4, float 0.0, float %.2, !dbg !242
  %.6 = fptosi float %.5 to i64, !dbg !242
  %.7 = sitofp i64 %.6 to float, !dbg !242
  %.8 = fcmp ogt float %.7, %.5, !dbg !242
  %.9 = fsub float %.7, 1.0, !dbg !242
  %.10 = select i1 %.8, float %.9, float %.7, !dbg !242
  %.11 = call float @llvm.copysign.f32(float %.10, float %.2), !dbg !242
  %.12 = select i1 %.4, float %.2, float %.11, !dbg !242
  %.13 = call i64 @f32_bits__36f560f7(float %.12), !dbg !242
  call void @rt_hex(i64 %.13), !dbg !242
  %.14 = load float, ptr %.1, !dbg !243
  %.15 = call float @llvm.fabs.f32(float %.14), !dbg !243
  %.16 = fcmp uge float %.15, 8388608.0, !dbg !243
  %.17 = select i1 %.16, float 0.0, float %.14, !dbg !243
  %.18 = fptosi float %.17 to i64, !dbg !243
  %.19 = sitofp i64 %.18 to float, !dbg !243
  %.20 = fcmp olt float %.19, %.17, !dbg !243
  %.21 = fadd float %.19, 1.0, !dbg !243
  %.22 = select i1 %.20, float %.21, float %.19, !dbg !243
  %.23 = call float @llvm.copysign.f32(float %.22, float %.14), !dbg !243
  %.24 = select i1 %.16, float %.14, float %.23, !dbg !243
  %.25 = call i64 @f32_bits__36f560f7(float %.24), !dbg !243
  call void @rt_hex(i64 %.25), !dbg !243
  %.26 = load float, ptr %.1, !dbg !244
  %.27 = call float @llvm.fabs.f32(float %.26), !dbg !244
  %.28 = fcmp uge float %.27, 8388608.0, !dbg !244
  %.29 = select i1 %.28, float 0.0, float %.27, !dbg !244
  %.30 = fptosi float %.29 to i64, !dbg !244
  %.31 = sitofp i64 %.30 to float, !dbg !244
  %.32 = fsub float %.29, %.31, !dbg !244
  %.33 = fcmp oge float %.32, 0.5, !dbg !244
  %.34 = fadd float %.31, 1.0, !dbg !244
  %.35 = select i1 %.33, float %.34, float %.31, !dbg !244
  %.36 = call float @llvm.copysign.f32(float %.35, float %.26), !dbg !244
  %.37 = select i1 %.28, float %.26, float %.36, !dbg !244
  %.38 = call i64 @f32_bits__36f560f7(float %.37), !dbg !244
  call void @rt_hex(i64 %.38), !dbg !244
  %.39 = load float, ptr %.1, !dbg !245
  %.40 = call float @llvm.fabs.f32(float %.39), !dbg !245
  %.41 = fcmp uge float %.40, 8388608.0, !dbg !245
  %.42 = select i1 %.41, float 0.0, float %.39, !dbg !245
  %.43 = fptosi float %.42 to i64, !dbg !245
  %.44 = sitofp i64 %.43 to float, !dbg !245
  %.45 = call float @llvm.copysign.f32(float %.44, float %.39), !dbg !245
  %.46 = select i1 %.41, float %.39, float %.45, !dbg !245
  %.47 = call i64 @f32_bits__36f560f7(float %.46), !dbg !245
  call void @rt_hex(i64 %.47), !dbg !245
  ret void, !dbg !245
}

define void @round_rows__36f560f7() alignstack(16) "no-builtins" !dbg !246 {
entry:
  %.8 = alloca i64, !dbg !248
  %.26 = alloca i64, !dbg !251
  %.1 = getelementptr [28 x i8], ptr @.str.29, i64 0, i64 0, !dbg !247
  %.2 = insertvalue %Span$u8 undef, ptr %.1, 0, !dbg !247
  %.3 = insertvalue %Span$u8 %.2, i64 27, 1, !dbg !247
  %.4 = extractvalue %Span$u8 %.3, 0, !dbg !247
  %.5 = extractvalue %Span$u8 %.3, 1, !dbg !247
  %.6 = insertvalue %StrView undef, ptr %.4, 0, !dbg !247
  %.7 = insertvalue %StrView %.6, i64 %.5, 1, !dbg !247
  call void @say__36f560f7(%StrView %.7), !dbg !247
  %.9 = add i64 0, 0, !dbg !248
  store i64 %.9, ptr %.8, !dbg !248
  br label %L0, !dbg !248
L0:
  %.10 = load i64, ptr %.8, !dbg !248
  %.11 = add i64 0, 12, !dbg !248
  %.12 = icmp slt i64 %.10, %.11, !dbg !248
  br i1 %.12, label %L1, label %L3, !dbg !248
L1:
  %.13 = load i64, ptr %.8, !dbg !249
  %.14 = getelementptr [12 x i64], ptr @ROUND_F64, i64 0, i64 %.13, !dbg !249
  %.15 = load i64, ptr %.14, !dbg !249
  %.16 = call double @f64_of__36f560f7(i64 %.15), !dbg !249
  call void @round64__36f560f7(double %.16), !dbg !249
  br label %L2, !dbg !249
L2:
  %.17 = load i64, ptr %.8, !dbg !249
  %.18 = add i64 %.17, 1, !dbg !249
  store i64 %.18, ptr %.8, !dbg !249
  br label %L0, !dbg !249
L3:
  %.19 = getelementptr [28 x i8], ptr @.str.30, i64 0, i64 0, !dbg !250
  %.20 = insertvalue %Span$u8 undef, ptr %.19, 0, !dbg !250
  %.21 = insertvalue %Span$u8 %.20, i64 27, 1, !dbg !250
  %.22 = extractvalue %Span$u8 %.21, 0, !dbg !250
  %.23 = extractvalue %Span$u8 %.21, 1, !dbg !250
  %.24 = insertvalue %StrView undef, ptr %.22, 0, !dbg !250
  %.25 = insertvalue %StrView %.24, i64 %.23, 1, !dbg !250
  call void @say__36f560f7(%StrView %.25), !dbg !250
  %.27 = add i64 0, 0, !dbg !251
  store i64 %.27, ptr %.26, !dbg !251
  br label %L4, !dbg !251
L4:
  %.28 = load i64, ptr %.26, !dbg !251
  %.29 = add i64 0, 12, !dbg !251
  %.30 = icmp slt i64 %.28, %.29, !dbg !251
  br i1 %.30, label %L5, label %L7, !dbg !251
L5:
  %.31 = load i64, ptr %.26, !dbg !252
  %.32 = getelementptr [12 x i32], ptr @ROUND_F32, i64 0, i64 %.31, !dbg !252
  %.33 = load i32, ptr %.32, !dbg !252
  %.34 = zext i32 %.33 to i64
  %.35 = trunc i64 %.34 to i32, !dbg !252
  %.36 = call float @f32_of__36f560f7(i32 %.35), !dbg !252
  call void @round32__36f560f7(float %.36), !dbg !252
  br label %L6, !dbg !252
L6:
  %.37 = load i64, ptr %.26, !dbg !252
  %.38 = add i64 %.37, 1, !dbg !252
  store i64 %.38, ptr %.26, !dbg !252
  br label %L4, !dbg !252
L7:
  ret void, !dbg !252
}

define void @sat64__36f560f7(double %x.arg) alignstack(16) "no-builtins" !dbg !253 {
entry:
  %.1 = alloca double, !dbg !254
  store double %x.arg, ptr %.1, !dbg !254
  %.2 = load double, ptr %.1, !dbg !255
  %.3 = call i8 @llvm.fptosi.sat.i8.f64(double %.2), !dbg !255
  %.4 = sext i8 %.3 to i64, !dbg !255
  %.5 = trunc i64 %.4 to i8, !dbg !255
  %.6 = sext i8 %.5 to i64, !dbg !255
  call void @put__36f560f7(i64 %.6), !dbg !255
  %.7 = load double, ptr %.1, !dbg !256
  %.8 = call i16 @llvm.fptosi.sat.i16.f64(double %.7), !dbg !256
  %.9 = sext i16 %.8 to i64, !dbg !256
  %.10 = trunc i64 %.9 to i16, !dbg !256
  %.11 = sext i16 %.10 to i64, !dbg !256
  call void @put__36f560f7(i64 %.11), !dbg !256
  %.12 = load double, ptr %.1, !dbg !257
  %.13 = call i32 @llvm.fptosi.sat.i32.f64(double %.12), !dbg !257
  %.14 = sext i32 %.13 to i64, !dbg !257
  %.15 = trunc i64 %.14 to i32, !dbg !257
  %.16 = sext i32 %.15 to i64, !dbg !257
  call void @put__36f560f7(i64 %.16), !dbg !257
  %.17 = load double, ptr %.1, !dbg !258
  %.18 = call i64 @llvm.fptosi.sat.i64.f64(double %.17), !dbg !258
  call void @put__36f560f7(i64 %.18), !dbg !258
  %.19 = load double, ptr %.1, !dbg !259
  %.20 = call i8 @llvm.fptoui.sat.i8.f64(double %.19), !dbg !259
  %.21 = zext i8 %.20 to i64, !dbg !259
  %.22 = trunc i64 %.21 to i8, !dbg !259
  %.23 = zext i8 %.22 to i64, !dbg !259
  call void @rt_hex(i64 %.23), !dbg !259
  %.24 = load double, ptr %.1, !dbg !260
  %.25 = call i16 @llvm.fptoui.sat.i16.f64(double %.24), !dbg !260
  %.26 = zext i16 %.25 to i64, !dbg !260
  %.27 = trunc i64 %.26 to i16, !dbg !260
  %.28 = zext i16 %.27 to i64, !dbg !260
  call void @rt_hex(i64 %.28), !dbg !260
  %.29 = load double, ptr %.1, !dbg !261
  %.30 = call i32 @llvm.fptoui.sat.i32.f64(double %.29), !dbg !261
  %.31 = zext i32 %.30 to i64, !dbg !261
  %.32 = trunc i64 %.31 to i32, !dbg !261
  %.33 = zext i32 %.32 to i64, !dbg !261
  call void @rt_hex(i64 %.33), !dbg !261
  %.34 = load double, ptr %.1, !dbg !262
  %.35 = call i64 @llvm.fptoui.sat.i64.f64(double %.34), !dbg !262
  call void @rt_hex(i64 %.35), !dbg !262
  ret void, !dbg !262
}

define void @sat32__36f560f7(float %x.arg) alignstack(16) "no-builtins" !dbg !263 {
entry:
  %.1 = alloca float, !dbg !264
  store float %x.arg, ptr %.1, !dbg !264
  %.2 = load float, ptr %.1, !dbg !265
  %.3 = call i8 @llvm.fptosi.sat.i8.f32(float %.2), !dbg !265
  %.4 = sext i8 %.3 to i64, !dbg !265
  %.5 = trunc i64 %.4 to i8, !dbg !265
  %.6 = sext i8 %.5 to i64, !dbg !265
  call void @put__36f560f7(i64 %.6), !dbg !265
  %.7 = load float, ptr %.1, !dbg !266
  %.8 = call i16 @llvm.fptosi.sat.i16.f32(float %.7), !dbg !266
  %.9 = sext i16 %.8 to i64, !dbg !266
  %.10 = trunc i64 %.9 to i16, !dbg !266
  %.11 = sext i16 %.10 to i64, !dbg !266
  call void @put__36f560f7(i64 %.11), !dbg !266
  %.12 = load float, ptr %.1, !dbg !267
  %.13 = call i32 @llvm.fptosi.sat.i32.f32(float %.12), !dbg !267
  %.14 = sext i32 %.13 to i64, !dbg !267
  %.15 = trunc i64 %.14 to i32, !dbg !267
  %.16 = sext i32 %.15 to i64, !dbg !267
  call void @put__36f560f7(i64 %.16), !dbg !267
  %.17 = load float, ptr %.1, !dbg !268
  %.18 = call i64 @llvm.fptosi.sat.i64.f32(float %.17), !dbg !268
  call void @put__36f560f7(i64 %.18), !dbg !268
  %.19 = load float, ptr %.1, !dbg !269
  %.20 = call i8 @llvm.fptoui.sat.i8.f32(float %.19), !dbg !269
  %.21 = zext i8 %.20 to i64, !dbg !269
  %.22 = trunc i64 %.21 to i8, !dbg !269
  %.23 = zext i8 %.22 to i64, !dbg !269
  call void @rt_hex(i64 %.23), !dbg !269
  %.24 = load float, ptr %.1, !dbg !270
  %.25 = call i16 @llvm.fptoui.sat.i16.f32(float %.24), !dbg !270
  %.26 = zext i16 %.25 to i64, !dbg !270
  %.27 = trunc i64 %.26 to i16, !dbg !270
  %.28 = zext i16 %.27 to i64, !dbg !270
  call void @rt_hex(i64 %.28), !dbg !270
  %.29 = load float, ptr %.1, !dbg !271
  %.30 = call i32 @llvm.fptoui.sat.i32.f32(float %.29), !dbg !271
  %.31 = zext i32 %.30 to i64, !dbg !271
  %.32 = trunc i64 %.31 to i32, !dbg !271
  %.33 = zext i32 %.32 to i64, !dbg !271
  call void @rt_hex(i64 %.33), !dbg !271
  %.34 = load float, ptr %.1, !dbg !272
  %.35 = call i64 @llvm.fptoui.sat.i64.f32(float %.34), !dbg !272
  call void @rt_hex(i64 %.35), !dbg !272
  ret void, !dbg !272
}

define void @sat_rows__36f560f7() alignstack(16) "no-builtins" !dbg !273 {
entry:
  %.8 = alloca i64, !dbg !275
  %.26 = alloca i64, !dbg !278
  %.1 = getelementptr [27 x i8], ptr @.str.31, i64 0, i64 0, !dbg !274
  %.2 = insertvalue %Span$u8 undef, ptr %.1, 0, !dbg !274
  %.3 = insertvalue %Span$u8 %.2, i64 26, 1, !dbg !274
  %.4 = extractvalue %Span$u8 %.3, 0, !dbg !274
  %.5 = extractvalue %Span$u8 %.3, 1, !dbg !274
  %.6 = insertvalue %StrView undef, ptr %.4, 0, !dbg !274
  %.7 = insertvalue %StrView %.6, i64 %.5, 1, !dbg !274
  call void @say__36f560f7(%StrView %.7), !dbg !274
  %.9 = add i64 0, 0, !dbg !275
  store i64 %.9, ptr %.8, !dbg !275
  br label %L0, !dbg !275
L0:
  %.10 = load i64, ptr %.8, !dbg !275
  %.11 = add i64 0, 24, !dbg !275
  %.12 = icmp slt i64 %.10, %.11, !dbg !275
  br i1 %.12, label %L1, label %L3, !dbg !275
L1:
  %.13 = load i64, ptr %.8, !dbg !276
  %.14 = getelementptr [24 x i64], ptr @SAT_F64, i64 0, i64 %.13, !dbg !276
  %.15 = load i64, ptr %.14, !dbg !276
  %.16 = call double @f64_of__36f560f7(i64 %.15), !dbg !276
  call void @sat64__36f560f7(double %.16), !dbg !276
  br label %L2, !dbg !276
L2:
  %.17 = load i64, ptr %.8, !dbg !276
  %.18 = add i64 %.17, 1, !dbg !276
  store i64 %.18, ptr %.8, !dbg !276
  br label %L0, !dbg !276
L3:
  %.19 = getelementptr [27 x i8], ptr @.str.32, i64 0, i64 0, !dbg !277
  %.20 = insertvalue %Span$u8 undef, ptr %.19, 0, !dbg !277
  %.21 = insertvalue %Span$u8 %.20, i64 26, 1, !dbg !277
  %.22 = extractvalue %Span$u8 %.21, 0, !dbg !277
  %.23 = extractvalue %Span$u8 %.21, 1, !dbg !277
  %.24 = insertvalue %StrView undef, ptr %.22, 0, !dbg !277
  %.25 = insertvalue %StrView %.24, i64 %.23, 1, !dbg !277
  call void @say__36f560f7(%StrView %.25), !dbg !277
  %.27 = add i64 0, 0, !dbg !278
  store i64 %.27, ptr %.26, !dbg !278
  br label %L4, !dbg !278
L4:
  %.28 = load i64, ptr %.26, !dbg !278
  %.29 = add i64 0, 20, !dbg !278
  %.30 = icmp slt i64 %.28, %.29, !dbg !278
  br i1 %.30, label %L5, label %L7, !dbg !278
L5:
  %.31 = load i64, ptr %.26, !dbg !279
  %.32 = getelementptr [20 x i32], ptr @SAT_F32, i64 0, i64 %.31, !dbg !279
  %.33 = load i32, ptr %.32, !dbg !279
  %.34 = zext i32 %.33 to i64
  %.35 = trunc i64 %.34 to i32, !dbg !279
  %.36 = call float @f32_of__36f560f7(i32 %.35), !dbg !279
  call void @sat32__36f560f7(float %.36), !dbg !279
  br label %L6, !dbg !279
L6:
  %.37 = load i64, ptr %.26, !dbg !279
  %.38 = add i64 %.37, 1, !dbg !279
  store i64 %.38, ptr %.26, !dbg !279
  br label %L4, !dbg !279
L7:
  ret void, !dbg !279
}

define i32 @main() alignstack(16) "no-builtins" !dbg !280 {
entry:
  call void @overflow_rows__36f560f7(), !dbg !281
  call void @rotate_rows__36f560f7(), !dbg !282
  call void @count_rows__36f560f7(), !dbg !283
  call void @bswap_rows__36f560f7(), !dbg !284
  call void @fabs_rows__36f560f7(), !dbg !285
  call void @round_rows__36f560f7(), !dbg !286
  call void @sat_rows__36f560f7(), !dbg !287
  %.1 = getelementptr [10 x i8], ptr @.str.33, i64 0, i64 0, !dbg !288
  %.2 = insertvalue %Span$u8 undef, ptr %.1, 0, !dbg !288
  %.3 = insertvalue %Span$u8 %.2, i64 9, 1, !dbg !288
  %.4 = extractvalue %Span$u8 %.3, 0, !dbg !288
  %.5 = extractvalue %Span$u8 %.3, 1, !dbg !288
  %.6 = insertvalue %StrView undef, ptr %.4, 0, !dbg !288
  %.7 = insertvalue %StrView %.6, i64 %.5, 1, !dbg !288
  call void @say__36f560f7(%StrView %.7), !dbg !288
  %.8 = add i64 0, 2147483647, !dbg !289
  %.9 = add i64 0, 1, !dbg !289
  %.10 = trunc i64 %.8 to i32, !dbg !289
  %.11 = trunc i64 %.9 to i32, !dbg !289
  %.12 = call i32 @sadd32__36f560f7(i32 %.10, i32 %.11), !dbg !289
  %.13 = sext i32 %.12 to i64
  %.14 = trunc i64 %.13 to i32, !dbg !289
  %.15 = sext i32 %.14 to i64, !dbg !289
  call void @put__36f560f7(i64 %.15), !dbg !289
  %.16 = add i64 0, 0, !dbg !290
  %.17 = trunc i64 %.16 to i32
  ret i32 %.17, !dbg !290
}


@.str.0 = private constant [47 x i8] c"intrin_run.ritz:16:5: integer overflow in `+`\0A\00"
@.str.1 = private constant [47 x i8] c"intrin_run.ritz:18:5: integer overflow in `-`\0A\00"
@.str.2 = private constant [47 x i8] c"intrin_run.ritz:20:5: integer overflow in `*`\0A\00"
@.str.3 = private constant [47 x i8] c"intrin_run.ritz:22:5: integer overflow in `+`\0A\00"
@.str.4 = private constant [47 x i8] c"intrin_run.ritz:24:5: integer overflow in `-`\0A\00"
@.str.5 = private constant [47 x i8] c"intrin_run.ritz:26:5: integer overflow in `*`\0A\00"
@.str.6 = private constant [47 x i8] c"intrin_run.ritz:28:5: integer overflow in `+`\0A\00"
@.str.7 = private constant [47 x i8] c"intrin_run.ritz:30:5: integer overflow in `-`\0A\00"
@.str.8 = private constant [47 x i8] c"intrin_run.ritz:32:5: integer overflow in `*`\0A\00"
@.str.9 = private constant [47 x i8] c"intrin_run.ritz:34:5: integer overflow in `+`\0A\00"
@.str.10 = private constant [47 x i8] c"intrin_run.ritz:36:5: integer overflow in `-`\0A\00"
@.str.11 = private constant [47 x i8] c"intrin_run.ritz:38:5: integer overflow in `*`\0A\00"
@.str.12 = private constant [47 x i8] c"intrin_run.ritz:40:5: integer overflow in `+`\0A\00"
@.str.13 = private constant [47 x i8] c"intrin_run.ritz:42:5: integer overflow in `-`\0A\00"
@.str.14 = private constant [47 x i8] c"intrin_run.ritz:44:5: integer overflow in `*`\0A\00"
@.str.15 = private constant [47 x i8] c"intrin_run.ritz:46:5: integer overflow in `+`\0A\00"
@.str.16 = private constant [47 x i8] c"intrin_run.ritz:48:5: integer overflow in `-`\0A\00"
@.str.17 = private constant [47 x i8] c"intrin_run.ritz:50:5: integer overflow in `*`\0A\00"
@.str.18 = private constant [47 x i8] c"intrin_run.ritz:52:5: integer overflow in `+`\0A\00"
@.str.19 = private constant [47 x i8] c"intrin_run.ritz:54:5: integer overflow in `-`\0A\00"
@.str.20 = private constant [47 x i8] c"intrin_run.ritz:56:5: integer overflow in `*`\0A\00"
@.str.21 = private constant [47 x i8] c"intrin_run.ritz:58:5: integer overflow in `+`\0A\00"
@.str.22 = private constant [47 x i8] c"intrin_run.ritz:60:5: integer overflow in `-`\0A\00"
@.str.23 = private constant [47 x i8] c"intrin_run.ritz:62:5: integer overflow in `*`\0A\00"
@.str.24 = private constant [15 x i8] c"with.overflow\0A\00"
@.str.25 = private constant [11 x i8] c"fshl/fshr\0A\00"
@.str.26 = private constant [17 x i8] c"ctlz/cttz/ctpop\0A\00"
@.str.27 = private constant [7 x i8] c"bswap\0A\00"
@.str.28 = private constant [6 x i8] c"fabs\0A\00"
@.str.29 = private constant [28 x i8] c"floor/ceil/round/trunc f64\0A\00"
@.str.30 = private constant [28 x i8] c"floor/ceil/round/trunc f32\0A\00"
@.str.31 = private constant [27 x i8] c"fptosi.sat/fptoui.sat f64\0A\00"
@.str.32 = private constant [27 x i8] c"fptosi.sat/fptoui.sat f32\0A\00"
@.str.33 = private constant [10 x i8] c"overflow\0A\00"
declare i64 @rt_write(ptr, i64) "no-builtins"
declare void @rt_hex(i64) "no-builtins"

declare i8 @llvm.fshl.i8(i8, i8, i8)
declare i16 @llvm.fshl.i16(i16, i16, i16)
declare i32 @llvm.fshl.i32(i32, i32, i32)
declare i64 @llvm.fshl.i64(i64, i64, i64)
declare i8 @llvm.fshr.i8(i8, i8, i8)
declare i16 @llvm.fshr.i16(i16, i16, i16)
declare i32 @llvm.fshr.i32(i32, i32, i32)
declare i64 @llvm.fshr.i64(i64, i64, i64)
declare i8 @llvm.ctlz.i8(i8, i1)
declare i16 @llvm.ctlz.i16(i16, i1)
declare i32 @llvm.ctlz.i32(i32, i1)
declare i64 @llvm.ctlz.i64(i64, i1)
declare i8 @llvm.cttz.i8(i8, i1)
declare i16 @llvm.cttz.i16(i16, i1)
declare i32 @llvm.cttz.i32(i32, i1)
declare i64 @llvm.cttz.i64(i64, i1)
declare i8 @llvm.ctpop.i8(i8)
declare i16 @llvm.ctpop.i16(i16)
declare i32 @llvm.ctpop.i32(i32)
declare i64 @llvm.ctpop.i64(i64)
declare i16 @llvm.bswap.i16(i16)
declare i32 @llvm.bswap.i32(i32)
declare i64 @llvm.bswap.i64(i64)
declare float @llvm.fabs.f32(float)
declare double @llvm.fabs.f64(double)
declare float @llvm.copysign.f32(float, float)
declare double @llvm.copysign.f64(double, double)
declare i8 @llvm.fptosi.sat.i8.f32(float)
declare i16 @llvm.fptosi.sat.i16.f32(float)
declare i32 @llvm.fptosi.sat.i32.f32(float)
declare i64 @llvm.fptosi.sat.i64.f32(float)
declare i8 @llvm.fptoui.sat.i8.f32(float)
declare i16 @llvm.fptoui.sat.i16.f32(float)
declare i32 @llvm.fptoui.sat.i32.f32(float)
declare i64 @llvm.fptoui.sat.i64.f32(float)
declare i8 @llvm.fptosi.sat.i8.f64(double)
declare i16 @llvm.fptosi.sat.i16.f64(double)
declare i32 @llvm.fptosi.sat.i32.f64(double)
declare i64 @llvm.fptosi.sat.i64.f64(double)
declare i8 @llvm.fptoui.sat.i8.f64(double)
declare i16 @llvm.fptoui.sat.i16.f64(double)
declare i32 @llvm.fptoui.sat.i32.f64(double)
declare i64 @llvm.fptoui.sat.i64.f64(double)
declare { i8, i1 } @llvm.sadd.with.overflow.i8(i8, i8)
declare { i16, i1 } @llvm.sadd.with.overflow.i16(i16, i16)
declare { i32, i1 } @llvm.sadd.with.overflow.i32(i32, i32)
declare { i64, i1 } @llvm.sadd.with.overflow.i64(i64, i64)
declare { i8, i1 } @llvm.uadd.with.overflow.i8(i8, i8)
declare { i16, i1 } @llvm.uadd.with.overflow.i16(i16, i16)
declare { i32, i1 } @llvm.uadd.with.overflow.i32(i32, i32)
declare { i64, i1 } @llvm.uadd.with.overflow.i64(i64, i64)
declare { i8, i1 } @llvm.ssub.with.overflow.i8(i8, i8)
declare { i16, i1 } @llvm.ssub.with.overflow.i16(i16, i16)
declare { i32, i1 } @llvm.ssub.with.overflow.i32(i32, i32)
declare { i64, i1 } @llvm.ssub.with.overflow.i64(i64, i64)
declare { i8, i1 } @llvm.usub.with.overflow.i8(i8, i8)
declare { i16, i1 } @llvm.usub.with.overflow.i16(i16, i16)
declare { i32, i1 } @llvm.usub.with.overflow.i32(i32, i32)
declare { i64, i1 } @llvm.usub.with.overflow.i64(i64, i64)
declare { i8, i1 } @llvm.smul.with.overflow.i8(i8, i8)
declare { i16, i1 } @llvm.smul.with.overflow.i16(i16, i16)
declare { i32, i1 } @llvm.smul.with.overflow.i32(i32, i32)
declare { i64, i1 } @llvm.smul.with.overflow.i64(i64, i64)
declare { i8, i1 } @llvm.umul.with.overflow.i8(i8, i8)
declare { i16, i1 } @llvm.umul.with.overflow.i16(i16, i16)
declare { i32, i1 } @llvm.umul.with.overflow.i32(i32, i32)
declare { i64, i1 } @llvm.umul.with.overflow.i64(i64, i64)
define internal void @__ritz_overflow_trap(ptr %msg, i64 %len) cold noinline noreturn nounwind {
entry:
  %w = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, ptr %msg, i64 %len)
  %x = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1)
  unreachable
}

!llvm.dbg.cu = !{!0}
!llvm.module.flags = !{!4, !5}

!0 = distinct !DICompileUnit(language: DW_LANG_C, file: !1, producer: "ritz1", isOptimized: false, runtimeVersion: 0, emissionKind: FullDebug)
!1 = !DIFile(filename: "intrin_run.ritz", directory: ".")
!2 = !DISubroutineType(types: !3)
!3 = !{}
!4 = !{i32 7, !"Dwarf Version", i32 5}
!5 = !{i32 2, !"Debug Info Version", i32 3}
!6 = distinct !DISubprogram(name: "say", scope: !1, file: !1, line: 8, type: !2, scopeLine: 8, spFlags: DISPFlagDefinition, unit: !0)
!9 = distinct !DISubprogram(name: "put", scope: !1, file: !1, line: 11, type: !2, scopeLine: 11, spFlags: DISPFlagDefinition, unit: !0)
!12 = distinct !DISubprogram(name: "sadd8", scope: !1, file: !1, line: 15, type: !2, scopeLine: 15, spFlags: DISPFlagDefinition, unit: !0)
!15 = distinct !DISubprogram(name: "ssub8", scope: !1, file: !1, line: 17, type: !2, scopeLine: 17, spFlags: DISPFlagDefinition, unit: !0)
!18 = distinct !DISubprogram(name: "smul8", scope: !1, file: !1, line: 19, type: !2, scopeLine: 19, spFlags: DISPFlagDefinition, unit: !0)
!21 = distinct !DISubprogram(name: "uadd8", scope: !1, file: !1, line: 21, type: !2, scopeLine: 21, spFlags: DISPFlagDefinition, unit: !0)
!24 = distinct !DISubprogram(name: "usub8", scope: !1, file: !1, line: 23, type: !2, scopeLine: 23, spFlags: DISPFlagDefinition, unit: !0)
!27 = distinct !DISubprogram(name: "umul8", scope: !1, file: !1, line: 25, type: !2, scopeLine: 25, spFlags: DISPFlagDefinition, unit: !0)
!30 = distinct !DISubprogram(name: "sadd16", scope: !1, file: !1, line: 27, type: !2, scopeLine: 27, spFlags: DISPFlagDefinition, unit: !0)
!33 = distinct !DISubprogram(name: "ssub16", scope: !1, file: !1, line: 29, type: !2, scopeLine: 29, spFlags: DISPFlagDefinition, unit: !0)
!36 = distinct !DISubprogram(name: "smul16", scope: !1, file: !1, line: 31, type: !2, scopeLine: 31, spFlags: DISPFlagDefinition, unit: !0)
!39 = distinct !DISubprogram(name: "uadd16", scope: !1, file: !1, line: 33, type: !2, scopeLine: 33, spFlags: DISPFlagDefinition, unit: !0)
!42 = distinct !DISubprogram(name: "usub16", scope: !1, file: !1, line: 35, type: !2, scopeLine: 35, spFlags: DISPFlagDefinition, unit: !0)
!45 = distinct !DISubprogram(name: "umul16", scope: !1, file: !1, line: 37, type: !2, scopeLine: 37, spFlags: DISPFlagDefinition, unit: !0)
!48 = distinct !DISubprogram(name: "sadd32", scope: !1, file: !1, line: 39, type: !2, scopeLine: 39, spFlags: DISPFlagDefinition, unit: !0)
!51 = distinct !DISubprogram(name: "ssub32", scope: !1, file: !1, line: 41, type: !2, scopeLine: 41, spFlags: DISPFlagDefinition, unit: !0)
!54 = distinct !DISubprogram(name: "smul32", scope: !1, file: !1, line: 43, type: !2, scopeLine: 43, spFlags: DISPFlagDefinition, unit: !0)
!57 = distinct !DISubprogram(name: "uadd32", scope: !1, file: !1, line: 45, type: !2, scopeLine: 45, spFlags: DISPFlagDefinition, unit: !0)
!60 = distinct !DISubprogram(name: "usub32", scope: !1, file: !1, line: 47, type: !2, scopeLine: 47, spFlags: DISPFlagDefinition, unit: !0)
!63 = distinct !DISubprogram(name: "umul32", scope: !1, file: !1, line: 49, type: !2, scopeLine: 49, spFlags: DISPFlagDefinition, unit: !0)
!66 = distinct !DISubprogram(name: "sadd64", scope: !1, file: !1, line: 51, type: !2, scopeLine: 51, spFlags: DISPFlagDefinition, unit: !0)
!69 = distinct !DISubprogram(name: "ssub64", scope: !1, file: !1, line: 53, type: !2, scopeLine: 53, spFlags: DISPFlagDefinition, unit: !0)
!72 = distinct !DISubprogram(name: "smul64", scope: !1, file: !1, line: 55, type: !2, scopeLine: 55, spFlags: DISPFlagDefinition, unit: !0)
!75 = distinct !DISubprogram(name: "uadd64", scope: !1, file: !1, line: 57, type: !2, scopeLine: 57, spFlags: DISPFlagDefinition, unit: !0)
!78 = distinct !DISubprogram(name: "usub64", scope: !1, file: !1, line: 59, type: !2, scopeLine: 59, spFlags: DISPFlagDefinition, unit: !0)
!81 = distinct !DISubprogram(name: "umul64", scope: !1, file: !1, line: 61, type: !2, scopeLine: 61, spFlags: DISPFlagDefinition, unit: !0)
!84 = distinct !DISubprogram(name: "overflow_rows", scope: !1, file: !1, line: 66, type: !2, scopeLine: 66, spFlags: DISPFlagDefinition, unit: !0)
!120 = distinct !DISubprogram(name: "rot8", scope: !1, file: !1, line: 104, type: !2, scopeLine: 104, spFlags: DISPFlagDefinition, unit: !0)
!124 = distinct !DISubprogram(name: "rot16", scope: !1, file: !1, line: 107, type: !2, scopeLine: 107, spFlags: DISPFlagDefinition, unit: !0)
!128 = distinct !DISubprogram(name: "rot32", scope: !1, file: !1, line: 110, type: !2, scopeLine: 110, spFlags: DISPFlagDefinition, unit: !0)
!132 = distinct !DISubprogram(name: "rot64", scope: !1, file: !1, line: 113, type: !2, scopeLine: 113, spFlags: DISPFlagDefinition, unit: !0)
!136 = distinct !DISubprogram(name: "rotate_rows", scope: !1, file: !1, line: 117, type: !2, scopeLine: 117, spFlags: DISPFlagDefinition, unit: !0)
!150 = distinct !DISubprogram(name: "bits8", scope: !1, file: !1, line: 134, type: !2, scopeLine: 134, spFlags: DISPFlagDefinition, unit: !0)
!155 = distinct !DISubprogram(name: "bits16", scope: !1, file: !1, line: 138, type: !2, scopeLine: 138, spFlags: DISPFlagDefinition, unit: !0)
!160 = distinct !DISubprogram(name: "bits32", scope: !1, file: !1, line: 142, type: !2, scopeLine: 142, spFlags: DISPFlagDefinition, unit: !0)
!165 = distinct !DISubprogram(name: "bits64", scope: !1, file: !1, line: 146, type: !2, scopeLine: 146, spFlags: DISPFlagDefinition, unit: !0)
!170 = distinct !DISubprogram(name: "count_rows", scope: !1, file: !1, line: 151, type: !2, scopeLine: 151, spFlags: DISPFlagDefinition, unit: !0)
!184 = distinct !DISubprogram(name: "swap16", scope: !1, file: !1, line: 166, type: !2, scopeLine: 166, spFlags: DISPFlagDefinition, unit: !0)
!187 = distinct !DISubprogram(name: "swap32", scope: !1, file: !1, line: 168, type: !2, scopeLine: 168, spFlags: DISPFlagDefinition, unit: !0)
!190 = distinct !DISubprogram(name: "swap64", scope: !1, file: !1, line: 170, type: !2, scopeLine: 170, spFlags: DISPFlagDefinition, unit: !0)
!193 = distinct !DISubprogram(name: "bswap_rows", scope: !1, file: !1, line: 173, type: !2, scopeLine: 173, spFlags: DISPFlagDefinition, unit: !0)
!198 = distinct !DISubprogram(name: "f64_of", scope: !1, file: !1, line: 180, type: !2, scopeLine: 180, spFlags: DISPFlagDefinition, unit: !0)
!203 = distinct !DISubprogram(name: "f64_bits", scope: !1, file: !1, line: 184, type: !2, scopeLine: 184, spFlags: DISPFlagDefinition, unit: !0)
!208 = distinct !DISubprogram(name: "f32_of", scope: !1, file: !1, line: 188, type: !2, scopeLine: 188, spFlags: DISPFlagDefinition, unit: !0)
!213 = distinct !DISubprogram(name: "f32_bits", scope: !1, file: !1, line: 192, type: !2, scopeLine: 192, spFlags: DISPFlagDefinition, unit: !0)
!218 = distinct !DISubprogram(name: "abs64", scope: !1, file: !1, line: 197, type: !2, scopeLine: 197, spFlags: DISPFlagDefinition, unit: !0)
!221 = distinct !DISubprogram(name: "abs32", scope: !1, file: !1, line: 199, type: !2, scopeLine: 199, spFlags: DISPFlagDefinition, unit: !0)
!224 = distinct !DISubprogram(name: "fabs_rows", scope: !1, file: !1, line: 202, type: !2, scopeLine: 202, spFlags: DISPFlagDefinition, unit: !0)
!234 = distinct !DISubprogram(name: "round64", scope: !1, file: !1, line: 215, type: !2, scopeLine: 215, spFlags: DISPFlagDefinition, unit: !0)
!240 = distinct !DISubprogram(name: "round32", scope: !1, file: !1, line: 220, type: !2, scopeLine: 220, spFlags: DISPFlagDefinition, unit: !0)
!246 = distinct !DISubprogram(name: "round_rows", scope: !1, file: !1, line: 236, type: !2, scopeLine: 236, spFlags: DISPFlagDefinition, unit: !0)
!253 = distinct !DISubprogram(name: "sat64", scope: !1, file: !1, line: 245, type: !2, scopeLine: 245, spFlags: DISPFlagDefinition, unit: !0)
!263 = distinct !DISubprogram(name: "sat32", scope: !1, file: !1, line: 254, type: !2, scopeLine: 254, spFlags: DISPFlagDefinition, unit: !0)
!273 = distinct !DISubprogram(name: "sat_rows", scope: !1, file: !1, line: 269, type: !2, scopeLine: 269, spFlags: DISPFlagDefinition, unit: !0)
!280 = distinct !DISubprogram(name: "main", scope: !1, file: !1, line: 277, type: !2, scopeLine: 277, spFlags: DISPFlagDefinition, unit: !0)
!7 = !DILocation(line: 8, column: 1, scope: !6)
!8 = !DILocation(line: 9, column: 5, scope: !6)
!10 = !DILocation(line: 11, column: 1, scope: !9)
!11 = !DILocation(line: 12, column: 5, scope: !9)
!13 = !DILocation(line: 15, column: 1, scope: !12)
!14 = !DILocation(line: 16, column: 5, scope: !12)
!16 = !DILocation(line: 17, column: 1, scope: !15)
!17 = !DILocation(line: 18, column: 5, scope: !15)
!19 = !DILocation(line: 19, column: 1, scope: !18)
!20 = !DILocation(line: 20, column: 5, scope: !18)
!22 = !DILocation(line: 21, column: 1, scope: !21)
!23 = !DILocation(line: 22, column: 5, scope: !21)
!25 = !DILocation(line: 23, column: 1, scope: !24)
!26 = !DILocation(line: 24, column: 5, scope: !24)
!28 = !DILocation(line: 25, column: 1, scope: !27)
!29 = !DILocation(line: 26, column: 5, scope: !27)
!31 = !DILocation(line: 27, column: 1, scope: !30)
!32 = !DILocation(line: 28, column: 5, scope: !30)
!34 = !DILocation(line: 29, column: 1, scope: !33)
!35 = !DILocation(line: 30, column: 5, scope: !33)
!37 = !DILocation(line: 31, column: 1, scope: !36)
!38 = !DILocation(line: 32, column: 5, scope: !36)
!40 = !DILocation(line: 33, column: 1, scope: !39)
!41 = !DILocation(line: 34, column: 5, scope: !39)
!43 = !DILocation(line: 35, column: 1, scope: !42)
!44 = !DILocation(line: 36, column: 5, scope: !42)
!46 = !DILocation(line: 37, column: 1, scope: !45)
!47 = !DILocation(line: 38, column: 5, scope: !45)
!49 = !DILocation(line: 39, column: 1, scope: !48)
!50 = !DILocation(line: 40, column: 5, scope: !48)
!52 = !DILocation(line: 41, column: 1, scope: !51)
!53 = !DILocation(line: 42, column: 5, scope: !51)
!55 = !DILocation(line: 43, column: 1, scope: !54)
!56 = !DILocation(line: 44, column: 5, scope: !54)
!58 = !DILocation(line: 45, column: 1, scope: !57)
!59 = !DILocation(line: 46, column: 5, scope: !57)
!61 = !DILocation(line: 47, column: 1, scope: !60)
!62 = !DILocation(line: 48, column: 5, scope: !60)
!64 = !DILocation(line: 49, column: 1, scope: !63)
!65 = !DILocation(line: 50, column: 5, scope: !63)
!67 = !DILocation(line: 51, column: 1, scope: !66)
!68 = !DILocation(line: 52, column: 5, scope: !66)
!70 = !DILocation(line: 53, column: 1, scope: !69)
!71 = !DILocation(line: 54, column: 5, scope: !69)
!73 = !DILocation(line: 55, column: 1, scope: !72)
!74 = !DILocation(line: 56, column: 5, scope: !72)
!76 = !DILocation(line: 57, column: 1, scope: !75)
!77 = !DILocation(line: 58, column: 5, scope: !75)
!79 = !DILocation(line: 59, column: 1, scope: !78)
!80 = !DILocation(line: 60, column: 5, scope: !78)
!82 = !DILocation(line: 61, column: 1, scope: !81)
!83 = !DILocation(line: 62, column: 5, scope: !81)
!85 = !DILocation(line: 67, column: 5, scope: !84)
!86 = !DILocation(line: 68, column: 5, scope: !84)
!87 = !DILocation(line: 69, column: 5, scope: !84)
!88 = !DILocation(line: 70, column: 5, scope: !84)
!89 = !DILocation(line: 71, column: 5, scope: !84)
!90 = !DILocation(line: 72, column: 5, scope: !84)
!91 = !DILocation(line: 73, column: 5, scope: !84)
!92 = !DILocation(line: 74, column: 5, scope: !84)
!93 = !DILocation(line: 75, column: 5, scope: !84)
!94 = !DILocation(line: 76, column: 5, scope: !84)
!95 = !DILocation(line: 77, column: 5, scope: !84)
!96 = !DILocation(line: 78, column: 5, scope: !84)
!97 = !DILocation(line: 79, column: 5, scope: !84)
!98 = !DILocation(line: 80, column: 5, scope: !84)
!99 = !DILocation(line: 81, column: 5, scope: !84)
!100 = !DILocation(line: 82, column: 5, scope: !84)
!101 = !DILocation(line: 83, column: 5, scope: !84)
!102 = !DILocation(line: 84, column: 5, scope: !84)
!103 = !DILocation(line: 85, column: 5, scope: !84)
!104 = !DILocation(line: 86, column: 5, scope: !84)
!105 = !DILocation(line: 87, column: 5, scope: !84)
!106 = !DILocation(line: 88, column: 5, scope: !84)
!107 = !DILocation(line: 89, column: 5, scope: !84)
!108 = !DILocation(line: 90, column: 5, scope: !84)
!109 = !DILocation(line: 91, column: 5, scope: !84)
!110 = !DILocation(line: 92, column: 5, scope: !84)
!111 = !DILocation(line: 93, column: 5, scope: !84)
!112 = !DILocation(line: 94, column: 5, scope: !84)
!113 = !DILocation(line: 95, column: 5, scope: !84)
!114 = !DILocation(line: 96, column: 5, scope: !84)
!115 = !DILocation(line: 97, column: 5, scope: !84)
!116 = !DILocation(line: 98, column: 5, scope: !84)
!117 = !DILocation(line: 99, column: 5, scope: !84)
!118 = !DILocation(line: 100, column: 5, scope: !84)
!119 = !DILocation(line: 101, column: 5, scope: !84)
!121 = !DILocation(line: 104, column: 1, scope: !120)
!122 = !DILocation(line: 105, column: 5, scope: !120)
!123 = !DILocation(line: 106, column: 5, scope: !120)
!125 = !DILocation(line: 107, column: 1, scope: !124)
!126 = !DILocation(line: 108, column: 5, scope: !124)
!127 = !DILocation(line: 109, column: 5, scope: !124)
!129 = !DILocation(line: 110, column: 1, scope: !128)
!130 = !DILocation(line: 111, column: 5, scope: !128)
!131 = !DILocation(line: 112, column: 5, scope: !128)
!133 = !DILocation(line: 113, column: 1, scope: !132)
!134 = !DILocation(line: 114, column: 5, scope: !132)
!135 = !DILocation(line: 115, column: 5, scope: !132)
!137 = !DILocation(line: 118, column: 5, scope: !136)
!138 = !DILocation(line: 119, column: 5, scope: !136)
!139 = !DILocation(line: 120, column: 5, scope: !136)
!140 = !DILocation(line: 121, column: 9, scope: !136)
!141 = !DILocation(line: 122, column: 5, scope: !136)
!142 = !DILocation(line: 123, column: 5, scope: !136)
!143 = !DILocation(line: 124, column: 9, scope: !136)
!144 = !DILocation(line: 125, column: 5, scope: !136)
!145 = !DILocation(line: 126, column: 5, scope: !136)
!146 = !DILocation(line: 127, column: 9, scope: !136)
!147 = !DILocation(line: 128, column: 5, scope: !136)
!148 = !DILocation(line: 129, column: 5, scope: !136)
!149 = !DILocation(line: 130, column: 9, scope: !136)
!151 = !DILocation(line: 134, column: 1, scope: !150)
!152 = !DILocation(line: 135, column: 5, scope: !150)
!153 = !DILocation(line: 136, column: 5, scope: !150)
!154 = !DILocation(line: 137, column: 5, scope: !150)
!156 = !DILocation(line: 138, column: 1, scope: !155)
!157 = !DILocation(line: 139, column: 5, scope: !155)
!158 = !DILocation(line: 140, column: 5, scope: !155)
!159 = !DILocation(line: 141, column: 5, scope: !155)
!161 = !DILocation(line: 142, column: 1, scope: !160)
!162 = !DILocation(line: 143, column: 5, scope: !160)
!163 = !DILocation(line: 144, column: 5, scope: !160)
!164 = !DILocation(line: 145, column: 5, scope: !160)
!166 = !DILocation(line: 146, column: 1, scope: !165)
!167 = !DILocation(line: 147, column: 5, scope: !165)
!168 = !DILocation(line: 148, column: 5, scope: !165)
!169 = !DILocation(line: 149, column: 5, scope: !165)
!171 = !DILocation(line: 152, column: 5, scope: !170)
!172 = !DILocation(line: 153, column: 5, scope: !170)
!173 = !DILocation(line: 154, column: 5, scope: !170)
!174 = !DILocation(line: 155, column: 9, scope: !170)
!175 = !DILocation(line: 156, column: 5, scope: !170)
!176 = !DILocation(line: 157, column: 5, scope: !170)
!177 = !DILocation(line: 158, column: 9, scope: !170)
!178 = !DILocation(line: 159, column: 5, scope: !170)
!179 = !DILocation(line: 160, column: 5, scope: !170)
!180 = !DILocation(line: 161, column: 9, scope: !170)
!181 = !DILocation(line: 162, column: 5, scope: !170)
!182 = !DILocation(line: 163, column: 5, scope: !170)
!183 = !DILocation(line: 164, column: 9, scope: !170)
!185 = !DILocation(line: 166, column: 1, scope: !184)
!186 = !DILocation(line: 167, column: 5, scope: !184)
!188 = !DILocation(line: 168, column: 1, scope: !187)
!189 = !DILocation(line: 169, column: 5, scope: !187)
!191 = !DILocation(line: 170, column: 1, scope: !190)
!192 = !DILocation(line: 171, column: 5, scope: !190)
!194 = !DILocation(line: 174, column: 5, scope: !193)
!195 = !DILocation(line: 175, column: 5, scope: !193)
!196 = !DILocation(line: 176, column: 5, scope: !193)
!197 = !DILocation(line: 177, column: 5, scope: !193)
!199 = !DILocation(line: 180, column: 1, scope: !198)
!200 = !DILocation(line: 181, column: 5, scope: !198)
!201 = !DILocation(line: 182, column: 5, scope: !198)
!202 = !DILocation(line: 183, column: 5, scope: !198)
!204 = !DILocation(line: 184, column: 1, scope: !203)
!205 = !DILocation(line: 185, column: 5, scope: !203)
!206 = !DILocation(line: 186, column: 5, scope: !203)
!207 = !DILocation(line: 187, column: 5, scope: !203)
!209 = !DILocation(line: 188, column: 1, scope: !208)
!210 = !DILocation(line: 189, column: 5, scope: !208)
!211 = !DILocation(line: 190, column: 5, scope: !208)
!212 = !DILocation(line: 191, column: 5, scope: !208)
!214 = !DILocation(line: 192, column: 1, scope: !213)
!215 = !DILocation(line: 193, column: 5, scope: !213)
!216 = !DILocation(line: 194, column: 5, scope: !213)
!217 = !DILocation(line: 195, column: 6, scope: !213)
!219 = !DILocation(line: 197, column: 1, scope: !218)
!220 = !DILocation(line: 198, column: 5, scope: !218)
!222 = !DILocation(line: 199, column: 1, scope: !221)
!223 = !DILocation(line: 200, column: 5, scope: !221)
!225 = !DILocation(line: 203, column: 5, scope: !224)
!226 = !DILocation(line: 204, column: 5, scope: !224)
!227 = !DILocation(line: 205, column: 5, scope: !224)
!228 = !DILocation(line: 206, column: 9, scope: !224)
!229 = !DILocation(line: 207, column: 9, scope: !224)
!230 = !DILocation(line: 208, column: 5, scope: !224)
!231 = !DILocation(line: 209, column: 5, scope: !224)
!232 = !DILocation(line: 210, column: 9, scope: !224)
!233 = !DILocation(line: 211, column: 9, scope: !224)
!235 = !DILocation(line: 215, column: 1, scope: !234)
!236 = !DILocation(line: 216, column: 5, scope: !234)
!237 = !DILocation(line: 217, column: 5, scope: !234)
!238 = !DILocation(line: 218, column: 5, scope: !234)
!239 = !DILocation(line: 219, column: 5, scope: !234)
!241 = !DILocation(line: 220, column: 1, scope: !240)
!242 = !DILocation(line: 221, column: 5, scope: !240)
!243 = !DILocation(line: 222, column: 5, scope: !240)
!244 = !DILocation(line: 223, column: 5, scope: !240)
!245 = !DILocation(line: 224, column: 5, scope: !240)
!247 = !DILocation(line: 237, column: 5, scope: !246)
!248 = !DILocation(line: 238, column: 5, scope: !246)
!249 = !DILocation(line: 239, column: 9, scope: !246)
!250 = !DILocation(line: 240, column: 5, scope: !246)
!251 = !DILocation(line: 241, column: 5, scope: !246)
!252 = !DILocation(line: 242, column: 9, scope: !246)
!254 = !DILocation(line: 245, column: 1, scope: !253)
!255 = !DILocation(line: 246, column: 5, scope: !253)
!256 = !DILocation(line: 247, column: 5, scope: !253)
!257 = !DILocation(line: 248, column: 5, scope: !253)
!258 = !DILocation(line: 249, column: 5, scope: !253)
!259 = !DILocation(line: 250, column: 5, scope: !253)
!260 = !DILocation(line: 251, column: 5, scope: !253)
!261 = !DILocation(line: 252, column: 5, scope: !253)
!262 = !DILocation(line: 253, column: 5, scope: !253)
!264 = !DILocation(line: 254, column: 1, scope: !263)
!265 = !DILocation(line: 255, column: 5, scope: !263)
!266 = !DILocation(line: 256, column: 5, scope: !263)
!267 = !DILocation(line: 257, column: 5, scope: !263)
!268 = !DILocation(line: 258, column: 5, scope: !263)
!269 = !DILocation(line: 259, column: 5, scope: !263)
!270 = !DILocation(line: 260, column: 5, scope: !263)
!271 = !DILocation(line: 261, column: 5, scope: !263)
!272 = !DILocation(line: 262, column: 5, scope: !263)
!274 = !DILocation(line: 270, column: 5, scope: !273)
!275 = !DILocation(line: 271, column: 5, scope: !273)
!276 = !DILocation(line: 272, column: 9, scope: !273)
!277 = !DILocation(line: 273, column: 5, scope: !273)
!278 = !DILocation(line: 274, column: 5, scope: !273)
!279 = !DILocation(line: 275, column: 9, scope: !273)
!281 = !DILocation(line: 278, column: 5, scope: !280)
!282 = !DILocation(line: 279, column: 5, scope: !280)
!283 = !DILocation(line: 280, column: 5, scope: !280)
!284 = !DILocation(line: 281, column: 5, scope: !280)
!285 = !DILocation(line: 282, column: 5, scope: !280)
!286 = !DILocation(line: 283, column: 5, scope: !280)
!287 = !DILocation(line: 284, column: 5, scope: !280)
!288 = !DILocation(line: 285, column: 5, scope: !280)
!289 = !DILocation(line: 286, column: 5, scope: !280)
!290 = !DILocation(line: 287, column: 5, scope: !280)
