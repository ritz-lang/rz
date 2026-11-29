# The program the archive tests link: exits with `answer`'s value (42),
# which only an archive member defines.
    .text
    .global _start
_start:
    call answer
    mov %eax, %edi
    mov $60, %eax
    syscall
