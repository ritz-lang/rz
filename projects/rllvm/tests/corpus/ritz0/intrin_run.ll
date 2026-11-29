; Ritz compiled module
; ModuleID = "ritz_module_1"
target triple = "x86_64-unknown-linux-gnu"
target datalayout = ""

%"StrView" = type {i8*, i64}
declare void @"llvm.dbg.declare"(metadata %".1", metadata %".2", metadata %".3")

declare external i64 @"rt_write"(i8* %".1", i64 %".2") "no-builtins"

declare external i32 @"rt_hex"(i64 %".1") "no-builtins"

@"SAT_F64" = internal constant [24 x i64] [i64 9221120237041090560, i64 9218868437227405312, i64 -4503599627370496, i64 -9223372036854775808, i64 -4584664420663164928, i64 -4584664420663164927, i64 4638637247447433216, i64 4638637247447433217, i64 -4548635623644200960, i64 -4548635623644200959, i64 4674736138332667904, i64 4674736138332667905, i64 -4476578029606273024, i64 -4476578029606273023, i64 4746794007244308480, i64 4746794007244308481, i64 -4332462841530417152, i64 -4332462841530417151, i64 4890909195324358656, i64 4890909195324358655, i64 4643176031446892544, i64 4679239875398991872, i64 4751297606873776128, i64 4895412794951729152]
@"SAT_F32" = internal constant [20 x i32] [i32 2143289344, i32 2139095040, i32 -8388608, i32 -2147483648, i32 -1023410176, i32 -1023410175, i32 1123942400, i32 1123942401, i32 -956301312, i32 -956301311, i32 1191181824, i32 1191181825, i32 -822083584, i32 -822083583, i32 1325400064, i32 1325400063, i32 1132396544, i32 1199570688, i32 1333788672, i32 1602224128]
define i32 @"say__36f560f7"(%"StrView" %"s.arg") alignstack(16) "no-builtins" !dbg !17
{
entry:
  %"s" = alloca %"StrView"
  store %"StrView" %"s.arg", %"StrView"* %"s"
  %".4" = getelementptr %"StrView", %"StrView"* %"s", i32 0, i32 0 , !dbg !69
  %".5" = load i8*, i8** %".4", !dbg !69
  %".6" = getelementptr %"StrView", %"StrView"* %"s", i32 0, i32 1 , !dbg !69
  %".7" = load i64, i64* %".6", !dbg !69
  %".8" = call i64 @"rt_write"(i8* %".5", i64 %".7"), !dbg !69
  %".9" = trunc i64 %".8" to i32 , !dbg !69
  ret i32 %".9", !dbg !69
}

define i32 @"put__36f560f7"(i64 %"v.arg") alignstack(16) "no-builtins" !dbg !18
{
entry:
  %"v" = alloca i64
  store i64 %"v.arg", i64* %"v"
  call void @"llvm.dbg.declare"(metadata i64* %"v", metadata !70, metadata !7), !dbg !71
  %".5" = load i64, i64* %"v", !dbg !72
  %".6" = call i32 @"rt_hex"(i64 %".5"), !dbg !72
  ret i32 %".6", !dbg !72
}

define i8 @"sadd8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !19
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !73, metadata !7), !dbg !74
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !75, metadata !7), !dbg !74
  %".8" = load i8, i8* %"a", !dbg !76
  %".9" = load i8, i8* %"b", !dbg !76
  %".10" = call {i8, i1} @"llvm.sadd.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !76
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !76
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !76
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !76
arith.ok:
  ret i8 %".11", !dbg !76
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.0", i64 0, i64 0 , !dbg !76
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !76
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !76
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !76
  unreachable
}

define i8 @"ssub8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !20
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !77, metadata !7), !dbg !78
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !79, metadata !7), !dbg !78
  %".8" = load i8, i8* %"a", !dbg !80
  %".9" = load i8, i8* %"b", !dbg !80
  %".10" = call {i8, i1} @"llvm.ssub.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !80
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !80
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !80
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !80
arith.ok:
  ret i8 %".11", !dbg !80
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.1", i64 0, i64 0 , !dbg !80
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !80
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !80
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !80
  unreachable
}

define i8 @"smul8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !21
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !81, metadata !7), !dbg !82
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !83, metadata !7), !dbg !82
  %".8" = load i8, i8* %"a", !dbg !84
  %".9" = load i8, i8* %"b", !dbg !84
  %".10" = call {i8, i1} @"llvm.smul.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !84
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !84
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !84
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !84
arith.ok:
  ret i8 %".11", !dbg !84
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.2", i64 0, i64 0 , !dbg !84
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !84
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !84
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !84
  unreachable
}

define i8 @"uadd8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !22
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !85, metadata !7), !dbg !86
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !87, metadata !7), !dbg !86
  %".8" = load i8, i8* %"a", !dbg !88
  %".9" = load i8, i8* %"b", !dbg !88
  %".10" = call {i8, i1} @"llvm.uadd.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !88
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !88
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !88
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !88
arith.ok:
  ret i8 %".11", !dbg !88
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.3", i64 0, i64 0 , !dbg !88
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !88
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !88
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !88
  unreachable
}

define i8 @"usub8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !23
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !89, metadata !7), !dbg !90
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !91, metadata !7), !dbg !90
  %".8" = load i8, i8* %"a", !dbg !92
  %".9" = load i8, i8* %"b", !dbg !92
  %".10" = call {i8, i1} @"llvm.usub.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !92
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !92
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !92
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !92
arith.ok:
  ret i8 %".11", !dbg !92
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.4", i64 0, i64 0 , !dbg !92
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !92
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !92
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !92
  unreachable
}

define i8 @"umul8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !24
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !93, metadata !7), !dbg !94
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !95, metadata !7), !dbg !94
  %".8" = load i8, i8* %"a", !dbg !96
  %".9" = load i8, i8* %"b", !dbg !96
  %".10" = call {i8, i1} @"llvm.umul.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !96
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !96
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !96
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !96
arith.ok:
  ret i8 %".11", !dbg !96
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.5", i64 0, i64 0 , !dbg !96
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !96
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !96
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !96
  unreachable
}

define i16 @"sadd16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !25
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !97, metadata !7), !dbg !98
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !99, metadata !7), !dbg !98
  %".8" = load i16, i16* %"a", !dbg !100
  %".9" = load i16, i16* %"b", !dbg !100
  %".10" = call {i16, i1} @"llvm.sadd.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !100
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !100
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !100
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !100
arith.ok:
  ret i16 %".11", !dbg !100
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.6", i64 0, i64 0 , !dbg !100
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !100
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !100
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !100
  unreachable
}

define i16 @"ssub16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !26
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !101, metadata !7), !dbg !102
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !103, metadata !7), !dbg !102
  %".8" = load i16, i16* %"a", !dbg !104
  %".9" = load i16, i16* %"b", !dbg !104
  %".10" = call {i16, i1} @"llvm.ssub.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !104
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !104
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !104
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !104
arith.ok:
  ret i16 %".11", !dbg !104
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.7", i64 0, i64 0 , !dbg !104
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !104
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !104
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !104
  unreachable
}

define i16 @"smul16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !27
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !105, metadata !7), !dbg !106
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !107, metadata !7), !dbg !106
  %".8" = load i16, i16* %"a", !dbg !108
  %".9" = load i16, i16* %"b", !dbg !108
  %".10" = call {i16, i1} @"llvm.smul.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !108
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !108
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !108
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !108
arith.ok:
  ret i16 %".11", !dbg !108
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.8", i64 0, i64 0 , !dbg !108
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !108
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !108
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !108
  unreachable
}

define i16 @"uadd16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !28
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !109, metadata !7), !dbg !110
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !111, metadata !7), !dbg !110
  %".8" = load i16, i16* %"a", !dbg !112
  %".9" = load i16, i16* %"b", !dbg !112
  %".10" = call {i16, i1} @"llvm.uadd.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !112
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !112
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !112
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !112
arith.ok:
  ret i16 %".11", !dbg !112
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.9", i64 0, i64 0 , !dbg !112
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !112
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !112
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !112
  unreachable
}

define i16 @"usub16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !29
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !113, metadata !7), !dbg !114
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !115, metadata !7), !dbg !114
  %".8" = load i16, i16* %"a", !dbg !116
  %".9" = load i16, i16* %"b", !dbg !116
  %".10" = call {i16, i1} @"llvm.usub.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !116
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !116
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !116
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !116
arith.ok:
  ret i16 %".11", !dbg !116
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.10", i64 0, i64 0 , !dbg !116
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !116
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !116
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !116
  unreachable
}

define i16 @"umul16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !30
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !117, metadata !7), !dbg !118
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !119, metadata !7), !dbg !118
  %".8" = load i16, i16* %"a", !dbg !120
  %".9" = load i16, i16* %"b", !dbg !120
  %".10" = call {i16, i1} @"llvm.umul.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !120
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !120
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !120
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !120
arith.ok:
  ret i16 %".11", !dbg !120
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.11", i64 0, i64 0 , !dbg !120
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !120
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !120
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !120
  unreachable
}

define i32 @"sadd32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !31
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !121, metadata !7), !dbg !122
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !123, metadata !7), !dbg !122
  %".8" = load i32, i32* %"a", !dbg !124
  %".9" = load i32, i32* %"b", !dbg !124
  %".10" = call {i32, i1} @"llvm.sadd.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !124
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !124
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !124
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !124
arith.ok:
  ret i32 %".11", !dbg !124
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.12", i64 0, i64 0 , !dbg !124
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !124
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !124
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !124
  unreachable
}

define i32 @"ssub32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !32
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !125, metadata !7), !dbg !126
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !127, metadata !7), !dbg !126
  %".8" = load i32, i32* %"a", !dbg !128
  %".9" = load i32, i32* %"b", !dbg !128
  %".10" = call {i32, i1} @"llvm.ssub.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !128
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !128
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !128
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !128
arith.ok:
  ret i32 %".11", !dbg !128
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.13", i64 0, i64 0 , !dbg !128
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !128
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !128
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !128
  unreachable
}

define i32 @"smul32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !33
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !129, metadata !7), !dbg !130
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !131, metadata !7), !dbg !130
  %".8" = load i32, i32* %"a", !dbg !132
  %".9" = load i32, i32* %"b", !dbg !132
  %".10" = call {i32, i1} @"llvm.smul.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !132
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !132
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !132
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !132
arith.ok:
  ret i32 %".11", !dbg !132
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.14", i64 0, i64 0 , !dbg !132
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !132
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !132
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !132
  unreachable
}

define i32 @"uadd32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !34
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !133, metadata !7), !dbg !134
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !135, metadata !7), !dbg !134
  %".8" = load i32, i32* %"a", !dbg !136
  %".9" = load i32, i32* %"b", !dbg !136
  %".10" = call {i32, i1} @"llvm.uadd.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !136
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !136
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !136
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !136
arith.ok:
  ret i32 %".11", !dbg !136
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.15", i64 0, i64 0 , !dbg !136
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !136
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !136
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !136
  unreachable
}

define i32 @"usub32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !35
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !137, metadata !7), !dbg !138
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !139, metadata !7), !dbg !138
  %".8" = load i32, i32* %"a", !dbg !140
  %".9" = load i32, i32* %"b", !dbg !140
  %".10" = call {i32, i1} @"llvm.usub.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !140
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !140
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !140
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !140
arith.ok:
  ret i32 %".11", !dbg !140
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.16", i64 0, i64 0 , !dbg !140
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !140
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !140
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !140
  unreachable
}

define i32 @"umul32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !36
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !141, metadata !7), !dbg !142
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !143, metadata !7), !dbg !142
  %".8" = load i32, i32* %"a", !dbg !144
  %".9" = load i32, i32* %"b", !dbg !144
  %".10" = call {i32, i1} @"llvm.umul.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !144
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !144
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !144
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !144
arith.ok:
  ret i32 %".11", !dbg !144
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.17", i64 0, i64 0 , !dbg !144
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !144
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !144
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !144
  unreachable
}

define i64 @"sadd64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !37
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !145, metadata !7), !dbg !146
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !147, metadata !7), !dbg !146
  %".8" = load i64, i64* %"a", !dbg !148
  %".9" = load i64, i64* %"b", !dbg !148
  %".10" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !148
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !148
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !148
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !148
arith.ok:
  ret i64 %".11", !dbg !148
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.18", i64 0, i64 0 , !dbg !148
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !148
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !148
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !148
  unreachable
}

define i64 @"ssub64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !38
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !149, metadata !7), !dbg !150
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !151, metadata !7), !dbg !150
  %".8" = load i64, i64* %"a", !dbg !152
  %".9" = load i64, i64* %"b", !dbg !152
  %".10" = call {i64, i1} @"llvm.ssub.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !152
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !152
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !152
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !152
arith.ok:
  ret i64 %".11", !dbg !152
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.19", i64 0, i64 0 , !dbg !152
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !152
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !152
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !152
  unreachable
}

define i64 @"smul64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !39
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !153, metadata !7), !dbg !154
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !155, metadata !7), !dbg !154
  %".8" = load i64, i64* %"a", !dbg !156
  %".9" = load i64, i64* %"b", !dbg !156
  %".10" = call {i64, i1} @"llvm.smul.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !156
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !156
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !156
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !156
arith.ok:
  ret i64 %".11", !dbg !156
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.20", i64 0, i64 0 , !dbg !156
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !156
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !156
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !156
  unreachable
}

define i64 @"uadd64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !40
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !157, metadata !7), !dbg !158
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !159, metadata !7), !dbg !158
  %".8" = load i64, i64* %"a", !dbg !160
  %".9" = load i64, i64* %"b", !dbg !160
  %".10" = call {i64, i1} @"llvm.uadd.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !160
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !160
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !160
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !160
arith.ok:
  ret i64 %".11", !dbg !160
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.21", i64 0, i64 0 , !dbg !160
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !160
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !160
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !160
  unreachable
}

define i64 @"usub64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !41
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !161, metadata !7), !dbg !162
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !163, metadata !7), !dbg !162
  %".8" = load i64, i64* %"a", !dbg !164
  %".9" = load i64, i64* %"b", !dbg !164
  %".10" = call {i64, i1} @"llvm.usub.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !164
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !164
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !164
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !164
arith.ok:
  ret i64 %".11", !dbg !164
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.22", i64 0, i64 0 , !dbg !164
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !164
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !164
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !164
  unreachable
}

define i64 @"umul64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !42
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !165, metadata !7), !dbg !166
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !167, metadata !7), !dbg !166
  %".8" = load i64, i64* %"a", !dbg !168
  %".9" = load i64, i64* %"b", !dbg !168
  %".10" = call {i64, i1} @"llvm.umul.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !168
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !168
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !168
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !168
arith.ok:
  ret i64 %".11", !dbg !168
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.23", i64 0, i64 0 , !dbg !168
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !168
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !168
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !168
  unreachable
}

define i32 @"overflow_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !43
{
entry:
  %".2" = getelementptr [15 x i8], [15 x i8]* @".str.24", i64 0, i64 0 , !dbg !169
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !169
  %".4" = insertvalue %"StrView" %".3", i64 14, 1 , !dbg !169
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !169
  %".6" = trunc i64 0 to i8 , !dbg !170
  %".7" = trunc i64 0 to i8 , !dbg !170
  %".8" = call i8 @"sadd8__36f560f7"(i8 %".6", i8 %".7"), !dbg !170
  %".9" = sext i8 %".8" to i64 , !dbg !170
  %".10" = call i32 @"put__36f560f7"(i64 %".9"), !dbg !170
  %".11" = trunc i64 126 to i8 , !dbg !171
  %".12" = trunc i64 1 to i8 , !dbg !171
  %".13" = call i8 @"sadd8__36f560f7"(i8 %".11", i8 %".12"), !dbg !171
  %".14" = sext i8 %".13" to i64 , !dbg !171
  %".15" = call i32 @"put__36f560f7"(i64 %".14"), !dbg !171
  %".16" = sub i64 0, 127, !dbg !172
  %".17" = trunc i64 %".16" to i8 , !dbg !172
  %".18" = sub i64 0, 1, !dbg !172
  %".19" = trunc i64 %".18" to i8 , !dbg !172
  %".20" = call i8 @"sadd8__36f560f7"(i8 %".17", i8 %".19"), !dbg !172
  %".21" = sext i8 %".20" to i64 , !dbg !172
  %".22" = call i32 @"put__36f560f7"(i64 %".21"), !dbg !172
  %".23" = trunc i64 127 to i8 , !dbg !173
  %".24" = sub i64 0, 128, !dbg !173
  %".25" = trunc i64 %".24" to i8 , !dbg !173
  %".26" = call i8 @"sadd8__36f560f7"(i8 %".23", i8 %".25"), !dbg !173
  %".27" = sext i8 %".26" to i64 , !dbg !173
  %".28" = call i32 @"put__36f560f7"(i64 %".27"), !dbg !173
  %".29" = sub i64 0, 1, !dbg !174
  %".30" = trunc i64 %".29" to i8 , !dbg !174
  %".31" = trunc i64 127 to i8 , !dbg !174
  %".32" = call i8 @"ssub8__36f560f7"(i8 %".30", i8 %".31"), !dbg !174
  %".33" = sext i8 %".32" to i64 , !dbg !174
  %".34" = call i32 @"put__36f560f7"(i64 %".33"), !dbg !174
  %".35" = trunc i64 126 to i8 , !dbg !175
  %".36" = sub i64 0, 1, !dbg !175
  %".37" = trunc i64 %".36" to i8 , !dbg !175
  %".38" = call i8 @"ssub8__36f560f7"(i8 %".35", i8 %".37"), !dbg !175
  %".39" = sext i8 %".38" to i64 , !dbg !175
  %".40" = call i32 @"put__36f560f7"(i64 %".39"), !dbg !175
  %".41" = sub i64 0, 1, !dbg !176
  %".42" = trunc i64 %".41" to i8 , !dbg !176
  %".43" = trunc i64 127 to i8 , !dbg !176
  %".44" = call i8 @"smul8__36f560f7"(i8 %".42", i8 %".43"), !dbg !176
  %".45" = sext i8 %".44" to i64 , !dbg !176
  %".46" = call i32 @"put__36f560f7"(i64 %".45"), !dbg !176
  %".47" = sub i64 0, 128, !dbg !177
  %".48" = trunc i64 %".47" to i8 , !dbg !177
  %".49" = trunc i64 1 to i8 , !dbg !177
  %".50" = call i8 @"smul8__36f560f7"(i8 %".48", i8 %".49"), !dbg !177
  %".51" = sext i8 %".50" to i64 , !dbg !177
  %".52" = call i32 @"put__36f560f7"(i64 %".51"), !dbg !177
  %".53" = trunc i64 254 to i8 , !dbg !178
  %".54" = trunc i64 1 to i8 , !dbg !178
  %".55" = call i8 @"uadd8__36f560f7"(i8 %".53", i8 %".54"), !dbg !178
  %".56" = zext i8 %".55" to i64 , !dbg !178
  %".57" = call i32 @"put__36f560f7"(i64 %".56"), !dbg !178
  %".58" = trunc i64 1 to i8 , !dbg !179
  %".59" = trunc i64 1 to i8 , !dbg !179
  %".60" = call i8 @"usub8__36f560f7"(i8 %".58", i8 %".59"), !dbg !179
  %".61" = zext i8 %".60" to i64 , !dbg !179
  %".62" = call i32 @"put__36f560f7"(i64 %".61"), !dbg !179
  %".63" = trunc i64 15 to i8 , !dbg !180
  %".64" = trunc i64 17 to i8 , !dbg !180
  %".65" = call i8 @"umul8__36f560f7"(i8 %".63", i8 %".64"), !dbg !180
  %".66" = zext i8 %".65" to i64 , !dbg !180
  %".67" = call i32 @"put__36f560f7"(i64 %".66"), !dbg !180
  %".68" = trunc i64 32766 to i16 , !dbg !181
  %".69" = trunc i64 1 to i16 , !dbg !181
  %".70" = call i16 @"sadd16__36f560f7"(i16 %".68", i16 %".69"), !dbg !181
  %".71" = sext i16 %".70" to i64 , !dbg !181
  %".72" = call i32 @"put__36f560f7"(i64 %".71"), !dbg !181
  %".73" = sub i64 0, 32767, !dbg !182
  %".74" = trunc i64 %".73" to i16 , !dbg !182
  %".75" = sub i64 0, 1, !dbg !182
  %".76" = trunc i64 %".75" to i16 , !dbg !182
  %".77" = call i16 @"sadd16__36f560f7"(i16 %".74", i16 %".76"), !dbg !182
  %".78" = sext i16 %".77" to i64 , !dbg !182
  %".79" = call i32 @"put__36f560f7"(i64 %".78"), !dbg !182
  %".80" = sub i64 0, 1, !dbg !183
  %".81" = trunc i64 %".80" to i16 , !dbg !183
  %".82" = trunc i64 32767 to i16 , !dbg !183
  %".83" = call i16 @"ssub16__36f560f7"(i16 %".81", i16 %".82"), !dbg !183
  %".84" = sext i16 %".83" to i64 , !dbg !183
  %".85" = call i32 @"put__36f560f7"(i64 %".84"), !dbg !183
  %".86" = sub i64 0, 1, !dbg !184
  %".87" = trunc i64 %".86" to i16 , !dbg !184
  %".88" = trunc i64 32767 to i16 , !dbg !184
  %".89" = call i16 @"smul16__36f560f7"(i16 %".87", i16 %".88"), !dbg !184
  %".90" = sext i16 %".89" to i64 , !dbg !184
  %".91" = call i32 @"put__36f560f7"(i64 %".90"), !dbg !184
  %".92" = trunc i64 65534 to i16 , !dbg !185
  %".93" = trunc i64 1 to i16 , !dbg !185
  %".94" = call i16 @"uadd16__36f560f7"(i16 %".92", i16 %".93"), !dbg !185
  %".95" = zext i16 %".94" to i64 , !dbg !185
  %".96" = call i32 @"put__36f560f7"(i64 %".95"), !dbg !185
  %".97" = trunc i64 65535 to i16 , !dbg !186
  %".98" = trunc i64 65535 to i16 , !dbg !186
  %".99" = call i16 @"usub16__36f560f7"(i16 %".97", i16 %".98"), !dbg !186
  %".100" = zext i16 %".99" to i64 , !dbg !186
  %".101" = call i32 @"put__36f560f7"(i64 %".100"), !dbg !186
  %".102" = trunc i64 255 to i16 , !dbg !187
  %".103" = trunc i64 257 to i16 , !dbg !187
  %".104" = call i16 @"umul16__36f560f7"(i16 %".102", i16 %".103"), !dbg !187
  %".105" = zext i16 %".104" to i64 , !dbg !187
  %".106" = call i32 @"put__36f560f7"(i64 %".105"), !dbg !187
  %".107" = trunc i64 2147483646 to i32 , !dbg !188
  %".108" = trunc i64 1 to i32 , !dbg !188
  %".109" = call i32 @"sadd32__36f560f7"(i32 %".107", i32 %".108"), !dbg !188
  %".110" = sext i32 %".109" to i64 , !dbg !188
  %".111" = call i32 @"put__36f560f7"(i64 %".110"), !dbg !188
  %".112" = sub i64 0, 2147483647, !dbg !189
  %".113" = trunc i64 %".112" to i32 , !dbg !189
  %".114" = sub i64 0, 1, !dbg !189
  %".115" = trunc i64 %".114" to i32 , !dbg !189
  %".116" = call i32 @"sadd32__36f560f7"(i32 %".113", i32 %".115"), !dbg !189
  %".117" = sext i32 %".116" to i64 , !dbg !189
  %".118" = call i32 @"put__36f560f7"(i64 %".117"), !dbg !189
  %".119" = sub i64 0, 1, !dbg !190
  %".120" = trunc i64 %".119" to i32 , !dbg !190
  %".121" = trunc i64 2147483647 to i32 , !dbg !190
  %".122" = call i32 @"ssub32__36f560f7"(i32 %".120", i32 %".121"), !dbg !190
  %".123" = sext i32 %".122" to i64 , !dbg !190
  %".124" = call i32 @"put__36f560f7"(i64 %".123"), !dbg !190
  %".125" = sub i64 0, 1, !dbg !191
  %".126" = trunc i64 %".125" to i32 , !dbg !191
  %".127" = trunc i64 2147483647 to i32 , !dbg !191
  %".128" = call i32 @"smul32__36f560f7"(i32 %".126", i32 %".127"), !dbg !191
  %".129" = sext i32 %".128" to i64 , !dbg !191
  %".130" = call i32 @"put__36f560f7"(i64 %".129"), !dbg !191
  %".131" = trunc i64 46340 to i32 , !dbg !192
  %".132" = trunc i64 46340 to i32 , !dbg !192
  %".133" = call i32 @"smul32__36f560f7"(i32 %".131", i32 %".132"), !dbg !192
  %".134" = sext i32 %".133" to i64 , !dbg !192
  %".135" = call i32 @"put__36f560f7"(i64 %".134"), !dbg !192
  %".136" = trunc i64 4294967294 to i32 , !dbg !193
  %".137" = trunc i64 1 to i32 , !dbg !193
  %".138" = call i32 @"uadd32__36f560f7"(i32 %".136", i32 %".137"), !dbg !193
  %".139" = zext i32 %".138" to i64 , !dbg !193
  %".140" = call i32 @"put__36f560f7"(i64 %".139"), !dbg !193
  %".141" = trunc i64 1 to i32 , !dbg !194
  %".142" = trunc i64 0 to i32 , !dbg !194
  %".143" = call i32 @"usub32__36f560f7"(i32 %".141", i32 %".142"), !dbg !194
  %".144" = zext i32 %".143" to i64 , !dbg !194
  %".145" = call i32 @"put__36f560f7"(i64 %".144"), !dbg !194
  %".146" = trunc i64 65535 to i32 , !dbg !195
  %".147" = trunc i64 65537 to i32 , !dbg !195
  %".148" = call i32 @"umul32__36f560f7"(i32 %".146", i32 %".147"), !dbg !195
  %".149" = zext i32 %".148" to i64 , !dbg !195
  %".150" = call i32 @"put__36f560f7"(i64 %".149"), !dbg !195
  %".151" = call i64 @"sadd64__36f560f7"(i64 9223372036854775806, i64 1), !dbg !196
  %".152" = call i32 @"put__36f560f7"(i64 %".151"), !dbg !196
  %".153" = sub i64 0, 9223372036854775807, !dbg !197
  %".154" = sub i64 0, 1, !dbg !197
  %".155" = call i64 @"sadd64__36f560f7"(i64 %".153", i64 %".154"), !dbg !197
  %".156" = call i32 @"put__36f560f7"(i64 %".155"), !dbg !197
  %".157" = sub i64 0, 1, !dbg !198
  %".158" = call i64 @"ssub64__36f560f7"(i64 %".157", i64 9223372036854775807), !dbg !198
  %".159" = call i32 @"put__36f560f7"(i64 %".158"), !dbg !198
  %".160" = sub i64 0, 1, !dbg !199
  %".161" = call i64 @"smul64__36f560f7"(i64 %".160", i64 9223372036854775807), !dbg !199
  %".162" = call i32 @"put__36f560f7"(i64 %".161"), !dbg !199
  %".163" = call i64 @"smul64__36f560f7"(i64 3037000499, i64 3037000499), !dbg !200
  %".164" = call i32 @"put__36f560f7"(i64 %".163"), !dbg !200
  %".165" = call i64 @"uadd64__36f560f7"(i64 18446744073709551614, i64 1), !dbg !201
  %".166" = call i32 @"rt_hex"(i64 %".165"), !dbg !201
  %".167" = call i64 @"usub64__36f560f7"(i64 1, i64 1), !dbg !202
  %".168" = call i32 @"rt_hex"(i64 %".167"), !dbg !202
  %".169" = call i64 @"umul64__36f560f7"(i64 4294967295, i64 4294967297), !dbg !203
  %".170" = call i32 @"rt_hex"(i64 %".169"), !dbg !203
  ret i32 %".170", !dbg !203
}

