/* nettest: the guest's network interfaces as tools that inspect them see
 * them, one check per line: /proc/net/dev, then SIOCGIFCONF and the
 * per-interface ifreq ioctls busybox ifconfig makes, on an AF_INET socket;
 * then AF_INET6 servers: the pair nginx's stock config listens with, and a
 * dual-stack one that serves an IPv4 client; then the two ICMP sockets
 * `ping` opens, each with an echo to the gateway, and an echo sent as
 * `ping` does, by a SIGALRM handler over a blocked read; then an
 * edge-triggered epoll watch of a ping socket, told once of each reply, and
 * one of a datagram socket that hears both the guest itself and netd.
 *
 * No libc: every call is a raw syscall, so the numbers and structs are
 * exactly what musl's ioctl() and open() send. Each check prints
 * "nettest: <name> ok" or "nettest: <name> FAIL <detail>"; the last line
 * is "nettest: done <passed>/<checks>" and the exit status is 0 only when
 * all pass. The guest is expected to run it as root, and to have `lo` and
 * an `eth0` with an address off the loopback net, whose gateway is host 0.1
 * of its /16.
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
#define SYS_poll 7
#define SYS_rt_sigaction 13
#define SYS_ioctl 16
#define SYS_setitimer 38
#define SYS_socket 41
#define SYS_connect 42
#define SYS_sendto 44
#define SYS_recvfrom 45
#define SYS_bind 49
#define SYS_listen 50
#define SYS_getsockname 51
#define SYS_setsockopt 54
#define SYS_fork 57
#define SYS_exit 60
#define SYS_wait4 61
#define SYS_setresuid 117
#define SYS_clock_gettime 228
#define SYS_epoll_wait 232
#define SYS_epoll_ctl 233
#define SYS_accept4 288
#define SYS_epoll_create1 291

#define AF_INET 2
#define AF_INET6 10
#define SOCK_STREAM 1
#define SOCK_DGRAM 2
#define SOCK_RAW 3
#define SOCK_NONBLOCK 0x800
#define SOL_SOCKET 1
#define SO_REUSEADDR 2
#define SO_RCVTIMEO 20
#define IPPROTO_ICMP 1
#define IPPROTO_IPV6 41
#define IPV6_V6ONLY 26
#define POLLIN 1
#define EPOLL_CTL_ADD 1
#define EPOLLIN 0x1
#define EPOLLOUT 0x4
#define EPOLLET 0x80000000u
#define EPERM 1
#define EAGAIN 11
#define EINVAL 22
#define ENODEV 19
#define ENETUNREACH 101

#define ICMP_ECHOREPLY 0
#define ICMP_REDIRECT 5
#define ICMP_ECHO 8
#define ICMP_HEAD_BYTES 8
#define IP_HEAD_BYTES 20
#define ECHO_DATA "lx-echo"
#define ECHO_BYTES (ICMP_HEAD_BYTES + 7)
#define ECHO_IDENT 0x4321
#define REPLY_MS 5000
#define IDLE_MS 50
#define NOBODY 65534

#define CLOCK_MONOTONIC 1
#define SIGALRM 14
#define SA_RESTORER 0x04000000
#define SA_RESTART 0x10000000
/* A blocked read's wait lasts up to a second, so a send held up by it ends
 * well over SLOW_MS after an alarm this early. */
#define ALARM_US 100000
#define SLOW_MS 400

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

static i64 sys6(i64 n, i64 a, i64 b, i64 c, i64 d, i64 e, i64 f) {
    i64 ret;
    register i64 r10 __asm__("r10") = d;
    register i64 r8 __asm__("r8") = e;
    register i64 r9 __asm__("r9") = f;
    __asm__ volatile("syscall" : "=a"(ret) : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9)
                     : "rcx", "r11", "memory");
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

struct in4 {
    u16 family;
    u16 port;
    u8 addr[4];
    u8 zero[8];
};

