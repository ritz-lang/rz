; Ritz compiled module
; ModuleID = "ritz_module_1"
target triple = "x86_64-unknown-none"
target datalayout = ""

%"struct.ritz_module_1.Span$u8" = type {i8*, i64}
%"struct.ritz_module_1.Span$StrView" = type {%"struct.ritz_module_1.StrView"*, i64}
%"enum.ritz_module_1.Option$ReplyEvent" = type {i8, [3 x i8], [2068 x i8]}
%"enum.ritz_module_1.Option$i64" = type {i8, [7 x i8], [8 x i8]}
%"enum.ritz_module_1.Option$SplitPair" = type {i8, [7 x i8], [32 x i8]}
%"enum.ritz_module_1.Result$u64_AppClose" = type {i8, [7 x i8], [8 x i8]}
%"enum.ritz_module_1.Option$u32" = type {i8, [3 x i8], [4 x i8]}
%"enum.ritz_module_1.Result$u32_AppReject" = type {i8, [3 x i8], [4 x i8]}
%"enum.ritz_module_1.Result$Attached_AttachError" = type {i8, [7 x i8], [48 x i8]}
%"enum.ritz_module_1.Option$Ipv4" = type {i8, [4 x i8]}
%"enum.ritz_module_1.Option$u16" = type {i8, [1 x i8], [2 x i8]}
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
%"struct.ritz_module_1.AppDesc" = type {i16, i16, i32, i32, i16, i16, [4 x i8], i32, i32, i32}
%"struct.ritz_module_1.FrameDesc" = type {i32, i32, i32, i32}
%"struct.ritz_module_1.SpscCtrl" = type {i64, [56 x i8], i64, [56 x i8], i32, [60 x i8]}
%"struct.ritz_module_1.AppRing" = type {%"struct.ritz_module_1.SpscCtrl"*, [32 x %"struct.ritz_module_1.AppDesc"]*, [65536 x i8]*}
%"struct.ritz_module_1.AppProducer" = type {%"struct.ritz_module_1.AppRing", i64, i1}
%"struct.ritz_module_1.AppConsumer" = type {%"struct.ritz_module_1.AppRing", i64}
%"struct.ritz_module_1.QueueMeta" = type {[4 x i8], i16, i32}
%"struct.ritz_module_1.Datagram" = type {[4 x i8], i16, i32}
%"struct.ritz_module_1.HandleQueue" = type {i32, i32, i32, i64, i1}
%"struct.ritz_module_1.ReplyEvent" = type {i16, i32, i16, [4 x i8], i16, i32, [2048 x i8]}
%"struct.ritz_module_1.NetExchange" = type {%"struct.ritz_module_1.AppProducer", %"struct.ritz_module_1.AppConsumer", i32, i32, i64, i1, i32, %"enum.ritz_module_1.Option$ReplyEvent", [16 x %"struct.ritz_module_1.HandleQueue"], [512 x %"struct.ritz_module_1.QueueMeta"], [1048576 x i8]}
%"struct.ritz_module_1.Stat" = type {i64, i64, i64, i32, i32, i32, i32, i64, i64, i64, i64, i64, i64, i64, i64, i64, i64, i64, i64, i64}
%"struct.ritz_module_1.Dirent64" = type {i64, i64, i16, i8}
%"struct.ritz_module_1.PollFd" = type {i32, i16, i16}
%"struct.ritz_module_1.TtyAttrs" = type {i32, i32}
%"struct.ritz_module_1.NetInfo" = type {[6 x i8], i8, i8, i32}
%"struct.ritz_module_1.NetAddr" = type {[4 x i8], [4 x i8], [4 x i8], [4 x i8], i8, [7 x i8], i64}
%"struct.ritz_module_1.LinkSample" = type {i64, %"struct.ritz_module_1.NetInfo"}
%"struct.ritz_module_1.AddrSample" = type {i64, %"struct.ritz_module_1.NetAddr"}
%"struct.ritz_module_1.WaitSource" = type {i64, i32, i32}
%"struct.ritz_module_1.WaitEvent" = type {i64, i32, i32}
%"struct.ritz_module_1.WaitRequest" = type {%"struct.ritz_module_1.WaitSource"*, i32, i32, %"struct.ritz_module_1.WaitEvent"*, i64, i32, i32}
%"struct.ritz_module_1.AttachError" = type {%"struct.ritz_module_1.StrView", i32}
%"struct.ritz_module_1.Attached" = type {i64, i64, %"struct.ritz_module_1.NetAddr"}
%"struct.ritz_module_1.Ipv4" = type {[4 x i8]}
%"enum.ritz_module_1.Ordering" = type {i8}
%"enum.ritz_module_1.AppClose" = type {i8}
%"enum.ritz_module_1.AppReject" = type {i8}
%"enum.ritz_module_1.AppPublish" = type {i8, [1 x i8]}
%"enum.ritz_module_1.AppPoll" = type {i8, [3 x i8], [32 x i8]}
%"enum.ritz_module_1.AppTake" = type {i8, [3 x i8], [36 x i8]}
%"enum.ritz_module_1.BindResult" = type {i8, [3 x i8], [4 x i8]}
%"enum.ritz_module_1.SendResult" = type {i8, [3 x i8], [4 x i8]}
%"enum.ritz_module_1.RecvResult" = type {i8, [3 x i8], [12 x i8]}
%"enum.ritz_module_1.PingResult" = type {i8, [3 x i8], [12 x i8]}
%"enum.ritz_module_1.CloseResult" = type {i8, [3 x i8], [4 x i8]}
declare void @"llvm.dbg.declare"(metadata %".1", metadata %".2", metadata %".3")

declare external i8* @"ritz_platform_page_map"(i64 %".1") "no-builtins"

declare external i32 @"ritz_platform_page_unmap"(i8* %".1", i64 %".2") "no-builtins"

declare external i32 @"ritz_platform_fatal"(i8* %".1", i64 %".2", i32 %".3") "no-builtins"

@"g_page_source" = external global %"struct.ritz_module_1.PageSource"
@"g_page_source_installed" = external global i1
@"g_alloc" = external global %"struct.ritz_module_1.Heap"
@"g_shutdown_requested" = external global i32
@"g_exchange" = internal global %"struct.ritz_module_1.NetExchange" zeroinitializer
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

declare %"struct.ritz_module_1.AppProducer" @"AppProducer_new"(%"struct.ritz_module_1.AppRing" %".1") "no-builtins"

declare %"enum.ritz_module_1.Result$u64_AppClose" @"AppProducer_used"(%"struct.ritz_module_1.AppProducer"* %".1") "no-builtins"

declare %"enum.ritz_module_1.AppPublish" @"AppProducer_stage"(%"struct.ritz_module_1.AppProducer"* %".1", i16 %".2", i32 %".3", i32 %".4", i16 %".5", i16 %".6", [4 x i8] %".7", %"struct.ritz_module_1.Span$u8" %".8") "no-builtins"

declare i1 @"AppProducer_commit"(%"struct.ritz_module_1.AppProducer"* %".1") "no-builtins"

declare %"enum.ritz_module_1.AppPublish" @"AppProducer_publish"(%"struct.ritz_module_1.AppProducer"* %".1", i16 %".2", i32 %".3", i32 %".4", i16 %".5", i16 %".6", [4 x i8] %".7", %"struct.ritz_module_1.Span$u8" %".8") "no-builtins"

declare %"struct.ritz_module_1.AppConsumer" @"AppConsumer_new"(%"struct.ritz_module_1.AppRing" %".1") "no-builtins"

declare %"enum.ritz_module_1.AppPoll" @"AppConsumer_poll"(%"struct.ritz_module_1.AppConsumer"* %".1") "no-builtins"

declare %"enum.ritz_module_1.AppTake" @"AppConsumer_take"(%"struct.ritz_module_1.AppConsumer"* %".1", %"struct.ritz_module_1.AppDesc" %".2", [2048 x i8]* %".3") "no-builtins"

declare i32 @"NetExchange_init"(%"struct.ritz_module_1.NetExchange"* %".1", %"struct.ritz_module_1.AppRing" %".2", %"struct.ritz_module_1.AppRing" %".3") "no-builtins"

declare %"enum.ritz_module_1.Option$u32" @"NetExchange_find_handle"(%"struct.ritz_module_1.NetExchange"* %".1", i32 %".2") "no-builtins"

declare i64 @"NetExchange_drops"(%"struct.ritz_module_1.NetExchange"* %".1", i32 %".2") "no-builtins"

declare i32 @"NetExchange_take_published"(%"struct.ritz_module_1.NetExchange"* %".1") "no-builtins"

declare i32 @"NetExchange_alloc_id"(%"struct.ritz_module_1.NetExchange"* %".1") "no-builtins"

declare i32 @"NetExchange_route_datagram"(%"struct.ritz_module_1.NetExchange"* %".1", %"struct.ritz_module_1.AppDesc" %".2", [2048 x i8]* %".3", i32 %".4") "no-builtins"

declare i1 @"NetExchange_drain"(%"struct.ritz_module_1.NetExchange"* %".1") "no-builtins"

