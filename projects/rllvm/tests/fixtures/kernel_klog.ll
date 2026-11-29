; ModuleID = 'ritz1_output'
target triple = "x86_64-unknown-none-elf"

%Span$u8 = type {ptr, i64}
%StrView = type {ptr, i64}
%SplitPair = type {%StrView, %StrView}
%CpuidResult = type {i32, i32, i32, i32}
%LogHold = type {i1, i1}

%Option$i64 = type { i8, [7 x i8], [8 x i8] }
%Option$SplitPair = type { i8, [7 x i8], [32 x i8] }

%Ordering = type { i8 }
%T = type { i8 }

@g_com1_present = weak_odr global i1 1
@serial_input_buf = weak_odr global [256 x i8] zeroinitializer
@serial_input_head = weak_odr global i32 0
@serial_input_tail = weak_odr global i32 0
@serial_input_count = weak_odr global i32 0
@serial_output_buf = weak_odr global [4096 x i8] zeroinitializer
@serial_output_head = weak_odr global i32 0
@serial_output_tail = weak_odr global i32 0
@serial_output_count = weak_odr global i32 0
@serial_ier_state = weak_odr global i64 0
@klog_next = weak_odr global i32 0
@klog_serving = weak_odr global i32 0
@klog_save_if = weak_odr global i1 0
@klog_unlocked = weak_odr global i1 0
@ring_buffer = weak_odr global [16384 x i8] zeroinitializer
@ring_head = weak_odr global i64 0
@ring_wrapped = weak_odr global i1 0
@ring_total = weak_odr global i64 0
@klog_console_on = weak_odr global i1 0
@klog_console_sink = weak_odr global ptr zeroinitializer
@klog_to_serial = weak_odr global i1 1


define void @klog_irqsave(i1 %on.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  %.2 = zext i1 %on.arg to i64
  store i64 %.2, ptr %.1
  %.3 = load i64, ptr %.1
  %.4 = trunc i64 %.3 to i1
  store i1 %.4, ptr @klog_save_if
  ret void
}

define void @klog_emergency() alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = add i64 0, 1
  %.2 = trunc i64 %.1 to i1
  store i1 %.2, ptr @klog_unlocked
  ret void
}

define i1 @klog_lock_held() alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = getelementptr i8, ptr @klog_next, i64 0
  %.2 = ptrtoint ptr %.1 to i64
  %.3 = inttoptr i64 %.2 to ptr
  %.4 = load atomic i32, ptr %.3 seq_cst, align 4
  %.5 = zext i32 %.4 to i64
  %.6 = getelementptr i8, ptr @klog_serving, i64 0
  %.7 = ptrtoint ptr %.6 to i64
  %.8 = inttoptr i64 %.7 to ptr
  %.9 = load atomic i32, ptr %.8 seq_cst, align 4
  %.10 = zext i32 %.9 to i64
  %.11 = icmp ne i64 %.5, %.10
  ret i1 %.11
}

define %LogHold @klog_take__f906f6a4() alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  %.11 = alloca i32
  %.18 = alloca i64
  %.39 = alloca %LogHold
  %.47 = alloca i32
  %.66 = alloca %LogHold
  %.2 = add i64 0, 0
  store i64 %.2, ptr %.1
  %.3 = load i1, ptr @klog_save_if
  %.4 = zext i1 %.3 to i64
  %.5 = icmp ne i64 %.4, 0
  br i1 %.5, label %L0, label %L2
L0:
  %.6 = call i1 @interrupts_enabled()
  %.7 = zext i1 %.6 to i64
  store i64 %.7, ptr %.1
  call void @disable_interrupts()
  br label %L2
L2:
  %.8 = load i1, ptr @klog_unlocked
  %.9 = zext i1 %.8 to i64
  %.10 = icmp ne i64 %.9, 0
  br i1 %.10, label %L3, label %L5
L3:
  %.12 = getelementptr i8, ptr @klog_serving, i64 0
  %.13 = ptrtoint ptr %.12 to i64
  %.14 = inttoptr i64 %.13 to ptr
  %.15 = load atomic i32, ptr %.14 seq_cst, align 4
  %.16 = zext i32 %.15 to i64
  %.17 = trunc i64 %.16 to i32
  store i32 %.17, ptr %.11
  %.19 = getelementptr i8, ptr @klog_next, i64 0
  %.20 = ptrtoint ptr %.19 to i64
  %.21 = inttoptr i64 %.20 to ptr
  %.22 = load i32, ptr %.11
  %.23 = zext i32 %.22 to i64
  %.24 = trunc i64 %.23 to i32
  %.25 = load i32, ptr %.11
  %.26 = zext i32 %.25 to i64
  %.27 = add i64 0, 1
  %.28 = add i64 %.26, %.27
  %.29 = trunc i64 %.28 to i32
  %.30 = zext i32 %.29 to i64
  %.31 = trunc i64 %.30 to i32
  %.32 = cmpxchg ptr %.21, i32 %.24, i32 %.31 seq_cst seq_cst
  %.33 = extractvalue { i32, i1 } %.32, 0
  %.34 = zext i32 %.33 to i64
  %.35 = load i32, ptr %.11
  %.36 = zext i32 %.35 to i64
  %.37 = icmp eq i64 %.34, %.36
  %.38 = zext i1 %.37 to i64
  store i64 %.38, ptr %.18
  %.40 = load i64, ptr %.18
  %.41 = getelementptr %LogHold, ptr %.39, i32 0, i32 0
  %.42 = trunc i64 %.40 to i1
  store i1 %.42, ptr %.41
  %.43 = load i64, ptr %.1
  %.44 = getelementptr %LogHold, ptr %.39, i32 0, i32 1
  %.45 = trunc i64 %.43 to i1
  store i1 %.45, ptr %.44
  %.46 = load %LogHold, ptr %.39
  ret %LogHold %.46
L6:
  br label %L5
L5:
  %.48 = getelementptr i8, ptr @klog_next, i64 0
  %.49 = ptrtoint ptr %.48 to i64
  %.50 = inttoptr i64 %.49 to ptr
  %.51 = add i64 0, 1
  %.52 = trunc i64 %.51 to i32
  %.53 = atomicrmw add ptr %.50, i32 %.52 seq_cst
  %.54 = zext i32 %.53 to i64
  %.55 = trunc i64 %.54 to i32
  store i32 %.55, ptr %.47
  br label %L7
L7:
  %.56 = getelementptr i8, ptr @klog_serving, i64 0
  %.57 = ptrtoint ptr %.56 to i64
  %.58 = inttoptr i64 %.57 to ptr
  %.59 = load atomic i32, ptr %.58 seq_cst, align 4
  %.60 = zext i32 %.59 to i64
  %.61 = load i32, ptr %.47
  %.62 = zext i32 %.61 to i64
  %.63 = icmp ne i64 %.60, %.62
  br i1 %.63, label %L8, label %L9
