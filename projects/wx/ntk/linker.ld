/* ntk lies in libvm.machine's KERNEL_GPA to KERNEL_LIMIT. The host refuses
   a load outside them, and zeroes .bss as it places it. */
OUTPUT_FORMAT(elf64-x86-64)
OUTPUT_ARCH(i386:x86-64)
ENTRY(ntk_entry)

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
        *(.bss .bss.*)
        *(COMMON)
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
       "ntk leaves less than 128 KiB free below KERNEL_LIMIT")
