/* Two QEMU dgram NICs on one Ethernet segment.
 *
 * Same job as l2_bridge.py: DHCP for 52:54:00:12:34:56 and :57, ARP for
 * the gateway 10.0.2.2, and every other frame forwarded to the other
 * guest. The hot path is recvmmsg/sendmmsg so a bulk transfer is not
 * capped by a Python recv per segment.
 *
 *   l2_bridge PORT_A PORT_B
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>

/* One guest frame is an Ethernet datagram of a 32 KiB IP packet. */
#define BATCH 16
#define FRAME 65536
#define LEASE_SECS 3600

static const uint8_t SERVER_MAC[6] = {0x52, 0x54, 0x00, 0xaa, 0x00, 0x01};
static const uint8_t SERVER_IP[4] = {10, 0, 2, 2};
static const uint8_t NETMASK[4] = {255, 255, 255, 0};
static const uint8_t MAC_A[6] = {0x52, 0x54, 0x00, 0x12, 0x34, 0x56};
static const uint8_t MAC_B[6] = {0x52, 0x54, 0x00, 0x12, 0x34, 0x57};
static const uint8_t IP_A[4] = {10, 0, 2, 15};
static const uint8_t IP_B[4] = {10, 0, 2, 16};

struct side {
    int fd;
    struct sockaddr_in peer;
    int has_peer;
};

struct batch {
    struct mmsghdr hdrs[BATCH];
    struct iovec iov[BATCH];
    uint8_t buf[BATCH][FRAME];
    struct sockaddr_in from[BATCH];
};

static uint16_t inet_checksum(const uint8_t *p, int n) {
    uint32_t sum = 0;
    int i = 0;
    for (; i + 1 < n; i += 2)
        sum += ((uint32_t)p[i] << 8) | p[i + 1];
    if (i < n)
        sum += (uint32_t)p[i] << 8;
    while (sum >> 16)
        sum = (sum & 0xffffu) + (sum >> 16);
    return (uint16_t)~sum;
}

static int mac_is(const uint8_t *f, const uint8_t *m) {
    return memcmp(f, m, 6) == 0;
}

static const uint8_t *lease_ip(const uint8_t *mac) {
    if (mac_is(mac, MAC_A))
        return IP_A;
    if (mac_is(mac, MAC_B))
        return IP_B;
    return NULL;
}

static void prep(struct batch *b) {
    for (int i = 0; i < BATCH; i++) {
        b->iov[i].iov_base = b->buf[i];
        b->iov[i].iov_len = FRAME;
        memset(&b->hdrs[i], 0, sizeof b->hdrs[i]);
        b->hdrs[i].msg_hdr.msg_iov = &b->iov[i];
        b->hdrs[i].msg_hdr.msg_iovlen = 1;
        b->hdrs[i].msg_hdr.msg_name = &b->from[i];
        b->hdrs[i].msg_hdr.msg_namelen = sizeof b->from[i];
    }
}