struct in6 {
    u16 family;
    u16 port;
    u32 flow;
    u8 addr[16];
    u32 scope;
};

struct pollfd {
    int fd;
    u16 events;
    u16 revents;
};

static u16 be16(u16 v) {
    return (u16)((v << 8) | (v >> 8));
}

/* The last byte of an all-zero address: `::` for 0, `::1` for 1. */
static struct in6 any6(u16 port, u8 last) {
    struct in6 a = {AF_INET6, be16(port), 0, {0}, 0};
    a.addr[15] = last;
    return a;
}

static struct in4 at4(u16 port, u8 first, u8 last) {
    struct in4 a = {AF_INET, be16(port), {first, 0, 0, last}, {0}};
    return a;
}

/* True for ::ffff:127.0.0.1. */
static int mapped_loopback(const u8 *a) {
    static const u8 want[16] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xff, 127, 0, 0, 1};
    for (int i = 0; i < 16; i++) {
        if (a[i] != want[i]) {
            return 0;
        }
    }
    return 1;
}

/* A client at 127.0.0.1 through listener `lfd` on `port`: poll sees it,
 * accept names it, and its bytes arrive. `size` is the peer's sockaddr's. */
static i64 serve_loopback(const char *name, i64 lfd, u16 port, int size, struct in6 *peer) {
    struct in4 to = at4(port, 127, 1);
    i64 c = sys3(SYS_socket, AF_INET, SOCK_STREAM, 0);
    i64 r = sys3(SYS_connect, c, (i64)&to, sizeof to);
    struct pollfd p = {(int)lfd, POLLIN, 0};
    if (r == 0) {
        r = sys3(SYS_poll, (i64)&p, 1, 5000);
        r = r == 1 ? 0 : -1000 - r;
    }
    int n = sizeof *peer;
    i64 a = r == 0 ? sys6(SYS_accept4, lfd, (i64)peer, (i64)&n, 0, 0, 0) : r;
    char got[4] = {0};
    if (a >= 0) {
        sys3(SYS_write, c, (i64)"six", 3);
        r = sys3(SYS_read, a, (i64)got, 3);
        sys3(SYS_close, a, 0, 0);
    }
    sys3(SYS_close, c, 0, 0);
    result(name, a >= 0 && n == size && r == 3 && got[0] == 's' && got[2] == 'x', "ret", a >= 0 ? n : a);
    return a;
}

static i64 readable(i64 sock, i64 ms);

