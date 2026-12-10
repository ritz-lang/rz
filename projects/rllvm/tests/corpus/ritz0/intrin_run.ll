; Ritz compiled module
; ModuleID = "ritz_module_1"
target triple = "x86_64-unknown-linux-gnu"
target datalayout = ""

%"StrView" = type {i8*, i64}
declare void @"llvm.dbg.declare"(metadata %".1", metadata %".2", metadata %".3")

declare external i64 @"rt_write"(i8* %".1", i64 %".2") "no-builtins"

declare external i32 @"rt_hex"(i64 %".1") "no-builtins"

@"ROUND_F64" = internal constant [12 x i64] [i64 0, i64 -9223372036854775808, i64 4600877379321698714, i64 -4622494657533077094, i64 4602678819172646912, i64 -4620693217682128896, i64 -4613937818241073152, i64 4612811918334230528, i64 -4382002437431492609, i64 9218868437227405312, i64 -4503599627370496, i64 -2251799813685248]
@"ROUND_F32" = internal constant [12 x i32] [i32 0, i32 -2147483648, i32 1053609165, i32 -1093874483, i32 1056964608, i32 -1090519040, i32 -1077936128, i32 1075838976, i32 -889192449, i32 2139095040, i32 -8388608, i32 -4194304]
@"SAT_F64" = internal constant [24 x i64] [i64 9221120237041090560, i64 9218868437227405312, i64 -4503599627370496, i64 -9223372036854775808, i64 -4584664420663164928, i64 -4584664420663164927, i64 4638637247447433216, i64 4638637247447433217, i64 -4548635623644200960, i64 -4548635623644200959, i64 4674736138332667904, i64 4674736138332667905, i64 -4476578029606273024, i64 -4476578029606273023, i64 4746794007244308480, i64 4746794007244308481, i64 -4332462841530417152, i64 -4332462841530417151, i64 4890909195324358656, i64 4890909195324358655, i64 4643176031446892544, i64 4679239875398991872, i64 4751297606873776128, i64 4895412794951729152]
@"SAT_F32" = internal constant [20 x i32] [i32 2143289344, i32 2139095040, i32 -8388608, i32 -2147483648, i32 -1023410176, i32 -1023410175, i32 1123942400, i32 1123942401, i32 -956301312, i32 -956301311, i32 1191181824, i32 1191181825, i32 -822083584, i32 -822083583, i32 1325400064, i32 1325400063, i32 1132396544, i32 1199570688, i32 1333788672, i32 1602224128]
define i32 @"say__36f560f7"(%"StrView" %"s.arg") alignstack(16) "no-builtins" !dbg !17
{
entry:
  %"s" = alloca %"StrView"
  store %"StrView" %"s.arg", %"StrView"* %"s"
  %".4" = getelementptr %"StrView", %"StrView"* %"s", i32 0, i32 0 , !dbg !72
  %".5" = load i8*, i8** %".4", !dbg !72
  %".6" = getelementptr %"StrView", %"StrView"* %"s", i32 0, i32 1 , !dbg !72
  %".7" = load i64, i64* %".6", !dbg !72
  %".8" = call i64 @"rt_write"(i8* %".5", i64 %".7"), !dbg !72
  %".9" = trunc i64 %".8" to i32 , !dbg !72
  ret i32 %".9", !dbg !72
}

define i32 @"put__36f560f7"(i64 %"v.arg") alignstack(16) "no-builtins" !dbg !18
{
entry:
  %"v" = alloca i64
  store i64 %"v.arg", i64* %"v"
  call void @"llvm.dbg.declare"(metadata i64* %"v", metadata !73, metadata !7), !dbg !74
  %".5" = load i64, i64* %"v", !dbg !75
  %".6" = call i32 @"rt_hex"(i64 %".5"), !dbg !75
  ret i32 %".6", !dbg !75
}

define i8 @"sadd8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !19
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !76, metadata !7), !dbg !77
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !78, metadata !7), !dbg !77
  %".8" = load i8, i8* %"a", !dbg !79
  %".9" = load i8, i8* %"b", !dbg !79
  %".10" = call {i8, i1} @"llvm.sadd.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !79
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !79
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !79
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !79
arith.ok:
  ret i8 %".11", !dbg !79
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.0", i64 0, i64 0 , !dbg !79
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !79
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !79
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !79
  unreachable
}

define i8 @"ssub8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !20
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !80, metadata !7), !dbg !81
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !82, metadata !7), !dbg !81
  %".8" = load i8, i8* %"a", !dbg !83
  %".9" = load i8, i8* %"b", !dbg !83
  %".10" = call {i8, i1} @"llvm.ssub.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !83
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !83
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !83
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !83
arith.ok:
  ret i8 %".11", !dbg !83
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.1", i64 0, i64 0 , !dbg !83
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !83
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !83
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !83
  unreachable
}

define i8 @"smul8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !21
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !84, metadata !7), !dbg !85
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !86, metadata !7), !dbg !85
  %".8" = load i8, i8* %"a", !dbg !87
  %".9" = load i8, i8* %"b", !dbg !87
  %".10" = call {i8, i1} @"llvm.smul.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !87
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !87
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !87
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !87
arith.ok:
  ret i8 %".11", !dbg !87
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.2", i64 0, i64 0 , !dbg !87
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !87
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !87
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !87
  unreachable
}

define i8 @"uadd8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !22
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !88, metadata !7), !dbg !89
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !90, metadata !7), !dbg !89
  %".8" = load i8, i8* %"a", !dbg !91
  %".9" = load i8, i8* %"b", !dbg !91
  %".10" = call {i8, i1} @"llvm.uadd.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !91
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !91
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !91
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !91
arith.ok:
  ret i8 %".11", !dbg !91
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.3", i64 0, i64 0 , !dbg !91
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !91
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !91
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !91
  unreachable
}

define i8 @"usub8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !23
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !92, metadata !7), !dbg !93
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !94, metadata !7), !dbg !93
  %".8" = load i8, i8* %"a", !dbg !95
  %".9" = load i8, i8* %"b", !dbg !95
  %".10" = call {i8, i1} @"llvm.usub.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !95
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !95
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !95
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !95
arith.ok:
  ret i8 %".11", !dbg !95
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.4", i64 0, i64 0 , !dbg !95
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !95
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !95
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !95
  unreachable
}

define i8 @"umul8__36f560f7"(i8 %"a.arg", i8 %"b.arg") alignstack(16) "no-builtins" !dbg !24
{
entry:
  %"a" = alloca i8
  store i8 %"a.arg", i8* %"a"
  call void @"llvm.dbg.declare"(metadata i8* %"a", metadata !96, metadata !7), !dbg !97
  %"b" = alloca i8
  store i8 %"b.arg", i8* %"b"
  call void @"llvm.dbg.declare"(metadata i8* %"b", metadata !98, metadata !7), !dbg !97
  %".8" = load i8, i8* %"a", !dbg !99
  %".9" = load i8, i8* %"b", !dbg !99
  %".10" = call {i8, i1} @"llvm.umul.with.overflow.i8"(i8 %".8", i8 %".9"), !dbg !99
  %".11" = extractvalue {i8, i1} %".10", 0 , !dbg !99
  %".12" = extractvalue {i8, i1} %".10", 1 , !dbg !99
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !99
arith.ok:
  ret i8 %".11", !dbg !99
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.5", i64 0, i64 0 , !dbg !99
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !99
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !99
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !99
  unreachable
}

define i16 @"sadd16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !25
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !100, metadata !7), !dbg !101
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !102, metadata !7), !dbg !101
  %".8" = load i16, i16* %"a", !dbg !103
  %".9" = load i16, i16* %"b", !dbg !103
  %".10" = call {i16, i1} @"llvm.sadd.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !103
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !103
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !103
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !103
arith.ok:
  ret i16 %".11", !dbg !103
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.6", i64 0, i64 0 , !dbg !103
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !103
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !103
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !103
  unreachable
}

define i16 @"ssub16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !26
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !104, metadata !7), !dbg !105
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !106, metadata !7), !dbg !105
  %".8" = load i16, i16* %"a", !dbg !107
  %".9" = load i16, i16* %"b", !dbg !107
  %".10" = call {i16, i1} @"llvm.ssub.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !107
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !107
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !107
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !107
arith.ok:
  ret i16 %".11", !dbg !107
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.7", i64 0, i64 0 , !dbg !107
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !107
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !107
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !107
  unreachable
}

define i16 @"smul16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !27
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !108, metadata !7), !dbg !109
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !110, metadata !7), !dbg !109
  %".8" = load i16, i16* %"a", !dbg !111
  %".9" = load i16, i16* %"b", !dbg !111
  %".10" = call {i16, i1} @"llvm.smul.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !111
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !111
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !111
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !111
arith.ok:
  ret i16 %".11", !dbg !111
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.8", i64 0, i64 0 , !dbg !111
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !111
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !111
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !111
  unreachable
}

define i16 @"uadd16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !28
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !112, metadata !7), !dbg !113
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !114, metadata !7), !dbg !113
  %".8" = load i16, i16* %"a", !dbg !115
  %".9" = load i16, i16* %"b", !dbg !115
  %".10" = call {i16, i1} @"llvm.uadd.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !115
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !115
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !115
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !115
arith.ok:
  ret i16 %".11", !dbg !115
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.9", i64 0, i64 0 , !dbg !115
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !115
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !115
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !115
  unreachable
}

define i16 @"usub16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !29
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !116, metadata !7), !dbg !117
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !118, metadata !7), !dbg !117
  %".8" = load i16, i16* %"a", !dbg !119
  %".9" = load i16, i16* %"b", !dbg !119
  %".10" = call {i16, i1} @"llvm.usub.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !119
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !119
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !119
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !119
arith.ok:
  ret i16 %".11", !dbg !119
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.10", i64 0, i64 0 , !dbg !119
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !119
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !119
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !119
  unreachable
}

define i16 @"umul16__36f560f7"(i16 %"a.arg", i16 %"b.arg") alignstack(16) "no-builtins" !dbg !30
{
entry:
  %"a" = alloca i16
  store i16 %"a.arg", i16* %"a"
  call void @"llvm.dbg.declare"(metadata i16* %"a", metadata !120, metadata !7), !dbg !121
  %"b" = alloca i16
  store i16 %"b.arg", i16* %"b"
  call void @"llvm.dbg.declare"(metadata i16* %"b", metadata !122, metadata !7), !dbg !121
  %".8" = load i16, i16* %"a", !dbg !123
  %".9" = load i16, i16* %"b", !dbg !123
  %".10" = call {i16, i1} @"llvm.umul.with.overflow.i16"(i16 %".8", i16 %".9"), !dbg !123
  %".11" = extractvalue {i16, i1} %".10", 0 , !dbg !123
  %".12" = extractvalue {i16, i1} %".10", 1 , !dbg !123
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !123
arith.ok:
  ret i16 %".11", !dbg !123
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.11", i64 0, i64 0 , !dbg !123
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !123
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !123
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !123
  unreachable
}

define i32 @"sadd32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !31
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !124, metadata !7), !dbg !125
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !126, metadata !7), !dbg !125
  %".8" = load i32, i32* %"a", !dbg !127
  %".9" = load i32, i32* %"b", !dbg !127
  %".10" = call {i32, i1} @"llvm.sadd.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !127
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !127
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !127
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !127
arith.ok:
  ret i32 %".11", !dbg !127
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.12", i64 0, i64 0 , !dbg !127
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !127
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !127
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !127
  unreachable
}

define i32 @"ssub32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !32
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !128, metadata !7), !dbg !129
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !130, metadata !7), !dbg !129
  %".8" = load i32, i32* %"a", !dbg !131
  %".9" = load i32, i32* %"b", !dbg !131
  %".10" = call {i32, i1} @"llvm.ssub.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !131
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !131
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !131
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !131
arith.ok:
  ret i32 %".11", !dbg !131
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.13", i64 0, i64 0 , !dbg !131
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !131
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !131
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !131
  unreachable
}

define i32 @"smul32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !33
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !132, metadata !7), !dbg !133
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !134, metadata !7), !dbg !133
  %".8" = load i32, i32* %"a", !dbg !135
  %".9" = load i32, i32* %"b", !dbg !135
  %".10" = call {i32, i1} @"llvm.smul.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !135
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !135
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !135
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !135
arith.ok:
  ret i32 %".11", !dbg !135
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.14", i64 0, i64 0 , !dbg !135
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !135
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !135
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !135
  unreachable
}

define i32 @"uadd32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !34
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !136, metadata !7), !dbg !137
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !138, metadata !7), !dbg !137
  %".8" = load i32, i32* %"a", !dbg !139
  %".9" = load i32, i32* %"b", !dbg !139
  %".10" = call {i32, i1} @"llvm.uadd.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !139
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !139
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !139
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !139
arith.ok:
  ret i32 %".11", !dbg !139
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.15", i64 0, i64 0 , !dbg !139
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !139
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !139
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !139
  unreachable
}

define i32 @"usub32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !35
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !140, metadata !7), !dbg !141
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !142, metadata !7), !dbg !141
  %".8" = load i32, i32* %"a", !dbg !143
  %".9" = load i32, i32* %"b", !dbg !143
  %".10" = call {i32, i1} @"llvm.usub.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !143
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !143
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !143
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !143
arith.ok:
  ret i32 %".11", !dbg !143
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.16", i64 0, i64 0 , !dbg !143
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !143
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !143
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !143
  unreachable
}

define i32 @"umul32__36f560f7"(i32 %"a.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !36
{
entry:
  %"a" = alloca i32
  store i32 %"a.arg", i32* %"a"
  call void @"llvm.dbg.declare"(metadata i32* %"a", metadata !144, metadata !7), !dbg !145
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !146, metadata !7), !dbg !145
  %".8" = load i32, i32* %"a", !dbg !147
  %".9" = load i32, i32* %"b", !dbg !147
  %".10" = call {i32, i1} @"llvm.umul.with.overflow.i32"(i32 %".8", i32 %".9"), !dbg !147
  %".11" = extractvalue {i32, i1} %".10", 0 , !dbg !147
  %".12" = extractvalue {i32, i1} %".10", 1 , !dbg !147
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !147
arith.ok:
  ret i32 %".11", !dbg !147
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.17", i64 0, i64 0 , !dbg !147
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !147
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !147
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !147
  unreachable
}