L8:
  %.64 = call i32 @cpu_pause()
  %.65 = sext i32 %.64 to i64
  br label %L7
L9:
  %.67 = add i64 0, 1
  %.68 = getelementptr %LogHold, ptr %.66, i32 0, i32 0
  %.69 = trunc i64 %.67 to i1
  store i1 %.69, ptr %.68
  %.70 = load i64, ptr %.1
  %.71 = getelementptr %LogHold, ptr %.66, i32 0, i32 1
  %.72 = trunc i64 %.70 to i1
  store i1 %.72, ptr %.71
  %.73 = load %LogHold, ptr %.66
  ret %LogHold %.73
}

define void @klog_give__f906f6a4(%LogHold %h.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %LogHold
  store %LogHold %h.arg, ptr %.1
  %.2 = getelementptr %LogHold, ptr %.1, i32 0, i32 0
  %.3 = load i1, ptr %.2
  %.4 = zext i1 %.3 to i64
  %.5 = icmp ne i64 %.4, 0
  br i1 %.5, label %L0, label %L2
L0:
  %.6 = getelementptr i8, ptr @klog_serving, i64 0
  %.7 = ptrtoint ptr %.6 to i64
  %.8 = inttoptr i64 %.7 to ptr
  %.9 = getelementptr i8, ptr @klog_serving, i64 0
  %.10 = ptrtoint ptr %.9 to i64
  %.11 = inttoptr i64 %.10 to ptr
  %.12 = load atomic i32, ptr %.11 seq_cst, align 4
  %.13 = zext i32 %.12 to i64
  %.14 = add i64 0, 1
  %.15 = add i64 %.13, %.14
  %.16 = trunc i64 %.15 to i32
  %.17 = zext i32 %.16 to i64
  %.18 = trunc i64 %.17 to i32
  store atomic i32 %.18, ptr %.8 seq_cst, align 4
  br label %L2
L2:
  %.19 = getelementptr %LogHold, ptr %.1, i32 0, i32 1
  %.20 = load i1, ptr %.19
  %.21 = zext i1 %.20 to i64
  %.22 = icmp ne i64 %.21, 0
  br i1 %.22, label %L3, label %L5
L3:
  call void @enable_interrupts()
  br label %L5
L5:
  ret void
}

define %LogHold @klog_test_hold() alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = call %LogHold @klog_take__f906f6a4()
  ret %LogHold %.1
}

define void @klog_test_release(%LogHold %h.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %LogHold
  store %LogHold %h.arg, ptr %.1
  %.2 = load %LogHold, ptr %.1
  call void @klog_give__f906f6a4(%LogHold %.2)
  ret void
}

define void @ring_write_byte__f906f6a4(i8 %c.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i8
  store i8 %c.arg, ptr %.1
  %.2 = load i64, ptr @ring_head
  %.3 = load i8, ptr %.1
  %.4 = zext i8 %.3 to i64
  %.5 = getelementptr [16384 x i8], ptr @ring_buffer, i64 0, i64 %.2
  %.6 = trunc i64 %.4 to i8
  store i8 %.6, ptr %.5
  %.7 = load i64, ptr @ring_total
  %.8 = add i64 0, 1
  %.9 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.7, i64 %.8)
  %.10 = extractvalue { i64, i1 } %.9, 0
  %.11 = extractvalue { i64, i1 } %.9, 1
  br i1 %.11, label %L0, label %L1
L0:
  call void @__ritz_overflow_trap(ptr @.str.0, i64 41)
  unreachable
L1:
  store i64 %.10, ptr @ring_total
  %.12 = load i64, ptr @ring_head
  %.13 = add i64 0, 1
  %.14 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.12, i64 %.13)
  %.15 = extractvalue { i64, i1 } %.14, 0
  %.16 = extractvalue { i64, i1 } %.14, 1
  br i1 %.16, label %L2, label %L3
L2:
  call void @__ritz_overflow_trap(ptr @.str.1, i64 41)
  unreachable
L3:
  store i64 %.15, ptr @ring_head
  %.17 = load i64, ptr @ring_head
  %.18 = add i64 0, 16384
  %.19 = icmp uge i64 %.17, %.18
  br i1 %.19, label %L4, label %L6
L4:
  %.20 = add i64 0, 0
  store i64 %.20, ptr @ring_head
  %.21 = add i64 0, 1
  %.22 = trunc i64 %.21 to i1
  store i1 %.22, ptr @ring_wrapped
  br label %L6
L6:
  ret void
}

define void @ring_clear() alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = add i64 0, 0
  store i64 %.1, ptr @ring_head
  %.2 = add i64 0, 0
  %.3 = trunc i64 %.2 to i1
  store i1 %.3, ptr @ring_wrapped
  %.4 = add i64 0, 0
  store i64 %.4, ptr @ring_total
  ret void
}

define i64 @ring_len__f906f6a4() alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = load i1, ptr @ring_wrapped
  %.2 = zext i1 %.1 to i64
  %.3 = icmp ne i64 %.2, 0
  br i1 %.3, label %L0, label %L2
L0:
  %.4 = add i64 0, 16384
  ret i64 %.4
L3:
  br label %L2
L2:
  %.5 = load i64, ptr @ring_head
  ret i64 %.5
}

define i8 @ring_at__f906f6a4(i64 %i.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  store i64 %i.arg, ptr %.1
  %.2 = load i1, ptr @ring_wrapped
  %.3 = zext i1 %.2 to i64
  %.4 = icmp ne i64 %.3, 0
  br i1 %.4, label %L0, label %L2
L0:
  %.5 = load i64, ptr @ring_head
  %.6 = load i64, ptr %.1
  %.7 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.5, i64 %.6)
  %.8 = extractvalue { i64, i1 } %.7, 0
  %.9 = extractvalue { i64, i1 } %.7, 1
  br i1 %.9, label %L3, label %L4
L3:
  call void @__ritz_overflow_trap(ptr @.str.2, i64 41)
  unreachable
L4:
  %.10 = add i64 0, 16384
  %.11 = icmp eq i64 %.10, 0
  br i1 %.11, label %L5, label %L6
L5:
  call void @__ritz_overflow_trap(ptr @.str.3, i64 41)
  unreachable
L6:
  %.12 = urem i64 %.8, %.10
  %.13 = getelementptr [16384 x i8], ptr @ring_buffer, i64 0, i64 %.12
  %.14 = load i8, ptr %.13
  %.15 = zext i8 %.14 to i64
  %.16 = trunc i64 %.15 to i8
  ret i8 %.16
L7:
  br label %L2
