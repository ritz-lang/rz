; Ritz compiled module
; ModuleID = "ritz_module_1"
target triple = "x86_64-unknown-none"
target datalayout = ""

%"struct.ritz_module_1.Span$u8" = type {i8*, i64}
%"enum.ritz_module_1.Option$i64" = type {i8, [7 x i8], [8 x i8]}
%"enum.ritz_module_1.Option$SplitPair" = type {i8, [7 x i8], [32 x i8]}
%"enum.ritz_module_1.Option$u32" = type {i8, [3 x i8], [4 x i8]}
%"enum.ritz_module_1.Option$E1000ePart" = type {i8, [8 x i8]}
%"struct.ritz_module_1.DriverWindow" = type {i64, i32, i32, i32, i8, [3 x i8]}
%"struct.ritz_module_1.DriverBoot" = type {i32, i32, i64, i64, i64, i16, i16, i16, i16, [8 x %"struct.ritz_module_1.DriverWindow"]}
%"struct.ritz_module_1.ServiceBoot" = type {i32, i32, i64, i64, i64, i64, i64}
%"struct.ritz_module_1.FrameDesc" = type {i32, i32, i32, i32}
%"struct.ritz_module_1.SpscCtrl" = type {i64, [56 x i8], i64, [56 x i8], i32, [60 x i8]}
%"struct.ritz_module_1.NetInfo" = type {[6 x i8], i8, i8, i32}
%"struct.ritz_module_1.NetAddr" = type {[4 x i8], [4 x i8], [4 x i8], [4 x i8], i8, [7 x i8], i64}
%"struct.ritz_module_1.LinkSample" = type {i64, %"struct.ritz_module_1.NetInfo"}
%"struct.ritz_module_1.AddrSample" = type {i64, %"struct.ritz_module_1.NetAddr"}
%"struct.ritz_module_1.RxFrame" = type {%"struct.ritz_module_1.Span$u8", i32}
%"struct.ritz_module_1.TxFrame" = type {%"struct.ritz_module_1.Span$u8", i32}
%"struct.ritz_module_1.DmaRun" = type {i64, i64}
%"struct.ritz_module_1.PageSource" = type {i8* (i64)*, i32 (i8*, i64)*}
%"struct.ritz_module_1.Arena" = type {i8*, i64, i64}
%"struct.ritz_module_1.BlockHeader" = type {i64, %"struct.ritz_module_1.Allocator"*}
%"struct.ritz_module_1.FreeNode" = type {%"struct.ritz_module_1.FreeNode"*}
%"struct.ritz_module_1.SizeBin" = type {%"struct.ritz_module_1.FreeNode"*, i64, i8*, i64, %"struct.ritz_module_1.Heap"*}
%"struct.ritz_module_1.Heap" = type {[9 x %"struct.ritz_module_1.SizeBin"], i32, i1, %"struct.ritz_module_1.PageSource", %"struct.ritz_module_1.FreeNode"*, %"struct.ritz_module_1.LargeLink"*}
%"struct.ritz_module_1.LargeLink" = type {%"struct.ritz_module_1.LargeLink"*, %"struct.ritz_module_1.LargeLink"*, i64, i64}
%"struct.ritz_module_1.Allocator" = type {i8*, i8* (i8*, i64)*, i32 (i8*, i8*, i64)*}
%"struct.ritz_module_1.StrView" = type {i8*, i64}
%"struct.ritz_module_1.SplitPair" = type {%"struct.ritz_module_1.StrView", %"struct.ritz_module_1.StrView"}
%"struct.ritz_module_1.LineBounds" = type {i64, i64}
%"struct.ritz_module_1.MmioRegs" = type {i64}
%"struct.ritz_module_1.RxDesc" = type {i64, i16, i16, i8, i8, i16}
%"struct.ritz_module_1.TxDesc" = type {i64, i16, i8, i8, i8, i8, i16}
%"struct.ritz_module_1.E1000eDma" = type {%"struct.ritz_module_1.DmaRun", %"struct.ritz_module_1.DmaRun", %"struct.ritz_module_1.DmaRun", %"struct.ritz_module_1.DmaRun"}
%"struct.ritz_module_1.FreeBufs" = type {[32 x i32], i32}
%"struct.ritz_module_1.E1000eMsix" = type {i16, i16, i16}
%"enum.ritz_module_1.IrqOn" = type {i8}
%"enum.ritz_module_1.Ordering" = type {i8}
%"enum.ritz_module_1.E1000ePart" = type {i8, [1 x i8], [6 x i8]}
%"enum.ritz_module_1.PhyError" = type {i8}
%"enum.ritz_module_1.UpError" = type {i8, [1 x i8]}
declare void @"llvm.dbg.declare"(metadata %".1", metadata %".2", metadata %".3")

declare external i8* @"ritz_platform_page_map"(i64 %".1") "no-builtins"

declare external i32 @"ritz_platform_page_unmap"(i8* %".1", i64 %".2") "no-builtins"

declare external i32 @"ritz_platform_fatal"(i8* %".1", i64 %".2", i32 %".3") "no-builtins"

@"g_page_source" = external global %"struct.ritz_module_1.PageSource"
@"g_page_source_installed" = external global i1
@"g_alloc" = external global %"struct.ritz_module_1.Heap"
declare %"struct.ritz_module_1.PageSource" @"PageSource_set"(%"struct.ritz_module_1.PageSource" %".1") "no-builtins"

declare %"struct.ritz_module_1.Allocator" @"PageSource_allocator"(%"struct.ritz_module_1.PageSource"* %".1") "no-builtins"

declare i8* @"Arena_alloc"(%"struct.ritz_module_1.Arena"* %".1", i64 %".2") "no-builtins"

declare i8* @"Arena_alloc_zero"(%"struct.ritz_module_1.Arena"* %".1", i64 %".2") "no-builtins"

declare i8* @"Arena_alloc_array"(%"struct.ritz_module_1.Arena"* %".1", i64 %".2", i64 %".3") "no-builtins"

declare i32 @"Arena_reset"(%"struct.ritz_module_1.Arena"* %".1") "no-builtins"

declare i32 @"Arena_destroy"(%"struct.ritz_module_1.Arena"* %".1") "no-builtins"

declare i64 @"Arena_used"(%"struct.ritz_module_1.Arena"* %".1") "no-builtins"

declare i64 @"Arena_remaining"(%"struct.ritz_module_1.Arena"* %".1") "no-builtins"

declare i1 @"Arena_valid"(%"struct.ritz_module_1.Arena"* %".1") "no-builtins"

declare %"struct.ritz_module_1.Allocator" @"Arena_allocator"(%"struct.ritz_module_1.Arena"* %".1") "no-builtins"

declare i8* @"Allocator_malloc"(%"struct.ritz_module_1.Allocator"* %".1", i64 %".2") "no-builtins"

declare i32 @"Heap_init"(%"struct.ritz_module_1.Heap"* %".1", %"struct.ritz_module_1.PageSource" %".2") "no-builtins"

declare %"struct.ritz_module_1.Allocator" @"Heap_allocator"(%"struct.ritz_module_1.Heap"* %".1") "no-builtins"

declare i32 @"Heap_destroy"(%"struct.ritz_module_1.Heap"* %".1") "no-builtins"

declare i1 @"Ordering_is_eq"(%"enum.ritz_module_1.Ordering" %".1") "no-builtins"

declare i1 @"Ordering_is_ne"(%"enum.ritz_module_1.Ordering" %".1") "no-builtins"

declare i1 @"Ordering_is_lt"(%"enum.ritz_module_1.Ordering" %".1") "no-builtins"

declare i1 @"Ordering_is_gt"(%"enum.ritz_module_1.Ordering" %".1") "no-builtins"

declare i1 @"Ordering_is_le"(%"enum.ritz_module_1.Ordering" %".1") "no-builtins"

declare i1 @"Ordering_is_ge"(%"enum.ritz_module_1.Ordering" %".1") "no-builtins"

declare %"enum.ritz_module_1.Ordering" @"Ordering_reverse"(%"enum.ritz_module_1.Ordering" %".1") "no-builtins"

declare %"enum.ritz_module_1.Ordering" @"i64_compare"(i64* %".1", i64* %".2") "no-builtins"

declare i64 @"StrView_len"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare i1 @"StrView_is_empty"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare i8 @"StrView_get"(%"struct.ritz_module_1.StrView" %".1", i64 %".2") "no-builtins"

declare i8* @"StrView_as_ptr"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare i1 @"StrView_eq"(%"struct.ritz_module_1.StrView" %".1", %"struct.ritz_module_1.StrView" %".2") "no-builtins"

declare %"enum.ritz_module_1.Ordering" @"StrView_cmp"(%"struct.ritz_module_1.StrView" %".1", %"struct.ritz_module_1.StrView" %".2") "no-builtins"