declare %"enum.ritz_module_1.BindResult" @"NetExchange_net_bind"(%"struct.ritz_module_1.NetExchange"* %".1", i16 %".2") "no-builtins"

declare %"enum.ritz_module_1.SendResult" @"NetExchange_net_send_to"(%"struct.ritz_module_1.NetExchange"* %".1", i32 %".2", %"struct.ritz_module_1.Span$u8" %".3", [4 x i8] %".4", i16 %".5", %"enum.ritz_module_1.Option$u32" %".6") "no-builtins"

declare %"enum.ritz_module_1.RecvResult" @"NetExchange_net_recv_from"(%"struct.ritz_module_1.NetExchange"* %".1", i32 %".2", [2048 x i8]* %".3") "no-builtins"

declare %"enum.ritz_module_1.PingResult" @"NetExchange_net_ping"(%"struct.ritz_module_1.NetExchange"* %".1", [4 x i8] %".2", %"struct.ritz_module_1.Span$u8" %".3", i64 %".4", [2048 x i8]* %".5") "no-builtins"

declare %"enum.ritz_module_1.CloseResult" @"NetExchange_net_close"(%"struct.ritz_module_1.NetExchange"* %".1", i32 %".2") "no-builtins"

define internal %"struct.ritz_module_1.StrView" @"Span$StrView_get"(%"struct.ritz_module_1.Span$StrView"* %"self.arg", i64 %"idx.arg") alignstack(16) "no-builtins" !dbg !17
{
entry:
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.Span$StrView"* %"self.arg", metadata !127, metadata !7), !dbg !128
  %"idx" = alloca i64
  store i64 %"idx.arg", i64* %"idx"
  call void @"llvm.dbg.declare"(metadata i64* %"idx", metadata !129, metadata !7), !dbg !128
  %".7" = getelementptr %"struct.ritz_module_1.Span$StrView", %"struct.ritz_module_1.Span$StrView"* %"self.arg", i32 0, i32 0 , !dbg !130
  %".8" = load %"struct.ritz_module_1.StrView"*, %"struct.ritz_module_1.StrView"** %".7", !dbg !130
  %".9" = load i64, i64* %"idx", !dbg !130
  %".10" = getelementptr %"struct.ritz_module_1.StrView", %"struct.ritz_module_1.StrView"* %".8", i64 %".9" , !dbg !130
  %".11" = load %"struct.ritz_module_1.StrView", %"struct.ritz_module_1.StrView"* %".10", !dbg !130
  ret %"struct.ritz_module_1.StrView" %".11", !dbg !130
}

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

declare i64 @"app_slot_off"(i64 %".1") "no-builtins"

declare %"struct.ritz_module_1.AppRing" @"app_req_ring"(i64 %".1") "no-builtins"

declare %"struct.ritz_module_1.AppRing" @"app_ev_ring"(i64 %".1") "no-builtins"

declare %"enum.ritz_module_1.Result$u32_AppReject" @"app_desc_validate"(%"struct.ritz_module_1.AppDesc" %".1", i64 %".2") "no-builtins"

declare %"enum.ritz_module_1.Result$u64_AppClose" @"app_occupancy__219ca7c8"(i64 %".1", i64 %".2") "no-builtins"

define available_externally i64 @"syscall0"(i64 %"n.arg") inlinehint alignstack(16) "no-builtins"
{
entry:
  %"n" = alloca i64
  %"r.addr" = alloca i64
  store i64 %"n.arg", i64* %"n"
  %".4" = load i64, i64* %"n"
  store i64 %".4", i64* %"r.addr"
  %".6" = load i64, i64* %"r.addr"
  %".7" = call i64 asm sideeffect "syscall", "={rax},0,~{rcx},~{r11},~{memory},~{dirflag},~{fpsr},~{flags}"(i64 %".6")
  store i64 %".7", i64* %"r.addr"
  %".9" = load i64, i64* %"r.addr"
  ret i64 %".9"
}

define available_externally i64 @"syscall1"(i64 %"n.arg", i64 %"a1.arg") inlinehint alignstack(16) "no-builtins"
{
entry:
  %"n" = alloca i64
  %"r.addr" = alloca i64
  store i64 %"n.arg", i64* %"n"
  %"a1" = alloca i64
  store i64 %"a1.arg", i64* %"a1"
  %".6" = load i64, i64* %"n"
  store i64 %".6", i64* %"r.addr"
  %".8" = load i64, i64* %"r.addr"
  %".9" = load i64, i64* %"a1"
  %".10" = call i64 asm sideeffect "syscall", "={rax},0,{rdi},~{rcx},~{r11},~{memory},~{dirflag},~{fpsr},~{flags}"(i64 %".8", i64 %".9")
  store i64 %".10", i64* %"r.addr"
  %".12" = load i64, i64* %"r.addr"
  ret i64 %".12"
}

define available_externally i64 @"syscall2"(i64 %"n.arg", i64 %"a1.arg", i64 %"a2.arg") inlinehint alignstack(16) "no-builtins"
{
entry:
  %"n" = alloca i64
  %"r.addr" = alloca i64
  store i64 %"n.arg", i64* %"n"
  %"a1" = alloca i64
  store i64 %"a1.arg", i64* %"a1"
  %"a2" = alloca i64
  store i64 %"a2.arg", i64* %"a2"
  %".8" = load i64, i64* %"n"
  store i64 %".8", i64* %"r.addr"
  %".10" = load i64, i64* %"r.addr"
  %".11" = load i64, i64* %"a1"
  %".12" = load i64, i64* %"a2"
  %".13" = call i64 asm sideeffect "syscall", "={rax},0,{rdi},{rsi},~{rcx},~{r11},~{memory},~{dirflag},~{fpsr},~{flags}"(i64 %".10", i64 %".11", i64 %".12")
  store i64 %".13", i64* %"r.addr"
  %".15" = load i64, i64* %"r.addr"
  ret i64 %".15"
}

define available_externally i64 @"syscall3"(i64 %"n.arg", i64 %"a1.arg", i64 %"a2.arg", i64 %"a3.arg") inlinehint alignstack(16) "no-builtins"
{
entry:
  %"n" = alloca i64
  %"r.addr" = alloca i64
  store i64 %"n.arg", i64* %"n"
  %"a1" = alloca i64
  store i64 %"a1.arg", i64* %"a1"
  %"a2" = alloca i64
  store i64 %"a2.arg", i64* %"a2"
  %"a3" = alloca i64
  store i64 %"a3.arg", i64* %"a3"
  %".10" = load i64, i64* %"n"
  store i64 %".10", i64* %"r.addr"
  %".12" = load i64, i64* %"r.addr"
  %".13" = load i64, i64* %"a1"
  %".14" = load i64, i64* %"a2"
  %".15" = load i64, i64* %"a3"
  %".16" = call i64 asm sideeffect "syscall", "={rax},0,{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory},~{dirflag},~{fpsr},~{flags}"(i64 %".12", i64 %".13", i64 %".14", i64 %".15")
  store i64 %".16", i64* %"r.addr"
  %".18" = load i64, i64* %"r.addr"
  ret i64 %".18"
}

define available_externally i64 @"syscall4"(i64 %"n.arg", i64 %"a1.arg", i64 %"a2.arg", i64 %"a3.arg", i64 %"a4.arg") inlinehint alignstack(16) "no-builtins"
{
entry:
  %"n" = alloca i64
  %"r.addr" = alloca i64
  store i64 %"n.arg", i64* %"n"
  %"a1" = alloca i64
  store i64 %"a1.arg", i64* %"a1"
  %"a2" = alloca i64
  store i64 %"a2.arg", i64* %"a2"
  %"a3" = alloca i64
  store i64 %"a3.arg", i64* %"a3"
  %"a4" = alloca i64
  store i64 %"a4.arg", i64* %"a4"
  %".12" = load i64, i64* %"n"
  store i64 %".12", i64* %"r.addr"
  %".14" = load i64, i64* %"r.addr"
  %".15" = load i64, i64* %"a1"
  %".16" = load i64, i64* %"a2"
  %".17" = load i64, i64* %"a3"
  %".18" = load i64, i64* %"a4"
  %".19" = call i64 asm sideeffect "syscall", "={rax},0,{rdi},{rsi},{rdx},{r10},~{rcx},~{r11},~{memory},~{dirflag},~{fpsr},~{flags}"(i64 %".14", i64 %".15", i64 %".16", i64 %".17", i64 %".18")
  store i64 %".19", i64* %"r.addr"
  %".21" = load i64, i64* %"r.addr"
  ret i64 %".21"
}

