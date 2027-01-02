# carried.s: the file `carried.ritz` prints, between two symbols.
    .section .rodata
    .global carried_text
    .global carried_text_end
carried_text:
    .incbin "carried.txt"
carried_text_end:
