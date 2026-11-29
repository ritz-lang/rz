# liba member nothing wants: never pulled, so its `_start` is no duplicate
# and its undefined `nowhere` is no error.
    .text
    .global _start, unused
_start:
unused:
    call nowhere
    ret
