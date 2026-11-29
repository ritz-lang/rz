# liba member: `answer` is twice `half`, which only libb defines.
    .text
    .global answer
answer:
    call half
    add %eax, %eax
    ret