define available_externally i64 @"syscall5"(i64 %"n.arg", i64 %"a1.arg", i64 %"a2.arg", i64 %"a3.arg", i64 %"a4.arg", i64 %"a5.arg") inlinehint alignstack(16) "no-builtins"
{
entry:
  %"n" = alloca i64
  %"r.addr" = alloca i64
  store i64 %"n.arg", i64* %"n"
  %"a1" = alloca i64
  store i64 %"a1.arg", i64* %"a1"
  %"a2" = alloca i64
  store i64 %"a2.arg", i64* %"a2"
  %"a3" = alloca i64
  store i64 %"a3.arg", i64* %"a3"
  %"a4" = alloca i64
  store i64 %"a4.arg", i64* %"a4"
  %"a5" = alloca i64
  store i64 %"a5.arg", i64* %"a5"
  %".14" = load i64, i64* %"n"
  store i64 %".14", i64* %"r.addr"
  %".16" = load i64, i64* %"r.addr"
  %".17" = load i64, i64* %"a1"
  %".18" = load i64, i64* %"a2"
  %".19" = load i64, i64* %"a3"
  %".20" = load i64, i64* %"a4"
  %".21" = load i64, i64* %"a5"
  %".22" = call i64 asm sideeffect "syscall", "={rax},0,{rdi},{rsi},{rdx},{r10},{r8},~{rcx},~{r11},~{memory},~{dirflag},~{fpsr},~{flags}"(i64 %".16", i64 %".17", i64 %".18", i64 %".19", i64 %".20", i64 %".21")
  store i64 %".22", i64* %"r.addr"
  %".24" = load i64, i64* %"r.addr"
  ret i64 %".24"
}

define available_externally i64 @"syscall6"(i64 %"n.arg", i64 %"a1.arg", i64 %"a2.arg", i64 %"a3.arg", i64 %"a4.arg", i64 %"a5.arg", i64 %"a6.arg") inlinehint alignstack(16) "no-builtins"
{
entry:
  %"n" = alloca i64
  %"r.addr" = alloca i64
  store i64 %"n.arg", i64* %"n"
  %"a1" = alloca i64
  store i64 %"a1.arg", i64* %"a1"
  %"a2" = alloca i64
  store i64 %"a2.arg", i64* %"a2"
  %"a3" = alloca i64
  store i64 %"a3.arg", i64* %"a3"
  %"a4" = alloca i64
  store i64 %"a4.arg", i64* %"a4"
  %"a5" = alloca i64
  store i64 %"a5.arg", i64* %"a5"
  %"a6" = alloca i64
  store i64 %"a6.arg", i64* %"a6"
  %".16" = load i64, i64* %"n"
  store i64 %".16", i64* %"r.addr"
  %".18" = load i64, i64* %"r.addr"
  %".19" = load i64, i64* %"a1"
  %".20" = load i64, i64* %"a2"
  %".21" = load i64, i64* %"a3"
  %".22" = load i64, i64* %"a4"
  %".23" = load i64, i64* %"a5"
  %".24" = load i64, i64* %"a6"
  %".25" = call i64 asm sideeffect "syscall", "={rax},0,{rdi},{rsi},{rdx},{r10},{r8},{r9},~{rcx},~{r11},~{memory},~{dirflag},~{fpsr},~{flags}"(i64 %".18", i64 %".19", i64 %".20", i64 %".21", i64 %".22", i64 %".23", i64 %".24")
  store i64 %".25", i64* %"r.addr"
  %".27" = load i64, i64* %"r.addr"
  ret i64 %".27"
}

declare i32 @"sys_yield"() "no-builtins"

declare i32 @"sys_getpid"() "no-builtins"

declare i64 @"sys_spawn"(i8* %".1") "no-builtins"

declare i64 @"sys_spawn_args"(i8* %".1", i8** %".2", i32 %".3") "no-builtins"

declare i64 @"sys_spawn_bg"(i8* %".1", i8** %".2", i32 %".3") "no-builtins"

declare i64 @"sys_wait"(i32 %".1") "no-builtins"

declare i64 @"sys_readdir"(i8* %".1", i8* %".2", i64 %".3") "no-builtins"

declare i32 @"sys_acpi_poweroff"() "no-builtins"

declare i64 @"sys_getcwd"(i8* %".1", i64 %".2") "no-builtins"

declare i32 @"sys_chdir"(i8* %".1") "no-builtins"

declare i32 @"sys_sync"() "no-builtins"

declare i64 @"sys_input_poll"() "no-builtins"

declare i32 @"sys_input_read"(i8* %".1") "no-builtins"

declare i8* @"sys_mmap"(i64 %".1", i64 %".2", i32 %".3", i32 %".4") "no-builtins"

declare i32 @"sys_munmap"(i8* %".1", i64 %".2") "no-builtins"

declare i8* @"sys_mmap_anon"(i64 %".1") "no-builtins"

declare i64 @"sys_read"(i32 %".1", i8* %".2", i64 %".3") "no-builtins"

declare i64 @"sys_write"(i32 %".1", i8* %".2", i64 %".3") "no-builtins"

declare i32 @"sys_open"(i8* %".1", i32 %".2") "no-builtins"

declare i32 @"sys_close"(i32 %".1") "no-builtins"

declare i64 @"sys_lseek"(i32 %".1", i64 %".2", i32 %".3") "no-builtins"

declare i64 @"sys_getdents64"(i32 %".1", i8* %".2", i64 %".3") "no-builtins"

declare i32 @"sys_exit"(i32 %".1") "no-builtins"

declare i32 @"sys_poll"(%"struct.ritz_module_1.PollFd"* %".1", i64 %".2", i32 %".3") "no-builtins"

declare i32 @"sys_tty_getattr"(i32 %".1", %"struct.ritz_module_1.TtyAttrs"* %".2") "no-builtins"

declare i32 @"sys_tty_setattr"(i32 %".1", %"struct.ritz_module_1.TtyAttrs"* %".2") "no-builtins"

declare i32 @"sys_tty_setfg"(i32 %".1", i64 %".2", i64 %".3") "no-builtins"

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

declare %"enum.ritz_module_1.Result$Attached_AttachError" @"net_attach"() "no-builtins"

declare i1 @"net_service_up"() "no-builtins"

declare %"enum.ritz_module_1.Option$u32" @"link_mtu"() "no-builtins"

declare i32 @"wake_service"(i64 %".1", i32 %".2") "no-builtins"

declare i32 @"wait_round"() "no-builtins"

declare i32 @"wait_data"(i64 %".1", i64 %".2") "no-builtins"

declare %"enum.ritz_module_1.Option$Ipv4" @"parse_addr"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare %"enum.ritz_module_1.Option$u16" @"parse_port"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare i32 @"usage_error"(%"struct.ritz_module_1.StrView" %".1") "no-builtins"

declare i32 @"print_addr"([4 x i8] %".1") "no-builtins"

declare %"struct.ritz_module_1.StrView" @"errno_name"(i32 %".1") "no-builtins"

declare i32 @"fail"(%"struct.ritz_module_1.StrView" %".1", %"struct.ritz_module_1.StrView" %".2", i32 %".3") "no-builtins"

declare i32 @"print_payload"([2048 x i8]* %".1", i32 %".2") "no-builtins"

define i32 @"__ritz_main"(%"struct.ritz_module_1.Span$StrView" %"args.arg") alignstack(16) "no-builtins" !dbg !18
{
entry:
  %"args" = alloca %"struct.ritz_module_1.Span$StrView"
  %"fmt.status" = alloca i64, !dbg !31
  %"match.enum" = alloca %"enum.ritz_module_1.Option$Ipv4", !dbg !33
  %"exchange.addr" = alloca i64, !dbg !34
  %"match.enum.1" = alloca %"enum.ritz_module_1.Result$Attached_AttachError", !dbg !37
  %"reply.addr" = alloca [2048 x i8], !dbg !41
  %"rounds.addr" = alloca i64, !dbg !42
  %"match.enum.2" = alloca %"enum.ritz_module_1.PingResult", !dbg !47
  %"fmt.status.1" = alloca i64, !dbg !51
  %"fmt.buf" = alloca [24 x i8], !dbg !51
  store %"struct.ritz_module_1.Span$StrView" %"args.arg", %"struct.ritz_module_1.Span$StrView"* %"args"
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.Span$StrView"* %"args", metadata !24, metadata !7), !dbg !25
  %".5" = getelementptr [23 x i8], [23 x i8]* @".str.0", i64 0, i64 0 , !dbg !26
  %".6" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".5", 0 , !dbg !26
  %".7" = insertvalue %"struct.ritz_module_1.StrView" %".6", i64 22, 1 , !dbg !26
  %".8" = getelementptr %"struct.ritz_module_1.Span$StrView", %"struct.ritz_module_1.Span$StrView"* %"args", i32 0, i32 1 , !dbg !27
  %".9" = load i64, i64* %".8", !dbg !27
  %".10" = icmp ne i64 %".9", 2 , !dbg !27
  br i1 %".10", label %"if.then", label %"if.end", !dbg !27
if.then:
  %".12" = call i32 @"usage_error"(%"struct.ritz_module_1.StrView" %".7"), !dbg !28
  ret i32 %".12", !dbg !28
if.end:
  %".14" = call %"struct.ritz_module_1.StrView" @"Span$StrView_get"(%"struct.ritz_module_1.Span$StrView"* %"args", i64 1), !dbg !29
  %".15" = getelementptr [7 x i8], [7 x i8]* @".str.1", i64 0, i64 0 , !dbg !30
  %".16" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".15", 0 , !dbg !30
  %".17" = insertvalue %"struct.ritz_module_1.StrView" %".16", i64 6, 1 , !dbg !30
  %".18" = call i1 @"StrView_eq"(%"struct.ritz_module_1.StrView" %".14", %"struct.ritz_module_1.StrView" %".17"), !dbg !30
  br i1 %".18", label %"or.merge", label %"or.right", !dbg !30
or.right:
  %".20" = getelementptr [3 x i8], [3 x i8]* @".str.2", i64 0, i64 0 , !dbg !30
  %".21" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".20", 0 , !dbg !30
  %".22" = insertvalue %"struct.ritz_module_1.StrView" %".21", i64 2, 1 , !dbg !30
  %".23" = call i1 @"StrView_eq"(%"struct.ritz_module_1.StrView" %".14", %"struct.ritz_module_1.StrView" %".22"), !dbg !30
  br label %"or.merge", !dbg !30
or.merge:
  %".25" = phi  i1 [1, %"if.end"], [%".23", %"or.right"] , !dbg !30
  br i1 %".25", label %"if.then.1", label %"if.end.1", !dbg !30
if.then.1:
  store i64 0, i64* %"fmt.status", !dbg !31
  %".28" = extractvalue %"struct.ritz_module_1.StrView" %".7", 0 , !dbg !31
  %".29" = extractvalue %"struct.ritz_module_1.StrView" %".7", 1 , !dbg !31
  %".30" = ptrtoint i8* %".28" to i64 , !dbg !31
  %".31" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 1, i64 %".30", i64 %".29"), !dbg !31
  store i64 %".31", i64* %"fmt.status", !dbg !31
  %".33" = icmp slt i64 %".31", 0 , !dbg !31
  br i1 %".33", label %"fmt.done", label %"fmt.ok", !dbg !31