static void inet6_servers(void) {
    int on = 1;
    int off = 0;
    /* nginx's `listen 80; listen [::]:80`: it sets V6ONLY on the second. */
    struct in4 any4 = at4(8600, 0, 0);
    struct in6 six = any6(8600, 0);
    i64 l4 = sys3(SYS_socket, AF_INET, SOCK_STREAM, 0);
    sys6(SYS_setsockopt, l4, SOL_SOCKET, SO_REUSEADDR, (i64)&on, 4, 0);
    i64 r = sys3(SYS_bind, l4, (i64)&any4, sizeof any4);
    r = r == 0 ? sys3(SYS_listen, l4, 511, 0) : r;
    result("listen 0.0.0.0", r == 0, "ret", r);
    i64 l6 = sys3(SYS_socket, AF_INET6, SOCK_STREAM | SOCK_NONBLOCK, 0);
    result("socket AF_INET6", l6 >= 0, "errno", l6);
    if (l6 < 0) {
        return;
    }
    sys6(SYS_setsockopt, l6, IPPROTO_IPV6, IPV6_V6ONLY, (i64)&on, 4, 0);
    r = sys3(SYS_bind, l6, (i64)&six, sizeof six);
    r = r == 0 ? sys3(SYS_listen, l6, 511, 0) : r;
    result("listen [::] beside it", r == 0, "ret", r);
    struct in6 peer;
    serve_loopback("0.0.0.0 serves 127.0.0.1", l4, 8600, sizeof(struct in4), &peer);
    r = sys6(SYS_accept4, l6, 0, 0, 0, 0, 0);
    result("[::] V6ONLY hears no IPv4", r == -EAGAIN, "ret", r);
    struct in6 lo = any6(8600, 1);
    i64 c = sys3(SYS_socket, AF_INET6, SOCK_STREAM, 0);
    r = sys3(SYS_connect, c, (i64)&lo, sizeof lo);
    i64 a = r == 0 && readable(l6, 5000) == 1 ? sys6(SYS_accept4, l6, 0, 0, 0, 0, 0) : r;
    result("[::] V6ONLY serves [::1]", r == 0 && a >= 0, "ret", r ? r : a);
    if (a >= 0) {
        sys3(SYS_close, a, 0, 0);
    }
    sys3(SYS_close, c, 0, 0);
    sys3(SYS_close, l4, 0, 0);
    sys3(SYS_close, l6, 0, 0);

    six = any6(8601, 0);
    i64 dual = sys3(SYS_socket, AF_INET6, SOCK_STREAM, 0);
    sys6(SYS_setsockopt, dual, IPPROTO_IPV6, IPV6_V6ONLY, (i64)&off, 4, 0);
    r = sys3(SYS_bind, dual, (i64)&six, sizeof six);
    r = r == 0 ? sys3(SYS_listen, dual, 511, 0) : r;
    result("listen dual-stack [::]", r == 0, "ret", r);
    r = serve_loopback("[::] serves 127.0.0.1", dual, 8601, sizeof(struct in6), &peer);
    result("its peer is ::ffff:127.0.0.1", r >= 0 && peer.family == AF_INET6 && mapped_loopback(peer.addr), "family", peer.family);
    struct in6 name;
    int n = sizeof name;
    r = sys3(SYS_getsockname, dual, (i64)&name, (i64)&n);
    result("getsockname [::]", r == 0 && n == sizeof name && name.family == AF_INET6 && name.port == be16(8601), "len", r == 0 ? n : r);
    sys3(SYS_close, dual, 0, 0);

    /* musl's getaddrinfo ranks an address by a datagram connect to it. */
    i64 d = sys3(SYS_socket, AF_INET6, SOCK_DGRAM, 0);
    lo = any6(65535, 1);
    r = sys3(SYS_connect, d, (i64)&lo, sizeof lo);
    result("connect ::1", r == 0, "ret", r);
    struct in6 far = any6(65535, 1);
    far.addr[0] = 0x20;
    far.addr[1] = 0x01;
    r = sys3(SYS_connect, d, (i64)&far, sizeof far);
    result("connect 2001::1 is ENETUNREACH", r == -ENETUNREACH, "ret", r);
    sys3(SYS_close, d, 0, 0);
}

/* eth0's own address into sockaddr_in `to`, port `port`. */
static int own_into(u8 *to, u16 port) {
    u8 ifr[IFREQ_BYTES];
    i64 sock = sys3(SYS_socket, AF_INET, SOCK_DGRAM, 0);
    name_into(ifr, "eth0");
    i64 r = sys3(SYS_ioctl, sock, SIOCGIFADDR, (i64)ifr);
    sys3(SYS_close, sock, 0, 0);
    struct in4 a = at4(port, 0, 0);
    for (int i = 0; i < 4; i++) {
        a.addr[i] = ifr[IFNAMSIZ + 4 + i];
    }
    u8 *from = (u8 *)&a;
    for (int i = 0; i < 16; i++) {
        to[i] = from[i];
    }
    return r == 0;
}

/* A listener bound to 0.0.0.0, port 0, with netd up: bind picks its port,
 * which getsockname gives before listen, and that one listener accepts a
 * connection from 127.0.0.1, which lxk serves, and one to eth0's address,
 * which netd serves. */
