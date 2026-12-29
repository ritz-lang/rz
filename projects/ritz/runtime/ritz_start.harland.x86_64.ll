; Ritz Runtime Entry Point for Harland: the one `_start` there
; (docs/V1_ABI_CLEANUP.md, AGAST #200). It calls `main(argc, argv, envp)`,
; as runtime/ritz_start.x86_64.ll does on Linux.
;
; Register layout at _start (passed by Harland kernel):
;   RDI = argc
;   RSI = argv (pointer to array of string pointers)
;   RDX = envp (may be NULL on Harland)
;
; This differs from Linux where argc/argv are on the stack.
; The kernel's jump_to_userspace_with_args passes them in registers.
;
; Harland syscall numbers (ritzlib.harland.abi, group << 8 | index):
;   SYS_EXIT = 513 (0x201)

target triple = "x86_64-unknown-none"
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
    # argc, argv and envp are already in RDI, RSI and RDX. The stack is
    # 16-aligned at the call, as the SysV ABI wants and as the Linux shim
    # does (the old two-arg Harland shim left it 8 off).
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
    movq $$513, %rax
    syscall
  ", "~{rax},~{rdi},~{rsi},~{rdx},~{rsp},~{rcx},~{r11},~{memory}"()
  unreachable
}

; AGAST #4119: ritzlib's core (memory, hashmap) declares these platform hooks
; instead of importing ritzlib.sys, so it builds freestanding. ritzlib.sys
; defines them; these weak copies stand when a program imports no hosted
; module and so never links sys. Anonymous mmap is 2817 (0xB01) and munmap
; is 2818 (0xB02). PROT_READ|PROT_WRITE is 3 and MAP_PRIVATE|MAP_ANONYMOUS
; is 0x22. Write is 258 (0x102), GetRandom is 2821 (0xB05), and fatal
; writes the message plus a newline on stderr, then exit (513).
define weak i8* @ritz_platform_page_map(i64 %len) {
entry:
  %r = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},{rsi},{rdx},{r10},{r8},{r9},~{rcx},~{r11},~{memory}"(i64 2817, i64 0, i64 %len, i64 3, i64 34, i64 -1, i64 0)
  %p = inttoptr i64 %r to i8*
  ret i8* %p
}

define weak i32 @ritz_platform_page_unmap(i8* %p, i64 %len) {
entry:
  %a = ptrtoint i8* %p to i64
  %r = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},{rsi},~{rcx},~{r11},~{memory}"(i64 2818, i64 %a, i64 %len)
  %t = trunc i64 %r to i32
  ret i32 %t
}

; The newline is stack storage, not a private constant: an absolute
; (R_X86_64_64) relocation against a local symbol is not allowed in a PIE,
; and rllvm lowers `ptrtoint @constant` to exactly that. An alloca is
; frame-relative, so the shim links through both rld and ld.lld (AGAST
; #5094: the producer bootstrap links every bin, including the Harland
; ones, with ld).
define weak void @ritz_platform_fatal(i8* %msg, i64 %len, i32 %status) {
entry:
  %m = ptrtoint i8* %msg to i64
  %w1 = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 258, i64 2, i64 %m, i64 %len)
  %nl = alloca i8, align 1
  store i8 10, i8* %nl
  %nlp = ptrtoint i8* %nl to i64
  %w2 = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 258, i64 2, i64 %nlp, i64 1)
  %s = sext i32 %status to i64
  %x = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 513, i64 %s)
  unreachable
}

; Harland GetRandom (2821, 0xB05): fill the buffer, return bytes written or -errno.
define weak i64 @ritz_platform_random_key(i8* %dest, i64 %len) {
entry:
  %d = ptrtoint i8* %dest to i64
  %r = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 2821, i64 %d, i64 %len, i64 0)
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
