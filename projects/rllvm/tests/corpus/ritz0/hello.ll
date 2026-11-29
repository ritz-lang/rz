; Ritz compiled module
; ModuleID = "ritz_module_1"
target triple = "x86_64-unknown-linux-gnu"
target datalayout = ""

%"StrView" = type {i8*, i64}
declare void @"llvm.dbg.declare"(metadata %".1", metadata %".2", metadata %".3")

declare external i64 @"rt_write"(i8* %".1", i64 %".2") "no-builtins"

declare external i32 @"rt_hex"(i64 %".1") "no-builtins"

define i32 @"say__ff9282ec"(%"StrView" %"s.arg") alignstack(16) "no-builtins" !dbg !17
{
entry:
  %"s" = alloca %"StrView"
  store %"StrView" %"s.arg", %"StrView"* %"s"
  %".4" = getelementptr %"StrView", %"StrView"* %"s", i32 0, i32 0 , !dbg !21
  %".5" = load i8*, i8** %".4", !dbg !21
  %".6" = getelementptr %"StrView", %"StrView"* %"s", i32 0, i32 1 , !dbg !21
  %".7" = load i64, i64* %".6", !dbg !21
  %".8" = call i64 @"rt_write"(i8* %".5", i64 %".7"), !dbg !21
  %".9" = trunc i64 %".8" to i32 , !dbg !21
  ret i32 %".9", !dbg !21
}

define i64 @"fib__ff9282ec"(i64 %"n.arg") alignstack(16) "no-builtins" !dbg !18
{
entry:
  %"n" = alloca i64
  %"a.addr" = alloca i64, !dbg !24
  %"b.addr" = alloca i64, !dbg !27
  %"i" = alloca i64, !dbg !30
  store i64 %"n.arg", i64* %"n"
  call void @"llvm.dbg.declare"(metadata i64* %"n", metadata !22, metadata !7), !dbg !23
  store i64 0, i64* %"a.addr", !dbg !24
  call void @"llvm.dbg.declare"(metadata i64* %"a.addr", metadata !25, metadata !7), !dbg !26
  store i64 1, i64* %"b.addr", !dbg !27
  call void @"llvm.dbg.declare"(metadata i64* %"b.addr", metadata !28, metadata !7), !dbg !29
  %".9" = load i64, i64* %"n", !dbg !30
  store i64 0, i64* %"i", !dbg !30
  br label %"for.cond", !dbg !30
for.cond:
  %".12" = load i64, i64* %"i", !dbg !30
  %".13" = icmp slt i64 %".12", %".9" , !dbg !30
  br i1 %".13", label %"for.body", label %"for.end", !dbg !30
for.body:
  %".15" = load i64, i64* %"a.addr", !dbg !31
  %".16" = load i64, i64* %"b.addr", !dbg !31
  %".17" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".15", i64 %".16"), !dbg !31
  %".18" = extractvalue {i64, i1} %".17", 0 , !dbg !31
  %".19" = extractvalue {i64, i1} %".17", 1 , !dbg !31
  br i1 %".19", label %"arith.trap", label %"arith.ok", !dbg !31
for.incr:
  %".30" = load i64, i64* %"i", !dbg !33
  %".31" = add i64 %".30", 1, !dbg !33
  store i64 %".31", i64* %"i", !dbg !33
  br label %"for.cond", !dbg !33
for.end:
  %".34" = load i64, i64* %"a.addr", !dbg !34
  ret i64 %".34", !dbg !34
arith.ok:
  %".26" = load i64, i64* %"b.addr", !dbg !32
  store i64 %".26", i64* %"a.addr", !dbg !32
  store i64 %".18", i64* %"b.addr", !dbg !33
  br label %"for.incr", !dbg !33
arith.trap:
  %".21" = getelementptr [43 x i8], [43 x i8]* @".str.0", i64 0, i64 0 , !dbg !31
  %".22" = ptrtoint i8* %".21" to i64 , !dbg !31
  %".23" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".22", i64 42), !dbg !31
  %".24" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !31
  unreachable
}

