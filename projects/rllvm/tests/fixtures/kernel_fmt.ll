; ModuleID = 'ritz1_output'
target triple = "x86_64-unknown-none-elf"

%Span$u8 = type {ptr, i64}
%StrView = type {ptr, i64}





define %StrView @fmt_u64_into(%Span$u8 %buf.arg, i64 %n.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %Span$u8
  %.2 = alloca i64
  store %Span$u8 %buf.arg, ptr %.1
  store i64 %n.arg, ptr %.2
  %.3 = load %Span$u8, ptr %.1
  %.4 = add i64 0, 20
  %.5 = getelementptr [43 x i8], ptr @.str.0, i64 0, i64 0
  %.6 = insertvalue %Span$u8 undef, ptr %.5, 0
  %.7 = insertvalue %Span$u8 %.6, i64 42, 1
  %.8 = extractvalue %Span$u8 %.7, 0
  %.9 = extractvalue %Span$u8 %.7, 1
  %.10 = insertvalue %StrView undef, ptr %.8, 0
  %.11 = insertvalue %StrView %.10, i64 %.9, 1
  call void @fmt_need__1e83cded(%Span$u8 %.3, i64 %.4, %StrView %.11)
  %.12 = load %Span$u8, ptr %.1
  %.13 = add i64 0, 0
  %.14 = load i64, ptr %.2
  %.15 = call %StrView @fmt_u64_digits__1e83cded(%Span$u8 %.12, i64 %.13, i64 %.14)
  ret %StrView %.15
}

define %StrView @fmt_i64_into(%Span$u8 %buf.arg, i64 %n.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %Span$u8
  %.2 = alloca i64
  %.25 = alloca i64
  store %Span$u8 %buf.arg, ptr %.1
  store i64 %n.arg, ptr %.2
  %.3 = load %Span$u8, ptr %.1
  %.4 = add i64 0, 20
  %.5 = getelementptr [43 x i8], ptr @.str.1, i64 0, i64 0
  %.6 = insertvalue %Span$u8 undef, ptr %.5, 0
  %.7 = insertvalue %Span$u8 %.6, i64 42, 1
  %.8 = extractvalue %Span$u8 %.7, 0
  %.9 = extractvalue %Span$u8 %.7, 1
  %.10 = insertvalue %StrView undef, ptr %.8, 0
  %.11 = insertvalue %StrView %.10, i64 %.9, 1
  call void @fmt_need__1e83cded(%Span$u8 %.3, i64 %.4, %StrView %.11)
  %.12 = load i64, ptr %.2
  %.13 = add i64 0, 0
  %.14 = icmp slt i64 %.12, %.13
  br i1 %.14, label %L0, label %L2
L0:
  %.15 = getelementptr %Span$u8, ptr %.1, i32 0, i32 0
  %.16 = load ptr, ptr %.15
  %.17 = ptrtoint ptr %.16 to i64
  %.18 = add i64 0, 0
  %.19 = inttoptr i64 %.17 to ptr
  %.20 = getelementptr i8, ptr %.19, i64 %.18
  %.21 = ptrtoint ptr %.20 to i64
  %.22 = inttoptr i64 %.21 to ptr
  %.23 = add i64 0, 45
  %.24 = trunc i64 %.23 to i8
  store i8 %.24, ptr %.22
  %.26 = load i64, ptr %.2
  store i64 %.26, ptr %.25
  %.27 = load %Span$u8, ptr %.1
  %.28 = add i64 0, 1
  %.29 = add i64 0, 0
  %.30 = load i64, ptr %.25
  %.31 = sub i64 %.29, %.30
  %.32 = call %StrView @fmt_u64_digits__1e83cded(%Span$u8 %.27, i64 %.28, i64 %.31)
  ret %StrView %.32
L3:
  br label %L2
L2:
  %.33 = load %Span$u8, ptr %.1
  %.34 = add i64 0, 0
  %.35 = load i64, ptr %.2
  %.36 = call %StrView @fmt_u64_digits__1e83cded(%Span$u8 %.33, i64 %.34, i64 %.35)
  ret %StrView %.36
}