static void port_picked_at_bind(void) {
    struct in4 any = at4(0, 0, 0);
    struct in4 name;
    int n = sizeof name;
    i64 l = sys3(SYS_socket, AF_INET, SOCK_STREAM | SOCK_NONBLOCK, 0);
    i64 r = sys3(SYS_bind, l, (i64)&any, sizeof any);
    r = r == 0 ? sys3(SYS_getsockname, l, (i64)&name, (i64)&n) : r;
    u16 port = be16(name.port);
    result("bind 0.0.0.0:0 picks its port at bind", r == 0 && port >= 32768 && port <= 60999, "port", r == 0 ? port : r);
    r = sys3(SYS_listen, l, 8, 0);
    n = sizeof name;
    i64 again = sys3(SYS_getsockname, l, (i64)&name, (i64)&n);
    result("and listens on that port", r == 0 && again == 0 && be16(name.port) == port, "ret", r ? r : again);
    struct in6 peer;
    serve_loopback("that listener serves 127.0.0.1", l, port, sizeof(struct in4), &peer);
    u8 own[16];
    int named = own_into(own, port);
    i64 c = sys3(SYS_socket, AF_INET, SOCK_STREAM, 0);
    r = named ? sys3(SYS_connect, c, (i64)own, 16) : -1;
    i64 a = r == 0 && readable(l, 5000) == 1 ? sys6(SYS_accept4, l, 0, 0, 0, 0, 0) : r;
    result("and eth0's address, through netd", a >= 0, "ret", a);
    if (a >= 0) {
        sys3(SYS_close, a, 0, 0);
    }
    sys3(SYS_close, c, 0, 0);
    sys3(SYS_close, l, 0, 0);
}

/* What a blocking recvfrom on `sock` reads once a child, `ms` later, sends
 * `text` to `to` from a socket of `family`. */
static i64 heard_late(i64 sock, int family, const void *to, int to_len, const char *text, struct in6 *from) {
    i64 pid = sys3(SYS_fork, 0, 0, 0);
    if (pid == 0) {
        sys3(SYS_poll, 0, 0, 200);
        i64 tx = sys3(SYS_socket, family, SOCK_DGRAM, 0);
        i64 sent = sys6(SYS_sendto, tx, (i64)text, (i64)len(text), 0, (i64)to, to_len);
        sys3(SYS_exit, sent == (i64)len(text) ? 0 : 1, 0, 0);
    }
    char buf[8] = {0};
    int n = sizeof *from;
    /* A lost datagram ends the read, not the run. */
    i64 limit[2] = {5, 0};
    sys6(SYS_setsockopt, sock, SOL_SOCKET, SO_RCVTIMEO, (i64)limit, sizeof limit, 0);
    i64 got = sys6(SYS_recvfrom, sock, (i64)buf, sizeof buf, 0, (i64)from, (i64)&n);
    sys6(SYS_wait4, pid, 0, 0, 0, 0, 0);
    return got > 0 && buf[0] == text[0] && buf[got - 1] == text[got - 1] ? got : got > 0 ? -1000 - got : got;
}

/* One datagram socket on [::], whose port netd has too: a read that waits on
 * both takes what comes from the guest itself, over either loopback, and
 * what comes through netd, to eth0's address. */
static void datagrams_from_both_sides(void) {
    struct in6 any = any6(8602, 0);
    struct in6 six = any6(8602, 1);
    struct in4 four = at4(8602, 127, 1);
    struct in6 from;
    i64 d = sys3(SYS_socket, AF_INET6, SOCK_DGRAM, 0);
    i64 r = sys3(SYS_bind, d, (i64)&any, sizeof any);
    result("a datagram socket binds [::]", r == 0, "ret", r);
    r = heard_late(d, AF_INET6, &six, sizeof six, "six", &from);
    result("it hears [::1]", r == 3 && from.addr[15] == 1 && from.addr[12] == 0, "ret", r);
    r = heard_late(d, AF_INET, &four, sizeof four, "four", &from);
    result("and 127.0.0.1", r == 4 && mapped_loopback(from.addr), "ret", r);
    u8 own[16];
    int named = own_into(own, 8602);
    r = named ? heard_late(d, AF_INET, own, sizeof own, "eth0", &from) : -1;
    result("and eth0's address, through netd", r == 4 && from.addr[12] == own[4] && from.addr[15] == own[7], "ret", r);
    r = heard_late(d, AF_INET6, &six, sizeof six, "again", &from);
    result("and [::1] again", r == 5 && from.addr[15] == 1, "ret", r);
    sys3(SYS_close, d, 0, 0);
}

