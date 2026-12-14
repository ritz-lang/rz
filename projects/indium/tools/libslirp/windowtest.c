/* SPDX-License-Identifier: BSD-3-Clause */
/*
 * Active download through libslirp, the Indium user-net hop.
 *
 * The guest is the TCP client and offers window scale 7 (a 4 MiB window,
 * the same shift Harland advertises). This drives the real library: SYN
 * with the guest's option block, SYN-ACK, then a reader that keeps ACKing
 * while the host writes. It fails unless each of two connections has more
 * than 1 MiB unacknowledged at the same time — above one 64 KiB window.
 */

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>

#include "libslirp.h"

#define NCONN 2
#define GUEST_SHIFT 7
#define MSS 1460
#define THRESH (1024 * 1024)
#define WRITE_BUDGET (3 * 1024 * 1024)
#define MAX_ROUNDS 8000
#define GUEST_IP 0x0a00020fu
#define HOST_IP 0x0a000202u

static Slirp *slirp;
static int64_t mytime;
static int npoll;
static int cur_poll;
static struct pollfd *pollfds;

static int arp_waiting;
static uint8_t arp_sha[6];
static uint32_t arp_sip_be;
static uint32_t arp_tip_be;

static const uint8_t guest_mac[6] = { 0x52, 0x55, 0x0a, 0x00, 0x02, 0x0f };
static const uint8_t host_mac[6] = { 0x52, 0x55, 0x0a, 0x00, 0x02, 0x02 };

struct conn {
    uint16_t gport;
    uint32_t giss;
    uint32_t siss;
    int have_synack;
    int handshake_sent;
    int scale;
    uint32_t got;
    uint32_t acked;
    int gaps;
};

static struct conn conns[NCONN];
static uint16_t ip_id = 1;

static void fail(const char *msg)
{
    fprintf(stderr, "FAIL %s\n", msg);
    fflush(stderr);
    exit(1);
}

static uint32_t sum_bytes(const uint8_t *p, size_t n, uint32_t sum)
{
    size_t i;

    for (i = 0; i + 1 < n; i += 2)
        sum += ((uint32_t)p[i] << 8) | p[i + 1];
    if (i < n)
        sum += (uint32_t)p[i] << 8;
    return sum;
}

static void write_sum(uint8_t *dst, uint32_t sum)
{
    while (sum >> 16)
        sum = (sum & 0xffffu) + (sum >> 16);
    sum = ~sum & 0xffffu;
    dst[0] = (uint8_t)(sum >> 8);
    dst[1] = (uint8_t)sum;
}

static uint32_t inflight(const struct conn *c)
{
    return c->got - c->acked;
}

static uint16_t host_port;

