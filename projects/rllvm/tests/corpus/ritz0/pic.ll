; Ritz compiled module
; ModuleID = "ritz_module_1"
target triple = "x86_64-unknown-none"
target datalayout = ""

%"StrView" = type {i8*, i64}
declare void @"llvm.dbg.declare"(metadata %".1", metadata %".2", metadata %".3")

declare external i64 @"rt_tick"(i64 %".1") "no-builtins"

@"rt_ticks" = external global i64
@"g_value" = internal global i64 41
@"g_table" = internal global [4 x i64] [i64 10, i64 20, i64 30, i64 40]
@"g_names" = internal global [2 x %"StrView"] [%"StrView" {i8* bitcast ([6 x i8]* @".str.cinit.0" to i8*), i64 5}, %"StrView" {i8* bitcast ([5 x i8]* @".str.cinit.1" to i8*), i64 4}]
@".str.cinit.0" = internal constant [6 x i8] c"alpha\00"
@".str.cinit.1" = internal constant [5 x i8] c"beta\00"
define i64 @"sum_table__d8cb3b5b"() alignstack(16) "no-builtins" !dbg !17
{
entry:
  %"s.addr" = alloca i64, !dbg !19
  %"i" = alloca i64, !dbg !22
  store i64 0, i64* %"s.addr", !dbg !19
  call void @"llvm.dbg.declare"(metadata i64* %"s.addr", metadata !20, metadata !7), !dbg !21
  store i64 0, i64* %"i", !dbg !22
  br label %"for.cond", !dbg !22
for.cond:
  %".6" = load i64, i64* %"i", !dbg !22
  %".7" = icmp slt i64 %".6", 4 , !dbg !22
  br i1 %".7", label %"for.body", label %"for.end", !dbg !22
for.body:
  %".9" = load i64, i64* %"s.addr", !dbg !23
  %".10" = load i64, i64* %"i", !dbg !23
  %".11" = getelementptr [4 x i64], [4 x i64]* @"g_table", i32 0, i64 %".10" , !dbg !23
  %".12" = load i64, i64* %".11", !dbg !23
  %".13" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".9", i64 %".12"), !dbg !23
  %".14" = extractvalue {i64, i1} %".13", 0 , !dbg !23
  %".15" = extractvalue {i64, i1} %".13", 1 , !dbg !23
  br i1 %".15", label %"arith.trap", label %"arith.ok", !dbg !23
for.incr:
  %".24" = load i64, i64* %"i", !dbg !23
  %".25" = add i64 %".24", 1, !dbg !23
  store i64 %".25", i64* %"i", !dbg !23
  br label %"for.cond", !dbg !23
for.end:
  %".28" = load i64, i64* %"s.addr", !dbg !24
  ret i64 %".28", !dbg !24
arith.ok:
  store i64 %".14", i64* %"s.addr", !dbg !23
  br label %"for.incr", !dbg !23
arith.trap:
  %".17" = getelementptr [40 x i8], [40 x i8]* @".str.2", i64 0, i64 0 , !dbg !23
  %".18" = ptrtoint i8* %".17" to i64 , !dbg !23
  %".19" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".18", i64 39), !dbg !23
  %".20" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !23
  unreachable
}

define i32 @"main"() alignstack(16) "no-builtins" !dbg !18
{
entry:
  %".2" = load i64, i64* @"g_value", !dbg !25
  %".3" = getelementptr [2 x %"StrView"], [2 x %"StrView"]* @"g_names", i32 0, i64 1 , !dbg !25
  %".4" = load %"StrView", %"StrView"* %".3", !dbg !25
  %".5" = extractvalue %"StrView" %".4", 1 , !dbg !25
  %".6" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".2", i64 %".5"), !dbg !25
  %".7" = extractvalue {i64, i1} %".6", 0 , !dbg !25
  %".8" = extractvalue {i64, i1} %".6", 1 , !dbg !25
  br i1 %".8", label %"arith.trap", label %"arith.ok", !dbg !25
arith.ok:
  store i64 %".7", i64* @"g_value", !dbg !25
  %".16" = load i64, i64* @"rt_ticks", !dbg !26
  %".17" = call i64 @"sum_table__d8cb3b5b"(), !dbg !26
  %".18" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".16", i64 %".17"), !dbg !26
  %".19" = extractvalue {i64, i1} %".18", 0 , !dbg !26
  %".20" = extractvalue {i64, i1} %".18", 1 , !dbg !26
  br i1 %".20", label %"arith.trap.1", label %"arith.ok.1", !dbg !26
arith.trap:
  %".10" = getelementptr [41 x i8], [41 x i8]* @".str.3", i64 0, i64 0 , !dbg !25
  %".11" = ptrtoint i8* %".10" to i64 , !dbg !25
  %".12" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".11", i64 40), !dbg !25
  %".13" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !25
  unreachable
arith.ok.1:
  store i64 %".19", i64* @"rt_ticks", !dbg !26
  %".28" = load i64, i64* @"g_value", !dbg !27
  %".29" = call i64 @"rt_tick"(i64 %".28"), !dbg !27
  %".30" = trunc i64 %".29" to i32 , !dbg !27
  ret i32 %".30", !dbg !27
arith.trap.1:
  %".22" = getelementptr [41 x i8], [41 x i8]* @".str.4", i64 0, i64 0 , !dbg !26
  %".23" = ptrtoint i8* %".22" to i64 , !dbg !26
  %".24" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".23", i64 40), !dbg !26
  %".25" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !26
  unreachable
}

declare {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.2" = private constant [40 x i8] c"pic.ritz:14:9: integer overflow in `+`\0a\00"
@".str.3" = private constant [41 x i8] c"pic.ritz:18:15: integer overflow in `+`\0a\00"
@".str.4" = private constant [41 x i8] c"pic.ritz:19:16: integer overflow in `+`\0a\00"
!llvm.dbg.cu = !{ !1 }
!llvm.module.flags = !{ !5, !6 }
!0 = !DIFile(directory: "projects/rllvm/corpus-src/freestanding", filename: "pic.ritz")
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
!17 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 11, name: "sum_table", scopeLine: 11, type: !4, unit: !1)
!18 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 17, name: "main", scopeLine: 17, type: !4, unit: !1)
!19 = !DILocation(column: 5, line: 12, scope: !17)
!20 = !DILocalVariable(file: !0, line: 12, name: "s", scope: !17, type: !11)
!21 = !DILocation(column: 1, line: 12, scope: !17)
!22 = !DILocation(column: 5, line: 13, scope: !17)
!23 = !DILocation(column: 9, line: 14, scope: !17)
!24 = !DILocation(column: 5, line: 15, scope: !17)
!25 = !DILocation(column: 5, line: 18, scope: !18)
!26 = !DILocation(column: 5, line: 19, scope: !18)
!27 = !DILocation(column: 5, line: 20, scope: !18)