L2:
  %.17 = load i64, ptr %.1
  %.18 = getelementptr [16384 x i8], ptr @ring_buffer, i64 0, i64 %.17
  %.19 = load i8, ptr %.18
  %.20 = zext i8 %.19 to i64
  %.21 = trunc i64 %.20 to i8
  ret i8 %.21
}

define i64 @ring_copy(i64 %dst.arg, i64 %max.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  %.2 = alloca i64
  %.3 = alloca i64
  %.5 = alloca i64
  %.20 = alloca i64
  store i64 %dst.arg, ptr %.1
  store i64 %max.arg, ptr %.2
  %.4 = call i64 @ring_len__f906f6a4()
  store i64 %.4, ptr %.3
  %.6 = add i64 0, 0
  store i64 %.6, ptr %.5
  br label %L0
L0:
  %.7 = load i64, ptr %.2
  %.8 = add i64 0, 0
  %.9 = icmp sge i64 %.7, %.8
  br i1 %.9, label %L1, label %L2
L1:
  %.10 = load i64, ptr %.3
  %.11 = load i64, ptr %.2
  %.12 = icmp ugt i64 %.10, %.11
  br label %L2
L2:
  %.13 = phi i1 [ false, %L0 ], [ %.12, %L1 ]
  br i1 %.13, label %L3, label %L5
L3:
  %.14 = load i64, ptr %.3
  %.15 = load i64, ptr %.2
  %.16 = call { i64, i1 } @llvm.usub.with.overflow.i64(i64 %.14, i64 %.15)
  %.17 = extractvalue { i64, i1 } %.16, 0
  %.18 = extractvalue { i64, i1 } %.16, 1
  br i1 %.18, label %L6, label %L7
L6:
  call void @__ritz_overflow_trap(ptr @.str.4, i64 41)
  unreachable
L7:
  store i64 %.17, ptr %.5
  %.19 = load i64, ptr %.2
  store i64 %.19, ptr %.3
  br label %L5
L5:
  %.21 = add i64 0, 0
  store i64 %.21, ptr %.20
  br label %L8
L8:
  %.22 = load i64, ptr %.20
  %.23 = load i64, ptr %.3
  %.24 = icmp ult i64 %.22, %.23
  br i1 %.24, label %L9, label %L10
L9:
  %.25 = load i64, ptr %.1
  %.26 = load i64, ptr %.20
  %.27 = inttoptr i64 %.25 to ptr
  %.28 = getelementptr i8, ptr %.27, i64 %.26
  %.29 = ptrtoint ptr %.28 to i64
  %.30 = inttoptr i64 %.29 to ptr
  %.31 = load i64, ptr %.5
  %.32 = load i64, ptr %.20
  %.33 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.31, i64 %.32)
  %.34 = extractvalue { i64, i1 } %.33, 0
  %.35 = extractvalue { i64, i1 } %.33, 1
  br i1 %.35, label %L11, label %L12
L11:
  call void @__ritz_overflow_trap(ptr @.str.5, i64 41)
  unreachable
L12:
  %.36 = call i8 @ring_at__f906f6a4(i64 %.34)
  %.37 = zext i8 %.36 to i64
  %.38 = trunc i64 %.37 to i8
  store i8 %.38, ptr %.30
  %.39 = load i64, ptr %.20
  %.40 = add i64 0, 1
  %.41 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.39, i64 %.40)
  %.42 = extractvalue { i64, i1 } %.41, 0
  %.43 = extractvalue { i64, i1 } %.41, 1
  br i1 %.43, label %L13, label %L14
L13:
  call void @__ritz_overflow_trap(ptr @.str.6, i64 41)
  unreachable
L14:
  store i64 %.42, ptr %.20
  br label %L8
L10:
  %.44 = load i64, ptr %.3
  ret i64 %.44
}

define void @ring_dump() alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.8 = alloca i64
  %.10 = alloca i64
  %.1 = getelementptr [40 x i8], ptr @.str.7, i64 0, i64 0
  %.2 = insertvalue %Span$u8 undef, ptr %.1, 0
  %.3 = insertvalue %Span$u8 %.2, i64 39, 1
  %.4 = extractvalue %Span$u8 %.3, 0
  %.5 = extractvalue %Span$u8 %.3, 1
  %.6 = insertvalue %StrView undef, ptr %.4, 0
  %.7 = insertvalue %StrView %.6, i64 %.5, 1
  call void @serial_out(%StrView %.7)
  %.9 = call i64 @ring_len__f906f6a4()
  store i64 %.9, ptr %.8
  %.11 = add i64 0, 0
  store i64 %.11, ptr %.10
  br label %L0
L0:
  %.12 = load i64, ptr %.10
  %.13 = load i64, ptr %.8
  %.14 = icmp ult i64 %.12, %.13
  br i1 %.14, label %L1, label %L2
L1:
  %.15 = load i64, ptr %.10
  %.16 = call i8 @ring_at__f906f6a4(i64 %.15)
  %.17 = zext i8 %.16 to i64
  %.18 = trunc i64 %.17 to i8
  call void @serial_out_byte(i8 %.18)
  %.19 = load i64, ptr %.10
  %.20 = add i64 0, 1
  %.21 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.19, i64 %.20)
  %.22 = extractvalue { i64, i1 } %.21, 0
  %.23 = extractvalue { i64, i1 } %.21, 1
  br i1 %.23, label %L3, label %L4
L3:
  call void @__ritz_overflow_trap(ptr @.str.8, i64 41)
  unreachable
L4:
  store i64 %.22, ptr %.10
  br label %L0
L2:
  %.24 = getelementptr [26 x i8], ptr @.str.9, i64 0, i64 0
  %.25 = insertvalue %Span$u8 undef, ptr %.24, 0
  %.26 = insertvalue %Span$u8 %.25, i64 25, 1
  %.27 = extractvalue %Span$u8 %.26, 0
  %.28 = extractvalue %Span$u8 %.26, 1
  %.29 = insertvalue %StrView undef, ptr %.27, 0
  %.30 = insertvalue %StrView %.29, i64 %.28, 1
  call void @serial_out(%StrView %.30)
  ret void
}

define void @klog_console(i64 %sink.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  store i64 %sink.arg, ptr %.1
  %.2 = load i64, ptr %.1
  store i64 %.2, ptr @klog_console_sink
  %.3 = add i64 0, 1
  %.4 = trunc i64 %.3 to i1
  store i1 %.4, ptr @klog_console_on
  ret void
}

