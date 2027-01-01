/* lxk lies in libvm.machine's KERNEL_GPA to KERNEL_LIMIT, and the host
   refuses a load outside them. Page-aligned so the ELF headers are not a load. */
OUTPUT_FORMAT(elf64-x86-64)
OUTPUT_ARCH(i386:x86-64)
ENTRY(lxk_entry)

__image_start = 0x180000;
__image_limit = 0x3C0000;
/* Room kept free, so the link fails while every guest still starts. */
__image_reserve = 128K;

SECTIONS
{
    . = __image_start;

    .text : {
        *(.text .text.*)
    }

    .rodata : {
        *(.rodata .rodata.*)
    }

    .data : {
        *(.data .data.*)
    }

    .bss : {
        __bss_start = .;
        *(.bss .bss.*)
        *(COMMON)
        . = ALIGN(16);
        __bss_end = .;
    }

    /DISCARD/ : {
        *(.eh_frame)
        *(.eh_frame_hdr)
        *(.comment)
        *(.note*)
    }
}

ASSERT(__bss_end <= __image_limit - __image_reserve,
       "lxk leaves less than 128 KiB free below KERNEL_LIMIT")