static void send_tcp_to_host(struct conn *c, uint8_t flags, uint32_t seq,
                             uint32_t ack, uint16_t win, const uint8_t *opts,
                             int optlen)
{
    uint8_t frame[128];
    int tcp_len = 20 + optlen;
    int ip_len = 20 + tcp_len;
    int frame_len = 14 + ip_len;
    uint32_t sum;
    uint8_t *ip;
    uint8_t *tcp;

    if (frame_len < 60)
        frame_len = 60;
    memset(frame, 0, sizeof(frame));
    memcpy(frame, host_mac, 6);
    memcpy(frame + 6, guest_mac, 6);
    frame[12] = 0x08;
    frame[13] = 0x00;

    ip = frame + 14;
    ip[0] = 0x45;
    ip[2] = (uint8_t)(ip_len >> 8);
    ip[3] = (uint8_t)ip_len;
    ip[4] = (uint8_t)(ip_id >> 8);
    ip[5] = (uint8_t)ip_id;
    ip_id++;
    ip[8] = 64;
    ip[9] = 6;
    ip[12] = (uint8_t)(GUEST_IP >> 24);
    ip[13] = (uint8_t)(GUEST_IP >> 16);
    ip[14] = (uint8_t)(GUEST_IP >> 8);
    ip[15] = (uint8_t)GUEST_IP;
    ip[16] = (uint8_t)(HOST_IP >> 24);
    ip[17] = (uint8_t)(HOST_IP >> 16);
    ip[18] = (uint8_t)(HOST_IP >> 8);
    ip[19] = (uint8_t)HOST_IP;
    write_sum(ip + 10, sum_bytes(ip, 20, 0));

    tcp = ip + 20;
    tcp[0] = (uint8_t)(c->gport >> 8);
    tcp[1] = (uint8_t)c->gport;
    tcp[2] = (uint8_t)(host_port >> 8);
    tcp[3] = (uint8_t)host_port;
    tcp[4] = (uint8_t)(seq >> 24);
    tcp[5] = (uint8_t)(seq >> 16);
    tcp[6] = (uint8_t)(seq >> 8);
    tcp[7] = (uint8_t)seq;
    tcp[8] = (uint8_t)(ack >> 24);
    tcp[9] = (uint8_t)(ack >> 16);
    tcp[10] = (uint8_t)(ack >> 8);
    tcp[11] = (uint8_t)ack;
    tcp[12] = (uint8_t)(((20 + optlen) / 4) << 4);
    tcp[13] = flags;
    tcp[14] = (uint8_t)(win >> 8);
    tcp[15] = (uint8_t)win;
    if (optlen)
        memcpy(tcp + 20, opts, (size_t)optlen);

    sum = (GUEST_IP >> 16) + (GUEST_IP & 0xffffu);
    sum += (HOST_IP >> 16) + (HOST_IP & 0xffffu);
    sum += 6;
    sum += (uint32_t)tcp_len;
    write_sum(tcp + 16, sum_bytes(tcp, (size_t)tcp_len, sum));

    slirp_input(slirp, frame, frame_len);
}

/* MSS, SACK-permitted, timestamps, window scale 7. Same order the guest
 * writes, padded with EOL so the option area is a whole number of words. */
static const uint8_t syn_opts[24] = {
    0x02, 0x04, 0x05, 0xb4, 0x04, 0x02, 0x01, 0x01, 0x08, 0x0a, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x03, 0x03, GUEST_SHIFT, 0x00, 0x00,
};

static void send_syn(struct conn *c)
{
    send_tcp_to_host(c, 0x02, c->giss, 0, 65535, syn_opts, 24);
}

static void send_ack(struct conn *c, uint32_t ack_payload, uint16_t win)
{
    send_tcp_to_host(c, 0x10, c->giss + 1, c->siss + 1 + ack_payload, win, NULL, 0);
}

static int scale_in(const uint8_t *opt, int len)
{
    int i = 0;

    while (i < len) {
        int kind = opt[i];
        int olen;

        if (kind == 0)
            return -1;
        if (kind == 1) {
            i++;
            continue;
        }
        if (i + 1 >= len)
            return -1;
        olen = opt[i + 1];
        if (olen < 2 || i + olen > len)
            return -1;
        if (kind == 3 && olen == 3)
            return opt[i + 2];
        i += olen;
    }
    return -1;
}

static struct conn *by_port(uint16_t port)
{
    int i;

    for (i = 0; i < NCONN; i++) {
        if (conns[i].gport == port)
            return &conns[i];
    }
    return NULL;
}