declare %"struct.ritz_module_1.StrView" @"StrView_slice"(%"struct.ritz_module_1.StrView" %".1", i64 %".2", i64 %".3") "no-builtins"

declare %"struct.ritz_module_1.StrView" @"StrView_take"(%"struct.ritz_module_1.StrView" %".1", i64 %".2") "no-builtins"

declare %"struct.ritz_module_1.StrView" @"StrView_skip"(%"struct.ritz_module_1.StrView" %".1", i64 %".2") "no-builtins"

declare i1 @"StrView_starts_with"(%"struct.ritz_module_1.StrView" %".1", %"struct.ritz_module_1.StrView" %".2") "no-builtins"

declare i1 @"StrView_ends_with"(%"struct.ritz_module_1.StrView" %".1", %"struct.ritz_module_1.StrView" %".2") "no-builtins"

declare i1 @"StrView_contains"(%"struct.ritz_module_1.StrView" %".1", %"struct.ritz_module_1.StrView" %".2") "no-builtins"

declare i64 @"StrView_find"(%"struct.ritz_module_1.StrView" %".1", %"struct.ritz_module_1.StrView" %".2") "no-builtins"

declare i64 @"StrView_rfind"(%"struct.ritz_module_1.StrView" %".1", %"struct.ritz_module_1.StrView" %".2") "no-builtins"

declare i64 @"StrView_find_byte"(%"struct.ritz_module_1.StrView" %".1", i8 %".2") "no-builtins"

declare %"enum.ritz_module_1.Option$i64" @"StrView_offset_of"(%"struct.ritz_module_1.StrView" %".1", %"struct.ritz_module_1.StrView" %".2") "no-builtins"

declare %"enum.ritz_module_1.Option$SplitPair" @"StrView_split_once"(%"struct.ritz_module_1.StrView" %".1", i8 %".2") "no-builtins"

declare %"struct.ritz_module_1.StrView" @"StrView_trim_start"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare %"struct.ritz_module_1.StrView" @"StrView_trim_end"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare %"struct.ritz_module_1.StrView" @"StrView_trim"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare %"struct.ritz_module_1.StrView" @"StrView_trim_start_byte"(%"struct.ritz_module_1.StrView" %".1", i8 %".2") "no-builtins"

declare %"struct.ritz_module_1.SplitPair" @"StrView_split_digits"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare %"enum.ritz_module_1.Option$i64" @"StrView_parse_i64"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare %"struct.ritz_module_1.StrView" @"Span$u8_as_strview"(%"struct.ritz_module_1.Span$u8"* %".1") "no-builtins"

declare i1 @"Span$u8_eq"(%"struct.ritz_module_1.Span$u8"* %".1", %"struct.ritz_module_1.Span$u8"* %".2") "no-builtins"

declare i1 @"Span$u8_contains"(%"struct.ritz_module_1.Span$u8"* %".1", %"struct.ritz_module_1.Span$u8"* %".2") "no-builtins"

declare i1 @"Span$u8_starts_with"(%"struct.ritz_module_1.Span$u8"* %".1", %"struct.ritz_module_1.Span$u8"* %".2") "no-builtins"

declare i1 @"Span$u8_ends_with"(%"struct.ritz_module_1.Span$u8"* %".1", %"struct.ritz_module_1.Span$u8"* %".2") "no-builtins"

declare i64 @"Span$u8_find"(%"struct.ritz_module_1.Span$u8"* %".1", %"struct.ritz_module_1.Span$u8"* %".2") "no-builtins"

declare i64 @"Span$u8_find_byte"(%"struct.ritz_module_1.Span$u8"* %".1", i8 %".2") "no-builtins"

declare %"enum.ritz_module_1.Ordering" @"Span$u8_cmp"(%"struct.ritz_module_1.Span$u8"* %".1", %"struct.ritz_module_1.Span$u8"* %".2") "no-builtins"

define i32 @"MmioRegs_rd"(%"struct.ritz_module_1.MmioRegs"* %"self.arg", i32 %"off.arg") alignstack(16) "no-builtins" !dbg !17
{
entry:
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.MmioRegs"* %"self.arg", metadata !80, metadata !7), !dbg !81
  %"off" = alloca i32
  store i32 %"off.arg", i32* %"off"
  call void @"llvm.dbg.declare"(metadata i32* %"off", metadata !82, metadata !7), !dbg !81
  %".7" = getelementptr %"struct.ritz_module_1.MmioRegs", %"struct.ritz_module_1.MmioRegs"* %"self.arg", i32 0, i32 0 , !dbg !83
  %".8" = load i64, i64* %".7", !dbg !83
  %".9" = load i32, i32* %"off", !dbg !83
  %".10" = zext i32 %".9" to i64 , !dbg !83
  %".11" = call {i64, i1} @"llvm.uadd.with.overflow.i64"(i64 %".8", i64 %".10"), !dbg !83
  %".12" = extractvalue {i64, i1} %".11", 0 , !dbg !83
  %".13" = extractvalue {i64, i1} %".11", 1 , !dbg !83
  br i1 %".13", label %"arith.trap", label %"arith.ok", !dbg !83
arith.ok:
  %".20" = inttoptr i64 %".12" to i32* , !dbg !83
  %".21" = load volatile i32, i32* %".20", !dbg !83
  ret i32 %".21", !dbg !83
arith.trap:
  %".15" = getelementptr [45 x i8], [45 x i8]* @".str.21", i64 0, i64 0 , !dbg !83
  %".16" = ptrtoint i8* %".15" to i64 , !dbg !83
  %".17" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".16", i64 44), !dbg !83
  %".18" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !83
  unreachable
}

define i32 @"MmioRegs_wr"(%"struct.ritz_module_1.MmioRegs"* %"self.arg", i32 %"off.arg", i32 %"v.arg") alignstack(16) "no-builtins" !dbg !18
{
entry:
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.MmioRegs"* %"self.arg", metadata !84, metadata !7), !dbg !85
  %"off" = alloca i32
  store i32 %"off.arg", i32* %"off"
  call void @"llvm.dbg.declare"(metadata i32* %"off", metadata !86, metadata !7), !dbg !85
  %"v" = alloca i32
  store i32 %"v.arg", i32* %"v"
  call void @"llvm.dbg.declare"(metadata i32* %"v", metadata !87, metadata !7), !dbg !85
  %".10" = getelementptr %"struct.ritz_module_1.MmioRegs", %"struct.ritz_module_1.MmioRegs"* %"self.arg", i32 0, i32 0 , !dbg !88
  %".11" = load i64, i64* %".10", !dbg !88
  %".12" = load i32, i32* %"off", !dbg !88
  %".13" = zext i32 %".12" to i64 , !dbg !88
  %".14" = call {i64, i1} @"llvm.uadd.with.overflow.i64"(i64 %".11", i64 %".13"), !dbg !88
  %".15" = extractvalue {i64, i1} %".14", 0 , !dbg !88
  %".16" = extractvalue {i64, i1} %".14", 1 , !dbg !88
  br i1 %".16", label %"arith.trap", label %"arith.ok", !dbg !88
arith.ok:
  %".23" = inttoptr i64 %".15" to i32* , !dbg !88
  %".24" = load i32, i32* %"v", !dbg !88
  store volatile i32 %".24", i32* %".23", !dbg !88
  ret i32 0, !dbg !88
arith.trap:
  %".18" = getelementptr [45 x i8], [45 x i8]* @".str.22", i64 0, i64 0 , !dbg !88
  %".19" = ptrtoint i8* %".18" to i64 , !dbg !88
  %".20" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".19", i64 44), !dbg !88
  %".21" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !88
  unreachable
}

define i32 @"FreeBufs_push"(%"struct.ritz_module_1.FreeBufs"* %"self.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !19
{
entry:
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.FreeBufs"* %"self.arg", metadata !91, metadata !7), !dbg !92
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !93, metadata !7), !dbg !92
  %".7" = getelementptr %"struct.ritz_module_1.FreeBufs", %"struct.ritz_module_1.FreeBufs"* %"self.arg", i32 0, i32 0 , !dbg !94
  %".8" = getelementptr %"struct.ritz_module_1.FreeBufs", %"struct.ritz_module_1.FreeBufs"* %"self.arg", i32 0, i32 1 , !dbg !94
  %".9" = load i32, i32* %".8", !dbg !94
  %".10" = getelementptr [32 x i32], [32 x i32]* %".7", i32 0, i32 %".9" , !dbg !94
  %".11" = load i32, i32* %"b", !dbg !94
  store i32 %".11", i32* %".10", !dbg !94
  %".13" = getelementptr %"struct.ritz_module_1.FreeBufs", %"struct.ritz_module_1.FreeBufs"* %"self.arg", i32 0, i32 1 , !dbg !95
  %".14" = load i32, i32* %".13", !dbg !95
  %".15" = call {i32, i1} @"llvm.uadd.with.overflow.i32"(i32 %".14", i32 1), !dbg !95
  %".16" = extractvalue {i32, i1} %".15", 0 , !dbg !95
  %".17" = extractvalue {i32, i1} %".15", 1 , !dbg !95
  br i1 %".17", label %"arith.trap", label %"arith.ok", !dbg !95
arith.ok:
  %".24" = getelementptr %"struct.ritz_module_1.FreeBufs", %"struct.ritz_module_1.FreeBufs"* %"self.arg", i32 0, i32 1 , !dbg !95
  store i32 %".16", i32* %".24", !dbg !95
  ret i32 0, !dbg !95
arith.trap:
  %".19" = getelementptr [45 x i8], [45 x i8]* @".str.23", i64 0, i64 0 , !dbg !95
  %".20" = ptrtoint i8* %".19" to i64 , !dbg !95
  %".21" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".20", i64 44), !dbg !95
  %".22" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !95
  unreachable
}