define i64 @"sadd64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !37
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !148, metadata !7), !dbg !149
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !150, metadata !7), !dbg !149
  %".8" = load i64, i64* %"a", !dbg !151
  %".9" = load i64, i64* %"b", !dbg !151
  %".10" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !151
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !151
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !151
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !151
arith.ok:
  ret i64 %".11", !dbg !151
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.18", i64 0, i64 0 , !dbg !151
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !151
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !151
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !151
  unreachable
}

define i64 @"ssub64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !38
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !152, metadata !7), !dbg !153
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !154, metadata !7), !dbg !153
  %".8" = load i64, i64* %"a", !dbg !155
  %".9" = load i64, i64* %"b", !dbg !155
  %".10" = call {i64, i1} @"llvm.ssub.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !155
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !155
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !155
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !155
arith.ok:
  ret i64 %".11", !dbg !155
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.19", i64 0, i64 0 , !dbg !155
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !155
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !155
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !155
  unreachable
}

define i64 @"smul64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !39
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !156, metadata !7), !dbg !157
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !158, metadata !7), !dbg !157
  %".8" = load i64, i64* %"a", !dbg !159
  %".9" = load i64, i64* %"b", !dbg !159
  %".10" = call {i64, i1} @"llvm.smul.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !159
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !159
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !159
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !159
arith.ok:
  ret i64 %".11", !dbg !159
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.20", i64 0, i64 0 , !dbg !159
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !159
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !159
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !159
  unreachable
}

define i64 @"uadd64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !40
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !160, metadata !7), !dbg !161
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !162, metadata !7), !dbg !161
  %".8" = load i64, i64* %"a", !dbg !163
  %".9" = load i64, i64* %"b", !dbg !163
  %".10" = call {i64, i1} @"llvm.uadd.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !163
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !163
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !163
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !163
arith.ok:
  ret i64 %".11", !dbg !163
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.21", i64 0, i64 0 , !dbg !163
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !163
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !163
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !163
  unreachable
}

define i64 @"usub64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !41
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !164, metadata !7), !dbg !165
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !166, metadata !7), !dbg !165
  %".8" = load i64, i64* %"a", !dbg !167
  %".9" = load i64, i64* %"b", !dbg !167
  %".10" = call {i64, i1} @"llvm.usub.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !167
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !167
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !167
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !167
arith.ok:
  ret i64 %".11", !dbg !167
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.22", i64 0, i64 0 , !dbg !167
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !167
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !167
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !167
  unreachable
}

define i64 @"umul64__36f560f7"(i64 %"a.arg", i64 %"b.arg") alignstack(16) "no-builtins" !dbg !42
{
entry:
  %"a" = alloca i64
  store i64 %"a.arg", i64* %"a"
  call void @"llvm.dbg.declare"(metadata i64* %"a", metadata !168, metadata !7), !dbg !169
  %"b" = alloca i64
  store i64 %"b.arg", i64* %"b"
  call void @"llvm.dbg.declare"(metadata i64* %"b", metadata !170, metadata !7), !dbg !169
  %".8" = load i64, i64* %"a", !dbg !171
  %".9" = load i64, i64* %"b", !dbg !171
  %".10" = call {i64, i1} @"llvm.umul.with.overflow.i64"(i64 %".8", i64 %".9"), !dbg !171
  %".11" = extractvalue {i64, i1} %".10", 0 , !dbg !171
  %".12" = extractvalue {i64, i1} %".10", 1 , !dbg !171
  br i1 %".12", label %"arith.trap", label %"arith.ok", !dbg !171
arith.ok:
  ret i64 %".11", !dbg !171
arith.trap:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.23", i64 0, i64 0 , !dbg !171
  %".15" = ptrtoint i8* %".14" to i64 , !dbg !171
  %".16" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".15", i64 46), !dbg !171
  %".17" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !171
  unreachable
}

define i32 @"overflow_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !43
{
entry:
  %".2" = getelementptr [15 x i8], [15 x i8]* @".str.24", i64 0, i64 0 , !dbg !172
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !172
  %".4" = insertvalue %"StrView" %".3", i64 14, 1 , !dbg !172
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !172
  %".6" = trunc i64 0 to i8 , !dbg !173
  %".7" = trunc i64 0 to i8 , !dbg !173
  %".8" = call i8 @"sadd8__36f560f7"(i8 %".6", i8 %".7"), !dbg !173
  %".9" = sext i8 %".8" to i64 , !dbg !173
  %".10" = call i32 @"put__36f560f7"(i64 %".9"), !dbg !173
  %".11" = trunc i64 126 to i8 , !dbg !174
  %".12" = trunc i64 1 to i8 , !dbg !174
  %".13" = call i8 @"sadd8__36f560f7"(i8 %".11", i8 %".12"), !dbg !174
  %".14" = sext i8 %".13" to i64 , !dbg !174
  %".15" = call i32 @"put__36f560f7"(i64 %".14"), !dbg !174
  %".16" = sub i64 0, 127, !dbg !175
  %".17" = trunc i64 %".16" to i8 , !dbg !175
  %".18" = sub i64 0, 1, !dbg !175
  %".19" = trunc i64 %".18" to i8 , !dbg !175
  %".20" = call i8 @"sadd8__36f560f7"(i8 %".17", i8 %".19"), !dbg !175
  %".21" = sext i8 %".20" to i64 , !dbg !175
  %".22" = call i32 @"put__36f560f7"(i64 %".21"), !dbg !175
  %".23" = trunc i64 127 to i8 , !dbg !176
  %".24" = sub i64 0, 128, !dbg !176
  %".25" = trunc i64 %".24" to i8 , !dbg !176
  %".26" = call i8 @"sadd8__36f560f7"(i8 %".23", i8 %".25"), !dbg !176
  %".27" = sext i8 %".26" to i64 , !dbg !176
  %".28" = call i32 @"put__36f560f7"(i64 %".27"), !dbg !176
  %".29" = sub i64 0, 1, !dbg !177
  %".30" = trunc i64 %".29" to i8 , !dbg !177
  %".31" = trunc i64 127 to i8 , !dbg !177
  %".32" = call i8 @"ssub8__36f560f7"(i8 %".30", i8 %".31"), !dbg !177
  %".33" = sext i8 %".32" to i64 , !dbg !177
  %".34" = call i32 @"put__36f560f7"(i64 %".33"), !dbg !177
  %".35" = trunc i64 126 to i8 , !dbg !178
  %".36" = sub i64 0, 1, !dbg !178
  %".37" = trunc i64 %".36" to i8 , !dbg !178
  %".38" = call i8 @"ssub8__36f560f7"(i8 %".35", i8 %".37"), !dbg !178
  %".39" = sext i8 %".38" to i64 , !dbg !178
  %".40" = call i32 @"put__36f560f7"(i64 %".39"), !dbg !178
  %".41" = sub i64 0, 1, !dbg !179
  %".42" = trunc i64 %".41" to i8 , !dbg !179
  %".43" = trunc i64 127 to i8 , !dbg !179
  %".44" = call i8 @"smul8__36f560f7"(i8 %".42", i8 %".43"), !dbg !179
  %".45" = sext i8 %".44" to i64 , !dbg !179
  %".46" = call i32 @"put__36f560f7"(i64 %".45"), !dbg !179
  %".47" = sub i64 0, 128, !dbg !180
  %".48" = trunc i64 %".47" to i8 , !dbg !180
  %".49" = trunc i64 1 to i8 , !dbg !180
  %".50" = call i8 @"smul8__36f560f7"(i8 %".48", i8 %".49"), !dbg !180
  %".51" = sext i8 %".50" to i64 , !dbg !180
  %".52" = call i32 @"put__36f560f7"(i64 %".51"), !dbg !180
  %".53" = trunc i64 254 to i8 , !dbg !181
  %".54" = trunc i64 1 to i8 , !dbg !181
  %".55" = call i8 @"uadd8__36f560f7"(i8 %".53", i8 %".54"), !dbg !181
  %".56" = zext i8 %".55" to i64 , !dbg !181
  %".57" = call i32 @"put__36f560f7"(i64 %".56"), !dbg !181
  %".58" = trunc i64 1 to i8 , !dbg !182
  %".59" = trunc i64 1 to i8 , !dbg !182
  %".60" = call i8 @"usub8__36f560f7"(i8 %".58", i8 %".59"), !dbg !182
  %".61" = zext i8 %".60" to i64 , !dbg !182
  %".62" = call i32 @"put__36f560f7"(i64 %".61"), !dbg !182
  %".63" = trunc i64 15 to i8 , !dbg !183
  %".64" = trunc i64 17 to i8 , !dbg !183
  %".65" = call i8 @"umul8__36f560f7"(i8 %".63", i8 %".64"), !dbg !183
  %".66" = zext i8 %".65" to i64 , !dbg !183
  %".67" = call i32 @"put__36f560f7"(i64 %".66"), !dbg !183
  %".68" = trunc i64 32766 to i16 , !dbg !184
  %".69" = trunc i64 1 to i16 , !dbg !184
  %".70" = call i16 @"sadd16__36f560f7"(i16 %".68", i16 %".69"), !dbg !184
  %".71" = sext i16 %".70" to i64 , !dbg !184
  %".72" = call i32 @"put__36f560f7"(i64 %".71"), !dbg !184
  %".73" = sub i64 0, 32767, !dbg !185
  %".74" = trunc i64 %".73" to i16 , !dbg !185
  %".75" = sub i64 0, 1, !dbg !185
  %".76" = trunc i64 %".75" to i16 , !dbg !185
  %".77" = call i16 @"sadd16__36f560f7"(i16 %".74", i16 %".76"), !dbg !185
  %".78" = sext i16 %".77" to i64 , !dbg !185
  %".79" = call i32 @"put__36f560f7"(i64 %".78"), !dbg !185
  %".80" = sub i64 0, 1, !dbg !186
  %".81" = trunc i64 %".80" to i16 , !dbg !186
  %".82" = trunc i64 32767 to i16 , !dbg !186
  %".83" = call i16 @"ssub16__36f560f7"(i16 %".81", i16 %".82"), !dbg !186
  %".84" = sext i16 %".83" to i64 , !dbg !186
  %".85" = call i32 @"put__36f560f7"(i64 %".84"), !dbg !186
  %".86" = sub i64 0, 1, !dbg !187
  %".87" = trunc i64 %".86" to i16 , !dbg !187
  %".88" = trunc i64 32767 to i16 , !dbg !187
  %".89" = call i16 @"smul16__36f560f7"(i16 %".87", i16 %".88"), !dbg !187
  %".90" = sext i16 %".89" to i64 , !dbg !187
  %".91" = call i32 @"put__36f560f7"(i64 %".90"), !dbg !187
  %".92" = trunc i64 65534 to i16 , !dbg !188
  %".93" = trunc i64 1 to i16 , !dbg !188
  %".94" = call i16 @"uadd16__36f560f7"(i16 %".92", i16 %".93"), !dbg !188
  %".95" = zext i16 %".94" to i64 , !dbg !188
  %".96" = call i32 @"put__36f560f7"(i64 %".95"), !dbg !188
  %".97" = trunc i64 65535 to i16 , !dbg !189
  %".98" = trunc i64 65535 to i16 , !dbg !189
  %".99" = call i16 @"usub16__36f560f7"(i16 %".97", i16 %".98"), !dbg !189
  %".100" = zext i16 %".99" to i64 , !dbg !189
  %".101" = call i32 @"put__36f560f7"(i64 %".100"), !dbg !189
  %".102" = trunc i64 255 to i16 , !dbg !190
  %".103" = trunc i64 257 to i16 , !dbg !190
  %".104" = call i16 @"umul16__36f560f7"(i16 %".102", i16 %".103"), !dbg !190
  %".105" = zext i16 %".104" to i64 , !dbg !190
  %".106" = call i32 @"put__36f560f7"(i64 %".105"), !dbg !190
  %".107" = trunc i64 2147483646 to i32 , !dbg !191
  %".108" = trunc i64 1 to i32 , !dbg !191
  %".109" = call i32 @"sadd32__36f560f7"(i32 %".107", i32 %".108"), !dbg !191
  %".110" = sext i32 %".109" to i64 , !dbg !191
  %".111" = call i32 @"put__36f560f7"(i64 %".110"), !dbg !191
  %".112" = sub i64 0, 2147483647, !dbg !192
  %".113" = trunc i64 %".112" to i32 , !dbg !192
  %".114" = sub i64 0, 1, !dbg !192
  %".115" = trunc i64 %".114" to i32 , !dbg !192
  %".116" = call i32 @"sadd32__36f560f7"(i32 %".113", i32 %".115"), !dbg !192
  %".117" = sext i32 %".116" to i64 , !dbg !192
  %".118" = call i32 @"put__36f560f7"(i64 %".117"), !dbg !192
  %".119" = sub i64 0, 1, !dbg !193
  %".120" = trunc i64 %".119" to i32 , !dbg !193
  %".121" = trunc i64 2147483647 to i32 , !dbg !193
  %".122" = call i32 @"ssub32__36f560f7"(i32 %".120", i32 %".121"), !dbg !193
  %".123" = sext i32 %".122" to i64 , !dbg !193
  %".124" = call i32 @"put__36f560f7"(i64 %".123"), !dbg !193
  %".125" = sub i64 0, 1, !dbg !194
  %".126" = trunc i64 %".125" to i32 , !dbg !194
  %".127" = trunc i64 2147483647 to i32 , !dbg !194
  %".128" = call i32 @"smul32__36f560f7"(i32 %".126", i32 %".127"), !dbg !194
  %".129" = sext i32 %".128" to i64 , !dbg !194
  %".130" = call i32 @"put__36f560f7"(i64 %".129"), !dbg !194
  %".131" = trunc i64 46340 to i32 , !dbg !195
  %".132" = trunc i64 46340 to i32 , !dbg !195
  %".133" = call i32 @"smul32__36f560f7"(i32 %".131", i32 %".132"), !dbg !195
  %".134" = sext i32 %".133" to i64 , !dbg !195
  %".135" = call i32 @"put__36f560f7"(i64 %".134"), !dbg !195
  %".136" = trunc i64 4294967294 to i32 , !dbg !196
  %".137" = trunc i64 1 to i32 , !dbg !196
  %".138" = call i32 @"uadd32__36f560f7"(i32 %".136", i32 %".137"), !dbg !196
  %".139" = zext i32 %".138" to i64 , !dbg !196
  %".140" = call i32 @"put__36f560f7"(i64 %".139"), !dbg !196
  %".141" = trunc i64 1 to i32 , !dbg !197
  %".142" = trunc i64 0 to i32 , !dbg !197
  %".143" = call i32 @"usub32__36f560f7"(i32 %".141", i32 %".142"), !dbg !197
  %".144" = zext i32 %".143" to i64 , !dbg !197
  %".145" = call i32 @"put__36f560f7"(i64 %".144"), !dbg !197
  %".146" = trunc i64 65535 to i32 , !dbg !198
  %".147" = trunc i64 65537 to i32 , !dbg !198
  %".148" = call i32 @"umul32__36f560f7"(i32 %".146", i32 %".147"), !dbg !198
  %".149" = zext i32 %".148" to i64 , !dbg !198
  %".150" = call i32 @"put__36f560f7"(i64 %".149"), !dbg !198
  %".151" = call i64 @"sadd64__36f560f7"(i64 9223372036854775806, i64 1), !dbg !199
  %".152" = call i32 @"put__36f560f7"(i64 %".151"), !dbg !199
  %".153" = sub i64 0, 9223372036854775807, !dbg !200
  %".154" = sub i64 0, 1, !dbg !200
  %".155" = call i64 @"sadd64__36f560f7"(i64 %".153", i64 %".154"), !dbg !200
  %".156" = call i32 @"put__36f560f7"(i64 %".155"), !dbg !200
  %".157" = sub i64 0, 1, !dbg !201
  %".158" = call i64 @"ssub64__36f560f7"(i64 %".157", i64 9223372036854775807), !dbg !201
  %".159" = call i32 @"put__36f560f7"(i64 %".158"), !dbg !201
  %".160" = sub i64 0, 1, !dbg !202
  %".161" = call i64 @"smul64__36f560f7"(i64 %".160", i64 9223372036854775807), !dbg !202
  %".162" = call i32 @"put__36f560f7"(i64 %".161"), !dbg !202
  %".163" = call i64 @"smul64__36f560f7"(i64 3037000499, i64 3037000499), !dbg !203
  %".164" = call i32 @"put__36f560f7"(i64 %".163"), !dbg !203
  %".165" = call i64 @"uadd64__36f560f7"(i64 18446744073709551614, i64 1), !dbg !204
  %".166" = call i32 @"rt_hex"(i64 %".165"), !dbg !204
  %".167" = call i64 @"usub64__36f560f7"(i64 1, i64 1), !dbg !205
  %".168" = call i32 @"rt_hex"(i64 %".167"), !dbg !205
  %".169" = call i64 @"umul64__36f560f7"(i64 4294967295, i64 4294967297), !dbg !206
  %".170" = call i32 @"rt_hex"(i64 %".169"), !dbg !206
  ret i32 %".170", !dbg !206
}

