/* gc.s under --gc-sections: .keep_me stays because the script KEEPs it,
   .plain goes because it is only claimed. */
ENTRY(_start)
SECTIONS
{
    . = 0x400000;
    .text : { *(.text .text.*) }
    .rodata : { *(.rodata .rodata.*) }
    .tables : { KEEP(*(.keep_me)) *(.plain) }
    .data : { *(.data .data.*) }
    .bss : { *(.bss .bss.*) }
}