define i32 @"rot8__36f560f7"(i8 %"x.arg", i8 %"n.arg") alignstack(16) "no-builtins" !dbg !44
{
entry:
  %"x" = alloca i8
  store i8 %"x.arg", i8* %"x"
  call void @"llvm.dbg.declare"(metadata i8* %"x", metadata !204, metadata !7), !dbg !205
  %"n" = alloca i8
  store i8 %"n.arg", i8* %"n"
  call void @"llvm.dbg.declare"(metadata i8* %"n", metadata !206, metadata !7), !dbg !205
  %".8" = load i8, i8* %"x", !dbg !207
  %".9" = load i8, i8* %"n", !dbg !207
  %".10" = call i8 @"llvm.fshl.i8"(i8 %".8", i8 %".8", i8 %".9"), !dbg !207
  %".11" = zext i8 %".10" to i64 , !dbg !207
  %".12" = call i32 @"rt_hex"(i64 %".11"), !dbg !207
  %".13" = load i8, i8* %"x", !dbg !208
  %".14" = load i8, i8* %"n", !dbg !208
  %".15" = call i8 @"llvm.fshr.i8"(i8 %".13", i8 %".13", i8 %".14"), !dbg !208
  %".16" = zext i8 %".15" to i64 , !dbg !208
  %".17" = call i32 @"rt_hex"(i64 %".16"), !dbg !208
  ret i32 %".17", !dbg !208
}

define i32 @"rot16__36f560f7"(i16 %"x.arg", i16 %"n.arg") alignstack(16) "no-builtins" !dbg !45
{
entry:
  %"x" = alloca i16
  store i16 %"x.arg", i16* %"x"
  call void @"llvm.dbg.declare"(metadata i16* %"x", metadata !209, metadata !7), !dbg !210
  %"n" = alloca i16
  store i16 %"n.arg", i16* %"n"
  call void @"llvm.dbg.declare"(metadata i16* %"n", metadata !211, metadata !7), !dbg !210
  %".8" = load i16, i16* %"x", !dbg !212
  %".9" = load i16, i16* %"n", !dbg !212
  %".10" = call i16 @"llvm.fshl.i16"(i16 %".8", i16 %".8", i16 %".9"), !dbg !212
  %".11" = zext i16 %".10" to i64 , !dbg !212
  %".12" = call i32 @"rt_hex"(i64 %".11"), !dbg !212
  %".13" = load i16, i16* %"x", !dbg !213
  %".14" = load i16, i16* %"n", !dbg !213
  %".15" = call i16 @"llvm.fshr.i16"(i16 %".13", i16 %".13", i16 %".14"), !dbg !213
  %".16" = zext i16 %".15" to i64 , !dbg !213
  %".17" = call i32 @"rt_hex"(i64 %".16"), !dbg !213
  ret i32 %".17", !dbg !213
}

define i32 @"rot32__36f560f7"(i32 %"x.arg", i32 %"n.arg") alignstack(16) "no-builtins" !dbg !46
{
entry:
  %"x" = alloca i32
  store i32 %"x.arg", i32* %"x"
  call void @"llvm.dbg.declare"(metadata i32* %"x", metadata !214, metadata !7), !dbg !215
  %"n" = alloca i32
  store i32 %"n.arg", i32* %"n"
  call void @"llvm.dbg.declare"(metadata i32* %"n", metadata !216, metadata !7), !dbg !215
  %".8" = load i32, i32* %"x", !dbg !217
  %".9" = load i32, i32* %"n", !dbg !217
  %".10" = call i32 @"llvm.fshl.i32"(i32 %".8", i32 %".8", i32 %".9"), !dbg !217
  %".11" = zext i32 %".10" to i64 , !dbg !217
  %".12" = call i32 @"rt_hex"(i64 %".11"), !dbg !217
  %".13" = load i32, i32* %"x", !dbg !218
  %".14" = load i32, i32* %"n", !dbg !218
  %".15" = call i32 @"llvm.fshr.i32"(i32 %".13", i32 %".13", i32 %".14"), !dbg !218
  %".16" = zext i32 %".15" to i64 , !dbg !218
  %".17" = call i32 @"rt_hex"(i64 %".16"), !dbg !218
  ret i32 %".17", !dbg !218
}

define i32 @"rot64__36f560f7"(i64 %"x.arg", i64 %"n.arg") alignstack(16) "no-builtins" !dbg !47
{
entry:
  %"x" = alloca i64
  store i64 %"x.arg", i64* %"x"
  call void @"llvm.dbg.declare"(metadata i64* %"x", metadata !219, metadata !7), !dbg !220
  %"n" = alloca i64
  store i64 %"n.arg", i64* %"n"
  call void @"llvm.dbg.declare"(metadata i64* %"n", metadata !221, metadata !7), !dbg !220
  %".8" = load i64, i64* %"x", !dbg !222
  %".9" = load i64, i64* %"n", !dbg !222
  %".10" = call i64 @"llvm.fshl.i64"(i64 %".8", i64 %".8", i64 %".9"), !dbg !222
  %".11" = call i32 @"rt_hex"(i64 %".10"), !dbg !222
  %".12" = load i64, i64* %"x", !dbg !223
  %".13" = load i64, i64* %"n", !dbg !223
  %".14" = call i64 @"llvm.fshr.i64"(i64 %".12", i64 %".12", i64 %".13"), !dbg !223
  %".15" = call i32 @"rt_hex"(i64 %".14"), !dbg !223
  ret i32 %".15", !dbg !223
}

define i32 @"rotate_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !48
{
entry:
  %"i" = alloca i64, !dbg !226
  %"c8.tmp" = alloca [6 x i8], !dbg !226
  %"i.1" = alloca i64, !dbg !228
  %"c16.tmp" = alloca [6 x i16], !dbg !228
  %"i.2" = alloca i64, !dbg !230
  %"c32.tmp" = alloca [6 x i32], !dbg !230
  %"i.3" = alloca i64, !dbg !232
  %"c64.tmp" = alloca [6 x i64], !dbg !232
  %".2" = getelementptr [11 x i8], [11 x i8]* @".str.25", i64 0, i64 0 , !dbg !224
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !224
  %".4" = insertvalue %"StrView" %".3", i64 10, 1 , !dbg !224
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !224
  %".6" = trunc i64 0 to i8 , !dbg !225
  %".7" = trunc i64 1 to i8 , !dbg !225
  %".8" = trunc i64 7 to i8 , !dbg !225
  %".9" = trunc i64 8 to i8 , !dbg !225
  %".10" = trunc i64 9 to i8 , !dbg !225
  %".11" = trunc i64 15 to i8 , !dbg !225
  %".12" = insertvalue [6 x i8] undef, i8 %".6", 0 , !dbg !225
  %".13" = insertvalue [6 x i8] %".12", i8 %".7", 1 , !dbg !225
  %".14" = insertvalue [6 x i8] %".13", i8 %".8", 2 , !dbg !225
  %".15" = insertvalue [6 x i8] %".14", i8 %".9", 3 , !dbg !225
  %".16" = insertvalue [6 x i8] %".15", i8 %".10", 4 , !dbg !225
  %".17" = insertvalue [6 x i8] %".16", i8 %".11", 5 , !dbg !225
  store i64 0, i64* %"i", !dbg !226
  br label %"for.cond", !dbg !226
for.cond:
  %".20" = load i64, i64* %"i", !dbg !226
  %".21" = icmp slt i64 %".20", 6 , !dbg !226
  br i1 %".21", label %"for.body", label %"for.end", !dbg !226
for.body:
  %".23" = trunc i64 129 to i8 , !dbg !226
  %".24" = load i64, i64* %"i", !dbg !226
  store [6 x i8] %".17", [6 x i8]* %"c8.tmp", !dbg !226
  %".26" = getelementptr [6 x i8], [6 x i8]* %"c8.tmp", i32 0, i64 %".24" , !dbg !226
  %".27" = load i8, i8* %".26", !dbg !226
  %".28" = call i32 @"rot8__36f560f7"(i8 %".23", i8 %".27"), !dbg !226
  br label %"for.incr", !dbg !226
for.incr:
  %".30" = load i64, i64* %"i", !dbg !226
  %".31" = add i64 %".30", 1, !dbg !226
  store i64 %".31", i64* %"i", !dbg !226
  br label %"for.cond", !dbg !226
for.end:
  %".34" = trunc i64 0 to i16 , !dbg !227
  %".35" = trunc i64 1 to i16 , !dbg !227
  %".36" = trunc i64 15 to i16 , !dbg !227
  %".37" = trunc i64 16 to i16 , !dbg !227
  %".38" = trunc i64 17 to i16 , !dbg !227
  %".39" = trunc i64 31 to i16 , !dbg !227
  %".40" = insertvalue [6 x i16] undef, i16 %".34", 0 , !dbg !227
  %".41" = insertvalue [6 x i16] %".40", i16 %".35", 1 , !dbg !227
  %".42" = insertvalue [6 x i16] %".41", i16 %".36", 2 , !dbg !227
  %".43" = insertvalue [6 x i16] %".42", i16 %".37", 3 , !dbg !227
  %".44" = insertvalue [6 x i16] %".43", i16 %".38", 4 , !dbg !227
  %".45" = insertvalue [6 x i16] %".44", i16 %".39", 5 , !dbg !227
  store i64 0, i64* %"i.1", !dbg !228
  br label %"for.cond.1", !dbg !228
for.cond.1:
  %".48" = load i64, i64* %"i.1", !dbg !228
  %".49" = icmp slt i64 %".48", 6 , !dbg !228
  br i1 %".49", label %"for.body.1", label %"for.end.1", !dbg !228
for.body.1:
  %".51" = trunc i64 32769 to i16 , !dbg !228
  %".52" = load i64, i64* %"i.1", !dbg !228
  store [6 x i16] %".45", [6 x i16]* %"c16.tmp", !dbg !228
  %".54" = getelementptr [6 x i16], [6 x i16]* %"c16.tmp", i32 0, i64 %".52" , !dbg !228
  %".55" = load i16, i16* %".54", !dbg !228
  %".56" = call i32 @"rot16__36f560f7"(i16 %".51", i16 %".55"), !dbg !228
  br label %"for.incr.1", !dbg !228
for.incr.1:
  %".58" = load i64, i64* %"i.1", !dbg !228
  %".59" = add i64 %".58", 1, !dbg !228
  store i64 %".59", i64* %"i.1", !dbg !228
  br label %"for.cond.1", !dbg !228
for.end.1:
  %".62" = trunc i64 0 to i32 , !dbg !229
  %".63" = trunc i64 1 to i32 , !dbg !229
  %".64" = trunc i64 31 to i32 , !dbg !229
  %".65" = trunc i64 32 to i32 , !dbg !229
  %".66" = trunc i64 33 to i32 , !dbg !229
  %".67" = trunc i64 63 to i32 , !dbg !229
  %".68" = insertvalue [6 x i32] undef, i32 %".62", 0 , !dbg !229
  %".69" = insertvalue [6 x i32] %".68", i32 %".63", 1 , !dbg !229
  %".70" = insertvalue [6 x i32] %".69", i32 %".64", 2 , !dbg !229
  %".71" = insertvalue [6 x i32] %".70", i32 %".65", 3 , !dbg !229
  %".72" = insertvalue [6 x i32] %".71", i32 %".66", 4 , !dbg !229
  %".73" = insertvalue [6 x i32] %".72", i32 %".67", 5 , !dbg !229
  store i64 0, i64* %"i.2", !dbg !230
  br label %"for.cond.2", !dbg !230
for.cond.2:
  %".76" = load i64, i64* %"i.2", !dbg !230
  %".77" = icmp slt i64 %".76", 6 , !dbg !230
  br i1 %".77", label %"for.body.2", label %"for.end.2", !dbg !230
for.body.2:
  %".79" = trunc i64 2147483649 to i32 , !dbg !230
  %".80" = load i64, i64* %"i.2", !dbg !230
  store [6 x i32] %".73", [6 x i32]* %"c32.tmp", !dbg !230
  %".82" = getelementptr [6 x i32], [6 x i32]* %"c32.tmp", i32 0, i64 %".80" , !dbg !230
  %".83" = load i32, i32* %".82", !dbg !230
  %".84" = call i32 @"rot32__36f560f7"(i32 %".79", i32 %".83"), !dbg !230
  br label %"for.incr.2", !dbg !230
for.incr.2:
  %".86" = load i64, i64* %"i.2", !dbg !230
  %".87" = add i64 %".86", 1, !dbg !230
  store i64 %".87", i64* %"i.2", !dbg !230
  br label %"for.cond.2", !dbg !230
for.end.2:
  %".90" = insertvalue [6 x i64] undef, i64 0, 0 , !dbg !231
  %".91" = insertvalue [6 x i64] %".90", i64 1, 1 , !dbg !231
  %".92" = insertvalue [6 x i64] %".91", i64 63, 2 , !dbg !231
  %".93" = insertvalue [6 x i64] %".92", i64 64, 3 , !dbg !231
  %".94" = insertvalue [6 x i64] %".93", i64 65, 4 , !dbg !231
  %".95" = insertvalue [6 x i64] %".94", i64 127, 5 , !dbg !231
  store i64 0, i64* %"i.3", !dbg !232
  br label %"for.cond.3", !dbg !232
for.cond.3:
  %".98" = load i64, i64* %"i.3", !dbg !232
  %".99" = icmp slt i64 %".98", 6 , !dbg !232
  br i1 %".99", label %"for.body.3", label %"for.end.3", !dbg !232
for.body.3:
  %".101" = load i64, i64* %"i.3", !dbg !232
  store [6 x i64] %".95", [6 x i64]* %"c64.tmp", !dbg !232
  %".103" = getelementptr [6 x i64], [6 x i64]* %"c64.tmp", i32 0, i64 %".101" , !dbg !232
  %".104" = load i64, i64* %".103", !dbg !232
  %".105" = call i32 @"rot64__36f560f7"(i64 9223372036854775809, i64 %".104"), !dbg !232
  br label %"for.incr.3", !dbg !232
for.incr.3:
  %".107" = load i64, i64* %"i.3", !dbg !232
  %".108" = add i64 %".107", 1, !dbg !232
  store i64 %".108", i64* %"i.3", !dbg !232
  br label %"for.cond.3", !dbg !232
for.end.3:
  ret i32 0, !dbg !232
}