define i32 @"rot8__36f560f7"(i8 %"x.arg", i8 %"n.arg") alignstack(16) "no-builtins" !dbg !44
{
entry:
  %"x" = alloca i8
  store i8 %"x.arg", i8* %"x"
  call void @"llvm.dbg.declare"(metadata i8* %"x", metadata !207, metadata !7), !dbg !208
  %"n" = alloca i8
  store i8 %"n.arg", i8* %"n"
  call void @"llvm.dbg.declare"(metadata i8* %"n", metadata !209, metadata !7), !dbg !208
  %".8" = load i8, i8* %"x", !dbg !210
  %".9" = load i8, i8* %"n", !dbg !210
  %".10" = call i8 @"llvm.fshl.i8"(i8 %".8", i8 %".8", i8 %".9"), !dbg !210
  %".11" = zext i8 %".10" to i64 , !dbg !210
  %".12" = call i32 @"rt_hex"(i64 %".11"), !dbg !210
  %".13" = load i8, i8* %"x", !dbg !211
  %".14" = load i8, i8* %"n", !dbg !211
  %".15" = call i8 @"llvm.fshr.i8"(i8 %".13", i8 %".13", i8 %".14"), !dbg !211
  %".16" = zext i8 %".15" to i64 , !dbg !211
  %".17" = call i32 @"rt_hex"(i64 %".16"), !dbg !211
  ret i32 %".17", !dbg !211
}

define i32 @"rot16__36f560f7"(i16 %"x.arg", i16 %"n.arg") alignstack(16) "no-builtins" !dbg !45
{
entry:
  %"x" = alloca i16
  store i16 %"x.arg", i16* %"x"
  call void @"llvm.dbg.declare"(metadata i16* %"x", metadata !212, metadata !7), !dbg !213
  %"n" = alloca i16
  store i16 %"n.arg", i16* %"n"
  call void @"llvm.dbg.declare"(metadata i16* %"n", metadata !214, metadata !7), !dbg !213
  %".8" = load i16, i16* %"x", !dbg !215
  %".9" = load i16, i16* %"n", !dbg !215
  %".10" = call i16 @"llvm.fshl.i16"(i16 %".8", i16 %".8", i16 %".9"), !dbg !215
  %".11" = zext i16 %".10" to i64 , !dbg !215
  %".12" = call i32 @"rt_hex"(i64 %".11"), !dbg !215
  %".13" = load i16, i16* %"x", !dbg !216
  %".14" = load i16, i16* %"n", !dbg !216
  %".15" = call i16 @"llvm.fshr.i16"(i16 %".13", i16 %".13", i16 %".14"), !dbg !216
  %".16" = zext i16 %".15" to i64 , !dbg !216
  %".17" = call i32 @"rt_hex"(i64 %".16"), !dbg !216
  ret i32 %".17", !dbg !216
}

define i32 @"rot32__36f560f7"(i32 %"x.arg", i32 %"n.arg") alignstack(16) "no-builtins" !dbg !46
{
entry:
  %"x" = alloca i32
  store i32 %"x.arg", i32* %"x"
  call void @"llvm.dbg.declare"(metadata i32* %"x", metadata !217, metadata !7), !dbg !218
  %"n" = alloca i32
  store i32 %"n.arg", i32* %"n"
  call void @"llvm.dbg.declare"(metadata i32* %"n", metadata !219, metadata !7), !dbg !218
  %".8" = load i32, i32* %"x", !dbg !220
  %".9" = load i32, i32* %"n", !dbg !220
  %".10" = call i32 @"llvm.fshl.i32"(i32 %".8", i32 %".8", i32 %".9"), !dbg !220
  %".11" = zext i32 %".10" to i64 , !dbg !220
  %".12" = call i32 @"rt_hex"(i64 %".11"), !dbg !220
  %".13" = load i32, i32* %"x", !dbg !221
  %".14" = load i32, i32* %"n", !dbg !221
  %".15" = call i32 @"llvm.fshr.i32"(i32 %".13", i32 %".13", i32 %".14"), !dbg !221
  %".16" = zext i32 %".15" to i64 , !dbg !221
  %".17" = call i32 @"rt_hex"(i64 %".16"), !dbg !221
  ret i32 %".17", !dbg !221
}

define i32 @"rot64__36f560f7"(i64 %"x.arg", i64 %"n.arg") alignstack(16) "no-builtins" !dbg !47
{
entry:
  %"x" = alloca i64
  store i64 %"x.arg", i64* %"x"
  call void @"llvm.dbg.declare"(metadata i64* %"x", metadata !222, metadata !7), !dbg !223
  %"n" = alloca i64
  store i64 %"n.arg", i64* %"n"
  call void @"llvm.dbg.declare"(metadata i64* %"n", metadata !224, metadata !7), !dbg !223
  %".8" = load i64, i64* %"x", !dbg !225
  %".9" = load i64, i64* %"n", !dbg !225
  %".10" = call i64 @"llvm.fshl.i64"(i64 %".8", i64 %".8", i64 %".9"), !dbg !225
  %".11" = call i32 @"rt_hex"(i64 %".10"), !dbg !225
  %".12" = load i64, i64* %"x", !dbg !226
  %".13" = load i64, i64* %"n", !dbg !226
  %".14" = call i64 @"llvm.fshr.i64"(i64 %".12", i64 %".12", i64 %".13"), !dbg !226
  %".15" = call i32 @"rt_hex"(i64 %".14"), !dbg !226
  ret i32 %".15", !dbg !226
}

define i32 @"rotate_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !48
{
entry:
  %"i" = alloca i64, !dbg !229
  %"c8.tmp" = alloca [6 x i8], !dbg !229
  %"i.1" = alloca i64, !dbg !231
  %"c16.tmp" = alloca [6 x i16], !dbg !231
  %"i.2" = alloca i64, !dbg !233
  %"c32.tmp" = alloca [6 x i32], !dbg !233
  %"i.3" = alloca i64, !dbg !235
  %"c64.tmp" = alloca [6 x i64], !dbg !235
  %".2" = getelementptr [11 x i8], [11 x i8]* @".str.25", i64 0, i64 0 , !dbg !227
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !227
  %".4" = insertvalue %"StrView" %".3", i64 10, 1 , !dbg !227
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !227
  %".6" = trunc i64 0 to i8 , !dbg !228
  %".7" = trunc i64 1 to i8 , !dbg !228
  %".8" = trunc i64 7 to i8 , !dbg !228
  %".9" = trunc i64 8 to i8 , !dbg !228
  %".10" = trunc i64 9 to i8 , !dbg !228
  %".11" = trunc i64 15 to i8 , !dbg !228
  %".12" = insertvalue [6 x i8] undef, i8 %".6", 0 , !dbg !228
  %".13" = insertvalue [6 x i8] %".12", i8 %".7", 1 , !dbg !228
  %".14" = insertvalue [6 x i8] %".13", i8 %".8", 2 , !dbg !228
  %".15" = insertvalue [6 x i8] %".14", i8 %".9", 3 , !dbg !228
  %".16" = insertvalue [6 x i8] %".15", i8 %".10", 4 , !dbg !228
  %".17" = insertvalue [6 x i8] %".16", i8 %".11", 5 , !dbg !228
  store i64 0, i64* %"i", !dbg !229
  br label %"for.cond", !dbg !229
for.cond:
  %".20" = load i64, i64* %"i", !dbg !229
  %".21" = icmp slt i64 %".20", 6 , !dbg !229
  br i1 %".21", label %"for.body", label %"for.end", !dbg !229
for.body:
  %".23" = trunc i64 129 to i8 , !dbg !229
  %".24" = load i64, i64* %"i", !dbg !229
  store [6 x i8] %".17", [6 x i8]* %"c8.tmp", !dbg !229
  %".26" = getelementptr [6 x i8], [6 x i8]* %"c8.tmp", i32 0, i64 %".24" , !dbg !229
  %".27" = load i8, i8* %".26", !dbg !229
  %".28" = call i32 @"rot8__36f560f7"(i8 %".23", i8 %".27"), !dbg !229
  br label %"for.incr", !dbg !229
for.incr:
  %".30" = load i64, i64* %"i", !dbg !229
  %".31" = add i64 %".30", 1, !dbg !229
  store i64 %".31", i64* %"i", !dbg !229
  br label %"for.cond", !dbg !229
for.end:
  %".34" = trunc i64 0 to i16 , !dbg !230
  %".35" = trunc i64 1 to i16 , !dbg !230
  %".36" = trunc i64 15 to i16 , !dbg !230
  %".37" = trunc i64 16 to i16 , !dbg !230
  %".38" = trunc i64 17 to i16 , !dbg !230
  %".39" = trunc i64 31 to i16 , !dbg !230
  %".40" = insertvalue [6 x i16] undef, i16 %".34", 0 , !dbg !230
  %".41" = insertvalue [6 x i16] %".40", i16 %".35", 1 , !dbg !230
  %".42" = insertvalue [6 x i16] %".41", i16 %".36", 2 , !dbg !230
  %".43" = insertvalue [6 x i16] %".42", i16 %".37", 3 , !dbg !230
  %".44" = insertvalue [6 x i16] %".43", i16 %".38", 4 , !dbg !230
  %".45" = insertvalue [6 x i16] %".44", i16 %".39", 5 , !dbg !230
  store i64 0, i64* %"i.1", !dbg !231
  br label %"for.cond.1", !dbg !231
for.cond.1:
  %".48" = load i64, i64* %"i.1", !dbg !231
  %".49" = icmp slt i64 %".48", 6 , !dbg !231
  br i1 %".49", label %"for.body.1", label %"for.end.1", !dbg !231
for.body.1:
  %".51" = trunc i64 32769 to i16 , !dbg !231
  %".52" = load i64, i64* %"i.1", !dbg !231
  store [6 x i16] %".45", [6 x i16]* %"c16.tmp", !dbg !231
  %".54" = getelementptr [6 x i16], [6 x i16]* %"c16.tmp", i32 0, i64 %".52" , !dbg !231
  %".55" = load i16, i16* %".54", !dbg !231
  %".56" = call i32 @"rot16__36f560f7"(i16 %".51", i16 %".55"), !dbg !231
  br label %"for.incr.1", !dbg !231
for.incr.1:
  %".58" = load i64, i64* %"i.1", !dbg !231
  %".59" = add i64 %".58", 1, !dbg !231
  store i64 %".59", i64* %"i.1", !dbg !231
  br label %"for.cond.1", !dbg !231
for.end.1:
  %".62" = trunc i64 0 to i32 , !dbg !232
  %".63" = trunc i64 1 to i32 , !dbg !232
  %".64" = trunc i64 31 to i32 , !dbg !232
  %".65" = trunc i64 32 to i32 , !dbg !232
  %".66" = trunc i64 33 to i32 , !dbg !232
  %".67" = trunc i64 63 to i32 , !dbg !232
  %".68" = insertvalue [6 x i32] undef, i32 %".62", 0 , !dbg !232
  %".69" = insertvalue [6 x i32] %".68", i32 %".63", 1 , !dbg !232
  %".70" = insertvalue [6 x i32] %".69", i32 %".64", 2 , !dbg !232
  %".71" = insertvalue [6 x i32] %".70", i32 %".65", 3 , !dbg !232
  %".72" = insertvalue [6 x i32] %".71", i32 %".66", 4 , !dbg !232
  %".73" = insertvalue [6 x i32] %".72", i32 %".67", 5 , !dbg !232
  store i64 0, i64* %"i.2", !dbg !233
  br label %"for.cond.2", !dbg !233
for.cond.2:
  %".76" = load i64, i64* %"i.2", !dbg !233
  %".77" = icmp slt i64 %".76", 6 , !dbg !233
  br i1 %".77", label %"for.body.2", label %"for.end.2", !dbg !233
for.body.2:
  %".79" = trunc i64 2147483649 to i32 , !dbg !233
  %".80" = load i64, i64* %"i.2", !dbg !233
  store [6 x i32] %".73", [6 x i32]* %"c32.tmp", !dbg !233
  %".82" = getelementptr [6 x i32], [6 x i32]* %"c32.tmp", i32 0, i64 %".80" , !dbg !233
  %".83" = load i32, i32* %".82", !dbg !233
  %".84" = call i32 @"rot32__36f560f7"(i32 %".79", i32 %".83"), !dbg !233
  br label %"for.incr.2", !dbg !233
for.incr.2:
  %".86" = load i64, i64* %"i.2", !dbg !233
  %".87" = add i64 %".86", 1, !dbg !233
  store i64 %".87", i64* %"i.2", !dbg !233
  br label %"for.cond.2", !dbg !233
for.end.2:
  %".90" = insertvalue [6 x i64] undef, i64 0, 0 , !dbg !234
  %".91" = insertvalue [6 x i64] %".90", i64 1, 1 , !dbg !234
  %".92" = insertvalue [6 x i64] %".91", i64 63, 2 , !dbg !234
  %".93" = insertvalue [6 x i64] %".92", i64 64, 3 , !dbg !234
  %".94" = insertvalue [6 x i64] %".93", i64 65, 4 , !dbg !234
  %".95" = insertvalue [6 x i64] %".94", i64 127, 5 , !dbg !234
  store i64 0, i64* %"i.3", !dbg !235
  br label %"for.cond.3", !dbg !235
for.cond.3:
  %".98" = load i64, i64* %"i.3", !dbg !235
  %".99" = icmp slt i64 %".98", 6 , !dbg !235
  br i1 %".99", label %"for.body.3", label %"for.end.3", !dbg !235
for.body.3:
  %".101" = load i64, i64* %"i.3", !dbg !235
  store [6 x i64] %".95", [6 x i64]* %"c64.tmp", !dbg !235
  %".103" = getelementptr [6 x i64], [6 x i64]* %"c64.tmp", i32 0, i64 %".101" , !dbg !235
  %".104" = load i64, i64* %".103", !dbg !235
  %".105" = call i32 @"rot64__36f560f7"(i64 9223372036854775809, i64 %".104"), !dbg !235
  br label %"for.incr.3", !dbg !235
for.incr.3:
  %".107" = load i64, i64* %"i.3", !dbg !235
  %".108" = add i64 %".107", 1, !dbg !235
  store i64 %".108", i64* %"i.3", !dbg !235
  br label %"for.cond.3", !dbg !235
for.end.3:
  ret i32 0, !dbg !235
}