define %StrView @fmt_u64_hex_into(%Span$u8 %buf.arg, i64 %n.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %Span$u8
  %.2 = alloca i64
  store %Span$u8 %buf.arg, ptr %.1
  store i64 %n.arg, ptr %.2
  %.3 = load %Span$u8, ptr %.1
  %.4 = add i64 0, 16
  %.5 = getelementptr [47 x i8], ptr @.str.2, i64 0, i64 0
  %.6 = insertvalue %Span$u8 undef, ptr %.5, 0
  %.7 = insertvalue %Span$u8 %.6, i64 46, 1
  %.8 = extractvalue %Span$u8 %.7, 0
  %.9 = extractvalue %Span$u8 %.7, 1
  %.10 = insertvalue %StrView undef, ptr %.8, 0
  %.11 = insertvalue %StrView %.10, i64 %.9, 1
  call void @fmt_need__1e83cded(%Span$u8 %.3, i64 %.4, %StrView %.11)
  %.12 = load %Span$u8, ptr %.1
  %.13 = load i64, ptr %.2
  %.14 = add i64 0, 16
  %.15 = add i64 0, 0
  %.16 = trunc i64 %.15 to i1
  %.17 = call %StrView @fmt_u64_radix_digits__1e83cded(%Span$u8 %.12, i64 %.13, i64 %.14, i1 %.16)
  ret %StrView %.17
}

define %StrView @fmt_u64_radix_into(%Span$u8 %buf.arg, i64 %n.arg, i64 %radix.arg, i1 %upper.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %Span$u8
  %.2 = alloca i64
  %.3 = alloca i64
  %.4 = alloca i64
  %.22 = alloca %StrView
  store %Span$u8 %buf.arg, ptr %.1
  store i64 %n.arg, ptr %.2
  store i64 %radix.arg, ptr %.3
  %.5 = zext i1 %upper.arg to i64
  store i64 %.5, ptr %.4
  %.6 = load %Span$u8, ptr %.1
  %.7 = add i64 0, 64
  %.8 = getelementptr [49 x i8], ptr @.str.3, i64 0, i64 0
  %.9 = insertvalue %Span$u8 undef, ptr %.8, 0
  %.10 = insertvalue %Span$u8 %.9, i64 48, 1
  %.11 = extractvalue %Span$u8 %.10, 0
  %.12 = extractvalue %Span$u8 %.10, 1
  %.13 = insertvalue %StrView undef, ptr %.11, 0
  %.14 = insertvalue %StrView %.13, i64 %.12, 1
  call void @fmt_need__1e83cded(%Span$u8 %.6, i64 %.7, %StrView %.14)
  br label %L0
L0:
  %.15 = load i64, ptr %.3
  %.16 = add i64 0, 2
  %.17 = icmp ult i64 %.15, %.16
  br i1 %.17, label %L2, label %L1
L1:
  %.18 = load i64, ptr %.3
  %.19 = add i64 0, 16
  %.20 = icmp ugt i64 %.18, %.19
  br label %L2
L2:
  %.21 = phi i1 [ true, %L0 ], [ %.20, %L1 ]
  br i1 %.21, label %L3, label %L5
L3:
  %.23 = getelementptr [40 x i8], ptr @.str.4, i64 0, i64 0
  %.24 = insertvalue %Span$u8 undef, ptr %.23, 0
  %.25 = insertvalue %Span$u8 %.24, i64 39, 1
  %.26 = extractvalue %Span$u8 %.25, 0
  %.27 = extractvalue %Span$u8 %.25, 1
  %.28 = insertvalue %StrView undef, ptr %.26, 0
  %.29 = insertvalue %StrView %.28, i64 %.27, 1
  store %StrView %.29, ptr %.22
  %.30 = getelementptr %StrView, ptr %.22, i32 0, i32 0
  %.31 = load ptr, ptr %.30
  %.32 = ptrtoint ptr %.31 to i64
  %.33 = getelementptr %StrView, ptr %.22, i32 0, i32 1
  %.34 = load i64, ptr %.33
  %.35 = add i64 0, 101
  %.36 = trunc i64 %.35 to i32
  %.37 = inttoptr i64 %.32 to ptr
  call void @ritz_platform_fatal(ptr %.37, i64 %.34, i32 %.36)
  br label %L5
L5:
  %.38 = load %Span$u8, ptr %.1
  %.39 = load i64, ptr %.2
  %.40 = load i64, ptr %.3
  %.41 = load i64, ptr %.4
  %.42 = trunc i64 %.41 to i1
  %.43 = call %StrView @fmt_u64_radix_digits__1e83cded(%Span$u8 %.38, i64 %.39, i64 %.40, i1 %.42)
  ret %StrView %.43
}

