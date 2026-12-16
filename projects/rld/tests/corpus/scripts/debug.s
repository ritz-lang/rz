# A program with line tables, as rllvm writes for every Ritz object: its
# `.debug_line` (and `as`'s other DWARF sections) are not allocated, so no
# script has to place them. No absolute pointers, so a PIE link of it has no
# load-time relocations and its loaded bytes match ld.lld's. Its `_start`
# is weak: linked alone it is the entry, beside program.s it gives way.
    .file 1 "debug.ritz"
    .text
    .weak _start
_start:
    .loc 1 1 0
    movl $60, %eax
    .loc 1 2 0
    leaq msg(%rip), %rdi
    syscall

    .section .rodata,"a"
msg:
    .ascii "hi"