define i32 @"bits8__36f560f7"(i8 %"x.arg") alignstack(16) "no-builtins" !dbg !49
{
entry:
  %"x" = alloca i8
  store i8 %"x.arg", i8* %"x"
  call void @"llvm.dbg.declare"(metadata i8* %"x", metadata !236, metadata !7), !dbg !237
  %".5" = load i8, i8* %"x", !dbg !238
  %".6" = call i8 @"llvm.ctlz.i8"(i8 %".5", i1 0), !dbg !238
  %".7" = zext i8 %".6" to i64 , !dbg !238
  %".8" = call i32 @"rt_hex"(i64 %".7"), !dbg !238
  %".9" = load i8, i8* %"x", !dbg !239
  %".10" = call i8 @"llvm.cttz.i8"(i8 %".9", i1 0), !dbg !239
  %".11" = zext i8 %".10" to i64 , !dbg !239
  %".12" = call i32 @"rt_hex"(i64 %".11"), !dbg !239
  %".13" = load i8, i8* %"x", !dbg !240
  %".14" = call i8 @"llvm.ctpop.i8"(i8 %".13"), !dbg !240
  %".15" = zext i8 %".14" to i64 , !dbg !240
  %".16" = call i32 @"rt_hex"(i64 %".15"), !dbg !240
  ret i32 %".16", !dbg !240
}

define i32 @"bits16__36f560f7"(i16 %"x.arg") alignstack(16) "no-builtins" !dbg !50
{
entry:
  %"x" = alloca i16
  store i16 %"x.arg", i16* %"x"
  call void @"llvm.dbg.declare"(metadata i16* %"x", metadata !241, metadata !7), !dbg !242
  %".5" = load i16, i16* %"x", !dbg !243
  %".6" = call i16 @"llvm.ctlz.i16"(i16 %".5", i1 0), !dbg !243
  %".7" = trunc i16 %".6" to i8 , !dbg !243
  %".8" = zext i8 %".7" to i64 , !dbg !243
  %".9" = call i32 @"rt_hex"(i64 %".8"), !dbg !243
  %".10" = load i16, i16* %"x", !dbg !244
  %".11" = call i16 @"llvm.cttz.i16"(i16 %".10", i1 0), !dbg !244
  %".12" = trunc i16 %".11" to i8 , !dbg !244
  %".13" = zext i8 %".12" to i64 , !dbg !244
  %".14" = call i32 @"rt_hex"(i64 %".13"), !dbg !244
  %".15" = load i16, i16* %"x", !dbg !245
  %".16" = call i16 @"llvm.ctpop.i16"(i16 %".15"), !dbg !245
  %".17" = trunc i16 %".16" to i8 , !dbg !245
  %".18" = zext i8 %".17" to i64 , !dbg !245
  %".19" = call i32 @"rt_hex"(i64 %".18"), !dbg !245
  ret i32 %".19", !dbg !245
}

define i32 @"bits32__36f560f7"(i32 %"x.arg") alignstack(16) "no-builtins" !dbg !51
{
entry:
  %"x" = alloca i32
  store i32 %"x.arg", i32* %"x"
  call void @"llvm.dbg.declare"(metadata i32* %"x", metadata !246, metadata !7), !dbg !247
  %".5" = load i32, i32* %"x", !dbg !248
  %".6" = call i32 @"llvm.ctlz.i32"(i32 %".5", i1 0), !dbg !248
  %".7" = trunc i32 %".6" to i8 , !dbg !248
  %".8" = zext i8 %".7" to i64 , !dbg !248
  %".9" = call i32 @"rt_hex"(i64 %".8"), !dbg !248
  %".10" = load i32, i32* %"x", !dbg !249
  %".11" = call i32 @"llvm.cttz.i32"(i32 %".10", i1 0), !dbg !249
  %".12" = trunc i32 %".11" to i8 , !dbg !249
  %".13" = zext i8 %".12" to i64 , !dbg !249
  %".14" = call i32 @"rt_hex"(i64 %".13"), !dbg !249
  %".15" = load i32, i32* %"x", !dbg !250
  %".16" = call i32 @"llvm.ctpop.i32"(i32 %".15"), !dbg !250
  %".17" = trunc i32 %".16" to i8 , !dbg !250
  %".18" = zext i8 %".17" to i64 , !dbg !250
  %".19" = call i32 @"rt_hex"(i64 %".18"), !dbg !250
  ret i32 %".19", !dbg !250
}

define i32 @"bits64__36f560f7"(i64 %"x.arg") alignstack(16) "no-builtins" !dbg !52
{
entry:
  %"x" = alloca i64
  store i64 %"x.arg", i64* %"x"
  call void @"llvm.dbg.declare"(metadata i64* %"x", metadata !251, metadata !7), !dbg !252
  %".5" = load i64, i64* %"x", !dbg !253
  %".6" = call i64 @"llvm.ctlz.i64"(i64 %".5", i1 0), !dbg !253
  %".7" = trunc i64 %".6" to i8 , !dbg !253
  %".8" = zext i8 %".7" to i64 , !dbg !253
  %".9" = call i32 @"rt_hex"(i64 %".8"), !dbg !253
  %".10" = load i64, i64* %"x", !dbg !254
  %".11" = call i64 @"llvm.cttz.i64"(i64 %".10", i1 0), !dbg !254
  %".12" = trunc i64 %".11" to i8 , !dbg !254
  %".13" = zext i8 %".12" to i64 , !dbg !254
  %".14" = call i32 @"rt_hex"(i64 %".13"), !dbg !254
  %".15" = load i64, i64* %"x", !dbg !255
  %".16" = call i64 @"llvm.ctpop.i64"(i64 %".15"), !dbg !255
  %".17" = trunc i64 %".16" to i8 , !dbg !255
  %".18" = zext i8 %".17" to i64 , !dbg !255
  %".19" = call i32 @"rt_hex"(i64 %".18"), !dbg !255
  ret i32 %".19", !dbg !255
}

define i32 @"count_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !53
{
entry:
  %"i" = alloca i64, !dbg !258
  %"v8.tmp" = alloca [5 x i8], !dbg !258
  %"i.1" = alloca i64, !dbg !260
  %"v16.tmp" = alloca [5 x i16], !dbg !260
  %"i.2" = alloca i64, !dbg !262
  %"v32.tmp" = alloca [5 x i32], !dbg !262
  %"i.3" = alloca i64, !dbg !264
  %"v64.tmp" = alloca [5 x i64], !dbg !264
  %".2" = getelementptr [17 x i8], [17 x i8]* @".str.26", i64 0, i64 0 , !dbg !256
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !256
  %".4" = insertvalue %"StrView" %".3", i64 16, 1 , !dbg !256
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !256
  %".6" = trunc i64 0 to i8 , !dbg !257
  %".7" = trunc i64 1 to i8 , !dbg !257
  %".8" = trunc i64 128 to i8 , !dbg !257
  %".9" = trunc i64 255 to i8 , !dbg !257
  %".10" = trunc i64 85 to i8 , !dbg !257
  %".11" = insertvalue [5 x i8] undef, i8 %".6", 0 , !dbg !257
  %".12" = insertvalue [5 x i8] %".11", i8 %".7", 1 , !dbg !257
  %".13" = insertvalue [5 x i8] %".12", i8 %".8", 2 , !dbg !257
  %".14" = insertvalue [5 x i8] %".13", i8 %".9", 3 , !dbg !257
  %".15" = insertvalue [5 x i8] %".14", i8 %".10", 4 , !dbg !257
  store i64 0, i64* %"i", !dbg !258
  br label %"for.cond", !dbg !258
for.cond:
  %".18" = load i64, i64* %"i", !dbg !258
  %".19" = icmp slt i64 %".18", 5 , !dbg !258
  br i1 %".19", label %"for.body", label %"for.end", !dbg !258
for.body:
  %".21" = load i64, i64* %"i", !dbg !258
  store [5 x i8] %".15", [5 x i8]* %"v8.tmp", !dbg !258
  %".23" = getelementptr [5 x i8], [5 x i8]* %"v8.tmp", i32 0, i64 %".21" , !dbg !258
  %".24" = load i8, i8* %".23", !dbg !258
  %".25" = call i32 @"bits8__36f560f7"(i8 %".24"), !dbg !258
  br label %"for.incr", !dbg !258
for.incr:
  %".27" = load i64, i64* %"i", !dbg !258
  %".28" = add i64 %".27", 1, !dbg !258
  store i64 %".28", i64* %"i", !dbg !258
  br label %"for.cond", !dbg !258
for.end:
  %".31" = trunc i64 0 to i16 , !dbg !259
  %".32" = trunc i64 1 to i16 , !dbg !259
  %".33" = trunc i64 32768 to i16 , !dbg !259
  %".34" = trunc i64 65535 to i16 , !dbg !259
  %".35" = trunc i64 21845 to i16 , !dbg !259
  %".36" = insertvalue [5 x i16] undef, i16 %".31", 0 , !dbg !259
  %".37" = insertvalue [5 x i16] %".36", i16 %".32", 1 , !dbg !259
  %".38" = insertvalue [5 x i16] %".37", i16 %".33", 2 , !dbg !259
  %".39" = insertvalue [5 x i16] %".38", i16 %".34", 3 , !dbg !259
  %".40" = insertvalue [5 x i16] %".39", i16 %".35", 4 , !dbg !259
  store i64 0, i64* %"i.1", !dbg !260
  br label %"for.cond.1", !dbg !260
for.cond.1:
  %".43" = load i64, i64* %"i.1", !dbg !260
  %".44" = icmp slt i64 %".43", 5 , !dbg !260
  br i1 %".44", label %"for.body.1", label %"for.end.1", !dbg !260
for.body.1:
  %".46" = load i64, i64* %"i.1", !dbg !260
  store [5 x i16] %".40", [5 x i16]* %"v16.tmp", !dbg !260
  %".48" = getelementptr [5 x i16], [5 x i16]* %"v16.tmp", i32 0, i64 %".46" , !dbg !260
  %".49" = load i16, i16* %".48", !dbg !260
  %".50" = call i32 @"bits16__36f560f7"(i16 %".49"), !dbg !260
  br label %"for.incr.1", !dbg !260
for.incr.1:
  %".52" = load i64, i64* %"i.1", !dbg !260
  %".53" = add i64 %".52", 1, !dbg !260
  store i64 %".53", i64* %"i.1", !dbg !260
  br label %"for.cond.1", !dbg !260
for.end.1:
  %".56" = trunc i64 0 to i32 , !dbg !261
  %".57" = trunc i64 1 to i32 , !dbg !261
  %".58" = trunc i64 2147483648 to i32 , !dbg !261
  %".59" = trunc i64 4294967295 to i32 , !dbg !261
  %".60" = trunc i64 1431655765 to i32 , !dbg !261
  %".61" = insertvalue [5 x i32] undef, i32 %".56", 0 , !dbg !261
  %".62" = insertvalue [5 x i32] %".61", i32 %".57", 1 , !dbg !261
  %".63" = insertvalue [5 x i32] %".62", i32 %".58", 2 , !dbg !261
  %".64" = insertvalue [5 x i32] %".63", i32 %".59", 3 , !dbg !261
  %".65" = insertvalue [5 x i32] %".64", i32 %".60", 4 , !dbg !261
  store i64 0, i64* %"i.2", !dbg !262
  br label %"for.cond.2", !dbg !262
for.cond.2:
  %".68" = load i64, i64* %"i.2", !dbg !262
  %".69" = icmp slt i64 %".68", 5 , !dbg !262
  br i1 %".69", label %"for.body.2", label %"for.end.2", !dbg !262
for.body.2:
  %".71" = load i64, i64* %"i.2", !dbg !262
  store [5 x i32] %".65", [5 x i32]* %"v32.tmp", !dbg !262
  %".73" = getelementptr [5 x i32], [5 x i32]* %"v32.tmp", i32 0, i64 %".71" , !dbg !262
  %".74" = load i32, i32* %".73", !dbg !262
  %".75" = call i32 @"bits32__36f560f7"(i32 %".74"), !dbg !262
  br label %"for.incr.2", !dbg !262
for.incr.2:
  %".77" = load i64, i64* %"i.2", !dbg !262
  %".78" = add i64 %".77", 1, !dbg !262
  store i64 %".78", i64* %"i.2", !dbg !262
  br label %"for.cond.2", !dbg !262
for.end.2:
  %".81" = insertvalue [5 x i64] undef, i64 0, 0 , !dbg !263
  %".82" = insertvalue [5 x i64] %".81", i64 1, 1 , !dbg !263
  %".83" = insertvalue [5 x i64] %".82", i64 9223372036854775808, 2 , !dbg !263
  %".84" = insertvalue [5 x i64] %".83", i64 18446744073709551615, 3 , !dbg !263
  %".85" = insertvalue [5 x i64] %".84", i64 6148914691236517205, 4 , !dbg !263
  store i64 0, i64* %"i.3", !dbg !264
  br label %"for.cond.3", !dbg !264
for.cond.3:
  %".88" = load i64, i64* %"i.3", !dbg !264
  %".89" = icmp slt i64 %".88", 5 , !dbg !264
  br i1 %".89", label %"for.body.3", label %"for.end.3", !dbg !264
for.body.3:
  %".91" = load i64, i64* %"i.3", !dbg !264
  store [5 x i64] %".85", [5 x i64]* %"v64.tmp", !dbg !264
  %".93" = getelementptr [5 x i64], [5 x i64]* %"v64.tmp", i32 0, i64 %".91" , !dbg !264
  %".94" = load i64, i64* %".93", !dbg !264
  %".95" = call i32 @"bits64__36f560f7"(i64 %".94"), !dbg !264
  br label %"for.incr.3", !dbg !264
for.incr.3:
  %".97" = load i64, i64* %"i.3", !dbg !264
  %".98" = add i64 %".97", 1, !dbg !264
  store i64 %".98", i64* %"i.3", !dbg !264
  br label %"for.cond.3", !dbg !264
for.end.3:
  ret i32 0, !dbg !264
}

