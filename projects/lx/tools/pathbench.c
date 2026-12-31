/* Short-path stat and open/close cost under lx: ns per call, printed as
   `pathbench <what> <ns>`. Freestanding, raw syscalls, as c6test. */
typedef long i64;
typedef unsigned long u64;
static i64 sc(i64 n, i64 a, i64 b, i64 c) {
    i64 r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c) : "rcx", "r11", "memory");
    return r;
}
struct ts { i64 s, ns; };
static i64 now(void) { struct ts t; sc(228, 1, (i64)&t, 0); return t.s * 1000000000L + t.ns; }
static void say(const char *what, i64 v) {
    char b[64]; int n = 0;
    for (const char *p = "pathbench "; *p; p++) b[n++] = *p;
    for (const char *p = what; *p; p++) b[n++] = *p;
    b[n++] = ' ';
    char d[24]; int k = 0;
    if (v < 0) { b[n++] = '-'; v = -v; }
    do { d[k++] = '0' + v % 10; v /= 10; } while (v);
    while (k) b[n++] = d[--k];
    b[n++] = '\n';
    sc(1, 1, (i64)b, n);
}
#define ROUNDS 20000
static char st[256];
void _start(void) {
    const char *p = "/tmp/pb";
    i64 fd = sc(2, (i64)p, 0101, 0644);
    sc(3, fd, 0, 0);
    for (int pass = 0; pass < 3; pass++) {
        i64 t0 = now();
        for (int i = 0; i < ROUNDS; i++) sc(4, (i64)p, (i64)st, 0);
        i64 t1 = now();
        for (int i = 0; i < ROUNDS; i++) { i64 f = sc(2, (i64)p, 0, 0); sc(3, f, 0, 0); }
        i64 t2 = now();
        say("stat_ns", (t1 - t0) / ROUNDS);
        say("open_close_ns", (t2 - t1) / ROUNDS);
    }
    sc(87, (i64)p, 0, 0);
    sc(60, 0, 0, 0);
}