define %"enum.ritz_module_1.Option$u32" @"FreeBufs_pop"(%"struct.ritz_module_1.FreeBufs"* %"self.arg") alignstack(16) "no-builtins" !dbg !20
{
entry:
  %"None.alloca" = alloca %"enum.ritz_module_1.Option$u32", !dbg !99
  %"Some.alloca" = alloca %"enum.ritz_module_1.Option$u32", !dbg !101
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.FreeBufs"* %"self.arg", metadata !96, metadata !7), !dbg !97
  %".4" = getelementptr %"struct.ritz_module_1.FreeBufs", %"struct.ritz_module_1.FreeBufs"* %"self.arg", i32 0, i32 1 , !dbg !98
  %".5" = load i32, i32* %".4", !dbg !98
  %".6" = zext i32 %".5" to i64 , !dbg !98
  %".7" = icmp eq i64 %".6", 0 , !dbg !98
  br i1 %".7", label %"if.then", label %"if.end", !dbg !98
if.then:
  %".9" = getelementptr %"enum.ritz_module_1.Option$u32", %"enum.ritz_module_1.Option$u32"* %"None.alloca", i32 0, i32 0 , !dbg !99
  store i8 1, i8* %".9", !dbg !99
  %".11" = load %"enum.ritz_module_1.Option$u32", %"enum.ritz_module_1.Option$u32"* %"None.alloca", !dbg !99
  ret %"enum.ritz_module_1.Option$u32" %".11", !dbg !99
if.end:
  %".13" = getelementptr %"struct.ritz_module_1.FreeBufs", %"struct.ritz_module_1.FreeBufs"* %"self.arg", i32 0, i32 1 , !dbg !100
  %".14" = load i32, i32* %".13", !dbg !100
  %".15" = call {i32, i1} @"llvm.usub.with.overflow.i32"(i32 %".14", i32 1), !dbg !100
  %".16" = extractvalue {i32, i1} %".15", 0 , !dbg !100
  %".17" = extractvalue {i32, i1} %".15", 1 , !dbg !100
  br i1 %".17", label %"arith.trap", label %"arith.ok", !dbg !100
arith.ok:
  %".24" = getelementptr %"struct.ritz_module_1.FreeBufs", %"struct.ritz_module_1.FreeBufs"* %"self.arg", i32 0, i32 1 , !dbg !100
  store i32 %".16", i32* %".24", !dbg !100
  %".26" = getelementptr %"enum.ritz_module_1.Option$u32", %"enum.ritz_module_1.Option$u32"* %"Some.alloca", i32 0, i32 0 , !dbg !101
  store i8 0, i8* %".26", !dbg !101
  %".28" = getelementptr %"enum.ritz_module_1.Option$u32", %"enum.ritz_module_1.Option$u32"* %"Some.alloca", i32 0, i32 2 , !dbg !101
  %".29" = getelementptr %"struct.ritz_module_1.FreeBufs", %"struct.ritz_module_1.FreeBufs"* %"self.arg", i32 0, i32 1 , !dbg !101
  %".30" = load i32, i32* %".29", !dbg !101
  %".31" = getelementptr %"struct.ritz_module_1.FreeBufs", %"struct.ritz_module_1.FreeBufs"* %"self.arg", i32 0, i32 0 , !dbg !101
  %".32" = getelementptr [32 x i32], [32 x i32]* %".31", i32 0, i32 %".30" , !dbg !101
  %".33" = load i32, i32* %".32", !dbg !101
  %".34" = getelementptr [4 x i8], [4 x i8]* %".28", i32 0, i32 0 , !dbg !101
  %".35" = bitcast i8* %".34" to i32* , !dbg !101
  store i32 %".33", i32* %".35", !dbg !101
  %".37" = load %"enum.ritz_module_1.Option$u32", %"enum.ritz_module_1.Option$u32"* %"Some.alloca", !dbg !101
  ret %"enum.ritz_module_1.Option$u32" %".37", !dbg !101
arith.trap:
  %".19" = getelementptr [45 x i8], [45 x i8]* @".str.24", i64 0, i64 0 , !dbg !100
  %".20" = ptrtoint i8* %".19" to i64 , !dbg !100
  %".21" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".20", i64 44), !dbg !100
  %".22" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !100
  unreachable
}

declare %"struct.ritz_module_1.DriverBoot"* @"driver_boot_at"(i64 %".1") "no-builtins"

declare %"struct.ritz_module_1.ServiceBoot"* @"service_boot_at"(i64 %".1") "no-builtins"

declare i64* @"link_seq_word__72b904a8"(i64 %".1") "no-builtins"

declare %"struct.ritz_module_1.NetInfo"* @"link_info__72b904a8"(i64 %".1") "no-builtins"

declare i64 @"link_write_begin"(i64 %".1") "no-builtins"

declare i32 @"link_write_end"(i64 %".1", i64 %".2") "no-builtins"

declare i64 @"link_publish"(i64 %".1", %"struct.ritz_module_1.NetInfo"* %".2") "no-builtins"

declare i64 @"link_read_begin"(i64 %".1") "no-builtins"

declare %"struct.ritz_module_1.NetInfo" @"link_read_copy"(i64 %".1") "no-builtins"

declare i1 @"link_read_end"(i64 %".1", i64 %".2") "no-builtins"

declare %"struct.ritz_module_1.LinkSample" @"link_sample"(i64 %".1") "no-builtins"

declare %"struct.ritz_module_1.NetAddr"* @"addr_record__72b904a8"(i64 %".1") "no-builtins"

declare i64 @"addr_publish"(i64 %".1", %"struct.ritz_module_1.NetAddr"* %".2") "no-builtins"

declare %"struct.ritz_module_1.AddrSample" @"addr_sample"(i64 %".1") "no-builtins"

declare i1 @"isdigit"(i8 %".1") "no-builtins"

declare i1 @"isalpha"(i8 %".1") "no-builtins"

declare i1 @"isalnum"(i8 %".1") "no-builtins"

declare i1 @"isspace"(i8 %".1") "no-builtins"

declare i1 @"isupper"(i8 %".1") "no-builtins"

declare i1 @"islower"(i8 %".1") "no-builtins"

declare i8 @"toupper"(i8 %".1") "no-builtins"

declare i8 @"tolower"(i8 %".1") "no-builtins"

declare i8* @"memset"(i8* %".1", i8 %".2", i64 %".3") "no-builtins"

declare i8* @"memcpy"(i8* %".1", i8* %".2", i64 %".3") "no-builtins"

declare i32 @"memcmp"(i8* %".1", i8* %".2", i64 %".3") "no-builtins"

declare i32 @"bcmp"(i8* %".1", i8* %".2", i64 %".3") "no-builtins"

declare i8* @"memmove"(i8* %".1", i8* %".2", i64 %".3") "no-builtins"

declare i1 @"mmap_failed"(i8* %".1") "no-builtins"

declare i32 @"page_unmap_default__a7a0af7a"(i8* %".1", i64 %".2") "no-builtins"

declare i8* @"page_map_default__a7a0af7a"(i64 %".1") "no-builtins"

declare %"struct.ritz_module_1.PageSource" @"page_source_get"() "no-builtins"

declare i8* @"page_map__a7a0af7a"(i64 %".1") "no-builtins"

declare i32 @"page_unmap__a7a0af7a"(i8* %".1", i64 %".2") "no-builtins"

declare %"struct.ritz_module_1.Arena" @"arena_new"(i64 %".1") "no-builtins"

declare %"struct.ritz_module_1.Arena" @"arena_default"() "no-builtins"

declare i8* @"heap_alloc"(i64 %".1") "no-builtins"

declare i32 @"heap_free"(i8* %".1", i64 %".2") "no-builtins"

declare i8* @"heap_realloc"(i8* %".1", i64 %".2", i64 %".3") "no-builtins"

declare i32 @"memzero"(i8* %".1", i64 %".2") "no-builtins"