define i16 @"swap16__36f560f7"(i16 %"x.arg") alignstack(16) "no-builtins" !dbg !54
{
entry:
  %"x" = alloca i16
  store i16 %"x.arg", i16* %"x"
  call void @"llvm.dbg.declare"(metadata i16* %"x", metadata !265, metadata !7), !dbg !266
  %".5" = load i16, i16* %"x", !dbg !267
  %".6" = call i16 @"llvm.bswap.i16"(i16 %".5"), !dbg !267
  ret i16 %".6", !dbg !267
}

define i32 @"swap32__36f560f7"(i32 %"x.arg") alignstack(16) "no-builtins" !dbg !55
{
entry:
  %"x" = alloca i32
  store i32 %"x.arg", i32* %"x"
  call void @"llvm.dbg.declare"(metadata i32* %"x", metadata !268, metadata !7), !dbg !269
  %".5" = load i32, i32* %"x", !dbg !270
  %".6" = call i32 @"llvm.bswap.i32"(i32 %".5"), !dbg !270
  ret i32 %".6", !dbg !270
}

define i64 @"swap64__36f560f7"(i64 %"x.arg") alignstack(16) "no-builtins" !dbg !56
{
entry:
  %"x" = alloca i64
  store i64 %"x.arg", i64* %"x"
  call void @"llvm.dbg.declare"(metadata i64* %"x", metadata !271, metadata !7), !dbg !272
  %".5" = load i64, i64* %"x", !dbg !273
  %".6" = call i64 @"llvm.bswap.i64"(i64 %".5"), !dbg !273
  ret i64 %".6", !dbg !273
}

define i32 @"bswap_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !57
{
entry:
  %".2" = getelementptr [7 x i8], [7 x i8]* @".str.27", i64 0, i64 0 , !dbg !274
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !274
  %".4" = insertvalue %"StrView" %".3", i64 6, 1 , !dbg !274
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !274
  %".6" = trunc i64 4660 to i16 , !dbg !275
  %".7" = call i16 @"swap16__36f560f7"(i16 %".6"), !dbg !275
  %".8" = zext i16 %".7" to i64 , !dbg !275
  %".9" = call i32 @"rt_hex"(i64 %".8"), !dbg !275
  %".10" = trunc i64 305419896 to i32 , !dbg !276
  %".11" = call i32 @"swap32__36f560f7"(i32 %".10"), !dbg !276
  %".12" = zext i32 %".11" to i64 , !dbg !276
  %".13" = call i32 @"rt_hex"(i64 %".12"), !dbg !276
  %".14" = call i64 @"swap64__36f560f7"(i64 81985529216486895), !dbg !277
  %".15" = call i32 @"rt_hex"(i64 %".14"), !dbg !277
  ret i32 %".15", !dbg !277
}

define double @"f64_of__36f560f7"(i64 %"bits.arg") alignstack(16) "no-builtins" !dbg !58
{
entry:
  %"bits" = alloca i64
  %"b.addr" = alloca i64, !dbg !280
  store i64 %"bits.arg", i64* %"bits"
  call void @"llvm.dbg.declare"(metadata i64* %"bits", metadata !278, metadata !7), !dbg !279
  %".5" = load i64, i64* %"bits", !dbg !280
  store i64 %".5", i64* %"b.addr", !dbg !280
  call void @"llvm.dbg.declare"(metadata i64* %"b.addr", metadata !281, metadata !7), !dbg !282
  %".8" = bitcast i64* %"b.addr" to double* , !dbg !283
  %".9" = load double, double* %".8", !dbg !284
  ret double %".9", !dbg !284
}

define i64 @"f64_bits__36f560f7"(double %"x.arg") alignstack(16) "no-builtins" !dbg !59
{
entry:
  %"x" = alloca double
  %"v.addr" = alloca double, !dbg !285
  store double %"x.arg", double* %"x"
  %".4" = load double, double* %"x", !dbg !285
  store double %".4", double* %"v.addr", !dbg !285
  %".6" = bitcast double* %"v.addr" to i64* , !dbg !286
  %".7" = load i64, i64* %".6", !dbg !287
  ret i64 %".7", !dbg !287
}

define float @"f32_of__36f560f7"(i32 %"bits.arg") alignstack(16) "no-builtins" !dbg !60
{
entry:
  %"bits" = alloca i32
  %"b.addr" = alloca i32, !dbg !290
  store i32 %"bits.arg", i32* %"bits"
  call void @"llvm.dbg.declare"(metadata i32* %"bits", metadata !288, metadata !7), !dbg !289
  %".5" = load i32, i32* %"bits", !dbg !290
  store i32 %".5", i32* %"b.addr", !dbg !290
  call void @"llvm.dbg.declare"(metadata i32* %"b.addr", metadata !291, metadata !7), !dbg !292
  %".8" = bitcast i32* %"b.addr" to float* , !dbg !293
  %".9" = load float, float* %".8", !dbg !294
  ret float %".9", !dbg !294
}

define i64 @"f32_bits__36f560f7"(float %"x.arg") alignstack(16) "no-builtins" !dbg !61
{
entry:
  %"x" = alloca float
  %"v.addr" = alloca float, !dbg !295
  store float %"x.arg", float* %"x"
  %".4" = load float, float* %"x", !dbg !295
  store float %".4", float* %"v.addr", !dbg !295
  %".6" = bitcast float* %"v.addr" to i32* , !dbg !296
  %".7" = load i32, i32* %".6", !dbg !297
  %".8" = zext i32 %".7" to i64 , !dbg !297
  ret i64 %".8", !dbg !297
}

define double @"abs64__36f560f7"(double %"x.arg") alignstack(16) "no-builtins" !dbg !62
{
entry:
  %"x" = alloca double
  store double %"x.arg", double* %"x"
  %".4" = load double, double* %"x", !dbg !298
  %".5" = call double @"llvm.fabs.f64"(double %".4"), !dbg !298
  ret double %".5", !dbg !298
}

define float @"abs32__36f560f7"(float %"x.arg") alignstack(16) "no-builtins" !dbg !63
{
entry:
  %"x" = alloca float
  store float %"x.arg", float* %"x"
  %".4" = load float, float* %"x", !dbg !299
  %".5" = call float @"llvm.fabs.f32"(float %".4"), !dbg !299
  ret float %".5", !dbg !299
}

define i32 @"fabs_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !64
{
entry:
  %"i" = alloca i64, !dbg !302
  %"d.tmp" = alloca [4 x i64], !dbg !303
  %"i.1" = alloca i64, !dbg !305
  %"s.tmp" = alloca [4 x i32], !dbg !306
  %".2" = getelementptr [6 x i8], [6 x i8]* @".str.28", i64 0, i64 0 , !dbg !300
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !300
  %".4" = insertvalue %"StrView" %".3", i64 5, 1 , !dbg !300
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !300
  %".6" = insertvalue [4 x i64] undef, i64 9223372036854775808, 0 , !dbg !301
  %".7" = insertvalue [4 x i64] %".6", i64 9221120237041090560, 1 , !dbg !301
  %".8" = insertvalue [4 x i64] %".7", i64 9218868437227405312, 2 , !dbg !301
  %".9" = insertvalue [4 x i64] %".8", i64 18442240474082181120, 3 , !dbg !301
  store i64 0, i64* %"i", !dbg !302
  br label %"for.cond", !dbg !302
for.cond:
  %".12" = load i64, i64* %"i", !dbg !302
  %".13" = icmp slt i64 %".12", 4 , !dbg !302
  br i1 %".13", label %"for.body", label %"for.end", !dbg !302
for.body:
  %".15" = load i64, i64* %"i", !dbg !303
  store [4 x i64] %".9", [4 x i64]* %"d.tmp", !dbg !303
  %".17" = getelementptr [4 x i64], [4 x i64]* %"d.tmp", i32 0, i64 %".15" , !dbg !303
  %".18" = load i64, i64* %".17", !dbg !303
  %".19" = call double @"f64_of__36f560f7"(i64 %".18"), !dbg !303
  %".20" = call double @"abs64__36f560f7"(double %".19"), !dbg !303
  %".21" = call i64 @"f64_bits__36f560f7"(double %".20"), !dbg !303
  %".22" = call i32 @"rt_hex"(i64 %".21"), !dbg !303
  br label %"for.incr", !dbg !303
for.incr:
  %".24" = load i64, i64* %"i", !dbg !303
  %".25" = add i64 %".24", 1, !dbg !303
  store i64 %".25", i64* %"i", !dbg !303
  br label %"for.cond", !dbg !303
for.end:
  %".28" = trunc i64 2147483648 to i32 , !dbg !304
  %".29" = trunc i64 2143289344 to i32 , !dbg !304
  %".30" = trunc i64 2139095040 to i32 , !dbg !304
  %".31" = trunc i64 4286578688 to i32 , !dbg !304
  %".32" = insertvalue [4 x i32] undef, i32 %".28", 0 , !dbg !304
  %".33" = insertvalue [4 x i32] %".32", i32 %".29", 1 , !dbg !304
  %".34" = insertvalue [4 x i32] %".33", i32 %".30", 2 , !dbg !304
  %".35" = insertvalue [4 x i32] %".34", i32 %".31", 3 , !dbg !304
  store i64 0, i64* %"i.1", !dbg !305
  br label %"for.cond.1", !dbg !305
for.cond.1:
  %".38" = load i64, i64* %"i.1", !dbg !305
  %".39" = icmp slt i64 %".38", 4 , !dbg !305
  br i1 %".39", label %"for.body.1", label %"for.end.1", !dbg !305
for.body.1:
  %".41" = load i64, i64* %"i.1", !dbg !306
  store [4 x i32] %".35", [4 x i32]* %"s.tmp", !dbg !306
  %".43" = getelementptr [4 x i32], [4 x i32]* %"s.tmp", i32 0, i64 %".41" , !dbg !306
  %".44" = load i32, i32* %".43", !dbg !306
  %".45" = call float @"f32_of__36f560f7"(i32 %".44"), !dbg !306
  %".46" = call float @"abs32__36f560f7"(float %".45"), !dbg !306
  %".47" = call i64 @"f32_bits__36f560f7"(float %".46"), !dbg !306
  %".48" = call i32 @"rt_hex"(i64 %".47"), !dbg !306
  br label %"for.incr.1", !dbg !306
for.incr.1:
  %".50" = load i64, i64* %"i.1", !dbg !306
  %".51" = add i64 %".50", 1, !dbg !306
  store i64 %".51", i64* %"i.1", !dbg !306
  br label %"for.cond.1", !dbg !306
for.end.1:
  ret i32 0, !dbg !306
}

