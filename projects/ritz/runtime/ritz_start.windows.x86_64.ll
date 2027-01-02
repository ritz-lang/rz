; Ritz Runtime Entry Point for Windows: the one `_start` of a PE image.
;
; Windows enters `_start` as an ordinary Win64 call with no arguments. The
; command line is one UTF-16 string the process asks for, so this shim splits
; it (shell32's CommandLineToArgvW), re-encodes each argument as UTF-8 and
; calls `main(argc, argv, envp)` as the other targets' shims do. A user's
; `fn main() -> i32` ignores the three; every other `main` is reached through
; the adapter the compiler adds (ritz1/src/main_abi.ritz).
;
; Windows has no syscall numbers a program may rely on: its kernel seam is
; kernel32.dll. So the compiler emits no syscall for this target. A print, a
; trap and the adapter's allocation all go through the `ritz_platform_*`
; hooks, and the weak copies below stand in a program that links no
; ritzlib.sys.

target triple = "x86_64-unknown-windows-gnu"

; kernel32.dll
declare ptr @GetCommandLineW()
declare ptr @GetProcessHeap()
declare ptr @HeapAlloc(ptr, i32, i64)
declare i32 @WideCharToMultiByte(i32, i32, ptr, i32, ptr, i32, ptr, ptr)
declare ptr @GetStdHandle(i32)
declare i32 @WriteFile(ptr, ptr, i32, ptr, ptr)
declare ptr @VirtualAlloc(ptr, i64, i32, i32)
declare i32 @VirtualFree(ptr, i64, i32)
declare void @ExitProcess(i32) noreturn
; shell32.dll
declare ptr @CommandLineToArgvW(ptr, ptr)
; bcryptprimitives.dll
declare i32 @ProcessPrng(ptr, i64)

declare i32 @main(i32 %argc, ptr %argv, ptr %envp)

; For this triple LLVM opens every function named `main` with a call to
; `__main`, where MinGW's C runtime runs static constructors. Ritz has none.
define void @__main() {
entry:
  ret void
}

; A Windows program is handed no environment: this is the empty list the
; shared `main` signature still carries, so every variable reads as unset.
; Weak: os/env.ritz defines the same name.
@__ritz_envp = weak global ptr null
@__ritz_no_env = private constant [1 x ptr] zeroinitializer
@__ritz_platform_nl = private constant [1 x i8] c"\0A"


define void @_start() {
entry:
  %argc_slot = alloca i32
  store i32 0, ptr %argc_slot
  store ptr @__ritz_no_env, ptr @__ritz_envp
  %line = call ptr @GetCommandLineW()
  %wide = call ptr @CommandLineToArgvW(ptr %line, ptr %argc_slot)
  %split = icmp ne ptr %wide, null
  %counted = load i32, ptr %argc_slot
  %argc = select i1 %split, i32 %counted, i32 0
  %heap = call ptr @GetProcessHeap()
  %slots = add i32 %argc, 1
  %slots64 = zext i32 %slots to i64
  %argv_bytes = mul i64 %slots64, 8
  ; HEAP_ZERO_MEMORY: argv ends with a null, and a failed conversion leaves one.
  %argv = call ptr @HeapAlloc(ptr %heap, i32 8, i64 %argv_bytes)
  %have_argv = icmp ne ptr %argv, null
  br i1 %have_argv, label %each, label %no_args

each:
  %i = phi i32 [ 0, %entry ], [ %next, %stored ]
  %more = icmp slt i32 %i, %argc
  br i1 %more, label %convert, label %run

convert:
  %i64 = zext i32 %i to i64
  %wide_at = getelementptr ptr, ptr %wide, i64 %i64
  %warg = load ptr, ptr %wide_at
  ; A length of -1 says the UTF-16 is NUL-terminated; the count includes the NUL.
  %need = call i32 @WideCharToMultiByte(i32 65001, i32 0, ptr %warg, i32 -1, ptr null, i32 0, ptr null, ptr null)
  %need64 = zext i32 %need to i64
  %room = add i64 %need64, 1
  %arg = call ptr @HeapAlloc(ptr %heap, i32 8, i64 %room)
  %have_arg = icmp ne ptr %arg, null
  br i1 %have_arg, label %fill, label %run

fill:
  %wrote = call i32 @WideCharToMultiByte(i32 65001, i32 0, ptr %warg, i32 -1, ptr %arg, i32 %need, ptr null, ptr null)
  br label %stored

stored:
  %argv_at = getelementptr ptr, ptr %argv, i64 %i64
  store ptr %arg, ptr %argv_at
  %next = add i32 %i, 1
  br label %each

no_args:
  br label %run

run:
  %argc_run = phi i32 [ %argc, %each ], [ %i, %convert ], [ 0, %no_args ]
  %argv_run = phi ptr [ %argv, %each ], [ %argv, %convert ], [ @__ritz_no_env, %no_args ]
  call void @ritz_platform_stdout_open()
  %status = call i32 @main(i32 %argc_run, ptr %argv_run, ptr @__ritz_no_env)
  %final = call i32 @ritz_platform_stdout_finish(i32 %status)
  call void @ExitProcess(i32 %final)
  unreachable
}

; An object LLVM lowers for this triple, this one included, opens a function
; whose frame is a page or more with a call here, rax holding the frame's
; size: touch every page of it, top down, so the stack's guard page is met
; in order. Every register is preserved; the caller moves rsp itself. An
; object rllvm lowers makes no such call, which is why rz's link commits the
; whole stack.
define void @___chkstk_ms() naked {
entry:
  call void asm sideeffect "
    pushq %rcx
    pushq %rax
    cmpq $$0x1000, %rax
    leaq 24(%rsp), %rcx
    jb 1f
2:
    subq $$0x1000, %rcx
    testq %rcx, (%rcx)
    subq $$0x1000, %rax
    cmpq $$0x1000, %rax
    ja 2b
1:
    subq %rax, %rcx
    testq %rcx, (%rcx)
    popq %rax
    popq %rcx
    retq
  ", "~{memory},~{dirflag},~{fpsr},~{flags}"()
  unreachable
}

; The bytes of one write to standard output (`fd` 1) or standard error (any
; other): how many were written, or -5 (EIO) when the write failed. A GUI
; program started with no such stream has a null handle for it: the bytes
; are taken and kept nowhere, as the null device does.
define weak i64 @ritz_platform_fd_write(i64 %fd, ptr %data, i64 %len) {
entry:
  %wrote_slot = alloca i32
  store i32 0, ptr %wrote_slot
  %is_out = icmp eq i64 %fd, 1
  ; STD_OUTPUT_HANDLE is -11, STD_ERROR_HANDLE -12.
  %which = select i1 %is_out, i32 -11, i32 -12
  %handle = call ptr @GetStdHandle(i32 %which)
  %absent = icmp eq ptr %handle, null
  br i1 %absent, label %discard, label %write
discard:
  ret i64 %len
write:
  ; One WriteFile takes a 32-bit count: a longer write is short, and the
  ; caller's loop sends the rest.
  %fits = icmp ult i64 %len, 1073741824
  %part = select i1 %fits, i64 %len, i64 1073741824
  %count = trunc i64 %part to i32
  %ok = call i32 @WriteFile(ptr %handle, ptr %data, i32 %count, ptr %wrote_slot, ptr null)
  %failed = icmp eq i32 %ok, 0
  %wrote = load i32, ptr %wrote_slot
  %wrote64 = zext i32 %wrote to i64
  %result = select i1 %failed, i64 -5, i64 %wrote64
  ret i64 %result
}

; ritzlib's core (memory, hashmap) declares these platform hooks instead of
; importing ritzlib.sys. ritzlib.sys defines them; these weak copies stand
; when a program never links sys. Pages come from VirtualAlloc (MEM_COMMIT |
; MEM_RESERVE = 0x3000, PAGE_READWRITE = 4) and go back whole with
; VirtualFree (MEM_RELEASE = 0x8000), which takes the base it was given and
; no length.
define weak ptr @ritz_platform_page_map(i64 %len) {
entry:
  %p = call ptr @VirtualAlloc(ptr null, i64 %len, i32 12288, i32 4)
  ret ptr %p
}

define weak i32 @ritz_platform_page_unmap(ptr %p, i64 %len) {
entry:
  %ok = call i32 @VirtualFree(ptr %p, i64 0, i32 32768)
  %failed = icmp eq i32 %ok, 0
  %result = select i1 %failed, i32 -22, i32 0
  ret i32 %result
}

define weak void @ritz_platform_fatal(ptr %msg, i64 %len, i32 %status) {
entry:
  %w1 = call i64 @ritz_platform_fd_write(i64 2, ptr %msg, i64 %len)
  %w2 = call i64 @ritz_platform_fd_write(i64 2, ptr @__ritz_platform_nl, i64 1)
  call void @ExitProcess(i32 %status)
  unreachable
}

; Fill the buffer from the system's generator: the bytes written. ProcessPrng
; does not fail.
define weak i64 @ritz_platform_random_key(ptr %dest, i64 %len) {
entry:
  %ok = call i32 @ProcessPrng(ptr %dest, i64 %len)
  ret i64 %len
}

; Printed text: without ritzlib.sys nothing is held, so a print is written
; at once and there is nothing to open, release or finish.
define weak void @ritz_platform_stdout_open() {
entry:
  ret void
}

define weak i64 @ritz_platform_stdout_write(ptr %data, i64 %len) {
entry:
  %n = call i64 @ritz_platform_fd_write(i64 1, ptr %data, i64 %len)
  ret i64 %n
}

define weak void @ritz_platform_stdout_release() {
entry:
  ret void
}

define weak i32 @ritz_platform_stdout_finish(i32 %status) {
entry:
  ret i32 %status
}
