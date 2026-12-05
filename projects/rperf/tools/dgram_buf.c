/* Raise the buffer on every UDP socket this process opens.
 *
 * QEMU's dgram backend keeps the host default, about 208 KiB. One jumbo
 * burst is larger than that, and a dropped segment costs a retransmit
 * timeout. The KVM host caps the request at rmem_max; the kernel then
 * doubles it for its own accounting.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <sys/socket.h>

int socket(int domain, int type, int protocol) {
    static int (*real_socket)(int, int, int) = 0;
    if (real_socket == 0)
        real_socket = dlsym(RTLD_NEXT, "socket");
    int fd = real_socket(domain, type, protocol);
    if (fd >= 0 && domain == AF_INET && (type & 0xff) == SOCK_DGRAM) {
        int buf = 4 * 1024 * 1024;
        setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &buf, sizeof buf);
        setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &buf, sizeof buf);
    }
    return fd;
}
