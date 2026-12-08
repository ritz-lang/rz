# v0 hypervisor probe.
#
# Freestanding multiboot kernel, 32-bit protected mode with PAE paging.
# It does not boot Harland. It prints CPUID SVM/NPT and VMX/EPT, then
# VMRUNs a guest whose only instruction is VMMCALL and prints the exit
# reason and the RDTSC round trip. Nested paging uses the same PAE
# identity map as the host. When CPUID reports VMX and EPT, the same
# binary VMLAUNCHes a guest whose only instruction is VMCALL.
#
#   as --32 -o v0.o v0.S
#   ld -m elf_i386 -T v0.ld -o v0.elf v0.o
#   qemu-system-x86_64 -accel tcg -cpu qemu64,+svm,+npt -m 128M \
#     -display none -serial stdio -monitor none -no-reboot \
#     -device isa-debug-exit,iobase=0xf4,iosize=0x04 -kernel v0.elf

.set MB_MAGIC, 0x1BADB002
.set EFER, 0xC0000080
.set EFER_SVME, 0x1000
.set VM_CR, 0xC0010114
.set VM_HSAVE_PA, 0xC0010117
.set COM, 0x3f8
.set DEBUG_EXIT, 0xf4
.set SVM_EXIT_VMMCALL, 0x81
.set SVM_EXIT_NPF, 0x400

.section .multiboot, "a"
.align 4
.long MB_MAGIC
.long 0
.long -(MB_MAGIC)

.section .text
.code32
.global _start
_start:
    cli
    cld
    lgdt gdtr
    mov $0x10, %ax
    mov %ax, %ds
    mov %ax, %es
    mov %ax, %ss
    mov $stack_top, %esp
    ljmp $0x08, $prot

prot:
    # PAE identity map of the first gigabyte as 2 MB pages. The image is
    # linked at 1 MB, so every address below is both virtual and physical.
    mov $pd, %edi
    xor %eax, %eax
    mov $512, %ecx
fill_pd:
    mov %eax, %edx
    # Present, writable, user, accessed, dirty, 2 MB. User so a
    # guest at CPL 3 does not take a nested protection fault.
    or $0xE7, %edx
    mov %edx, (%edi)
    movl $0, 4(%edi)
    add $8, %edi
    add $0x200000, %eax
    dec %ecx
    jnz fill_pd
    mov $pdpt, %edi
    mov $pd, %eax
    or $1, %eax
    mov %eax, (%edi)
    movl $0, 4(%edi)

    mov $pdpt, %eax
    mov %eax, %cr3
    mov %cr4, %eax
    or $0x20, %eax
    mov %eax, %cr4
    mov %cr0, %eax
    or $0x80000001, %eax
    mov %eax, %cr0

    call serial_init
    mov $msg_banner, %esi
    call puts

    mov $1, %eax
    cpuid
    mov %ecx, %ebx
    shr $5, %ebx
    and $1, %ebx
    mov %ebx, vmx_have
    mov $msg_vmx, %esi
    call puts
    mov vmx_have, %eax
    call putdec
    mov $10, %al
    call putchar

    movl $0, ept_have
    cmpl $0, vmx_have
    je report_ept
    # Secondary controls exist when primary allow-1 has bit 31.
    # EPT is bit 1 of the secondary allow-1 set.
    mov $0x482, %ecx
    rdmsr
    test $0x80000000, %edx
    jz report_ept
    mov $0x48B, %ecx
    rdmsr
    test $2, %edx
    jz report_ept
    movl $1, ept_have
report_ept:
    mov $msg_ept, %esi
    call puts
    mov ept_have, %eax
    call putdec
    mov $10, %al
    call putchar

    movl $0, svm_have
    movl $0, npt_have
    mov $0x80000000, %eax
    cpuid
    cmp $0x80000001, %eax
    jb report_svm
    mov $0x80000001, %eax
    cpuid
    mov %ecx, %ebx
    shr $2, %ebx
    and $1, %ebx
    mov %ebx, svm_have
    mov $0x80000000, %eax
    cpuid
    cmp $0x8000000A, %eax
    jb report_svm
    mov $0x8000000A, %eax
    cpuid
    and $1, %edx
    mov %edx, npt_have
