# The VFS: kernel trees and service-backed mounts

Harland's file namespace has three trees today (`fs/route.ritz`):

* **Runtime**: RAM only, the initramfs root and everything outside `/var`,
  `/home` and `/sys`, `/tmp` among it. Never saved.
* **Persist**: `/var`, `/home` and below on the storage device, saved and
  restored at boot (`fs/layout.ritz`).
* **Sys**: `/sys`, the kernel's read-only view, generated on every read
  (`fs/sys.ritz`, `fs/sysdata.ritz`, docs/SYS.md).

A large part of the system's state is *not* the kernel's: netd owns the NIC
and the network stack, so interfaces, addresses, counters, the ARP table and
sockets live in a userspace process. Copying that into the kernel would undo
the driver split. Instead a service can own a `/sys` prefix and the kernel
forwards reads under it over IPC. This page is that design, and how the real
VFS grows from it rather than replacing it.

## Service mounts, v1 (AGAST #5097)

### Registration

A service calls `sysfs_register(prefix_ptr, prefix_len)` (syscall 233,
`kernel/src/fs/sysservice.ritz`). The kernel:

* requires the prefix to be under `/sys`, not `/sys` itself, at most 64
  bytes, and not to end in `/`;
* refuses a prefix that overlaps the kernel's own names (`/sys/klog`,
  `/sys/proc`, `/sys/cpu`, `/sys/mem`, `/sys/pci`, `/sys/irq`) or is
  already registered (`Errno.Exist`): one owner per prefix. Mounts nest:
  resolvd's `/sys/net/dns` sits inside netd's `/sys/net`, and either may
  register first;
* records `{prefix, owner pid}` and inserts a `CAP_TYPE_SERVICE` handle into
  the caller's capability table. That handle, held by the service, is the
  authority the kernel checks before every forward: when it is gone (the
  service exited, or revoked it) the mount serves nothing.

The registration is dropped when its owner exits (`sysfs_service_exited`, in
`sys_exit_impl`), so a restarted service registers the same prefix again.

### A forwarded read

`open`, `stat`, `getdents64` and `readdir` under a mount become a request to
the owning process: the one with the longest registered prefix the path is
at or below (`fs/sys.ritz`'s `mount_serving`), so `/sys/net/dns/hits` goes
to resolvd and `/sys/net/arp` to netd. There is no new file syscall:
`fs/sysdata.ritz` asks `fs/sysservice.ritz` when a path is not in the
kernel table and a mount owns it.

The exchange is one page, `sys_abi.sys`:

1. The kernel creates a one-page `ShmObject`, grants the service a
   read-write handle, maps it into the service and writes the request into
   the page (`SysHeader` at offset 0, path at 32, reply at 288).
2. It queues `{handle, EVENT_SYS}` on the service's inbox. `EVENT_SYS` is a
   kernel bit: userspace `ShmNotify` still refuses it.
3. The service's next wait returns the record. It maps the handle
   (`ShmMap`), reads the operation and path, writes the reply in the same
   page, and sets `state = DONE` after a `fence`.
4. The kernel, which has been yielding, sees `DONE`, copies the reply out
   of its own physmap view, revokes the service's handle and destroys the
   object.

Every failure is an `Errno`, never a hang:

* `NoDev` when the registration's capability is gone (the service exited);
* `NoEnt` when no mount owns the path (a service that died and was not
  restarted leaves no mount);
* `Io` when the service did not answer within two seconds;
* the service's own status word otherwise (`NoEnt`, `IsDir`, `NotDir`,
  `Inval`).

The reply is at most 3808 bytes. A directory listing is newline-separated
child names, a directory's ending in `/`, so the reader learns the kind
without a second request. The kernel appends `name/` for each mount nested
directly below the listed directory that the service's reply does not
already name, so `ls /sys/net` shows `dns/` beside netd's own names.

### The limits of v1

* One request in flight per page and a synchronous, yielding wait. Correct
  and simple; not a design for high request rates.
* Read-only. `write`, `create`, `unlink` and `rename` under a mount are
  already refused by the `/sys` tree's read-only rule.
* No service-initiated notifications (a changed file is seen on the next
  open, not pushed).
