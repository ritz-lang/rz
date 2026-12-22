/* nettest: the guest's network interfaces as tools that inspect them see
 * them, one check per line: /proc/net/dev, then SIOCGIFCONF and the
 * per-interface ifreq ioctls busybox ifconfig makes, on an AF_INET socket.
 *
 * No libc: every call is a raw syscall, so the numbers and structs are
 * exactly what musl's ioctl() and open() send. Each check prints
 * "nettest: <name> ok" or "nettest: <name> FAIL <detail>"; the last line
 * is "nettest: done <passed>/<checks>" and the exit status is 0 only when
 * all pass. The guest is expected to have `lo` and an `eth0` with an
 * address off the loopback net.
 *
 * gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 \
 *     -fno-stack-protector -ffreestanding -Wall -Wextra -s -o nettest nettest.c
 */

typedef unsigned long u64;
typedef long i64;
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define SYS_read 0
#define SYS_write 1
#define SYS_open 2
#define SYS_close 3
#define SYS_ioctl 16
#define SYS_socket 41
#define SYS_exit 60

#define AF_INET 2
#define SOCK_DGRAM 2
#define ENODEV 19

#define SIOCGIFCONF 0x8912
#define SIOCGIFFLAGS 0x8913
#define SIOCGIFADDR 0x8915
#define SIOCGIFBRDADDR 0x8919
#define SIOCGIFNETMASK 0x891B
#define SIOCGIFMTU 0x8921
#define SIOCGIFHWADDR 0x8927
#define SIOCGIFINDEX 0x8933

#define IFF_UP 0x1
#define IFF_LOOPBACK 0x8
#define ARPHRD_ETHER 1
#define IFNAMSIZ 16
#define IFREQ_BYTES 40

static i64 sys3(i64 n, i64 a, i64 b, i64 c) {
    i64 ret;
    __asm__ volatile("syscall" : "=a"(ret) : "a"(n), "D"(a), "S"(b), "d"(c) : "rcx", "r11", "memory");
    return ret;
}

static u64 len(const char *s) {
    u64 n = 0;
    while (s[n] != 0) {
        n++;
    }
    return n;
}

static void wr(const char *s) {
    sys3(SYS_write, 1, (i64)s, (i64)len(s));
}

/* `v` in decimal at `out`, NUL-terminated: at most 21 bytes. The length. */
static int fmt_i(char *out, i64 v) {
    char tmp[24];
    int n = 0;
    int k = 0;
    u64 u = v < 0 ? (u64)(-v) : (u64)v;
    if (v < 0) {
        out[k++] = '-';
    }
    do {
        tmp[n++] = (char)('0' + (u % 10));
        u /= 10;
    } while (u != 0 && n < 24);
    while (n > 0) {
        out[k++] = tmp[--n];
    }
    out[k] = 0;
    return k;
}

static void wr_i(i64 v) {
    char out[24];
    fmt_i(out, v);
    wr(out);
}

static int passed;
static int checks;

static void result(const char *name, int ok, const char *detail, i64 value) {
    checks++;
    wr("nettest: ");
    wr(name);
    if (ok) {
        passed++;
        wr(" ok\n");
        return;
    }
    wr(" FAIL ");
    wr(detail);
    wr(" ");
    wr_i(value);
    wr("\n");
}

static int has(const char *hay, u64 n, const char *needle) {
    u64 m = len(needle);
    for (u64 i = 0; i + m <= n; i++) {
        u64 j = 0;
        while (j < m && hay[i + j] == needle[j]) {
            j++;
        }
        if (j == m) {
            return 1;
        }
    }
    return 0;
}

static int same_name(const u8 *field, const char *name) {
    u64 n = len(name);
    for (u64 i = 0; i < n; i++) {
        if (field[i] != (u8)name[i]) {
            return 0;
        }
    }
    return field[n] == 0;
}

static void name_into(u8 *ifr, const char *name) {
    for (int i = 0; i < IFREQ_BYTES; i++) {
        ifr[i] = 0;
    }
    for (u64 i = 0; name[i] != 0; i++) {
        ifr[i] = (u8)name[i];
    }
}

static u32 le32(const u8 *p) {
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}

static void proc_net_dev(void) {
    static char buf[2048];
    i64 fd = sys3(SYS_open, (i64)"/proc/net/dev", 0, 0);
    result("open /proc/net/dev", fd >= 0, "errno", fd);
    if (fd < 0) {
        return;
    }
    i64 n = sys3(SYS_read, fd, (i64)buf, sizeof buf);
    sys3(SYS_close, fd, 0, 0);
    result("read /proc/net/dev", n > 0, "read", n);
    if (n <= 0) {
        return;
    }
    result("proc header", has(buf, (u64)n, "Inter-|   Receive") && has(buf, (u64)n, "compressed multicast|bytes"), "bytes", n);
    result("proc lo", has(buf, (u64)n, "\n    lo:"), "bytes", n);
    result("proc eth0", has(buf, (u64)n, "\n  eth0:"), "bytes", n);
}

