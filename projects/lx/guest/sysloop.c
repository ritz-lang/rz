/* sysloop N [clock]: N getppid calls, then the ns each took on average. The
 * cheapest syscall lxk serves without leaving the guest, so its time is
 * lxk's entry and exit, and the cost of anything added to them shows. With
 * `clock` the calls are clock_gettime, which lxk answers without its kernel
 * lock. Raw syscalls, no libc, like the other guest programs. */
#define SYS_write 1
#define SYS_getppid 110
#define SYS_clock_gettime 228
#define SYS_exit 60
#define CLOCK_MONOTONIC 1

struct timespec { long tv_sec; long tv_nsec; };

static long sys1(long n, long a)
{
    long r;
    __asm__ volatile ("syscall" : "=a"(r) : "a"(n), "D"(a) : "rcx", "r11", "memory");
    return r;
}

static long sys3(long n, long a, long b, long c)
{
    long r;
    __asm__ volatile ("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c) : "rcx", "r11", "memory");
    return r;
}

static long now_ns(void)
{
    struct timespec t;
    sys3(SYS_clock_gettime, CLOCK_MONOTONIC, (long)&t, 0);
    return t.tv_sec * 1000000000L + t.tv_nsec;
}

static int put_num(char *at, unsigned long v)
{
    char tmp[24];
    int n = 0, i;
    do { tmp[n++] = (char)('0' + v % 10); v /= 10; } while (v);
    for (i = 0; i < n; i++)
        at[i] = tmp[n - 1 - i];
    return n;
}

static int put_str(char *at, const char *s)
{
    int n = 0;
    while (s[n]) { at[n] = s[n]; n++; }
    return n;
}

static long parse(const char *s)
{
    long v = 0;
    if (!s || !*s)
        return -1;
    for (; *s; s++) {
        if (*s < '0' || *s > '9')
            return -1;
        v = v * 10 + (*s - '0');
    }
    return v;
}

static int is_clock(const char *s)
{
    const char *want = "clock";
    while (*want && *s == *want) { s++; want++; }
    return *s == *want;
}

__attribute__((used)) static void start(long *sp)
{
    long argc = sp[0];
    char **argv = (char **)(sp + 1);
    int clock = argc == 3 && is_clock(argv[2]);
    long calls = argc == 2 || clock ? parse(argv[1]) : -1;
    char line[128];
    int n = 0;
    if (calls <= 0) {
        n = put_str(line, "usage: sysloop CALLS [clock]\n");
        sys3(SYS_write, 2, (long)line, n);
        sys1(SYS_exit, 2);
    }
    long t0 = now_ns();
    for (long i = 0; i < calls; i++)
        if (clock)
            now_ns();
        else
            sys1(SYS_getppid, 0);
    long ns = now_ns() - t0;
    n += put_str(line + n, "sysloop ");
    n += put_num(line + n, (unsigned long)calls);
    n += put_str(line + n, " calls ");
    n += put_num(line + n, (unsigned long)ns);
    n += put_str(line + n, " ns ");
    n += put_num(line + n, (unsigned long)(ns * 10 / calls));
    n += put_str(line + n, " tenth-ns/call\n");
    sys3(SYS_write, 1, (long)line, n);
    sys1(SYS_exit, 0);
}

__asm__(".globl _start\n_start:\n mov %rsp, %rdi\n and $-16, %rsp\n call start\n hlt\n");
