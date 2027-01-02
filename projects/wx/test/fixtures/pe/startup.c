/* An ntdll.dll for the wx boot test: the exports ntk starts a process with, in
   a LdrInitializeThunk that starts no program. It checks what ntk promises a
   process, and ends it with status 0, or with the number of the check that
   failed. Offsets are 64-bit Windows 10's. */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;

#define EXPORT __declspec(dllexport)
#define THUNK(name, number) \
    static __attribute__((naked)) long name(u64 first, u64 second) \
    { __asm__("movq %rcx, %r10\n\tmovl $" #number ", %eax\n\tsyscall\n\tretq"); }

THUNK(NtTerminateProcess, 0x2c)
THUNK(NtOpenKey, 0x12)
THUNK(NtUserGetThreadState, 0x1000)
THUNK(Nameless, 0x1ffe)

#define AT(type, base, offset) (*(volatile type *)((u64)(base) + (offset)))
#define SHARED 0x7ffe0000ull
#define NOT_IMPLEMENTED ((long)0xc0000002)
#define INVALID_HANDLE ((long)0xc0000008)

/* System time in 100 ns units at 2025-01-01. */
#define YEAR_2025 133801632000000000ull

static u64 gs(u32 offset)
{
    u64 value;
    __asm__("movq %%gs:(%1), %0" : "=r"(value) : "r"((u64)offset));
    return value;
}

/* A call that fails must keep every register Windows x64 says it keeps. */
static __attribute__((naked)) u64 registers_kept(void)
{
    __asm__(
        "pushq %rbx\n\tpushq %rbp\n\tpushq %rsi\n\tpushq %rdi\n\t"
        "pushq %r12\n\tpushq %r13\n\tpushq %r14\n\tpushq %r15\n\t"
        "subq $0x18, %rsp\n\tmovups %xmm6, (%rsp)\n\t"
        "movl $0x11, %ebx\n\tmovl $0x22, %ebp\n\tmovl $0x33, %esi\n\tmovl $0x44, %edi\n\t"
        "movl $0x55, %r12d\n\tmovl $0x66, %r13d\n\tmovl $0x77, %r14d\n\tmovl $0x88, %r15d\n\t"
        "movq %rbx, %xmm6\n\tmovl $0x12, %eax\n\tsyscall\n\t"
        "movq %xmm6, %rax\n\txorq $0x11, %rax\n\t"
        "xorq $0x11, %rbx\n\torq %rbx, %rax\n\txorq $0x22, %rbp\n\torq %rbp, %rax\n\t"
        "xorq $0x33, %rsi\n\torq %rsi, %rax\n\txorq $0x44, %rdi\n\torq %rdi, %rax\n\t"
        "xorq $0x55, %r12\n\torq %r12, %rax\n\txorq $0x66, %r13\n\torq %r13, %rax\n\t"
        "xorq $0x77, %r14\n\torq %r14, %rax\n\txorq $0x88, %r15\n\torq %r15, %rax\n\t"
        "movups (%rsp), %xmm6\n\taddq $0x18, %rsp\n\t"
        "popq %r15\n\tpopq %r14\n\tpopq %r13\n\tpopq %r12\n\t"
        "popq %rdi\n\tpopq %rsi\n\tpopq %rbp\n\tpopq %rbx\n\t"
        "testq %rax, %rax\n\tsete %al\n\tmovzbl %al, %eax\n\tretq");
}

static int ends_with(u64 string, const char *want)
{
    u32 length = AT(u16, string, 0) / 2, n = 0;
    const volatile u16 *text = AT(const u16 *, string, 8);
    while (want[n]) n++;
    if (length < n || text[length]) return 0;
    for (u32 i = 0; i < n; i++)
        if (text[length - n + i] != (u8)want[i]) return 0;
    return 1;
}

static u64 shared_time(u32 offset)
{
    u32 high, low;
    do {
        high = AT(u32, SHARED, offset + 4);
        low = AT(u32, SHARED, offset);
    } while (high != AT(u32, SHARED, offset + 8));
    return (u64)high << 32 | low;
}

/* The clocks move while ring 3 runs and makes no syscall. */
static int clocks_move(void)
{
    u64 ticks = shared_time(0x320), now = shared_time(0x14), up = shared_time(0x08);
    for (u64 i = 0; i < 20000000000ull; i++) {
        if (shared_time(0x320) >= ticks + 3)
            return shared_time(0x14) > now && shared_time(0x08) > up;
        __asm__("pause");
    }
    return 0;
}

static u32 failed_check(void *context, u64 ntdll)
{
    u64 teb = gs(0x30), peb = gs(0x60), ldr, params, entry;
    if (AT(u64, teb, 0x30) != teb || AT(u64, teb, 0x60) != peb) return 1;
    if ((u64)&teb >= gs(0x08) || (u64)&teb < gs(0x10)) return 2;
    if (!gs(0x40) || !gs(0x48)) return 3;

    if (*(u16 *)AT(u64, peb, 0x10) != 0x5a4d) return 10;
    if (AT(u32, peb, 0x118) != 10 || AT(u16, peb, 0x120) != 19045) return 11;
    params = AT(u64, peb, 0x20);
    if (!ends_with(params + 0x60, "\\hello.exe")) return 12;
    if (!ends_with(params + 0x70, "hello.exe one two")) return 13;
    ldr = AT(u64, peb, 0x18);
    entry = AT(u64, ldr, 0x10);
    if (AT(u64, entry, 0x30) != AT(u64, peb, 0x10)) return 14;
    entry = AT(u64, entry, 0);
    if (AT(u64, entry, 0x30) != ntdll || !ends_with(entry + 0x58, "ntdll.dll")) return 15;
    if (AT(u64, entry, 0) != ldr + 0x10) return 16;

    if (((u64)context & 15) || AT(u16, context, 0x38) != 0x33) return 20;
    if (AT(u64, context, 0x80) != AT(u64, AT(u64, ldr, 0x10), 0x38)) return 21;
    if (AT(u64, context, 0x88) != peb || AT(u64, context, 0x98) >= gs(0x08)) return 22;

    if (AT(u32, SHARED, 0x260) != 19045 || AT(u32, SHARED, 0x308)) return 30;
    if (shared_time(0x14) < YEAR_2025) return 31;
    if (!clocks_move()) return 32;

    if (NtOpenKey(0, 0) != NOT_IMPLEMENTED) return 40;
    if (NtOpenKey(0, 0) != NOT_IMPLEMENTED) return 41;
    if (NtUserGetThreadState(0, 0) != NOT_IMPLEMENTED) return 42;
    if (Nameless(0, 0) != NOT_IMPLEMENTED) return 43;
    if (NtTerminateProcess(0x1234, 99) != INVALID_HANDLE) return 44;
    if (NtTerminateProcess(0, 99) != 0) return 45;
    if (!registers_kept()) return 46;
    if (gs(0x30) != teb) return 47;
    return 0;
}

EXPORT void LdrInitializeThunk(void *context, u64 ntdll)
{
    NtTerminateProcess(~0ull, failed_check(context, ntdll));
}

/* A thread resumes here after LdrInitializeThunk, which never resumes one. */
EXPORT void RtlUserThreadStart(void *entry, void *argument)
{
    (void)entry; (void)argument;
    __asm__("ud2");
}
