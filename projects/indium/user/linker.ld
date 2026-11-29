/* User program linker script for Harland */
/* Links at 4GB virtual address, above kernel's identity-mapped region */
/* Its bins (minimal_syscall, portable_getpid) link no runtime: the entry is */
/* main, which makes its own exit syscall. ENTRY(_start) named a symbol no */
/* input defines, and ld.lld wrote these images with entry 0 (AGAST #4812). */

OUTPUT_FORMAT("elf64-x86-64")
OUTPUT_ARCH(i386:x86-64)
ENTRY(main)

SECTIONS
{
    /* Start at 4GB - well above the 1GB identity-mapped region */
    . = 0x100000000;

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
    }
}