/* BOOTREPLY for a DHCP payload (UDP body). 0 when it is not our lease. */
static int dhcp_reply(const uint8_t *req, int n, uint8_t *out) {
    if (n < 243 || req[236] != 0x63 || req[237] != 0x82 || req[238] != 0x53 || req[239] != 0x63)
        return 0;
    if (req[240] != 53 || req[241] != 1)
        return 0;
    const uint8_t *yi = lease_ip(req + 28);
    if (yi == NULL) {
        fprintf(stderr, "dhcp from unknown mac\n");
        return 0;
    }
    uint8_t kind;
    const char *label;
    if (req[242] == 1) {
        kind = 2;
        label = "OFFER";
    } else if (req[242] == 3) {
        kind = 5;
        label = "ACK";
    } else {
        return 0;
    }
    fprintf(stderr, "DHCP %s %u.%u.%u.%u\n", label, yi[0], yi[1], yi[2], yi[3]);

    uint8_t bootp[240 + 32];
    memset(bootp, 0, sizeof bootp);
    bootp[0] = 2;
    bootp[1] = 1;
    bootp[2] = 6;
    memcpy(bootp + 4, req + 4, 4);
    memcpy(bootp + 16, yi, 4);
    memcpy(bootp + 28, req + 28, 6);
    bootp[236] = 0x63;
    bootp[237] = 0x82;
    bootp[238] = 0x53;
    bootp[239] = 0x63;
    uint8_t *o = bootp + 240;
    o[0] = 53;
    o[1] = 1;
    o[2] = kind;
    o[3] = 54;
    o[4] = 4;
    memcpy(o + 5, SERVER_IP, 4);
    o[9] = 51;
    o[10] = 4;
    uint32_t lease = htonl(LEASE_SECS);
    memcpy(o + 11, &lease, 4);
    o[15] = 1;
    o[16] = 4;
    memcpy(o + 17, NETMASK, 4);
    o[21] = 3;
    o[22] = 4;
    memcpy(o + 23, SERVER_IP, 4);
    o[27] = 0xff;
    int body = 240 + 28;

    uint8_t udp[8 + 240 + 32];
    uint16_t ulen = htons((uint16_t)(8 + body));
    udp[0] = 0;
    udp[1] = 67;
    udp[2] = 0;
    udp[3] = 68;
    memcpy(udp + 4, &ulen, 2);
    udp[6] = 0;
    udp[7] = 0;
    memcpy(udp + 8, bootp, (size_t)body);

    uint8_t ip[20];
    memset(ip, 0, sizeof ip);
    ip[0] = 0x45;
    uint16_t tlen = htons((uint16_t)(20 + 8 + body));
    memcpy(ip + 2, &tlen, 2);
    ip[8] = 64;
    ip[9] = 17;
    memcpy(ip + 12, SERVER_IP, 4);
    ip[16] = 255;
    ip[17] = 255;
    ip[18] = 255;
    ip[19] = 255;
    uint16_t csum = htons(inet_checksum(ip, 20));
    memcpy(ip + 10, &csum, 2);

    memset(out, 0xff, 6);
    memcpy(out + 6, SERVER_MAC, 6);
    out[12] = 0x08;
    out[13] = 0x00;
    memcpy(out + 14, ip, 20);
    memcpy(out + 34, udp, (size_t)(8 + body));
    return 14 + 20 + 8 + body;
}

static int arp_gateway(const uint8_t *frame, int n, uint8_t *out) {
    if (n < 42 || frame[12] != 0x08 || frame[13] != 0x06)
        return 0;
    const uint8_t *arp = frame + 14;
    if (arp[6] != 0 || arp[7] != 1)
        return 0;
    if (memcmp(arp + 24, SERVER_IP, 4) != 0)
        return 0;
    memcpy(out, frame + 6, 6);
    memcpy(out + 6, SERVER_MAC, 6);
    out[12] = 0x08;
    out[13] = 0x06;
    out[14] = 0;
    out[15] = 1;
    out[16] = 0x08;
    out[17] = 0x00;
    out[18] = 6;
    out[19] = 4;
    out[20] = 0;
    out[21] = 2;
    memcpy(out + 22, SERVER_MAC, 6);
    memcpy(out + 28, SERVER_IP, 4);
    memcpy(out + 32, arp + 8, 6);
    memcpy(out + 38, arp + 14, 4);
    fprintf(stderr, "arp gateway\n");
    return 42;
}