if.end.1:
  %".40" = call %"enum.ritz_module_1.Option$Ipv4" @"parse_addr"(%"struct.ritz_module_1.StrView" %".14"), !dbg !33
  store %"enum.ritz_module_1.Option$Ipv4" %".40", %"enum.ritz_module_1.Option$Ipv4"* %"match.enum", !dbg !33
  %".42" = getelementptr %"enum.ritz_module_1.Option$Ipv4", %"enum.ritz_module_1.Option$Ipv4"* %"match.enum", i32 0, i32 0 , !dbg !33
  %".43" = load i8, i8* %".42", !dbg !33
  switch i8 %".43", label %"match.unreachable" [i8 0, label %"match.arm.0" i8 1, label %"match.arm.1"]  , !dbg !33
fmt.done:
  %".37" = load i64, i64* %"fmt.status", !dbg !31
  %".38" = trunc i64 0 to i32 , !dbg !32
  ret i32 %".38", !dbg !32
fmt.ok:
  store i64 0, i64* %"fmt.status", !dbg !31
  br label %"fmt.done", !dbg !31
match.arm.0:
  %".46" = getelementptr %"enum.ritz_module_1.Option$Ipv4", %"enum.ritz_module_1.Option$Ipv4"* %"match.enum", i32 0, i32 1 , !dbg !33
  %".47" = getelementptr [4 x i8], [4 x i8]* %".46", i32 0, i32 0 , !dbg !33
  %".48" = bitcast i8* %".47" to %"struct.ritz_module_1.Ipv4"* , !dbg !33
  %".49" = load %"struct.ritz_module_1.Ipv4", %"struct.ritz_module_1.Ipv4"* %".48", !dbg !33
  br label %"match.merge", !dbg !33
match.arm.1:
  %".51" = call i32 @"usage_error"(%"struct.ritz_module_1.StrView" %".7"), !dbg !33
  ret i32 %".51", !dbg !33
match.merge:
  %".53" = phi  %"struct.ritz_module_1.Ipv4" [%".49", %"match.arm.0"] , !dbg !33
  store i64 0, i64* %"exchange.addr", !dbg !34
  call void @"llvm.dbg.declare"(metadata i64* %"exchange.addr", metadata !35, metadata !7), !dbg !36
  %".56" = call %"enum.ritz_module_1.Result$Attached_AttachError" @"net_attach"(), !dbg !37
  store %"enum.ritz_module_1.Result$Attached_AttachError" %".56", %"enum.ritz_module_1.Result$Attached_AttachError"* %"match.enum.1", !dbg !37
  %".58" = getelementptr %"enum.ritz_module_1.Result$Attached_AttachError", %"enum.ritz_module_1.Result$Attached_AttachError"* %"match.enum.1", i32 0, i32 0 , !dbg !37
  %".59" = load i8, i8* %".58", !dbg !37
  switch i8 %".59", label %"match.unreachable.1" [i8 0, label %"match.arm.0.1" i8 1, label %"match.arm.1.1"]  , !dbg !37
match.unreachable:
  unreachable
match.arm.0.1:
  %".62" = getelementptr %"enum.ritz_module_1.Result$Attached_AttachError", %"enum.ritz_module_1.Result$Attached_AttachError"* %"match.enum.1", i32 0, i32 2 , !dbg !37
  %".63" = getelementptr [48 x i8], [48 x i8]* %".62", i32 0, i32 0 , !dbg !37
  %".64" = bitcast i8* %".63" to %"struct.ritz_module_1.Attached"* , !dbg !37
  %".65" = load %"struct.ritz_module_1.Attached", %"struct.ritz_module_1.Attached"* %".64", !dbg !37
  %".66" = extractvalue %"struct.ritz_module_1.Attached" %".65", 1 , !dbg !38
  %".67" = call %"struct.ritz_module_1.AppRing" @"app_req_ring"(i64 %".66"), !dbg !38
  %".68" = extractvalue %"struct.ritz_module_1.Attached" %".65", 1 , !dbg !38
  %".69" = call %"struct.ritz_module_1.AppRing" @"app_ev_ring"(i64 %".68"), !dbg !38
  %".70" = call i32 @"NetExchange_init"(%"struct.ritz_module_1.NetExchange"* @"g_exchange", %"struct.ritz_module_1.AppRing" %".67", %"struct.ritz_module_1.AppRing" %".69"), !dbg !38
  %".71" = extractvalue %"struct.ritz_module_1.Attached" %".65", 0 , !dbg !39
  store i64 %".71", i64* %"exchange.addr", !dbg !39
  br label %"match.merge.1", !dbg !39
match.arm.1.1:
  %".74" = getelementptr %"enum.ritz_module_1.Result$Attached_AttachError", %"enum.ritz_module_1.Result$Attached_AttachError"* %"match.enum.1", i32 0, i32 2 , !dbg !39
  %".75" = getelementptr [48 x i8], [48 x i8]* %".74", i32 0, i32 0 , !dbg !39
  %".76" = bitcast i8* %".75" to %"struct.ritz_module_1.AttachError"* , !dbg !39
  %".77" = load %"struct.ritz_module_1.AttachError", %"struct.ritz_module_1.AttachError"* %".76", !dbg !39
  %".78" = getelementptr [5 x i8], [5 x i8]* @".str.3", i64 0, i64 0 , !dbg !39
  %".79" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".78", 0 , !dbg !39
  %".80" = insertvalue %"struct.ritz_module_1.StrView" %".79", i64 4, 1 , !dbg !39
  %".81" = extractvalue %"struct.ritz_module_1.AttachError" %".77", 0 , !dbg !39
  %".82" = extractvalue %"struct.ritz_module_1.AttachError" %".77", 1 , !dbg !39
  %".83" = call i32 @"fail"(%"struct.ritz_module_1.StrView" %".80", %"struct.ritz_module_1.StrView" %".81", i32 %".82"), !dbg !39
  ret i32 %".83", !dbg !39
match.merge.1:
  %".85" = getelementptr [10 x i8], [10 x i8]* @".str.4", i64 0, i64 0 , !dbg !40
  %".86" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".85", 0 , !dbg !40
  %".87" = insertvalue %"struct.ritz_module_1.StrView" %".86", i64 9, 1 , !dbg !40
  %".88" = trunc i64 0 to i8 , !dbg !41
  %".89" = bitcast [2048 x i8]* %"reply.addr" to i8* , !dbg !41
  call void @"llvm.memset.p0i8.i64"(i8* %".89", i8 0, i64 2048, i1 0), !dbg !41
  store i64 0, i64* %"rounds.addr", !dbg !42
  call void @"llvm.dbg.declare"(metadata i64* %"rounds.addr", metadata !43, metadata !7), !dbg !44
  br label %"while.cond", !dbg !45
match.unreachable.1:
  unreachable
while.cond:
  br i1 1, label %"while.body", label %"while.end", !dbg !45
while.body:
  %".95" = extractvalue %"struct.ritz_module_1.Ipv4" %".53", 0 , !dbg !46
  %".96" = call %"struct.ritz_module_1.Span$u8" @"span_from_strview"(%"struct.ritz_module_1.StrView" %".87"), !dbg !46
  %".97" = load i64, i64* %"rounds.addr", !dbg !46
  %".98" = icmp eq i64 64, 0 , !dbg !46
  br i1 %".98", label %"arith.trap", label %"arith.ok", !dbg !46
while.end:
  ret i32 0, !dbg !56
