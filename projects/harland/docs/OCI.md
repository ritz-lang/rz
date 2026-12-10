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
| Network namespace | the island's own netd attachment (later its own queue or VF, [NETWORK_FASTPATH.md](NETWORK_FASTPATH.md)) |
| UTS / IPC namespaces | per-lxk state: hostname, SysV IPC if ever needed |
| User namespace | lxk synthesizes identity; uid 0 inside means nothing outside |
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
- Store: `/var/lib/lx/blobs/sha256/<hex>`, plus `/var/lib/lx/repositories`
  mapping tags to manifest digests.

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
- lxk synthesizes `/proc`, `/dev` (null, zero, full, random, urandom, tty,
  ptmx and pts) and a minimal `/sys`, plus `/etc/hosts`, `/etc/resolv.conf` and
  `/etc/hostname`.
- The guest memory size is `--memory` (default 512 MiB) and the vCPU count is `--cpus`.
- An interactive `-it` run attaches the Prism terminal or the rzsh tty to the
  container's pts, as `linux` does (#6143).

## 3. What lxk is missing today (from the code, 2026-12-10)

| Gap | Where | Card |
|---|---|---|
| No sockets; hypercalls do not translate Net* buffers | `lx/`, `kernel/src/vm/svm.ritz` | L6 #6055 |
| No per-island root; paths go to the host namespace as-is | `lxk.ritz:895` | C5 (needs U5) |
| No symlinks in Harland's VFS; the boot scripts copy them | `test_lx_l6_boot.sh` | C4 |
| epoll, eventfd, timerfd, signalfd, prctl, symlink, setuid/setgid, /dev nodes | lxk dispatch | C6 |
| 8 tasks, 16 fds, 64 MiB guest, 2 MiB ELF, 8 VMs per boot | `lxk.ritz:183`, `fd.ritz:11`, `layout.ritz`, `svm.ritz:38` | X4 |
| vCPUs run one after another on one host thread | `lx/src/main.ritz:150` | X3 |

## 4. Layers as Goliath 2 snapshots (C9)

At first, the unpacker writes one flattened tree per image, which is simple and
correct. Then:
- Layer *n* is unpacked into a clone of layer *n-1*'s snapshot, then snapshotted
  itself, keyed by the OCI **chain ID**. Images that share base layers share
  blocks.
- A container's rootfs is a writable **clone** of the top snapshot, which is
  instant, needs no copy and no overlay. `lx commit` is a snapshot.
- `lx rmi` drops snapshot references; Goliath frees the blocks.

This is the "plain mounts, not overlays" decision (USERS.md U-D13) applied to
images.

## 5. Networking (C8)

- **Default (IH-D2):** the container uses the session's own netd attachment
  through lxk's sockets (L6). It has no IP of its own. `-p 8080:80` asks netd to
  deliver host port 8080 to the island's port 80. Publishing a port needs the
  session's right to listen on it.
- **Later:** a container gets its own MAC and IP on a dedicated queue or
  an SR-IOV virtual function (NETWORK_FASTPATH.md tiers 2g and 3g). That is
  Docker's `macvlan`, with the hardware isolating it.

## 6. Files and ownership

Harland records no file owners (USERS.md U-D6). Inside an island, every file
reports the uid of the process asking (IH-D3), so a container running as root
sees root-owned files, and one running as `nginx` sees files owned by `nginx`.
`chown` succeeds and changes nothing. That covers the images that check
ownership (postgres refuses a data dir that it does not own).

## 7. Later

- A Docker Engine API subset on a unix socket, so the stock `docker` CLI
  (a static Linux binary, run under lx) can `pull`, `run`, `ps` and `images` (C10).
- zstd layers, image push, registry login, compose: not planned.

## 8. Decisions

| # | Question | Default |
|---|---|---|
| IH-D1 | Command name | `lx run` / `lx pull` / ...; no new tool |
| IH-D2 | Default container network | the session's attachment plus `-p` publishing; own IP later |
| IH-D3 | File owners inside a container | every file is owned by the asking process's uid |

## 9. Done when

In a QEMU boot test, with a local registry fixture so CI stays hermetic:
1. `lx run alpine:3.20 -- cat /etc/os-release` prints Alpine's release.
2. `lx run -it alpine:3.20 sh` is an interactive shell in the Prism terminal.
3. `lx run -p 8080:80 nginx:alpine` serves its welcome page to the host
   through QEMU hostfwd.
4. The `iperf3` image runs as a server and the host's `iperf3` measures it
   (the benchmark in NETWORK_FASTPATH.md).