static void interfaces(i64 sock) {
    static u8 recs[4 * IFREQ_BYTES];
    struct {
        int len;
        int pad;
        u8 *buf;
    } conf = {sizeof recs, 0, recs};
    i64 r = sys3(SYS_ioctl, sock, SIOCGIFCONF, (i64)&conf);
    result("SIOCGIFCONF", r == 0 && conf.len == 2 * IFREQ_BYTES, "len", r == 0 ? conf.len : r);
    if (r != 0 || conf.len != 2 * IFREQ_BYTES) {
        return;
    }
    const u8 *lo = recs;
    const u8 *eth = recs + IFREQ_BYTES;
    result("conf lo", same_name(lo, "lo") && lo[IFNAMSIZ] == AF_INET && lo[IFNAMSIZ + 4] == 127, "first octet", lo[IFNAMSIZ + 4]);
    result("conf eth0", same_name(eth, "eth0") && eth[IFNAMSIZ] == AF_INET && eth[IFNAMSIZ + 4] != 0 && eth[IFNAMSIZ + 4] != 127, "first octet", eth[IFNAMSIZ + 4]);
    u32 conf_addr = le32(eth + IFNAMSIZ + 4);

    u8 ifr[IFREQ_BYTES];
    name_into(ifr, "lo");
    r = sys3(SYS_ioctl, sock, SIOCGIFFLAGS, (i64)ifr);
    result("lo flags", r == 0 && (ifr[IFNAMSIZ] & (IFF_UP | IFF_LOOPBACK)) == (IFF_UP | IFF_LOOPBACK), "ret", r == 0 ? ifr[IFNAMSIZ] : r);

    name_into(ifr, "eth0");
    r = sys3(SYS_ioctl, sock, SIOCGIFFLAGS, (i64)ifr);
    result("eth0 flags", r == 0 && (ifr[IFNAMSIZ] & IFF_UP) != 0 && (ifr[IFNAMSIZ] & IFF_LOOPBACK) == 0, "ret", r == 0 ? ifr[IFNAMSIZ] : r);

    name_into(ifr, "eth0");
    r = sys3(SYS_ioctl, sock, SIOCGIFADDR, (i64)ifr);
    result("eth0 addr", r == 0 && ifr[IFNAMSIZ] == AF_INET && le32(ifr + IFNAMSIZ + 4) == conf_addr, "ret", r);

    name_into(ifr, "eth0");
    r = sys3(SYS_ioctl, sock, SIOCGIFNETMASK, (i64)ifr);
    result("eth0 netmask", r == 0 && ifr[IFNAMSIZ + 4] == 255, "first octet", r == 0 ? ifr[IFNAMSIZ + 4] : r);

    name_into(ifr, "eth0");
    r = sys3(SYS_ioctl, sock, SIOCGIFBRDADDR, (i64)ifr);
    result("eth0 broadcast", r == 0 && ifr[IFNAMSIZ + 7] == 255, "last octet", r == 0 ? ifr[IFNAMSIZ + 7] : r);

    name_into(ifr, "eth0");
    r = sys3(SYS_ioctl, sock, SIOCGIFHWADDR, (i64)ifr);
    result("eth0 hwaddr", r == 0 && ifr[IFNAMSIZ] == ARPHRD_ETHER && ifr[IFNAMSIZ + 1] == 0, "family", r == 0 ? ifr[IFNAMSIZ] : r);

    name_into(ifr, "eth0");
    r = sys3(SYS_ioctl, sock, SIOCGIFMTU, (i64)ifr);
    result("eth0 mtu", r == 0 && le32(ifr + IFNAMSIZ) == 1500, "mtu", r == 0 ? (i64)le32(ifr + IFNAMSIZ) : r);

    name_into(ifr, "eth0");
    r = sys3(SYS_ioctl, sock, SIOCGIFINDEX, (i64)ifr);
    result("eth0 index", r == 0 && le32(ifr + IFNAMSIZ) == 2, "index", r == 0 ? (i64)le32(ifr + IFNAMSIZ) : r);

    name_into(ifr, "eth9");
    r = sys3(SYS_ioctl, sock, SIOCGIFFLAGS, (i64)ifr);
    result("eth9 is ENODEV", r == -ENODEV, "ret", r);
}

void _start(void) {
    proc_net_dev();
    i64 sock = sys3(SYS_socket, AF_INET, SOCK_DGRAM, 0);
    result("socket", sock >= 0, "errno", sock);
    if (sock >= 0) {
        interfaces(sock);
        sys3(SYS_close, sock, 0, 0);
    }
    /* One write, so the verdict reaches a shared log whole. */
    static char line[64] = "nettest: done ";
    int at = (int)len(line);
    at += fmt_i(line + at, passed);
    line[at++] = '/';
    at += fmt_i(line + at, checks);
    line[at++] = '\n';
    sys3(SYS_write, 1, (i64)line, at);
    sys3(SYS_exit, passed == checks ? 0 : 1, 0, 0);
    for (;;) {
    }
}