static void note_tcp(const uint8_t *ip, int ip_len)
{
    int ihl = (ip[0] & 0x0f) * 4;
    int total = ((int)ip[2] << 8) | ip[3];
    const uint8_t *tcp;
    int tcp_off;
    int tcp_len;
    int payload;
    uint16_t dport;
    uint32_t seq;
    uint8_t flags;
    struct conn *c;
    int scale;

    if (ihl < 20 || total > ip_len || total < ihl + 20)
        return;
    if (ip[9] != 6)
        return;
    tcp = ip + ihl;
    tcp_off = (tcp[12] >> 4) * 4;
    if (tcp_off < 20 || ihl + tcp_off > total)
        return;
    tcp_len = total - ihl;
    payload = tcp_len - tcp_off;
    dport = ((uint16_t)tcp[2] << 8) | tcp[3];
    c = by_port(dport);
    if (!c)
        return;
    seq = ((uint32_t)tcp[4] << 24) | ((uint32_t)tcp[5] << 16) |
          ((uint32_t)tcp[6] << 8) | tcp[7];
    flags = tcp[13];
    if (flags & 0x02) {
        if (!c->have_synack) {
            c->have_synack = 1;
            c->siss = seq;
            scale = scale_in(tcp + 20, tcp_off - 20);
            c->scale = scale;
            printf("syn-ack port %u scale %d window %u\n", c->gport, scale,
                   ((unsigned)tcp[14] << 8) | tcp[15]);
            fflush(stdout);
        }
        return;
    }
    if (!c->have_synack || payload <= 0)
        return;
    if (seq == c->siss + 1 + c->got) {
        c->got += (uint32_t)payload;
    } else if ((int32_t)(seq - (c->siss + 1)) < 0) {
        uint32_t end = c->siss + 1 + c->got;
        if ((int32_t)((seq + (uint32_t)payload) - end) > 0)
            c->got += (seq + (uint32_t)payload) - end;
    } else {
        c->gaps++;
    }
}

static void on_frame(const uint8_t *data, size_t len)
{
    if (len < 14)
        return;
    if (data[12] == 0x08 && data[13] == 0x06) {
        if (len < 42)
            return;
        if (data[20] == 0x00 && data[21] == 0x01) {
            memcpy(arp_sha, data + 22, 6);
            memcpy(&arp_sip_be, data + 28, 4);
            memcpy(&arp_tip_be, data + 38, 4);
            arp_waiting = 1;
        }
        return;
    }
    if (data[12] == 0x08 && data[13] == 0x00 && len >= 34)
        note_tcp(data + 14, (int)len - 14);
}

static void reply_arp(void)
{
    uint8_t frame[42];

    if (!arp_waiting)
        return;
    arp_waiting = 0;
    memset(frame, 0, sizeof(frame));
    memcpy(frame, arp_sha, 6);
    memcpy(frame + 6, guest_mac, 6);
    frame[12] = 0x08;
    frame[13] = 0x06;
    frame[14] = 0x00;
    frame[15] = 0x01;
    frame[16] = 0x08;
    frame[17] = 0x00;
    frame[18] = 6;
    frame[19] = 4;
    frame[20] = 0x00;
    frame[21] = 0x02;
    memcpy(frame + 22, guest_mac, 6);
    memcpy(frame + 28, &arp_tip_be, 4);
    memcpy(frame + 32, arp_sha, 6);
    memcpy(frame + 38, &arp_sip_be, 4);
    slirp_input(slirp, frame, sizeof(frame));
}

static slirp_ssize_t send_packet(const void *buf, size_t len, void *opaque)
{
    (void)opaque;
    on_frame(buf, len);
    return (slirp_ssize_t)len;
}

static void guest_error(const char *msg, void *opaque)
{
    (void)opaque;
    fprintf(stderr, "guest error %s\n", msg);
}

static int64_t clock_get_ns(void *opaque)
{
    (void)opaque;
    return mytime;
}

static void *timer_new_opaque(SlirpTimerId id, void *cb_opaque, void *opaque)
{
    (void)id;
    (void)cb_opaque;
    (void)opaque;
    return calloc(1, 1);
}

static void timer_free(void *timer, void *opaque)
{
    (void)opaque;
    free(timer);
}

static void timer_mod(void *timer, int64_t expire, void *opaque)
{
    (void)timer;
    (void)expire;
    (void)opaque;
}

static void register_poll_socket(slirp_os_socket fd, void *opaque)
{
    (void)fd;
    (void)opaque;
    npoll++;
}