define i64 @"mix__ff9282ec"(i64 %"x.arg", i64 %"y.arg") alignstack(16) "no-builtins" !dbg !19
{
entry:
  %"x" = alloca i64
  store i64 %"x.arg", i64* %"x"
  call void @"llvm.dbg.declare"(metadata i64* %"x", metadata !35, metadata !7), !dbg !36
  %"y" = alloca i64
  store i64 %"y.arg", i64* %"y"
  call void @"llvm.dbg.declare"(metadata i64* %"y", metadata !37, metadata !7), !dbg !36
  %".8" = load i64, i64* %"x", !dbg !38
  %".9" = load i64, i64* %"y", !dbg !38
  %".10" = icmp uge i64 7, 64 , !dbg !38
  br i1 %".10", label %"arith.trap", label %"arith.ok", !dbg !38
arith.ok:
  %".17" = shl i64 %".9", 7, !dbg !38
  %".18" = xor i64 %".8", %".17", !dbg !38
  %".19" = load i64, i64* %"y", !dbg !38
  %".20" = icmp uge i64 3, 64 , !dbg !38
  br i1 %".20", label %"arith.trap.1", label %"arith.ok.1", !dbg !38
arith.trap:
  %".12" = getelementptr [52 x i8], [52 x i8]* @".str.1", i64 0, i64 0 , !dbg !38
  %".13" = ptrtoint i8* %".12" to i64 , !dbg !38
  %".14" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".13", i64 51), !dbg !38
  %".15" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !38
  unreachable
arith.ok.1:
  %".27" = lshr i64 %".19", 3, !dbg !38
  %".28" = add i64 %".18", %".27", !dbg !38
  %".29" = mul i64 %".28", 11400714819323198485, !dbg !38
  ret i64 %".29", !dbg !38
arith.trap.1:
  %".22" = getelementptr [52 x i8], [52 x i8]* @".str.2", i64 0, i64 0 , !dbg !38
  %".23" = ptrtoint i8* %".22" to i64 , !dbg !38
  %".24" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".23", i64 51), !dbg !38
  %".25" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !38
  unreachable
}

define i32 @"main"() alignstack(16) "no-builtins" !dbg !20
{
entry:
  %"sum.addr" = alloca i64, !dbg !41
  %"i" = alloca i64, !dbg !44
  %"h.addr" = alloca i64, !dbg !47
  %"i.1" = alloca i64, !dbg !50
  %".2" = getelementptr [29 x i8], [29 x i8]* @".str.3", i64 0, i64 0 , !dbg !39
  %".3" = insertvalue %"StrView" undef, i8* %".2", 0 , !dbg !39
  %".4" = insertvalue %"StrView" %".3", i64 28, 1 , !dbg !39
  %".5" = call i32 @"say__ff9282ec"(%"StrView" %".4"), !dbg !39
  %".6" = call i64 @"fib__ff9282ec"(i64 50), !dbg !40
  %".7" = call i32 @"rt_hex"(i64 %".6"), !dbg !40
  store i64 0, i64* %"sum.addr", !dbg !41
  call void @"llvm.dbg.declare"(metadata i64* %"sum.addr", metadata !42, metadata !7), !dbg !43
  store i64 0, i64* %"i", !dbg !44
  br label %"for.cond", !dbg !44
for.cond:
  %".12" = load i64, i64* %"i", !dbg !44
  %".13" = icmp slt i64 %".12", 1000 , !dbg !44
  br i1 %".13", label %"for.body", label %"for.end", !dbg !44
for.body:
  %".15" = load i64, i64* %"sum.addr", !dbg !45
  %".16" = load i64, i64* %"i", !dbg !45
  %".17" = load i64, i64* %"i", !dbg !45
  %".18" = call {i64, i1} @"llvm.smul.with.overflow.i64"(i64 %".16", i64 %".17"), !dbg !45
  %".19" = extractvalue {i64, i1} %".18", 0 , !dbg !45
  %".20" = extractvalue {i64, i1} %".18", 1 , !dbg !45
  br i1 %".20", label %"arith.trap", label %"arith.ok", !dbg !45
for.incr:
  %".92" = load i64, i64* %"i", !dbg !45
  %".93" = add i64 %".92", 1, !dbg !45
  store i64 %".93", i64* %"i", !dbg !45
  br label %"for.cond", !dbg !45
for.end:
  %".96" = load i64, i64* %"sum.addr", !dbg !46
  %".97" = call i32 @"rt_hex"(i64 %".96"), !dbg !46
  store i64 1, i64* %"h.addr", !dbg !47
  call void @"llvm.dbg.declare"(metadata i64* %"h.addr", metadata !48, metadata !7), !dbg !49
  store i64 0, i64* %"i.1", !dbg !50
  br label %"for.cond.1", !dbg !50
arith.ok:
  %".27" = load i64, i64* %"i", !dbg !45
  %".28" = icmp eq i64 3, 0 , !dbg !45
  br i1 %".28", label %"arith.trap.1", label %"arith.ok.1", !dbg !45
arith.trap:
  %".22" = getelementptr [43 x i8], [43 x i8]* @".str.4", i64 0, i64 0 , !dbg !45
  %".23" = ptrtoint i8* %".22" to i64 , !dbg !45
  %".24" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".23", i64 42), !dbg !45
  %".25" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !45
  unreachable
arith.ok.1:
  %".35" = icmp eq i64 %".27", -9223372036854775808 , !dbg !45
  %".36" = icmp eq i64 3, -1 , !dbg !45
  %".37" = and i1 %".35", %".36", !dbg !45
  br i1 %".37", label %"arith.trap.2", label %"arith.ok.2", !dbg !45
arith.trap.1:
  %".30" = getelementptr [43 x i8], [43 x i8]* @".str.5", i64 0, i64 0 , !dbg !45
  %".31" = ptrtoint i8* %".30" to i64 , !dbg !45
  %".32" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".31", i64 42), !dbg !45
  %".33" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !45
  unreachable
arith.ok.2:
  %".44" = sdiv i64 %".27", 3, !dbg !45
  %".45" = call {i64, i1} @"llvm.ssub.with.overflow.i64"(i64 %".19", i64 %".44"), !dbg !45
  %".46" = extractvalue {i64, i1} %".45", 0 , !dbg !45
  %".47" = extractvalue {i64, i1} %".45", 1 , !dbg !45
  br i1 %".47", label %"arith.trap.3", label %"arith.ok.3", !dbg !45
arith.trap.2:
  %".39" = getelementptr [43 x i8], [43 x i8]* @".str.6", i64 0, i64 0 , !dbg !45
  %".40" = ptrtoint i8* %".39" to i64 , !dbg !45
  %".41" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".40", i64 42), !dbg !45
  %".42" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !45
  unreachable
arith.ok.3:
  %".54" = load i64, i64* %"i", !dbg !45
  %".55" = icmp eq i64 7, 0 , !dbg !45
  br i1 %".55", label %"arith.trap.4", label %"arith.ok.4", !dbg !45
arith.trap.3:
  %".49" = getelementptr [43 x i8], [43 x i8]* @".str.7", i64 0, i64 0 , !dbg !45
  %".50" = ptrtoint i8* %".49" to i64 , !dbg !45
  %".51" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".50", i64 42), !dbg !45
  %".52" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !45
  unreachable
arith.ok.4:
  %".62" = icmp eq i64 %".54", -9223372036854775808 , !dbg !45
  %".63" = icmp eq i64 7, -1 , !dbg !45
  %".64" = and i1 %".62", %".63", !dbg !45
  br i1 %".64", label %"arith.trap.5", label %"arith.ok.5", !dbg !45
arith.trap.4:
  %".57" = getelementptr [43 x i8], [43 x i8]* @".str.8", i64 0, i64 0 , !dbg !45
  %".58" = ptrtoint i8* %".57" to i64 , !dbg !45
  %".59" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".58", i64 42), !dbg !45
  %".60" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !45
  unreachable
arith.ok.5:
  %".71" = srem i64 %".54", 7, !dbg !45
  %".72" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".46", i64 %".71"), !dbg !45
  %".73" = extractvalue {i64, i1} %".72", 0 , !dbg !45
  %".74" = extractvalue {i64, i1} %".72", 1 , !dbg !45
  br i1 %".74", label %"arith.trap.6", label %"arith.ok.6", !dbg !45
arith.trap.5:
  %".66" = getelementptr [43 x i8], [43 x i8]* @".str.9", i64 0, i64 0 , !dbg !45
  %".67" = ptrtoint i8* %".66" to i64 , !dbg !45
  %".68" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".67", i64 42), !dbg !45
  %".69" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !45
  unreachable