define void @fmt_need__1e83cded(%Span$u8 %buf.arg, i64 %need.arg, %StrView %msg.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %Span$u8
  %.2 = alloca i64
  %.3 = alloca %StrView
  store %Span$u8 %buf.arg, ptr %.1
  store i64 %need.arg, ptr %.2
  store %StrView %msg.arg, ptr %.3
  %.4 = getelementptr %Span$u8, ptr %.1, i32 0, i32 1
  %.5 = load i64, ptr %.4
  %.6 = load i64, ptr %.2
  %.7 = icmp slt i64 %.5, %.6
  br i1 %.7, label %L0, label %L2
L0:
  %.8 = getelementptr %StrView, ptr %.3, i32 0, i32 0
  %.9 = load ptr, ptr %.8
  %.10 = ptrtoint ptr %.9 to i64
  %.11 = getelementptr %StrView, ptr %.3, i32 0, i32 1
  %.12 = load i64, ptr %.11
  %.13 = add i64 0, 101
  %.14 = trunc i64 %.13 to i32
  %.15 = inttoptr i64 %.10 to ptr
  call void @ritz_platform_fatal(ptr %.15, i64 %.12, i32 %.14)
  br label %L2
L2:
  ret void
}

define %StrView @fmt_u64_digits__1e83cded(%Span$u8 %buf.arg, i64 %at.arg, i64 %n.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %Span$u8
  %.2 = alloca i64
  %.3 = alloca i64
  %.4 = alloca i64
  %.6 = alloca i64
  %.23 = alloca i64
  %.25 = alloca i64
  %.66 = alloca %StrView
  store %Span$u8 %buf.arg, ptr %.1
  store i64 %at.arg, ptr %.2
  store i64 %n.arg, ptr %.3
  %.5 = add i64 0, 1
  store i64 %.5, ptr %.4
  %.7 = load i64, ptr %.3
  %.8 = add i64 0, 10
  %.9 = icmp eq i64 %.8, 0
  br i1 %.9, label %L0, label %L1
L0:
  call void @__ritz_overflow_trap(ptr @.str.5, i64 42)
  unreachable
L1:
  %.10 = udiv i64 %.7, %.8
  store i64 %.10, ptr %.6
  br label %L2
L2:
  %.11 = load i64, ptr %.6
  %.12 = add i64 0, 0
  %.13 = icmp ne i64 %.11, %.12
  br i1 %.13, label %L3, label %L4
L3:
  %.14 = load i64, ptr %.4
  %.15 = add i64 0, 1
  %.16 = call { i64, i1 } @llvm.sadd.with.overflow.i64(i64 %.14, i64 %.15)
  %.17 = extractvalue { i64, i1 } %.16, 0
  %.18 = extractvalue { i64, i1 } %.16, 1
  br i1 %.18, label %L5, label %L6
L5:
  call void @__ritz_overflow_trap(ptr @.str.6, i64 41)
  unreachable
L6:
  store i64 %.17, ptr %.4
  %.19 = load i64, ptr %.6
  %.20 = add i64 0, 10
  %.21 = icmp eq i64 %.20, 0
  br i1 %.21, label %L7, label %L8
L7:
  call void @__ritz_overflow_trap(ptr @.str.7, i64 42)
  unreachable
L8:
  %.22 = udiv i64 %.19, %.20
  store i64 %.22, ptr %.6
  br label %L2
L4:
  %.24 = load i64, ptr %.3
  store i64 %.24, ptr %.23
  %.26 = load i64, ptr %.2
  %.27 = load i64, ptr %.4
  %.28 = call { i64, i1 } @llvm.sadd.with.overflow.i64(i64 %.26, i64 %.27)
  %.29 = extractvalue { i64, i1 } %.28, 0
  %.30 = extractvalue { i64, i1 } %.28, 1
  br i1 %.30, label %L9, label %L10
L9:
  call void @__ritz_overflow_trap(ptr @.str.8, i64 42)
  unreachable
L10:
  %.31 = add i64 0, 1
  %.32 = call { i64, i1 } @llvm.ssub.with.overflow.i64(i64 %.29, i64 %.31)
  %.33 = extractvalue { i64, i1 } %.32, 0
  %.34 = extractvalue { i64, i1 } %.32, 1
  br i1 %.34, label %L11, label %L12
L11:
  call void @__ritz_overflow_trap(ptr @.str.9, i64 42)
  unreachable
L12:
  store i64 %.33, ptr %.25
  br label %L13
L13:
  %.35 = load i64, ptr %.25
  %.36 = load i64, ptr %.2
  %.37 = icmp sge i64 %.35, %.36
  br i1 %.37, label %L14, label %L15
L14:
  %.38 = getelementptr %Span$u8, ptr %.1, i32 0, i32 0
  %.39 = load ptr, ptr %.38
  %.40 = ptrtoint ptr %.39 to i64
  %.41 = load i64, ptr %.25
  %.42 = inttoptr i64 %.40 to ptr
  %.43 = getelementptr i8, ptr %.42, i64 %.41
  %.44 = ptrtoint ptr %.43 to i64
  %.45 = inttoptr i64 %.44 to ptr
  %.46 = load i64, ptr %.23
  %.47 = add i64 0, 10
  %.48 = icmp eq i64 %.47, 0
  br i1 %.48, label %L16, label %L17
L16:
  call void @__ritz_overflow_trap(ptr @.str.10, i64 42)
  unreachable
L17:
  %.49 = urem i64 %.46, %.47
  %.50 = add i64 0, 48
  %.51 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.49, i64 %.50)
  %.52 = extractvalue { i64, i1 } %.51, 0
  %.53 = extractvalue { i64, i1 } %.51, 1
  br i1 %.53, label %L18, label %L19