arith.ok:
  %".105" = udiv i64 %".97", 64, !dbg !46
  %".106" = call %"enum.ritz_module_1.PingResult" @"NetExchange_net_ping"(%"struct.ritz_module_1.NetExchange"* @"g_exchange", [4 x i8] %".95", %"struct.ritz_module_1.Span$u8" %".96", i64 %".105", [2048 x i8]* %"reply.addr"), !dbg !46
  %".107" = load i64, i64* %"exchange.addr", !dbg !47
  %".108" = call i32 @"NetExchange_take_published"(%"struct.ritz_module_1.NetExchange"* @"g_exchange"), !dbg !47
  %".109" = call i32 @"wake_service"(i64 %".107", i32 %".108"), !dbg !47
  store %"enum.ritz_module_1.PingResult" %".106", %"enum.ritz_module_1.PingResult"* %"match.enum.2", !dbg !47
  %".111" = getelementptr %"enum.ritz_module_1.PingResult", %"enum.ritz_module_1.PingResult"* %"match.enum.2", i32 0, i32 0 , !dbg !47
  %".112" = load i8, i8* %".111", !dbg !47
  switch i8 %".112", label %"match.unreachable.2" [i8 0, label %"match.arm.0.2" i8 1, label %"match.arm.1.2" i8 2, label %"match.arm.2"]  , !dbg !47
arith.trap:
  %".100" = getelementptr [42 x i8], [42 x i8]* @".str.5", i64 0, i64 0 , !dbg !46
  %".101" = ptrtoint i8* %".100" to i64 , !dbg !46
  %".102" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".101", i64 41), !dbg !46
  %".103" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !46
  unreachable
match.arm.0.2:
  %".115" = getelementptr %"enum.ritz_module_1.PingResult", %"enum.ritz_module_1.PingResult"* %"match.enum.2", i32 0, i32 2 , !dbg !47
  %".116" = getelementptr [12 x i8], [12 x i8]* %".115", i32 0, i32 0 , !dbg !47
  %".117" = bitcast i8* %".116" to %"struct.ritz_module_1.Datagram"* , !dbg !47
  %".118" = load %"struct.ritz_module_1.Datagram", %"struct.ritz_module_1.Datagram"* %".117", !dbg !47
  %".119" = extractvalue %"struct.ritz_module_1.Datagram" %".118", 2 , !dbg !48
  %".120" = getelementptr [12 x i8], [12 x i8]* @".str.6", i64 0, i64 0 , !dbg !49
  %".121" = ptrtoint i8* %".120" to i64 , !dbg !49
  %".122" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 1, i64 %".121", i64 11), !dbg !49
  %".123" = icmp slt i64 %".122", 0 , !dbg !49
  %".124" = select  i1 %".123", i64 %".122", i64 0 , !dbg !49
  %".125" = extractvalue %"struct.ritz_module_1.Datagram" %".118", 0 , !dbg !50
  %".126" = call i32 @"print_addr"([4 x i8] %".125"), !dbg !50
  store i64 0, i64* %"fmt.status.1", !dbg !51
  %".128" = getelementptr [3 x i8], [3 x i8]* @".str.7", i64 0, i64 0 , !dbg !51
  %".129" = ptrtoint i8* %".128" to i64 , !dbg !51
  %".130" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 1, i64 %".129", i64 2), !dbg !51
  store i64 %".130", i64* %"fmt.status.1", !dbg !51
  %".132" = icmp slt i64 %".130", 0 , !dbg !51
  br i1 %".132", label %"fmt.done.1", label %"fmt.ok.1", !dbg !51
match.arm.1.2:
  %".161" = getelementptr %"enum.ritz_module_1.PingResult", %"enum.ritz_module_1.PingResult"* %"match.enum.2", i32 0, i32 2 , !dbg !54
  %".162" = getelementptr [12 x i8], [12 x i8]* %".161", i32 0, i32 0 , !dbg !54
  %".163" = bitcast i8* %".162" to i32* , !dbg !54
  %".164" = load i32, i32* %".163", !dbg !54
  %".165" = getelementptr [5 x i8], [5 x i8]* @".str.10", i64 0, i64 0 , !dbg !54
  %".166" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".165", 0 , !dbg !54
  %".167" = insertvalue %"struct.ritz_module_1.StrView" %".166", i64 4, 1 , !dbg !54
  %".168" = getelementptr [9 x i8], [9 x i8]* @".str.11", i64 0, i64 0 , !dbg !54
  %".169" = insertvalue %"struct.ritz_module_1.StrView" undef, i8* %".168", 0 , !dbg !54
  %".170" = insertvalue %"struct.ritz_module_1.StrView" %".169", i64 8, 1 , !dbg !54
  %".171" = call i32 @"fail"(%"struct.ritz_module_1.StrView" %".167", %"struct.ritz_module_1.StrView" %".170", i32 %".164"), !dbg !54
  ret i32 %".171", !dbg !54
match.arm.2:
  %".173" = call i32 @"wait_round"(), !dbg !55
  %".174" = load i64, i64* %"rounds.addr", !dbg !56
  %".175" = call {i64, i1} @"llvm.uadd.with.overflow.i64"(i64 %".174", i64 1), !dbg !56
  %".176" = extractvalue {i64, i1} %".175", 0 , !dbg !56
  %".177" = extractvalue {i64, i1} %".175", 1 , !dbg !56
  br i1 %".177", label %"arith.trap.1", label %"arith.ok.1", !dbg !56
match.merge.2:
  br label %"while.cond", !dbg !56
match.unreachable.2:
  unreachable
fmt.done.1:
  %".152" = load i64, i64* %"fmt.status.1", !dbg !51
  %".153" = call i32 @"print_payload"([2048 x i8]* %"reply.addr", i32 %".119"), !dbg !52
  %".154" = getelementptr [2 x i8], [2 x i8]* @".str.9", i64 0, i64 0 , !dbg !53
  %".155" = ptrtoint i8* %".154" to i64 , !dbg !53
  %".156" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 1, i64 %".155", i64 1), !dbg !53
  %".157" = icmp slt i64 %".156", 0 , !dbg !53
  %".158" = select  i1 %".157", i64 %".156", i64 0 , !dbg !53
  %".159" = trunc i64 0 to i32 , !dbg !54
  ret i32 %".159", !dbg !54
fmt.ok.1:
  %".134" = zext i32 %".119" to i64 , !dbg !51
  %".135" = getelementptr [24 x i8], [24 x i8]* %"fmt.buf", i64 0, i64 0 , !dbg !51
  %".136" = call i64 @"__ritz_fmt_int"(i8* %".135", i64 %".134", i1 0), !dbg !51
  %".137" = getelementptr i8, i8* %".135", i64 %".136" , !dbg !51
  %".138" = sub i64 20, %".136", !dbg !51
  %".139" = ptrtoint i8* %".137" to i64 , !dbg !51
  %".140" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 1, i64 %".139", i64 %".138"), !dbg !51
  store i64 %".140", i64* %"fmt.status.1", !dbg !51
  %".142" = icmp slt i64 %".140", 0 , !dbg !51
  br i1 %".142", label %"fmt.done.1", label %"fmt.ok.2", !dbg !51
fmt.ok.2:
  %".144" = getelementptr [9 x i8], [9 x i8]* @".str.8", i64 0, i64 0 , !dbg !51
  %".145" = ptrtoint i8* %".144" to i64 , !dbg !51
  %".146" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 1, i64 %".145", i64 8), !dbg !51
  store i64 %".146", i64* %"fmt.status.1", !dbg !51
  %".148" = icmp slt i64 %".146", 0 , !dbg !51
  br i1 %".148", label %"fmt.done.1", label %"fmt.ok.3", !dbg !51
fmt.ok.3:
  store i64 0, i64* %"fmt.status.1", !dbg !51
  br label %"fmt.done.1", !dbg !51
arith.ok.1:
  store i64 %".176", i64* %"rounds.addr", !dbg !56
  br label %"match.merge.2", !dbg !56
arith.trap.1:
  %".179" = getelementptr [42 x i8], [42 x i8]* @".str.12", i64 0, i64 0 , !dbg !56
  %".180" = ptrtoint i8* %".179" to i64 , !dbg !56
  %".181" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".180", i64 41), !dbg !56
  %".182" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !56
  unreachable
}

define i32 @"main"(i32 %"argc.arg", i8** %"argv.arg", i8** %"envp.arg") alignstack(16) "no-builtins" !dbg !19
{
entry:
  %"argc" = alloca i32
  store i32 %"argc.arg", i32* %"argc"
  call void @"llvm.dbg.declare"(metadata i32* %"argc", metadata !57, metadata !7), !dbg !58
  %"argv" = alloca i8**
  store i8** %"argv.arg", i8*** %"argv"
  call void @"llvm.dbg.declare"(metadata i8*** %"argv", metadata !61, metadata !7), !dbg !58
  %"envp" = alloca i8**
  store i8** %"envp.arg", i8*** %"envp"
  call void @"llvm.dbg.declare"(metadata i8*** %"envp", metadata !62, metadata !7), !dbg !58
  %".11" = load i32, i32* %"argc", !dbg !63
  %".12" = load i8**, i8*** %"argv", !dbg !63
  %".13" = call %"struct.ritz_module_1.Span$StrView" @"__ritz_args__df7f6fbd"(i32 %".11", i8** %".12"), !dbg !63
  %".14" = call i32 @"__ritz_main"(%"struct.ritz_module_1.Span$StrView" %".13"), !dbg !63
  ret i32 %".14", !dbg !63
}