/* The gateway of eth0's /16 into sockaddr_in `to`. */
static int gateway_into(u8 *to) {
    u8 ifr[IFREQ_BYTES];
    i64 sock = sys3(SYS_socket, AF_INET, SOCK_DGRAM, 0);
    name_into(ifr, "eth0");
    i64 r = sys3(SYS_ioctl, sock, SIOCGIFADDR, (i64)ifr);
    sys3(SYS_close, sock, 0, 0);
    for (int i = 0; i < 16; i++) {
        to[i] = 0;
    }
    to[0] = AF_INET;
    to[4] = ifr[IFNAMSIZ + 4];
    to[5] = ifr[IFNAMSIZ + 5];
    to[7] = 1;
    return r == 0;
}

static i64 readable(i64 sock, i64 ms) {
    struct pollfd p = {(int)sock, POLLIN, 0};
    return sys3(SYS_poll, (i64)&p, 1, ms);
}

/* A socket bound to 127.0.0.1 sends nothing out of the guest, and nothing
 * from outside reaches it, even once it has sent to eth0's address. */
static void loopback_stays_in(void) {
    struct in4 lo = at4(8603, 127, 1);
    u8 far[16], own[16];
    gateway_into(far);
    far[2] = 0;
    far[3] = 9;
    i64 s = sys3(SYS_socket, AF_INET, SOCK_STREAM, 0);
    i64 r = sys3(SYS_bind, s, (i64)&lo, sizeof lo);
    r = r == 0 ? sys3(SYS_connect, s, (i64)far, sizeof far) : r;
    result("a stream on 127.0.0.1 connects outside: EINVAL", r == -EINVAL, "ret", r);
    sys3(SYS_close, s, 0, 0);
    i64 d = sys3(SYS_socket, AF_INET, SOCK_DGRAM, 0);
    r = sys3(SYS_bind, d, (i64)&lo, sizeof lo);
    r = r == 0 ? sys6(SYS_sendto, d, (i64)"out", 3, 0, (i64)far, sizeof far) : r;
    result("a datagram from 127.0.0.1 to outside: EINVAL", r == -EINVAL, "ret", r);
    r = sys3(SYS_connect, d, (i64)far, sizeof far);
    result("and so is a datagram connect", r == -EINVAL, "ret", r);
    int named = own_into(own, 8604);
    r = named ? sys6(SYS_sendto, d, (i64)"own", 3, 0, (i64)own, sizeof own) : -1;
    result("one to eth0's own address is sent", r == 3, "ret", r);
    own_into(own, 8603);
    i64 tx = sys3(SYS_socket, AF_INET, SOCK_DGRAM, 0);
    i64 sent = sys6(SYS_sendto, tx, (i64)"in", 2, 0, (i64)own, sizeof own);
    r = readable(d, 1000);
    result("and eth0's address does not lead to 127.0.0.1", sent == 2 && r == 0, "ret", sent == 2 ? r : sent);
    sys3(SYS_close, tx, 0, 0);
    sys3(SYS_close, d, 0, 0);
}

/* Send one ICMP message of `type` with sequence number `seq`. */
static i64 send_icmp(i64 sock, u8 type, u8 seq, const u8 *to) {
    u8 m[ECHO_BYTES] = {type, 0, 0, 0, ECHO_IDENT >> 8, ECHO_IDENT & 0xFF, 0, seq};
    u32 sum = 0;
    for (int i = ICMP_HEAD_BYTES; i < ECHO_BYTES; i++) {
        m[i] = (u8)ECHO_DATA[i - ICMP_HEAD_BYTES];
    }
    for (int i = 0; i < ECHO_BYTES; i++) {
        sum += (i & 1) ? m[i] : (u32)m[i] << 8;
    }
    sum = (sum & 0xFFFF) + (sum >> 16);
    sum = ~((sum & 0xFFFF) + (sum >> 16));
    m[2] = (u8)(sum >> 8);
    m[3] = (u8)sum;
    return sys6(SYS_sendto, sock, (i64)m, sizeof m, 0, (i64)to, 16);
}

