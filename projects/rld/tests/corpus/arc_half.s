# libb member: `half` is `base` + 1, and `base` is back in liba, so the
# archives resolve only as a group.
    .text
    .global half
half:
    call base
    add $1, %eax
    ret