report_svm:
    mov $msg_svm, %esi
    call puts
    mov svm_have, %eax
    call putdec
    mov $10, %al
    call putchar
    mov $msg_npt, %esi
    call puts
    mov npt_have, %eax
    call putdec
    mov $10, %al
    call putchar

    cmpl $0, svm_have
    je after_svm
    mov $VM_CR, %ecx
    rdmsr
    test $0x10, %eax
    jz svm_on
    mov $msg_svm_off, %esi
    call puts
    jmp after_svm
svm_on:
    call do_svm
after_svm:
    cmpl $0, vmx_have
    je vmx_no
    cmpl $0, ept_have
    je ept_no
    call do_vmx
    jmp bye
ept_no:
    mov $msg_ept_no, %esi
    call puts
    jmp bye
vmx_no:
    mov $msg_vmx_no, %esi
    call puts
bye:
    mov $0x10, %eax
    mov $DEBUG_EXIT, %edx
    out %eax, %dx
1:
    cli
    hlt
    jmp 1b

# One VMRUN. The guest is 32-bit, paging off, and executes VMMCALL.
# NPT is the host's PAE identity map.
do_svm:
    mov $EFER, %ecx
    rdmsr
    or $EFER_SVME, %eax
    wrmsr
    mov $VM_HSAVE_PA, %ecx
    mov $hsave, %eax
    xor %edx, %edx
    wrmsr

    mov $vmcb, %ebx
    # Intercept qword at 0x0C: misc2 in the high half. Bit 32 = VMRUN,
    # bit 33 = VMMCALL, so the high dword is 3.
    movl $0, 0x0C(%ebx)
    movl $3, 0x10(%ebx)
    movl $1, 0x58(%ebx)
    movl $1, 0x90(%ebx)
    movl $0, 0x94(%ebx)
    movl $pdpt, 0xB0(%ebx)
    movl $0, 0xB4(%ebx)

    mov $0x400, %edi
    mov $0x10, %ax
    mov $0xC093, %dx
    call set_seg
    mov $0x410, %edi
    mov $0x08, %ax
    mov $0xC09B, %dx
    call set_seg
    mov $0x420, %edi
    mov $0x10, %ax
    mov $0xC093, %dx
    call set_seg
    mov $0x430, %edi
    mov $0x10, %ax
    mov $0xC093, %dx
    call set_seg
    movw $gdt_len, 0x464(%ebx)
    movl $gdt, 0x468(%ebx)
    movw $0xFFF, 0x484(%ebx)

    movl $0x1000, 0x4D0(%ebx)
    movl $0x31, 0x558(%ebx)
    movl $2, 0x570(%ebx)
    movl $guest_entry, 0x578(%ebx)
    movl $guest_stack_top, 0x5D8(%ebx)
    movb $0, 0x4CB(%ebx)

    mov $msg_vmrun, %esi
    call puts
    lfence
    rdtsc
    mov %eax, tsc_lo
    mov %edx, tsc_hi
    mov $vmcb, %eax
    vmrun
    lfence
    rdtsc
    sub tsc_lo, %eax
    sbb tsc_hi, %edx
    mov %eax, cyc_lo
    mov %edx, cyc_hi

    mov $msg_exit, %esi
    call puts
    mov 0x74(%ebx), %eax
    call puthex
    mov 0x70(%ebx), %eax
    mov %eax, exit_code
    call puthex
    mov $10, %al
    call putchar
    mov $msg_info, %esi
    call puts
    mov 0x7C(%ebx), %eax
    call puthex
    mov 0x78(%ebx), %eax
    call puthex
    mov $32, %al
    call putchar
    mov 0x84(%ebx), %eax
    call puthex
    mov 0x80(%ebx), %eax
    call puthex
    mov $10, %al
    call putchar

    mov $msg_reason, %esi
    call puts
    mov exit_code, %eax
    cmpl $SVM_EXIT_VMMCALL, %eax
    je .Lvmmcall
    cmpl $SVM_EXIT_NPF, %eax
    je .Lnpf
    cmpl $-1, %eax
    je .Linvalid
    mov $msg_other, %esi
    jmp .Lreason
.Lvmmcall:
    mov $msg_vmmcall, %esi
    jmp .Lreason
.Lnpf:
    mov $msg_npf, %esi
    jmp .Lreason
.Linvalid:
    mov $msg_invalid, %esi
.Lreason:
    call puts
    mov $msg_basis, %esi
    call puts
    mov $msg_cycles, %esi
    call puts
    mov cyc_hi, %eax
    call puthex
    mov cyc_lo, %eax
    call puthex
    mov $10, %al
    call putchar
    # Also the low half in decimal, which is the whole count when the
    # high half is zero. TCG's one-exit delta fits.
    mov $msg_cycles_dec, %esi
    call puts
    mov cyc_lo, %eax
    call putdec
    mov $10, %al
    call putchar
    ret

# selector ax, attrib dx, byte offset edi. ebx is the VMCB. Limit is 4G.
set_seg:
    mov %ax, (%ebx, %edi)
    mov %dx, 2(%ebx, %edi)
    movl $0xFFFFFFFF, 4(%ebx, %edi)
    movl $0, 8(%ebx, %edi)
    movl $0, 12(%ebx, %edi)
    ret

# VMX. Only called when CPUID reported VMX and EPT. Host stays in
# protected mode, so the exit controls do not ask for a long-mode host.
do_vmx:
    mov $msg_vmx_try, %esi
    call puts
    mov $0x3A, %ecx
    rdmsr
    test $1, %eax
    jnz .Llocked
    or $5, %eax
    xor %edx, %edx
    wrmsr
    jmp .Lfeat
.Llocked:
    test $4, %eax
    jnz .Lfeat
    mov $msg_vmx_locked, %esi
    call puts
    ret
.Lfeat:
    mov %cr4, %eax
    or $0x2000, %eax
    mov %eax, %cr4
    mov $0x480, %ecx
    rdmsr
    mov %eax, vmxon_region
    mov %eax, vmcs_region
    movl $vmxon_region, vmxon_ptr
    movl $0, vmxon_ptr + 4
    movl $vmcs_region, vmcs_ptr
    movl $0, vmcs_ptr + 4
    vmxon vmxon_ptr
    jc .Lfail
    vmclear vmcs_ptr
    jc .Lfail
    vmptrld vmcs_ptr
    jc .Lfail
    call ept_map
    call vmcs_fill
    jc .Lfail
    mov $msg_vmlaunch, %esi
    call puts
    lfence
    rdtsc
    mov %eax, tsc_lo
    mov %edx, tsc_hi
    vmlaunch
.Lfail:
    mov $msg_vmx_fail, %esi
    call puts
    mov $0x4400, %eax
    vmread %eax, %eax
    mov $msg_exit, %esi
    call puts
    call puthex
    mov $10, %al
    call putchar
    mov $msg_reason, %esi
    call puts
    mov $msg_other, %esi
    call puts
    ret

# VM-exit lands here. HOST_RIP. Basic exit reason 18 is VMCALL.
vmexit_landing:
    lfence
    rdtsc
    sub tsc_lo, %eax
    sbb tsc_hi, %edx
    mov %eax, cyc_lo
    mov %edx, cyc_hi
    mov $0x4402, %eax
    vmread %eax, %eax
    mov %eax, exit_code
    mov $msg_exit, %esi
    call puts
    call puthex
    mov $10, %al
    call putchar
    mov $msg_reason, %esi
    call puts
    mov exit_code, %eax
    and $0xFFFF, %eax
    cmpl $18, %eax
    jne .Lvm_other
    mov $msg_vmcall, %esi
    jmp .Lvm_done
.Lvm_other:
    mov $msg_other, %esi
.Lvm_done:
    call puts
    mov $msg_basis, %esi
    call puts
    mov $msg_cycles, %esi
    call puts
    mov cyc_hi, %eax
    call puthex
    mov cyc_lo, %eax
    call puthex
    mov $10, %al
    call putchar
    mov $msg_cycles_dec, %esi
    call puts
    mov cyc_lo, %eax
    call putdec
    mov $10, %al
    call putchar
    jmp bye

# edi = field, eax = value. Carry set if VMWRITE fails.
# A 64-bit or natural-width field (encoding >= 0x2000, low bit clear)
# also gets its high half written as zero. The link pointer's high half
# is rewritten to all-ones by the caller after this returns.
vmw:
    mov %eax, %edx
    mov %edi, %eax
    vmwrite %edx, %eax
    jc 9f
    cmp $0x2000, %edi
    jb 8f
    test $1, %edi
    jnz 8f
    mov %edi, %eax
    or $1, %eax
    xor %edx, %edx
    vmwrite %edx, %eax
    ret