define void @ring_to_console__f906f6a4(i64 %from.arg, i64 %to.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  %.2 = alloca i64
  %.6 = alloca i64
  %.8 = alloca [256 x i8]
  %.9 = alloca i64
  %.11 = alloca i64
  %.16 = alloca i64
  %.41 = alloca %StrView  ; rvalue struct literal
  store i64 %from.arg, ptr %.1
  store i64 %to.arg, ptr %.2
  %.3 = load i1, ptr @klog_console_on
  %.4 = zext i1 %.3 to i64
  %.5 = icmp eq i64 %.4, 0
  br i1 %.5, label %L0, label %L2
L0:
  ret void
L3:
  br label %L2
L2:
  %.7 = load i64, ptr @klog_console_sink
  store i64 %.7, ptr %.6
  %.10 = load i64, ptr %.2
  store i64 %.10, ptr %.9
  %.12 = load i64, ptr %.1
  store i64 %.12, ptr %.11
  br label %L4
L4:
  %.13 = load i64, ptr %.11
  %.14 = load i64, ptr %.9
  %.15 = icmp ult i64 %.13, %.14
  br i1 %.15, label %L5, label %L6
L5:
  %.17 = add i64 0, 0
  store i64 %.17, ptr %.16
  br label %L7
L7:
  br label %L10
L10:
  %.18 = load i64, ptr %.16
  %.19 = add i64 0, 256
  %.20 = icmp slt i64 %.18, %.19
  br i1 %.20, label %L11, label %L12
L11:
  %.21 = load i64, ptr %.11
  %.22 = load i64, ptr %.9
  %.23 = icmp ult i64 %.21, %.22
  br label %L12
L12:
  %.24 = phi i1 [ false, %L10 ], [ %.23, %L11 ]
  br i1 %.24, label %L8, label %L9
L8:
  %.25 = load i64, ptr %.16
  %.26 = load i64, ptr %.11
  %.27 = call i8 @ring_at__f906f6a4(i64 %.26)
  %.28 = zext i8 %.27 to i64
  %.29 = getelementptr [256 x i8], ptr %.8, i64 0, i64 %.25
  %.30 = trunc i64 %.28 to i8
  store i8 %.30, ptr %.29
  %.31 = load i64, ptr %.16
  %.32 = add i64 0, 1
  %.33 = call { i64, i1 } @llvm.sadd.with.overflow.i64(i64 %.31, i64 %.32)
  %.34 = extractvalue { i64, i1 } %.33, 0
  %.35 = extractvalue { i64, i1 } %.33, 1
  br i1 %.35, label %L13, label %L14
L13:
  call void @__ritz_overflow_trap(ptr @.str.10, i64 41)
  unreachable
L14:
  store i64 %.34, ptr %.16
  %.36 = load i64, ptr %.11
  %.37 = add i64 0, 1
  %.38 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %.36, i64 %.37)
  %.39 = extractvalue { i64, i1 } %.38, 0
  %.40 = extractvalue { i64, i1 } %.38, 1
  br i1 %.40, label %L15, label %L16
L15:
  call void @__ritz_overflow_trap(ptr @.str.11, i64 41)
  unreachable
L16:
  store i64 %.39, ptr %.11
  br label %L7
L9:
  %.42 = add i64 0, 0
  %.43 = getelementptr [256 x i8], ptr %.8, i64 0, i64 %.42
  %.44 = ptrtoint ptr %.43 to i64
  %.45 = getelementptr %StrView, ptr %.41, i32 0, i32 0
  %.46 = inttoptr i64 %.44 to ptr  ; #1754 *T->@&T
  store ptr %.46, ptr %.45
  %.47 = load i64, ptr %.16
  %.48 = getelementptr %StrView, ptr %.41, i32 0, i32 1
  store i64 %.47, ptr %.48
  %.49 = load %StrView, ptr %.41
  %.50 = load ptr, ptr %.6
  call void %.50(%StrView %.49)
  br label %L4
L6:
  ret void
}

define void @klog_console_start(i64 %sink.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  store i64 %sink.arg, ptr %.1
  %.2 = load i64, ptr %.1
  call void @klog_console(i64 %.2)
  %.3 = add i64 0, 0
  %.4 = call i64 @ring_len__f906f6a4()
  call void @ring_to_console__f906f6a4(i64 %.3, i64 %.4)
  ret void
}

define i64 @klog_mark() alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = load i64, ptr @ring_total
  ret i64 %.1
}