define i32 @"bits8__36f560f7"(i8 %"x.arg") alignstack(16) "no-builtins" !dbg !49
{
entry:
  %"x" = alloca i8
  store i8 %"x.arg", i8* %"x"
  call void @"llvm.dbg.declare"(metadata i8* %"x", metadata !233, metadata !7), !dbg !234
  %".5" = load i8, i8* %"x", !dbg !235
  %".6" = call i8 @"llvm.ctlz.i8"(i8 %".5", i1 0), !dbg !235
  %".7" = zext i8 %".6" to i64 , !dbg !235
  %".8" = call i32 @"rt_hex"(i64 %".7"), !dbg !235
  %".9" = load i8, i8* %"x", !dbg !236
  %".10" = call i8 @"llvm.cttz.i8"(i8 %".9", i1 0), !dbg !236
  %".11" = zext i8 %".10" to i64 , !dbg !236
  %".12" = call i32 @"rt_hex"(i64 %".11"), !dbg !236
  %".13" = load i8, i8* %"x", !dbg !237
  %".14" = call i8 @"llvm.ctpop.i8"(i8 %".13"), !dbg !237
  %".15" = zext i8 %".14" to i64 , !dbg !237
  %".16" = call i32 @"rt_hex"(i64 %".15"), !dbg !237
  ret i32 %".16", !dbg !237
}

define i32 @"bits16__36f560f7"(i16 %"x.arg") alignstack(16) "no-builtins" !dbg !50
{
entry:
  %"x" = alloca i16
  store i16 %"x.arg", i16* %"x"
  call void @"llvm.dbg.declare"(metadata i16* %"x", metadata !238, metadata !7), !dbg !239
  %".5" = load i16, i16* %"x", !dbg !240
  %".6" = call i16 @"llvm.ctlz.i16"(i16 %".5", i1 0), !dbg !240
  %".7" = trunc i16 %".6" to i8 , !dbg !240
  %".8" = zext i8 %".7" to i64 , !dbg !240
  %".9" = call i32 @"rt_hex"(i64 %".8"), !dbg !240
  %".10" = load i16, i16* %"x", !dbg !241
  %".11" = call i16 @"llvm.cttz.i16"(i16 %".10", i1 0), !dbg !241
  %".12" = trunc i16 %".11" to i8 , !dbg !241
  %".13" = zext i8 %".12" to i64 , !dbg !241
  %".14" = call i32 @"rt_hex"(i64 %".13"), !dbg !241
  %".15" = load i16, i16* %"x", !dbg !242
  %".16" = call i16 @"llvm.ctpop.i16"(i16 %".15"), !dbg !242
  %".17" = trunc i16 %".16" to i8 , !dbg !242
  %".18" = zext i8 %".17" to i64 , !dbg !242
  %".19" = call i32 @"rt_hex"(i64 %".18"), !dbg !242
  ret i32 %".19", !dbg !242
}

define i32 @"bits32__36f560f7"(i32 %"x.arg") alignstack(16) "no-builtins" !dbg !51
{
entry:
  %"x" = alloca i32
  store i32 %"x.arg", i32* %"x"
  call void @"llvm.dbg.declare"(metadata i32* %"x", metadata !243, metadata !7), !dbg !244
  %".5" = load i32, i32* %"x", !dbg !245
  %".6" = call i32 @"llvm.ctlz.i32"(i32 %".5", i1 0), !dbg !245
  %".7" = trunc i32 %".6" to i8 , !dbg !245
  %".8" = zext i8 %".7" to i64 , !dbg !245
  %".9" = call i32 @"rt_hex"(i64 %".8"), !dbg !245
  %".10" = load i32, i32* %"x", !dbg !246
  %".11" = call i32 @"llvm.cttz.i32"(i32 %".10", i1 0), !dbg !246
  %".12" = trunc i32 %".11" to i8 , !dbg !246
  %".13" = zext i8 %".12" to i64 , !dbg !246
  %".14" = call i32 @"rt_hex"(i64 %".13"), !dbg !246
  %".15" = load i32, i32* %"x", !dbg !247
  %".16" = call i32 @"llvm.ctpop.i32"(i32 %".15"), !dbg !247
  %".17" = trunc i32 %".16" to i8 , !dbg !247
  %".18" = zext i8 %".17" to i64 , !dbg !247
  %".19" = call i32 @"rt_hex"(i64 %".18"), !dbg !247
  ret i32 %".19", !dbg !247
}

define i32 @"bits64__36f560f7"(i64 %"x.arg") alignstack(16) "no-builtins" !dbg !52
{
entry:
  %"x" = alloca i64
  store i64 %"x.arg", i64* %"x"
  call void @"llvm.dbg.declare"(metadata i64* %"x", metadata !248, metadata !7), !dbg !249
  %".5" = load i64, i64* %"x", !dbg !250
  %".6" = call i64 @"llvm.ctlz.i64"(i64 %".5", i1 0), !dbg !250
  %".7" = trunc i64 %".6" to i8 , !dbg !250
  %".8" = zext i8 %".7" to i64 , !dbg !250
  %".9" = call i32 @"rt_hex"(i64 %".8"), !dbg !250
  %".10" = load i64, i64* %"x", !dbg !251
  %".11" = call i64 @"llvm.cttz.i64"(i64 %".10", i1 0), !dbg !251
  %".12" = trunc i64 %".11" to i8 , !dbg !251
  %".13" = zext i8 %".12" to i64 , !dbg !251
  %".14" = call i32 @"rt_hex"(i64 %".13"), !dbg !251
  %".15" = load i64, i64* %"x", !dbg !252
  %".16" = call i64 @"llvm.ctpop.i64"(i64 %".15"), !dbg !252
  %".17" = trunc i64 %".16" to i8 , !dbg !252
  %".18" = zext i8 %".17" to i64 , !dbg !252
  %".19" = call i32 @"rt_hex"(i64 %".18"), !dbg !252
  ret i32 %".19", !dbg !252
}

define i32 @"count_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !53
{
entry:
  %"i" = alloca i64, !dbg !255
  %"v8.tmp" = alloca [5 x i8], !dbg !255
  %"i.1" = alloca i64, !dbg !257
  %"v16.tmp" = alloca [5 x i16], !dbg !257
  %"i.2" = alloca i64, !dbg !259
  %"v32.tmp" = alloca [5 x i32], !dbg !259
  %"i.3" = alloca i64, !dbg !261
  %"v64.tmp" = alloca [5 x i64], !dbg !261
  %".2" = getelementptr [17 x i8], [17 x i8]* @".str.26", i64 0, i64 0 , !dbg !253
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !253
  %".4" = insertvalue %"StrView" %".3", i64 16, 1 , !dbg !253
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !253
  %".6" = trunc i64 0 to i8 , !dbg !254
  %".7" = trunc i64 1 to i8 , !dbg !254
  %".8" = trunc i64 128 to i8 , !dbg !254
  %".9" = trunc i64 255 to i8 , !dbg !254
  %".10" = trunc i64 85 to i8 , !dbg !254
  %".11" = insertvalue [5 x i8] undef, i8 %".6", 0 , !dbg !254
  %".12" = insertvalue [5 x i8] %".11", i8 %".7", 1 , !dbg !254
  %".13" = insertvalue [5 x i8] %".12", i8 %".8", 2 , !dbg !254
  %".14" = insertvalue [5 x i8] %".13", i8 %".9", 3 , !dbg !254
  %".15" = insertvalue [5 x i8] %".14", i8 %".10", 4 , !dbg !254
  store i64 0, i64* %"i", !dbg !255
  br label %"for.cond", !dbg !255
for.cond:
  %".18" = load i64, i64* %"i", !dbg !255
  %".19" = icmp slt i64 %".18", 5 , !dbg !255
  br i1 %".19", label %"for.body", label %"for.end", !dbg !255
for.body:
  %".21" = load i64, i64* %"i", !dbg !255
  store [5 x i8] %".15", [5 x i8]* %"v8.tmp", !dbg !255
  %".23" = getelementptr [5 x i8], [5 x i8]* %"v8.tmp", i32 0, i64 %".21" , !dbg !255
  %".24" = load i8, i8* %".23", !dbg !255
  %".25" = call i32 @"bits8__36f560f7"(i8 %".24"), !dbg !255
  br label %"for.incr", !dbg !255
for.incr:
  %".27" = load i64, i64* %"i", !dbg !255
  %".28" = add i64 %".27", 1, !dbg !255
  store i64 %".28", i64* %"i", !dbg !255
  br label %"for.cond", !dbg !255
for.end:
  %".31" = trunc i64 0 to i16 , !dbg !256
  %".32" = trunc i64 1 to i16 , !dbg !256
  %".33" = trunc i64 32768 to i16 , !dbg !256
  %".34" = trunc i64 65535 to i16 , !dbg !256
  %".35" = trunc i64 21845 to i16 , !dbg !256
  %".36" = insertvalue [5 x i16] undef, i16 %".31", 0 , !dbg !256
  %".37" = insertvalue [5 x i16] %".36", i16 %".32", 1 , !dbg !256
  %".38" = insertvalue [5 x i16] %".37", i16 %".33", 2 , !dbg !256
  %".39" = insertvalue [5 x i16] %".38", i16 %".34", 3 , !dbg !256
  %".40" = insertvalue [5 x i16] %".39", i16 %".35", 4 , !dbg !256
  store i64 0, i64* %"i.1", !dbg !257
  br label %"for.cond.1", !dbg !257
for.cond.1:
  %".43" = load i64, i64* %"i.1", !dbg !257
  %".44" = icmp slt i64 %".43", 5 , !dbg !257
  br i1 %".44", label %"for.body.1", label %"for.end.1", !dbg !257
for.body.1:
  %".46" = load i64, i64* %"i.1", !dbg !257
  store [5 x i16] %".40", [5 x i16]* %"v16.tmp", !dbg !257
  %".48" = getelementptr [5 x i16], [5 x i16]* %"v16.tmp", i32 0, i64 %".46" , !dbg !257
  %".49" = load i16, i16* %".48", !dbg !257
  %".50" = call i32 @"bits16__36f560f7"(i16 %".49"), !dbg !257
  br label %"for.incr.1", !dbg !257
for.incr.1:
  %".52" = load i64, i64* %"i.1", !dbg !257
  %".53" = add i64 %".52", 1, !dbg !257
  store i64 %".53", i64* %"i.1", !dbg !257
  br label %"for.cond.1", !dbg !257
for.end.1:
  %".56" = trunc i64 0 to i32 , !dbg !258
  %".57" = trunc i64 1 to i32 , !dbg !258
  %".58" = trunc i64 2147483648 to i32 , !dbg !258
  %".59" = trunc i64 4294967295 to i32 , !dbg !258
  %".60" = trunc i64 1431655765 to i32 , !dbg !258
  %".61" = insertvalue [5 x i32] undef, i32 %".56", 0 , !dbg !258
  %".62" = insertvalue [5 x i32] %".61", i32 %".57", 1 , !dbg !258
  %".63" = insertvalue [5 x i32] %".62", i32 %".58", 2 , !dbg !258
  %".64" = insertvalue [5 x i32] %".63", i32 %".59", 3 , !dbg !258
  %".65" = insertvalue [5 x i32] %".64", i32 %".60", 4 , !dbg !258
  store i64 0, i64* %"i.2", !dbg !259
  br label %"for.cond.2", !dbg !259
for.cond.2:
  %".68" = load i64, i64* %"i.2", !dbg !259
  %".69" = icmp slt i64 %".68", 5 , !dbg !259
  br i1 %".69", label %"for.body.2", label %"for.end.2", !dbg !259
for.body.2:
  %".71" = load i64, i64* %"i.2", !dbg !259
  store [5 x i32] %".65", [5 x i32]* %"v32.tmp", !dbg !259
  %".73" = getelementptr [5 x i32], [5 x i32]* %"v32.tmp", i32 0, i64 %".71" , !dbg !259
  %".74" = load i32, i32* %".73", !dbg !259
  %".75" = call i32 @"bits32__36f560f7"(i32 %".74"), !dbg !259
  br label %"for.incr.2", !dbg !259
for.incr.2:
  %".77" = load i64, i64* %"i.2", !dbg !259
  %".78" = add i64 %".77", 1, !dbg !259
  store i64 %".78", i64* %"i.2", !dbg !259
  br label %"for.cond.2", !dbg !259
for.end.2:
  %".81" = insertvalue [5 x i64] undef, i64 0, 0 , !dbg !260
  %".82" = insertvalue [5 x i64] %".81", i64 1, 1 , !dbg !260
  %".83" = insertvalue [5 x i64] %".82", i64 9223372036854775808, 2 , !dbg !260
  %".84" = insertvalue [5 x i64] %".83", i64 18446744073709551615, 3 , !dbg !260
  %".85" = insertvalue [5 x i64] %".84", i64 6148914691236517205, 4 , !dbg !260
  store i64 0, i64* %"i.3", !dbg !261
  br label %"for.cond.3", !dbg !261
for.cond.3:
  %".88" = load i64, i64* %"i.3", !dbg !261
  %".89" = icmp slt i64 %".88", 5 , !dbg !261
  br i1 %".89", label %"for.body.3", label %"for.end.3", !dbg !261
for.body.3:
  %".91" = load i64, i64* %"i.3", !dbg !261
  store [5 x i64] %".85", [5 x i64]* %"v64.tmp", !dbg !261
  %".93" = getelementptr [5 x i64], [5 x i64]* %"v64.tmp", i32 0, i64 %".91" , !dbg !261
  %".94" = load i64, i64* %".93", !dbg !261
  %".95" = call i32 @"bits64__36f560f7"(i64 %".94"), !dbg !261
  br label %"for.incr.3", !dbg !261
for.incr.3:
  %".97" = load i64, i64* %"i.3", !dbg !261
  %".98" = add i64 %".97", 1, !dbg !261
  store i64 %".98", i64* %"i.3", !dbg !261
  br label %"for.cond.3", !dbg !261
for.end.3:
  ret i32 0, !dbg !261
}