/* Read a packet of `at` header bytes and then the echo reply `seq`. */
static void reply(const char *name, i64 sock, int at, u8 seq, const u8 *to) {
    static u8 buf[256];
    u8 from[16];
    int from_len = sizeof from;
    i64 ready = readable(sock, REPLY_MS);
    if (ready != 1) {
        result(name, 0, "poll", ready);
        return;
    }
    i64 n = sys6(SYS_recvfrom, sock, (i64)buf, sizeof buf, 0, (i64)from, (i64)&from_len);
    const u8 *m = buf + at;
    int ok = n == at + ECHO_BYTES && m[0] == ICMP_ECHOREPLY && m[7] == seq
        && has((const char *)m + ICMP_HEAD_BYTES, ECHO_BYTES - ICMP_HEAD_BYTES, ECHO_DATA)
        && le32(from + 4) == le32(to + 4);
    if (at == IP_HEAD_BYTES) {
        ok = ok && buf[0] == 0x45 && buf[9] == IPPROTO_ICMP && le32(buf + 12) == le32(to + 4)
            && m[4] == ECHO_IDENT >> 8 && m[5] == (ECHO_IDENT & 0xFF);
    }
    result(name, ok, "read", n);
}

static i64 now_ms(void) {
    i64 t[2] = {0, 0};
    sys3(SYS_clock_gettime, CLOCK_MONOTONIC, (i64)t, 0);
    return t[0] * 1000 + t[1] / 1000000;
}

static i64 alarm_sock;
static u8 alarm_to[16];
static i64 alarm_sent;
static i64 alarm_took;

static void on_alarm(int sig) {
    (void)sig;
    i64 start = now_ms();
    alarm_sent = send_icmp(alarm_sock, ICMP_ECHO, 10, alarm_to);
    alarm_took = now_ms() - start;
}

__attribute__((naked)) static void restorer(void) {
    /* rt_sigreturn */
    __asm__("mov $15, %eax\n\tsyscall");
}

/* A handler that sends on the socket a read of the same task waits on. */
static void send_from_handler(i64 sock, const u8 *to) {
    struct {
        void (*handler)(int);
        u64 flags;
        void (*restorer)(void);
        u64 mask;
    } act = {on_alarm, SA_RESTART | SA_RESTORER, restorer, 0};
    i64 timer[4] = {0, 0, 0, ALARM_US};
    static u8 buf[256];
    alarm_sock = sock;
    for (int i = 0; i < 16; i++) {
        alarm_to[i] = to[i];
    }
    sys6(SYS_rt_sigaction, SIGALRM, (i64)&act, 0, 8, 0, 0);
    sys3(SYS_setitimer, 0, (i64)timer, 0);
    i64 n = sys6(SYS_recvfrom, sock, (i64)buf, sizeof buf, 0, 0, 0);
    result("read restarts after a handler", n == ECHO_BYTES && buf[7] == 10, "read", n);
    result("a handler's send does not wait", alarm_sent == ECHO_BYTES && alarm_took < SLOW_MS, "ms", alarm_took);
}

/* The events the one watch of `ep` has within `ms`, or 0. */
static i64 edge(i64 ep, i64 ms) {
    struct __attribute__((packed)) {
        u32 events;
        u64 data;
    } e = {0, 0};
    i64 n = sys6(SYS_epoll_wait, ep, (i64)&e, 1, ms, 0, 0);
    return n == 1 ? (i64)e.events : n;
}