arith.ok.6:
  %".81" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".15", i64 %".73"), !dbg !45
  %".82" = extractvalue {i64, i1} %".81", 0 , !dbg !45
  %".83" = extractvalue {i64, i1} %".81", 1 , !dbg !45
  br i1 %".83", label %"arith.trap.7", label %"arith.ok.7", !dbg !45
arith.trap.6:
  %".76" = getelementptr [43 x i8], [43 x i8]* @".str.10", i64 0, i64 0 , !dbg !45
  %".77" = ptrtoint i8* %".76" to i64 , !dbg !45
  %".78" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".77", i64 42), !dbg !45
  %".79" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !45
  unreachable
arith.ok.7:
  store i64 %".82", i64* %"sum.addr", !dbg !45
  br label %"for.incr", !dbg !45
arith.trap.7:
  %".85" = getelementptr [42 x i8], [42 x i8]* @".str.11", i64 0, i64 0 , !dbg !45
  %".86" = ptrtoint i8* %".85" to i64 , !dbg !45
  %".87" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".86", i64 41), !dbg !45
  %".88" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !45
  unreachable
for.cond.1:
  %".102" = load i64, i64* %"i.1", !dbg !50
  %".103" = icmp slt i64 %".102", 64 , !dbg !50
  br i1 %".103", label %"for.body.1", label %"for.end.1", !dbg !50
for.body.1:
  %".105" = load i64, i64* %"h.addr", !dbg !51
  %".106" = load i64, i64* %"i.1", !dbg !51
  %".107" = call i64 @"mix__ff9282ec"(i64 %".105", i64 %".106"), !dbg !51
  store i64 %".107", i64* %"h.addr", !dbg !51
  br label %"for.incr.1", !dbg !51
for.incr.1:
  %".110" = load i64, i64* %"i.1", !dbg !51
  %".111" = add i64 %".110", 1, !dbg !51
  store i64 %".111", i64* %"i.1", !dbg !51
  br label %"for.cond.1", !dbg !51
for.end.1:
  %".114" = load i64, i64* %"h.addr", !dbg !52
  %".115" = call i32 @"rt_hex"(i64 %".114"), !dbg !52
  %".116" = load i64, i64* %"sum.addr", !dbg !53
  %".117" = icmp eq i64 100, 0 , !dbg !53
  br i1 %".117", label %"arith.trap.8", label %"arith.ok.8", !dbg !53
arith.ok.8:
  %".124" = icmp eq i64 %".116", -9223372036854775808 , !dbg !53
  %".125" = icmp eq i64 100, -1 , !dbg !53
  %".126" = and i1 %".124", %".125", !dbg !53
  br i1 %".126", label %"arith.trap.9", label %"arith.ok.9", !dbg !53
arith.trap.8:
  %".119" = getelementptr [42 x i8], [42 x i8]* @".str.12", i64 0, i64 0 , !dbg !53
  %".120" = ptrtoint i8* %".119" to i64 , !dbg !53
  %".121" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".120", i64 41), !dbg !53
  %".122" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !53
  unreachable
arith.ok.9:
  %".133" = srem i64 %".116", 100, !dbg !53
  %".134" = trunc i64 %".133" to i32 , !dbg !53
  ret i32 %".134", !dbg !53
arith.trap.9:
  %".128" = getelementptr [42 x i8], [42 x i8]* @".str.13", i64 0, i64 0 , !dbg !53
  %".129" = ptrtoint i8* %".128" to i64 , !dbg !53
  %".130" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".129", i64 41), !dbg !53
  %".131" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !53
  unreachable
}

