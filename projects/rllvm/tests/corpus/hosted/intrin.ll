; ModuleID = 'ritz1_output'
target triple = "x86_64-unknown-linux-gnu"

%Span$u8 = type {ptr, i64}
%StrView = type {ptr, i64}

%Option$i64 = type { i8, [7 x i8], [8 x i8] }




define i8 @sadd8__f5e15905(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !6 {
entry:
  %.1 = alloca i8, !dbg !7
  %.2 = alloca i8, !dbg !7
  store i8 %a.arg, ptr %.1, !dbg !7
  store i8 %b.arg, ptr %.2, !dbg !7
  %.3 = load i8, ptr %.1, !dbg !8
  %.4 = sext i8 %.3 to i64
  %.5 = load i8, ptr %.2, !dbg !8
  %.6 = sext i8 %.5 to i64
  %.7 = trunc i64 %.4 to i8, !dbg !8
  %.8 = trunc i64 %.6 to i8, !dbg !8
  %.9 = call { i8, i1 } @llvm.sadd.with.overflow.i8(i8 %.7, i8 %.8), !dbg !8
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !8
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !8
  br i1 %.11, label %L0, label %L1, !dbg !8
L0:
  call void @__ritz_overflow_trap(ptr @.str.0, i64 41), !dbg !8
  unreachable, !dbg !8
L1:
  %.12 = sext i8 %.10 to i64, !dbg !8
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !8
}

define i8 @ssub8__f5e15905(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !9 {
entry:
  %.1 = alloca i8, !dbg !10
  %.2 = alloca i8, !dbg !10
  store i8 %a.arg, ptr %.1, !dbg !10
  store i8 %b.arg, ptr %.2, !dbg !10
  %.3 = load i8, ptr %.1, !dbg !11
  %.4 = sext i8 %.3 to i64
  %.5 = load i8, ptr %.2, !dbg !11
  %.6 = sext i8 %.5 to i64
  %.7 = trunc i64 %.4 to i8, !dbg !11
  %.8 = trunc i64 %.6 to i8, !dbg !11
  %.9 = call { i8, i1 } @llvm.ssub.with.overflow.i8(i8 %.7, i8 %.8), !dbg !11
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !11
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !11
  br i1 %.11, label %L0, label %L1, !dbg !11
L0:
  call void @__ritz_overflow_trap(ptr @.str.1, i64 41), !dbg !11
  unreachable, !dbg !11
L1:
  %.12 = sext i8 %.10 to i64, !dbg !11
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !11
}

define i8 @smul8__f5e15905(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !12 {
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
  %.9 = call { i8, i1 } @llvm.smul.with.overflow.i8(i8 %.7, i8 %.8), !dbg !14
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !14
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !14
  br i1 %.11, label %L0, label %L1, !dbg !14
L0:
  call void @__ritz_overflow_trap(ptr @.str.2, i64 42), !dbg !14
  unreachable, !dbg !14
L1:
  %.12 = sext i8 %.10 to i64, !dbg !14
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !14
}

define i8 @uadd8__f5e15905(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !15 {
entry:
  %.1 = alloca i8, !dbg !16
  %.2 = alloca i8, !dbg !16
  store i8 %a.arg, ptr %.1, !dbg !16
  store i8 %b.arg, ptr %.2, !dbg !16
  %.3 = load i8, ptr %.1, !dbg !17
  %.4 = zext i8 %.3 to i64
  %.5 = load i8, ptr %.2, !dbg !17
  %.6 = zext i8 %.5 to i64
  %.7 = trunc i64 %.4 to i8, !dbg !17
  %.8 = trunc i64 %.6 to i8, !dbg !17
  %.9 = call { i8, i1 } @llvm.uadd.with.overflow.i8(i8 %.7, i8 %.8), !dbg !17
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !17
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !17
  br i1 %.11, label %L0, label %L1, !dbg !17
L0:
  call void @__ritz_overflow_trap(ptr @.str.3, i64 42), !dbg !17
  unreachable, !dbg !17
L1:
  %.12 = zext i8 %.10 to i64, !dbg !17
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !17
}

define i8 @usub8__f5e15905(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !18 {
entry:
  %.1 = alloca i8, !dbg !19
  %.2 = alloca i8, !dbg !19
  store i8 %a.arg, ptr %.1, !dbg !19
  store i8 %b.arg, ptr %.2, !dbg !19
  %.3 = load i8, ptr %.1, !dbg !20
  %.4 = zext i8 %.3 to i64
  %.5 = load i8, ptr %.2, !dbg !20
  %.6 = zext i8 %.5 to i64
  %.7 = trunc i64 %.4 to i8, !dbg !20
  %.8 = trunc i64 %.6 to i8, !dbg !20
  %.9 = call { i8, i1 } @llvm.usub.with.overflow.i8(i8 %.7, i8 %.8), !dbg !20
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !20
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !20
  br i1 %.11, label %L0, label %L1, !dbg !20
L0:
  call void @__ritz_overflow_trap(ptr @.str.4, i64 42), !dbg !20
  unreachable, !dbg !20
L1:
  %.12 = zext i8 %.10 to i64, !dbg !20
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !20
}

define i8 @umul8__f5e15905(i8 %a.arg, i8 %b.arg) alignstack(16) "no-builtins" !dbg !21 {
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
  %.9 = call { i8, i1 } @llvm.umul.with.overflow.i8(i8 %.7, i8 %.8), !dbg !23
  %.10 = extractvalue { i8, i1 } %.9, 0, !dbg !23
  %.11 = extractvalue { i8, i1 } %.9, 1, !dbg !23
  br i1 %.11, label %L0, label %L1, !dbg !23
L0:
  call void @__ritz_overflow_trap(ptr @.str.5, i64 42), !dbg !23
  unreachable, !dbg !23
L1:
  %.12 = zext i8 %.10 to i64, !dbg !23
  %.13 = trunc i64 %.12 to i8
  ret i8 %.13, !dbg !23
}

define i16 @sadd16__f5e15905(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !24 {
entry:
  %.1 = alloca i16, !dbg !25
  %.2 = alloca i16, !dbg !25
  store i16 %a.arg, ptr %.1, !dbg !25
  store i16 %b.arg, ptr %.2, !dbg !25
  %.3 = load i16, ptr %.1, !dbg !26
  %.4 = sext i16 %.3 to i64
  %.5 = load i16, ptr %.2, !dbg !26
  %.6 = sext i16 %.5 to i64
  %.7 = trunc i64 %.4 to i16, !dbg !26
  %.8 = trunc i64 %.6 to i16, !dbg !26
  %.9 = call { i16, i1 } @llvm.sadd.with.overflow.i16(i16 %.7, i16 %.8), !dbg !26
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !26
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !26
  br i1 %.11, label %L0, label %L1, !dbg !26
L0:
  call void @__ritz_overflow_trap(ptr @.str.6, i64 42), !dbg !26
  unreachable, !dbg !26
L1:
  %.12 = sext i16 %.10 to i64, !dbg !26
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !26
}

define i16 @ssub16__f5e15905(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !27 {
entry:
  %.1 = alloca i16, !dbg !28
  %.2 = alloca i16, !dbg !28
  store i16 %a.arg, ptr %.1, !dbg !28
  store i16 %b.arg, ptr %.2, !dbg !28
  %.3 = load i16, ptr %.1, !dbg !29
  %.4 = sext i16 %.3 to i64
  %.5 = load i16, ptr %.2, !dbg !29
  %.6 = sext i16 %.5 to i64
  %.7 = trunc i64 %.4 to i16, !dbg !29
  %.8 = trunc i64 %.6 to i16, !dbg !29
  %.9 = call { i16, i1 } @llvm.ssub.with.overflow.i16(i16 %.7, i16 %.8), !dbg !29
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !29
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !29
  br i1 %.11, label %L0, label %L1, !dbg !29
L0:
  call void @__ritz_overflow_trap(ptr @.str.7, i64 42), !dbg !29
  unreachable, !dbg !29
L1:
  %.12 = sext i16 %.10 to i64, !dbg !29
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !29
}

define i16 @smul16__f5e15905(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !30 {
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
  %.9 = call { i16, i1 } @llvm.smul.with.overflow.i16(i16 %.7, i16 %.8), !dbg !32
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !32
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !32
  br i1 %.11, label %L0, label %L1, !dbg !32
L0:
  call void @__ritz_overflow_trap(ptr @.str.8, i64 42), !dbg !32
  unreachable, !dbg !32
L1:
  %.12 = sext i16 %.10 to i64, !dbg !32
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !32
}

define i16 @uadd16__f5e15905(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !33 {
entry:
  %.1 = alloca i16, !dbg !34
  %.2 = alloca i16, !dbg !34
  store i16 %a.arg, ptr %.1, !dbg !34
  store i16 %b.arg, ptr %.2, !dbg !34
  %.3 = load i16, ptr %.1, !dbg !35
  %.4 = zext i16 %.3 to i64
  %.5 = load i16, ptr %.2, !dbg !35
  %.6 = zext i16 %.5 to i64
  %.7 = trunc i64 %.4 to i16, !dbg !35
  %.8 = trunc i64 %.6 to i16, !dbg !35
  %.9 = call { i16, i1 } @llvm.uadd.with.overflow.i16(i16 %.7, i16 %.8), !dbg !35
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !35
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !35
  br i1 %.11, label %L0, label %L1, !dbg !35
L0:
  call void @__ritz_overflow_trap(ptr @.str.9, i64 42), !dbg !35
  unreachable, !dbg !35
L1:
  %.12 = zext i16 %.10 to i64, !dbg !35
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !35
}

define i16 @usub16__f5e15905(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !36 {
entry:
  %.1 = alloca i16, !dbg !37
  %.2 = alloca i16, !dbg !37
  store i16 %a.arg, ptr %.1, !dbg !37
  store i16 %b.arg, ptr %.2, !dbg !37
  %.3 = load i16, ptr %.1, !dbg !38
  %.4 = zext i16 %.3 to i64
  %.5 = load i16, ptr %.2, !dbg !38
  %.6 = zext i16 %.5 to i64
  %.7 = trunc i64 %.4 to i16, !dbg !38
  %.8 = trunc i64 %.6 to i16, !dbg !38
  %.9 = call { i16, i1 } @llvm.usub.with.overflow.i16(i16 %.7, i16 %.8), !dbg !38
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !38
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !38
  br i1 %.11, label %L0, label %L1, !dbg !38
L0:
  call void @__ritz_overflow_trap(ptr @.str.10, i64 42), !dbg !38
  unreachable, !dbg !38
L1:
  %.12 = zext i16 %.10 to i64, !dbg !38
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !38
}

define i16 @umul16__f5e15905(i16 %a.arg, i16 %b.arg) alignstack(16) "no-builtins" !dbg !39 {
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
  %.9 = call { i16, i1 } @llvm.umul.with.overflow.i16(i16 %.7, i16 %.8), !dbg !41
  %.10 = extractvalue { i16, i1 } %.9, 0, !dbg !41
  %.11 = extractvalue { i16, i1 } %.9, 1, !dbg !41
  br i1 %.11, label %L0, label %L1, !dbg !41
L0:
  call void @__ritz_overflow_trap(ptr @.str.11, i64 42), !dbg !41
  unreachable, !dbg !41
L1:
  %.12 = zext i16 %.10 to i64, !dbg !41
  %.13 = trunc i64 %.12 to i16
  ret i16 %.13, !dbg !41
}

define i32 @sadd32__f5e15905(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !42 {
entry:
  %.1 = alloca i32, !dbg !43
  %.2 = alloca i32, !dbg !43
  store i32 %a.arg, ptr %.1, !dbg !43
  store i32 %b.arg, ptr %.2, !dbg !43
  %.3 = load i32, ptr %.1, !dbg !44
  %.4 = sext i32 %.3 to i64
  %.5 = load i32, ptr %.2, !dbg !44
  %.6 = sext i32 %.5 to i64
  %.7 = trunc i64 %.4 to i32, !dbg !44
  %.8 = trunc i64 %.6 to i32, !dbg !44
  %.9 = call { i32, i1 } @llvm.sadd.with.overflow.i32(i32 %.7, i32 %.8), !dbg !44
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !44
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !44
  br i1 %.11, label %L0, label %L1, !dbg !44
L0:
  call void @__ritz_overflow_trap(ptr @.str.12, i64 42), !dbg !44
  unreachable, !dbg !44
L1:
  %.12 = sext i32 %.10 to i64, !dbg !44
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !44
}

define i32 @ssub32__f5e15905(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !45 {
entry:
  %.1 = alloca i32, !dbg !46
  %.2 = alloca i32, !dbg !46
  store i32 %a.arg, ptr %.1, !dbg !46
  store i32 %b.arg, ptr %.2, !dbg !46
  %.3 = load i32, ptr %.1, !dbg !47
  %.4 = sext i32 %.3 to i64
  %.5 = load i32, ptr %.2, !dbg !47
  %.6 = sext i32 %.5 to i64
  %.7 = trunc i64 %.4 to i32, !dbg !47
  %.8 = trunc i64 %.6 to i32, !dbg !47
  %.9 = call { i32, i1 } @llvm.ssub.with.overflow.i32(i32 %.7, i32 %.8), !dbg !47
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !47
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !47
  br i1 %.11, label %L0, label %L1, !dbg !47
L0:
  call void @__ritz_overflow_trap(ptr @.str.13, i64 42), !dbg !47
  unreachable, !dbg !47
L1:
  %.12 = sext i32 %.10 to i64, !dbg !47
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !47
}

define i32 @smul32__f5e15905(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !48 {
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
  %.9 = call { i32, i1 } @llvm.smul.with.overflow.i32(i32 %.7, i32 %.8), !dbg !50
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !50
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !50
  br i1 %.11, label %L0, label %L1, !dbg !50
L0:
  call void @__ritz_overflow_trap(ptr @.str.14, i64 42), !dbg !50
  unreachable, !dbg !50
L1:
  %.12 = sext i32 %.10 to i64, !dbg !50
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !50
}

define i32 @uadd32__f5e15905(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !51 {
entry:
  %.1 = alloca i32, !dbg !52
  %.2 = alloca i32, !dbg !52
  store i32 %a.arg, ptr %.1, !dbg !52
  store i32 %b.arg, ptr %.2, !dbg !52
  %.3 = load i32, ptr %.1, !dbg !53
  %.4 = zext i32 %.3 to i64
  %.5 = load i32, ptr %.2, !dbg !53
  %.6 = zext i32 %.5 to i64
  %.7 = trunc i64 %.4 to i32, !dbg !53
  %.8 = trunc i64 %.6 to i32, !dbg !53
  %.9 = call { i32, i1 } @llvm.uadd.with.overflow.i32(i32 %.7, i32 %.8), !dbg !53
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !53
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !53
  br i1 %.11, label %L0, label %L1, !dbg !53
L0:
  call void @__ritz_overflow_trap(ptr @.str.15, i64 42), !dbg !53
  unreachable, !dbg !53
L1:
  %.12 = zext i32 %.10 to i64, !dbg !53
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !53
}

define i32 @usub32__f5e15905(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !54 {
entry:
  %.1 = alloca i32, !dbg !55
  %.2 = alloca i32, !dbg !55
  store i32 %a.arg, ptr %.1, !dbg !55
  store i32 %b.arg, ptr %.2, !dbg !55
  %.3 = load i32, ptr %.1, !dbg !56
  %.4 = zext i32 %.3 to i64
  %.5 = load i32, ptr %.2, !dbg !56
  %.6 = zext i32 %.5 to i64
  %.7 = trunc i64 %.4 to i32, !dbg !56
  %.8 = trunc i64 %.6 to i32, !dbg !56
  %.9 = call { i32, i1 } @llvm.usub.with.overflow.i32(i32 %.7, i32 %.8), !dbg !56
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !56
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !56
  br i1 %.11, label %L0, label %L1, !dbg !56
L0:
  call void @__ritz_overflow_trap(ptr @.str.16, i64 42), !dbg !56
  unreachable, !dbg !56
L1:
  %.12 = zext i32 %.10 to i64, !dbg !56
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !56
}

define i32 @umul32__f5e15905(i32 %a.arg, i32 %b.arg) alignstack(16) "no-builtins" !dbg !57 {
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
  %.9 = call { i32, i1 } @llvm.umul.with.overflow.i32(i32 %.7, i32 %.8), !dbg !59
  %.10 = extractvalue { i32, i1 } %.9, 0, !dbg !59
  %.11 = extractvalue { i32, i1 } %.9, 1, !dbg !59
  br i1 %.11, label %L0, label %L1, !dbg !59
L0:
  call void @__ritz_overflow_trap(ptr @.str.17, i64 42), !dbg !59
  unreachable, !dbg !59
L1:
  %.12 = zext i32 %.10 to i64, !dbg !59
  %.13 = trunc i64 %.12 to i32
  ret i32 %.13, !dbg !59
}

define i64 @sadd64__f5e15905(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !60 {
entry:
  %.1 = alloca i64, !dbg !61
  %.2 = alloca i64, !dbg !61
  store i64 %a.arg, ptr %.1, !dbg !61
  store i64 %b.arg, ptr %.2, !dbg !61
  %.3 = load i64, ptr %.1, !dbg !62
  %.4 = load i64, ptr %.2, !dbg !62
  %.5 = call { i64, i1 } @llvm.sadd.with.overflow.i64(i64 %.3, i64 %.4), !dbg !62
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !62
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !62
  br i1 %.7, label %L0, label %L1, !dbg !62
L0:
  call void @__ritz_overflow_trap(ptr @.str.18, i64 42), !dbg !62
  unreachable, !dbg !62
L1:
  ret i64 %.6, !dbg !62
}

define i64 @ssub64__f5e15905(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !63 {
entry:
  %.1 = alloca i64, !dbg !64
  %.2 = alloca i64, !dbg !64
  store i64 %a.arg, ptr %.1, !dbg !64
  store i64 %b.arg, ptr %.2, !dbg !64
  %.3 = load i64, ptr %.1, !dbg !65
  %.4 = load i64, ptr %.2, !dbg !65
  %.5 = call { i64, i1 } @llvm.ssub.with.overflow.i64(i64 %.3, i64 %.4), !dbg !65
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !65
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !65
  br i1 %.7, label %L0, label %L1, !dbg !65
L0:
  call void @__ritz_overflow_trap(ptr @.str.19, i64 42), !dbg !65
  unreachable, !dbg !65
L1:
  ret i64 %.6, !dbg !65
}

define i64 @smul64__f5e15905(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !66 {
entry:
  %.1 = alloca i64, !dbg !67
  %.2 = alloca i64, !dbg !67
  store i64 %a.arg, ptr %.1, !dbg !67
  store i64 %b.arg, ptr %.2, !dbg !67
  %.3 = load i64, ptr %.1, !dbg !68
  %.4 = load i64, ptr %.2, !dbg !68
  %.5 = call { i64, i1 } @llvm.smul.with.overflow.i64(i64 %.3, i64 %.4), !dbg !68
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !68
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !68
  br i1 %.7, label %L0, label %L1, !dbg !68
L0:
  call void @__ritz_overflow_trap(ptr @.str.20, i64 42), !dbg !68
  unreachable, !dbg !68
L1:
  ret i64 %.6, !dbg !68
}

define i64 @uadd64__f5e15905(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !69 {
entry:
  %.1 = alloca i64, !dbg !70
  %.2 = alloca i64, !dbg !70
  store i64 %a.arg, ptr %.1, !dbg !70
  store i64 %b.arg, ptr %.2, !dbg !70
  %.3 = load i64, ptr %.1, !dbg !71
  %.4 = load i64, ptr %.2, !dbg !71
  %.5 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.3, i64 %.4), !dbg !71
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !71
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !71
  br i1 %.7, label %L0, label %L1, !dbg !71
L0:
  call void @__ritz_overflow_trap(ptr @.str.21, i64 42), !dbg !71
  unreachable, !dbg !71
L1:
  ret i64 %.6, !dbg !71
}

define i64 @usub64__f5e15905(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !72 {
entry:
  %.1 = alloca i64, !dbg !73
  %.2 = alloca i64, !dbg !73
  store i64 %a.arg, ptr %.1, !dbg !73
  store i64 %b.arg, ptr %.2, !dbg !73
  %.3 = load i64, ptr %.1, !dbg !74
  %.4 = load i64, ptr %.2, !dbg !74
  %.5 = call { i64, i1 } @llvm.usub.with.overflow.i64(i64 %.3, i64 %.4), !dbg !74
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !74
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !74
  br i1 %.7, label %L0, label %L1, !dbg !74
L0:
  call void @__ritz_overflow_trap(ptr @.str.22, i64 42), !dbg !74
  unreachable, !dbg !74
L1:
  ret i64 %.6, !dbg !74
}

define i64 @umul64__f5e15905(i64 %a.arg, i64 %b.arg) alignstack(16) "no-builtins" !dbg !75 {
entry:
  %.1 = alloca i64, !dbg !76
  %.2 = alloca i64, !dbg !76
  store i64 %a.arg, ptr %.1, !dbg !76
  store i64 %b.arg, ptr %.2, !dbg !76
  %.3 = load i64, ptr %.1, !dbg !77
  %.4 = load i64, ptr %.2, !dbg !77
  %.5 = call { i64, i1 } @llvm.umul.with.overflow.i64(i64 %.3, i64 %.4), !dbg !77
  %.6 = extractvalue { i64, i1 } %.5, 0, !dbg !77
  %.7 = extractvalue { i64, i1 } %.5, 1, !dbg !77
  br i1 %.7, label %L0, label %L1, !dbg !77
L0:
  call void @__ritz_overflow_trap(ptr @.str.23, i64 42), !dbg !77
  unreachable, !dbg !77
L1:
  ret i64 %.6, !dbg !77
}

define i8 @rot8__f5e15905(i8 %x.arg, i8 %n.arg) alignstack(16) "no-builtins" !dbg !78 {
entry:
  %.1 = alloca i8, !dbg !79
  %.2 = alloca i8, !dbg !79
  store i8 %x.arg, ptr %.1, !dbg !79
  store i8 %n.arg, ptr %.2, !dbg !79
  %.3 = load i8, ptr %.1, !dbg !80
  %.4 = zext i8 %.3 to i64
  %.5 = trunc i64 %.4 to i8, !dbg !80
  %.6 = load i8, ptr %.2, !dbg !80
  %.7 = zext i8 %.6 to i64
  %.8 = trunc i64 %.7 to i8, !dbg !80
  %.9 = call i8 @llvm.fshl.i8(i8 %.5, i8 %.5, i8 %.8), !dbg !80
  %.10 = zext i8 %.9 to i64, !dbg !80
  %.11 = load i8, ptr %.1, !dbg !80
  %.12 = zext i8 %.11 to i64
  %.13 = trunc i64 %.12 to i8, !dbg !80
  %.14 = load i8, ptr %.2, !dbg !80
  %.15 = zext i8 %.14 to i64
  %.16 = trunc i64 %.15 to i8, !dbg !80
  %.17 = call i8 @llvm.fshr.i8(i8 %.13, i8 %.13, i8 %.16), !dbg !80
  %.18 = zext i8 %.17 to i64, !dbg !80
  %.19 = xor i64 %.10, %.18, !dbg !80
  %.20 = trunc i64 %.19 to i8
  ret i8 %.20, !dbg !80
}

define i8 @counts8__f5e15905(i8 %x.arg) alignstack(16) "no-builtins" !dbg !81 {
entry:
  %.1 = alloca i8, !dbg !82
  store i8 %x.arg, ptr %.1, !dbg !82
  %.2 = load i8, ptr %.1, !dbg !83
  %.3 = zext i8 %.2 to i64
  %.4 = trunc i64 %.3 to i8, !dbg !83
  %.5 = call i8 @llvm.ctlz.i8(i8 %.4, i1 false), !dbg !83
  %.6 = zext i8 %.5 to i64, !dbg !83
  %.7 = load i8, ptr %.1, !dbg !83
  %.8 = zext i8 %.7 to i64
  %.9 = trunc i64 %.8 to i8, !dbg !83
  %.10 = call i8 @llvm.cttz.i8(i8 %.9, i1 false), !dbg !83
  %.11 = zext i8 %.10 to i64, !dbg !83
  %.12 = add i64 %.6, %.11, !dbg !83
  %.13 = load i8, ptr %.1, !dbg !83
  %.14 = zext i8 %.13 to i64
  %.15 = trunc i64 %.14 to i8, !dbg !83
  %.16 = call i8 @llvm.ctpop.i8(i8 %.15), !dbg !83
  %.17 = zext i8 %.16 to i64, !dbg !83
  %.18 = add i64 %.12, %.17, !dbg !83
  %.19 = trunc i64 %.18 to i8
  ret i8 %.19, !dbg !83
}

define i16 @rot16__f5e15905(i16 %x.arg, i16 %n.arg) alignstack(16) "no-builtins" !dbg !84 {
entry:
  %.1 = alloca i16, !dbg !85
  %.2 = alloca i16, !dbg !85
  store i16 %x.arg, ptr %.1, !dbg !85
  store i16 %n.arg, ptr %.2, !dbg !85
  %.3 = load i16, ptr %.1, !dbg !86
  %.4 = zext i16 %.3 to i64
  %.5 = trunc i64 %.4 to i16, !dbg !86
  %.6 = load i16, ptr %.2, !dbg !86
  %.7 = zext i16 %.6 to i64
  %.8 = trunc i64 %.7 to i16, !dbg !86
  %.9 = call i16 @llvm.fshl.i16(i16 %.5, i16 %.5, i16 %.8), !dbg !86
  %.10 = zext i16 %.9 to i64, !dbg !86
  %.11 = load i16, ptr %.1, !dbg !86
  %.12 = zext i16 %.11 to i64
  %.13 = trunc i64 %.12 to i16, !dbg !86
  %.14 = load i16, ptr %.2, !dbg !86
  %.15 = zext i16 %.14 to i64
  %.16 = trunc i64 %.15 to i16, !dbg !86
  %.17 = call i16 @llvm.fshr.i16(i16 %.13, i16 %.13, i16 %.16), !dbg !86
  %.18 = zext i16 %.17 to i64, !dbg !86
  %.19 = xor i64 %.10, %.18, !dbg !86
  %.20 = trunc i64 %.19 to i16
  ret i16 %.20, !dbg !86
}

define i16 @counts16__f5e15905(i16 %x.arg) alignstack(16) "no-builtins" !dbg !87 {
entry:
  %.1 = alloca i16, !dbg !88
  store i16 %x.arg, ptr %.1, !dbg !88
  %.2 = load i16, ptr %.1, !dbg !89
  %.3 = zext i16 %.2 to i64
  %.4 = trunc i64 %.3 to i16, !dbg !89
  %.5 = call i16 @llvm.ctlz.i16(i16 %.4, i1 false), !dbg !89
  %.6 = zext i16 %.5 to i64, !dbg !89
  %.7 = load i16, ptr %.1, !dbg !89
  %.8 = zext i16 %.7 to i64
  %.9 = trunc i64 %.8 to i16, !dbg !89
  %.10 = call i16 @llvm.cttz.i16(i16 %.9, i1 false), !dbg !89
  %.11 = zext i16 %.10 to i64, !dbg !89
  %.12 = add i64 %.6, %.11, !dbg !89
  %.13 = load i16, ptr %.1, !dbg !89
  %.14 = zext i16 %.13 to i64
  %.15 = trunc i64 %.14 to i16, !dbg !89
  %.16 = call i16 @llvm.ctpop.i16(i16 %.15), !dbg !89
  %.17 = zext i16 %.16 to i64, !dbg !89
  %.18 = add i64 %.12, %.17, !dbg !89
  %.19 = trunc i64 %.18 to i16
  ret i16 %.19, !dbg !89
}

define i32 @rot32__f5e15905(i32 %x.arg, i32 %n.arg) alignstack(16) "no-builtins" !dbg !90 {
entry:
  %.1 = alloca i32, !dbg !91
  %.2 = alloca i32, !dbg !91
  store i32 %x.arg, ptr %.1, !dbg !91
  store i32 %n.arg, ptr %.2, !dbg !91
  %.3 = load i32, ptr %.1, !dbg !92
  %.4 = zext i32 %.3 to i64
  %.5 = trunc i64 %.4 to i32, !dbg !92
  %.6 = load i32, ptr %.2, !dbg !92
  %.7 = zext i32 %.6 to i64
  %.8 = trunc i64 %.7 to i32, !dbg !92
  %.9 = call i32 @llvm.fshl.i32(i32 %.5, i32 %.5, i32 %.8), !dbg !92
  %.10 = zext i32 %.9 to i64, !dbg !92
  %.11 = load i32, ptr %.1, !dbg !92
  %.12 = zext i32 %.11 to i64
  %.13 = trunc i64 %.12 to i32, !dbg !92
  %.14 = load i32, ptr %.2, !dbg !92
  %.15 = zext i32 %.14 to i64
  %.16 = trunc i64 %.15 to i32, !dbg !92
  %.17 = call i32 @llvm.fshr.i32(i32 %.13, i32 %.13, i32 %.16), !dbg !92
  %.18 = zext i32 %.17 to i64, !dbg !92
  %.19 = xor i64 %.10, %.18, !dbg !92
  %.20 = trunc i64 %.19 to i32
  ret i32 %.20, !dbg !92
}

define i32 @counts32__f5e15905(i32 %x.arg) alignstack(16) "no-builtins" !dbg !93 {
entry:
  %.1 = alloca i32, !dbg !94
  store i32 %x.arg, ptr %.1, !dbg !94
  %.2 = load i32, ptr %.1, !dbg !95
  %.3 = zext i32 %.2 to i64
  %.4 = trunc i64 %.3 to i32, !dbg !95
  %.5 = call i32 @llvm.ctlz.i32(i32 %.4, i1 false), !dbg !95
  %.6 = zext i32 %.5 to i64, !dbg !95
  %.7 = load i32, ptr %.1, !dbg !95
  %.8 = zext i32 %.7 to i64
  %.9 = trunc i64 %.8 to i32, !dbg !95
  %.10 = call i32 @llvm.cttz.i32(i32 %.9, i1 false), !dbg !95
  %.11 = zext i32 %.10 to i64, !dbg !95
  %.12 = add i64 %.6, %.11, !dbg !95
  %.13 = load i32, ptr %.1, !dbg !95
  %.14 = zext i32 %.13 to i64
  %.15 = trunc i64 %.14 to i32, !dbg !95
  %.16 = call i32 @llvm.ctpop.i32(i32 %.15), !dbg !95
  %.17 = zext i32 %.16 to i64, !dbg !95
  %.18 = add i64 %.12, %.17, !dbg !95
  %.19 = trunc i64 %.18 to i32
  ret i32 %.19, !dbg !95
}

define i64 @rot64__f5e15905(i64 %x.arg, i64 %n.arg) alignstack(16) "no-builtins" !dbg !96 {
entry:
  %.1 = alloca i64, !dbg !97
  %.2 = alloca i64, !dbg !97
  store i64 %x.arg, ptr %.1, !dbg !97
  store i64 %n.arg, ptr %.2, !dbg !97
  %.3 = load i64, ptr %.1, !dbg !98
  %.4 = load i64, ptr %.2, !dbg !98
  %.5 = call i64 @llvm.fshl.i64(i64 %.3, i64 %.3, i64 %.4), !dbg !98
  %.6 = load i64, ptr %.1, !dbg !98
  %.7 = load i64, ptr %.2, !dbg !98
  %.8 = call i64 @llvm.fshr.i64(i64 %.6, i64 %.6, i64 %.7), !dbg !98
  %.9 = xor i64 %.5, %.8, !dbg !98
  ret i64 %.9, !dbg !98
}

define i64 @counts64__f5e15905(i64 %x.arg) alignstack(16) "no-builtins" !dbg !99 {
entry:
  %.1 = alloca i64, !dbg !100
  store i64 %x.arg, ptr %.1, !dbg !100
  %.2 = load i64, ptr %.1, !dbg !101
  %.3 = call i64 @llvm.ctlz.i64(i64 %.2, i1 false), !dbg !101
  %.4 = load i64, ptr %.1, !dbg !101
  %.5 = call i64 @llvm.cttz.i64(i64 %.4, i1 false), !dbg !101
  %.6 = add i64 %.3, %.5, !dbg !101
  %.7 = load i64, ptr %.1, !dbg !101
  %.8 = call i64 @llvm.ctpop.i64(i64 %.7), !dbg !101
  %.9 = add i64 %.6, %.8, !dbg !101
  ret i64 %.9, !dbg !101
}

define i16 @swap16__f5e15905(i16 %x.arg) alignstack(16) "no-builtins" !dbg !102 {
entry:
  %.1 = alloca i16, !dbg !103
  store i16 %x.arg, ptr %.1, !dbg !103
  %.2 = load i16, ptr %.1, !dbg !104
  %.3 = zext i16 %.2 to i64
  %.4 = trunc i64 %.3 to i16, !dbg !104
  %.5 = call i16 @llvm.bswap.i16(i16 %.4), !dbg !104
  %.6 = zext i16 %.5 to i64, !dbg !104
  %.7 = trunc i64 %.6 to i16
  ret i16 %.7, !dbg !104
}

define i32 @swap32__f5e15905(i32 %x.arg) alignstack(16) "no-builtins" !dbg !105 {
entry:
  %.1 = alloca i32, !dbg !106
  store i32 %x.arg, ptr %.1, !dbg !106
  %.2 = load i32, ptr %.1, !dbg !107
  %.3 = zext i32 %.2 to i64
  %.4 = trunc i64 %.3 to i32, !dbg !107
  %.5 = call i32 @llvm.bswap.i32(i32 %.4), !dbg !107
  %.6 = zext i32 %.5 to i64, !dbg !107
  %.7 = trunc i64 %.6 to i32
  ret i32 %.7, !dbg !107
}

define i64 @swap64__f5e15905(i64 %x.arg) alignstack(16) "no-builtins" !dbg !108 {
entry:
  %.1 = alloca i64, !dbg !109
  store i64 %x.arg, ptr %.1, !dbg !109
  %.2 = load i64, ptr %.1, !dbg !110
  %.3 = call i64 @llvm.bswap.i64(i64 %.2), !dbg !110
  ret i64 %.3, !dbg !110
}

define double @abs64__f5e15905(double %x.arg) alignstack(16) "no-builtins" !dbg !111 {
entry:
  %.1 = alloca double, !dbg !112
  store double %x.arg, ptr %.1, !dbg !112
  %.2 = load double, ptr %.1, !dbg !113
  %.3 = call double @llvm.fabs.f64(double %.2), !dbg !113
  ret double %.3, !dbg !113
}

define float @abs32__f5e15905(float %x.arg) alignstack(16) "no-builtins" !dbg !114 {
entry:
  %.1 = alloca float, !dbg !115
  store float %x.arg, ptr %.1, !dbg !115
  %.2 = load float, ptr %.1, !dbg !116
  %.3 = call float @llvm.fabs.f32(float %.2), !dbg !116
  ret float %.3, !dbg !116
}

define double @trunc64__f5e15905(double %x.arg) alignstack(16) "no-builtins" !dbg !117 {
entry:
  %.1 = alloca double, !dbg !118
  store double %x.arg, ptr %.1, !dbg !118
  %.2 = load double, ptr %.1, !dbg !119
  %.3 = call double @llvm.fabs.f64(double %.2), !dbg !119
  %.4 = fcmp uge double %.3, 4503599627370496.0, !dbg !119
  %.5 = select i1 %.4, double 0.0, double %.2, !dbg !119
  %.6 = fptosi double %.5 to i64, !dbg !119
  %.7 = sitofp i64 %.6 to double, !dbg !119
  %.8 = call double @llvm.copysign.f64(double %.7, double %.2), !dbg !119
  %.9 = select i1 %.4, double %.2, double %.8, !dbg !119
  ret double %.9, !dbg !119
}

define float @trunc32__f5e15905(float %x.arg) alignstack(16) "no-builtins" !dbg !120 {
entry:
  %.1 = alloca float, !dbg !121
  store float %x.arg, ptr %.1, !dbg !121
  %.2 = load float, ptr %.1, !dbg !122
  %.3 = call float @llvm.fabs.f32(float %.2), !dbg !122
  %.4 = fcmp uge float %.3, 8388608.0, !dbg !122
  %.5 = select i1 %.4, float 0.0, float %.2, !dbg !122
  %.6 = fptosi float %.5 to i64, !dbg !122
  %.7 = sitofp i64 %.6 to float, !dbg !122
  %.8 = call float @llvm.copysign.f32(float %.7, float %.2), !dbg !122
  %.9 = select i1 %.4, float %.2, float %.8, !dbg !122
  ret float %.9, !dbg !122
}

define i8 @i8_of_f32__f5e15905(float %x.arg) alignstack(16) "no-builtins" !dbg !123 {
entry:
  %.1 = alloca float, !dbg !124
  store float %x.arg, ptr %.1, !dbg !124
  %.2 = load float, ptr %.1, !dbg !125
  %.3 = call i8 @llvm.fptosi.sat.i8.f32(float %.2), !dbg !125
  %.4 = sext i8 %.3 to i64, !dbg !125
  %.5 = trunc i64 %.4 to i8
  ret i8 %.5, !dbg !125
}

define i16 @i16_of_f32__f5e15905(float %x.arg) alignstack(16) "no-builtins" !dbg !126 {
entry:
  %.1 = alloca float, !dbg !127
  store float %x.arg, ptr %.1, !dbg !127
  %.2 = load float, ptr %.1, !dbg !128
  %.3 = call i16 @llvm.fptosi.sat.i16.f32(float %.2), !dbg !128
  %.4 = sext i16 %.3 to i64, !dbg !128
  %.5 = trunc i64 %.4 to i16
  ret i16 %.5, !dbg !128
}

define i32 @i32_of_f32__f5e15905(float %x.arg) alignstack(16) "no-builtins" !dbg !129 {
entry:
  %.1 = alloca float, !dbg !130
  store float %x.arg, ptr %.1, !dbg !130
  %.2 = load float, ptr %.1, !dbg !131
  %.3 = call i32 @llvm.fptosi.sat.i32.f32(float %.2), !dbg !131
  %.4 = sext i32 %.3 to i64, !dbg !131
  %.5 = trunc i64 %.4 to i32
  ret i32 %.5, !dbg !131
}

define i64 @i64_of_f32__f5e15905(float %x.arg) alignstack(16) "no-builtins" !dbg !132 {
entry:
  %.1 = alloca float, !dbg !133
  store float %x.arg, ptr %.1, !dbg !133
  %.2 = load float, ptr %.1, !dbg !134
  %.3 = call i64 @llvm.fptosi.sat.i64.f32(float %.2), !dbg !134
  ret i64 %.3, !dbg !134
}

define i8 @u8_of_f32__f5e15905(float %x.arg) alignstack(16) "no-builtins" !dbg !135 {
entry:
  %.1 = alloca float, !dbg !136
  store float %x.arg, ptr %.1, !dbg !136
  %.2 = load float, ptr %.1, !dbg !137
  %.3 = call i8 @llvm.fptoui.sat.i8.f32(float %.2), !dbg !137
  %.4 = zext i8 %.3 to i64, !dbg !137
  %.5 = trunc i64 %.4 to i8
  ret i8 %.5, !dbg !137
}

define i16 @u16_of_f32__f5e15905(float %x.arg) alignstack(16) "no-builtins" !dbg !138 {
entry:
  %.1 = alloca float, !dbg !139
  store float %x.arg, ptr %.1, !dbg !139
  %.2 = load float, ptr %.1, !dbg !140
  %.3 = call i16 @llvm.fptoui.sat.i16.f32(float %.2), !dbg !140
  %.4 = zext i16 %.3 to i64, !dbg !140
  %.5 = trunc i64 %.4 to i16
  ret i16 %.5, !dbg !140
}

define i32 @u32_of_f32__f5e15905(float %x.arg) alignstack(16) "no-builtins" !dbg !141 {
entry:
  %.1 = alloca float, !dbg !142
  store float %x.arg, ptr %.1, !dbg !142
  %.2 = load float, ptr %.1, !dbg !143
  %.3 = call i32 @llvm.fptoui.sat.i32.f32(float %.2), !dbg !143
  %.4 = zext i32 %.3 to i64, !dbg !143
  %.5 = trunc i64 %.4 to i32
  ret i32 %.5, !dbg !143
}

define i64 @u64_of_f32__f5e15905(float %x.arg) alignstack(16) "no-builtins" !dbg !144 {
entry:
  %.1 = alloca float, !dbg !145
  store float %x.arg, ptr %.1, !dbg !145
  %.2 = load float, ptr %.1, !dbg !146
  %.3 = call i64 @llvm.fptoui.sat.i64.f32(float %.2), !dbg !146
  ret i64 %.3, !dbg !146
}

define i8 @i8_of_f64__f5e15905(double %x.arg) alignstack(16) "no-builtins" !dbg !147 {
entry:
  %.1 = alloca double, !dbg !148
  store double %x.arg, ptr %.1, !dbg !148
  %.2 = load double, ptr %.1, !dbg !149
  %.3 = call i8 @llvm.fptosi.sat.i8.f64(double %.2), !dbg !149
  %.4 = sext i8 %.3 to i64, !dbg !149
  %.5 = trunc i64 %.4 to i8
  ret i8 %.5, !dbg !149
}

define i16 @i16_of_f64__f5e15905(double %x.arg) alignstack(16) "no-builtins" !dbg !150 {
entry:
  %.1 = alloca double, !dbg !151
  store double %x.arg, ptr %.1, !dbg !151
  %.2 = load double, ptr %.1, !dbg !152
  %.3 = call i16 @llvm.fptosi.sat.i16.f64(double %.2), !dbg !152
  %.4 = sext i16 %.3 to i64, !dbg !152
  %.5 = trunc i64 %.4 to i16
  ret i16 %.5, !dbg !152
}

define i32 @i32_of_f64__f5e15905(double %x.arg) alignstack(16) "no-builtins" !dbg !153 {
entry:
  %.1 = alloca double, !dbg !154
  store double %x.arg, ptr %.1, !dbg !154
  %.2 = load double, ptr %.1, !dbg !155
  %.3 = call i32 @llvm.fptosi.sat.i32.f64(double %.2), !dbg !155
  %.4 = sext i32 %.3 to i64, !dbg !155
  %.5 = trunc i64 %.4 to i32
  ret i32 %.5, !dbg !155
}

define i64 @i64_of_f64__f5e15905(double %x.arg) alignstack(16) "no-builtins" !dbg !156 {
entry:
  %.1 = alloca double, !dbg !157
  store double %x.arg, ptr %.1, !dbg !157
  %.2 = load double, ptr %.1, !dbg !158
  %.3 = call i64 @llvm.fptosi.sat.i64.f64(double %.2), !dbg !158
  ret i64 %.3, !dbg !158
}

define i8 @u8_of_f64__f5e15905(double %x.arg) alignstack(16) "no-builtins" !dbg !159 {
entry:
  %.1 = alloca double, !dbg !160
  store double %x.arg, ptr %.1, !dbg !160
  %.2 = load double, ptr %.1, !dbg !161
  %.3 = call i8 @llvm.fptoui.sat.i8.f64(double %.2), !dbg !161
  %.4 = zext i8 %.3 to i64, !dbg !161
  %.5 = trunc i64 %.4 to i8
  ret i8 %.5, !dbg !161
}

define i16 @u16_of_f64__f5e15905(double %x.arg) alignstack(16) "no-builtins" !dbg !162 {
entry:
  %.1 = alloca double, !dbg !163
  store double %x.arg, ptr %.1, !dbg !163
  %.2 = load double, ptr %.1, !dbg !164
  %.3 = call i16 @llvm.fptoui.sat.i16.f64(double %.2), !dbg !164
  %.4 = zext i16 %.3 to i64, !dbg !164
  %.5 = trunc i64 %.4 to i16
  ret i16 %.5, !dbg !164
}

define i32 @u32_of_f64__f5e15905(double %x.arg) alignstack(16) "no-builtins" !dbg !165 {
entry:
  %.1 = alloca double, !dbg !166
  store double %x.arg, ptr %.1, !dbg !166
  %.2 = load double, ptr %.1, !dbg !167
  %.3 = call i32 @llvm.fptoui.sat.i32.f64(double %.2), !dbg !167
  %.4 = zext i32 %.3 to i64, !dbg !167
  %.5 = trunc i64 %.4 to i32
  ret i32 %.5, !dbg !167
}

define i64 @u64_of_f64__f5e15905(double %x.arg) alignstack(16) "no-builtins" !dbg !168 {
entry:
  %.1 = alloca double, !dbg !169
  store double %x.arg, ptr %.1, !dbg !169
  %.2 = load double, ptr %.1, !dbg !170
  %.3 = call i64 @llvm.fptoui.sat.i64.f64(double %.2), !dbg !170
  ret i64 %.3, !dbg !170
}

define i64 @first__f5e15905(%Option$i64 %o.arg) alignstack(16) "no-builtins" !dbg !171 {
entry:
  %.1 = alloca %Option$i64, !dbg !172
  store %Option$i64 %o.arg, ptr %.1, !dbg !172
  %.2 = getelementptr %Option$i64, ptr %.1, i32 0, i32 0, !dbg !173
  %.3 = load i8, ptr %.2, !dbg !173
  %.4 = icmp eq i8 %.3, 0  ; unwrap tag check (Ok/Some == 0), !dbg !173
  br i1 %.4, label %L0, label %L1, !dbg !173
L1:
  call void @llvm.trap()  ; unwrap of None / Err, !dbg !173
  unreachable, !dbg !173
L0:
  %.5 = getelementptr %Option$i64, ptr %.1, i32 0, i32 2, !dbg !173
  %.6 = load i64, ptr %.5, !dbg !173
  ret i64 %.6, !dbg !173
}

define i32 @main() alignstack(16) "no-builtins" !dbg !174 {
entry:
  %.1 = add i64 0, 0, !dbg !175
  %.2 = trunc i64 %.1 to i32
  ret i32 %.2, !dbg !175
}


@.str.0 = private constant [42 x i8] c"intrin.ritz:7:5: integer overflow in `+`\0A\00"
@.str.1 = private constant [42 x i8] c"intrin.ritz:9:5: integer overflow in `-`\0A\00"
@.str.2 = private constant [43 x i8] c"intrin.ritz:11:5: integer overflow in `*`\0A\00"
@.str.3 = private constant [43 x i8] c"intrin.ritz:13:5: integer overflow in `+`\0A\00"
@.str.4 = private constant [43 x i8] c"intrin.ritz:15:5: integer overflow in `-`\0A\00"
@.str.5 = private constant [43 x i8] c"intrin.ritz:17:5: integer overflow in `*`\0A\00"
@.str.6 = private constant [43 x i8] c"intrin.ritz:19:5: integer overflow in `+`\0A\00"
@.str.7 = private constant [43 x i8] c"intrin.ritz:21:5: integer overflow in `-`\0A\00"
@.str.8 = private constant [43 x i8] c"intrin.ritz:23:5: integer overflow in `*`\0A\00"
@.str.9 = private constant [43 x i8] c"intrin.ritz:25:5: integer overflow in `+`\0A\00"
@.str.10 = private constant [43 x i8] c"intrin.ritz:27:5: integer overflow in `-`\0A\00"
@.str.11 = private constant [43 x i8] c"intrin.ritz:29:5: integer overflow in `*`\0A\00"
@.str.12 = private constant [43 x i8] c"intrin.ritz:31:5: integer overflow in `+`\0A\00"
@.str.13 = private constant [43 x i8] c"intrin.ritz:33:5: integer overflow in `-`\0A\00"
@.str.14 = private constant [43 x i8] c"intrin.ritz:35:5: integer overflow in `*`\0A\00"
@.str.15 = private constant [43 x i8] c"intrin.ritz:37:5: integer overflow in `+`\0A\00"
@.str.16 = private constant [43 x i8] c"intrin.ritz:39:5: integer overflow in `-`\0A\00"
@.str.17 = private constant [43 x i8] c"intrin.ritz:41:5: integer overflow in `*`\0A\00"
@.str.18 = private constant [43 x i8] c"intrin.ritz:43:5: integer overflow in `+`\0A\00"
@.str.19 = private constant [43 x i8] c"intrin.ritz:45:5: integer overflow in `-`\0A\00"
@.str.20 = private constant [43 x i8] c"intrin.ritz:47:5: integer overflow in `*`\0A\00"
@.str.21 = private constant [43 x i8] c"intrin.ritz:49:5: integer overflow in `+`\0A\00"
@.str.22 = private constant [43 x i8] c"intrin.ritz:51:5: integer overflow in `-`\0A\00"
@.str.23 = private constant [43 x i8] c"intrin.ritz:53:5: integer overflow in `*`\0A\00"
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
!1 = !DIFile(filename: "intrin.ritz", directory: ".")
!2 = !DISubroutineType(types: !3)
!3 = !{}
!4 = !{i32 7, !"Dwarf Version", i32 5}
!5 = !{i32 2, !"Debug Info Version", i32 3}
!6 = distinct !DISubprogram(name: "sadd8", scope: !1, file: !1, line: 6, type: !2, scopeLine: 6, spFlags: DISPFlagDefinition, unit: !0)
!9 = distinct !DISubprogram(name: "ssub8", scope: !1, file: !1, line: 8, type: !2, scopeLine: 8, spFlags: DISPFlagDefinition, unit: !0)
!12 = distinct !DISubprogram(name: "smul8", scope: !1, file: !1, line: 10, type: !2, scopeLine: 10, spFlags: DISPFlagDefinition, unit: !0)
!15 = distinct !DISubprogram(name: "uadd8", scope: !1, file: !1, line: 12, type: !2, scopeLine: 12, spFlags: DISPFlagDefinition, unit: !0)
!18 = distinct !DISubprogram(name: "usub8", scope: !1, file: !1, line: 14, type: !2, scopeLine: 14, spFlags: DISPFlagDefinition, unit: !0)
!21 = distinct !DISubprogram(name: "umul8", scope: !1, file: !1, line: 16, type: !2, scopeLine: 16, spFlags: DISPFlagDefinition, unit: !0)
!24 = distinct !DISubprogram(name: "sadd16", scope: !1, file: !1, line: 18, type: !2, scopeLine: 18, spFlags: DISPFlagDefinition, unit: !0)
!27 = distinct !DISubprogram(name: "ssub16", scope: !1, file: !1, line: 20, type: !2, scopeLine: 20, spFlags: DISPFlagDefinition, unit: !0)
!30 = distinct !DISubprogram(name: "smul16", scope: !1, file: !1, line: 22, type: !2, scopeLine: 22, spFlags: DISPFlagDefinition, unit: !0)
!33 = distinct !DISubprogram(name: "uadd16", scope: !1, file: !1, line: 24, type: !2, scopeLine: 24, spFlags: DISPFlagDefinition, unit: !0)
!36 = distinct !DISubprogram(name: "usub16", scope: !1, file: !1, line: 26, type: !2, scopeLine: 26, spFlags: DISPFlagDefinition, unit: !0)
!39 = distinct !DISubprogram(name: "umul16", scope: !1, file: !1, line: 28, type: !2, scopeLine: 28, spFlags: DISPFlagDefinition, unit: !0)
!42 = distinct !DISubprogram(name: "sadd32", scope: !1, file: !1, line: 30, type: !2, scopeLine: 30, spFlags: DISPFlagDefinition, unit: !0)
!45 = distinct !DISubprogram(name: "ssub32", scope: !1, file: !1, line: 32, type: !2, scopeLine: 32, spFlags: DISPFlagDefinition, unit: !0)
!48 = distinct !DISubprogram(name: "smul32", scope: !1, file: !1, line: 34, type: !2, scopeLine: 34, spFlags: DISPFlagDefinition, unit: !0)
!51 = distinct !DISubprogram(name: "uadd32", scope: !1, file: !1, line: 36, type: !2, scopeLine: 36, spFlags: DISPFlagDefinition, unit: !0)
!54 = distinct !DISubprogram(name: "usub32", scope: !1, file: !1, line: 38, type: !2, scopeLine: 38, spFlags: DISPFlagDefinition, unit: !0)
!57 = distinct !DISubprogram(name: "umul32", scope: !1, file: !1, line: 40, type: !2, scopeLine: 40, spFlags: DISPFlagDefinition, unit: !0)
!60 = distinct !DISubprogram(name: "sadd64", scope: !1, file: !1, line: 42, type: !2, scopeLine: 42, spFlags: DISPFlagDefinition, unit: !0)
!63 = distinct !DISubprogram(name: "ssub64", scope: !1, file: !1, line: 44, type: !2, scopeLine: 44, spFlags: DISPFlagDefinition, unit: !0)
!66 = distinct !DISubprogram(name: "smul64", scope: !1, file: !1, line: 46, type: !2, scopeLine: 46, spFlags: DISPFlagDefinition, unit: !0)
!69 = distinct !DISubprogram(name: "uadd64", scope: !1, file: !1, line: 48, type: !2, scopeLine: 48, spFlags: DISPFlagDefinition, unit: !0)
!72 = distinct !DISubprogram(name: "usub64", scope: !1, file: !1, line: 50, type: !2, scopeLine: 50, spFlags: DISPFlagDefinition, unit: !0)
!75 = distinct !DISubprogram(name: "umul64", scope: !1, file: !1, line: 52, type: !2, scopeLine: 52, spFlags: DISPFlagDefinition, unit: !0)
!78 = distinct !DISubprogram(name: "rot8", scope: !1, file: !1, line: 56, type: !2, scopeLine: 56, spFlags: DISPFlagDefinition, unit: !0)
!81 = distinct !DISubprogram(name: "counts8", scope: !1, file: !1, line: 58, type: !2, scopeLine: 58, spFlags: DISPFlagDefinition, unit: !0)
!84 = distinct !DISubprogram(name: "rot16", scope: !1, file: !1, line: 60, type: !2, scopeLine: 60, spFlags: DISPFlagDefinition, unit: !0)
!87 = distinct !DISubprogram(name: "counts16", scope: !1, file: !1, line: 62, type: !2, scopeLine: 62, spFlags: DISPFlagDefinition, unit: !0)
!90 = distinct !DISubprogram(name: "rot32", scope: !1, file: !1, line: 64, type: !2, scopeLine: 64, spFlags: DISPFlagDefinition, unit: !0)
!93 = distinct !DISubprogram(name: "counts32", scope: !1, file: !1, line: 66, type: !2, scopeLine: 66, spFlags: DISPFlagDefinition, unit: !0)
!96 = distinct !DISubprogram(name: "rot64", scope: !1, file: !1, line: 68, type: !2, scopeLine: 68, spFlags: DISPFlagDefinition, unit: !0)
!99 = distinct !DISubprogram(name: "counts64", scope: !1, file: !1, line: 70, type: !2, scopeLine: 70, spFlags: DISPFlagDefinition, unit: !0)
!102 = distinct !DISubprogram(name: "swap16", scope: !1, file: !1, line: 72, type: !2, scopeLine: 72, spFlags: DISPFlagDefinition, unit: !0)
!105 = distinct !DISubprogram(name: "swap32", scope: !1, file: !1, line: 74, type: !2, scopeLine: 74, spFlags: DISPFlagDefinition, unit: !0)
!108 = distinct !DISubprogram(name: "swap64", scope: !1, file: !1, line: 76, type: !2, scopeLine: 76, spFlags: DISPFlagDefinition, unit: !0)
!111 = distinct !DISubprogram(name: "abs64", scope: !1, file: !1, line: 79, type: !2, scopeLine: 79, spFlags: DISPFlagDefinition, unit: !0)
!114 = distinct !DISubprogram(name: "abs32", scope: !1, file: !1, line: 81, type: !2, scopeLine: 81, spFlags: DISPFlagDefinition, unit: !0)
!117 = distinct !DISubprogram(name: "trunc64", scope: !1, file: !1, line: 85, type: !2, scopeLine: 85, spFlags: DISPFlagDefinition, unit: !0)
!120 = distinct !DISubprogram(name: "trunc32", scope: !1, file: !1, line: 87, type: !2, scopeLine: 87, spFlags: DISPFlagDefinition, unit: !0)
!123 = distinct !DISubprogram(name: "i8_of_f32", scope: !1, file: !1, line: 91, type: !2, scopeLine: 91, spFlags: DISPFlagDefinition, unit: !0)
!126 = distinct !DISubprogram(name: "i16_of_f32", scope: !1, file: !1, line: 93, type: !2, scopeLine: 93, spFlags: DISPFlagDefinition, unit: !0)
!129 = distinct !DISubprogram(name: "i32_of_f32", scope: !1, file: !1, line: 95, type: !2, scopeLine: 95, spFlags: DISPFlagDefinition, unit: !0)
!132 = distinct !DISubprogram(name: "i64_of_f32", scope: !1, file: !1, line: 97, type: !2, scopeLine: 97, spFlags: DISPFlagDefinition, unit: !0)
!135 = distinct !DISubprogram(name: "u8_of_f32", scope: !1, file: !1, line: 99, type: !2, scopeLine: 99, spFlags: DISPFlagDefinition, unit: !0)
!138 = distinct !DISubprogram(name: "u16_of_f32", scope: !1, file: !1, line: 101, type: !2, scopeLine: 101, spFlags: DISPFlagDefinition, unit: !0)
!141 = distinct !DISubprogram(name: "u32_of_f32", scope: !1, file: !1, line: 103, type: !2, scopeLine: 103, spFlags: DISPFlagDefinition, unit: !0)
!144 = distinct !DISubprogram(name: "u64_of_f32", scope: !1, file: !1, line: 105, type: !2, scopeLine: 105, spFlags: DISPFlagDefinition, unit: !0)
!147 = distinct !DISubprogram(name: "i8_of_f64", scope: !1, file: !1, line: 107, type: !2, scopeLine: 107, spFlags: DISPFlagDefinition, unit: !0)
!150 = distinct !DISubprogram(name: "i16_of_f64", scope: !1, file: !1, line: 109, type: !2, scopeLine: 109, spFlags: DISPFlagDefinition, unit: !0)
!153 = distinct !DISubprogram(name: "i32_of_f64", scope: !1, file: !1, line: 111, type: !2, scopeLine: 111, spFlags: DISPFlagDefinition, unit: !0)
!156 = distinct !DISubprogram(name: "i64_of_f64", scope: !1, file: !1, line: 113, type: !2, scopeLine: 113, spFlags: DISPFlagDefinition, unit: !0)
!159 = distinct !DISubprogram(name: "u8_of_f64", scope: !1, file: !1, line: 115, type: !2, scopeLine: 115, spFlags: DISPFlagDefinition, unit: !0)
!162 = distinct !DISubprogram(name: "u16_of_f64", scope: !1, file: !1, line: 117, type: !2, scopeLine: 117, spFlags: DISPFlagDefinition, unit: !0)
!165 = distinct !DISubprogram(name: "u32_of_f64", scope: !1, file: !1, line: 119, type: !2, scopeLine: 119, spFlags: DISPFlagDefinition, unit: !0)
!168 = distinct !DISubprogram(name: "u64_of_f64", scope: !1, file: !1, line: 121, type: !2, scopeLine: 121, spFlags: DISPFlagDefinition, unit: !0)
!171 = distinct !DISubprogram(name: "first", scope: !1, file: !1, line: 125, type: !2, scopeLine: 125, spFlags: DISPFlagDefinition, unit: !0)
!174 = distinct !DISubprogram(name: "main", scope: !1, file: !1, line: 128, type: !2, scopeLine: 128, spFlags: DISPFlagDefinition, unit: !0)
!7 = !DILocation(line: 6, column: 1, scope: !6)
!8 = !DILocation(line: 7, column: 5, scope: !6)
!10 = !DILocation(line: 8, column: 1, scope: !9)
!11 = !DILocation(line: 9, column: 5, scope: !9)
!13 = !DILocation(line: 10, column: 1, scope: !12)
!14 = !DILocation(line: 11, column: 5, scope: !12)
!16 = !DILocation(line: 12, column: 1, scope: !15)
!17 = !DILocation(line: 13, column: 5, scope: !15)
!19 = !DILocation(line: 14, column: 1, scope: !18)
!20 = !DILocation(line: 15, column: 5, scope: !18)
!22 = !DILocation(line: 16, column: 1, scope: !21)
!23 = !DILocation(line: 17, column: 5, scope: !21)
!25 = !DILocation(line: 18, column: 1, scope: !24)
!26 = !DILocation(line: 19, column: 5, scope: !24)
!28 = !DILocation(line: 20, column: 1, scope: !27)
!29 = !DILocation(line: 21, column: 5, scope: !27)
!31 = !DILocation(line: 22, column: 1, scope: !30)
!32 = !DILocation(line: 23, column: 5, scope: !30)
!34 = !DILocation(line: 24, column: 1, scope: !33)
!35 = !DILocation(line: 25, column: 5, scope: !33)
!37 = !DILocation(line: 26, column: 1, scope: !36)
!38 = !DILocation(line: 27, column: 5, scope: !36)
!40 = !DILocation(line: 28, column: 1, scope: !39)
!41 = !DILocation(line: 29, column: 5, scope: !39)
!43 = !DILocation(line: 30, column: 1, scope: !42)
!44 = !DILocation(line: 31, column: 5, scope: !42)
!46 = !DILocation(line: 32, column: 1, scope: !45)
!47 = !DILocation(line: 33, column: 5, scope: !45)
!49 = !DILocation(line: 34, column: 1, scope: !48)
!50 = !DILocation(line: 35, column: 5, scope: !48)
!52 = !DILocation(line: 36, column: 1, scope: !51)
!53 = !DILocation(line: 37, column: 5, scope: !51)
!55 = !DILocation(line: 38, column: 1, scope: !54)
!56 = !DILocation(line: 39, column: 5, scope: !54)
!58 = !DILocation(line: 40, column: 1, scope: !57)
!59 = !DILocation(line: 41, column: 5, scope: !57)
!61 = !DILocation(line: 42, column: 1, scope: !60)
!62 = !DILocation(line: 43, column: 5, scope: !60)
!64 = !DILocation(line: 44, column: 1, scope: !63)
!65 = !DILocation(line: 45, column: 5, scope: !63)
!67 = !DILocation(line: 46, column: 1, scope: !66)
!68 = !DILocation(line: 47, column: 5, scope: !66)
!70 = !DILocation(line: 48, column: 1, scope: !69)
!71 = !DILocation(line: 49, column: 5, scope: !69)
!73 = !DILocation(line: 50, column: 1, scope: !72)
!74 = !DILocation(line: 51, column: 5, scope: !72)
!76 = !DILocation(line: 52, column: 1, scope: !75)
!77 = !DILocation(line: 53, column: 5, scope: !75)
!79 = !DILocation(line: 56, column: 1, scope: !78)
!80 = !DILocation(line: 57, column: 5, scope: !78)
!82 = !DILocation(line: 58, column: 1, scope: !81)
!83 = !DILocation(line: 59, column: 5, scope: !81)
!85 = !DILocation(line: 60, column: 1, scope: !84)
!86 = !DILocation(line: 61, column: 5, scope: !84)
!88 = !DILocation(line: 62, column: 1, scope: !87)
!89 = !DILocation(line: 63, column: 5, scope: !87)
!91 = !DILocation(line: 64, column: 1, scope: !90)
!92 = !DILocation(line: 65, column: 5, scope: !90)
!94 = !DILocation(line: 66, column: 1, scope: !93)
!95 = !DILocation(line: 67, column: 5, scope: !93)
!97 = !DILocation(line: 68, column: 1, scope: !96)
!98 = !DILocation(line: 69, column: 5, scope: !96)
!100 = !DILocation(line: 70, column: 1, scope: !99)
!101 = !DILocation(line: 71, column: 5, scope: !99)
!103 = !DILocation(line: 72, column: 1, scope: !102)
!104 = !DILocation(line: 73, column: 5, scope: !102)
!106 = !DILocation(line: 74, column: 1, scope: !105)
!107 = !DILocation(line: 75, column: 5, scope: !105)
!109 = !DILocation(line: 76, column: 1, scope: !108)
!110 = !DILocation(line: 77, column: 5, scope: !108)
!112 = !DILocation(line: 79, column: 1, scope: !111)
!113 = !DILocation(line: 80, column: 5, scope: !111)
!115 = !DILocation(line: 81, column: 1, scope: !114)
!116 = !DILocation(line: 82, column: 5, scope: !114)
!118 = !DILocation(line: 85, column: 1, scope: !117)
!119 = !DILocation(line: 86, column: 5, scope: !117)
!121 = !DILocation(line: 87, column: 1, scope: !120)
!122 = !DILocation(line: 88, column: 5, scope: !120)
!124 = !DILocation(line: 91, column: 1, scope: !123)
!125 = !DILocation(line: 92, column: 5, scope: !123)
!127 = !DILocation(line: 93, column: 1, scope: !126)
!128 = !DILocation(line: 94, column: 5, scope: !126)
!130 = !DILocation(line: 95, column: 1, scope: !129)
!131 = !DILocation(line: 96, column: 5, scope: !129)
!133 = !DILocation(line: 97, column: 1, scope: !132)
!134 = !DILocation(line: 98, column: 5, scope: !132)
!136 = !DILocation(line: 99, column: 1, scope: !135)
!137 = !DILocation(line: 100, column: 5, scope: !135)
!139 = !DILocation(line: 101, column: 1, scope: !138)
!140 = !DILocation(line: 102, column: 5, scope: !138)
!142 = !DILocation(line: 103, column: 1, scope: !141)
!143 = !DILocation(line: 104, column: 5, scope: !141)
!145 = !DILocation(line: 105, column: 1, scope: !144)
!146 = !DILocation(line: 106, column: 5, scope: !144)
!148 = !DILocation(line: 107, column: 1, scope: !147)
!149 = !DILocation(line: 108, column: 5, scope: !147)
!151 = !DILocation(line: 109, column: 1, scope: !150)
!152 = !DILocation(line: 110, column: 5, scope: !150)
!154 = !DILocation(line: 111, column: 1, scope: !153)
!155 = !DILocation(line: 112, column: 5, scope: !153)
!157 = !DILocation(line: 113, column: 1, scope: !156)
!158 = !DILocation(line: 114, column: 5, scope: !156)
!160 = !DILocation(line: 115, column: 1, scope: !159)
!161 = !DILocation(line: 116, column: 5, scope: !159)
!163 = !DILocation(line: 117, column: 1, scope: !162)
!164 = !DILocation(line: 118, column: 5, scope: !162)
!166 = !DILocation(line: 119, column: 1, scope: !165)
!167 = !DILocation(line: 120, column: 5, scope: !165)
!169 = !DILocation(line: 121, column: 1, scope: !168)
!170 = !DILocation(line: 122, column: 5, scope: !168)
!172 = !DILocation(line: 125, column: 1, scope: !171)
!173 = !DILocation(line: 126, column: 5, scope: !171)
!175 = !DILocation(line: 129, column: 5, scope: !174)