declare i32 @"secure_zero"(i8* %".1", i64 %".2") "no-builtins"

declare i8* @"heap_page_map__a7a0af7a"(%"struct.ritz_module_1.Heap"* %".1", i64 %".2") "no-builtins"

declare i32 @"heap_page_unmap__a7a0af7a"(%"struct.ritz_module_1.Heap"* %".1", i8* %".2", i64 %".3") "no-builtins"

declare i64 @"get_block_size__a7a0af7a"(i32 %".1") "no-builtins"

declare i32 @"get_size_class__a7a0af7a"(i64 %".1") "no-builtins"

declare i32 @"bin_init__a7a0af7a"(%"struct.ritz_module_1.SizeBin"* %".1", i64 %".2") "no-builtins"

declare i32 @"bin_new_slab__a7a0af7a"(%"struct.ritz_module_1.SizeBin"* %".1") "no-builtins"

declare i8* @"bin_carve__a7a0af7a"(%"struct.ritz_module_1.SizeBin"* %".1", i64 %".2") "no-builtins"

declare i8* @"bin_refill__a7a0af7a"(%"struct.ritz_module_1.SizeBin"* %".1", i64 %".2") "no-builtins" noinline

declare i8* @"bin_alloc__a7a0af7a"(%"struct.ritz_module_1.SizeBin"* %".1", i64 %".2") "no-builtins"

declare i32 @"bin_free__a7a0af7a"(%"struct.ritz_module_1.SizeBin"* %".1", i8* %".2") "no-builtins"

declare i32 @"heap_init_bins__a7a0af7a"(%"struct.ritz_module_1.Heap"* %".1") "no-builtins"

declare i32 @"heap_bind__a7a0af7a"(%"struct.ritz_module_1.Heap"* %".1") "no-builtins"

declare i32 @"alloc_init__a7a0af7a"() "no-builtins"

declare i8* @"malloc"(i64 %".1") "no-builtins"

declare i32 @"free"(i8* %".1") "no-builtins"

declare i8* @"realloc"(i8* %".1", i64 %".2") "no-builtins"

declare i8* @"calloc"(i64 %".1", i64 %".2") "no-builtins"

declare %"struct.ritz_module_1.Allocator"* @"allocator_of"(i8* %".1") "no-builtins"

declare i32 @"allocator_release__a7a0af7a"(%"struct.ritz_module_1.Allocator"* %".1", i8* %".2", i64 %".3") "no-builtins"

declare i8* @"realloc_owned__a7a0af7a"(%"struct.ritz_module_1.Allocator"* %".1", i8* %".2", i64 %".3", i64 %".4") "no-builtins"

declare i8* @"arena_allocator_alloc__a7a0af7a"(i8* %".1", i64 %".2") "no-builtins"

declare i32 @"arena_allocator_free__a7a0af7a"(i8* %".1", i8* %".2", i64 %".3") "no-builtins"

declare i8* @"pages_allocator_alloc__a7a0af7a"(i8* %".1", i64 %".2") "no-builtins"

declare i32 @"pages_allocator_free__a7a0af7a"(i8* %".1", i8* %".2", i64 %".3") "no-builtins"

declare i64 @"pages_round__a7a0af7a"(i64 %".1") "no-builtins"

declare i32 @"heap_class__a7a0af7a"(i64 %".1") "no-builtins"

declare i8* @"heap_allocator_alloc__a7a0af7a"(i8* %".1", i64 %".2") "no-builtins"

declare i32 @"heap_allocator_free__a7a0af7a"(i8* %".1", i8* %".2", i64 %".3") "no-builtins"

declare %"enum.ritz_module_1.Ordering" @"cmp_i64"(i64 %".1", i64 %".2") "no-builtins"

declare %"struct.ritz_module_1.StrView" @"strview_empty"() "no-builtins"

declare %"struct.ritz_module_1.StrView" @"strview_from_ptr"(i8* %".1", i64 %".2") "no-builtins"

declare %"struct.ritz_module_1.Span$u8" @"span_from_strview"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare %"struct.ritz_module_1.Span$u8" @"span_from_bytes"(i8* %".1", i64 %".2") "no-builtins"

declare %"struct.ritz_module_1.Span$u8" @"span_literal"(i8* %".1", i64 %".2") "no-builtins"

define i64 @"ring_bytes"() alignstack(16) "no-builtins" !dbg !21
{
entry:
  %".2" = zext i32 32 to i64 , !dbg !32
  %".3" = call {i64, i1} @"llvm.umul.with.overflow.i64"(i64 %".2", i64 16), !dbg !32
  %".4" = extractvalue {i64, i1} %".3", 0 , !dbg !32
  %".5" = extractvalue {i64, i1} %".3", 1 , !dbg !32
  br i1 %".5", label %"arith.trap", label %"arith.ok", !dbg !32
arith.ok:
  ret i64 %".4", !dbg !32
arith.trap:
  %".7" = getelementptr [44 x i8], [44 x i8]* @".str.0", i64 0, i64 0 , !dbg !32
  %".8" = ptrtoint i8* %".7" to i64 , !dbg !32
  %".9" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".8", i64 43), !dbg !32
  %".10" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !32
  unreachable
}

define i64 @"pool_bytes"() alignstack(16) "no-builtins" !dbg !22
{
entry:
  %".2" = zext i32 32 to i64 , !dbg !33
  %".3" = call {i64, i1} @"llvm.umul.with.overflow.i64"(i64 %".2", i64 2048), !dbg !33
  %".4" = extractvalue {i64, i1} %".3", 0 , !dbg !33
  %".5" = extractvalue {i64, i1} %".3", 1 , !dbg !33
  br i1 %".5", label %"arith.trap", label %"arith.ok", !dbg !33
arith.ok:
  ret i64 %".4", !dbg !33
arith.trap:
  %".7" = getelementptr [44 x i8], [44 x i8]* @".str.1", i64 0, i64 0 , !dbg !33
  %".8" = ptrtoint i8* %".7" to i64 , !dbg !33
  %".9" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".8", i64 43), !dbg !33
  %".10" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !33
  unreachable
}

define i64 @"buf_iova__efcca5f0"(%"struct.ritz_module_1.DmaRun" %"run.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !23
{
entry:
  %"run" = alloca %"struct.ritz_module_1.DmaRun"
  store %"struct.ritz_module_1.DmaRun" %"run.arg", %"struct.ritz_module_1.DmaRun"* %"run"
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.DmaRun"* %"run", metadata !35, metadata !7), !dbg !36
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !37, metadata !7), !dbg !36
  %".8" = getelementptr %"struct.ritz_module_1.DmaRun", %"struct.ritz_module_1.DmaRun"* %"run", i32 0, i32 1 , !dbg !38
  %".9" = load i64, i64* %".8", !dbg !38
  %".10" = load i32, i32* %"b", !dbg !38
  %".11" = zext i32 %".10" to i64 , !dbg !38
  %".12" = call {i64, i1} @"llvm.umul.with.overflow.i64"(i64 %".11", i64 2048), !dbg !38
  %".13" = extractvalue {i64, i1} %".12", 0 , !dbg !38
  %".14" = extractvalue {i64, i1} %".12", 1 , !dbg !38
  br i1 %".14", label %"arith.trap", label %"arith.ok", !dbg !38
arith.ok:
  %".21" = call {i64, i1} @"llvm.uadd.with.overflow.i64"(i64 %".9", i64 %".13"), !dbg !38
  %".22" = extractvalue {i64, i1} %".21", 0 , !dbg !38
  %".23" = extractvalue {i64, i1} %".21", 1 , !dbg !38
  br i1 %".23", label %"arith.trap.1", label %"arith.ok.1", !dbg !38
arith.trap:
  %".16" = getelementptr [45 x i8], [45 x i8]* @".str.2", i64 0, i64 0 , !dbg !38
  %".17" = ptrtoint i8* %".16" to i64 , !dbg !38
  %".18" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".17", i64 44), !dbg !38
  %".19" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !38
  unreachable
arith.ok.1:
  ret i64 %".22", !dbg !38
arith.trap.1:
  %".25" = getelementptr [44 x i8], [44 x i8]* @".str.3", i64 0, i64 0 , !dbg !38
  %".26" = ptrtoint i8* %".25" to i64 , !dbg !38
  %".27" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".26", i64 43), !dbg !38
  %".28" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !38
  unreachable
}