8:
    clc
9:
    ret

vmcs_fill:
    # Controls: take the allow-0 set (bits that must be 1) and add the
    # bits this guest needs.
    mov $0x481, %ecx
    rdmsr
    mov $0x4000, %edi
    call vmw
    jc .Lvf
    mov $0x482, %ecx
    rdmsr
    or $0x80000000, %eax
    mov $0x4002, %edi
    call vmw
    jc .Lvf
    mov $0x48B, %ecx
    rdmsr
    or $0x82, %eax
    mov $0x401E, %edi
    call vmw
    jc .Lvf
    mov $0x483, %ecx
    rdmsr
    mov $0x400C, %edi
    call vmw
    jc .Lvf
    mov $0x484, %ecx
    rdmsr
    mov $0x4012, %edi
    call vmw
    jc .Lvf
    # EPT pointer: WB (6), walk length 4 encoded as 3. The tables are
    # EPT's own, not the PAE map the SVM path uses.
    mov $ept_pml4, %eax
    or $0x1E, %eax
    mov $0x201A, %edi
    call vmw
    jc .Lvf
    mov $0, %eax
    mov $0x201B, %edi
    call vmw
    jc .Lvf
    # Link pointer, all ones.
    mov $0xFFFFFFFF, %eax
    mov $0x2800, %edi
    call vmw
    jc .Lvf
    mov $0x2801, %edi
    call vmw
    jc .Lvf

    mov $0x31, %eax
    mov $0x6800, %edi
    call vmw
    jc .Lvf
    xor %eax, %eax
    mov $0x6802, %edi
    call vmw
    jc .Lvf
    xor %eax, %eax
    mov $0x6804, %edi
    call vmw
    jc .Lvf
    mov $2, %eax
    mov $0x6820, %edi
    call vmw
    jc .Lvf
    mov $guest_stack_top, %eax
    mov $0x681C, %edi
    call vmw
    jc .Lvf
    mov $guest_vmcall, %eax
    mov $0x681E, %edi
    call vmw
    jc .Lvf

    mov $0x08, %eax
    mov $0x0802, %edi
    call vmw
    jc .Lvf
    mov $0xFFFFFFFF, %eax
    mov $0x4802, %edi
    call vmw
    jc .Lvf
    mov $0xC09B, %eax
    mov $0x4816, %edi
    call vmw
    jc .Lvf
    xor %eax, %eax
    mov $0x6808, %edi
    call vmw
    jc .Lvf

    mov $0x10, %eax
    mov $0x0800, %edi
    call vmw
    jc .Lvf
    mov $0x0804, %edi
    mov $0x10, %eax
    call vmw
    jc .Lvf
    mov $0x0806, %edi
    mov $0x10, %eax
    call vmw
    jc .Lvf
    mov $0x0808, %edi
    mov $0x10, %eax
    call vmw
    jc .Lvf
    mov $0x080A, %edi
    mov $0x10, %eax
    call vmw
    jc .Lvf
    mov $0xFFFFFFFF, %eax
    mov $0x4800, %edi
    call vmw
    jc .Lvf
    mov $0x4804, %edi
    call vmw
    jc .Lvf
    mov $0x4806, %edi
    call vmw
    jc .Lvf
    mov $0x4808, %edi
    call vmw
    jc .Lvf
    mov $0x480A, %edi
    call vmw
    jc .Lvf
    mov $0xC093, %eax
    mov $0x4814, %edi
    call vmw
    jc .Lvf
    mov $0x4818, %edi
    call vmw
    jc .Lvf
    mov $0x481A, %edi
    call vmw
    jc .Lvf
    mov $0x481C, %edi
    call vmw
    jc .Lvf
    mov $0x481E, %edi
    call vmw
    jc .Lvf
    xor %eax, %eax
    mov $0x6806, %edi
    call vmw
    jc .Lvf
    mov $0x680A, %edi
    call vmw
    jc .Lvf
    mov $0x680C, %edi
    call vmw
    jc .Lvf
    mov $0x680E, %edi
    call vmw
    jc .Lvf
    mov $0x6810, %edi
    call vmw
    jc .Lvf

    xor %eax, %eax
    mov $0x080C, %edi
    call vmw
    jc .Lvf
    mov $0x10000, %eax
    mov $0x4820, %edi
    call vmw
    jc .Lvf
    mov $0x18, %eax
    mov $0x080E, %edi
    call vmw
    jc .Lvf
    mov $0x68, %eax
    mov $0x480E, %edi
    call vmw
    jc .Lvf
    mov $0x89, %eax
    mov $0x4822, %edi
    call vmw
    jc .Lvf
    mov $tss, %eax
    mov $0x6814, %edi
    call vmw
    jc .Lvf
    mov $gdt, %eax
    mov $0x6816, %edi
    call vmw
    jc .Lvf
    mov $gdt_len, %eax
    mov $0x4810, %edi
    call vmw
    jc .Lvf
    xor %eax, %eax
    mov $0x6818, %edi
    call vmw
    jc .Lvf
    mov $0xFFF, %eax
    mov $0x4812, %edi
    call vmw
    jc .Lvf
    xor %eax, %eax
    mov $0x4824, %edi
    call vmw
    jc .Lvf
    mov $0x4826, %edi
    call vmw
    jc .Lvf

    # Host.
    mov %cr0, %eax
    mov $0x6C00, %edi
    call vmw
    jc .Lvf
    mov %cr3, %eax
    mov $0x6C02, %edi
    call vmw
    jc .Lvf
    mov %cr4, %eax
    mov $0x6C04, %edi
    call vmw
    jc .Lvf
    mov $0x08, %eax
    mov $0x0C02, %edi
    call vmw
    jc .Lvf
    mov $0x10, %eax
    mov $0x0C00, %edi
    call vmw
    jc .Lvf
    mov $0x0C04, %edi
    call vmw
    jc .Lvf
    xor %eax, %eax
    mov $0x0C06, %edi
    call vmw
    jc .Lvf
    mov $0x0C08, %edi
    call vmw
    jc .Lvf
    mov $0x0C0A, %edi
    call vmw
    jc .Lvf
    mov $0x18, %eax
    mov $0x0C0C, %edi
    call vmw
    jc .Lvf
    mov $tss, %eax
    mov $0x6C0A, %edi
    call vmw
    jc .Lvf
    mov $gdt, %eax
    mov $0x6C0C, %edi
    call vmw
    jc .Lvf
    xor %eax, %eax
    mov $0x6C0E, %edi
    call vmw
    jc .Lvf
    mov $stack_top, %eax
    mov $0x6C14, %edi
    call vmw
    jc .Lvf
    mov $vmexit_landing, %eax
    mov $0x6C16, %edi
    call vmw