define i32 @"round64__36f560f7"(double %"x.arg") alignstack(16) "no-builtins" !dbg !65
{
entry:
  %"x" = alloca double
  store double %"x.arg", double* %"x"
  %".4" = load double, double* %"x", !dbg !307
  %".5" = call double @"llvm.fabs.f64"(double %".4"), !dbg !307
  %".6" = fcmp uge double %".5", 0x4330000000000000 , !dbg !307
  %".7" = select  i1 %".6", double              0x0, double %".4" , !dbg !307
  %".8" = fptosi double %".7" to i64 , !dbg !307
  %".9" = sitofp i64 %".8" to double , !dbg !307
  %".10" = fcmp ogt double %".9", %".7" , !dbg !307
  %".11" = fsub double %".9", 0x3ff0000000000000, !dbg !307
  %".12" = select  i1 %".10", double %".11", double %".9" , !dbg !307
  %".13" = call double @"llvm.copysign.f64"(double %".12", double %".4"), !dbg !307
  %"floor" = select  i1 %".6", double %".4", double %".13" , !dbg !307
  %".14" = call i64 @"f64_bits__36f560f7"(double %"floor"), !dbg !307
  %".15" = call i32 @"rt_hex"(i64 %".14"), !dbg !307
  %".16" = load double, double* %"x", !dbg !308
  %".17" = call double @"llvm.fabs.f64"(double %".16"), !dbg !308
  %".18" = fcmp uge double %".17", 0x4330000000000000 , !dbg !308
  %".19" = select  i1 %".18", double              0x0, double %".16" , !dbg !308
  %".20" = fptosi double %".19" to i64 , !dbg !308
  %".21" = sitofp i64 %".20" to double , !dbg !308
  %".22" = fcmp olt double %".21", %".19" , !dbg !308
  %".23" = fadd double %".21", 0x3ff0000000000000, !dbg !308
  %".24" = select  i1 %".22", double %".23", double %".21" , !dbg !308
  %".25" = call double @"llvm.copysign.f64"(double %".24", double %".16"), !dbg !308
  %"ceil" = select  i1 %".18", double %".16", double %".25" , !dbg !308
  %".26" = call i64 @"f64_bits__36f560f7"(double %"ceil"), !dbg !308
  %".27" = call i32 @"rt_hex"(i64 %".26"), !dbg !308
  %".28" = load double, double* %"x", !dbg !309
  %".29" = call double @"llvm.fabs.f64"(double %".28"), !dbg !309
  %".30" = fcmp uge double %".29", 0x4330000000000000 , !dbg !309
  %".31" = select  i1 %".30", double              0x0, double %".29" , !dbg !309
  %".32" = fptosi double %".31" to i64 , !dbg !309
  %".33" = sitofp i64 %".32" to double , !dbg !309
  %".34" = fsub double %".31", %".33", !dbg !309
  %".35" = fcmp oge double %".34", 0x3fe0000000000000 , !dbg !309
  %".36" = fadd double %".33", 0x3ff0000000000000, !dbg !309
  %".37" = select  i1 %".35", double %".36", double %".33" , !dbg !309
  %".38" = call double @"llvm.copysign.f64"(double %".37", double %".28"), !dbg !309
  %"round" = select  i1 %".30", double %".28", double %".38" , !dbg !309
  %".39" = call i64 @"f64_bits__36f560f7"(double %"round"), !dbg !309
  %".40" = call i32 @"rt_hex"(i64 %".39"), !dbg !309
  %".41" = load double, double* %"x", !dbg !310
  %".42" = call double @"llvm.fabs.f64"(double %".41"), !dbg !310
  %".43" = fcmp uge double %".42", 0x4330000000000000 , !dbg !310
  %".44" = select  i1 %".43", double              0x0, double %".41" , !dbg !310
  %".45" = fptosi double %".44" to i64 , !dbg !310
  %".46" = sitofp i64 %".45" to double , !dbg !310
  %".47" = call double @"llvm.copysign.f64"(double %".46", double %".41"), !dbg !310
  %"trunc" = select  i1 %".43", double %".41", double %".47" , !dbg !310
  %".48" = call i64 @"f64_bits__36f560f7"(double %"trunc"), !dbg !310
  %".49" = call i32 @"rt_hex"(i64 %".48"), !dbg !310
  ret i32 %".49", !dbg !310
}

define i32 @"round32__36f560f7"(float %"x.arg") alignstack(16) "no-builtins" !dbg !66
{
entry:
  %"x" = alloca float
  store float %"x.arg", float* %"x"
  %".4" = load float, float* %"x", !dbg !311
  %".5" = call float @"llvm.fabs.f32"(float %".4"), !dbg !311
  %".6" = fcmp uge float %".5", 0x4160000000000000 , !dbg !311
  %".7" = select  i1 %".6", float              0x0, float %".4" , !dbg !311
  %".8" = fptosi float %".7" to i64 , !dbg !311
  %".9" = sitofp i64 %".8" to float , !dbg !311
  %".10" = fcmp ogt float %".9", %".7" , !dbg !311
  %".11" = fsub float %".9", 0x3ff0000000000000, !dbg !311
  %".12" = select  i1 %".10", float %".11", float %".9" , !dbg !311
  %".13" = call float @"llvm.copysign.f32"(float %".12", float %".4"), !dbg !311
  %"floor" = select  i1 %".6", float %".4", float %".13" , !dbg !311
  %".14" = call i64 @"f32_bits__36f560f7"(float %"floor"), !dbg !311
  %".15" = call i32 @"rt_hex"(i64 %".14"), !dbg !311
  %".16" = load float, float* %"x", !dbg !312
  %".17" = call float @"llvm.fabs.f32"(float %".16"), !dbg !312
  %".18" = fcmp uge float %".17", 0x4160000000000000 , !dbg !312
  %".19" = select  i1 %".18", float              0x0, float %".16" , !dbg !312
  %".20" = fptosi float %".19" to i64 , !dbg !312
  %".21" = sitofp i64 %".20" to float , !dbg !312
  %".22" = fcmp olt float %".21", %".19" , !dbg !312
  %".23" = fadd float %".21", 0x3ff0000000000000, !dbg !312
  %".24" = select  i1 %".22", float %".23", float %".21" , !dbg !312
  %".25" = call float @"llvm.copysign.f32"(float %".24", float %".16"), !dbg !312
  %"ceil" = select  i1 %".18", float %".16", float %".25" , !dbg !312
  %".26" = call i64 @"f32_bits__36f560f7"(float %"ceil"), !dbg !312
  %".27" = call i32 @"rt_hex"(i64 %".26"), !dbg !312
  %".28" = load float, float* %"x", !dbg !313
  %".29" = call float @"llvm.fabs.f32"(float %".28"), !dbg !313
  %".30" = fcmp uge float %".29", 0x4160000000000000 , !dbg !313
  %".31" = select  i1 %".30", float              0x0, float %".29" , !dbg !313
  %".32" = fptosi float %".31" to i64 , !dbg !313
  %".33" = sitofp i64 %".32" to float , !dbg !313
  %".34" = fsub float %".31", %".33", !dbg !313
  %".35" = fcmp oge float %".34", 0x3fe0000000000000 , !dbg !313
  %".36" = fadd float %".33", 0x3ff0000000000000, !dbg !313
  %".37" = select  i1 %".35", float %".36", float %".33" , !dbg !313
  %".38" = call float @"llvm.copysign.f32"(float %".37", float %".28"), !dbg !313
  %"round" = select  i1 %".30", float %".28", float %".38" , !dbg !313
  %".39" = call i64 @"f32_bits__36f560f7"(float %"round"), !dbg !313
  %".40" = call i32 @"rt_hex"(i64 %".39"), !dbg !313
  %".41" = load float, float* %"x", !dbg !314
  %".42" = call float @"llvm.fabs.f32"(float %".41"), !dbg !314
  %".43" = fcmp uge float %".42", 0x4160000000000000 , !dbg !314
  %".44" = select  i1 %".43", float              0x0, float %".41" , !dbg !314
  %".45" = fptosi float %".44" to i64 , !dbg !314
  %".46" = sitofp i64 %".45" to float , !dbg !314
  %".47" = call float @"llvm.copysign.f32"(float %".46", float %".41"), !dbg !314
  %"trunc" = select  i1 %".43", float %".41", float %".47" , !dbg !314
  %".48" = call i64 @"f32_bits__36f560f7"(float %"trunc"), !dbg !314
  %".49" = call i32 @"rt_hex"(i64 %".48"), !dbg !314
  ret i32 %".49", !dbg !314
}

define i32 @"round_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !67
{
entry:
  %"i" = alloca i64, !dbg !316
  %"i.1" = alloca i64, !dbg !318
  %".2" = getelementptr [28 x i8], [28 x i8]* @".str.29", i64 0, i64 0 , !dbg !315
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !315
  %".4" = insertvalue %"StrView" %".3", i64 27, 1 , !dbg !315
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !315
  store i64 0, i64* %"i", !dbg !316
  br label %"for.cond", !dbg !316
for.cond:
  %".8" = load i64, i64* %"i", !dbg !316
  %".9" = icmp slt i64 %".8", 12 , !dbg !316
  br i1 %".9", label %"for.body", label %"for.end", !dbg !316
for.body:
  %".11" = load i64, i64* %"i", !dbg !316
  %".12" = getelementptr [12 x i64], [12 x i64]* @"ROUND_F64", i32 0, i64 %".11" , !dbg !316
  %".13" = load i64, i64* %".12", !dbg !316
  %".14" = call double @"f64_of__36f560f7"(i64 %".13"), !dbg !316
  %".15" = call i32 @"round64__36f560f7"(double %".14"), !dbg !316
  br label %"for.incr", !dbg !316
for.incr:
  %".17" = load i64, i64* %"i", !dbg !316
  %".18" = add i64 %".17", 1, !dbg !316
  store i64 %".18", i64* %"i", !dbg !316
  br label %"for.cond", !dbg !316
for.end:
  %".21" = getelementptr [28 x i8], [28 x i8]* @".str.30", i64 0, i64 0 , !dbg !317
  %".22" = insertvalue %"StrView" undef, i8* %".21", 0 , !dbg !317
  %".23" = insertvalue %"StrView" %".22", i64 27, 1 , !dbg !317
  %".24" = call i32 @"say__36f560f7"(%"StrView" %".23"), !dbg !317
  store i64 0, i64* %"i.1", !dbg !318
  br label %"for.cond.1", !dbg !318
for.cond.1:
  %".27" = load i64, i64* %"i.1", !dbg !318
  %".28" = icmp slt i64 %".27", 12 , !dbg !318
  br i1 %".28", label %"for.body.1", label %"for.end.1", !dbg !318
for.body.1:
  %".30" = load i64, i64* %"i.1", !dbg !318
  %".31" = getelementptr [12 x i32], [12 x i32]* @"ROUND_F32", i32 0, i64 %".30" , !dbg !318
  %".32" = load i32, i32* %".31", !dbg !318
  %".33" = call float @"f32_of__36f560f7"(i32 %".32"), !dbg !318
  %".34" = call i32 @"round32__36f560f7"(float %".33"), !dbg !318
  br label %"for.incr.1", !dbg !318
for.incr.1:
  %".36" = load i64, i64* %"i.1", !dbg !318
  %".37" = add i64 %".36", 1, !dbg !318
  store i64 %".37", i64* %"i.1", !dbg !318
  br label %"for.cond.1", !dbg !318
for.end.1:
  ret i32 0, !dbg !318
}

define i32 @"sat64__36f560f7"(double %"x.arg") alignstack(16) "no-builtins" !dbg !68
{
entry:
  %"x" = alloca double
  store double %"x.arg", double* %"x"
  %".4" = load double, double* %"x", !dbg !319
  %".5" = call i8 @"llvm.fptosi.sat.i8.f64"(double %".4"), !dbg !319
  %".6" = sext i8 %".5" to i64 , !dbg !319
  %".7" = call i32 @"put__36f560f7"(i64 %".6"), !dbg !319
  %".8" = load double, double* %"x", !dbg !320
  %".9" = call i16 @"llvm.fptosi.sat.i16.f64"(double %".8"), !dbg !320
  %".10" = sext i16 %".9" to i64 , !dbg !320
  %".11" = call i32 @"put__36f560f7"(i64 %".10"), !dbg !320
  %".12" = load double, double* %"x", !dbg !321
  %".13" = call i32 @"llvm.fptosi.sat.i32.f64"(double %".12"), !dbg !321
  %".14" = sext i32 %".13" to i64 , !dbg !321
  %".15" = call i32 @"put__36f560f7"(i64 %".14"), !dbg !321
  %".16" = load double, double* %"x", !dbg !322
  %".17" = call i64 @"llvm.fptosi.sat.i64.f64"(double %".16"), !dbg !322
  %".18" = call i32 @"put__36f560f7"(i64 %".17"), !dbg !322
  %".19" = load double, double* %"x", !dbg !323
  %".20" = call i8 @"llvm.fptoui.sat.i8.f64"(double %".19"), !dbg !323
  %".21" = zext i8 %".20" to i64 , !dbg !323
  %".22" = call i32 @"rt_hex"(i64 %".21"), !dbg !323
  %".23" = load double, double* %"x", !dbg !324
  %".24" = call i16 @"llvm.fptoui.sat.i16.f64"(double %".23"), !dbg !324
  %".25" = zext i16 %".24" to i64 , !dbg !324
  %".26" = call i32 @"rt_hex"(i64 %".25"), !dbg !324
  %".27" = load double, double* %"x", !dbg !325
  %".28" = call i32 @"llvm.fptoui.sat.i32.f64"(double %".27"), !dbg !325
  %".29" = zext i32 %".28" to i64 , !dbg !325
  %".30" = call i32 @"rt_hex"(i64 %".29"), !dbg !325
  %".31" = load double, double* %"x", !dbg !326
  %".32" = call i64 @"llvm.fptoui.sat.i64.f64"(double %".31"), !dbg !326
  %".33" = call i32 @"rt_hex"(i64 %".32"), !dbg !326
  ret i32 %".33", !dbg !326
}