define %"struct.ritz_module_1.Span$u8" @"buf__efcca5f0"(%"struct.ritz_module_1.DmaRun" %"run.arg", i32 %"b.arg") alignstack(16) "no-builtins" !dbg !24
{
entry:
  %"run" = alloca %"struct.ritz_module_1.DmaRun"
  store %"struct.ritz_module_1.DmaRun" %"run.arg", %"struct.ritz_module_1.DmaRun"* %"run"
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.DmaRun"* %"run", metadata !39, metadata !7), !dbg !40
  %"b" = alloca i32
  store i32 %"b.arg", i32* %"b"
  call void @"llvm.dbg.declare"(metadata i32* %"b", metadata !41, metadata !7), !dbg !40
  %".8" = getelementptr %"struct.ritz_module_1.DmaRun", %"struct.ritz_module_1.DmaRun"* %"run", i32 0, i32 0 , !dbg !42
  %".9" = load i64, i64* %".8", !dbg !42
  %".10" = load i32, i32* %"b", !dbg !42
  %".11" = zext i32 %".10" to i64 , !dbg !42
  %".12" = call {i64, i1} @"llvm.umul.with.overflow.i64"(i64 %".11", i64 2048), !dbg !42
  %".13" = extractvalue {i64, i1} %".12", 0 , !dbg !42
  %".14" = extractvalue {i64, i1} %".12", 1 , !dbg !42
  br i1 %".14", label %"arith.trap", label %"arith.ok", !dbg !42
arith.ok:
  %".21" = call {i64, i1} @"llvm.uadd.with.overflow.i64"(i64 %".9", i64 %".13"), !dbg !42
  %".22" = extractvalue {i64, i1} %".21", 0 , !dbg !42
  %".23" = extractvalue {i64, i1} %".21", 1 , !dbg !42
  br i1 %".23", label %"arith.trap.1", label %"arith.ok.1", !dbg !42
arith.trap:
  %".16" = getelementptr [45 x i8], [45 x i8]* @".str.4", i64 0, i64 0 , !dbg !42
  %".17" = ptrtoint i8* %".16" to i64 , !dbg !42
  %".18" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".17", i64 44), !dbg !42
  %".19" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !42
  unreachable
arith.ok.1:
  %".30" = inttoptr i64 %".22" to i8* , !dbg !42
  %".31" = call %"struct.ritz_module_1.Span$u8" @"span_from_ptr$u8"(i8* %".30", i64 2048), !dbg !42
  ret %"struct.ritz_module_1.Span$u8" %".31", !dbg !42
arith.trap.1:
  %".25" = getelementptr [45 x i8], [45 x i8]* @".str.5", i64 0, i64 0 , !dbg !42
  %".26" = ptrtoint i8* %".25" to i64 , !dbg !42
  %".27" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".26", i64 44), !dbg !42
  %".28" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !42
  unreachable
}

define %"struct.ritz_module_1.E1000eMsix" @"e1000e_msix"(%"struct.ritz_module_1.DriverBoot" %"b.arg") alignstack(16) "no-builtins" !dbg !25
{
entry:
  %"b" = alloca %"struct.ritz_module_1.DriverBoot"
  store %"struct.ritz_module_1.DriverBoot" %"b.arg", %"struct.ritz_module_1.DriverBoot"* %"b"
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.DriverBoot"* %"b", metadata !44, metadata !7), !dbg !45
  %".5" = getelementptr %"struct.ritz_module_1.DriverBoot", %"struct.ritz_module_1.DriverBoot"* %"b", i32 0, i32 6 , !dbg !46
  %".6" = load i16, i16* %".5", !dbg !46
  %".7" = getelementptr %"struct.ritz_module_1.DriverBoot", %"struct.ritz_module_1.DriverBoot"* %"b", i32 0, i32 7 , !dbg !46
  %".8" = load i16, i16* %".7", !dbg !46
  %".9" = getelementptr %"struct.ritz_module_1.DriverBoot", %"struct.ritz_module_1.DriverBoot"* %"b", i32 0, i32 5 , !dbg !46
  %".10" = load i16, i16* %".9", !dbg !46
  %".11" = insertvalue %"struct.ritz_module_1.E1000eMsix" undef, i16 %".6", 0 , !dbg !46
  %".12" = insertvalue %"struct.ritz_module_1.E1000eMsix" %".11", i16 %".8", 1 , !dbg !46
  %".13" = insertvalue %"struct.ritz_module_1.E1000eMsix" %".12", i16 %".10", 2 , !dbg !46
  ret %"struct.ritz_module_1.E1000eMsix" %".13", !dbg !46
}

define i32 @"ivar_value"(%"struct.ritz_module_1.E1000eMsix" %"m.arg") alignstack(16) "no-builtins" !dbg !26
{
entry:
  %"m" = alloca %"struct.ritz_module_1.E1000eMsix"
  store %"struct.ritz_module_1.E1000eMsix" %"m.arg", %"struct.ritz_module_1.E1000eMsix"* %"m"
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.E1000eMsix"* %"m", metadata !48, metadata !7), !dbg !49
  %".5" = getelementptr %"struct.ritz_module_1.E1000eMsix", %"struct.ritz_module_1.E1000eMsix"* %"m", i32 0, i32 0 , !dbg !50
  %".6" = load i16, i16* %".5", !dbg !50
  %".7" = zext i16 %".6" to i32 , !dbg !50
  %".8" = and i32 %".7", 7, !dbg !50
  %".9" = or i32 8, %".8", !dbg !50
  %".10" = getelementptr %"struct.ritz_module_1.E1000eMsix", %"struct.ritz_module_1.E1000eMsix"* %"m", i32 0, i32 1 , !dbg !51
  %".11" = load i16, i16* %".10", !dbg !51
  %".12" = zext i16 %".11" to i32 , !dbg !51
  %".13" = and i32 %".12", 7, !dbg !51
  %".14" = or i32 8, %".13", !dbg !51
  %".15" = getelementptr %"struct.ritz_module_1.E1000eMsix", %"struct.ritz_module_1.E1000eMsix"* %"m", i32 0, i32 2 , !dbg !52
  %".16" = load i16, i16* %".15", !dbg !52
  %".17" = zext i16 %".16" to i32 , !dbg !52
  %".18" = and i32 %".17", 7, !dbg !52
  %".19" = or i32 8, %".18", !dbg !52
  %".20" = icmp uge i32 8, 32 , !dbg !53
  br i1 %".20", label %"arith.trap", label %"arith.ok", !dbg !53
arith.ok:
  %".27" = shl i32 %".14", 8, !dbg !53
  %".28" = or i32 %".9", %".27", !dbg !53
  %".29" = icmp uge i32 16, 32 , !dbg !53
  br i1 %".29", label %"arith.trap.1", label %"arith.ok.1", !dbg !53
arith.trap:
  %".22" = getelementptr [54 x i8], [54 x i8]* @".str.6", i64 0, i64 0 , !dbg !53
  %".23" = ptrtoint i8* %".22" to i64 , !dbg !53
  %".24" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".23", i64 53), !dbg !53
  %".25" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !53
  unreachable
arith.ok.1:
  %".36" = shl i32 %".19", 16, !dbg !53
  %".37" = or i32 %".28", %".36", !dbg !53
  %".38" = or i32 %".37", -2147483648, !dbg !53
  ret i32 %".38", !dbg !53
arith.trap.1:
  %".31" = getelementptr [54 x i8], [54 x i8]* @".str.7", i64 0, i64 0 , !dbg !53
  %".32" = ptrtoint i8* %".31" to i64 , !dbg !53
  %".33" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".32", i64 53), !dbg !53
  %".34" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !53
  unreachable
}