declare {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.0" = private constant [43 x i8] c"hello.ritz:12:22: integer overflow in `+`\0a\00"
@".str.1" = private constant [52 x i8] c"hello.ritz:18:12: shift count out of range in `<<`\0a\00"
@".str.2" = private constant [52 x i8] c"hello.ritz:18:25: shift count out of range in `>>`\0a\00"
@".str.3" = private constant [29 x i8] c"hello from the rllvm corpus\0a\00"
declare {i64, i1} @"llvm.smul.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.4" = private constant [43 x i8] c"hello.ritz:25:16: integer overflow in `*`\0a\00"
@".str.5" = private constant [43 x i8] c"hello.ritz:25:25: division by zero in `/`\0a\00"
@".str.6" = private constant [43 x i8] c"hello.ritz:25:25: integer overflow in `/`\0a\00"
declare {i64, i1} @"llvm.ssub.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.7" = private constant [43 x i8] c"hello.ritz:25:16: integer overflow in `-`\0a\00"
@".str.8" = private constant [43 x i8] c"hello.ritz:25:35: division by zero in `%`\0a\00"
@".str.9" = private constant [43 x i8] c"hello.ritz:25:35: integer overflow in `%`\0a\00"
@".str.10" = private constant [43 x i8] c"hello.ritz:25:16: integer overflow in `+`\0a\00"
@".str.11" = private constant [42 x i8] c"hello.ritz:25:9: integer overflow in `+`\0a\00"
@".str.12" = private constant [42 x i8] c"hello.ritz:31:6: division by zero in `%`\0a\00"
@".str.13" = private constant [42 x i8] c"hello.ritz:31:6: integer overflow in `%`\0a\00"
!llvm.dbg.cu = !{ !1 }
!llvm.module.flags = !{ !5, !6 }
!0 = !DIFile(directory: "projects/rllvm/corpus-src/hosted", filename: "hello.ritz")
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
!17 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 5, name: "say", scopeLine: 5, type: !4, unit: !1)
!18 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 8, name: "fib", scopeLine: 8, type: !4, unit: !1)
!19 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 17, name: "mix", scopeLine: 17, type: !4, unit: !1)
!20 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 20, name: "main", scopeLine: 20, type: !4, unit: !1)
!21 = !DILocation(column: 5, line: 6, scope: !17)
!22 = !DILocalVariable(file: !0, line: 8, name: "n", scope: !18, type: !11)
!23 = !DILocation(column: 1, line: 8, scope: !18)
!24 = !DILocation(column: 5, line: 9, scope: !18)
!25 = !DILocalVariable(file: !0, line: 9, name: "a", scope: !18, type: !11)
!26 = !DILocation(column: 1, line: 9, scope: !18)
!27 = !DILocation(column: 5, line: 10, scope: !18)
!28 = !DILocalVariable(file: !0, line: 10, name: "b", scope: !18, type: !11)
!29 = !DILocation(column: 1, line: 10, scope: !18)
!30 = !DILocation(column: 5, line: 11, scope: !18)
!31 = !DILocation(column: 9, line: 12, scope: !18)
!32 = !DILocation(column: 9, line: 13, scope: !18)
!33 = !DILocation(column: 9, line: 14, scope: !18)
!34 = !DILocation(column: 5, line: 15, scope: !18)
!35 = !DILocalVariable(file: !0, line: 17, name: "x", scope: !19, type: !15)
!36 = !DILocation(column: 1, line: 17, scope: !19)
!37 = !DILocalVariable(file: !0, line: 17, name: "y", scope: !19, type: !15)
!38 = !DILocation(column: 7, line: 18, scope: !19)
!39 = !DILocation(column: 5, line: 21, scope: !20)
!40 = !DILocation(column: 5, line: 22, scope: !20)
!41 = !DILocation(column: 5, line: 23, scope: !20)
!42 = !DILocalVariable(file: !0, line: 23, name: "sum", scope: !20, type: !11)
!43 = !DILocation(column: 1, line: 23, scope: !20)
!44 = !DILocation(column: 5, line: 24, scope: !20)
!45 = !DILocation(column: 9, line: 25, scope: !20)
!46 = !DILocation(column: 5, line: 26, scope: !20)
!47 = !DILocation(column: 5, line: 27, scope: !20)
!48 = !DILocalVariable(file: !0, line: 27, name: "h", scope: !20, type: !15)
!49 = !DILocation(column: 1, line: 27, scope: !20)
!50 = !DILocation(column: 5, line: 28, scope: !20)
!51 = !DILocation(column: 9, line: 29, scope: !20)
!52 = !DILocation(column: 5, line: 30, scope: !20)
!53 = !DILocation(column: 6, line: 31, scope: !20)