define i32 @"sat32__36f560f7"(float %"x.arg") alignstack(16) "no-builtins" !dbg !69
{
entry:
  %"x" = alloca float
  store float %"x.arg", float* %"x"
  %".4" = load float, float* %"x", !dbg !327
  %".5" = call i8 @"llvm.fptosi.sat.i8.f32"(float %".4"), !dbg !327
  %".6" = sext i8 %".5" to i64 , !dbg !327
  %".7" = call i32 @"put__36f560f7"(i64 %".6"), !dbg !327
  %".8" = load float, float* %"x", !dbg !328
  %".9" = call i16 @"llvm.fptosi.sat.i16.f32"(float %".8"), !dbg !328
  %".10" = sext i16 %".9" to i64 , !dbg !328
  %".11" = call i32 @"put__36f560f7"(i64 %".10"), !dbg !328
  %".12" = load float, float* %"x", !dbg !329
  %".13" = call i32 @"llvm.fptosi.sat.i32.f32"(float %".12"), !dbg !329
  %".14" = sext i32 %".13" to i64 , !dbg !329
  %".15" = call i32 @"put__36f560f7"(i64 %".14"), !dbg !329
  %".16" = load float, float* %"x", !dbg !330
  %".17" = call i64 @"llvm.fptosi.sat.i64.f32"(float %".16"), !dbg !330
  %".18" = call i32 @"put__36f560f7"(i64 %".17"), !dbg !330
  %".19" = load float, float* %"x", !dbg !331
  %".20" = call i8 @"llvm.fptoui.sat.i8.f32"(float %".19"), !dbg !331
  %".21" = zext i8 %".20" to i64 , !dbg !331
  %".22" = call i32 @"rt_hex"(i64 %".21"), !dbg !331
  %".23" = load float, float* %"x", !dbg !332
  %".24" = call i16 @"llvm.fptoui.sat.i16.f32"(float %".23"), !dbg !332
  %".25" = zext i16 %".24" to i64 , !dbg !332
  %".26" = call i32 @"rt_hex"(i64 %".25"), !dbg !332
  %".27" = load float, float* %"x", !dbg !333
  %".28" = call i32 @"llvm.fptoui.sat.i32.f32"(float %".27"), !dbg !333
  %".29" = zext i32 %".28" to i64 , !dbg !333
  %".30" = call i32 @"rt_hex"(i64 %".29"), !dbg !333
  %".31" = load float, float* %"x", !dbg !334
  %".32" = call i64 @"llvm.fptoui.sat.i64.f32"(float %".31"), !dbg !334
  %".33" = call i32 @"rt_hex"(i64 %".32"), !dbg !334
  ret i32 %".33", !dbg !334
}

define i32 @"sat_rows__36f560f7"() alignstack(16) "no-builtins" !dbg !70
{
entry:
  %"i" = alloca i64, !dbg !336
  %"i.1" = alloca i64, !dbg !338
  %".2" = getelementptr [27 x i8], [27 x i8]* @".str.31", i64 0, i64 0 , !dbg !335
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !335
  %".4" = insertvalue %"StrView" %".3", i64 26, 1 , !dbg !335
  %".5" = call i32 @"say__36f560f7"(%"StrView" %".4"), !dbg !335
  store i64 0, i64* %"i", !dbg !336
  br label %"for.cond", !dbg !336
for.cond:
  %".8" = load i64, i64* %"i", !dbg !336
  %".9" = icmp slt i64 %".8", 24 , !dbg !336
  br i1 %".9", label %"for.body", label %"for.end", !dbg !336
for.body:
  %".11" = load i64, i64* %"i", !dbg !336
  %".12" = getelementptr [24 x i64], [24 x i64]* @"SAT_F64", i32 0, i64 %".11" , !dbg !336
  %".13" = load i64, i64* %".12", !dbg !336
  %".14" = call double @"f64_of__36f560f7"(i64 %".13"), !dbg !336
  %".15" = call i32 @"sat64__36f560f7"(double %".14"), !dbg !336
  br label %"for.incr", !dbg !336
for.incr:
  %".17" = load i64, i64* %"i", !dbg !336
  %".18" = add i64 %".17", 1, !dbg !336
  store i64 %".18", i64* %"i", !dbg !336
  br label %"for.cond", !dbg !336
for.end:
  %".21" = getelementptr [27 x i8], [27 x i8]* @".str.32", i64 0, i64 0 , !dbg !337
  %".22" = insertvalue %"StrView" undef, i8* %".21", 0 , !dbg !337
  %".23" = insertvalue %"StrView" %".22", i64 26, 1 , !dbg !337
  %".24" = call i32 @"say__36f560f7"(%"StrView" %".23"), !dbg !337
  store i64 0, i64* %"i.1", !dbg !338
  br label %"for.cond.1", !dbg !338
for.cond.1:
  %".27" = load i64, i64* %"i.1", !dbg !338
  %".28" = icmp slt i64 %".27", 20 , !dbg !338
  br i1 %".28", label %"for.body.1", label %"for.end.1", !dbg !338
for.body.1:
  %".30" = load i64, i64* %"i.1", !dbg !338
  %".31" = getelementptr [20 x i32], [20 x i32]* @"SAT_F32", i32 0, i64 %".30" , !dbg !338
  %".32" = load i32, i32* %".31", !dbg !338
  %".33" = call float @"f32_of__36f560f7"(i32 %".32"), !dbg !338
  %".34" = call i32 @"sat32__36f560f7"(float %".33"), !dbg !338
  br label %"for.incr.1", !dbg !338
for.incr.1:
  %".36" = load i64, i64* %"i.1", !dbg !338
  %".37" = add i64 %".36", 1, !dbg !338
  store i64 %".37", i64* %"i.1", !dbg !338
  br label %"for.cond.1", !dbg !338
for.end.1:
  ret i32 0, !dbg !338
}