.Lvf:
    ret

serial_init:
    mov $COM + 1, %dx
    xor %al, %al
    out %al, %dx
    mov $COM + 3, %dx
    mov $0x80, %al
    out %al, %dx
    mov $COM, %dx
    mov $1, %al
    out %al, %dx
    mov $COM + 1, %dx
    xor %al, %al
    out %al, %dx
    mov $COM + 3, %dx
    mov $3, %al
    out %al, %dx
    mov $COM + 4, %dx
    mov $3, %al
    out %al, %dx
    ret

putchar:
    push %eax
    mov $COM + 5, %dx
1:
    in %dx, %al
    test $0x20, %al
    jz 1b
    pop %eax
    mov $COM, %dx
    out %al, %dx
    ret

puts:
    mov (%esi), %al
    test %al, %al
    jz 1f
    call putchar
    inc %esi
    jmp puts
1:
    ret

puthex:
    push %ebx
    push %ecx
    mov %eax, %ebx
    mov $28, %ecx
1:
    mov %ebx, %eax
    shr %cl, %eax
    and $0xF, %eax
    cmp $10, %al
    jb 2f
    add $7, %al
2:
    add $'0', %al
    call putchar
    sub $4, %ecx
    jns 1b
    pop %ecx
    pop %ebx
    ret

putdec:
    push %ebx
    push %ecx
    push %edi
    mov %eax, %ebx
    mov $decbuf + 12, %edi
    movb $0, (%edi)
1:
    xor %edx, %edx
    mov %ebx, %eax
    mov $10, %ecx
    div %ecx
    add $'0', %dl
    dec %edi
    mov %dl, (%edi)
    mov %eax, %ebx
    test %eax, %eax
    jnz 1b
    mov %edi, %esi
    call puts
    pop %edi
    pop %ecx
    pop %ebx
    ret