/* What Go's netpoller asks of a socket whose readiness the host knows. */
static void edges(const u8 *to) {
    struct __attribute__((packed)) {
        u32 events;
        u64 data;
    } e = {EPOLLIN | EPOLLOUT | EPOLLET, 0};
    static u8 buf[256];
    i64 sock = sys3(SYS_socket, AF_INET, SOCK_DGRAM | SOCK_NONBLOCK, IPPROTO_ICMP);
    i64 ep = sys3(SYS_epoll_create1, 0, 0, 0);
    i64 r = sys6(SYS_epoll_ctl, ep, EPOLL_CTL_ADD, sock, (i64)&e, 0, 0);
    result("edge watch", r == 0, "ret", r);
    r = edge(ep, REPLY_MS);
    result("edge: room", r == EPOLLOUT, "events", r);
    r = edge(ep, IDLE_MS);
    result("edge: room is told once", r == 0, "events", r);
    for (u8 seq = 11; seq <= 12; seq++) {
        send_icmp(sock, ICMP_ECHO, seq, to);
        r = edge(ep, REPLY_MS);
        result("edge: a reply", (r & EPOLLIN) != 0, "events", r);
        r = edge(ep, IDLE_MS);
        result("edge: a reply is told once", r == 0, "events", r);
        r = sys6(SYS_recvfrom, sock, (i64)buf, sizeof buf, 0, 0, 0);
        result("edge: the reply", r == ECHO_BYTES && buf[7] == seq, "read", r);
        r = sys6(SYS_recvfrom, sock, (i64)buf, sizeof buf, 0, 0, 0);
        result("edge: drained", r == -EAGAIN, "read", r);
    }
    sys3(SYS_close, ep, 0, 0);
    sys3(SYS_close, sock, 0, 0);
}

/* Send `text` to `to` from a socket of its own: what sendto returned. */
static i64 send_one(const void *to, const char *text) {
    i64 tx = sys3(SYS_socket, AF_INET, SOCK_DGRAM, 0);
    i64 sent = sys6(SYS_sendto, tx, (i64)text, (i64)len(text), 0, (i64)to, sizeof(struct in4));
    sys3(SYS_close, tx, 0, 0);
    return sent;
}

/* An edge-triggered watch of a datagram socket that hears the guest itself
 * first, and netd too once it has sent outside: a datagram from either side
 * is told, whatever the watch had told of the other's before. */
static void edges_from_both_sides(void) {
    struct __attribute__((packed)) {
        u32 events;
        u64 data;
    } e = {EPOLLIN | EPOLLET, 0};
    struct in4 any = at4(0, 0, 0);
    struct in4 name;
    int n = sizeof name;
    u8 far[16], own[16];
    char buf[8] = {0};
    i64 d = sys3(SYS_socket, AF_INET, SOCK_DGRAM | SOCK_NONBLOCK, 0);
    i64 r = sys3(SYS_bind, d, (i64)&any, sizeof any);
    r = r == 0 ? sys3(SYS_getsockname, d, (i64)&name, (i64)&n) : r;
    u16 port = be16(name.port);
    struct in4 lo = at4(port, 127, 1);
    own_into(own, port);
    gateway_into(far);
    far[3] = 9;
    i64 ep = sys3(SYS_epoll_create1, 0, 0, 0);
    r = r == 0 ? sys6(SYS_epoll_ctl, ep, EPOLL_CTL_ADD, d, (i64)&e, 0, 0) : r;
    result("both sides: watch", r == 0, "ret", r);

    send_one(&lo, "a");
    r = edge(ep, REPLY_MS);
    result("both sides: 127.0.0.1 is told", r == EPOLLIN, "events", r);
    r = sys6(SYS_recvfrom, d, (i64)buf, sizeof buf, 0, 0, 0);
    i64 end = sys6(SYS_recvfrom, d, (i64)buf + 1, sizeof buf - 1, 0, 0, 0);
    result("both sides: and drained", r == 1 && buf[0] == 'a' && end == -EAGAIN, "ret", r == 1 ? end : r);

    r = sys6(SYS_sendto, d, (i64)"out", 3, 0, (i64)far, sizeof far);
    result("both sides: a send outside", r == 3, "ret", r);
    send_one(own, "b");
    r = edge(ep, REPLY_MS);
    result("both sides: the first from netd is told", r == EPOLLIN, "events", r);
    r = sys6(SYS_recvfrom, d, (i64)buf, sizeof buf, 0, 0, 0);
    end = sys6(SYS_recvfrom, d, (i64)buf + 1, sizeof buf - 1, 0, 0, 0);
    result("both sides: and drained too", r == 1 && buf[0] == 'b' && end == -EAGAIN, "ret", r == 1 ? end : r);

    /* Take just the one that came: the next is told though no read failed. */
    send_one(&lo, "c");
    r = edge(ep, REPLY_MS);
    result("both sides: 127.0.0.1 is told again", r == EPOLLIN, "events", r);
    r = sys6(SYS_recvfrom, d, (i64)buf, sizeof buf, 0, 0, 0);
    end = edge(ep, IDLE_MS);
    result("both sides: once", r == 1 && buf[0] == 'c' && end == 0, "ret", r == 1 ? end : r);
    send_one(own, "d");
    r = edge(ep, REPLY_MS);
    result("both sides: and netd's after it", r == EPOLLIN, "events", r);
    sys3(SYS_close, ep, 0, 0);
    sys3(SYS_close, d, 0, 0);
}