define %"struct.ritz_module_1.Span$StrView" @"__ritz_views__df7f6fbd"(i64 %"n.arg", i8** %"p.arg") alignstack(16) "no-builtins" !dbg !20
{
entry:
  %"n" = alloca i64
  %"r.addr" = alloca i64, !dbg !67
  %"addr.addr" = alloca i64, !dbg !70
  %"size.addr" = alloca i64, !dbg !73
  %"prot.addr" = alloca i64, !dbg !76
  %"flags.addr" = alloca i64, !dbg !79
  %"fd.addr" = alloca i64, !dbg !82
  %"off.addr" = alloca i64, !dbg !85
  %"out.addr" = alloca %"struct.ritz_module_1.Span$StrView", !dbg !89
  %"i.addr" = alloca i64, !dbg !97
  %"k.addr" = alloca i64, !dbg !102
  store i64 %"n.arg", i64* %"n"
  call void @"llvm.dbg.declare"(metadata i64* %"n", metadata !64, metadata !7), !dbg !65
  %"p" = alloca i8**
  store i8** %"p.arg", i8*** %"p"
  call void @"llvm.dbg.declare"(metadata i8*** %"p", metadata !66, metadata !7), !dbg !65
  store i64 9, i64* %"r.addr", !dbg !67
  call void @"llvm.dbg.declare"(metadata i64* %"r.addr", metadata !68, metadata !7), !dbg !69
  store i64 0, i64* %"addr.addr", !dbg !70
  call void @"llvm.dbg.declare"(metadata i64* %"addr.addr", metadata !71, metadata !7), !dbg !72
  %".12" = load i64, i64* %"n", !dbg !73
  %".13" = call {i64, i1} @"llvm.smul.with.overflow.i64"(i64 %".12", i64 16), !dbg !73
  %".14" = extractvalue {i64, i1} %".13", 0 , !dbg !73
  %".15" = extractvalue {i64, i1} %".13", 1 , !dbg !73
  br i1 %".15", label %"arith.trap", label %"arith.ok", !dbg !73
arith.ok:
  %".22" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".14", i64 16), !dbg !73
  %".23" = extractvalue {i64, i1} %".22", 0 , !dbg !73
  %".24" = extractvalue {i64, i1} %".22", 1 , !dbg !73
  br i1 %".24", label %"arith.trap.1", label %"arith.ok.1", !dbg !73
arith.trap:
  %".17" = getelementptr [41 x i8], [41 x i8]* @".str.13", i64 0, i64 0 , !dbg !73
  %".18" = ptrtoint i8* %".17" to i64 , !dbg !73
  %".19" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".18", i64 40), !dbg !73
  %".20" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !73
  unreachable
arith.ok.1:
  store i64 %".23", i64* %"size.addr", !dbg !73
  call void @"llvm.dbg.declare"(metadata i64* %"size.addr", metadata !74, metadata !7), !dbg !75
  store i64 3, i64* %"prot.addr", !dbg !76
  call void @"llvm.dbg.declare"(metadata i64* %"prot.addr", metadata !77, metadata !7), !dbg !78
  store i64 34, i64* %"flags.addr", !dbg !79
  call void @"llvm.dbg.declare"(metadata i64* %"flags.addr", metadata !80, metadata !7), !dbg !81
  %".37" = sub i64 0, 1, !dbg !82
  store i64 %".37", i64* %"fd.addr", !dbg !82
  call void @"llvm.dbg.declare"(metadata i64* %"fd.addr", metadata !83, metadata !7), !dbg !84
  store i64 0, i64* %"off.addr", !dbg !85
  call void @"llvm.dbg.declare"(metadata i64* %"off.addr", metadata !86, metadata !7), !dbg !87
  %".42" = load i64, i64* %"r.addr", !dbg !88
  %".43" = load i64, i64* %"addr.addr", !dbg !88
  %".44" = load i64, i64* %"size.addr", !dbg !88
  %".45" = load i64, i64* %"prot.addr", !dbg !88
  %".46" = load i64, i64* %"flags.addr", !dbg !88
  %".47" = load i64, i64* %"fd.addr", !dbg !88
  %".48" = load i64, i64* %"off.addr", !dbg !88
  %".49" = call i64 asm sideeffect "syscall", "={rax},0,{rdi},{rsi},{rdx},{r10},{r8},{r9},~{rcx},~{r11},~{memory},~{dirflag},~{fpsr},~{flags}"(i64 %".42", i64 %".43", i64 %".44", i64 %".45", i64 %".46", i64 %".47", i64 %".48"), !dbg !88
  store i64 %".49", i64* %"r.addr", !dbg !88
  call void @"llvm.dbg.declare"(metadata %"struct.ritz_module_1.Span$StrView"* %"out.addr", metadata !90, metadata !7), !dbg !91
  %".52" = getelementptr %"struct.ritz_module_1.Span$StrView", %"struct.ritz_module_1.Span$StrView"* %"out.addr", i32 0, i32 0 , !dbg !92
  %".53" = bitcast i8* null to %"struct.ritz_module_1.StrView"* , !dbg !92
  store %"struct.ritz_module_1.StrView"* %".53", %"struct.ritz_module_1.StrView"** %".52", !dbg !92
  %".55" = getelementptr %"struct.ritz_module_1.Span$StrView", %"struct.ritz_module_1.Span$StrView"* %"out.addr", i32 0, i32 1 , !dbg !93
  store i64 0, i64* %".55", !dbg !93
  %".57" = load i64, i64* %"r.addr", !dbg !94
  %".58" = icmp slt i64 %".57", 0 , !dbg !94
  br i1 %".58", label %"if.then", label %"if.end", !dbg !94
arith.trap.1:
  %".26" = getelementptr [41 x i8], [41 x i8]* @".str.14", i64 0, i64 0 , !dbg !73
  %".27" = ptrtoint i8* %".26" to i64 , !dbg !73
  %".28" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".27", i64 40), !dbg !73
  %".29" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !73
  unreachable
if.then:
  %".60" = load %"struct.ritz_module_1.Span$StrView", %"struct.ritz_module_1.Span$StrView"* %"out.addr", !dbg !95
  ret %"struct.ritz_module_1.Span$StrView" %".60", !dbg !95
if.end:
  %".62" = load i64, i64* %"r.addr", !dbg !96
  %".63" = inttoptr i64 %".62" to %"struct.ritz_module_1.StrView"* , !dbg !96
  store i64 0, i64* %"i.addr", !dbg !97
  call void @"llvm.dbg.declare"(metadata i64* %"i.addr", metadata !98, metadata !7), !dbg !99
  br label %"while.cond", !dbg !100
while.cond:
  %".67" = load i64, i64* %"i.addr", !dbg !100
  %".68" = load i64, i64* %"n", !dbg !100
  %".69" = icmp slt i64 %".67", %".68" , !dbg !100
  br i1 %".69", label %"while.body", label %"while.end", !dbg !100
while.body:
  %".71" = load i64, i64* %"i.addr", !dbg !101
  %".72" = load i8**, i8*** %"p", !dbg !101
  %".73" = getelementptr i8*, i8** %".72", i64 %".71" , !dbg !101
  %".74" = load i8*, i8** %".73", !dbg !101
  store i64 0, i64* %"k.addr", !dbg !102
  call void @"llvm.dbg.declare"(metadata i64* %"k.addr", metadata !103, metadata !7), !dbg !104
  br label %"while.cond.1", !dbg !105
while.end:
  %".117" = getelementptr %"struct.ritz_module_1.Span$StrView", %"struct.ritz_module_1.Span$StrView"* %"out.addr", i32 0, i32 0 , !dbg !110
  store %"struct.ritz_module_1.StrView"* %".63", %"struct.ritz_module_1.StrView"** %".117", !dbg !110
  %".119" = load i64, i64* %"n", !dbg !111
  %".120" = getelementptr %"struct.ritz_module_1.Span$StrView", %"struct.ritz_module_1.Span$StrView"* %"out.addr", i32 0, i32 1 , !dbg !111
  store i64 %".119", i64* %".120", !dbg !111
  %".122" = load %"struct.ritz_module_1.Span$StrView", %"struct.ritz_module_1.Span$StrView"* %"out.addr", !dbg !112
  ret %"struct.ritz_module_1.Span$StrView" %".122", !dbg !112
while.cond.1:
  %".78" = load i64, i64* %"k.addr", !dbg !105
  %".79" = getelementptr i8, i8* %".74", i64 %".78" , !dbg !105
  %".80" = load i8, i8* %".79", !dbg !105
  %".81" = zext i8 %".80" to i64 , !dbg !105
  %".82" = icmp ne i64 %".81", 0 , !dbg !105
  br i1 %".82", label %"while.body.1", label %"while.end.1", !dbg !105
while.body.1:
  %".84" = load i64, i64* %"k.addr", !dbg !106
  %".85" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".84", i64 1), !dbg !106
  %".86" = extractvalue {i64, i1} %".85", 0 , !dbg !106
  %".87" = extractvalue {i64, i1} %".85", 1 , !dbg !106
  br i1 %".87", label %"arith.trap.2", label %"arith.ok.2", !dbg !106