define void @klog_console_tail(i32 %lines.arg, i64 %mark.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i32
  %.2 = alloca i64
  %.11 = alloca i64
  %.17 = alloca i64
  %.22 = alloca i64
  %.28 = alloca i64
  %.30 = alloca i32
  store i32 %lines.arg, ptr %.1
  store i64 %mark.arg, ptr %.2
  br label %L0
L0:
  %.3 = load i32, ptr %.1
  %.4 = zext i32 %.3 to i64
  %.5 = add i64 0, 0
  %.6 = icmp eq i64 %.4, %.5
  br i1 %.6, label %L2, label %L1
L1:
  %.7 = load i64, ptr %.2
  %.8 = load i64, ptr @ring_total
  %.9 = icmp ugt i64 %.7, %.8
  br label %L2
L2:
  %.10 = phi i1 [ true, %L0 ], [ %.9, %L1 ]
  br i1 %.10, label %L3, label %L5
L3:
  ret void
L6:
  br label %L5
L5:
  %.12 = load i64, ptr @ring_total
  %.13 = load i64, ptr %.2
  %.14 = call { i64, i1 } @llvm.usub.with.overflow.i64(i64 %.12, i64 %.13)
  %.15 = extractvalue { i64, i1 } %.14, 0
  %.16 = extractvalue { i64, i1 } %.14, 1
  br i1 %.16, label %L7, label %L8
L7:
  call void @__ritz_overflow_trap(ptr @.str.12, i64 41)
  unreachable
L8:
  store i64 %.15, ptr %.11
  %.18 = call i64 @ring_len__f906f6a4()
  store i64 %.18, ptr %.17
  %.19 = load i64, ptr %.11
  %.20 = load i64, ptr %.17
  %.21 = icmp uge i64 %.19, %.20
  br i1 %.21, label %L9, label %L11
L9:
  ret void
L12:
  br label %L11
L11:
  %.23 = load i64, ptr %.17
  %.24 = load i64, ptr %.11
  %.25 = call { i64, i1 } @llvm.usub.with.overflow.i64(i64 %.23, i64 %.24)
  %.26 = extractvalue { i64, i1 } %.25, 0
  %.27 = extractvalue { i64, i1 } %.25, 1
  br i1 %.27, label %L13, label %L14
L13:
  call void @__ritz_overflow_trap(ptr @.str.13, i64 41)
  unreachable
L14:
  store i64 %.26, ptr %.22
  %.29 = load i64, ptr %.22
  store i64 %.29, ptr %.28
  %.31 = add i64 0, 0
  %.32 = trunc i64 %.31 to i32
  store i32 %.32, ptr %.30
  br label %L15
L15:
  %.33 = load i64, ptr %.28
  %.34 = add i64 0, 0
  %.35 = icmp ugt i64 %.33, %.34
  br i1 %.35, label %L16, label %L17
L16:
  br label %L18
L18:
  %.36 = load i64, ptr %.28
  %.37 = add i64 0, 1
  %.38 = call { i64, i1 } @llvm.usub.with.overflow.i64(i64 %.36, i64 %.37)
  %.39 = extractvalue { i64, i1 } %.38, 0
  %.40 = extractvalue { i64, i1 } %.38, 1
  br i1 %.40, label %L19, label %L20
L19:
  call void @__ritz_overflow_trap(ptr @.str.14, i64 41)
  unreachable
L20:
  %.41 = call i8 @ring_at__f906f6a4(i64 %.39)
  %.42 = zext i8 %.41 to i64
  %.43 = add i64 0, 10
  %.44 = icmp eq i64 %.42, %.43
  br i1 %.44, label %L21, label %L22
L21:
  %.45 = load i64, ptr %.28
  %.46 = load i64, ptr %.22
  %.47 = icmp ult i64 %.45, %.46
  br label %L22
L22:
  %.48 = phi i1 [ false, %L20 ], [ %.47, %L21 ]
  br i1 %.48, label %L23, label %L25
L23:
  %.49 = load i32, ptr %.30
  %.50 = zext i32 %.49 to i64
  %.51 = add i64 0, 1
  %.52 = trunc i64 %.50 to i32
  %.53 = trunc i64 %.51 to i32
  %.54 = call { i32, i1 } @llvm.uadd.with.overflow.i32(i32 %.52, i32 %.53)
  %.55 = extractvalue { i32, i1 } %.54, 0
  %.56 = extractvalue { i32, i1 } %.54, 1
  br i1 %.56, label %L26, label %L27
L26:
  call void @__ritz_overflow_trap(ptr @.str.15, i64 41)
  unreachable
L27:
  %.57 = zext i32 %.55 to i64
  %.58 = trunc i64 %.57 to i32
  store i32 %.58, ptr %.30
  %.59 = load i32, ptr %.30
  %.60 = zext i32 %.59 to i64
  %.61 = load i32, ptr %.1
  %.62 = zext i32 %.61 to i64
  %.63 = icmp eq i64 %.60, %.62
  br i1 %.63, label %L28, label %L30
L28:
  br label %L17
L31:
  br label %L30
L30:
  br label %L25
L25:
  %.64 = load i64, ptr %.28
  %.65 = add i64 0, 1
  %.66 = call { i64, i1 } @llvm.usub.with.overflow.i64(i64 %.64, i64 %.65)
  %.67 = extractvalue { i64, i1 } %.66, 0
  %.68 = extractvalue { i64, i1 } %.66, 1
  br i1 %.68, label %L32, label %L33
L32:
  call void @__ritz_overflow_trap(ptr @.str.16, i64 41)
  unreachable
L33:
  store i64 %.67, ptr %.28
  br label %L15
L17:
  %.69 = load i64, ptr %.28
  %.70 = load i64, ptr %.22
  call void @ring_to_console__f906f6a4(i64 %.69, i64 %.70)
  ret void
}

define void @klog_serial(i1 %on.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  %.2 = zext i1 %on.arg to i64
  store i64 %.2, ptr %.1
  %.3 = load i64, ptr %.1
  %.4 = trunc i64 %.3 to i1
  store i1 %.4, ptr @klog_to_serial
  ret void
}

define void @klog_bytes__f906f6a4(i64 %ptr.arg, i64 %len.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  %.2 = alloca i64
  %.3 = alloca %LogHold
  %.5 = alloca %StrView  ; rvalue struct literal
  store i64 %ptr.arg, ptr %.1
  store i64 %len.arg, ptr %.2
  %.4 = call %LogHold @klog_take__f906f6a4()
  store %LogHold %.4, ptr %.3
  %.6 = load i64, ptr %.1
  %.7 = getelementptr %StrView, ptr %.5, i32 0, i32 0
  %.8 = inttoptr i64 %.6 to ptr  ; #1754 *T->@&T
  store ptr %.8, ptr %.7
  %.9 = load i64, ptr %.2
  %.10 = getelementptr %StrView, ptr %.5, i32 0, i32 1
  store i64 %.9, ptr %.10
  %.11 = load %StrView, ptr %.5
  call void @klog_bytes_locked__f906f6a4(%StrView %.11)
  %.12 = load %LogHold, ptr %.3
  call void @klog_give__f906f6a4(%LogHold %.12)
  ret void
}

define void @klog_bytes_locked__f906f6a4(%StrView %text.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %StrView
  %.2 = alloca i64
  %.6 = alloca i64
  %.12 = alloca %StrView  ; rvalue struct literal
  %.22 = alloca i64
  %.24 = alloca %StrView  ; rvalue struct literal
  %.32 = alloca i64
  store %StrView %text.arg, ptr %.1
  %.3 = getelementptr %StrView, ptr %.1, i32 0, i32 0
  %.4 = load ptr, ptr %.3
  %.5 = ptrtoint ptr %.4 to i64
  store i64 %.5, ptr %.2
  %.7 = getelementptr %StrView, ptr %.1, i32 0, i32 1
  %.8 = load i64, ptr %.7
  store i64 %.8, ptr %.6
  %.9 = load i1, ptr @klog_to_serial
  %.10 = zext i1 %.9 to i64
  %.11 = icmp ne i64 %.10, 0
  br i1 %.11, label %L0, label %L2
L0:
  %.13 = load i64, ptr %.2
  %.14 = getelementptr %StrView, ptr %.12, i32 0, i32 0
  %.15 = inttoptr i64 %.13 to ptr  ; #1754 *T->@&T
  store ptr %.15, ptr %.14
  %.16 = load i64, ptr %.6
  %.17 = getelementptr %StrView, ptr %.12, i32 0, i32 1
  store i64 %.16, ptr %.17
  %.18 = load %StrView, ptr %.12
  call void @serial_out(%StrView %.18)
  br label %L2
L2:
  %.19 = load i1, ptr @klog_console_on
  %.20 = zext i1 %.19 to i64
  %.21 = icmp ne i64 %.20, 0
  br i1 %.21, label %L3, label %L5
L3:
  %.23 = load i64, ptr @klog_console_sink
  store i64 %.23, ptr %.22
  %.25 = load i64, ptr %.2
  %.26 = getelementptr %StrView, ptr %.24, i32 0, i32 0
  %.27 = inttoptr i64 %.25 to ptr  ; #1754 *T->@&T
  store ptr %.27, ptr %.26
  %.28 = load i64, ptr %.6
  %.29 = getelementptr %StrView, ptr %.24, i32 0, i32 1
  store i64 %.28, ptr %.29
  %.30 = load %StrView, ptr %.24
  %.31 = load ptr, ptr %.22
  call void %.31(%StrView %.30)
  br label %L5
L5:
  %.33 = add i64 0, 0
  store i64 %.33, ptr %.32
  br label %L6
L6:
  %.34 = load i64, ptr %.32
  %.35 = load i64, ptr %.6
  %.36 = icmp slt i64 %.34, %.35
  br i1 %.36, label %L7, label %L8
L7:
  %.37 = load i64, ptr %.2
  %.38 = load i64, ptr %.32
  %.39 = inttoptr i64 %.37 to ptr
  %.40 = getelementptr i8, ptr %.39, i64 %.38
  %.41 = ptrtoint ptr %.40 to i64
  %.42 = inttoptr i64 %.41 to ptr
  %.43 = load i8, ptr %.42
  %.44 = zext i8 %.43 to i64
  %.45 = trunc i64 %.44 to i8
  call void @ring_write_byte__f906f6a4(i8 %.45)
  %.46 = load i64, ptr %.32
  %.47 = add i64 0, 1
  %.48 = call { i64, i1 } @llvm.sadd.with.overflow.i64(i64 %.46, i64 %.47)
  %.49 = extractvalue { i64, i1 } %.48, 0
  %.50 = extractvalue { i64, i1 } %.48, 1
  br i1 %.50, label %L9, label %L10
L9:
  call void @__ritz_overflow_trap(ptr @.str.17, i64 41)
  unreachable
L10:
  store i64 %.49, ptr %.32
  br label %L6
L8:
  ret void
}