L18:
  call void @__ritz_overflow_trap(ptr @.str.11, i64 42)
  unreachable
L19:
  %.54 = trunc i64 %.52 to i8
  %.55 = zext i8 %.54 to i64
  %.56 = trunc i64 %.55 to i8
  store i8 %.56, ptr %.45
  %.57 = load i64, ptr %.23
  %.58 = add i64 0, 10
  %.59 = icmp eq i64 %.58, 0
  br i1 %.59, label %L20, label %L21
L20:
  call void @__ritz_overflow_trap(ptr @.str.12, i64 42)
  unreachable
L21:
  %.60 = udiv i64 %.57, %.58
  store i64 %.60, ptr %.23
  %.61 = load i64, ptr %.25
  %.62 = add i64 0, 1
  %.63 = call { i64, i1 } @llvm.ssub.with.overflow.i64(i64 %.61, i64 %.62)
  %.64 = extractvalue { i64, i1 } %.63, 0
  %.65 = extractvalue { i64, i1 } %.63, 1
  br i1 %.65, label %L22, label %L23
L22:
  call void @__ritz_overflow_trap(ptr @.str.13, i64 41)
  unreachable
L23:
  store i64 %.64, ptr %.25
  br label %L13
L15:
  %.67 = getelementptr %Span$u8, ptr %.1, i32 0, i32 0
  %.68 = load ptr, ptr %.67
  %.69 = ptrtoint ptr %.68 to i64
  %.70 = getelementptr %StrView, ptr %.66, i32 0, i32 0
  %.71 = inttoptr i64 %.69 to ptr  ; #1754 *T->@&T
  store ptr %.71, ptr %.70
  %.72 = load i64, ptr %.2
  %.73 = load i64, ptr %.4
  %.74 = call { i64, i1 } @llvm.sadd.with.overflow.i64(i64 %.72, i64 %.73)
  %.75 = extractvalue { i64, i1 } %.74, 0
  %.76 = extractvalue { i64, i1 } %.74, 1
  br i1 %.76, label %L24, label %L25