/* 1 when the frame was answered or consumed, 0 when it should be forwarded. */
static int local_frame(struct side *side, uint8_t *frame, int n) {
    if (n < 14)
        return 1;
    if (frame[12] == 0x08 && frame[13] == 0x06) {
        uint8_t reply[64];
        int rn = arp_gateway(frame, n, reply);
        if (rn > 0 && side->has_peer) {
            sendto(side->fd, reply, (size_t)rn, 0, (struct sockaddr *)&side->peer, sizeof side->peer);
            return 1;
        }
        return 0;
    }
    if (frame[12] != 0x08 || frame[13] != 0x00 || n < 34)
        return 0;
    int ihl = (frame[14] & 0x0f) * 4;
    if (ihl < 20 || 14 + ihl + 8 > n)
        return 0;
    if (frame[14 + 9] != 17)
        return 0;
    int sport = (frame[14 + ihl] << 8) | frame[14 + ihl + 1];
    int dport = (frame[14 + ihl + 2] << 8) | frame[14 + ihl + 3];
    if (dport != 67 || sport != 68)
        return 0;
    uint8_t reply[512];
    int rn = dhcp_reply(frame + 14 + ihl + 8, n - (14 + ihl + 8), reply);
    if (rn > 0 && side->has_peer)
        sendto(side->fd, reply, (size_t)rn, 0, (struct sockaddr *)&side->peer, sizeof side->peer);
    return 1;
}

static int once(struct side *side, struct side *other, struct batch *b) {
    prep(b);
    int n = recvmmsg(side->fd, b->hdrs, BATCH, MSG_DONTWAIT, NULL);
    if (n < 0) {
        if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)
            return 0;
        perror("recvmmsg");
        exit(1);
    }
    struct mmsghdr out[BATCH];
    struct iovec oi[BATCH];
    int fwd = 0;
    memset(out, 0, sizeof out);
    for (int i = 0; i < n; i++) {
        side->peer = b->from[i];
        side->has_peer = 1;
        int len = (int)b->hdrs[i].msg_len;
        if (local_frame(side, b->buf[i], len))
            continue;
        if (!other->has_peer)
            continue;
        oi[fwd].iov_base = b->buf[i];
        oi[fwd].iov_len = (size_t)len;
        out[fwd].msg_hdr.msg_iov = &oi[fwd];
        out[fwd].msg_hdr.msg_iovlen = 1;
        out[fwd].msg_hdr.msg_name = &other->peer;
        out[fwd].msg_hdr.msg_namelen = sizeof other->peer;
        fwd++;
    }
    int sent = 0;
    while (sent < fwd) {
        int k = sendmmsg(other->fd, out + sent, (unsigned)(fwd - sent), 0);
        if (k < 0) {
            if (errno == EINTR)
                continue;
            if (errno == EAGAIN || errno == EWOULDBLOCK) {
                struct pollfd p = {other->fd, POLLOUT, 0};
                poll(&p, 1, 50);
                continue;
            }
            perror("sendmmsg");
            exit(1);
        }
        sent += k;
    }
    return n;
}

static int bind_port(int port) {
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) {
        perror("socket");
        exit(1);
    }
    int one = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    int buf = 8 * 1024 * 1024;
    setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &buf, sizeof buf);
    setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &buf, sizeof buf);
    struct sockaddr_in a;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(0x7f000001);
    a.sin_port = htons((uint16_t)port);
    if (bind(fd, (struct sockaddr *)&a, sizeof a) < 0) {
        perror("bind");
        exit(1);
    }
    return fd;
}

int main(int argc, char **argv) {
    if (argc != 3) {
        fprintf(stderr, "usage: l2_bridge PORT_A PORT_B\n");
        return 2;
    }
    struct side a = {.fd = bind_port(atoi(argv[1]))};
    struct side b = {.fd = bind_port(atoi(argv[2]))};
    fprintf(stderr, "bridge %s %s\n", argv[1], argv[2]);
    struct batch ba, bb;
    struct pollfd ps[2];
    ps[0].fd = a.fd;
    ps[0].events = POLLIN;
    ps[1].fd = b.fd;
    ps[1].events = POLLIN;
    for (;;) {
        int got = once(&a, &b, &ba) + once(&b, &a, &bb);
        if (got == 0) {
            ps[0].revents = 0;
            ps[1].revents = 0;
            poll(ps, 2, 200);
        }
    }
}