define i64 @klog_serial_write(%StrView %bytes.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %StrView
  %.2 = alloca %LogHold
  %.4 = alloca i64
  store %StrView %bytes.arg, ptr %.1
  %.3 = call %LogHold @klog_take__f906f6a4()
  store %LogHold %.3, ptr %.2
  %.5 = getelementptr %StrView, ptr %.1, i32 0, i32 0
  %.6 = load ptr, ptr %.5
  %.7 = ptrtoint ptr %.6 to i64
  %.8 = getelementptr %StrView, ptr %.1, i32 0, i32 1
  %.9 = load i64, ptr %.8
  %.10 = inttoptr i64 %.7 to ptr
  %.11 = call i64 @serial_buffer_write(ptr %.10, i64 %.9)
  store i64 %.11, ptr %.4
  %.12 = load %LogHold, ptr %.2
  call void @klog_give__f906f6a4(%LogHold %.12)
  %.13 = load i64, ptr %.4
  ret i64 %.13
}

define void @klog_serial_drain() alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %LogHold
  %.2 = call %LogHold @klog_take__f906f6a4()
  store %LogHold %.2, ptr %.1
  %.3 = call i32 @serial_drain_output()
  %.4 = sext i32 %.3 to i64
  %.5 = load %LogHold, ptr %.1
  call void @klog_give__f906f6a4(%LogHold %.5)
  ret void
}

define void @klog(%StrView %s.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca %StrView
  store %StrView %s.arg, ptr %.1
  %.2 = getelementptr %StrView, ptr %.1, i32 0, i32 0
  %.3 = load ptr, ptr %.2
  %.4 = ptrtoint ptr %.3 to i64
  %.5 = getelementptr %StrView, ptr %.1, i32 0, i32 1
  %.6 = load i64, ptr %.5
  call void @klog_bytes__f906f6a4(i64 %.4, i64 %.6)
  ret void
}

define void @klog_banner() alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = getelementptr [2 x i8], ptr @.str.18, i64 0, i64 0
  %.2 = insertvalue %Span$u8 undef, ptr %.1, 0
  %.3 = insertvalue %Span$u8 %.2, i64 1, 1
  %.4 = extractvalue %Span$u8 %.3, 0
  %.5 = extractvalue %Span$u8 %.3, 1
  %.6 = insertvalue %StrView undef, ptr %.4, 0
  %.7 = insertvalue %StrView %.6, i64 %.5, 1
  call void @klog(%StrView %.7)
  %.8 = getelementptr [42 x i8], ptr @.str.19, i64 0, i64 0
  %.9 = insertvalue %Span$u8 undef, ptr %.8, 0
  %.10 = insertvalue %Span$u8 %.9, i64 41, 1
  %.11 = extractvalue %Span$u8 %.10, 0
  %.12 = extractvalue %Span$u8 %.10, 1
  %.13 = insertvalue %StrView undef, ptr %.11, 0
  %.14 = insertvalue %StrView %.13, i64 %.12, 1
  call void @klog(%StrView %.14)
  %.15 = getelementptr [25 x i8], ptr @.str.20, i64 0, i64 0
  %.16 = insertvalue %Span$u8 undef, ptr %.15, 0
  %.17 = insertvalue %Span$u8 %.16, i64 24, 1
  %.18 = extractvalue %Span$u8 %.17, 0
  %.19 = extractvalue %Span$u8 %.17, 1
  %.20 = insertvalue %StrView undef, ptr %.18, 0
  %.21 = insertvalue %StrView %.20, i64 %.19, 1
  call void @klog(%StrView %.21)
  %.22 = getelementptr [42 x i8], ptr @.str.21, i64 0, i64 0
  %.23 = insertvalue %Span$u8 undef, ptr %.22, 0
  %.24 = insertvalue %Span$u8 %.23, i64 41, 1
  %.25 = extractvalue %Span$u8 %.24, 0
  %.26 = extractvalue %Span$u8 %.24, 1
  %.27 = insertvalue %StrView undef, ptr %.25, 0
  %.28 = insertvalue %StrView %.27, i64 %.26, 1
  call void @klog(%StrView %.28)
  %.29 = getelementptr [2 x i8], ptr @.str.22, i64 0, i64 0
  %.30 = insertvalue %Span$u8 undef, ptr %.29, 0
  %.31 = insertvalue %Span$u8 %.30, i64 1, 1
  %.32 = extractvalue %Span$u8 %.31, 0
  %.33 = extractvalue %Span$u8 %.31, 1
  %.34 = insertvalue %StrView undef, ptr %.32, 0
  %.35 = insertvalue %StrView %.34, i64 %.33, 1
  call void @klog(%StrView %.35)
  %.36 = getelementptr [28 x i8], ptr @.str.23, i64 0, i64 0
  %.37 = insertvalue %Span$u8 undef, ptr %.36, 0
  %.38 = insertvalue %Span$u8 %.37, i64 27, 1
  %.39 = extractvalue %Span$u8 %.38, 0
  %.40 = extractvalue %Span$u8 %.38, 1
  %.41 = insertvalue %StrView undef, ptr %.39, 0
  %.42 = insertvalue %StrView %.41, i64 %.40, 1
  call void @klog(%StrView %.42)
  %.43 = call i1 @serial_present()
  %.44 = zext i1 %.43 to i64
  %.45 = icmp eq i64 %.44, 0
  br i1 %.45, label %L0, label %L2