L24:
  call void @__ritz_overflow_trap(ptr @.str.14, i64 42)
  unreachable
L25:
  %.77 = getelementptr %StrView, ptr %.66, i32 0, i32 1
  store i64 %.75, ptr %.77
  %.78 = load %StrView, ptr %.66
  ret %StrView %.78
}

define %StrView @fmt_u64_radix_digits__1e83cded(%Span$u8 %buf.arg, i64 %n.arg, i64 %radix.arg, i1 %upper.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %Span$u8
  %.2 = alloca i64
  %.3 = alloca i64
  %.4 = alloca i64
  %.6 = alloca i64
  %.8 = alloca i64
  %.25 = alloca i64
  %.30 = alloca i64
  %.32 = alloca i64
  %.41 = alloca i64
  %.90 = alloca %StrView
  store %Span$u8 %buf.arg, ptr %.1
  store i64 %n.arg, ptr %.2
  store i64 %radix.arg, ptr %.3
  %.5 = zext i1 %upper.arg to i64
  store i64 %.5, ptr %.4
  %.7 = add i64 0, 1
  store i64 %.7, ptr %.6
  %.9 = load i64, ptr %.2
  %.10 = load i64, ptr %.3
  %.11 = icmp eq i64 %.10, 0
  br i1 %.11, label %L0, label %L1
L0:
  call void @__ritz_overflow_trap(ptr @.str.15, i64 42)
  unreachable
L1:
  %.12 = udiv i64 %.9, %.10
  store i64 %.12, ptr %.8
  br label %L2
L2:
  %.13 = load i64, ptr %.8
  %.14 = add i64 0, 0
  %.15 = icmp ne i64 %.13, %.14
  br i1 %.15, label %L3, label %L4
L3:
  %.16 = load i64, ptr %.6
  %.17 = add i64 0, 1
  %.18 = call { i64, i1 } @llvm.sadd.with.overflow.i64(i64 %.16, i64 %.17)
  %.19 = extractvalue { i64, i1 } %.18, 0
  %.20 = extractvalue { i64, i1 } %.18, 1
  br i1 %.20, label %L5, label %L6
L5:
  call void @__ritz_overflow_trap(ptr @.str.16, i64 41)
  unreachable
L6:
  store i64 %.19, ptr %.6
  %.21 = load i64, ptr %.8
  %.22 = load i64, ptr %.3
  %.23 = icmp eq i64 %.22, 0
  br i1 %.23, label %L7, label %L8
L7:
  call void @__ritz_overflow_trap(ptr @.str.17, i64 42)
  unreachable
L8:
  %.24 = udiv i64 %.21, %.22
  store i64 %.24, ptr %.8
  br label %L2
L4:
  %.26 = add i64 0, 87
  store i64 %.26, ptr %.25
  %.27 = load i64, ptr %.4
  %.28 = icmp ne i64 %.27, 0
  br i1 %.28, label %L9, label %L11
L9:
  %.29 = add i64 0, 55
  store i64 %.29, ptr %.25
  br label %L11
L11:
  %.31 = load i64, ptr %.2
  store i64 %.31, ptr %.30
  %.33 = load i64, ptr %.6
  %.34 = add i64 0, 1
  %.35 = call { i64, i1 } @llvm.ssub.with.overflow.i64(i64 %.33, i64 %.34)
  %.36 = extractvalue { i64, i1 } %.35, 0
  %.37 = extractvalue { i64, i1 } %.35, 1
  br i1 %.37, label %L12, label %L13
L12:
  call void @__ritz_overflow_trap(ptr @.str.18, i64 43)
  unreachable
L13:
  store i64 %.36, ptr %.32
  br label %L14
L14:
  %.38 = load i64, ptr %.32
  %.39 = add i64 0, 0
  %.40 = icmp sge i64 %.38, %.39
  br i1 %.40, label %L15, label %L16
L15:
  %.42 = load i64, ptr %.30
  %.43 = load i64, ptr %.3
  %.44 = icmp eq i64 %.43, 0
  br i1 %.44, label %L17, label %L18
L17:
  call void @__ritz_overflow_trap(ptr @.str.19, i64 43)
  unreachable
L18:
  %.45 = urem i64 %.42, %.43
  store i64 %.45, ptr %.41
  %.46 = load i64, ptr %.41
  %.47 = add i64 0, 10
  %.48 = icmp ult i64 %.46, %.47
  br i1 %.48, label %L19, label %L20
L19:
  %.49 = getelementptr %Span$u8, ptr %.1, i32 0, i32 0
  %.50 = load ptr, ptr %.49
  %.51 = ptrtoint ptr %.50 to i64
  %.52 = load i64, ptr %.32
  %.53 = inttoptr i64 %.51 to ptr
  %.54 = getelementptr i8, ptr %.53, i64 %.52
  %.55 = ptrtoint ptr %.54 to i64
  %.56 = inttoptr i64 %.55 to ptr
  %.57 = load i64, ptr %.41
  %.58 = add i64 0, 48
  %.59 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.57, i64 %.58)
  %.60 = extractvalue { i64, i1 } %.59, 0
  %.61 = extractvalue { i64, i1 } %.59, 1
  br i1 %.61, label %L22, label %L23