define i16 @"swap16__36f560f7"(i16 %"x.arg") alignstack(16) "no-builtins" !dbg !54
{
entry:
  %"x" = alloca i16
  store i16 %"x.arg", i16* %"x"
  call void @"llvm.dbg.declare"(metadata i16* %"x", metadata !262, metadata !7), !dbg !263
  %".5" = load i16, i16* %"x", !dbg !264
  %".6" = call i16 @"llvm.bswap.i16"(i16 %".5"), !dbg !264
  ret i16 %".6", !dbg !264
}

define i32 @"swap32__36f560f7"(i32 %"x.arg") alignstack(16) "no-builtins" !dbg !55
{
entry:
  %"x" = alloca i32
  store i32 %"x.arg", i32* %"x"
  call void @"llvm.dbg.declare"(metadata i32* %"x", metadata !265, metadata !7), !dbg !266
  %".5" = load i32, i32* %"x", !dbg !267
  %".6" = call i32 @"llvm.bswap.i32"(i32 %".5"), !dbg !267
  ret i32 %".6", !dbg !267
}

define i64 @"swap64__36f560f7"(i64 %"x.arg") alignstack(16) "no-builtins" !dbg !56
{
entry:
  %"x" = alloca i64
  store i64 %"x.arg", i64* %"x"
  call void @"llvm.dbg.declare"(metadata i64* %"x", metadata !268, metadata !7), !dbg !269
  %".5" = load i64, i64* %"x", !dbg !270
  %".6" = call i64 @"llvm.bswap.i64"(i64 %".5"), !dbg !270
  ret i64 %".6", !dbg !270
}

define i32 @"bswap_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !57
{
entry:
  %".2" = getelementptr [7 x i8], [7 x i8]* @".str.27", i64 0, i64 0 , !dbg !271
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !271
  %".4" = insertvalue %"StrView" %".3", i64 6, 1 , !dbg !271
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !271
  %".6" = trunc i64 4660 to i16 , !dbg !272
  %".7" = call i16 @"swap16__36f560f7"(i16 %".6"), !dbg !272
  %".8" = zext i16 %".7" to i64 , !dbg !272
  %".9" = call i32 @"rt_hex"(i64 %".8"), !dbg !272
  %".10" = trunc i64 305419896 to i32 , !dbg !273
  %".11" = call i32 @"swap32__36f560f7"(i32 %".10"), !dbg !273
  %".12" = zext i32 %".11" to i64 , !dbg !273
  %".13" = call i32 @"rt_hex"(i64 %".12"), !dbg !273
  %".14" = call i64 @"swap64__36f560f7"(i64 81985529216486895), !dbg !274
  %".15" = call i32 @"rt_hex"(i64 %".14"), !dbg !274
  ret i32 %".15", !dbg !274
}

define double @"f64_of__36f560f7"(i64 %"bits.arg") alignstack(16) "no-builtins" !dbg !58
{
entry:
  %"bits" = alloca i64
  %"b.addr" = alloca i64, !dbg !277
  store i64 %"bits.arg", i64* %"bits"
  call void @"llvm.dbg.declare"(metadata i64* %"bits", metadata !275, metadata !7), !dbg !276
  %".5" = load i64, i64* %"bits", !dbg !277
  store i64 %".5", i64* %"b.addr", !dbg !277
  call void @"llvm.dbg.declare"(metadata i64* %"b.addr", metadata !278, metadata !7), !dbg !279
  %".8" = bitcast i64* %"b.addr" to double* , !dbg !280
  %".9" = load double, double* %".8", !dbg !281
  ret double %".9", !dbg !281
}

define i64 @"f64_bits__36f560f7"(double %"x.arg") alignstack(16) "no-builtins" !dbg !59
{
entry:
  %"x" = alloca double
  %"v.addr" = alloca double, !dbg !282
  store double %"x.arg", double* %"x"
  %".4" = load double, double* %"x", !dbg !282
  store double %".4", double* %"v.addr", !dbg !282
  %".6" = bitcast double* %"v.addr" to i64* , !dbg !283
  %".7" = load i64, i64* %".6", !dbg !284
  ret i64 %".7", !dbg !284
}

define float @"f32_of__36f560f7"(i32 %"bits.arg") alignstack(16) "no-builtins" !dbg !60
{
entry:
  %"bits" = alloca i32
  %"b.addr" = alloca i32, !dbg !287
  store i32 %"bits.arg", i32* %"bits"
  call void @"llvm.dbg.declare"(metadata i32* %"bits", metadata !285, metadata !7), !dbg !286
  %".5" = load i32, i32* %"bits", !dbg !287
  store i32 %".5", i32* %"b.addr", !dbg !287
  call void @"llvm.dbg.declare"(metadata i32* %"b.addr", metadata !288, metadata !7), !dbg !289
  %".8" = bitcast i32* %"b.addr" to float* , !dbg !290
  %".9" = load float, float* %".8", !dbg !291
  ret float %".9", !dbg !291
}

define i64 @"f32_bits__36f560f7"(float %"x.arg") alignstack(16) "no-builtins" !dbg !61
{
entry:
  %"x" = alloca float
  %"v.addr" = alloca float, !dbg !292
  store float %"x.arg", float* %"x"
  %".4" = load float, float* %"x", !dbg !292
  store float %".4", float* %"v.addr", !dbg !292
  %".6" = bitcast float* %"v.addr" to i32* , !dbg !293
  %".7" = load i32, i32* %".6", !dbg !294
  %".8" = zext i32 %".7" to i64 , !dbg !294
  ret i64 %".8", !dbg !294
}

define double @"abs64__36f560f7"(double %"x.arg") alignstack(16) "no-builtins" !dbg !62
{
entry:
  %"x" = alloca double
  store double %"x.arg", double* %"x"
  %".4" = load double, double* %"x", !dbg !295
  %".5" = call double @"llvm.fabs.f64"(double %".4"), !dbg !295
  ret double %".5", !dbg !295
}

define float @"abs32__36f560f7"(float %"x.arg") alignstack(16) "no-builtins" !dbg !63
{
entry:
  %"x" = alloca float
  store float %"x.arg", float* %"x"
  %".4" = load float, float* %"x", !dbg !296
  %".5" = call float @"llvm.fabs.f32"(float %".4"), !dbg !296
  ret float %".5", !dbg !296
}

define i32 @"fabs_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !64
{
entry:
  %"i" = alloca i64, !dbg !299
  %"d.tmp" = alloca [4 x i64], !dbg !300
  %"i.1" = alloca i64, !dbg !302
  %"s.tmp" = alloca [4 x i32], !dbg !303
  %".2" = getelementptr [6 x i8], [6 x i8]* @".str.28", i64 0, i64 0 , !dbg !297
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !297
  %".4" = insertvalue %"StrView" %".3", i64 5, 1 , !dbg !297
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !297
  %".6" = insertvalue [4 x i64] undef, i64 9223372036854775808, 0 , !dbg !298
  %".7" = insertvalue [4 x i64] %".6", i64 9221120237041090560, 1 , !dbg !298
  %".8" = insertvalue [4 x i64] %".7", i64 9218868437227405312, 2 , !dbg !298
  %".9" = insertvalue [4 x i64] %".8", i64 18442240474082181120, 3 , !dbg !298
  store i64 0, i64* %"i", !dbg !299
  br label %"for.cond", !dbg !299
for.cond:
  %".12" = load i64, i64* %"i", !dbg !299
  %".13" = icmp slt i64 %".12", 4 , !dbg !299
  br i1 %".13", label %"for.body", label %"for.end", !dbg !299
for.body:
  %".15" = load i64, i64* %"i", !dbg !300
  store [4 x i64] %".9", [4 x i64]* %"d.tmp", !dbg !300
  %".17" = getelementptr [4 x i64], [4 x i64]* %"d.tmp", i32 0, i64 %".15" , !dbg !300
  %".18" = load i64, i64* %".17", !dbg !300
  %".19" = call double @"f64_of__36f560f7"(i64 %".18"), !dbg !300
  %".20" = call double @"abs64__36f560f7"(double %".19"), !dbg !300
  %".21" = call i64 @"f64_bits__36f560f7"(double %".20"), !dbg !300
  %".22" = call i32 @"rt_hex"(i64 %".21"), !dbg !300
  br label %"for.incr", !dbg !300
for.incr:
  %".24" = load i64, i64* %"i", !dbg !300
  %".25" = add i64 %".24", 1, !dbg !300
  store i64 %".25", i64* %"i", !dbg !300
  br label %"for.cond", !dbg !300
for.end:
  %".28" = trunc i64 2147483648 to i32 , !dbg !301
  %".29" = trunc i64 2143289344 to i32 , !dbg !301
  %".30" = trunc i64 2139095040 to i32 , !dbg !301
  %".31" = trunc i64 4286578688 to i32 , !dbg !301
  %".32" = insertvalue [4 x i32] undef, i32 %".28", 0 , !dbg !301
  %".33" = insertvalue [4 x i32] %".32", i32 %".29", 1 , !dbg !301
  %".34" = insertvalue [4 x i32] %".33", i32 %".30", 2 , !dbg !301
  %".35" = insertvalue [4 x i32] %".34", i32 %".31", 3 , !dbg !301
  store i64 0, i64* %"i.1", !dbg !302
  br label %"for.cond.1", !dbg !302
for.cond.1:
  %".38" = load i64, i64* %"i.1", !dbg !302
  %".39" = icmp slt i64 %".38", 4 , !dbg !302
  br i1 %".39", label %"for.body.1", label %"for.end.1", !dbg !302
for.body.1:
  %".41" = load i64, i64* %"i.1", !dbg !303
  store [4 x i32] %".35", [4 x i32]* %"s.tmp", !dbg !303
  %".43" = getelementptr [4 x i32], [4 x i32]* %"s.tmp", i32 0, i64 %".41" , !dbg !303
  %".44" = load i32, i32* %".43", !dbg !303
  %".45" = call float @"f32_of__36f560f7"(i32 %".44"), !dbg !303
  %".46" = call float @"abs32__36f560f7"(float %".45"), !dbg !303
  %".47" = call i64 @"f32_bits__36f560f7"(float %".46"), !dbg !303
  %".48" = call i32 @"rt_hex"(i64 %".47"), !dbg !303
  br label %"for.incr.1", !dbg !303
for.incr.1:
  %".50" = load i64, i64* %"i.1", !dbg !303
  %".51" = add i64 %".50", 1, !dbg !303
  store i64 %".51", i64* %"i.1", !dbg !303
  br label %"for.cond.1", !dbg !303
for.end.1:
  ret i32 0, !dbg !303
}

define i32 @"sat64__36f560f7"(double %"x.arg") alignstack(16) "no-builtins" !dbg !65
{
entry:
  %"x" = alloca double
  store double %"x.arg", double* %"x"
  %".4" = load double, double* %"x", !dbg !304
  %".5" = call i8 @"llvm.fptosi.sat.i8.f64"(double %".4"), !dbg !304
  %".6" = sext i8 %".5" to i64 , !dbg !304
  %".7" = call i32 @"put__36f560f7"(i64 %".6"), !dbg !304
  %".8" = load double, double* %"x", !dbg !305
  %".9" = call i16 @"llvm.fptosi.sat.i16.f64"(double %".8"), !dbg !305
  %".10" = sext i16 %".9" to i64 , !dbg !305
  %".11" = call i32 @"put__36f560f7"(i64 %".10"), !dbg !305
  %".12" = load double, double* %"x", !dbg !306
  %".13" = call i32 @"llvm.fptosi.sat.i32.f64"(double %".12"), !dbg !306
  %".14" = sext i32 %".13" to i64 , !dbg !306
  %".15" = call i32 @"put__36f560f7"(i64 %".14"), !dbg !306
  %".16" = load double, double* %"x", !dbg !307
  %".17" = call i64 @"llvm.fptosi.sat.i64.f64"(double %".16"), !dbg !307
  %".18" = call i32 @"put__36f560f7"(i64 %".17"), !dbg !307
  %".19" = load double, double* %"x", !dbg !308
  %".20" = call i8 @"llvm.fptoui.sat.i8.f64"(double %".19"), !dbg !308
  %".21" = zext i8 %".20" to i64 , !dbg !308
  %".22" = call i32 @"rt_hex"(i64 %".21"), !dbg !308
  %".23" = load double, double* %"x", !dbg !309
  %".24" = call i16 @"llvm.fptoui.sat.i16.f64"(double %".23"), !dbg !309
  %".25" = zext i16 %".24" to i64 , !dbg !309
  %".26" = call i32 @"rt_hex"(i64 %".25"), !dbg !309
  %".27" = load double, double* %"x", !dbg !310
  %".28" = call i32 @"llvm.fptoui.sat.i32.f64"(double %".27"), !dbg !310
  %".29" = zext i32 %".28" to i64 , !dbg !310
  %".30" = call i32 @"rt_hex"(i64 %".29"), !dbg !310
  %".31" = load double, double* %"x", !dbg !311
  %".32" = call i64 @"llvm.fptoui.sat.i64.f64"(double %".31"), !dbg !311
  %".33" = call i32 @"rt_hex"(i64 %".32"), !dbg !311
  ret i32 %".33", !dbg !311
}