static void unregister_poll_socket(slirp_os_socket fd, void *opaque)
{
    (void)fd;
    (void)opaque;
    if (npoll > 0)
        npoll--;
}

static void notify_cb(void *opaque)
{
    (void)opaque;
}

static int add_poll_cb(slirp_os_socket fd, int events, void *opaque)
{
    short pe = 0;

    (void)opaque;
    if (cur_poll >= npoll)
        fail("poll slot without a registered socket");
    pollfds[cur_poll].fd = fd;
    if (events & SLIRP_POLL_IN)
        pe |= POLLIN;
    if (events & SLIRP_POLL_OUT)
        pe |= POLLOUT;
    if (events & SLIRP_POLL_PRI)
        pe |= POLLPRI;
    if (events & SLIRP_POLL_ERR)
        pe |= POLLERR;
    if (events & SLIRP_POLL_HUP)
        pe |= POLLHUP;
    pollfds[cur_poll].events = pe;
    return cur_poll++;
}

static int get_revents_cb(int idx, void *opaque)
{
    short r;
    int ev = 0;

    (void)opaque;
    r = pollfds[idx].revents;
    if (r & POLLIN)
        ev |= SLIRP_POLL_IN;
    if (r & POLLOUT)
        ev |= SLIRP_POLL_OUT;
    if (r & POLLPRI)
        ev |= SLIRP_POLL_PRI;
    if (r & POLLERR)
        ev |= SLIRP_POLL_ERR;
    if (r & POLLHUP)
        ev |= SLIRP_POLL_HUP;
    return ev;
}

static void dopoll(int timeout)
{
    int err;
    uint32_t ms = (uint32_t)timeout;

    pollfds = NULL;
    cur_poll = 0;
    if (npoll > 0)
        pollfds = calloc((size_t)npoll, sizeof(*pollfds));
    slirp_pollfds_fill_socket(slirp, &ms, add_poll_cb, NULL);
    err = poll(pollfds, (nfds_t)cur_poll, (int)ms);
    slirp_pollfds_poll(slirp, err < 0, get_revents_cb, NULL);
    free(pollfds);
    pollfds = NULL;
}

static int listen_on(uint16_t *port)
{
    int fd;
    struct sockaddr_in addr;
    socklen_t len = sizeof(addr);
    int one = 1;

    fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0)
        fail("socket");
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = 0;
    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0)
        fail("bind");
    if (listen(fd, NCONN) < 0)
        fail("listen");
    if (getsockname(fd, (struct sockaddr *)&addr, &len) < 0)
        fail("getsockname");
    *port = ntohs(addr.sin_port);
    if (fcntl(fd, F_SETFL, O_NONBLOCK) < 0)
        fail("fcntl");
    return fd;
}

static void tune(int fd)
{
    int one = 1;
    int buf = 4 * 1024 * 1024;

    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
    setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &buf, sizeof(buf));
    if (fcntl(fd, F_SETFL, O_NONBLOCK) < 0)
        fail("fcntl accepted");
}