define %"enum.ritz_module_1.Option$E1000ePart" @"e1000e_part"(i16 %"device_id.arg", %"struct.ritz_module_1.DriverBoot" %"b.arg") alignstack(16) "no-builtins" !dbg !27
{
entry:
  %"device_id" = alloca i16
  %"Some.alloca" = alloca %"enum.ritz_module_1.Option$E1000ePart", !dbg !58
  %"I82574.alloca" = alloca %"enum.ritz_module_1.E1000ePart", !dbg !58
  %"Some.alloca.1" = alloca %"enum.ritz_module_1.Option$E1000ePart", !dbg !60
  %"PchLpt.alloca" = alloca %"enum.ritz_module_1.E1000ePart", !dbg !60
  %"None.alloca" = alloca %"enum.ritz_module_1.Option$E1000ePart", !dbg !61
  store i16 %"device_id.arg", i16* %"device_id"
  call void @"llvm.dbg.declare"(metadata i16* %"device_id", metadata !54, metadata !7), !dbg !55
  %"b" = alloca %"struct.ritz_module_1.DriverBoot"
  store %"struct.ritz_module_1.DriverBoot" %"b.arg", %"struct.ritz_module_1.DriverBoot"* %"b"
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.DriverBoot"* %"b", metadata !56, metadata !7), !dbg !55
  %".8" = load i16, i16* %"device_id", !dbg !57
  %".9" = icmp eq i16 %".8", 4307 , !dbg !57
  br i1 %".9", label %"if.then", label %"if.end", !dbg !57
if.then:
  %".11" = getelementptr %"enum.ritz_module_1.Option$E1000ePart", %"enum.ritz_module_1.Option$E1000ePart"* %"Some.alloca", i32 0, i32 0 , !dbg !58
  store i8 0, i8* %".11", !dbg !58
  %".13" = getelementptr %"enum.ritz_module_1.Option$E1000ePart", %"enum.ritz_module_1.Option$E1000ePart"* %"Some.alloca", i32 0, i32 1 , !dbg !58
  %".14" = getelementptr %"enum.ritz_module_1.E1000ePart", %"enum.ritz_module_1.E1000ePart"* %"I82574.alloca", i32 0, i32 0 , !dbg !58
  store i8 0, i8* %".14", !dbg !58
  %".16" = getelementptr %"enum.ritz_module_1.E1000ePart", %"enum.ritz_module_1.E1000ePart"* %"I82574.alloca", i32 0, i32 2 , !dbg !58
  %".17" = load %"struct.ritz_module_1.DriverBoot", %"struct.ritz_module_1.DriverBoot"* %"b", !dbg !58
  %".18" = call %"struct.ritz_module_1.E1000eMsix" @"e1000e_msix"(%"struct.ritz_module_1.DriverBoot" %".17"), !dbg !58
  %".19" = getelementptr [6 x i8], [6 x i8]* %".16", i32 0, i32 0 , !dbg !58
  %".20" = bitcast i8* %".19" to %"struct.ritz_module_1.E1000eMsix"* , !dbg !58
  store %"struct.ritz_module_1.E1000eMsix" %".18", %"struct.ritz_module_1.E1000eMsix"* %".20", !dbg !58
  %".22" = load %"enum.ritz_module_1.E1000ePart", %"enum.ritz_module_1.E1000ePart"* %"I82574.alloca", !dbg !58
  %".23" = getelementptr [8 x i8], [8 x i8]* %".13", i32 0, i32 0 , !dbg !58
  %".24" = bitcast i8* %".23" to %"enum.ritz_module_1.E1000ePart"* , !dbg !58
  store %"enum.ritz_module_1.E1000ePart" %".22", %"enum.ritz_module_1.E1000ePart"* %".24", !dbg !58
  %".26" = load %"enum.ritz_module_1.Option$E1000ePart", %"enum.ritz_module_1.Option$E1000ePart"* %"Some.alloca", !dbg !58
  ret %"enum.ritz_module_1.Option$E1000ePart" %".26", !dbg !58
if.end:
  %".28" = load i16, i16* %"device_id", !dbg !59
  %".29" = icmp eq i16 %".28", 5537 , !dbg !59
  br i1 %".29", label %"if.then.1", label %"if.end.1", !dbg !59
if.then.1:
  %".31" = getelementptr %"enum.ritz_module_1.Option$E1000ePart", %"enum.ritz_module_1.Option$E1000ePart"* %"Some.alloca.1", i32 0, i32 0 , !dbg !60
  store i8 0, i8* %".31", !dbg !60
  %".33" = getelementptr %"enum.ritz_module_1.Option$E1000ePart", %"enum.ritz_module_1.Option$E1000ePart"* %"Some.alloca.1", i32 0, i32 1 , !dbg !60
  %".34" = getelementptr %"enum.ritz_module_1.E1000ePart", %"enum.ritz_module_1.E1000ePart"* %"PchLpt.alloca", i32 0, i32 0 , !dbg !60
  store i8 1, i8* %".34", !dbg !60
  %".36" = load %"enum.ritz_module_1.E1000ePart", %"enum.ritz_module_1.E1000ePart"* %"PchLpt.alloca", !dbg !60
  %".37" = getelementptr [8 x i8], [8 x i8]* %".33", i32 0, i32 0 , !dbg !60
  %".38" = bitcast i8* %".37" to %"enum.ritz_module_1.E1000ePart"* , !dbg !60
  store %"enum.ritz_module_1.E1000ePart" %".36", %"enum.ritz_module_1.E1000ePart"* %".38", !dbg !60
  %".40" = load %"enum.ritz_module_1.Option$E1000ePart", %"enum.ritz_module_1.Option$E1000ePart"* %"Some.alloca.1", !dbg !60
  ret %"enum.ritz_module_1.Option$E1000ePart" %".40", !dbg !60
if.end.1:
  %".42" = getelementptr %"enum.ritz_module_1.Option$E1000ePart", %"enum.ritz_module_1.Option$E1000ePart"* %"None.alloca", i32 0, i32 0 , !dbg !61
  store i8 1, i8* %".42", !dbg !61
  %".44" = load %"enum.ritz_module_1.Option$E1000ePart", %"enum.ritz_module_1.Option$E1000ePart"* %"None.alloca", !dbg !61
  ret %"enum.ritz_module_1.Option$E1000ePart" %".44", !dbg !61
}

define %"struct.ritz_module_1.StrView" @"phy_error_name"(%"enum.ritz_module_1.PhyError" %"e.arg") alignstack(16) "no-builtins" !dbg !28
{
entry:
  %"e" = alloca %"enum.ritz_module_1.PhyError"
  %"match.enum" = alloca %"enum.ritz_module_1.PhyError", !dbg !62
  store %"enum.ritz_module_1.PhyError" %"e.arg", %"enum.ritz_module_1.PhyError"* %"e"
  %".4" = load %"enum.ritz_module_1.PhyError", %"enum.ritz_module_1.PhyError"* %"e", !dbg !62
  store %"enum.ritz_module_1.PhyError" %".4", %"enum.ritz_module_1.PhyError"* %"match.enum", !dbg !62
  %".6" = getelementptr %"enum.ritz_module_1.PhyError", %"enum.ritz_module_1.PhyError"* %"match.enum", i32 0, i32 0 , !dbg !62
  %".7" = load i8, i8* %".6", !dbg !62
  switch i8 %".7", label %"match.unreachable" [i8 0, label %"match.arm.0" i8 1, label %"match.arm.1" i8 2, label %"match.arm.2" i8 3, label %"match.arm.3" i8 4, label %"match.arm.4"]  , !dbg !62
match.arm.0:
  %".10" = getelementptr [43 x i8], [43 x i8]* @".str.8", i64 0, i64 0 , !dbg !62
  %".11" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".10", 0 , !dbg !62
  %".12" = insertvalue %"struct.ritz_module_1.StrView" %".11", i64 42, 1 , !dbg !62
  br label %"match.merge", !dbg !62
match.arm.1:
  %".14" = getelementptr [47 x i8], [47 x i8]* @".str.9", i64 0, i64 0 , !dbg !62
  %".15" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".14", 0 , !dbg !62
  %".16" = insertvalue %"struct.ritz_module_1.StrView" %".15", i64 46, 1 , !dbg !62
  br label %"match.merge", !dbg !62
match.arm.2:
  %".18" = getelementptr [22 x i8], [22 x i8]* @".str.10", i64 0, i64 0 , !dbg !62
  %".19" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".18", 0 , !dbg !62
  %".20" = insertvalue %"struct.ritz_module_1.StrView" %".19", i64 21, 1 , !dbg !62
  br label %"match.merge", !dbg !62
match.arm.3:
  %".22" = getelementptr [23 x i8], [23 x i8]* @".str.11", i64 0, i64 0 , !dbg !62
  %".23" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".22", 0 , !dbg !62
  %".24" = insertvalue %"struct.ritz_module_1.StrView" %".23", i64 22, 1 , !dbg !62
  br label %"match.merge", !dbg !62
match.arm.4:
  %".26" = getelementptr [24 x i8], [24 x i8]* @".str.12", i64 0, i64 0 , !dbg !62
  %".27" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".26", 0 , !dbg !62
  %".28" = insertvalue %"struct.ritz_module_1.StrView" %".27", i64 23, 1 , !dbg !62
  br label %"match.merge", !dbg !62
match.merge:
  %".30" = phi  %"struct.ritz_module_1.StrView" [%".12", %"match.arm.0"], [%".16", %"match.arm.1"], [%".20", %"match.arm.2"], [%".24", %"match.arm.3"], [%".28", %"match.arm.4"] , !dbg !62
  ret %"struct.ritz_module_1.StrView" %".30", !dbg !62
match.unreachable:
  unreachable
}