L0:
  %.46 = getelementptr [62 x i8], ptr @.str.24, i64 0, i64 0
  %.47 = insertvalue %Span$u8 undef, ptr %.46, 0
  %.48 = insertvalue %Span$u8 %.47, i64 61, 1
  %.49 = extractvalue %Span$u8 %.48, 0
  %.50 = extractvalue %Span$u8 %.48, 1
  %.51 = insertvalue %StrView undef, ptr %.49, 0
  %.52 = insertvalue %StrView %.51, i64 %.50, 1
  call void @klog(%StrView %.52)
  br label %L2
L2:
  ret void
}

define void @klog_dec(i64 %n.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  %.2 = alloca [20 x i8]
  store i64 %n.arg, ptr %.1
  %.3 = ptrtoint ptr %.2 to i64
  %.4 = load i64, ptr %.1
  %.5 = getelementptr [20 x i8], ptr %.2, i64 0, i64 0
  %.6 = insertvalue %Span$u8 undef, ptr %.5, 0
  %.7 = insertvalue %Span$u8 %.6, i64 20, 1
  %.8 = call %StrView @fmt_i64_into(%Span$u8 %.7, i64 %.4)
  call void @klog(%StrView %.8)
  ret void
}

define void @klog_udec(i64 %n.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  %.2 = alloca [20 x i8]
  store i64 %n.arg, ptr %.1
  %.3 = ptrtoint ptr %.2 to i64
  %.4 = load i64, ptr %.1
  %.5 = getelementptr [20 x i8], ptr %.2, i64 0, i64 0
  %.6 = insertvalue %Span$u8 undef, ptr %.5, 0
  %.7 = insertvalue %Span$u8 %.6, i64 20, 1
  %.8 = call %StrView @fmt_u64_into(%Span$u8 %.7, i64 %.4)
  call void @klog(%StrView %.8)
  ret void
}

define void @klog_hex(i64 %n.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  %.2 = alloca [64 x i8]
  store i64 %n.arg, ptr %.1
  %.3 = ptrtoint ptr %.2 to i64
  %.4 = load i64, ptr %.1
  %.5 = add i64 0, 16
  %.6 = add i64 0, 1
  %.7 = getelementptr [64 x i8], ptr %.2, i64 0, i64 0
  %.8 = insertvalue %Span$u8 undef, ptr %.7, 0
  %.9 = insertvalue %Span$u8 %.8, i64 64, 1
  %.10 = trunc i64 %.6 to i1
  %.11 = call %StrView @fmt_u64_radix_into(%Span$u8 %.9, i64 %.4, i64 %.5, i1 %.10)
  call void @klog(%StrView %.11)
  ret void
}

define void @klog_hex_width(i64 %n.arg, i32 %width.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  %.2 = alloca i32
  %.3 = alloca i64
  %.29 = alloca [64 x i8]
  %.30 = alloca %StrView
  %.40 = alloca i64
  store i64 %n.arg, ptr %.1
  store i32 %width.arg, ptr %.2
  %.4 = load i64, ptr %.1
  store i64 %.4, ptr %.3
  %.5 = load i32, ptr %.2
  %.6 = sext i32 %.5 to i64
  %.7 = add i64 0, 16
  %.8 = icmp slt i64 %.6, %.7
  br i1 %.8, label %L0, label %L2
L0:
  %.9 = load i64, ptr %.1
  %.10 = add i64 0, 1
  %.11 = load i32, ptr %.2
  %.12 = sext i32 %.11 to i64
  %.13 = add i64 0, 4
  %.14 = trunc i64 %.12 to i32
  %.15 = trunc i64 %.13 to i32
  %.16 = call { i32, i1 } @llvm.smul.with.overflow.i32(i32 %.14, i32 %.15)
  %.17 = extractvalue { i32, i1 } %.16, 0
  %.18 = extractvalue { i32, i1 } %.16, 1
  br i1 %.18, label %L3, label %L4
L3:
  call void @__ritz_overflow_trap(ptr @.str.25, i64 41)
  unreachable
L4:
  %.19 = sext i32 %.17 to i64
  %.20 = trunc i64 %.19 to i32
  %.21 = zext i32 %.20 to i64
  %.22 = icmp uge i64 %.21, 64
  br i1 %.22, label %L5, label %L6
L5:
  call void @__ritz_overflow_trap(ptr @.str.26, i64 50)
  unreachable
L6:
  %.23 = shl i64 %.10, %.21
  %.24 = add i64 0, 1
  %.25 = call { i64, i1 } @llvm.ssub.with.overflow.i64(i64 %.23, i64 %.24)
  %.26 = extractvalue { i64, i1 } %.25, 0
  %.27 = extractvalue { i64, i1 } %.25, 1
  br i1 %.27, label %L7, label %L8
L7:
  call void @__ritz_overflow_trap(ptr @.str.27, i64 41)
  unreachable
L8:
  %.28 = and i64 %.9, %.26
  store i64 %.28, ptr %.3
  br label %L2
L2:
  %.31 = ptrtoint ptr %.29 to i64
  %.32 = load i64, ptr %.3
  %.33 = add i64 0, 16
  %.34 = add i64 0, 1
  %.35 = getelementptr [64 x i8], ptr %.29, i64 0, i64 0
  %.36 = insertvalue %Span$u8 undef, ptr %.35, 0
  %.37 = insertvalue %Span$u8 %.36, i64 64, 1
  %.38 = trunc i64 %.34 to i1
  %.39 = call %StrView @fmt_u64_radix_into(%Span$u8 %.37, i64 %.32, i64 %.33, i1 %.38)
  store %StrView %.39, ptr %.30
  %.41 = load i32, ptr %.2
  %.42 = sext i32 %.41 to i64
  %.43 = trunc i64 %.42 to i32
  %.44 = sext i32 %.43 to i64
  %.45 = getelementptr %StrView, ptr %.30, i32 0, i32 1
  %.46 = load i64, ptr %.45
  %.47 = call { i64, i1 } @llvm.ssub.with.overflow.i64(i64 %.44, i64 %.46)
  %.48 = extractvalue { i64, i1 } %.47, 0
  %.49 = extractvalue { i64, i1 } %.47, 1
  br i1 %.49, label %L9, label %L10
L9:
  call void @__ritz_overflow_trap(ptr @.str.28, i64 41)
  unreachable
L10:
  store i64 %.48, ptr %.40
  br label %L11
L11:
  %.50 = load i64, ptr %.40
  %.51 = add i64 0, 0
  %.52 = icmp sgt i64 %.50, %.51
  br i1 %.52, label %L12, label %L13
L12:
  %.53 = getelementptr [2 x i8], ptr @.str.29, i64 0, i64 0
  %.54 = insertvalue %Span$u8 undef, ptr %.53, 0
  %.55 = insertvalue %Span$u8 %.54, i64 1, 1
  %.56 = extractvalue %Span$u8 %.55, 0
  %.57 = extractvalue %Span$u8 %.55, 1
  %.58 = insertvalue %StrView undef, ptr %.56, 0
  %.59 = insertvalue %StrView %.58, i64 %.57, 1
  call void @klog(%StrView %.59)
  %.60 = load i64, ptr %.40
  %.61 = add i64 0, 1
  %.62 = call { i64, i1 } @llvm.ssub.with.overflow.i64(i64 %.60, i64 %.61)
  %.63 = extractvalue { i64, i1 } %.62, 0
  %.64 = extractvalue { i64, i1 } %.62, 1
  br i1 %.64, label %L14, label %L15
L14:
  call void @__ritz_overflow_trap(ptr @.str.30, i64 41)
  unreachable
L15:
  store i64 %.63, ptr %.40
  br label %L11
L13:
  %.65 = load %StrView, ptr %.30
  call void @klog(%StrView %.65)
  ret void
}

