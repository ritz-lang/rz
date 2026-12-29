; Ritz Runtime Entry Point: the one `_start` (docs/V1_ABI_CLEANUP.md, AGAST #200)
;
; Every program is entered here and calls `main(argc, argv, envp)`.
; A user's `fn main() -> i32` ignores the registers (SysV); every other
; `main` (`pub fn main(args: Span<StrView>, ...)`, or one returning nothing) is
; reached through the adapter `main` the compiler adds (ritz0/main_abi.py,
; ritz1/src/main_abi.ritz), which builds the spans in Ritz. C's argc/argv
; `main` is refused (AGAST #204). This shim is the one entry stub the runtime
; needs: the kernel enters at `_start` with argc/argv/envp on the stack, not in
; registers, and with no return address.
;
; Stack layout at _start:
;   (%rsp)     = argc
;   8(%rsp)    = argv[0]
;   ...        = argv[1], ..., argv[argc-1], NULL
;   ...        = envp[0], envp[1], ..., NULL
;
; envp = argv + (argc + 1) * 8

target triple = "x86_64-unknown-linux-gnu"
target datalayout = ""

; AGAST #3737: the kernel's envp, for ritzlib.os.env. Weak: ritzlib/os/env.ritz
; defines it too (one storage after linking); without os/env this one stands.
@__ritz_envp = weak global i8** null

declare i32 @main(i32 %argc, i8** %argv, i8** %envp)

; No alignstack(16) "no-builtins" (AGAST #1326): the body is one asm block,
; so loop-idiom has no loop to rewrite and there is no prologue to align.
define void @_start() naked {
entry:
  call void asm sideeffect "
    movq (%rsp), %rdi
    leaq 8(%rsp), %rsi
    movq %rdi, %rax
    addq $$1, %rax
    shlq $$3, %rax
    leaq 8(%rsp,%rax), %rdx
    movq %rdx, __ritz_envp(%rip)
    movq %rdi, %rbx
    movq %rsi, %r12
    movq %rdx, %r13
    andq $$-16, %rsp
    call ritz_platform_stdout_open
    movq %rbx, %rdi
    movq %r12, %rsi
    movq %r13, %rdx
    call main
    movl %eax, %edi
    call ritz_platform_stdout_finish
    movl %eax, %edi
    movq $$60, %rax
    syscall
  ", "~{rax},~{rdi},~{rsi},~{rdx},~{rsp},~{rcx},~{r11},~{memory}"()
  unreachable
}

; AGAST #4119: ritzlib's core (memory, hashmap) declares these platform hooks
; instead of importing ritzlib.sys, so it builds freestanding. ritzlib.sys
; defines them; these weak copies stand when a program imports no hosted
; module and so never links sys. Same as sys's: anonymous mmap/munmap (9, 11,
; PROT_READ|PROT_WRITE = 3, MAP_PRIVATE|MAP_ANONYMOUS = 0x22, the same on
; Linux), getrandom (318), and msg plus a newline on stderr, then exit(60).
define weak i8* @ritz_platform_page_map(i64 %len) {
entry:
  %r = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},{rsi},{rdx},{r10},{r8},{r9},~{rcx},~{r11},~{memory}"(i64 9, i64 0, i64 %len, i64 3, i64 34, i64 -1, i64 0)
  %p = inttoptr i64 %r to i8*
  ret i8* %p
}

define weak i32 @ritz_platform_page_unmap(i8* %p, i64 %len) {
entry:
  %a = ptrtoint i8* %p to i64
  %r = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},{rsi},~{rcx},~{r11},~{memory}"(i64 11, i64 %a, i64 %len)
  %t = trunc i64 %r to i32
  ret i32 %t
}

@__ritz_platform_nl = private constant [1 x i8] c"\0A"

define weak void @ritz_platform_fatal(i8* %msg, i64 %len, i32 %status) {
entry:
  %m = ptrtoint i8* %msg to i64
  %w1 = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %m, i64 %len)
  %nl = ptrtoint [1 x i8]* @__ritz_platform_nl to i64
  %w2 = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %nl, i64 1)
  %s = sext i32 %status to i64
  %x = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 %s)
  unreachable
}

; getrandom(2): fill the buffer, return bytes written or -errno.
define weak i64 @ritz_platform_random_key(i8* %dest, i64 %len) {
entry:
  %d = ptrtoint i8* %dest to i64
  %r = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 318, i64 %d, i64 %len, i64 0)
  ret i64 %r
}

; Printed text (ritzlib.sys, "Standard output's buffer"): `_start` opens the
; buffer before main and writes it out after, taking the exit status from it.
; These weak copies stand in a program without ritzlib.sys, whose prints are
; written at once.
define weak void @ritz_platform_stdout_open() {
entry:
  ret void
}

define weak i32 @ritz_platform_stdout_finish(i32 %status) {
entry:
  ret i32 %status
}