guest_entry:
    vmmcall
    ud2

guest_vmcall:
    vmcall
    ud2

# 4-level EPT identity map of the first gigabyte. Leaf bits are EPT's
# (read, write, execute, WB, 2 MB), not the x86 page-table bits.
ept_map:
    mov $ept_pd, %edi
    xor %eax, %eax
    mov $512, %ecx
1:
    mov %eax, %edx
    or $0xB7, %edx
    mov %edx, (%edi)
    movl $0, 4(%edi)
    add $8, %edi
    add $0x200000, %eax
    dec %ecx
    jnz 1b
    mov $ept_pd, %eax
    or $7, %eax
    mov %eax, ept_pdpt
    movl $0, ept_pdpt + 4
    mov $ept_pdpt, %eax
    or $7, %eax
    mov %eax, ept_pml4
    movl $0, ept_pml4 + 4
    mov $tss, %eax
    mov %ax, gdt + 26
    shr $16, %eax
    mov %al, gdt + 28
    mov %ah, gdt + 31
    ret

.section .rodata
msg_banner: .asciz "v0 probe\n"
msg_svm: .asciz "cpuid svm="
msg_npt: .asciz "cpuid npt="
msg_vmx: .asciz "cpuid vmx="
msg_ept: .asciz "cpuid ept="
msg_svm_off: .asciz "svm locked off\n"
msg_vmrun: .asciz "vmrun guest=vmmcall\n"
msg_exit: .asciz "vmrun exit=0x"
msg_info: .asciz "vmrun info=0x"
msg_reason: .asciz "vmrun reason="
msg_vmmcall: .asciz "vmmcall\n"
msg_vmcall: .asciz "vmcall\n"
msg_npf: .asciz "npf\n"
msg_invalid: .asciz "invalid\n"
msg_other: .asciz "other\n"
msg_basis: .asciz "vmrun basis=rdtsc\n"
msg_cycles: .asciz "vmrun cycles=0x"
msg_cycles_dec: .asciz "vmrun cycles_dec="
msg_vmx_no: .asciz "vmx absent\n"
msg_ept_no: .asciz "vmx ept absent\n"
msg_vmx_try: .asciz "vmx guest=vmcall\n"
msg_vmlaunch: .asciz "vmlaunch guest=vmcall\n"
msg_vmx_locked: .asciz "vmx locked off\n"
msg_vmx_fail: .asciz "vmx instruction failed\n"

.section .data
svm_have: .long 0
npt_have: .long 0
vmx_have: .long 0
ept_have: .long 0
tsc_lo: .long 0
tsc_hi: .long 0
cyc_lo: .long 0
cyc_hi: .long 0
exit_code: .long 0
vmxon_ptr: .quad 0
vmcs_ptr: .quad 0
decbuf: .skip 16

.align 8
gdt:
    .quad 0
    .quad 0x00CF9B000000FFFF
    .quad 0x00CF93000000FFFF
    # 32-bit TSS, base filled in at runtime? The base is zero here and
    # the descriptor is rebuilt below if VMX runs. Limit 0x67, type 0x89,
    # present. Base is patched in do_vmx's absence: vmcs_fill writes the
    # TR base from the `tss` symbol, and the selector only has to index
    # a present TSS descriptor. Base 0 in the GDT is wrong if the CPU
    # reloads TR from the GDT. Patch it before VMXON.
    .word 0x0067
    .word 0
    .byte 0
    .byte 0x89
    .byte 0x00
    .byte 0
gdt_end:
.set gdt_len, gdt_end - gdt - 1
gdtr:
    .word gdt_len
    .long gdt

.section .bss
.align 4096
pdpt: .skip 4096
.align 4096
pd: .skip 4096
.align 4096
hsave: .skip 4096
.align 4096
vmcb: .skip 4096
.align 4096
vmxon_region: .skip 4096
.align 4096
vmcs_region: .skip 4096
.align 16
stack: .skip 8192
stack_top:
.align 16
guest_stack: .skip 4096
guest_stack_top:
.align 4096
ept_pml4: .skip 4096
.align 4096
ept_pdpt: .skip 4096
.align 4096
ept_pd: .skip 4096
.align 16
tss: .skip 128