define void @klog_hex_prefix(i64 %n.arg) alignstack(16) "no-builtins" sspstrong noredzone {
entry:
  %.1 = alloca i64
  store i64 %n.arg, ptr %.1
  %.2 = getelementptr [3 x i8], ptr @.str.31, i64 0, i64 0
  %.3 = insertvalue %Span$u8 undef, ptr %.2, 0
  %.4 = insertvalue %Span$u8 %.3, i64 2, 1
  %.5 = extractvalue %Span$u8 %.4, 0
  %.6 = extractvalue %Span$u8 %.4, 1
  %.7 = insertvalue %StrView undef, ptr %.5, 0
  %.8 = insertvalue %StrView %.7, i64 %.6, 1
  call void @klog(%StrView %.8)
  %.9 = load i64, ptr %.1
  call void @klog_hex(i64 %.9)
  ret void
}


@.str.0 = private constant [42 x i8] c"klog.ritz:116:18: integer overflow in `+`\00"
@.str.1 = private constant [42 x i8] c"klog.ritz:117:17: integer overflow in `+`\00"
@.str.2 = private constant [42 x i8] c"klog.ritz:137:30: integer overflow in `+`\00"
@.str.3 = private constant [42 x i8] c"klog.ritz:137:30: division by zero in `%`\00"
@.str.4 = private constant [42 x i8] c"klog.ritz:146:16: integer overflow in `-`\00"
@.str.5 = private constant [42 x i8] c"klog.ritz:150:37: integer overflow in `+`\00"
@.str.6 = private constant [42 x i8] c"klog.ritz:151:13: integer overflow in `+`\00"
@.str.7 = private constant [40 x i8] c"\0A=== RING BUFFER DUMP (kernel log) ===\0A\00"
@.str.8 = private constant [42 x i8] c"klog.ritz:162:13: integer overflow in `+`\00"
@.str.9 = private constant [26 x i8] c"\0A=== END RING BUFFER ===\0A\00"
@.str.10 = private constant [42 x i8] c"klog.ritz:189:17: integer overflow in `+`\00"
@.str.11 = private constant [42 x i8] c"klog.ritz:190:17: integer overflow in `+`\00"
@.str.12 = private constant [42 x i8] c"klog.ritz:210:22: integer overflow in `-`\00"
@.str.13 = private constant [42 x i8] c"klog.ritz:214:18: integer overflow in `-`\00"
@.str.14 = private constant [42 x i8] c"klog.ritz:218:20: integer overflow in `-`\00"
@.str.15 = private constant [42 x i8] c"klog.ritz:219:20: integer overflow in `+`\00"
@.str.16 = private constant [42 x i8] c"klog.ritz:222:17: integer overflow in `-`\00"
@.str.17 = private constant [42 x i8] c"klog.ritz:254:13: integer overflow in `+`\00"
@.str.18 = private constant [2 x i8] c"\0A\00"
@.str.19 = private constant [42 x i8] c"========================================\0A\00"
@.str.20 = private constant [25 x i8] c"    Hello from Harland!\0A\00"
@.str.21 = private constant [42 x i8] c"========================================\0A\00"
@.str.22 = private constant [2 x i8] c"\0A\00"
@.str.23 = private constant [28 x i8] c"Harland kernel starting...\0A\00"
@.str.24 = private constant [62 x i8] c"No COM1 (serial probe): the console is the framebuffer alone\0A\00"
@.str.25 = private constant [42 x i8] c"klog.ritz:312:25: integer overflow in `*`\00"
@.str.26 = private constant [51 x i8] c"klog.ritz:312:19: shift count out of range in `<<`\00"
@.str.27 = private constant [42 x i8] c"klog.ritz:312:19: integer overflow in `-`\00"
@.str.28 = private constant [42 x i8] c"klog.ritz:315:20: integer overflow in `-`\00"
@.str.29 = private constant [2 x i8] c"0\00"
@.str.30 = private constant [42 x i8] c"klog.ritz:318:15: integer overflow in `-`\00"
@.str.31 = private constant [3 x i8] c"0x\00"
declare i64 @interrupts_enabled(...) "no-builtins"
declare void @disable_interrupts() "no-builtins"
declare i32 @cpu_pause() "no-builtins"
declare void @enable_interrupts() "no-builtins"
declare void @serial_out(...) "no-builtins"
declare void @serial_out_byte(i8) "no-builtins"
declare i64 @serial_buffer_write(ptr, i64) "no-builtins"
declare i32 @serial_drain_output() "no-builtins"
declare i64 @serial_present(...) "no-builtins"
declare %StrView @fmt_i64_into(...) "no-builtins"
declare %StrView @fmt_u64_into(...) "no-builtins"
declare %StrView @fmt_u64_radix_into(...) "no-builtins"

declare { i64, i1 } @llvm.sadd.with.overflow.i64(i64, i64)
declare { i32, i1 } @llvm.uadd.with.overflow.i32(i32, i32)
declare { i64, i1 } @llvm.uadd.with.overflow.i64(i64, i64)
declare { i64, i1 } @llvm.ssub.with.overflow.i64(i64, i64)
declare { i64, i1 } @llvm.usub.with.overflow.i64(i64, i64)
declare { i32, i1 } @llvm.smul.with.overflow.i32(i32, i32)
define internal void @__ritz_overflow_trap(ptr %msg, i64 %len) cold noinline noreturn nounwind noredzone {
entry:
  call void @ritz_platform_fatal(ptr %msg, i64 %len, i32 1)
  unreachable
}
declare void @ritz_platform_fatal(ptr, i64, i32) "no-builtins"