define %"struct.ritz_module_1.StrView" @"up_error_name"(%"enum.ritz_module_1.UpError" %"e.arg") alignstack(16) "no-builtins" !dbg !29
{
entry:
  %"e" = alloca %"enum.ritz_module_1.UpError"
  %"match.enum" = alloca %"enum.ritz_module_1.UpError", !dbg !63
  store %"enum.ritz_module_1.UpError" %"e.arg", %"enum.ritz_module_1.UpError"* %"e"
  %".4" = load %"enum.ritz_module_1.UpError", %"enum.ritz_module_1.UpError"* %"e", !dbg !63
  store %"enum.ritz_module_1.UpError" %".4", %"enum.ritz_module_1.UpError"* %"match.enum", !dbg !63
  %".6" = getelementptr %"enum.ritz_module_1.UpError", %"enum.ritz_module_1.UpError"* %"match.enum", i32 0, i32 0 , !dbg !63
  %".7" = load i8, i8* %".6", !dbg !63
  switch i8 %".7", label %"match.unreachable" [i8 0, label %"match.arm.0" i8 1, label %"match.arm.1" i8 2, label %"match.arm.2" i8 3, label %"match.arm.3" i8 4, label %"match.arm.4" i8 5, label %"match.arm.5" i8 6, label %"match.arm.6"]  , !dbg !63
match.arm.0:
  %".10" = getelementptr [32 x i8], [32 x i8]* @".str.13", i64 0, i64 0 , !dbg !63
  %".11" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".10", 0 , !dbg !63
  %".12" = insertvalue %"struct.ritz_module_1.StrView" %".11", i64 31, 1 , !dbg !63
  br label %"match.merge", !dbg !63
match.arm.1:
  %".14" = getelementptr [23 x i8], [23 x i8]* @".str.14", i64 0, i64 0 , !dbg !63
  %".15" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".14", 0 , !dbg !63
  %".16" = insertvalue %"struct.ritz_module_1.StrView" %".15", i64 22, 1 , !dbg !63
  br label %"match.merge", !dbg !63
match.arm.2:
  %".18" = getelementptr [31 x i8], [31 x i8]* @".str.15", i64 0, i64 0 , !dbg !63
  %".19" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".18", 0 , !dbg !63
  %".20" = insertvalue %"struct.ritz_module_1.StrView" %".19", i64 30, 1 , !dbg !63
  br label %"match.merge", !dbg !63
match.arm.3:
  %".22" = getelementptr [30 x i8], [30 x i8]* @".str.16", i64 0, i64 0 , !dbg !63
  %".23" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".22", 0 , !dbg !63
  %".24" = insertvalue %"struct.ritz_module_1.StrView" %".23", i64 29, 1 , !dbg !63
  br label %"match.merge", !dbg !63
match.arm.4:
  %".26" = getelementptr [50 x i8], [50 x i8]* @".str.17", i64 0, i64 0 , !dbg !63
  %".27" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".26", 0 , !dbg !63
  %".28" = insertvalue %"struct.ritz_module_1.StrView" %".27", i64 49, 1 , !dbg !63
  br label %"match.merge", !dbg !63
match.arm.5:
  %".30" = getelementptr [53 x i8], [53 x i8]* @".str.18", i64 0, i64 0 , !dbg !63
  %".31" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".30", 0 , !dbg !63
  %".32" = insertvalue %"struct.ritz_module_1.StrView" %".31", i64 52, 1 , !dbg !63
  br label %"match.merge", !dbg !63
match.arm.6:
  %".34" = getelementptr %"enum.ritz_module_1.UpError", %"enum.ritz_module_1.UpError"* %"match.enum", i32 0, i32 1 , !dbg !63
  %".35" = getelementptr [1 x i8], [1 x i8]* %".34", i32 0, i32 0 , !dbg !63
  %".36" = bitcast i8* %".35" to %"enum.ritz_module_1.PhyError"* , !dbg !63
  %".37" = load %"enum.ritz_module_1.PhyError", %"enum.ritz_module_1.PhyError"* %".36", !dbg !63
  %".38" = call %"struct.ritz_module_1.StrView" @"phy_error_name"(%"enum.ritz_module_1.PhyError" %".37"), !dbg !63
  br label %"match.merge", !dbg !63
match.merge:
  %".40" = phi  %"struct.ritz_module_1.StrView" [%".12", %"match.arm.0"], [%".16", %"match.arm.1"], [%".20", %"match.arm.2"], [%".24", %"match.arm.3"], [%".28", %"match.arm.4"], [%".32", %"match.arm.5"], [%".38", %"match.arm.6"] , !dbg !63
  ret %"struct.ritz_module_1.StrView" %".40", !dbg !63
match.unreachable:
  unreachable
}

define i32 @"next_slot__efcca5f0"(i32 %"s.arg") alignstack(16) "no-builtins" !dbg !30
{
entry:
  %"s" = alloca i32
  store i32 %"s.arg", i32* %"s"
  call void @"llvm.dbg.declare"(metadata i32* %"s", metadata !64, metadata !7), !dbg !65
  %".5" = load i32, i32* %"s", !dbg !66
  %".6" = call {i32, i1} @"llvm.uadd.with.overflow.i32"(i32 %".5", i32 1), !dbg !66
  %".7" = extractvalue {i32, i1} %".6", 0 , !dbg !66
  %".8" = extractvalue {i32, i1} %".6", 1 , !dbg !66
  br i1 %".8", label %"arith.trap", label %"arith.ok", !dbg !66
arith.ok:
  %".15" = icmp eq i32 32, 0 , !dbg !66
  br i1 %".15", label %"arith.trap.1", label %"arith.ok.1", !dbg !66
arith.trap:
  %".10" = getelementptr [44 x i8], [44 x i8]* @".str.19", i64 0, i64 0 , !dbg !66
  %".11" = ptrtoint i8* %".10" to i64 , !dbg !66
  %".12" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".11", i64 43), !dbg !66
  %".13" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !66
  unreachable
arith.ok.1:
  %".22" = urem i32 %".7", 32, !dbg !66
  ret i32 %".22", !dbg !66
arith.trap.1:
  %".17" = getelementptr [44 x i8], [44 x i8]* @".str.20", i64 0, i64 0 , !dbg !66
  %".18" = ptrtoint i8* %".17" to i64 , !dbg !66
  %".19" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".18", i64 43), !dbg !66
  %".20" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !66
  unreachable
}

define internal %"struct.ritz_module_1.Span$u8" @"span_from_ptr$u8"(i8* %"ptr.arg", i64 %"len.arg") alignstack(16) "no-builtins" !dbg !31
{
entry:
  %"ptr" = alloca i8*
  %"s.addr" = alloca %"struct.ritz_module_1.Span$u8", !dbg !71
  store i8* %"ptr.arg", i8** %"ptr"
  call void @"llvm.dbg.declare"(metadata i8** %"ptr", metadata !68, metadata !7), !dbg !69
  %"len" = alloca i64
  store i64 %"len.arg", i64* %"len"
  call void @"llvm.dbg.declare"(metadata i64* %"len", metadata !70, metadata !7), !dbg !69
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.Span$u8"* %"s.addr", metadata !73, metadata !7), !dbg !74
  %".9" = load i8*, i8** %"ptr", !dbg !75
  %".10" = getelementptr %"struct.ritz_module_1.Span$u8", %"struct.ritz_module_1.Span$u8"* %"s.addr", i32 0, i32 0 , !dbg !75
  store i8* %".9", i8** %".10", !dbg !75
  %".12" = load i64, i64* %"len", !dbg !76
  %".13" = getelementptr %"struct.ritz_module_1.Span$u8", %"struct.ritz_module_1.Span$u8"* %"s.addr", i32 0, i32 1 , !dbg !76
  store i64 %".12", i64* %".13", !dbg !76
  %".15" = load %"struct.ritz_module_1.Span$u8", %"struct.ritz_module_1.Span$u8"* %"s.addr", !dbg !77
  ret %"struct.ritz_module_1.Span$u8" %".15", !dbg !77
}

declare {i64, i1} @"llvm.umul.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.0" = private constant [44 x i8] c"e1000e.ritz:306:6: integer overflow in `*`\0a\00"
@".str.1" = private constant [44 x i8] c"e1000e.ritz:309:6: integer overflow in `*`\0a\00"
@".str.2" = private constant [45 x i8] c"e1000e.ritz:320:17: integer overflow in `*`\0a\00"
declare {i64, i1} @"llvm.uadd.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.3" = private constant [44 x i8] c"e1000e.ritz:320:5: integer overflow in `+`\0a\00"
@".str.4" = private constant [45 x i8] c"e1000e.ritz:323:36: integer overflow in `*`\0a\00"
@".str.5" = private constant [45 x i8] c"e1000e.ritz:323:24: integer overflow in `+`\0a\00"
@".str.6" = private constant [54 x i8] c"e1000e.ritz:363:11: shift count out of range in `<<`\0a\00"
@".str.7" = private constant [54 x i8] c"e1000e.ritz:363:23: shift count out of range in `<<`\0a\00"
@".str.8" = private constant [43 x i8] c"the MDIO software ownership flag never set\00"
@".str.9" = private constant [47 x i8] c"the MDIO software flag stayed held by firmware\00"
@".str.10" = private constant [22 x i8] c"MDIC never read ready\00"
@".str.11" = private constant [23 x i8] c"MDIC reported an error\00"
@".str.12" = private constant [24 x i8] c"a PHY page out of reach\00"
@".str.13" = private constant [32 x i8] c"GIO master enable never cleared\00"
@".str.14" = private constant [23 x i8] c"CTRL.RST never cleared\00"
@".str.15" = private constant [31 x i8] c"STATUS.LAN_INIT_DONE never set\00"
@".str.16" = private constant [30 x i8] c"RAH0.AV clear: no MAC address\00"
@".str.17" = private constant [50 x i8] c"the PHY never answered, after the LANPHYPC toggle\00"
@".str.18" = private constant [53 x i8] c"the PHY needs a LANPHYPC toggle and the ME blocks it\00"
declare {i32, i1} @"llvm.uadd.with.overflow.i32"(i32 %".1", i32 %".2")