static void echoes(void) {
    u8 to[16];
    int found = gateway_into(to);
    result("gateway", found, "first octet", to[4]);

    i64 ping = sys3(SYS_socket, AF_INET, SOCK_DGRAM, IPPROTO_ICMP);
    result("ping socket", ping >= 0, "errno", ping);
    i64 r = readable(ping, 0);
    result("ping socket is idle", ping >= 0 && r == 0, "poll", r);
    r = send_icmp(ping, ICMP_ECHO, 7, to);
    result("ping send", r == ECHO_BYTES, "ret", r);
    reply("ping reply", ping, 0, 7, to);
    if (ping >= 0) {
        send_from_handler(ping, to);
    }
    edges(to);

    i64 raw = sys3(SYS_socket, AF_INET, SOCK_RAW, IPPROTO_ICMP);
    result("raw socket", raw >= 0, "errno", raw);
    r = send_icmp(raw, ICMP_REDIRECT, 8, to);
    result("raw redirect is EPERM", r == -EPERM, "ret", r);
    r = send_icmp(raw, ICMP_ECHO, 9, to);
    result("raw send", r == ECHO_BYTES, "ret", r);
    reply("raw reply", raw, IP_HEAD_BYTES, 9, to);

    r = sys3(SYS_setresuid, NOBODY, NOBODY, NOBODY);
    result("setresuid", r == 0, "ret", r);
    r = sys3(SYS_socket, AF_INET, SOCK_RAW, IPPROTO_ICMP);
    result("unprivileged raw socket is EPERM", r == -EPERM, "ret", r);
    r = sys3(SYS_socket, AF_INET, SOCK_DGRAM, IPPROTO_ICMP);
    result("unprivileged ping socket", r >= 0, "errno", r);
}

/* The kernel enters with no return address pushed, so the stack is off by
 * 8 from what the ABI promises a function. */
__attribute__((force_align_arg_pointer)) void _start(void) {
    proc_net_dev();
    i64 sock = sys3(SYS_socket, AF_INET, SOCK_DGRAM, 0);
    result("socket", sock >= 0, "errno", sock);
    if (sock >= 0) {
        interfaces(sock);
        sys3(SYS_close, sock, 0, 0);
    }
    inet6_servers();
    port_picked_at_bind();
    datagrams_from_both_sides();
    loopback_stays_in();
    edges_from_both_sides();
    /* Last: it gives up root. */
    echoes();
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