while.end.1:
  %".96" = load i64, i64* %"i.addr", !dbg !107
  %".97" = getelementptr %"struct.ritz_module_1.StrView", %"struct.ritz_module_1.StrView"* %".63", i64 %".96" , !dbg !107
  %".98" = getelementptr %"struct.ritz_module_1.StrView", %"struct.ritz_module_1.StrView"* %".97", i32 0, i32 0 , !dbg !107
  store i8* %".74", i8** %".98", !dbg !107
  %".100" = load i64, i64* %"i.addr", !dbg !108
  %".101" = getelementptr %"struct.ritz_module_1.StrView", %"struct.ritz_module_1.StrView"* %".63", i64 %".100" , !dbg !108
  %".102" = load i64, i64* %"k.addr", !dbg !108
  %".103" = getelementptr %"struct.ritz_module_1.StrView", %"struct.ritz_module_1.StrView"* %".101", i32 0, i32 1 , !dbg !108
  store i64 %".102", i64* %".103", !dbg !108
  %".105" = load i64, i64* %"i.addr", !dbg !109
  %".106" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".105", i64 1), !dbg !109
  %".107" = extractvalue {i64, i1} %".106", 0 , !dbg !109
  %".108" = extractvalue {i64, i1} %".106", 1 , !dbg !109
  br i1 %".108", label %"arith.trap.3", label %"arith.ok.3", !dbg !109
arith.ok.2:
  store i64 %".86", i64* %"k.addr", !dbg !106
  br label %"while.cond.1", !dbg !106
arith.trap.2:
  %".89" = getelementptr [42 x i8], [42 x i8]* @".str.15", i64 0, i64 0 , !dbg !106
  %".90" = ptrtoint i8* %".89" to i64 , !dbg !106
  %".91" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".90", i64 41), !dbg !106
  %".92" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !106
  unreachable
arith.ok.3:
  store i64 %".107", i64* %"i.addr", !dbg !109
  br label %"while.cond", !dbg !109
arith.trap.3:
  %".110" = getelementptr [42 x i8], [42 x i8]* @".str.16", i64 0, i64 0 , !dbg !109
  %".111" = ptrtoint i8* %".110" to i64 , !dbg !109
  %".112" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".111", i64 41), !dbg !109
  %".113" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !109
  unreachable
}

define %"struct.ritz_module_1.Span$StrView" @"__ritz_args__df7f6fbd"(i32 %"argc.arg", i8** %"argv.arg") alignstack(16) "no-builtins" !dbg !21
{
entry:
  %"argc" = alloca i32
  store i32 %"argc.arg", i32* %"argc"
  call void @"llvm.dbg.declare"(metadata i32* %"argc", metadata !113, metadata !7), !dbg !114
  %"argv" = alloca i8**
  store i8** %"argv.arg", i8*** %"argv"
  call void @"llvm.dbg.declare"(metadata i8*** %"argv", metadata !115, metadata !7), !dbg !114
  %".8" = load i32, i32* %"argc", !dbg !116
  %".9" = sext i32 %".8" to i64 , !dbg !116
  %".10" = load i8**, i8*** %"argv", !dbg !116
  %".11" = call %"struct.ritz_module_1.Span$StrView" @"__ritz_views__df7f6fbd"(i64 %".9", i8** %".10"), !dbg !116
  ret %"struct.ritz_module_1.Span$StrView" %".11", !dbg !116
}

define %"struct.ritz_module_1.Span$StrView" @"__ritz_env__df7f6fbd"(i8** %"envp.arg") alignstack(16) "no-builtins" !dbg !22
{
entry:
  %"envp" = alloca i8**
  %"n.addr" = alloca i64, !dbg !119
  store i8** %"envp.arg", i8*** %"envp"
  call void @"llvm.dbg.declare"(metadata i8*** %"envp", metadata !117, metadata !7), !dbg !118
  store i64 0, i64* %"n.addr", !dbg !119
  call void @"llvm.dbg.declare"(metadata i64* %"n.addr", metadata !120, metadata !7), !dbg !121
  %".7" = load i8**, i8*** %"envp", !dbg !122
  %".8" = icmp ne i8** %".7", null , !dbg !122
  br i1 %".8", label %"if.then", label %"if.end", !dbg !122
if.then:
  br label %"while.cond", !dbg !123
if.end:
  %".30" = load i64, i64* %"n.addr", !dbg !125
  %".31" = load i8**, i8*** %"envp", !dbg !125
  %".32" = call %"struct.ritz_module_1.Span$StrView" @"__ritz_views__df7f6fbd"(i64 %".30", i8** %".31"), !dbg !125
  ret %"struct.ritz_module_1.Span$StrView" %".32", !dbg !125
while.cond:
  %".11" = load i64, i64* %"n.addr", !dbg !123
  %".12" = load i8**, i8*** %"envp", !dbg !123
  %".13" = getelementptr i8*, i8** %".12", i64 %".11" , !dbg !123
  %".14" = load i8*, i8** %".13", !dbg !123
  %".15" = icmp ne i8* %".14", null , !dbg !123
  br i1 %".15", label %"while.body", label %"while.end", !dbg !123
while.body:
  %".17" = load i64, i64* %"n.addr", !dbg !124
  %".18" = call {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".17", i64 1), !dbg !124
  %".19" = extractvalue {i64, i1} %".18", 0 , !dbg !124
  %".20" = extractvalue {i64, i1} %".18", 1 , !dbg !124
  br i1 %".20", label %"arith.trap", label %"arith.ok", !dbg !124
while.end:
  br label %"if.end", !dbg !124
arith.ok:
  store i64 %".19", i64* %"n.addr", !dbg !124
  br label %"while.cond", !dbg !124
arith.trap:
  %".22" = getelementptr [42 x i8], [42 x i8]* @".str.17", i64 0, i64 0 , !dbg !124
  %".23" = ptrtoint i8* %".22" to i64 , !dbg !124
  %".24" = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %".23", i64 41), !dbg !124
  %".25" = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1), !dbg !124
  unreachable
}

@".str.0" = private constant [23 x i8] c"Usage: ping <address>\0a\00"
@".str.1" = private constant [7 x i8] c"--help\00"
@".str.2" = private constant [3 x i8] c"-h\00"
@".str.3" = private constant [5 x i8] c"ping\00"
@".str.4" = private constant [10 x i8] c"ritz ping\00"
declare void @"llvm.memset.p0i8.i64"(i8* %".1", i8 %".2", i64 %".3", i1 %".4")

@".str.5" = private constant [42 x i8] c"ping.ritz:43:78: division by zero in `/`\0a\00"
@".str.6" = private constant [12 x i8] c"reply from \00"
@".str.7" = private constant [3 x i8] c": \00"
define internal i64 @"__ritz_fmt_int"(i8* %".1", i64 %".2", i1 %".3") alignstack(16) "no-builtins"
{
entry:
  %".5" = icmp slt i64 %".2", 0
  %".6" = and i1 %".3", %".5"
  %".7" = sub i64 0, %".2"
  %".8" = select  i1 %".6", i64 %".7", i64 %".2"
  br label %"digit"
digit:
  %".10" = phi  i64 [20, %"entry"], [%".12", %"digit"]
  %".11" = phi  i64 [%".8", %"entry"], [%".18", %"digit"]
  %".12" = sub i64 %".10", 1
  %".13" = urem i64 %".11", 10
  %".14" = add i64 %".13", 48
  %".15" = trunc i64 %".14" to i8
  %".16" = getelementptr i8, i8* %".1", i64 %".12"
  store i8 %".15", i8* %".16"
  %".18" = udiv i64 %".11", 10
  %".19" = icmp ne i64 %".18", 0
  br i1 %".19", label %"digit", label %"sign"
sign:
  br i1 %".6", label %"minus", label %"done"
minus:
  %".22" = sub i64 %".12", 1
  %".23" = getelementptr i8, i8* %".1", i64 %".22"
  store i8 45, i8* %".23"
  br label %"done"
done:
  %".26" = phi  i64 [%".12", %"sign"], [%".22", %"minus"]
  ret i64 %".26"
}

@".str.8" = private constant [9 x i8] c" bytes: \00"
@".str.9" = private constant [2 x i8] c"\0a\00"
@".str.10" = private constant [5 x i8] c"ping\00"
@".str.11" = private constant [9 x i8] c"net_ping\00"
declare {i64, i1} @"llvm.uadd.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.12" = private constant [42 x i8] c"ping.ritz:57:17: integer overflow in `+`\0a\00"
declare {i64, i1} @"llvm.smul.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.13" = private constant [41 x i8] c"ping.ritz:7:21: integer overflow in `*`\0a\00"
declare {i64, i1} @"llvm.sadd.with.overflow.i64"(i64 %".1", i64 %".2")

