# The kernel's C-side symbols the seven .s objects and kernel.ll reference.
    .text
    .globl syscall_handler, exception_handler, cpu_event_handler, irq_handler, proc_reap_current
    .globl process_reap_exit, process_fault_exit, kernel_main, __stack_chk_fail, rt_tick, simd_save_current, simd_restore_current
    .globl ritz_platform_fatal
syscall_handler:
exception_handler:
cpu_event_handler:
irq_handler:
proc_reap_current:
process_reap_exit:
process_fault_exit:
kernel_main:
__stack_chk_fail:
rt_tick:
ritz_platform_fatal:
simd_save_current:
simd_restore_current:
    ret

    .data
    .globl __stack_chk_guard, rt_ticks, smap_on
    .p2align 3
__stack_chk_guard:
    .quad 0
rt_ticks:
    .quad 0
smap_on:
    .byte 0