@".str.19" = private constant [44 x i8] c"e1000e.ritz:469:6: integer overflow in `+`\0a\00"
@".str.20" = private constant [44 x i8] c"e1000e.ritz:469:6: division by zero in `%`\0a\00"
@".str.21" = private constant [45 x i8] c"e1000e.ritz:258:24: integer overflow in `+`\0a\00"
@".str.22" = private constant [45 x i8] c"e1000e.ritz:261:25: integer overflow in `+`\0a\00"
@".str.23" = private constant [45 x i8] c"e1000e.ritz:334:22: integer overflow in `+`\0a\00"
declare {i32, i1} @"llvm.usub.with.overflow.i32"(i32 %".1", i32 %".2")

@".str.24" = private constant [45 x i8] c"e1000e.ritz:339:22: integer overflow in `-`\0a\00"
!llvm.dbg.cu = !{ !1 }
!llvm.module.flags = !{ !5, !6 }
!0 = !DIFile(directory: "projects/harland/nic/src", filename: "e1000e.ritz")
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
!17 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 257, name: "MmioRegs_rd", scopeLine: 257, type: !4, unit: !1)
!18 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 260, name: "MmioRegs_wr", scopeLine: 260, type: !4, unit: !1)
!19 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 332, name: "FreeBufs_push", scopeLine: 332, type: !4, unit: !1)
!20 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 336, name: "FreeBufs_pop", scopeLine: 336, type: !4, unit: !1)
!21 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 305, name: "ring_bytes", scopeLine: 305, type: !4, unit: !1)
!22 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 308, name: "pool_bytes", scopeLine: 308, type: !4, unit: !1)
!23 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 319, name: "buf_iova", scopeLine: 319, type: !4, unit: !1)
!24 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 322, name: "buf", scopeLine: 322, type: !4, unit: !1)
!25 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 355, name: "e1000e_msix", scopeLine: 355, type: !4, unit: !1)
!26 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 359, name: "ivar_value", scopeLine: 359, type: !4, unit: !1)
!27 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 381, name: "e1000e_part", scopeLine: 381, type: !4, unit: !1)
!28 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 411, name: "phy_error_name", scopeLine: 411, type: !4, unit: !1)
!29 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 420, name: "up_error_name", scopeLine: 420, type: !4, unit: !1)
!30 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 468, name: "next_slot", scopeLine: 468, type: !4, unit: !1)
!31 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 51, name: "span_from_ptr$u8", scopeLine: 51, type: !4, unit: !1)
!32 = !DILocation(column: 6, line: 306, scope: !21)
!33 = !DILocation(column: 6, line: 309, scope: !22)
!34 = !DICompositeType(align: 64, file: !0, name: "DmaRun", size: 128, tag: DW_TAG_structure_type)
!35 = !DILocalVariable(file: !0, line: 319, name: "run", scope: !23, type: !34)
!36 = !DILocation(column: 1, line: 319, scope: !23)
!37 = !DILocalVariable(file: !0, line: 319, name: "b", scope: !23, type: !14)
!38 = !DILocation(column: 5, line: 320, scope: !23)
!39 = !DILocalVariable(file: !0, line: 322, name: "run", scope: !24, type: !34)
!40 = !DILocation(column: 1, line: 322, scope: !24)
!41 = !DILocalVariable(file: !0, line: 322, name: "b", scope: !24, type: !14)
!42 = !DILocation(column: 5, line: 323, scope: !24)
!43 = !DICompositeType(align: 64, file: !0, name: "DriverBoot", size: 1856, tag: DW_TAG_structure_type)
!44 = !DILocalVariable(file: !0, line: 355, name: "b", scope: !25, type: !43)
!45 = !DILocation(column: 1, line: 355, scope: !25)
!46 = !DILocation(column: 5, line: 356, scope: !25)
!47 = !DICompositeType(align: 16, file: !0, name: "E1000eMsix", size: 48, tag: DW_TAG_structure_type)
!48 = !DILocalVariable(file: !0, line: 359, name: "m", scope: !26, type: !47)
!49 = !DILocation(column: 1, line: 359, scope: !26)
!50 = !DILocation(column: 5, line: 360, scope: !26)
!51 = !DILocation(column: 5, line: 361, scope: !26)
!52 = !DILocation(column: 5, line: 362, scope: !26)
!53 = !DILocation(column: 5, line: 363, scope: !26)
!54 = !DILocalVariable(file: !0, line: 381, name: "device_id", scope: !27, type: !13)
!55 = !DILocation(column: 1, line: 381, scope: !27)
!56 = !DILocalVariable(file: !0, line: 381, name: "b", scope: !27, type: !43)
!57 = !DILocation(column: 5, line: 382, scope: !27)
!58 = !DILocation(column: 9, line: 383, scope: !27)
!59 = !DILocation(column: 5, line: 384, scope: !27)
!60 = !DILocation(column: 9, line: 385, scope: !27)
!61 = !DILocation(column: 5, line: 386, scope: !27)
!62 = !DILocation(column: 5, line: 412, scope: !28)
!63 = !DILocation(column: 5, line: 421, scope: !29)
!64 = !DILocalVariable(file: !0, line: 468, name: "s", scope: !30, type: !14)
!65 = !DILocation(column: 1, line: 468, scope: !30)
!66 = !DILocation(column: 6, line: 469, scope: !30)
!67 = !DIDerivedType(baseType: !12, size: 64, tag: DW_TAG_pointer_type)
!68 = !DILocalVariable(file: !0, line: 51, name: "ptr", scope: !31, type: !67)
!69 = !DILocation(column: 1, line: 51, scope: !31)
!70 = !DILocalVariable(file: !0, line: 51, name: "len", scope: !31, type: !11)
!71 = !DILocation(column: 5, line: 52, scope: !31)
!72 = !DICompositeType(align: 64, file: !0, name: "Span$u8", size: 128, tag: DW_TAG_structure_type)
!73 = !DILocalVariable(file: !0, line: 52, name: "s", scope: !31, type: !72)
!74 = !DILocation(column: 1, line: 52, scope: !31)
!75 = !DILocation(column: 5, line: 53, scope: !31)
!76 = !DILocation(column: 5, line: 54, scope: !31)
!77 = !DILocation(column: 5, line: 55, scope: !31)
!78 = !DICompositeType(align: 64, file: !0, name: "MmioRegs", size: 64, tag: DW_TAG_structure_type)
!79 = !DIDerivedType(baseType: !78, size: 64, tag: DW_TAG_reference_type)
!80 = !DILocalVariable(file: !0, line: 257, name: "self", scope: !17, type: !79)
!81 = !DILocation(column: 1, line: 257, scope: !17)
!82 = !DILocalVariable(file: !0, line: 257, name: "off", scope: !17, type: !14)
!83 = !DILocation(column: 9, line: 258, scope: !17)
!84 = !DILocalVariable(file: !0, line: 260, name: "self", scope: !18, type: !79)
!85 = !DILocation(column: 1, line: 260, scope: !18)
!86 = !DILocalVariable(file: !0, line: 260, name: "off", scope: !18, type: !14)
!87 = !DILocalVariable(file: !0, line: 260, name: "v", scope: !18, type: !14)
!88 = !DILocation(column: 9, line: 261, scope: !18)
!89 = !DICompositeType(align: 32, file: !0, name: "FreeBufs", size: 1056, tag: DW_TAG_structure_type)
!90 = !DIDerivedType(baseType: !89, size: 64, tag: DW_TAG_reference_type)
!91 = !DILocalVariable(file: !0, line: 332, name: "self", scope: !19, type: !90)
!92 = !DILocation(column: 1, line: 332, scope: !19)
!93 = !DILocalVariable(file: !0, line: 332, name: "b", scope: !19, type: !14)
!94 = !DILocation(column: 9, line: 333, scope: !19)
!95 = !DILocation(column: 9, line: 334, scope: !19)
!96 = !DILocalVariable(file: !0, line: 336, name: "self", scope: !20, type: !90)
!97 = !DILocation(column: 1, line: 336, scope: !20)
!98 = !DILocation(column: 9, line: 337, scope: !20)
!99 = !DILocation(column: 13, line: 338, scope: !20)
!100 = !DILocation(column: 9, line: 339, scope: !20)
!101 = !DILocation(column: 9, line: 340, scope: !20)