L22:
  call void @__ritz_overflow_trap(ptr @.str.20, i64 43)
  unreachable
L23:
  %.62 = trunc i64 %.60 to i8
  %.63 = zext i8 %.62 to i64
  %.64 = trunc i64 %.63 to i8
  store i8 %.64, ptr %.56
  br label %L21
L20:
  %.65 = getelementptr %Span$u8, ptr %.1, i32 0, i32 0
  %.66 = load ptr, ptr %.65
  %.67 = ptrtoint ptr %.66 to i64
  %.68 = load i64, ptr %.32
  %.69 = inttoptr i64 %.67 to ptr
  %.70 = getelementptr i8, ptr %.69, i64 %.68
  %.71 = ptrtoint ptr %.70 to i64
  %.72 = inttoptr i64 %.71 to ptr
  %.73 = load i64, ptr %.41
  %.74 = load i64, ptr %.25
  %.75 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.73, i64 %.74)
  %.76 = extractvalue { i64, i1 } %.75, 0
  %.77 = extractvalue { i64, i1 } %.75, 1
  br i1 %.77, label %L24, label %L25
L24:
  call void @__ritz_overflow_trap(ptr @.str.21, i64 43)
  unreachable
L25:
  %.78 = trunc i64 %.76 to i8
  %.79 = zext i8 %.78 to i64
  %.80 = trunc i64 %.79 to i8
  store i8 %.80, ptr %.72
  br label %L21
L21:
  %.81 = load i64, ptr %.30
  %.82 = load i64, ptr %.3
  %.83 = icmp eq i64 %.82, 0
  br i1 %.83, label %L26, label %L27
L26:
  call void @__ritz_overflow_trap(ptr @.str.22, i64 43)
  unreachable
L27:
  %.84 = udiv i64 %.81, %.82
  store i64 %.84, ptr %.30
  %.85 = load i64, ptr %.32
  %.86 = add i64 0, 1
  %.87 = call { i64, i1 } @llvm.ssub.with.overflow.i64(i64 %.85, i64 %.86)
  %.88 = extractvalue { i64, i1 } %.87, 0
  %.89 = extractvalue { i64, i1 } %.87, 1
  br i1 %.89, label %L28, label %L29
