# OCI containers on Harland: `lx run`

Run unmodified Docker (OCI) images on Harland. A container is an **lx island**:
one lxk guest kernel under Harland's hypervisor
([POSIX_PERSONALITY.md](POSIX_PERSONALITY.md)), with the image's root
filesystem as its root. Status: design, Indium Hardening epic (#6177).

## 1. Why lx already does most of it

Docker on Linux needs namespaces, cgroups, seccomp and overlayfs because every
container shares one kernel. On Harland each container gets **its own kernel**
(lxk) inside its own VM, so the isolation comes from the hardware:

| Linux mechanism | On Harland |
|---|---|
| PID namespace | lxk's own task table; pid 1 is the image's entrypoint |
| Mount namespace | the island's root is a narrowed NAMESPACE capability (U5, #5954) over the image rootfs |
| Network namespace | the island's own port on netd's `lx0` bridge: its own MAC and IP (later a VF, [NETWORK_FASTPATH.md](NETWORK_FASTPATH.md)) |
| UTS / IPC namespaces | per-lxk state: hostname, SysV IPC if ever needed |
| User namespace | lxk keeps uids and file owners per container; uid 0 inside means nothing outside |
| cgroups (memory, CPU) | the VM's guest memory size and vCPU count |
| seccomp | not needed: a Linux syscall never leaves the VM, and lxk's hypercalls are the owner's native syscalls, bounded by its capabilities |
| overlayfs | Goliath 2 snapshots and clones (section 4), or a flattened copy at first |

So `CLONE_NEW*` and `unshare` inside a container are bookkeeping in lxk,
not kernel features. A container cannot do more than the session that ran it.

## 2. Pieces

```
lx run docker.io/library/alpine:3.20 -- sh
  │
  ├─ pull      registry client: OCI distribution API v2       (C1)
  ├─ unpack    tar + gzip layers, whiteouts, safe paths       (C2)
  ├─ store     content-addressed blobs, layer chain, rootfs   (C2, C9)
  ├─ config    image config + runtime spec -> island config   (C3)
  └─ run       lx island: rootfs as root, entrypoint as pid 1 (C5-C7)
```

- **`projects/oci`**: a pure library for the formats: the image index and manifest,
  image config, runtime spec, the distribution client behind a `Stream` trait,
  and the layer unpacker. It is tested on the host against recorded fixtures.
  JSON goes through `ritzlib.json`, gzip through `squeeze`, sha256 through
  ritzlib, and HTTPS through `http` + `cryptosec`, as `grab` already does.
- **`lx`** gains the `run`, `pull`, `images`, `ps`, `rm` and `rmi` subcommands. No new tool name
  (decision IH-D1).

### Pull (C1)
- Anonymous Docker Hub pulls: get a bearer token from `auth.docker.io`, then
  `GET /v2/<name>/manifests/<ref>` accepting the OCI index, the Docker
  manifest list and the single-image media types. From an index, pick `linux/amd64`.
- Every blob is fetched by digest and checked with sha256 before it is stored.
  A blob whose hash does not match is deleted, never kept.
- Store: `<store>/blobs/sha256/<hex>`, plus `<store>/repositories`
  mapping tags to manifest digests. The store is the caller's:
  `$HOME/.local/share/lx` when HOME is an absolute path, as in every login,
  else `/var/lib/lx`, for init. A login's session may write its home and
  not `/var/lib` (authd's `lib/view.ritz`), and a container does no more
  than its session (section 1), so the view is not widened for lx. One
  function decides (`ContainerStore.of_caller`, `lx/lib/container.ritz`),
  and run, pull, images, ps, rm, rmi, start and `lx daemon` all use it.
  A store that cannot be made is named, with the fix: `lx: cannot make the
  image store <dir>: <why>; set HOME to a directory you can write`.

### Unpack (C2): the security boundary
Image layers are untrusted input. The unpacker is pure, fuzzed and
`/ritz-sec`-triaged:
- tar: ustar, PAX and GNU long names, symlinks, hard links. Device nodes are
  skipped and recorded, because lxk synthesizes `/dev`.
- **No entry escapes the rootfs.** Reject absolute paths, reject `..` after
  normalisation, and never follow a symlink that is already in the tree while
  writing. Each layer is resolved against the rootfs so far.
- Whiteouts are applied at unpack: `.wh.<name>` deletes, and `.wh..wh..opq`
  empties a directory. The result is a plain tree with no overlay markers left.
- There are named caps on the number of entries, path length, link depth and the
  unpacked size per layer.

### Config (C3)
The image config (`Entrypoint`, `Cmd`, `Env`, `WorkingDir`, `User`,
`ExposedPorts`) plus `lx run` flags (`-e`, `-w`, `-v`, `-p`, `--memory`,
`--cpus`) become one `IslandConfig`. `-v host:ctr` is a capability grant:
the session must already be able to reach `host`.

### Run (C5-C7)
- The island's root is a NAMESPACE capability narrowed to the container rootfs
  (U5). Bind mounts are additional plain mounts, as USERS.md decided.
  **In lx now:** `lx [--cpus N] [--memory MIB] [--user root] --root DIR
  [-v HOST:GUEST]... [-e NAME=VALUE]... [-w DIR] [--] PATH ARGS...`
  (`lx/lib/island.ritz`). Before the guest starts, lx narrows its NAMESPACE
  capabilities to the root and each bind's host directory and closes the
  rest, so lxk and a guest's own hypercall alike reach nothing else of the
  host, by `..` or a link. lxk places guest paths under the root and each
  bind's guest directory on its host directory (`lx/lib/guestpath.ritz`).
  `linux`'s Alpine root is an island with `/home` bound. Boot test:
  `tools/boot_suite.sh lx`'s `island`.
- lxk synthesizes `/proc`, `/dev` (null, zero, full, random, urandom, tty,
  ptmx and pts) and a minimal `/sys`; lx writes `/etc/hosts`,
  `/etc/resolv.conf` and `/etc/hostname` into the root (section 5).
- The guest memory size is `--memory` (default 512 MiB) and the vCPU count is
  `--cpus`. `linux` and `lx PATH` have the same default, and take
  `LX_MEMORY_MIB`.
- An interactive `-it` run attaches the Prism terminal or the rzsh tty to the
  container's pts, as `linux` does (#6143).
- **In lx now:** `lx run [-i] [-t] [--rm] [-e K=V]... [-w DIR] [-v H:C]...
  [-p H:C]... [--name NAME] [--entrypoint P] [--memory MIB] [--cpus N]
  IMAGE [--] [CMD...]`, and `lx
  pull`, `images`, `ps [-a]`, `rm [-f]`, `rmi [-f]` (`lx/lib/images.ritz`).
  A run pulls the image when the store lacks it, makes
  `<store>/containers/<id>/rootfs` from its layers (section 4), merges its config with the flags
  (`oci/lib/config.ritz`) and starts `lx --root` there, which looks the
  command up in the image's PATH with the image's links followed inside
  the root (`lx/lib/rootpath.ritz`), then confines itself. The command's
  exit status is `lx run`'s; one that never started is 125, a command the
  image lacks 127. Without `-i` the container reads an empty stdin.
  `/etc/lx/mirror` (`http://HOST:PORT`) sends every registry request to a
  mirror over plain HTTP, as Docker's `registry-mirrors` does; without it
  lx pulls from Docker Hub over TLS. A container runs as the island's root:
  an image naming another user is refused until lxk keeps owners (C12).
  Boot test: `tools/test_lx_oci_boot.sh`, against
  `tools/oci_registry_fixture.py`, which serves the alpine:3.20 oci's
  tests recorded from Docker Hub.

## 3. What lxk is missing today (from the code, 2026-12-10)

| Gap | Where | Card |
|---|---|---|
| No sockets; hypercalls do not translate Net* buffers | `lx/`, `kernel/src/vm/svm.ritz` | L6 #6055 |
| epoll, eventfd, timerfd, signalfd, prctl, symlink, setuid/setgid, /dev nodes | lxk dispatch | C6 |
| 8 tasks, 16 fds, 64 MiB guest, 2 MiB ELF, 8 VMs per boot | `lxk.ritz:183`, `fd.ritz:11`, `layout.ritz`, `svm.ritz:38` | X4 |
| vCPUs run one after another on one host thread | `lx/src/main.ritz:150` | X3 |

## 4. Layers as Goliath 2 snapshots (C9)

An image's layers are unpacked once, each into a **tree** of the storage pool
(PERSISTENT_TREE.md, "Trees"; `ritzlib.subtree`), and nothing is copied after
that (`lx/lib/layers.ritz`):
- Layer *n* is unpacked into a clone of layer *n-1*, then sealed, at
  `<store>/layers/<chain>-<random>/rootfs`. `<chain>` is the OCI **chain
  ID**, which names exactly what the root filesystem holds up to that layer,
  so images that share base layers share blocks. Each layer's tar is hashed as
  it is unpacked and must be the `diff_id` the image's config names: a layer
  another image claimed falsely is never kept under the true one's name.
- A container's rootfs is a writable **clone** of the top layer: no copy and
  no overlay. What it writes, removes and chowns (`/.lx-owners`, section 6)
  is its own.
- A layer keeps an absolute symlink as the image spelled it and lists it in
  `<store>/layers/<...>/links`; a container's are pointed under its rootfs
  when it is made, which is the only work a run does for each link.
- `lx rmi` removes the layers that no tag, no container and no layer above
  needs, and Goliath frees the blocks. With `-f`, an image's containers keep
  its layers until `lx rm` removes the last. A layer whose `lx` stopped
  while unpacking has no `links` file, is never used, and goes at the next
  `lx rmi`, which therefore fails a run that is unpacking at that moment.

Without a storage pool (`/var` in RAM) each container's rootfs has the layers
unpacked into it. In the boot test `alpine:3.20` and two containers take
12.6 MB of the pool; an image with one small layer more, and its container,
take 0.5 MB.

This is the "plain mounts, not overlays" decision (USERS.md U-D13) applied to
images. There is no `lx commit` yet; it would be a clone of the container,
sealed.

## 5. Networking (C8)

- **Own IP from day one (IH-D2).** netd runs an internal bridge, `lx0`, on a
  private subnet (default `10.88.0.0/16`). Each island gets a port on it (C11):
  its own MAC and an address netd assigns. Its sockets (lxk's L6, then 2g)
  still terminate in netd but are bound to that address.
- netd routes between ports, so containers reach each other by IP, and by
  name with `lx run --name`. Outbound traffic is NATed to the uplink.
- `-p 8080:80` is a DNAT rule from host port 8080 to the island's port 80.
  Publishing a port needs the session's right to listen on it.
- The same bridge gives a sandboxed candidate netd its own port for a
  rehearsal (NETD_LIVE_SWAP.md section 4).
- **In netd now.** An attachment asks to be a port with `APP_PORT` (`EV_PORT`
  names its address) and a session publishes with `APP_PUBLISH`, which a port
  is refused (`EPERM`). The port table is `netstack/src/bridge.ritz`; NAT, DNAT
  and the RFC 1624 checksum rewrites are `netstack/src/nat.ritz`; routing is
  the lx0 section of `system/src/netsvc.ritz`. Host tests:
  `netstack/test/test_bridge.ritz`, `test_nat.ritz` and
  `system/test/test_lx0.ritz`; boot test: `tools/test_bridge_boot.sh`.
- **In lx now.** Every `lx run` container is a port. `lx run` starts `lx
  --root DIR --port-file FILE --hostname NAME [--add-host NAME:ADDR]...`;
  that island asks netd for its port before the guest starts (so lxk's
  sockets use the port's attachment), writes the address to FILE (the
  container's `address`), and, once confined to the root, writes the
  root's `/etc/hosts`, `/etc/hostname` and `/etc/resolv.conf`
  (`lx/lib/etcnet.ritz`). The hostname is `--name`, else the short id;
  `/etc/hosts` also names every running named container. `lx run` then
  publishes each `-p HOST:CTR[/udp]` (TCP without the suffix) to that address from its own
  attachment, a session's, and holds the rules until the container exits.
  lxk answers `ip addr` with `lo` and `eth0` (an rtnetlink socket).
  Host tests: `lx/test/test_etcnet.ritz`, `test_container.ritz`,
  `test_island.ritz`, `test_rtnl.ritz`; boot test:
  `tools/test_lx_net_boot.sh` (nginx:alpine by address, by name and through
  `-p 8080:80`; NAT to a host fixture).
- **`linux` is a port too.** Its shell or command has an address of its own
  and NAT out, on the same code (`lx/lib/port.ritz`, `lx/lib/launch.ritz`);
  with no lease it starts on `lo` alone, having waited at most 1 s, and only
  while a DHCP round is out. `linux -p HOST:GUEST[/udp]...
  [CMD...]` publishes as `lx run -p` does, with the same right: it starts
  the island as a second `linux --port-file FILE` and holds the rules until
  that exits. In the Alpine root lx changes only `/etc/resolv.conf` and, in
  `/etc/passwd` and `/etc/group`, adds the login and the accounts of
  authd's store where it can read it, so an account a package adds stays
  (`lx/lib/accounts.ritz`). `lx PATH` keeps netd's lease as its
  address. lx0 carries IPv4 alone, so a guest's AF_INET6 sockets work as on
  a host whose one IPv6 address is `::1` (`lx/lib/inet6.ritz`): lxk serves
  `[::1]` itself, `[::]` serves it and IPv4 peers, as `::ffff:a.b.c.d`,
  IPV6_V6ONLY keeps the IPv4 ones out, and any other IPv6 address is
  refused. Host tests: `lx/test/test_inet6.ritz`, `test_inetaddr.ritz`,
  `test_port.ritz`, `test_accounts.ritz`,
  `test_linuxcmd.ritz`; boot test: `STAGES=serve
  tools/test_lx_linux_boot.sh` (`apk add nginx`, the host gets its page).
- **Later:** a container gets a LAN-visible MAC on an SR-IOV virtual function
  (NETWORK_FASTPATH.md tier 3g). That is Docker's `macvlan`, with the hardware
  isolating it.

## 6. Files and ownership

Harland records no file owners (USERS.md U-D6), so lxk keeps them per
container (IH-D3, C12):
- A table keyed by file identity holds each file's uid and gid. Harland's
  stat reports no inode, so the identity is lxk's own: the hash of the
  file's guest path, which hard links made in the island share and a
  rename carries. The mode is Harland's own permission bits, which record
  all of 07777, setuid/setgid/sticky included. The table lives in the
  container rootfs as `/.lx-owners`, which the guest cannot see: a path
  whose last name is the table's is not there for it, in any directory, a
  link cannot target it and an image may not ship it: a layer with a member
  that names it, or a link to it, in any spelling is refused whole
  (`lx/lib/reserved.ritz`). It is snapshotted and cloned with each layer
  (C9).
- The unpacker reports each tar entry's uid and gid (ustar fields and pax
  records), which seed the table, so an image's own ownership survives:
  `/etc/shadow` is `root:shadow 0640`.
- `stat` reports from the table and `chown`/`chmod` change it, as their
  owner or root may. lxk checks open, exec and access against the owner,
  group and other bits, and creating, removing or renaming a name against
  the directory's (the sticky bit included); uid 0 bypasses them, as on
  Linux. A file a task creates is its own, in the directory's group when
  that is set-group-ID. Images that check ownership, like postgres with its
  data dir, work.
- A file with no entry (created outside lx) reports the container's default
  user. In a login's Alpine root, which `linux` and `linux --root` both
  start in, it reports root, and in the bound home the login's account. The
  table is read when the guest starts and written back, aside and renamed
  into place, when it ends. Nothing outside the island reads it.
- **In lx now:** the table is `lx/lib/owners.ritz`; `linux` seeds it from
  the minirootfs (`lx/lib/rootfs.ritz`); host tests
  `lx/test/test_owners.ritz`, `test_rootfs.ritz`, `test_creds.ritz`; boot
  test `indium/tools/test_linux_boot.sh`. A directory's rename does not yet
  carry its files' entries, and the path's directories are not checked for
  search.

## 7. Docker's API: `lx daemon`

`lx daemon [SOCKET]` serves a subset of the Docker Engine API (1.45) at
`/run/docker.sock`, so a `docker` CLI run under lx drives lx's containers:

```text
lx daemon &
lx run --rm --memory 512 -v /opt/docker:/opt/docker \
    -v /run/docker.sock:/var/run/docker.sock alpine /opt/docker/docker run --rm alpine echo hi
```

| Endpoint | |
|---|---|
| `GET`/`HEAD /_ping`, `GET /version` | |
| `POST /images/create`, `GET /images/json` | `docker pull`, `docker images` |
| `POST /containers/create`, `/ID/attach`, `/ID/wait`, `/ID/start` | `docker run` |
| `GET /containers/json`, `/ID/json`, `/ID/logs`; `DELETE /containers/ID` | `docker ps`, `inspect`, `logs`, `rm` |

Anything else is a 404. A create option that is set and that lx does not
honour is a 501 naming it, whether lx knows the option or not: `-t`, `-i`,
`--read-only`, `--cap-drop`, `--label`, a user other than root, a network other
than the default. So is `docker rm -f` of a running container; there is no
`stop`, `kill`, `exec` or `build`.

- **The socket.** Harland has no unix sockets. The file at the path is text:
  `lxsock 10.88.0.1:PORT KEY`, the address of a TCP listener of the daemon's
  on `lx0` and 64 random hex digits, mode 0600. When a guest connects an
  `AF_UNIX` stream to a path, lxk reads the file there, dials the address and
  sends the key before the guest's first byte. The daemon drops a peer that is not
  on `lx0` or does not send the key. Whoever can write the file is as
  powerful as the daemon, as with Docker's own socket. A guest cannot `bind`
  a unix socket.
- **Bind the socket's file**, as Docker's documentation does, and always the
  file: a bind makes its host path a mount (a NAMESPACE root), and a later
  bind of the directory above does not reach into it. A path that leads to a bind
  through a link of the image's (`-v /run:/run`, opened as `/var/run/...`)
  finds the image's own directory.
- **Runs.** Each connection carries one request, and 14 may be open at once
  (netd's handles for one process); a `docker run` holds two. When all are
  taken, a client that has not sent the key makes way. `/start` spawns
  `lx start ID`; its output goes to whoever is attached and to the
  container's `log`, in Docker's frames. A container started by a plain
  `lx run` is listed, but the daemon cannot attach to it or wait for it.
- **The CLI.** Alpine's `docker-cli` package (a PIE, 26.1.5 in the boot test)
  runs, and so does Docker's own static binary where it is linked at
  `0x400000` (29.10.2 in the boot test). lxk loads fixed-address programs
  between `0x400000` and `0x7fc00000`; Docker's 29.0 to 29.9 static binaries
  are linked at `0x200000`, where lxk itself is, and `lx` refuses them by name.

Boot test: `tools/test_lx_docker_boot.sh`.

Not planned: zstd layers, image push, registry login, compose.

## 8. Decisions

| # | Question | Decision (Aaron, 2026-12-10) |
|---|---|---|
| IH-D1 | Command name | `lx run` / `lx pull` / ...; no new tool |
| IH-D2 | Default container network | its own MAC and IP on netd's `lx0` bridge from day one, NAT outbound, `-p` as DNAT |
| IH-D3 | File owners inside a container | stored per container by lxk, seeded from the layer tars; chown persists |

## 9. Done when

In a QEMU boot test, with a local registry fixture so CI stays hermetic:
1. `lx run alpine:3.20 -- cat /etc/os-release` prints Alpine's release.
2. `lx run -it alpine:3.20 sh` is an interactive shell in the Prism terminal.
3. `lx run -p 8080:80 nginx:alpine` serves its welcome page to the host
   through QEMU hostfwd.
4. The `iperf3` image runs as a server and the host's `iperf3` measures it
   (the benchmark in NETWORK_FASTPATH.md).