* The kernel trusts the service's bytes; range checks are on every length,
  but a malicious service can serve anything under its own prefix, which is
  the authority it was given.

## netd owns `/sys/net`

netd registers `/sys/net` once it is the service
(`system/src/netd.ritz`, after the frame-seat handoff). It answers with
`system/src/netsvc.ritz`'s `NetSvc.sys_get` / `sys_list`, whose values are
the live stack state. The one NIC a boot is named `eth0`.

| Path | Kind | Format |
|------|------|--------|
| `/sys/net` | Dir | `eth0/`, `version`, `arp`, `ndp`, `sockets`, `tcp`, `procs`, `links` |
| `/sys/net/eth0` | Dir | the interface's files |
| `/sys/net/eth0/addr` | File | the bound IPv4 address, dotted decimal; `0.0.0.0` before a lease |
| `/sys/net/eth0/mac` | File | the link MAC, `aa:bb:cc:dd:ee:ff` |
| `/sys/net/eth0/rx_packets` | File | frames received |
| `/sys/net/eth0/tx_packets` | File | frames sent |
| `/sys/net/eth0/rx_bytes` | File | Ethernet-frame bytes received |
| `/sys/net/eth0/tx_bytes` | File | Ethernet-frame bytes sent |
| `/sys/net/eth0/rx_otherhost` | File | frames received for another host's MAC, and dropped: a switch's leak, or promiscuous mode |
| `/sys/net/eth0/drops` | File | frames dropped by the stack, plus failed sends |
| `/sys/net/version` | File | the running netd's version (`NETD_VERSION`, `system/src/version.ritz`), so a swap to a new build shows |
| `/sys/net/arp` | File | one `A.B.C.D aa:bb:cc:dd:ee:ff` line per live neighbour |
| `/sys/net/ndp` | File | one `addr aa:bb:cc:dd:ee:ff STATE` line per IPv6 neighbour (RFC 5952 address; iproute2's state names; ` router` at the end for a router; an `INCOMPLETE` entry's MAC is all zeros) |
| `/sys/net/sockets` | File | one `port handle attachment` line per bound UDP endpoint |
| `/sys/net/links` | File | one `name rx_bytes rx_packets tx_bytes tx_packets drops` line per interface: `eth0`'s counters in one read |

A live swap moves the mount with the device ([NETD_LIVE_SWAP.md](NETD_LIVE_SWAP.md)
§3): a read under way is asked of the successor instead, and none fails.

Each value ends in one newline; an empty listing is zero bytes. The
formatter is host-tested (`system/test/test_netsvc.ritz`); the
kernel-to-service path is the vtd-shell boot, which reads `rx_packets`,
pings the gateway, reads it again and expects it to have grown
(`tools/shell_session.py`), and the read that
must fail once netd is gone (`tools/test_netd_crash_boot.sh`).

## How the real VFS extends this

This is the first, small form of the service-backed mounts the real VFS
needs. It is meant to be *grown*, not replaced:

* The one-page request becomes a request ring or a channel endpoint per
  mount, so requests are batched and the kernel never busy-waits; the
  `SysHeader` op/status/kind fields stay the message body.
* `sysfs_register` becomes the VFS `mount` operation, and the
  `CAP_TYPE_SERVICE` handle becomes a mount capability. A `VfsNode` in the
  tree points at the mount and a service-side path, so `/sys/net` is one
  node among many and the three trees become mount points in one namespace.
* The service operations grow (`write`, `getattr`, `readdir` with offsets,
  `poll`) behind the same kind/status words; the synchronous `EVENT_SYS`
  request becomes the mount's request queue.
* The `/sys` capability rule (`CAP_TYPE_NAMESPACE READ`) applies to mounts
  too; the mount capability is the service's side of the same rule.

Files: `kernel/src/fs/sysservice.ritz` (registry and forward),
`kernel/src/fs/sysdata.ritz` (the dispatch from file syscalls),
`kernel/src/syscall/runtime/sysfs.ritz` (the syscall boundary),
`harland/sys_abi` (the shared page), `system/src/netsvc.ritz` +
`system/src/netd.ritz` (the service side).
