# A program whose functions and data each have a section of their own, as
# rllvm writes under -ffunction-sections -fdata-sections: `_start` reaches
# `used` and `kept_str`; `dead` reaches `dead_too`, `dead_str` and
# `dead_count`, and nothing reaches `dead`. `.keep_me` and `.plain` are
# named by no code. The line table has a sequence for `used` and one for
# `dead`. No absolute pointers, so a PIE link has no load-time relocations.
    .section .text._start,"ax",@progbits
    .globl _start
_start:
    call used
    leaq kept_str(%rip), %rdi
    ret

    .section .text.used,"ax",@progbits
used:
    ret

    .section .text.dead,"ax",@progbits
dead:
    leaq dead_str(%rip), %rdi
    incq dead_count(%rip)
    call dead_too
    ret

    .section .text.dead_too,"ax",@progbits
dead_too:
    ret

    .section .rodata.kept_str,"a",@progbits
kept_str:
    .ascii "kept-marker"

    .section .rodata.dead_str,"a",@progbits
dead_str:
    .ascii "dead-marker"

    .section .data.dead_count,"aw",@progbits
dead_count:
    .quad 7

    .section .bss.dead_zero,"aw",@nobits
    .skip 16

    .section .keep_me,"a",@progbits
    .ascii "keep-marker"

    .section .plain,"a",@progbits
    .ascii "plain-marker"

    .section .debug_line,"",@progbits
    .quad used
    .quad dead
