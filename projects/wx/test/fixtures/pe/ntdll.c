/* The shape of ntdll.dll as the wx loader meets it: syscall thunks exported by
   name, one export that has only an ordinal, and pointers to relocate. */
#define EXPORT __declspec(dllexport)
#define THUNK(name, number) \
    EXPORT __attribute__((naked)) long name(void) \
    { __asm__("movq %rcx, %r10\n\tmovl $" #number ", %eax\n\tsyscall\n\tretq"); }

THUNK(NtWriteFile, 0x08)
THUNK(NtClose, 0x0f)
THUNK(NtTerminateProcess, 0x2c)

EXPORT void *RtlAllocateHeap(void *heap, unsigned flags, unsigned long long size)
{
    static char arena[0x3000];
    static unsigned long long used;
    void *block = arena + used;
    (void)heap; (void)flags;
    used += size;
    return block;
}

long only_ordinal(void) { return 8; }

/* Each entry is an absolute address: one DIR64 relocation. */
EXPORT long (*const LdrThunks[3])(void) = { NtWriteFile, NtClose, NtTerminateProcess };