define i32 @"sat32__36f560f7"(float %"x.arg") alignstack(16) "no-builtins" !dbg !66
{
entry:
  %"x" = alloca float
  store float %"x.arg", float* %"x"
  %".4" = load float, float* %"x", !dbg !312
  %".5" = call i8 @"llvm.fptosi.sat.i8.f32"(float %".4"), !dbg !312
  %".6" = sext i8 %".5" to i64 , !dbg !312
  %".7" = call i32 @"put__36f560f7"(i64 %".6"), !dbg !312
  %".8" = load float, float* %"x", !dbg !313
  %".9" = call i16 @"llvm.fptosi.sat.i16.f32"(float %".8"), !dbg !313
  %".10" = sext i16 %".9" to i64 , !dbg !313
  %".11" = call i32 @"put__36f560f7"(i64 %".10"), !dbg !313
  %".12" = load float, float* %"x", !dbg !314
  %".13" = call i32 @"llvm.fptosi.sat.i32.f32"(float %".12"), !dbg !314
  %".14" = sext i32 %".13" to i64 , !dbg !314
  %".15" = call i32 @"put__36f560f7"(i64 %".14"), !dbg !314
  %".16" = load float, float* %"x", !dbg !315
  %".17" = call i64 @"llvm.fptosi.sat.i64.f32"(float %".16"), !dbg !315
  %".18" = call i32 @"put__36f560f7"(i64 %".17"), !dbg !315
  %".19" = load float, float* %"x", !dbg !316
  %".20" = call i8 @"llvm.fptoui.sat.i8.f32"(float %".19"), !dbg !316
  %".21" = zext i8 %".20" to i64 , !dbg !316
  %".22" = call i32 @"rt_hex"(i64 %".21"), !dbg !316
  %".23" = load float, float* %"x", !dbg !317
  %".24" = call i16 @"llvm.fptoui.sat.i16.f32"(float %".23"), !dbg !317
  %".25" = zext i16 %".24" to i64 , !dbg !317
  %".26" = call i32 @"rt_hex"(i64 %".25"), !dbg !317
  %".27" = load float, float* %"x", !dbg !318
  %".28" = call i32 @"llvm.fptoui.sat.i32.f32"(float %".27"), !dbg !318
  %".29" = zext i32 %".28" to i64 , !dbg !318
  %".30" = call i32 @"rt_hex"(i64 %".29"), !dbg !318
  %".31" = load float, float* %"x", !dbg !319
  %".32" = call i64 @"llvm.fptoui.sat.i64.f32"(float %".31"), !dbg !319
  %".33" = call i32 @"rt_hex"(i64 %".32"), !dbg !319
  ret i32 %".33", !dbg !319
}

define i32 @"sat_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !67
{
entry:
  %"i" = alloca i64, !dbg !321
  %"i.1" = alloca i64, !dbg !323
  %".2" = getelementptr [27 x i8], [27 x i8]* @".str.29", i64 0, i64 0 , !dbg !320
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !320
  %".4" = insertvalue %"StrView" %".3", i64 26, 1 , !dbg !320
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !320
  store i64 0, i64* %"i", !dbg !321
  br label %"for.cond", !dbg !321
for.cond:
  %".8" = load i64, i64* %"i", !dbg !321
  %".9" = icmp slt i64 %".8", 24 , !dbg !321
  br i1 %".9", label %"for.body", label %"for.end", !dbg !321
for.body:
  %".11" = load i64, i64* %"i", !dbg !321
  %".12" = getelementptr [24 x i64], [24 x i64]* @"SAT_F64", i32 0, i64 %".11" , !dbg !321
  %".13" = load i64, i64* %".12", !dbg !321
  %".14" = call double @"f64_of__36f560f7"(i64 %".13"), !dbg !321
  %".15" = call i32 @"sat64__36f560f7"(double %".14"), !dbg !321
  br label %"for.incr", !dbg !321
for.incr:
  %".17" = load i64, i64* %"i", !dbg !321
  %".18" = add i64 %".17", 1, !dbg !321
  store i64 %".18", i64* %"i", !dbg !321
  br label %"for.cond", !dbg !321
for.end:
  %".21" = getelementptr [27 x i8], [27 x i8]* @".str.30", i64 0, i64 0 , !dbg !322
  %".22" = insertvalue %"StrView" undef, i8* %".21", 0 , !dbg !322
  %".23" = insertvalue %"StrView" %".22", i64 26, 1 , !dbg !322
  %".24" = call i32 @"say__36f560f7"(%"StrView" %".23"), !dbg !322
  store i64 0, i64* %"i.1", !dbg !323
  br label %"for.cond.1", !dbg !323
for.cond.1:
  %".27" = load i64, i64* %"i.1", !dbg !323
  %".28" = icmp slt i64 %".27", 20 , !dbg !323
  br i1 %".28", label %"for.body.1", label %"for.end.1", !dbg !323
for.body.1:
  %".30" = load i64, i64* %"i.1", !dbg !323
  %".31" = getelementptr [20 x i32], [20 x i32]* @"SAT_F32", i32 0, i64 %".30" , !dbg !323
  %".32" = load i32, i32* %".31", !dbg !323
  %".33" = call float @"f32_of__36f560f7"(i32 %".32"), !dbg !323
  %".34" = call i32 @"sat32__36f560f7"(float %".33"), !dbg !323
  br label %"for.incr.1", !dbg !323
for.incr.1:
  %".36" = load i64, i64* %"i.1", !dbg !323
  %".37" = add i64 %".36", 1, !dbg !323
  store i64 %".37", i64* %"i.1", !dbg !323
  br label %"for.cond.1", !dbg !323
for.end.1:
  ret i32 0, !dbg !323
}

define i32 @"main"() alignstack(16) "no-builtins" !dbg !68
{
entry:
  %".2" = call i32 @"overflow_rows__36f560f7"(), !dbg !324
  %".3" = call i32 @"rotate_rows__36f560f7"(), !dbg !325
  %".4" = call i32 @"count_rows__36f560f7"(), !dbg !326
  %".5" = call i32 @"bswap_rows__36f560f7"(), !dbg !327
  %".6" = call i32 @"fabs_rows__36f560f7"(), !dbg !328
  %".7" = call i32 @"sat_rows__36f560f7"(), !dbg !329
  %".8" = getelementptr [10 x i8], [10 x i8]* @".str.31", i64 0, i64 0 , !dbg !330
  %".9" = insertvalue %"StrView" undef, i8* %".8", 0 , !dbg !330
  %".10" = insertvalue %"StrView" %".9", i64 9, 1 , !dbg !330
  %".11" = call i32 @"say__36f560f7"(%"StrView" %".10"), !dbg !330
  %".12" = trunc i64 2147483647 to i32 , !dbg !331
  %".13" = trunc i64 1 to i32 , !dbg !331
  %".14" = call i32 @"sadd32__36f560f7"(i32 %".12", i32 %".13"), !dbg !331
  %".15" = sext i32 %".14" to i64 , !dbg !331
  %".16" = call i32 @"put__36f560f7"(i64 %".15"), !dbg !331
  %".17" = trunc i64 0 to i32 , !dbg !332
  ret i32 %".17", !dbg !332
}

declare {i8, i1} @"llvm.sadd.with.overflow.i8"(i8 %".1", i8 %".2")

@".str.0" = private constant [47 x i8] c"intrin_run.ritz:16:5: integer overflow in `+`\0a\00"
declare {i8, i1} @"llvm.ssub.with.overflow.i8"(i8 %".1", i8 %".2")

@".str.1" = private constant [47 x i8] c"intrin_run.ritz:18:5: integer overflow in `-`\0a\00"
declare {i8, i1} @"llvm.smul.with.overflow.i8"(i8 %".1", i8 %".2")

@".str.2" = private constant [47 x i8] c"intrin_run.ritz:20:5: integer overflow in `*`\0a\00"
declare {i8, i1} @"llvm.uadd.with.overflow.i8"(i8 %".1", i8 %".2")

@".str.3" = private constant [47 x i8] c"intrin_run.ritz:22:5: integer overflow in `+`\0a\00"
declare {i8, i1} @"llvm.usub.with.overflow.i8"(i8 %".1", i8 %".2")

@".str.4" = private constant [47 x i8] c"intrin_run.ritz:24:5: integer overflow in `-`\0a\00"
declare {i8, i1} @"llvm.umul.with.overflow.i8"(i8 %".1", i8 %".2")

@".str.5" = private constant [47 x i8] c"intrin_run.ritz:26:5: integer overflow in `*`\0a\00"
declare {i16, i1} @"llvm.sadd.with.overflow.i16"(i16 %".1", i16 %".2")

@".str.6" = private constant [47 x i8] c"intrin_run.ritz:28:5: integer overflow in `+`\0a\00"
declare {i16, i1} @"llvm.ssub.with.overflow.i16"(i16 %".1", i16 %".2")

@".str.7" = private constant [47 x i8] c"intrin_run.ritz:30:5: integer overflow in `-`\0a\00"
declare {i16, i1} @"llvm.smul.with.overflow.i16"(i16 %".1", i16 %".2")

@".str.8" = private constant [47 x i8] c"intrin_run.ritz:32:5: integer overflow in `*`\0a\00"
declare {i16, i1} @"llvm.uadd.with.overflow.i16"(i16 %".1", i16 %".2")

@".str.9" = private constant [47 x i8] c"intrin_run.ritz:34:5: integer overflow in `+`\0a\00"
declare {i16, i1} @"llvm.usub.with.overflow.i16"(i16 %".1", i16 %".2")

@".str.10" = private constant [47 x i8] c"intrin_run.ritz:36:5: integer overflow in `-`\0a\00"
declare {i16, i1} @"llvm.umul.with.overflow.i16"(i16 %".1", i16 %".2")

@".str.11" = private constant [47 x i8] c"intrin_run.ritz:38:5: integer overflow in `*`\0a\00"
declare {i32, i1} @"llvm.sadd.with.overflow.i32"(i32 %".1", i32 %".2")

@".str.12" = private constant [47 x i8] c"intrin_run.ritz:40:5: integer overflow in `+`\0a\00"
declare {i32, i1} @"llvm.ssub.with.overflow.i32"(i32 %".1", i32 %".2")

@".str.13" = private constant [47 x i8] c"intrin_run.ritz:42:5: integer overflow in `-`\0a\00"
declare {i32, i1} @"llvm.smul.with.overflow.i32"(i32 %".1", i32 %".2")

@".str.14" = private constant [47 x i8] c"intrin_run.ritz:44:5: integer overflow in `*`\0a\00"
declare {i32, i1} @"llvm.uadd.with.overflow.i32"(i32 %".1", i32 %".2")

@".str.15" = private constant [47 x i8] c"intrin_run.ritz:46:5: integer overflow in `+`\0a\00"
declare {i32, i1} @"llvm.usub.with.overflow.i32"(i32 %".1", i32 %".2")

@".str.16" = private constant [47 x i8] c"intrin_run.ritz:48:5: integer overflow in `-`\0a\00"
declare {i32, i1} @"llvm.umul.with.overflow.i32"(i32 %".1", i32 %".2")