@".str.14" = private constant [41 x i8] c"ping.ritz:7:21: integer overflow in `+`\0a\00"
@".str.15" = private constant [42 x i8] c"ping.ritz:25:17: integer overflow in `+`\0a\00"
@".str.16" = private constant [42 x i8] c"ping.ritz:28:13: integer overflow in `+`\0a\00"
@".str.17" = private constant [42 x i8] c"ping.ritz:40:17: integer overflow in `+`\0a\00"
!llvm.dbg.cu = !{ !1 }
!llvm.module.flags = !{ !5, !6 }
!0 = !DIFile(directory: "projects/indium/user", filename: "ping.ritz")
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
!17 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 97, name: "Span$StrView_get", scopeLine: 97, type: !4, unit: !1)
!18 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 20, name: "__ritz_main", scopeLine: 20, type: !4, unit: !1)
!19 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 1, name: "main", scopeLine: 1, type: !4, unit: !1)
!20 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 4, name: "__ritz_views", scopeLine: 4, type: !4, unit: !1)
!21 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 33, name: "__ritz_args", scopeLine: 33, type: !4, unit: !1)
!22 = distinct !DISubprogram(file: !0, isDefinition: true, isLocal: false, line: 36, name: "__ritz_env", scopeLine: 36, type: !4, unit: !1)
!23 = !DICompositeType(align: 64, file: !0, name: "Span$StrView", size: 128, tag: DW_TAG_structure_type)
!24 = !DILocalVariable(file: !0, line: 20, name: "args", scope: !18, type: !23)
!25 = !DILocation(column: 1, line: 20, scope: !18)
!26 = !DILocation(column: 5, line: 21, scope: !18)
!27 = !DILocation(column: 5, line: 22, scope: !18)
!28 = !DILocation(column: 9, line: 23, scope: !18)
!29 = !DILocation(column: 5, line: 24, scope: !18)
!30 = !DILocation(column: 5, line: 25, scope: !18)
!31 = !DILocation(column: 9, line: 26, scope: !18)
!32 = !DILocation(column: 9, line: 27, scope: !18)
!33 = !DILocation(column: 5, line: 28, scope: !18)
!34 = !DILocation(column: 5, line: 32, scope: !18)
!35 = !DILocalVariable(file: !0, line: 32, name: "exchange", scope: !18, type: !15)
!36 = !DILocation(column: 1, line: 32, scope: !18)
!37 = !DILocation(column: 5, line: 33, scope: !18)
!38 = !DILocation(column: 13, line: 35, scope: !18)
!39 = !DILocation(column: 13, line: 36, scope: !18)
!40 = !DILocation(column: 5, line: 39, scope: !18)
!41 = !DILocation(column: 5, line: 40, scope: !18)
!42 = !DILocation(column: 5, line: 41, scope: !18)
!43 = !DILocalVariable(file: !0, line: 41, name: "rounds", scope: !18, type: !15)
!44 = !DILocation(column: 1, line: 41, scope: !18)
!45 = !DILocation(column: 5, line: 42, scope: !18)
!46 = !DILocation(column: 9, line: 43, scope: !18)
!47 = !DILocation(column: 9, line: 44, scope: !18)
!48 = !DILocation(column: 17, line: 47, scope: !18)
!49 = !DILocation(column: 17, line: 48, scope: !18)
!50 = !DILocation(column: 17, line: 49, scope: !18)
!51 = !DILocation(column: 17, line: 50, scope: !18)
!52 = !DILocation(column: 17, line: 51, scope: !18)
!53 = !DILocation(column: 17, line: 52, scope: !18)
!54 = !DILocation(column: 17, line: 53, scope: !18)
!55 = !DILocation(column: 17, line: 56, scope: !18)
!56 = !DILocation(column: 17, line: 57, scope: !18)
!57 = !DILocalVariable(file: !0, line: 1, name: "argc", scope: !19, type: !10)
!58 = !DILocation(column: 1, line: 1, scope: !19)
!59 = !DIDerivedType(baseType: !12, size: 64, tag: DW_TAG_pointer_type)
!60 = !DIDerivedType(baseType: !59, size: 64, tag: DW_TAG_pointer_type)
!61 = !DILocalVariable(file: !0, line: 1, name: "argv", scope: !19, type: !60)
!62 = !DILocalVariable(file: !0, line: 1, name: "envp", scope: !19, type: !60)
!63 = !DILocation(column: 5, line: 2, scope: !19)
!64 = !DILocalVariable(file: !0, line: 4, name: "n", scope: !20, type: !11)
!65 = !DILocation(column: 1, line: 4, scope: !20)
!66 = !DILocalVariable(file: !0, line: 4, name: "p", scope: !20, type: !60)
!67 = !DILocation(column: 5, line: 5, scope: !20)
!68 = !DILocalVariable(file: !0, line: 5, name: "r", scope: !20, type: !11)
!69 = !DILocation(column: 1, line: 5, scope: !20)
!70 = !DILocation(column: 5, line: 6, scope: !20)
!71 = !DILocalVariable(file: !0, line: 6, name: "addr", scope: !20, type: !11)
!72 = !DILocation(column: 1, line: 6, scope: !20)
!73 = !DILocation(column: 5, line: 7, scope: !20)
!74 = !DILocalVariable(file: !0, line: 7, name: "size", scope: !20, type: !11)
!75 = !DILocation(column: 1, line: 7, scope: !20)
!76 = !DILocation(column: 5, line: 8, scope: !20)
!77 = !DILocalVariable(file: !0, line: 8, name: "prot", scope: !20, type: !11)
!78 = !DILocation(column: 1, line: 8, scope: !20)
!79 = !DILocation(column: 5, line: 9, scope: !20)
!80 = !DILocalVariable(file: !0, line: 9, name: "flags", scope: !20, type: !11)
!81 = !DILocation(column: 1, line: 9, scope: !20)
!82 = !DILocation(column: 5, line: 10, scope: !20)
!83 = !DILocalVariable(file: !0, line: 10, name: "fd", scope: !20, type: !11)
!84 = !DILocation(column: 1, line: 10, scope: !20)
!85 = !DILocation(column: 5, line: 11, scope: !20)
!86 = !DILocalVariable(file: !0, line: 11, name: "off", scope: !20, type: !11)
!87 = !DILocation(column: 1, line: 11, scope: !20)
!88 = !DILocation(column: 5, line: 12, scope: !20)
!89 = !DILocation(column: 5, line: 14, scope: !20)
!90 = !DILocalVariable(file: !0, line: 14, name: "out", scope: !20, type: !23)
!91 = !DILocation(column: 1, line: 14, scope: !20)
!92 = !DILocation(column: 5, line: 15, scope: !20)
!93 = !DILocation(column: 5, line: 16, scope: !20)
!94 = !DILocation(column: 5, line: 17, scope: !20)
!95 = !DILocation(column: 9, line: 18, scope: !20)
!96 = !DILocation(column: 5, line: 19, scope: !20)
!97 = !DILocation(column: 5, line: 20, scope: !20)
!98 = !DILocalVariable(file: !0, line: 20, name: "i", scope: !20, type: !11)
!99 = !DILocation(column: 1, line: 20, scope: !20)
!100 = !DILocation(column: 5, line: 21, scope: !20)
!101 = !DILocation(column: 9, line: 22, scope: !20)
!102 = !DILocation(column: 9, line: 23, scope: !20)
!103 = !DILocalVariable(file: !0, line: 23, name: "k", scope: !20, type: !11)
!104 = !DILocation(column: 1, line: 23, scope: !20)
!105 = !DILocation(column: 9, line: 24, scope: !20)
!106 = !DILocation(column: 13, line: 25, scope: !20)
!107 = !DILocation(column: 9, line: 26, scope: !20)
!108 = !DILocation(column: 9, line: 27, scope: !20)
!109 = !DILocation(column: 9, line: 28, scope: !20)
!110 = !DILocation(column: 5, line: 29, scope: !20)
!111 = !DILocation(column: 5, line: 30, scope: !20)
!112 = !DILocation(column: 5, line: 31, scope: !20)
!113 = !DILocalVariable(file: !0, line: 33, name: "argc", scope: !21, type: !10)
!114 = !DILocation(column: 1, line: 33, scope: !21)
!115 = !DILocalVariable(file: !0, line: 33, name: "argv", scope: !21, type: !60)
!116 = !DILocation(column: 5, line: 34, scope: !21)
!117 = !DILocalVariable(file: !0, line: 36, name: "envp", scope: !22, type: !60)
!118 = !DILocation(column: 1, line: 36, scope: !22)
!119 = !DILocation(column: 5, line: 37, scope: !22)
!120 = !DILocalVariable(file: !0, line: 37, name: "n", scope: !22, type: !11)
!121 = !DILocation(column: 1, line: 37, scope: !22)
!122 = !DILocation(column: 5, line: 38, scope: !22)
!123 = !DILocation(column: 9, line: 39, scope: !22)
!124 = !DILocation(column: 13, line: 40, scope: !22)
!125 = !DILocation(column: 5, line: 41, scope: !22)
!126 = !DIDerivedType(baseType: !23, size: 64, tag: DW_TAG_reference_type)
!127 = !DILocalVariable(file: !0, line: 97, name: "self", scope: !17, type: !126)
!128 = !DILocation(column: 1, line: 97, scope: !17)
!129 = !DILocalVariable(file: !0, line: 97, name: "idx", scope: !17, type: !11)
!130 = !DILocation(column: 9, line: 98, scope: !17)