define i32 @"main"() alignstack(16) "no-builtins" !dbg !71
{
entry:
  %".2" = call i32 @"overflow_rows__36f560f7"(), !dbg !339
  %".3" = call i32 @"rotate_rows__36f560f7"(), !dbg !340
  %".4" = call i32 @"count_rows__36f560f7"(), !dbg !341
  %".5" = call i32 @"bswap_rows__36f560f7"(), !dbg !342
  %".6" = call i32 @"fabs_rows__36f560f7"(), !dbg !343
  %".7" = call i32 @"round_rows__36f560f7"(), !dbg !344
  %".8" = call i32 @"sat_rows__36f560f7"(), !dbg !345
  %".9" = getelementptr [10 x i8], [10 x i8]* @".str.33", i64 0, i64 0 , !dbg !346
  %".10" = insertvalue %"StrView" undef, i8* %".9", 0 , !dbg !346
  %".11" = insertvalue %"StrView" %".10", i64 9, 1 , !dbg !346
  %".12" = call i32 @"say__36f560f7"(%"StrView" %".11"), !dbg !346
  %".13" = trunc i64 2147483647 to i32 , !dbg !347
  %".14" = trunc i64 1 to i32 , !dbg !347
  %".15" = call i32 @"sadd32__36f560f7"(i32 %".13", i32 %".14"), !dbg !347
  %".16" = sext i32 %".15" to i64 , !dbg !347
  %".17" = call i32 @"put__36f560f7"(i64 %".16"), !dbg !347
  %".18" = trunc i64 0 to i32 , !dbg !348
  ret i32 %".18", !dbg !348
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
declare double @"llvm.copysign.f64"(double %".1", double %".2")

declare float @"llvm.copysign.f32"(float %".1", float %".2")

@".str.29" = private constant [28 x i8] c"floor/ceil/round/trunc f64\0a\00"
@".str.30" = private constant [28 x i8] c"floor/ceil/round/trunc f32\0a\00"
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

@".str.31" = private constant [27 x i8] c"fptosi.sat/fptoui.sat f64\0a\00"
@".str.32" = private constant [27 x i8] c"fptosi.sat/fptoui.sat f32\0a\00"
@".str.33" = private constant [10 x i8] c"overflow\0a\00"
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
!65 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 215, name: "round64", scopeLine: 215, type: !4, unit: !1)
!66 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 220, name: "round32", scopeLine: 220, type: !4, unit: !1)
!67 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 236, name: "round_rows", scopeLine: 236, type: !4, unit: !1)
!68 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 245, name: "sat64", scopeLine: 245, type: !4, unit: !1)
!69 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 254, name: "sat32", scopeLine: 254, type: !4, unit: !1)
!70 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 269, name: "sat_rows", scopeLine: 269, type: !4, unit: !1)
!71 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 277, name: "main", scopeLine: 277, type: !4, unit: !1)
!72 = !DILocation(column: 5, line: 9, scope: !17)
!73 = !DILocalVariable(file: !0, line: 11, name: "v", scope: !18, type: !11)
!74 = !DILocation(column: 1, line: 11, scope: !18)
!75 = !DILocation(column: 5, line: 12, scope: !18)
!76 = !DILocalVariable(file: !0, line: 15, name: "a", scope: !19, type: !8)
!77 = !DILocation(column: 1, line: 15, scope: !19)
!78 = !DILocalVariable(file: !0, line: 15, name: "b", scope: !19, type: !8)
!79 = !DILocation(column: 5, line: 16, scope: !19)
!80 = !DILocalVariable(file: !0, line: 17, name: "a", scope: !20, type: !8)
!81 = !DILocation(column: 1, line: 17, scope: !20)
!82 = !DILocalVariable(file: !0, line: 17, name: "b", scope: !20, type: !8)
!83 = !DILocation(column: 5, line: 18, scope: !20)
!84 = !DILocalVariable(file: !0, line: 19, name: "a", scope: !21, type: !8)
!85 = !DILocation(column: 1, line: 19, scope: !21)
!86 = !DILocalVariable(file: !0, line: 19, name: "b", scope: !21, type: !8)
!87 = !DILocation(column: 5, line: 20, scope: !21)
!88 = !DILocalVariable(file: !0, line: 21, name: "a", scope: !22, type: !12)
!89 = !DILocation(column: 1, line: 21, scope: !22)
!90 = !DILocalVariable(file: !0, line: 21, name: "b", scope: !22, type: !12)
!91 = !DILocation(column: 5, line: 22, scope: !22)
!92 = !DILocalVariable(file: !0, line: 23, name: "a", scope: !23, type: !12)
!93 = !DILocation(column: 1, line: 23, scope: !23)
!94 = !DILocalVariable(file: !0, line: 23, name: "b", scope: !23, type: !12)
!95 = !DILocation(column: 5, line: 24, scope: !23)
!96 = !DILocalVariable(file: !0, line: 25, name: "a", scope: !24, type: !12)
!97 = !DILocation(column: 1, line: 25, scope: !24)
!98 = !DILocalVariable(file: !0, line: 25, name: "b", scope: !24, type: !12)
!99 = !DILocation(column: 5, line: 26, scope: !24)
!100 = !DILocalVariable(file: !0, line: 27, name: "a", scope: !25, type: !9)
!101 = !DILocation(column: 1, line: 27, scope: !25)
!102 = !DILocalVariable(file: !0, line: 27, name: "b", scope: !25, type: !9)
!103 = !DILocation(column: 5, line: 28, scope: !25)
!104 = !DILocalVariable(file: !0, line: 29, name: "a", scope: !26, type: !9)
!105 = !DILocation(column: 1, line: 29, scope: !26)
!106 = !DILocalVariable(file: !0, line: 29, name: "b", scope: !26, type: !9)
!107 = !DILocation(column: 5, line: 30, scope: !26)
!108 = !DILocalVariable(file: !0, line: 31, name: "a", scope: !27, type: !9)
!109 = !DILocation(column: 1, line: 31, scope: !27)
!110 = !DILocalVariable(file: !0, line: 31, name: "b", scope: !27, type: !9)
!111 = !DILocation(column: 5, line: 32, scope: !27)
!112 = !DILocalVariable(file: !0, line: 33, name: "a", scope: !28, type: !13)
!113 = !DILocation(column: 1, line: 33, scope: !28)
!114 = !DILocalVariable(file: !0, line: 33, name: "b", scope: !28, type: !13)
!115 = !DILocation(column: 5, line: 34, scope: !28)
!116 = !DILocalVariable(file: !0, line: 35, name: "a", scope: !29, type: !13)
!117 = !DILocation(column: 1, line: 35, scope: !29)
!118 = !DILocalVariable(file: !0, line: 35, name: "b", scope: !29, type: !13)
!119 = !DILocation(column: 5, line: 36, scope: !29)
!120 = !DILocalVariable(file: !0, line: 37, name: "a", scope: !30, type: !13)
!121 = !DILocation(column: 1, line: 37, scope: !30)
!122 = !DILocalVariable(file: !0, line: 37, name: "b", scope: !30, type: !13)
!123 = !DILocation(column: 5, line: 38, scope: !30)
!124 = !DILocalVariable(file: !0, line: 39, name: "a", scope: !31, type: !10)
!125 = !DILocation(column: 1, line: 39, scope: !31)
!126 = !DILocalVariable(file: !0, line: 39, name: "b", scope: !31, type: !10)
!127 = !DILocation(column: 5, line: 40, scope: !31)
!128 = !DILocalVariable(file: !0, line: 41, name: "a", scope: !32, type: !10)
!129 = !DILocation(column: 1, line: 41, scope: !32)
!130 = !DILocalVariable(file: !0, line: 41, name: "b", scope: !32, type: !10)
!131 = !DILocation(column: 5, line: 42, scope: !32)
!132 = !DILocalVariable(file: !0, line: 43, name: "a", scope: !33, type: !10)
!133 = !DILocation(column: 1, line: 43, scope: !33)
!134 = !DILocalVariable(file: !0, line: 43, name: "b", scope: !33, type: !10)
!135 = !DILocation(column: 5, line: 44, scope: !33)
!136 = !DILocalVariable(file: !0, line: 45, name: "a", scope: !34, type: !14)
!137 = !DILocation(column: 1, line: 45, scope: !34)
!138 = !DILocalVariable(file: !0, line: 45, name: "b", scope: !34, type: !14)
!139 = !DILocation(column: 5, line: 46, scope: !34)
!140 = !DILocalVariable(file: !0, line: 47, name: "a", scope: !35, type: !14)
!141 = !DILocation(column: 1, line: 47, scope: !35)
!142 = !DILocalVariable(file: !0, line: 47, name: "b", scope: !35, type: !14)
!143 = !DILocation(column: 5, line: 48, scope: !35)
!144 = !DILocalVariable(file: !0, line: 49, name: "a", scope: !36, type: !14)
!145 = !DILocation(column: 1, line: 49, scope: !36)
!146 = !DILocalVariable(file: !0, line: 49, name: "b", scope: !36, type: !14)
!147 = !DILocation(column: 5, line: 50, scope: !36)
!148 = !DILocalVariable(file: !0, line: 51, name: "a", scope: !37, type: !11)
!149 = !DILocation(column: 1, line: 51, scope: !37)
!150 = !DILocalVariable(file: !0, line: 51, name: "b", scope: !37, type: !11)
!151 = !DILocation(column: 5, line: 52, scope: !37)
!152 = !DILocalVariable(file: !0, line: 53, name: "a", scope: !38, type: !11)
!153 = !DILocation(column: 1, line: 53, scope: !38)
!154 = !DILocalVariable(file: !0, line: 53, name: "b", scope: !38, type: !11)
!155 = !DILocation(column: 5, line: 54, scope: !38)
!156 = !DILocalVariable(file: !0, line: 55, name: "a", scope: !39, type: !11)
!157 = !DILocation(column: 1, line: 55, scope: !39)
!158 = !DILocalVariable(file: !0, line: 55, name: "b", scope: !39, type: !11)
!159 = !DILocation(column: 5, line: 56, scope: !39)
!160 = !DILocalVariable(file: !0, line: 57, name: "a", scope: !40, type: !15)
!161 = !DILocation(column: 1, line: 57, scope: !40)
!162 = !DILocalVariable(file: !0, line: 57, name: "b", scope: !40, type: !15)
!163 = !DILocation(column: 5, line: 58, scope: !40)
!164 = !DILocalVariable(file: !0, line: 59, name: "a", scope: !41, type: !15)
!165 = !DILocation(column: 1, line: 59, scope: !41)
!166 = !DILocalVariable(file: !0, line: 59, name: "b", scope: !41, type: !15)
!167 = !DILocation(column: 5, line: 60, scope: !41)
!168 = !DILocalVariable(file: !0, line: 61, name: "a", scope: !42, type: !15)
!169 = !DILocation(column: 1, line: 61, scope: !42)
!170 = !DILocalVariable(file: !0, line: 61, name: "b", scope: !42, type: !15)
!171 = !DILocation(column: 5, line: 62, scope: !42)
!172 = !DILocation(column: 5, line: 67, scope: !43)
!173 = !DILocation(column: 5, line: 68, scope: !43)
!174 = !DILocation(column: 5, line: 69, scope: !43)
!175 = !DILocation(column: 5, line: 70, scope: !43)
!176 = !DILocation(column: 5, line: 71, scope: !43)
!177 = !DILocation(column: 5, line: 72, scope: !43)
!178 = !DILocation(column: 5, line: 73, scope: !43)
!179 = !DILocation(column: 5, line: 74, scope: !43)
!180 = !DILocation(column: 5, line: 75, scope: !43)
!181 = !DILocation(column: 5, line: 76, scope: !43)
!182 = !DILocation(column: 5, line: 77, scope: !43)
!183 = !DILocation(column: 5, line: 78, scope: !43)
!184 = !DILocation(column: 5, line: 79, scope: !43)
!185 = !DILocation(column: 5, line: 80, scope: !43)
!186 = !DILocation(column: 5, line: 81, scope: !43)
!187 = !DILocation(column: 5, line: 82, scope: !43)
!188 = !DILocation(column: 5, line: 83, scope: !43)
!189 = !DILocation(column: 5, line: 84, scope: !43)
!190 = !DILocation(column: 5, line: 85, scope: !43)
!191 = !DILocation(column: 5, line: 86, scope: !43)
!192 = !DILocation(column: 5, line: 87, scope: !43)
!193 = !DILocation(column: 5, line: 88, scope: !43)
!194 = !DILocation(column: 5, line: 89, scope: !43)
!195 = !DILocation(column: 5, line: 90, scope: !43)
!196 = !DILocation(column: 5, line: 91, scope: !43)
!197 = !DILocation(column: 5, line: 92, scope: !43)
!198 = !DILocation(column: 5, line: 93, scope: !43)
!199 = !DILocation(column: 5, line: 94, scope: !43)
!200 = !DILocation(column: 5, line: 95, scope: !43)
!201 = !DILocation(column: 5, line: 96, scope: !43)
!202 = !DILocation(column: 5, line: 97, scope: !43)
!203 = !DILocation(column: 5, line: 98, scope: !43)
!204 = !DILocation(column: 5, line: 99, scope: !43)
!205 = !DILocation(column: 5, line: 100, scope: !43)
!206 = !DILocation(column: 5, line: 101, scope: !43)
!207 = !DILocalVariable(file: !0, line: 104, name: "x", scope: !44, type: !12)
!208 = !DILocation(column: 1, line: 104, scope: !44)
!209 = !DILocalVariable(file: !0, line: 104, name: "n", scope: !44, type: !12)
!210 = !DILocation(column: 5, line: 105, scope: !44)
!211 = !DILocation(column: 5, line: 106, scope: !44)
!212 = !DILocalVariable(file: !0, line: 107, name: "x", scope: !45, type: !13)
!213 = !DILocation(column: 1, line: 107, scope: !45)
!214 = !DILocalVariable(file: !0, line: 107, name: "n", scope: !45, type: !13)
!215 = !DILocation(column: 5, line: 108, scope: !45)
!216 = !DILocation(column: 5, line: 109, scope: !45)
!217 = !DILocalVariable(file: !0, line: 110, name: "x", scope: !46, type: !14)
!218 = !DILocation(column: 1, line: 110, scope: !46)
!219 = !DILocalVariable(file: !0, line: 110, name: "n", scope: !46, type: !14)
!220 = !DILocation(column: 5, line: 111, scope: !46)
!221 = !DILocation(column: 5, line: 112, scope: !46)
!222 = !DILocalVariable(file: !0, line: 113, name: "x", scope: !47, type: !15)
!223 = !DILocation(column: 1, line: 113, scope: !47)
!224 = !DILocalVariable(file: !0, line: 113, name: "n", scope: !47, type: !15)
!225 = !DILocation(column: 5, line: 114, scope: !47)
!226 = !DILocation(column: 5, line: 115, scope: !47)
!227 = !DILocation(column: 5, line: 118, scope: !48)
!228 = !DILocation(column: 5, line: 119, scope: !48)
!229 = !DILocation(column: 5, line: 120, scope: !48)
!230 = !DILocation(column: 5, line: 122, scope: !48)
!231 = !DILocation(column: 5, line: 123, scope: !48)
!232 = !DILocation(column: 5, line: 125, scope: !48)
!233 = !DILocation(column: 5, line: 126, scope: !48)
!234 = !DILocation(column: 5, line: 128, scope: !48)
!235 = !DILocation(column: 5, line: 129, scope: !48)
!236 = !DILocalVariable(file: !0, line: 134, name: "x", scope: !49, type: !12)
!237 = !DILocation(column: 1, line: 134, scope: !49)
!238 = !DILocation(column: 5, line: 135, scope: !49)
!239 = !DILocation(column: 5, line: 136, scope: !49)
!240 = !DILocation(column: 5, line: 137, scope: !49)
!241 = !DILocalVariable(file: !0, line: 138, name: "x", scope: !50, type: !13)
!242 = !DILocation(column: 1, line: 138, scope: !50)
!243 = !DILocation(column: 5, line: 139, scope: !50)
!244 = !DILocation(column: 5, line: 140, scope: !50)
!245 = !DILocation(column: 5, line: 141, scope: !50)
!246 = !DILocalVariable(file: !0, line: 142, name: "x", scope: !51, type: !14)
!247 = !DILocation(column: 1, line: 142, scope: !51)
!248 = !DILocation(column: 5, line: 143, scope: !51)
!249 = !DILocation(column: 5, line: 144, scope: !51)
!250 = !DILocation(column: 5, line: 145, scope: !51)
!251 = !DILocalVariable(file: !0, line: 146, name: "x", scope: !52, type: !15)
!252 = !DILocation(column: 1, line: 146, scope: !52)
!253 = !DILocation(column: 5, line: 147, scope: !52)
!254 = !DILocation(column: 5, line: 148, scope: !52)
!255 = !DILocation(column: 5, line: 149, scope: !52)
!256 = !DILocation(column: 5, line: 152, scope: !53)
!257 = !DILocation(column: 5, line: 153, scope: !53)
!258 = !DILocation(column: 5, line: 154, scope: !53)
!259 = !DILocation(column: 5, line: 156, scope: !53)
!260 = !DILocation(column: 5, line: 157, scope: !53)
!261 = !DILocation(column: 5, line: 159, scope: !53)
!262 = !DILocation(column: 5, line: 160, scope: !53)
!263 = !DILocation(column: 5, line: 162, scope: !53)
!264 = !DILocation(column: 5, line: 163, scope: !53)
!265 = !DILocalVariable(file: !0, line: 166, name: "x", scope: !54, type: !13)
!266 = !DILocation(column: 1, line: 166, scope: !54)
!267 = !DILocation(column: 5, line: 167, scope: !54)
!268 = !DILocalVariable(file: !0, line: 168, name: "x", scope: !55, type: !14)
!269 = !DILocation(column: 1, line: 168, scope: !55)
!270 = !DILocation(column: 5, line: 169, scope: !55)
!271 = !DILocalVariable(file: !0, line: 170, name: "x", scope: !56, type: !15)
!272 = !DILocation(column: 1, line: 170, scope: !56)
!273 = !DILocation(column: 5, line: 171, scope: !56)
!274 = !DILocation(column: 5, line: 174, scope: !57)
!275 = !DILocation(column: 5, line: 175, scope: !57)
!276 = !DILocation(column: 5, line: 176, scope: !57)
!277 = !DILocation(column: 5, line: 177, scope: !57)
!278 = !DILocalVariable(file: !0, line: 180, name: "bits", scope: !58, type: !15)
!279 = !DILocation(column: 1, line: 180, scope: !58)
!280 = !DILocation(column: 5, line: 181, scope: !58)
!281 = !DILocalVariable(file: !0, line: 181, name: "b", scope: !58, type: !15)
!282 = !DILocation(column: 1, line: 181, scope: !58)
!283 = !DILocation(column: 5, line: 182, scope: !58)
!284 = !DILocation(column: 5, line: 183, scope: !58)
!285 = !DILocation(column: 5, line: 185, scope: !59)
!286 = !DILocation(column: 5, line: 186, scope: !59)
!287 = !DILocation(column: 5, line: 187, scope: !59)
!288 = !DILocalVariable(file: !0, line: 188, name: "bits", scope: !60, type: !14)
!289 = !DILocation(column: 1, line: 188, scope: !60)
!290 = !DILocation(column: 5, line: 189, scope: !60)
!291 = !DILocalVariable(file: !0, line: 189, name: "b", scope: !60, type: !14)
!292 = !DILocation(column: 1, line: 189, scope: !60)
!293 = !DILocation(column: 5, line: 190, scope: !60)
!294 = !DILocation(column: 5, line: 191, scope: !60)
!295 = !DILocation(column: 5, line: 193, scope: !61)
!296 = !DILocation(column: 5, line: 194, scope: !61)
!297 = !DILocation(column: 6, line: 195, scope: !61)
!298 = !DILocation(column: 5, line: 198, scope: !62)
!299 = !DILocation(column: 5, line: 200, scope: !63)
!300 = !DILocation(column: 5, line: 203, scope: !64)
!301 = !DILocation(column: 5, line: 204, scope: !64)
!302 = !DILocation(column: 5, line: 205, scope: !64)
!303 = !DILocation(column: 9, line: 206, scope: !64)
!304 = !DILocation(column: 5, line: 208, scope: !64)
!305 = !DILocation(column: 5, line: 209, scope: !64)
!306 = !DILocation(column: 9, line: 210, scope: !64)
!307 = !DILocation(column: 5, line: 216, scope: !65)
!308 = !DILocation(column: 5, line: 217, scope: !65)
!309 = !DILocation(column: 5, line: 218, scope: !65)
!310 = !DILocation(column: 5, line: 219, scope: !65)
!311 = !DILocation(column: 5, line: 221, scope: !66)
!312 = !DILocation(column: 5, line: 222, scope: !66)
!313 = !DILocation(column: 5, line: 223, scope: !66)
!314 = !DILocation(column: 5, line: 224, scope: !66)
!315 = !DILocation(column: 5, line: 237, scope: !67)
!316 = !DILocation(column: 5, line: 238, scope: !67)
!317 = !DILocation(column: 5, line: 240, scope: !67)
!318 = !DILocation(column: 5, line: 241, scope: !67)
!319 = !DILocation(column: 5, line: 246, scope: !68)
!320 = !DILocation(column: 5, line: 247, scope: !68)
!321 = !DILocation(column: 5, line: 248, scope: !68)
!322 = !DILocation(column: 5, line: 249, scope: !68)
!323 = !DILocation(column: 5, line: 250, scope: !68)
!324 = !DILocation(column: 5, line: 251, scope: !68)
!325 = !DILocation(column: 5, line: 252, scope: !68)
!326 = !DILocation(column: 5, line: 253, scope: !68)
!327 = !DILocation(column: 5, line: 255, scope: !69)
!328 = !DILocation(column: 5, line: 256, scope: !69)
!329 = !DILocation(column: 5, line: 257, scope: !69)
!330 = !DILocation(column: 5, line: 258, scope: !69)
!331 = !DILocation(column: 5, line: 259, scope: !69)
!332 = !DILocation(column: 5, line: 260, scope: !69)
!333 = !DILocation(column: 5, line: 261, scope: !69)
!334 = !DILocation(column: 5, line: 262, scope: !69)
!335 = !DILocation(column: 5, line: 270, scope: !70)
!336 = !DILocation(column: 5, line: 271, scope: !70)
!337 = !DILocation(column: 5, line: 273, scope: !70)
!338 = !DILocation(column: 5, line: 274, scope: !70)
!339 = !DILocation(column: 5, line: 278, scope: !71)
!340 = !DILocation(column: 5, line: 279, scope: !71)
!341 = !DILocation(column: 5, line: 280, scope: !71)
!342 = !DILocation(column: 5, line: 281, scope: !71)
!343 = !DILocation(column: 5, line: 282, scope: !71)
!344 = !DILocation(column: 5, line: 283, scope: !71)
!345 = !DILocation(column: 5, line: 284, scope: !71)
!346 = !DILocation(column: 5, line: 285, scope: !71)
!347 = !DILocation(column: 5, line: 286, scope: !71)
!348 = !DILocation(column: 5, line: 287, scope: !71)