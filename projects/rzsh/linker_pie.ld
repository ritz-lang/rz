/* PIE User program linker script for Harland */
/* Position-Independent Executable - can be loaded at any address */
/* Entry point is _start (provided by runtime) which calls main() and sys_exit() */

OUTPUT_FORMAT("elf64-x86-64")
OUTPUT_ARCH(i386:x86-64)
ENTRY(_start)

SECTIONS
{
    /* PIE: Base address will be determined at load time by the kernel */
    /* We use 0 here as a placeholder - the kernel will relocate to actual address */
    . = 0;

    /* ELF header and program headers */
    .text : {
        *(.text .text.*)
    }

    .rodata : {
        *(.rodata .rodata.*)
    }

    /* GOT and PLT for PIC code */
    .got : {
        *(.got)
    }

    /* The sections the linker makes for a PIE, where ld.lld's orphan
       placement would put them: .dynamic beside the GOT, the symbol and
       hash tables after the relocations. */
    .dynamic : {
        *(.dynamic)
    }

    .got.plt : {
        *(.got.plt)
    }

    /* Dynamic relocations (needed for PIE) */
    .rela.dyn : {
        *(.rela.dyn)
    }

    .rela.plt : {
        *(.rela.plt)
    }

    .dynsym : {
        *(.dynsym)
    }

    .gnu.hash : {
        *(.gnu.hash)
    }

    .hash : {
        *(.hash)
    }

    .dynstr : {
        *(.dynstr)
    }

    .data : {
        *(.data .data.*)
    }

    .bss : {
        *(.bss .bss.*)
        *(COMMON)
    }

    /* Discard unneeded sections */
    /DISCARD/ : {
        *(.comment)
        *(.note*)
        *(.eh_frame*)
    }
}