@".str.17" = private constant [47 x i8] c"intrin_run.ritz:50:5: integer overflow in `*`\0a\00"
declare {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.18" = private constant [47 x i8] c"intrin_run.ritz:52:5: integer overflow in `+`\0a\00"
declare {i64, i1} @"llvm.ssub.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.19" = private constant [47 x i8] c"intrin_run.ritz:54:5: integer overflow in `-`\0a\00"
declare {i64, i1} @"llvm.smul.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.20" = private constant [47 x i8] c"intrin_run.ritz:56:5: integer overflow in `*`\0a\00"
declare {i64, i1} @"llvm.uadd.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.21" = private constant [47 x i8] c"intrin_run.ritz:58:5: integer overflow in `+`\0a\00"
declare {i64, i1} @"llvm.usub.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.22" = private constant [47 x i8] c"intrin_run.ritz:60:5: integer overflow in `-`\0a\00"
declare {i64, i1} @"llvm.umul.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.23" = private constant [47 x i8] c"intrin_run.ritz:62:5: integer overflow in `*`\0a\00"
@".str.24" = private constant [15 x i8] c"with.overflow\0a\00"
declare i8 @"llvm.fshl.i8"(i8 %".1", i8 %".2", i8 %".3")

declare i8 @"llvm.fshr.i8"(i8 %".1", i8 %".2", i8 %".3")

declare i16 @"llvm.fshl.i16"(i16 %".1", i16 %".2", i16 %".3")

declare i16 @"llvm.fshr.i16"(i16 %".1", i16 %".2", i16 %".3")

declare i32 @"llvm.fshl.i32"(i32 %".1", i32 %".2", i32 %".3")

declare i32 @"llvm.fshr.i32"(i32 %".1", i32 %".2", i32 %".3")

declare i64 @"llvm.fshl.i64"(i64 %".1", i64 %".2", i64 %".3")

declare i64 @"llvm.fshr.i64"(i64 %".1", i64 %".2", i64 %".3")

@".str.25" = private constant [11 x i8] c"fshl/fshr\0a\00"
declare i8 @"llvm.ctlz.i8"(i8 %".1", i1 %".2")

declare i8 @"llvm.cttz.i8"(i8 %".1", i1 %".2")

declare i8 @"llvm.ctpop.i8"(i8 %".1")

declare i16 @"llvm.ctlz.i16"(i16 %".1", i1 %".2")

declare i16 @"llvm.cttz.i16"(i16 %".1", i1 %".2")

declare i16 @"llvm.ctpop.i16"(i16 %".1")

declare i32 @"llvm.ctlz.i32"(i32 %".1", i1 %".2")

declare i32 @"llvm.cttz.i32"(i32 %".1", i1 %".2")

declare i32 @"llvm.ctpop.i32"(i32 %".1")

declare i64 @"llvm.ctlz.i64"(i64 %".1", i1 %".2")

declare i64 @"llvm.cttz.i64"(i64 %".1", i1 %".2")

declare i64 @"llvm.ctpop.i64"(i64 %".1")

@".str.26" = private constant [17 x i8] c"ctlz/cttz/ctpop\0a\00"
declare i16 @"llvm.bswap.i16"(i16 %".1")

declare i32 @"llvm.bswap.i32"(i32 %".1")

declare i64 @"llvm.bswap.i64"(i64 %".1")

@".str.27" = private constant [7 x i8] c"bswap\0a\00"
declare double @"llvm.fabs.f64"(double %".1")

declare float @"llvm.fabs.f32"(float %".1")

@".str.28" = private constant [6 x i8] c"fabs\0a\00"
declare i8 @"llvm.fptosi.sat.i8.f64"(double %".1")

declare i16 @"llvm.fptosi.sat.i16.f64"(double %".1")

declare i32 @"llvm.fptosi.sat.i32.f64"(double %".1")

declare i64 @"llvm.fptosi.sat.i64.f64"(double %".1")

declare i8 @"llvm.fptoui.sat.i8.f64"(double %".1")

declare i16 @"llvm.fptoui.sat.i16.f64"(double %".1")

declare i32 @"llvm.fptoui.sat.i32.f64"(double %".1")

declare i64 @"llvm.fptoui.sat.i64.f64"(double %".1")

declare i8 @"llvm.fptosi.sat.i8.f32"(float %".1")

declare i16 @"llvm.fptosi.sat.i16.f32"(float %".1")

declare i32 @"llvm.fptosi.sat.i32.f32"(float %".1")

declare i64 @"llvm.fptosi.sat.i64.f32"(float %".1")

declare i8 @"llvm.fptoui.sat.i8.f32"(float %".1")

declare i16 @"llvm.fptoui.sat.i16.f32"(float %".1")

declare i32 @"llvm.fptoui.sat.i32.f32"(float %".1")

declare i64 @"llvm.fptoui.sat.i64.f32"(float %".1")

@".str.29" = private constant [27 x i8] c"fptosi.sat/fptoui.sat f64\0a\00"
@".str.30" = private constant [27 x i8] c"fptosi.sat/fptoui.sat f32\0a\00"
@".str.31" = private constant [10 x i8] c"overflow\0a\00"
!llvm.dbg.cu = !{ !1 }
!llvm.module.flags = !{ !5, !6 }
!0 = !DIFile(directory: "projects/rllvm/corpus-src/hosted", filename: "intrin_run.ritz")
!1 = distinct !DICompileUnit(emissionKind: FullDebug, file: !0, isOptimized: false, language: DW_LANG_C, producer: "ritz0 1.0", runtimeVersion: 0)
!2 = !DIBasicType()
!3 = !{  }
!4 = !DISubroutineType(types: !3)
!5 = !{ i32 2, !"Dwarf Version", i32 4 }
!6 = !{ i32 2, !"Debug Info Version", i32 3 }
!7 = !DIExpression()
!8 = !DIBasicType(encoding: DW_ATE_signed, name: "i8", size: 8)
!9 = !DIBasicType(encoding: DW_ATE_signed, name: "i16", size: 16)
!10 = !DIBasicType(encoding: DW_ATE_signed, name: "i32", size: 32)
!11 = !DIBasicType(encoding: DW_ATE_signed, name: "i64", size: 64)
!12 = !DIBasicType(encoding: DW_ATE_unsigned, name: "u8", size: 8)
!13 = !DIBasicType(encoding: DW_ATE_unsigned, name: "u16", size: 16)
!14 = !DIBasicType(encoding: DW_ATE_unsigned, name: "u32", size: 32)
!15 = !DIBasicType(encoding: DW_ATE_unsigned, name: "u64", size: 64)
!16 = !DIBasicType(encoding: DW_ATE_boolean, name: "bool", size: 8)
!17 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 8, name: "say", scopeLine: 8, type: !4, unit: !1)
!18 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 11, name: "put", scopeLine: 11, type: !4, unit: !1)
!19 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 15, name: "sadd8", scopeLine: 15, type: !4, unit: !1)
!20 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 17, name: "ssub8", scopeLine: 17, type: !4, unit: !1)
!21 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 19, name: "smul8", scopeLine: 19, type: !4, unit: !1)
!22 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 21, name: "uadd8", scopeLine: 21, type: !4, unit: !1)
!23 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 23, name: "usub8", scopeLine: 23, type: !4, unit: !1)
!24 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 25, name: "umul8", scopeLine: 25, type: !4, unit: !1)
!25 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 27, name: "sadd16", scopeLine: 27, type: !4, unit: !1)
!26 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 29, name: "ssub16", scopeLine: 29, type: !4, unit: !1)
!27 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 31, name: "smul16", scopeLine: 31, type: !4, unit: !1)
!28 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 33, name: "uadd16", scopeLine: 33, type: !4, unit: !1)
!29 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 35, name: "usub16", scopeLine: 35, type: !4, unit: !1)
!30 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 37, name: "umul16", scopeLine: 37, type: !4, unit: !1)
!31 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 39, name: "sadd32", scopeLine: 39, type: !4, unit: !1)
!32 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 41, name: "ssub32", scopeLine: 41, type: !4, unit: !1)
!33 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 43, name: "smul32", scopeLine: 43, type: !4, unit: !1)
!34 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 45, name: "uadd32", scopeLine: 45, type: !4, unit: !1)
!35 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 47, name: "usub32", scopeLine: 47, type: !4, unit: !1)
!36 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 49, name: "umul32", scopeLine: 49, type: !4, unit: !1)
!37 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 51, name: "sadd64", scopeLine: 51, type: !4, unit: !1)
!38 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 53, name: "ssub64", scopeLine: 53, type: !4, unit: !1)
!39 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 55, name: "smul64", scopeLine: 55, type: !4, unit: !1)
!40 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 57, name: "uadd64", scopeLine: 57, type: !4, unit: !1)
!41 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 59, name: "usub64", scopeLine: 59, type: !4, unit: !1)
!42 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 61, name: "umul64", scopeLine: 61, type: !4, unit: !1)
!43 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 66, name: "overflow_rows", scopeLine: 66, type: !4, unit: !1)
!44 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 104, name: "rot8", scopeLine: 104, type: !4, unit: !1)
!45 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 107, name: "rot16", scopeLine: 107, type: !4, unit: !1)
!46 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 110, name: "rot32", scopeLine: 110, type: !4, unit: !1)
!47 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 113, name: "rot64", scopeLine: 113, type: !4, unit: !1)
!48 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 117, name: "rotate_rows", scopeLine: 117, type: !4, unit: !1)
!49 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 134, name: "bits8", scopeLine: 134, type: !4, unit: !1)
!50 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 138, name: "bits16", scopeLine: 138, type: !4, unit: !1)
!51 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 142, name: "bits32", scopeLine: 142, type: !4, unit: !1)
!52 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 146, name: "bits64", scopeLine: 146, type: !4, unit: !1)
!53 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 151, name: "count_rows", scopeLine: 151, type: !4, unit: !1)
!54 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 166, name: "swap16", scopeLine: 166, type: !4, unit: !1)
!55 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 168, name: "swap32", scopeLine: 168, type: !4, unit: !1)
!56 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 170, name: "swap64", scopeLine: 170, type: !4, unit: !1)
!57 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 173, name: "bswap_rows", scopeLine: 173, type: !4, unit: !1)
!58 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 180, name: "f64_of", scopeLine: 180, type: !4, unit: !1)
!59 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 184, name: "f64_bits", scopeLine: 184, type: !4, unit: !1)
!60 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 188, name: "f32_of", scopeLine: 188, type: !4, unit: !1)
!61 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 192, name: "f32_bits", scopeLine: 192, type: !4, unit: !1)
!62 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 197, name: "abs64", scopeLine: 197, type: !4, unit: !1)
!63 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 199, name: "abs32", scopeLine: 199, type: !4, unit: !1)
!64 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 202, name: "fabs_rows", scopeLine: 202, type: !4, unit: !1)
!65 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 214, name: "sat64", scopeLine: 214, type: !4, unit: !1)
!66 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 223, name: "sat32", scopeLine: 223, type: !4, unit: !1)
!67 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 238, name: "sat_rows", scopeLine: 238, type: !4, unit: !1)
!68 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 246, name: "main", scopeLine: 246, type: !4, unit: !1)
!69 = !DILocation(column: 5, line: 9, scope: !17)
!70 = !DILocalVariable(file: !0, line: 11, name: "v", scope: !18, type: !11)
!71 = !DILocation(column: 1, line: 11, scope: !18)
!72 = !DILocation(column: 5, line: 12, scope: !18)
!73 = !DILocalVariable(file: !0, line: 15, name: "a", scope: !19, type: !8)
!74 = !DILocation(column: 1, line: 15, scope: !19)
!75 = !DILocalVariable(file: !0, line: 15, name: "b", scope: !19, type: !8)
!76 = !DILocation(column: 5, line: 16, scope: !19)
!77 = !DILocalVariable(file: !0, line: 17, name: "a", scope: !20, type: !8)
!78 = !DILocation(column: 1, line: 17, scope: !20)
!79 = !DILocalVariable(file: !0, line: 17, name: "b", scope: !20, type: !8)
!80 = !DILocation(column: 5, line: 18, scope: !20)
!81 = !DILocalVariable(file: !0, line: 19, name: "a", scope: !21, type: !8)
!82 = !DILocation(column: 1, line: 19, scope: !21)
!83 = !DILocalVariable(file: !0, line: 19, name: "b", scope: !21, type: !8)
!84 = !DILocation(column: 5, line: 20, scope: !21)
!85 = !DILocalVariable(file: !0, line: 21, name: "a", scope: !22, type: !12)
!86 = !DILocation(column: 1, line: 21, scope: !22)
!87 = !DILocalVariable(file: !0, line: 21, name: "b", scope: !22, type: !12)
!88 = !DILocation(column: 5, line: 22, scope: !22)
!89 = !DILocalVariable(file: !0, line: 23, name: "a", scope: !23, type: !12)
!90 = !DILocation(column: 1, line: 23, scope: !23)
!91 = !DILocalVariable(file: !0, line: 23, name: "b", scope: !23, type: !12)
!92 = !DILocation(column: 5, line: 24, scope: !23)
!93 = !DILocalVariable(file: !0, line: 25, name: "a", scope: !24, type: !12)
!94 = !DILocation(column: 1, line: 25, scope: !24)
!95 = !DILocalVariable(file: !0, line: 25, name: "b", scope: !24, type: !12)
!96 = !DILocation(column: 5, line: 26, scope: !24)
!97 = !DILocalVariable(file: !0, line: 27, name: "a", scope: !25, type: !9)
!98 = !DILocation(column: 1, line: 27, scope: !25)
!99 = !DILocalVariable(file: !0, line: 27, name: "b", scope: !25, type: !9)
!100 = !DILocation(column: 5, line: 28, scope: !25)
!101 = !DILocalVariable(file: !0, line: 29, name: "a", scope: !26, type: !9)
!102 = !DILocation(column: 1, line: 29, scope: !26)
!103 = !DILocalVariable(file: !0, line: 29, name: "b", scope: !26, type: !9)
!104 = !DILocation(column: 5, line: 30, scope: !26)
!105 = !DILocalVariable(file: !0, line: 31, name: "a", scope: !27, type: !9)
!106 = !DILocation(column: 1, line: 31, scope: !27)
!107 = !DILocalVariable(file: !0, line: 31, name: "b", scope: !27, type: !9)
!108 = !DILocation(column: 5, line: 32, scope: !27)
!109 = !DILocalVariable(file: !0, line: 33, name: "a", scope: !28, type: !13)
!110 = !DILocation(column: 1, line: 33, scope: !28)
!111 = !DILocalVariable(file: !0, line: 33, name: "b", scope: !28, type: !13)
!112 = !DILocation(column: 5, line: 34, scope: !28)
!113 = !DILocalVariable(file: !0, line: 35, name: "a", scope: !29, type: !13)
!114 = !DILocation(column: 1, line: 35, scope: !29)
!115 = !DILocalVariable(file: !0, line: 35, name: "b", scope: !29, type: !13)
!116 = !DILocation(column: 5, line: 36, scope: !29)
!117 = !DILocalVariable(file: !0, line: 37, name: "a", scope: !30, type: !13)
!118 = !DILocation(column: 1, line: 37, scope: !30)
!119 = !DILocalVariable(file: !0, line: 37, name: "b", scope: !30, type: !13)
!120 = !DILocation(column: 5, line: 38, scope: !30)
!121 = !DILocalVariable(file: !0, line: 39, name: "a", scope: !31, type: !10)
!122 = !DILocation(column: 1, line: 39, scope: !31)
!123 = !DILocalVariable(file: !0, line: 39, name: "b", scope: !31, type: !10)
!124 = !DILocation(column: 5, line: 40, scope: !31)
!125 = !DILocalVariable(file: !0, line: 41, name: "a", scope: !32, type: !10)
!126 = !DILocation(column: 1, line: 41, scope: !32)
!127 = !DILocalVariable(file: !0, line: 41, name: "b", scope: !32, type: !10)
!128 = !DILocation(column: 5, line: 42, scope: !32)
!129 = !DILocalVariable(file: !0, line: 43, name: "a", scope: !33, type: !10)
!130 = !DILocation(column: 1, line: 43, scope: !33)
!131 = !DILocalVariable(file: !0, line: 43, name: "b", scope: !33, type: !10)
!132 = !DILocation(column: 5, line: 44, scope: !33)
!133 = !DILocalVariable(file: !0, line: 45, name: "a", scope: !34, type: !14)
!134 = !DILocation(column: 1, line: 45, scope: !34)
!135 = !DILocalVariable(file: !0, line: 45, name: "b", scope: !34, type: !14)
!136 = !DILocation(column: 5, line: 46, scope: !34)
!137 = !DILocalVariable(file: !0, line: 47, name: "a", scope: !35, type: !14)
!138 = !DILocation(column: 1, line: 47, scope: !35)
!139 = !DILocalVariable(file: !0, line: 47, name: "b", scope: !35, type: !14)
!140 = !DILocation(column: 5, line: 48, scope: !35)
!141 = !DILocalVariable(file: !0, line: 49, name: "a", scope: !36, type: !14)
!142 = !DILocation(column: 1, line: 49, scope: !36)
!143 = !DILocalVariable(file: !0, line: 49, name: "b", scope: !36, type: !14)
!144 = !DILocation(column: 5, line: 50, scope: !36)
!145 = !DILocalVariable(file: !0, line: 51, name: "a", scope: !37, type: !11)
!146 = !DILocation(column: 1, line: 51, scope: !37)
!147 = !DILocalVariable(file: !0, line: 51, name: "b", scope: !37, type: !11)
!148 = !DILocation(column: 5, line: 52, scope: !37)
!149 = !DILocalVariable(file: !0, line: 53, name: "a", scope: !38, type: !11)
!150 = !DILocation(column: 1, line: 53, scope: !38)
!151 = !DILocalVariable(file: !0, line: 53, name: "b", scope: !38, type: !11)
!152 = !DILocation(column: 5, line: 54, scope: !38)
!153 = !DILocalVariable(file: !0, line: 55, name: "a", scope: !39, type: !11)
!154 = !DILocation(column: 1, line: 55, scope: !39)
!155 = !DILocalVariable(file: !0, line: 55, name: "b", scope: !39, type: !11)
!156 = !DILocation(column: 5, line: 56, scope: !39)
!157 = !DILocalVariable(file: !0, line: 57, name: "a", scope: !40, type: !15)
!158 = !DILocation(column: 1, line: 57, scope: !40)
!159 = !DILocalVariable(file: !0, line: 57, name: "b", scope: !40, type: !15)
!160 = !DILocation(column: 5, line: 58, scope: !40)
!161 = !DILocalVariable(file: !0, line: 59, name: "a", scope: !41, type: !15)
!162 = !DILocation(column: 1, line: 59, scope: !41)
!163 = !DILocalVariable(file: !0, line: 59, name: "b", scope: !41, type: !15)
!164 = !DILocation(column: 5, line: 60, scope: !41)
!165 = !DILocalVariable(file: !0, line: 61, name: "a", scope: !42, type: !15)
!166 = !DILocation(column: 1, line: 61, scope: !42)
!167 = !DILocalVariable(file: !0, line: 61, name: "b", scope: !42, type: !15)
!168 = !DILocation(column: 5, line: 62, scope: !42)
!169 = !DILocation(column: 5, line: 67, scope: !43)
!170 = !DILocation(column: 5, line: 68, scope: !43)
!171 = !DILocation(column: 5, line: 69, scope: !43)
!172 = !DILocation(column: 5, line: 70, scope: !43)
!173 = !DILocation(column: 5, line: 71, scope: !43)
!174 = !DILocation(column: 5, line: 72, scope: !43)
!175 = !DILocation(column: 5, line: 73, scope: !43)
!176 = !DILocation(column: 5, line: 74, scope: !43)
!177 = !DILocation(column: 5, line: 75, scope: !43)
!178 = !DILocation(column: 5, line: 76, scope: !43)
!179 = !DILocation(column: 5, line: 77, scope: !43)
!180 = !DILocation(column: 5, line: 78, scope: !43)
!181 = !DILocation(column: 5, line: 79, scope: !43)
!182 = !DILocation(column: 5, line: 80, scope: !43)
!183 = !DILocation(column: 5, line: 81, scope: !43)
!184 = !DILocation(column: 5, line: 82, scope: !43)
!185 = !DILocation(column: 5, line: 83, scope: !43)
!186 = !DILocation(column: 5, line: 84, scope: !43)
!187 = !DILocation(column: 5, line: 85, scope: !43)
!188 = !DILocation(column: 5, line: 86, scope: !43)
!189 = !DILocation(column: 5, line: 87, scope: !43)
!190 = !DILocation(column: 5, line: 88, scope: !43)
!191 = !DILocation(column: 5, line: 89, scope: !43)
!192 = !DILocation(column: 5, line: 90, scope: !43)
!193 = !DILocation(column: 5, line: 91, scope: !43)
!194 = !DILocation(column: 5, line: 92, scope: !43)
!195 = !DILocation(column: 5, line: 93, scope: !43)
!196 = !DILocation(column: 5, line: 94, scope: !43)
!197 = !DILocation(column: 5, line: 95, scope: !43)
!198 = !DILocation(column: 5, line: 96, scope: !43)
!199 = !DILocation(column: 5, line: 97, scope: !43)
!200 = !DILocation(column: 5, line: 98, scope: !43)
!201 = !DILocation(column: 5, line: 99, scope: !43)
!202 = !DILocation(column: 5, line: 100, scope: !43)
!203 = !DILocation(column: 5, line: 101, scope: !43)
!204 = !DILocalVariable(file: !0, line: 104, name: "x", scope: !44, type: !12)
!205 = !DILocation(column: 1, line: 104, scope: !44)
!206 = !DILocalVariable(file: !0, line: 104, name: "n", scope: !44, type: !12)
!207 = !DILocation(column: 5, line: 105, scope: !44)
!208 = !DILocation(column: 5, line: 106, scope: !44)
!209 = !DILocalVariable(file: !0, line: 107, name: "x", scope: !45, type: !13)
!210 = !DILocation(column: 1, line: 107, scope: !45)
!211 = !DILocalVariable(file: !0, line: 107, name: "n", scope: !45, type: !13)
!212 = !DILocation(column: 5, line: 108, scope: !45)
!213 = !DILocation(column: 5, line: 109, scope: !45)
!214 = !DILocalVariable(file: !0, line: 110, name: "x", scope: !46, type: !14)
!215 = !DILocation(column: 1, line: 110, scope: !46)
!216 = !DILocalVariable(file: !0, line: 110, name: "n", scope: !46, type: !14)
!217 = !DILocation(column: 5, line: 111, scope: !46)
!218 = !DILocation(column: 5, line: 112, scope: !46)
!219 = !DILocalVariable(file: !0, line: 113, name: "x", scope: !47, type: !15)
!220 = !DILocation(column: 1, line: 113, scope: !47)
!221 = !DILocalVariable(file: !0, line: 113, name: "n", scope: !47, type: !15)
!222 = !DILocation(column: 5, line: 114, scope: !47)
!223 = !DILocation(column: 5, line: 115, scope: !47)
!224 = !DILocation(column: 5, line: 118, scope: !48)
!225 = !DILocation(column: 5, line: 119, scope: !48)
!226 = !DILocation(column: 5, line: 120, scope: !48)
!227 = !DILocation(column: 5, line: 122, scope: !48)
!228 = !DILocation(column: 5, line: 123, scope: !48)
!229 = !DILocation(column: 5, line: 125, scope: !48)
!230 = !DILocation(column: 5, line: 126, scope: !48)
!231 = !DILocation(column: 5, line: 128, scope: !48)
!232 = !DILocation(column: 5, line: 129, scope: !48)
!233 = !DILocalVariable(file: !0, line: 134, name: "x", scope: !49, type: !12)
!234 = !DILocation(column: 1, line: 134, scope: !49)
!235 = !DILocation(column: 5, line: 135, scope: !49)
!236 = !DILocation(column: 5, line: 136, scope: !49)
!237 = !DILocation(column: 5, line: 137, scope: !49)
!238 = !DILocalVariable(file: !0, line: 138, name: "x", scope: !50, type: !13)
!239 = !DILocation(column: 1, line: 138, scope: !50)
!240 = !DILocation(column: 5, line: 139, scope: !50)
!241 = !DILocation(column: 5, line: 140, scope: !50)
!242 = !DILocation(column: 5, line: 141, scope: !50)
!243 = !DILocalVariable(file: !0, line: 142, name: "x", scope: !51, type: !14)
!244 = !DILocation(column: 1, line: 142, scope: !51)
!245 = !DILocation(column: 5, line: 143, scope: !51)
!246 = !DILocation(column: 5, line: 144, scope: !51)
!247 = !DILocation(column: 5, line: 145, scope: !51)
!248 = !DILocalVariable(file: !0, line: 146, name: "x", scope: !52, type: !15)
!249 = !DILocation(column: 1, line: 146, scope: !52)
!250 = !DILocation(column: 5, line: 147, scope: !52)
!251 = !DILocation(column: 5, line: 148, scope: !52)
!252 = !DILocation(column: 5, line: 149, scope: !52)
!253 = !DILocation(column: 5, line: 152, scope: !53)
!254 = !DILocation(column: 5, line: 153, scope: !53)
!255 = !DILocation(column: 5, line: 154, scope: !53)
!256 = !DILocation(column: 5, line: 156, scope: !53)
!257 = !DILocation(column: 5, line: 157, scope: !53)
!258 = !DILocation(column: 5, line: 159, scope: !53)
!259 = !DILocation(column: 5, line: 160, scope: !53)
!260 = !DILocation(column: 5, line: 162, scope: !53)
!261 = !DILocation(column: 5, line: 163, scope: !53)
!262 = !DILocalVariable(file: !0, line: 166, name: "x", scope: !54, type: !13)
!263 = !DILocation(column: 1, line: 166, scope: !54)
!264 = !DILocation(column: 5, line: 167, scope: !54)
!265 = !DILocalVariable(file: !0, line: 168, name: "x", scope: !55, type: !14)
!266 = !DILocation(column: 1, line: 168, scope: !55)
!267 = !DILocation(column: 5, line: 169, scope: !55)
!268 = !DILocalVariable(file: !0, line: 170, name: "x", scope: !56, type: !15)
!269 = !DILocation(column: 1, line: 170, scope: !56)
!270 = !DILocation(column: 5, line: 171, scope: !56)
!271 = !DILocation(column: 5, line: 174, scope: !57)
!272 = !DILocation(column: 5, line: 175, scope: !57)
!273 = !DILocation(column: 5, line: 176, scope: !57)
!274 = !DILocation(column: 5, line: 177, scope: !57)
!275 = !DILocalVariable(file: !0, line: 180, name: "bits", scope: !58, type: !15)
!276 = !DILocation(column: 1, line: 180, scope: !58)
!277 = !DILocation(column: 5, line: 181, scope: !58)
!278 = !DILocalVariable(file: !0, line: 181, name: "b", scope: !58, type: !15)
!279 = !DILocation(column: 1, line: 181, scope: !58)
!280 = !DILocation(column: 5, line: 182, scope: !58)
!281 = !DILocation(column: 5, line: 183, scope: !58)
!282 = !DILocation(column: 5, line: 185, scope: !59)
!283 = !DILocation(column: 5, line: 186, scope: !59)
!284 = !DILocation(column: 5, line: 187, scope: !59)
!285 = !DILocalVariable(file: !0, line: 188, name: "bits", scope: !60, type: !14)
!286 = !DILocation(column: 1, line: 188, scope: !60)
!287 = !DILocation(column: 5, line: 189, scope: !60)
!288 = !DILocalVariable(file: !0, line: 189, name: "b", scope: !60, type: !14)
!289 = !DILocation(column: 1, line: 189, scope: !60)
!290 = !DILocation(column: 5, line: 190, scope: !60)
!291 = !DILocation(column: 5, line: 191, scope: !60)
!292 = !DILocation(column: 5, line: 193, scope: !61)
!293 = !DILocation(column: 5, line: 194, scope: !61)
!294 = !DILocation(column: 6, line: 195, scope: !61)
!295 = !DILocation(column: 5, line: 198, scope: !62)
!296 = !DILocation(column: 5, line: 200, scope: !63)
!297 = !DILocation(column: 5, line: 203, scope: !64)
!298 = !DILocation(column: 5, line: 204, scope: !64)
!299 = !DILocation(column: 5, line: 205, scope: !64)
!300 = !DILocation(column: 9, line: 206, scope: !64)
!301 = !DILocation(column: 5, line: 208, scope: !64)
!302 = !DILocation(column: 5, line: 209, scope: !64)
!303 = !DILocation(column: 9, line: 210, scope: !64)
!304 = !DILocation(column: 5, line: 215, scope: !65)
!305 = !DILocation(column: 5, line: 216, scope: !65)
!306 = !DILocation(column: 5, line: 217, scope: !65)
!307 = !DILocation(column: 5, line: 218, scope: !65)
!308 = !DILocation(column: 5, line: 219, scope: !65)
!309 = !DILocation(column: 5, line: 220, scope: !65)
!310 = !DILocation(column: 5, line: 221, scope: !65)
!311 = !DILocation(column: 5, line: 222, scope: !65)
!312 = !DILocation(column: 5, line: 224, scope: !66)
!313 = !DILocation(column: 5, line: 225, scope: !66)
!314 = !DILocation(column: 5, line: 226, scope: !66)
!315 = !DILocation(column: 5, line: 227, scope: !66)
!316 = !DILocation(column: 5, line: 228, scope: !66)
!317 = !DILocation(column: 5, line: 229, scope: !66)
!318 = !DILocation(column: 5, line: 230, scope: !66)
!319 = !DILocation(column: 5, line: 231, scope: !66)
!320 = !DILocation(column: 5, line: 239, scope: !67)
!321 = !DILocation(column: 5, line: 240, scope: !67)
!322 = !DILocation(column: 5, line: 242, scope: !67)
!323 = !DILocation(column: 5, line: 243, scope: !67)
!324 = !DILocation(column: 5, line: 247, scope: !68)
!325 = !DILocation(column: 5, line: 248, scope: !68)
!326 = !DILocation(column: 5, line: 249, scope: !68)
!327 = !DILocation(column: 5, line: 250, scope: !68)
!328 = !DILocation(column: 5, line: 251, scope: !68)
!329 = !DILocation(column: 5, line: 252, scope: !68)
!330 = !DILocation(column: 5, line: 253, scope: !68)
!331 = !DILocation(column: 5, line: 254, scope: !68)
!332 = !DILocation(column: 5, line: 255, scope: !68)