int main(void)
{
    SlirpConfig config = {
        .version = 6,
        .in_enabled = true,
        .vnetwork.s_addr = htonl(0x0a000200),
        .vnetmask.s_addr = htonl(0xffffff00),
        .vhost.s_addr = htonl(HOST_IP),
        .vdhcp_start.s_addr = htonl(GUEST_IP),
        .vnameserver.s_addr = htonl(0x0a000203),
        .disable_host_loopback = false,
    };
    static struct SlirpCb cb = {
        .send_packet = send_packet,
        .guest_error = guest_error,
        .clock_get_ns = clock_get_ns,
        .timer_new_opaque = timer_new_opaque,
        .timer_free = timer_free,
        .timer_mod = timer_mod,
        .register_poll_socket = register_poll_socket,
        .unregister_poll_socket = unregister_poll_socket,
        .notify = notify_cb,
    };
    int lfd;
    int afd[NCONN];
    int nacc = 0;
    int written[NCONN];
    uint8_t chunk[65536];
    int round;
    int i;

    memset(afd, 0xff, sizeof(afd));
    memset(written, 0, sizeof(written));
    memset(chunk, 0x61, sizeof(chunk));
    conns[0].gport = 40000;
    conns[1].gport = 40001;
    conns[0].giss = 0x10000000u;
    conns[1].giss = 0x20000000u;
    conns[0].scale = -1;
    conns[1].scale = -1;

    lfd = listen_on(&host_port);
    printf("host port %u\n", host_port);
    slirp = slirp_new(&config, &cb, NULL);
    if (!slirp)
        fail("slirp_new");
    send_syn(&conns[0]);
    send_syn(&conns[1]);

    for (round = 0; round < MAX_ROUNDS; round++) {
        int timeout = round < 50 ? 10 : 0;

        dopoll(timeout);
        if (arp_waiting) {
            reply_arp();
            dopoll(timeout);
        }
        while (nacc < NCONN) {
            int fd = accept(lfd, NULL, NULL);
            if (fd < 0)
                break;
            tune(fd);
            afd[nacc++] = fd;
        }
        for (i = 0; i < nacc; i++) {
            while (written[i] < WRITE_BUDGET) {
                size_t want = sizeof(chunk);
                ssize_t n;
                if (WRITE_BUDGET - written[i] < (int)want)
                    want = (size_t)(WRITE_BUDGET - written[i]);
                n = write(afd[i], chunk, want);
                if (n < 0) {
                    if (errno == EAGAIN || errno == EWOULDBLOCK)
                        break;
                    fail("write");
                }
                if (n == 0)
                    break;
                written[i] += (int)n;
            }
        }
        for (i = 0; i < NCONN; i++) {
            if (conns[i].have_synack && conns[i].scale < GUEST_SHIFT) {
                fprintf(stderr, "FAIL port %u scale %d\n", conns[i].gport,
                        conns[i].scale);
                return 1;
            }
        }
        if (conns[0].have_synack && conns[1].have_synack &&
            inflight(&conns[0]) > THRESH && inflight(&conns[1]) > THRESH) {
            printf("inflight %u %u\n", inflight(&conns[0]), inflight(&conns[1]));
            printf("PASS both downloads held %u and %u bytes in flight (above %u and above 65535)\n",
                   inflight(&conns[0]), inflight(&conns[1]), THRESH);
            fflush(stdout);
            return 0;
        }
        for (i = 0; i < NCONN; i++) {
            if (!conns[i].have_synack)
                continue;
            if (!conns[i].handshake_sent) {
                /* Field 32768 << 7 is the 4 MiB guest window. */
                send_ack(&conns[i], 0, (uint16_t)((4 * 1024 * 1024) >> GUEST_SHIFT));
                conns[i].handshake_sent = 1;
                continue;
            }
            if (conns[i].got - conns[i].acked >= (uint32_t)MSS) {
                conns[i].acked += (uint32_t)MSS;
                send_ack(&conns[i], conns[i].acked,
                         (uint16_t)((4 * 1024 * 1024) >> GUEST_SHIFT));
            }
        }
        if (round % 200 == 0) {
            printf("round %d inflight %u %u got %u %u scale %d %d gaps %d %d wrote %d %d\n",
                   round, inflight(&conns[0]), inflight(&conns[1]),
                   conns[0].got, conns[1].got, conns[0].scale, conns[1].scale,
                   conns[0].gaps, conns[1].gaps, written[0], written[1]);
            fflush(stdout);
        }
    }

    printf("inflight %u %u got %u %u acked %u %u scale %d %d gaps %d %d\n",
           inflight(&conns[0]), inflight(&conns[1]), conns[0].got, conns[1].got,
           conns[0].acked, conns[1].acked, conns[0].scale, conns[1].scale,
           conns[0].gaps, conns[1].gaps);
    printf("FAIL window stayed under %u\n", THRESH);
    fflush(stdout);
    return 1;
}