L28:
  call void @__ritz_overflow_trap(ptr @.str.23, i64 42)
  unreachable
L29:
  store i64 %.88, ptr %.32
  br label %L14
L16:
  %.91 = getelementptr %Span$u8, ptr %.1, i32 0, i32 0
  %.92 = load ptr, ptr %.91
  %.93 = ptrtoint ptr %.92 to i64
  %.94 = getelementptr %StrView, ptr %.90, i32 0, i32 0
  %.95 = inttoptr i64 %.93 to ptr  ; #1754 *T->@&T
  store ptr %.95, ptr %.94
  %.96 = load i64, ptr %.6
  %.97 = getelementptr %StrView, ptr %.90, i32 0, i32 1
  store i64 %.96, ptr %.97
  %.98 = load %StrView, ptr %.90
  ret %StrView %.98
}


@.str.0 = private constant [43 x i8] c"fmt_u64_into: buffer shorter than 20 bytes\00"
@.str.1 = private constant [43 x i8] c"fmt_i64_into: buffer shorter than 20 bytes\00"
@.str.2 = private constant [47 x i8] c"fmt_u64_hex_into: buffer shorter than 16 bytes\00"
@.str.3 = private constant [49 x i8] c"fmt_u64_radix_into: buffer shorter than 64 bytes\00"
@.str.4 = private constant [40 x i8] c"fmt_u64_radix_into: radix outside 2..16\00"
@.str.5 = private constant [43 x i8] c"digits.ritz:81:18: division by zero in `/`\00"
@.str.6 = private constant [42 x i8] c"digits.ritz:83:9: integer overflow in `+`\00"
@.str.7 = private constant [43 x i8] c"digits.ritz:84:13: division by zero in `/`\00"
@.str.8 = private constant [43 x i8] c"digits.ritz:87:18: integer overflow in `+`\00"
@.str.9 = private constant [43 x i8] c"digits.ritz:87:18: integer overflow in `-`\00"
@.str.10 = private constant [43 x i8] c"digits.ritz:89:20: division by zero in `%`\00"
@.str.11 = private constant [43 x i8] c"digits.ritz:89:20: integer overflow in `+`\00"
@.str.12 = private constant [43 x i8] c"digits.ritz:90:13: division by zero in `/`\00"
@.str.13 = private constant [42 x i8] c"digits.ritz:91:9: integer overflow in `-`\00"
@.str.14 = private constant [43 x i8] c"digits.ritz:92:34: integer overflow in `+`\00"
@.str.15 = private constant [43 x i8] c"digits.ritz:96:18: division by zero in `/`\00"
@.str.16 = private constant [42 x i8] c"digits.ritz:98:9: integer overflow in `+`\00"
@.str.17 = private constant [43 x i8] c"digits.ritz:99:13: division by zero in `/`\00"
@.str.18 = private constant [44 x i8] c"digits.ritz:105:18: integer overflow in `-`\00"
@.str.19 = private constant [44 x i8] c"digits.ritz:107:26: division by zero in `%`\00"
@.str.20 = private constant [44 x i8] c"digits.ritz:109:23: integer overflow in `+`\00"
@.str.21 = private constant [44 x i8] c"digits.ritz:111:23: integer overflow in `+`\00"
@.str.22 = private constant [44 x i8] c"digits.ritz:112:13: division by zero in `/`\00"
@.str.23 = private constant [43 x i8] c"digits.ritz:113:9: integer overflow in `-`\00"
declare void @ritz_platform_fatal(ptr, i64, i32) "no-builtins"

declare { i64, i1 } @llvm.sadd.with.overflow.i64(i64, i64)
declare { i64, i1 } @llvm.uadd.with.overflow.i64(i64, i64)
declare { i64, i1 } @llvm.ssub.with.overflow.i64(i64, i64)
define internal void @__ritz_overflow_trap(ptr %msg, i64 %len) cold noinline noreturn nounwind noredzone {
entry:
  call void @ritz_platform_fatal(ptr %msg, i64 %len, i32 1)
  unreachable
}
