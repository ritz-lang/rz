# Boot-test stub for a kernel-spawned CPL-3 process (AGAST #4713,
# RING1_DRIVER.md section 2, Tests 1-3).
#
# postinit.ritz's driver-* boot tests copy the bytes between
# driver_stub_start and driver_stub_end into the user pages of a child of
# pid 1 (syscall/runtime/process.ritz process_spawn_image) and enter it at
# CPL 3 through sched_prepare_user's ordinary frame (CS 0x23, SS 0x1B). The
# code is position-independent and uses no data outside the copied range.
# Only the boot-test mode spawns it.
#
# Entry: RDI = mode, RSI = arg1, both chosen by the kernel.
#   mode 0 (ENTER): report and exit.
#   mode 1 (FAULT): read address 0; the #PF kills the process (status 142).
#   mode 2 (SPIN):  busy-wait RSI TSC cycles at CPL 3 (the timer preempts
#                   it), then report and exit.
#   mode 3 (IRQ_WAIT, #4719): RSI is a CAP_TYPE_IRQ handle the kernel
#                   granted. Seven DrvIrqWait calls, each checked; the exit
#                   status is the number of the first that failed, else 0.
#                   Each passes WaitRequest.deadline DEVICE_WAIT_MS unless
#                   it says otherwise (D9, #4875: DrvIrqWait reads it):
#                   1  out_cap 0             -> Errno.Inval, out_count kept
#                   2  out_cap 9             -> Errno.Inval, out_count kept
#                   3  handle 0 (not held)   -> Errno.Perm, out_count kept
#                   4  out_cap 2, parks      -> 0: out_count 1, out[0] =
#                      { handle, EVENT_DATA }, out[1] kept
#                   5  the same again        -> 1 at the deadline:
#                      out_count 0, out[0] kept
#                   6  deadline SHM_WAIT_LONG_MS -> 1 at DEVICE_WAIT_MS, the
#                      cap (the kernel's test gives the stub three seconds)
#                   7  deadline 0            -> 1: checks once
#   mode 4 (CONSOLE_POLL, #4829): one poll(2) on { fd 0, POLLIN } with
#                   timeout RSI ms; the exit status is
#                   revents << 8 | (the return & 0xFF).
#   mode 5 (POLL_NVAL, #4829): poll(2) on { -1, POLLIN } and { 63, POLLIN }
#                   with no timeout; exit 0 if it returned 1 at once with
#                   revents 0 and POLLNVAL, else 1.
#   mode 6 (SHM_WAIT, #4727): RSI is the CAP_TYPE_IRQ handle; the kernel
#                   also granted SHM_H_FRAME (pid 1 holds the object too,
#                   and has posted DATA on it and latched the IRQ) and
#                   SHM_H_LONE (only the stub holds it). Nine checked calls;
#                   the exit status is the number of the first that failed:
#                   1  ShmNotify(frame, PEER_CLOSE)  -> Errno.Inval
#                   2  ShmNotify(frame, 0)           -> Errno.Inval
#                   3  ShmNotify(lone, DATA)         -> Errno.NoDev
#                   4  ShmNotify(handle 0, DATA)     -> Errno.Perm
#                   5  DrvIrqWait listing frame, out_cap 1 -> 0: out_count
#                      1, out[0] = { irq, DATA }, out[1] kept (the frame
#                      event stays latched)
#                   6  the same, out_cap 2 -> 2 at once: out_count 1,
#                      out[0] = { frame, DATA }, out[1] kept
#                   7  ShmNotify(frame, SPACE)       -> 0 (to pid 1's latch)
#                   8  ShmWait listing frame, deadline 0 -> 1: out_count 0,
#                      out[0] kept
#                   9  ShmWait, deadline SHM_WAIT_LONG_MS: parks until pid
#                      1 posts DATA -> 2: out_count 1, out[0] = { frame,
#                      DATA }
#   mode 7 (SERVICE, #4728): the ring-2 service stand-in, registered by
#                   the kernel; RSI = how many ATTACH records to collect.
#                   Each ShmWait lists no source (out_cap 8, deadline
#                   SHM_WAIT_LONG_MS) and must return 2; every record must
#                   be ATTACH, and the stub ShmMaps its handle: a VA counts
#                   as a map, Errno.Perm (the handle was dropped with a
#                   retired record) or Errno.NoDev (the app exited after
#                   the copy-out, #4729) as a refused map, anything else
#                   fails.
#                   Exit status: records << 16 | refused << 8 | maps, or
#                   0xFF on a failure.
#   mode 8 (APP, #4728): NetAttach must return a handle, and a second
#                   NetAttach Errno.Exist; exit 0, else 1 or 2.
#   mode 9 (LINK, #4730): RSI is the link handle with CAP_RIGHT_PUBLISH
#                   (LINK_H_PLAIN is a second one without), or 0. Exit
#                   status: the number of the first failed step, else 0:
#                   1  NetInfo                 -> Errno.NoDev (RSI 0: done)
#                   2  NetPublish, link_seq 0  -> Errno.Again
#                   3  ShmMap(link)            -> a VA
#                   4  link_seq 1, NetPublish  -> Errno.Again
#                      (then NetInfo bytes LINK_MAC_WORD / LINK_MTU, fence,
#                      link_seq 2)
#                   5  NetPublish(LINK_H_PLAIN) -> Errno.Perm
#                   6  NetPublish(link)        -> 0
#                   7  NetInfo                 -> 0, the bytes it wrote
#                   8  NetInfo(kernel pointer) -> Errno.Fault
#                   9  link_seq 3, the MAC zeroed, NetPublish -> Errno.Again
#                      (the kernel then checks the snapshot kept generation
#                      2's bytes)
#   modes 10-14 (#4729, postinit.ritz shm-retire): RETIRE_H (a fresh
#                   table's first grant) names a shm object; each mode
#                   ShmMaps it first (step 1), and each ShmWait lists it
#                   for DATA (deadline SHM_WAIT_LONG_MS, out_cap 2). The
#                   exit status is the number of the first failed step:
#   mode 10 (SURVIVOR): RSI is the kernel bit its peer's exit posts
#                   (DRIVER_GONE or PEER_CLOSE). 2 waits until that bit
#                   and pid 1's DATA are seen, 3 nothing else was, 4 the
#                   page still holds the exited peer's RETIRE_MARKER, 5
#                   CapRevoke (the detach) is 0, 6 ShmMap is then
#                   Errno.Perm. Exit 0.
#   mode 11 (EXITER): stores RETIRE_MARKER at the mapping and exits 0.
#   mode 12 (HUNG): 2 a wait returns PEER_CLOSE; then it loads from the
#                   mapping forever, never detaching: the detach timeout
#                   unmaps it and the load's #PF kills it (status 142).
#   mode 13 (REPLACED): the surviving driver. 2 waits until PEER_CLOSE on
#                   RETIRE_H and an ATTACH record, 3 whose handle is new,
#                   4 CapRevoke(RETIRE_H) is 0, 5 ShmMap(new) is an
#                   address above the old one, where it stores
#                   RETIRE_MARKER2, 6 ShmNotify(new, DATA) is 0. Exit 0.
#   mode 14 (FRESH): the replacement service, mapped by the kernel before
#                   it ran: 1 ShmMap is DRV_RING_BASE, 2 waits for DATA,
#                   3 nothing came but DATA and the PEER_CLOSE of the
#                   driver's exit, 4 the page (kept while this process
#                   maps it) holds RETIRE_MARKER2.
#                   Exit 0.
#   mode 15 (ADDR, #4742): the ring-2 service stand-in, registered by the
#                   kernel. RSI is its address-object handle with
#                   CAP_RIGHT_PUBLISH, or 0; the kernel has attached one
#                   app, so one ATTACH record waits on the inbox. Exit
#                   status: the number of the first failed step; when all
#                   pass the stub reads address 0 and the #PF kills it
#                   (status 142), the service's fault the kernel checks:
#                   1  NetAddr                  -> Errno.NoDev (RSI 0: exit 0)
#                   2  NetPublish, seq 0        -> Errno.Again
#                   3  ShmMap(addr)             -> a VA
#                   4  seq 1, NetPublish        -> Errno.Again
#                      (then a cleared record, fence, seq 2)
#                   5  NetPublish(addr)         -> 0
#                   6  NetAddr                  -> 0: zero addresses,
#                      configured 0, generation 2, the IPv6 half zero
#                   7  ShmWait, no source       -> 2: one ATTACH record
#                   8  NetPublish(exchange)     -> Errno.Perm
#                   9  seq 3, the lease: address, gateway, netmask, two
#                      DNS servers, two NTP servers, search "a", configured
#                      1, one RDNSS count, address6, router6, prefix6_len
#                      64, fence, seq 4, NetPublish -> 0
#                   10 NetAddr                  -> 0: the lease, both DNS
#                      and NTP servers, the search list, the IPv6 half
#                      (link_local6 still zero), generation 4
#                   11 NetAddr(kernel pointer)  -> Errno.Fault
#   modes 30-32 (#4731, postinit.ritz frame-ring): the ring-1 driver on
#                   the frame object ring_seat_open made, RETIRE_H (its
#                   first grant), whose RX consumer and TX producer is pid
#                   1. Step 1 is the ShmMap, as in modes 10-14; the exit
#                   status is the number of the first failed step:
#   mode 30 (RING_RX): publishes three RX slots, the middle one bad
#                   (arena_off 0, not 2048), each good one carrying
#                   RING_MARKER (+1) in its first bytes; 2 ShmNotify DATA
#                   is 0; 3 a wait for pid 1's DATA returns 2. Exit 0.
#   mode 31 (RING_OVERFULL): stores RX write_idx 257 (occupancy above
#                   256) and notifies DATA (2), then parks: pid 1's
#                   endpoint_fail marks it (PROC_REAP_STATUS).
#   mode 32 (RING_TX): consumes RSI TX frames, waiting for DATA when the
#                   ring is empty (5): each must be RING_FRAME_LEN bytes,
#                   flags 0, at its slot's arena offset, with its sequence
#                   number's low byte first (4). Exit 0 after the last.
#   mode 33 (TAIL, #4731, postinit.ritz spawn-pages): code at the end of
#                   the image, past its first page: report as mode 0.
#   mode 21 (MMIO_MAP, #4720): RSI is a CAP_TYPE_MMIO handle on the
#                   boot-test window double. Exit status: the number of the
#                   first failed step, else 0:
#                   1  handle 0 (not held)   -> Errno.Perm
#                   2  the double            -> DRV_MMIO_BASE
#                   3  the byte at VA + MMIO_TEST_OFFSET is MMIO_TEST_BYTE
#                   4  the double again      -> DRV_MMIO_BASE + 4096
#                   (The guarded window's refusal is the boot test's
#                   scratch half: a second grant's generation is not
#                   known when the stub's argument is chosen.)
#   mode 22 (DMA_ALLOC, #4721): RSI is a CAP_TYPE_IRQ handle. Exit status:
#                   the number of the first failed step, else 0:
#                   1  handle 0 (not held)   -> Errno.Perm
#                   2  size 0                -> Errno.Inval
#                   3  size 4 MiB + 1        -> Errno.NoMem
#                   4  a kernel DmaAlloc     -> Errno.Fault
#                   5  size 8000             -> DRV_DMA_BASE, DmaAlloc
#                      { iova 0, size 8192 }
#                   6  all 8192 bytes read 0 (then are written)
#                   7  size 1                -> DRV_DMA_BASE + 8192
#   mode 23 (DMA_FREE, #4725): RSI is a CAP_TYPE_IRQ handle; the kernel has
#                   armed drv_dma_force_stuck(DRV_DMA_BASE + 20480), so the
#                   free of the run there is an unconfirmed invalidation.
#                   Exit status: the number of the first failed step, else 0:
#                   1  free, handle 0 (not held)       -> Errno.Perm
#                   2  alloc 8000                       -> DRV_DMA_BASE
#                   3  free BASE, 1 byte (one page)     -> Errno.Inval
#                   4  free BASE + 4096 (inside it)     -> Errno.Inval
#                   5  free BASE, 8000                  -> 0
#                   6  the same free again              -> Errno.Inval
#                   7  alloc 12288 -> BASE + 8192: too big for the freed
#                      range, and a fresh run starts past it, not over it
#                   8  alloc 4096                       -> BASE (reused)
#                   9  alloc 4096                       -> BASE + 4096
#                   10 alloc 4096                       -> BASE + 20480
#                   11 free BASE + 20480, 4096          -> 0 (quarantined)
#                   12 alloc 4096 -> BASE + 24576: the quarantined VA is
#                      not handed out again
#   modes 40-42 (#4733, postinit.ritz drv-quiesce): RSI is a CAP_TYPE_IRQ
#                   handle on a device the kernel recorded (a window
#                   double). Exit status: the number of the first failed
#                   step, else 0; the kernel checks the quiesce after.
#   mode 40 (QUIESCE): the driver of a frame object: 1 ShmMap(RETIRE_H)
#                   and store RETIRE_MARKER there, then mode 41's step.
#   mode 41 (QUIESCE_DMA): 2 DrvDmaAlloc 8000 -> DRV_DMA_BASE, and write
#                   the run (the device's buffers). Exit.
#   mode 42 (QUIESCE_REVOKE): step 2, then 3 CapRevoke of the IRQ handle
#                   is 0 (the kernel quiesces the device there), 4
#                   DrvDmaFree of the run is then Errno.Perm. Exit.
#   mode 43 (QUIESCE_TRUSTED): step 2 on a trusted device, then 3
#                   DrvDmaFree of the run is Errno.Busy, 4 the run is
#                   still mapped: written again (a #PF would kill the
#                   process, status 142). Exit.
#   modes 50-51: the process's SIMD state survives preemption and a
#                   trap. Both derive a pattern P from their pid and put it
#                   in the low 64-bit halves of xmm0 and xmm2 (P+1); MOVQ
#                   clears each upper half. The kernel seeds ymm0's high half
#                   in the process's saved area, so AVX needs no stub
#                   instruction. After the kernel has switched away and back,
#                   each stub reads its lanes and exits with the number of
#                   the first that differs, else 0.
#   mode 50 (SIMD_SPIN): spins RSI TSC cycles, so the timer preempts it
#                   repeatedly with the values live.
#   mode 51 (SIMD_TRAP): executes INT3; the armed boot-test handler poisons
#                   the live vector registers and resumes, so only the exit
#                   path's restore can pass the check.
#   mode 52 (EVENT_TRAP): INT 2 and INT 18, through gates the kernel's test
#                   opens to ring 3: an NMI's and a #MC's stubs, entered from
#                   a process. Exits 0 if it went on after both with its
#                   registers kept, else 1; killed, 130 or 146.
#   mode 60 (VM_CREATE): one VmCreate; exits with its errno negated, or
#                   0xFF when it made a VM.
#   mode 61 (VM_HOLD): VmCreate until refused (at most 16), then exits
#                   holding them: (errno negated) << 8 | the count made.
# Report: Getpid, the CPL from CS, and arg1, packed into the exit status
#   (arg1 & 0x7FFF) << 16 | cpl << 8 | (pid & 0xFF)
# which the kernel decodes and logs as "[driver] pid N cpl C arg1 K".

.section .text

# Syscall numbers (kernel/src/syscall/numbers.ritz, enum Syscall)
.equ SYS_EXIT,   0x201
.equ SYS_GETPID, 0x204
.equ SYS_DRV_IRQ_WAIT, 0x801
.equ SYS_SHM_WAIT, 0xA02
.equ SYS_SHM_NOTIFY, 0xA03
.equ SYS_NET_INFO, 0x901
.equ SYS_NET_PUBLISH, 0x903
.equ SYS_NET_ADDR, 0x902
.equ SYS_SHM_MAP, 0xA01
.equ SYS_NET_ATTACH, 0x904
.equ SYS_POLL,   0x108
.equ SYS_DRV_MMIO_MAP,  0x802
.equ SYS_DRV_DMA_ALLOC, 0x803
.equ SYS_DRV_DMA_FREE,  0x804
.equ SYS_VM_CREATE, 0xC01

# Modes (postinit.ritz DRIVER_STUB_*)
.equ DRIVER_STUB_FAULT, 1
.equ DRIVER_STUB_SPIN,  2
.equ DRIVER_STUB_IRQ_WAIT, 3
.equ DRIVER_STUB_CONSOLE_POLL, 4
.equ DRIVER_STUB_POLL_NVAL, 5
.equ DRIVER_STUB_SHM_WAIT, 6
.equ DRIVER_STUB_SERVICE, 7
.equ DRIVER_STUB_APP, 8
.equ DRIVER_STUB_LINK, 9
.equ DRIVER_STUB_SURVIVOR, 10
.equ DRIVER_STUB_EXITER, 11
.equ DRIVER_STUB_HUNG, 12
.equ DRIVER_STUB_REPLACED, 13
.equ DRIVER_STUB_FRESH, 14
.equ DRIVER_STUB_ADDR, 15
.equ DRIVER_STUB_RING_RX, 30
.equ DRIVER_STUB_RING_OVERFULL, 31
.equ DRIVER_STUB_RING_TX, 32
.equ DRIVER_STUB_TAIL, 33
.equ DRIVER_STUB_MMIO_MAP, 21
.equ DRIVER_STUB_DMA_ALLOC, 22
.equ DRIVER_STUB_DMA_FREE, 23
.equ DRIVER_STUB_QUIESCE, 40
.equ DRIVER_STUB_QUIESCE_DMA, 41
.equ DRIVER_STUB_QUIESCE_REVOKE, 42
.equ DRIVER_STUB_QUIESCE_TRUSTED, 43
.equ DRIVER_STUB_SIMD_SPIN, 50
.equ DRIVER_STUB_SIMD_TRAP, 51
.equ DRIVER_STUB_EVENT_TRAP, 52
.equ DRIVER_STUB_VM_CREATE, 60
.equ DRIVER_STUB_VM_HOLD, 61

# DrvMmioMap and DrvDmaAlloc (mm/vmm.ritz, driver_abi/src/dma.ritz,
# postinit.ritz MMIO_TEST_*)
.equ DRV_MMIO_BASE,   0x7E8000000000
.equ DRV_DMA_BASE,    0x7E0000000000
.equ MMIO_TEST_OFFSET, 0x123
.equ MMIO_TEST_BYTE,  0xA5
.equ DA_IOVA,         0
.equ DA_SIZE,         8
.equ DMA_TEST_SIZE,   8000
.equ DMA_TEST_PAGES_BYTES, 8192
.equ DMA_OVER_MAX,    0x400001
.equ KERNEL_ADDR,     0xFFFF800000000000
.equ ERRNO_NOMEM,     -12
.equ ERRNO_FAULT,     -14

# ritzlib.sys PollFd (8 bytes): fd i32, events i16, revents i16
.equ PFD_FD,      0
.equ PFD_EVENTS,  4
.equ PFD_REVENTS, 6
.equ PFD_SIZE,    8
.equ POLLIN,      1
.equ POLLNVAL,    32
.equ POLL_NOT_OPEN, 63

# driver_abi/src/wait.ritz: WaitRequest (40 bytes) and WaitEvent (16)
.equ WR_SOURCES,      0
.equ WR_SOURCE_COUNT, 8
.equ WR_OUT_CAP,      12
.equ WR_OUT,          16
.equ WR_DEADLINE,     24
.equ WR_OUT_COUNT,    32
.equ WR_PAD,          36
.equ WR_EVENTS,       48          # two WaitEvents after the request
.equ WE_HANDLE,       0
.equ WE_BITS,         8
.equ WE_SIZE,         16
.equ EVENT_DATA,      1
.equ ERRNO_PERM,      -1
.equ ERRNO_INVAL,     -22
.equ ERRNO_BUSY,      -16
.equ KEPT_COUNT,      0x5A        # out_count before a call that must not write it
# Mode 6 (postinit.ritz SHM_TEST_*): a WaitSource after the two out slots,
# the stub's handles (index | generation << 32, a fresh table's second and
# third grants) and the event bits it sends.
.equ WR_SOURCE,       80          # one WaitSource { handle, mask, _pad }
.equ WS_HANDLE,       0
.equ WS_MASK,         8
.equ WS_PAD,          12
.equ SHM_H_FRAME,     0x200000001
.equ SHM_H_LONE,      0x300000002
.equ EVENT_SPACE,     2
.equ EVENT_PEER_CLOSE, 4
.equ ERRNO_NODEV,     -19
.equ SHM_WAIT_LONG_MS, 5000
# driver_abi/src/wait.ritz: DrvIrqWait's cap on WaitRequest.deadline
.equ DEVICE_WAIT_MS, 1000
# Modes 7-9 (postinit.ritz ATTACH_* and LINK_TEST_*; driver_abi/src/link.ritz)
.equ EVENT_ATTACH,    64
.equ ERRNO_AGAIN,     -11
.equ ERRNO_EXIST,     -17
.equ SERVICE_OUT_CAP, 8
.equ SERVICE_END,     176         # where the service keeps its records' end
.equ LINK_SEQ_OFF,    0x20
.equ LINK_H_PLAIN,    0x200000001
.equ LINK_MAC_WORD,   0x0101013047005452   # 52:54:00:47:30:01, link_up 1, type 1
.equ LINK_MTU,        1500
# Modes 10-14 (postinit.ritz RETIRE_*)
.equ SYS_CAP_REVOKE,  0x402
.equ RETIRE_H,        0x100000000
.equ RETIRE_MARKER,   0x5245544952450001
.equ RETIRE_MARKER2,  0x5245504C41430002
.equ RETIRE_FRAME,    96          # the request, two out slots, one source
.equ RETIRE_STRAY,    0x80000000  # a record for a handle the stub does not know
.equ EVENT_DRIVER_GONE, 8
.equ DRV_RING_BASE,   0x7D8000000000
# Mode 15 (postinit.ritz ADDR_TEST_*; driver_abi/src/link.ritz NetAddr and
# ADDR_SEQ_OFF / ADDR_RECORD_OFF). The record follows the seqlock word;
# NetAddr is 432 bytes: two DNS servers, two NTP servers, the search name
# "a", one RDNSS server, a SLAAC address and its prefix length, and a
# default router are the lease the stub publishes, so the kernel's snapshot
# is checked to carry them, not just the first address. The offsets and
# sizes are pinned to link.ritz by ritz0/tests/test_harland_driver_stub_net_addr.py.
.equ ADDR_SEQ_OFF,    0x20
.equ ADDR_RECORD_OFF, 0x28
.equ NA_DNS_COUNT,    12
.equ NA_NTP_COUNT,    13
.equ NA_CONFIGURED,   14
.equ NA_SEARCH_LEN,   15
.equ NA_DNS,          16
.equ NA_NTP,          32
.equ NA_GENERATION,   48
.equ NA_SEARCH,       56
.equ NA_DNS6_COUNT,   311
.equ NA_ADDRESS6,     312
.equ NA_LINK_LOCAL6,  392
.equ NA_ROUTER6,      408
.equ NA_PREFIX6_LEN,  424
.equ ADDR_SIZE_QWORDS, 54         # 432-byte NetAddr, for the 0xEE fill
# The first half of address6, fec0::/64 in wire order.
.equ ADDR_ADDRESS6_HI, 0x000000000000C0FE
.equ ADDR_PREFIX6_LEN, 64
# The first half of router6, fe80::/64 in wire order.
.equ ADDR_ROUTER6_HI, 0x00000000000080FE
.equ ADDR_ADDR,       0x0F02000A   # 10.0.2.15, wire order
.equ ADDR_GW,         0x0202000A   # 10.0.2.2
.equ ADDR_NETMASK,    0x00FFFFFF   # 255.255.255.0
.equ ADDR_DNS1,       0x0302000A   # 10.0.2.3
.equ ADDR_DNS2,       0x0402000A   # 10.0.2.4
.equ ADDR_NTP1,       0x0502000A   # 10.0.2.5
.equ ADDR_NTP2,       0x0602000A   # 10.0.2.6
# Bytes 0..8 and 8..16 of the published lease as one comparison each:
# address|gateway, then netmask|dns_count 2|ntp_count 2|configured 1|search_len 3.
.equ ADDR_LEASE_LO,   0x0202000A0F02000A
.equ ADDR_LEASE_NM,   0x0301020200FFFFFF
.equ ADDR_DNS_PAIR,   0x0402000A0302000A
.equ ADDR_NTP_PAIR,   0x0602000A0502000A
.equ ADDR_BUF,        192         # the NetAddr buffer, after the records
.equ ADDR_FRAME,      624         # r14's area: records, out slots, NetAddr
# Modes 30-32 (postinit.ritz RING_*; driver_abi/src/frame_ring.ritz)
.equ RING_TX_CTRL,    0x100       # TX write_idx; its read_idx is 0x40 on
.equ RING_RX_DESC,    0x1000
.equ RING_TX_DESC,    0x2000
.equ RING_RX_ARENA,   0x3000
.equ RING_TX_ARENA,   0x83000
.equ RING_FRAME_LEN,  60
.equ RING_OVERFULL,   257
.equ RING_MARKER,     0x474E495246000001

.global driver_stub_start
.type driver_stub_start, @function
driver_stub_start:
    # syscall_entry.s restores the callee-saved registers, so r12-r14 hold
    # the entry arguments across Getpid.
    movq %rdi, %r12
    movq %rsi, %r13
    cmpq $DRIVER_STUB_FAULT, %r12
    jne .Ldriver_stub_not_fault
    xorl %eax, %eax
    movq (%rax), %rax            # #PF at CPL 3: never returns
    ud2
.Ldriver_stub_not_fault:
    cmpq $DRIVER_STUB_IRQ_WAIT, %r12
    je .Ldriver_stub_irq_wait
    cmpq $DRIVER_STUB_MMIO_MAP, %r12
    je .Ldriver_stub_mmio_map
    cmpq $DRIVER_STUB_DMA_ALLOC, %r12
    je .Ldriver_stub_dma_alloc
    cmpq $DRIVER_STUB_DMA_FREE, %r12
    je .Ldriver_stub_dma_free
    cmpq $DRIVER_STUB_QUIESCE, %r12
    jb .Ldriver_stub_not_quiesce
    cmpq $DRIVER_STUB_QUIESCE_TRUSTED, %r12
    jbe .Ldriver_stub_quiesce
.Ldriver_stub_not_quiesce:
    cmpq $DRIVER_STUB_CONSOLE_POLL, %r12
    je .Ldriver_stub_console_poll
    cmpq $DRIVER_STUB_POLL_NVAL, %r12
    je .Ldriver_stub_poll_nval
    cmpq $DRIVER_STUB_SHM_WAIT, %r12
    je .Ldriver_stub_shm_wait
    cmpq $DRIVER_STUB_SERVICE, %r12
    je .Ldriver_stub_service
    cmpq $DRIVER_STUB_APP, %r12
    je .Ldriver_stub_app
    cmpq $DRIVER_STUB_LINK, %r12
    je .Ldriver_stub_link
    cmpq $DRIVER_STUB_SURVIVOR, %r12
    jb .Ldriver_stub_not_retire
    cmpq $DRIVER_STUB_FRESH, %r12
    jbe .Ldriver_stub_retire
    cmpq $DRIVER_STUB_RING_RX, %r12
    jb .Ldriver_stub_not_retire
    cmpq $DRIVER_STUB_RING_TX, %r12
    jbe .Ldriver_stub_retire
.Ldriver_stub_not_retire:
    cmpq $DRIVER_STUB_SIMD_SPIN, %r12
    je .Ldriver_stub_simd_spin
    cmpq $DRIVER_STUB_SIMD_TRAP, %r12
    je .Ldriver_stub_simd_trap
    cmpq $DRIVER_STUB_EVENT_TRAP, %r12
    je .Ldriver_stub_event_trap
    cmpq $DRIVER_STUB_VM_CREATE, %r12
    je .Ldriver_stub_vm_create
    cmpq $DRIVER_STUB_VM_HOLD, %r12
    je .Ldriver_stub_vm_hold
    cmpq $DRIVER_STUB_TAIL, %r12
    je driver_stub_tail
    cmpq $DRIVER_STUB_ADDR, %r12
    je .Ldriver_stub_addr
    cmpq $DRIVER_STUB_SPIN, %r12
    jne .Ldriver_stub_report
    rdtsc
    shlq $32, %rdx
    orq %rdx, %rax
    leaq (%rax,%r13), %r14       # the deadline: now + arg1 cycles
.Ldriver_stub_spin:
    pause
    rdtsc
    shlq $32, %rdx
    orq %rdx, %rax
    cmpq %r14, %rax
    jb .Ldriver_stub_spin
.Ldriver_stub_report:
    movq $SYS_GETPID, %rax
    syscall
    movzbl %al, %edi             # pid & 0xFF
    movl %cs, %eax
    andl $3, %eax                # the CPL this code runs at
    shll $8, %eax
    orl %eax, %edi
    movl %r13d, %eax
    andl $0x7FFF, %eax
    shll $16, %eax
    orl %eax, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2                          # exit does not return

# Mode 3. r14 = the request and its two out slots, on the user stack; r15 =
# the step number reported if a check fails.
.Ldriver_stub_irq_wait:
    subq $80, %rsp
    movq %rsp, %r14
    movabsq $0xEEEEEEEEEEEEEEEE, %rbx   # the untouched out-slot pattern

    movl $1, %r15d                       # 1: out_cap 0
    xorl %esi, %esi
    call .Lirq_wait_call_cap
    cmpq $ERRNO_INVAL, %rax
    jne .Lirq_wait_fail
    cmpl $KEPT_COUNT, WR_OUT_COUNT(%r14)
    jne .Lirq_wait_fail

    movl $2, %r15d                       # 2: out_cap 9
    movl $9, %esi
    call .Lirq_wait_call_cap
    cmpq $ERRNO_INVAL, %rax
    jne .Lirq_wait_fail
    cmpl $KEPT_COUNT, WR_OUT_COUNT(%r14)
    jne .Lirq_wait_fail

    movl $3, %r15d                       # 3: a handle it does not hold
    movl $2, %esi
    call .Lirq_wait_fill
    movq $SYS_DRV_IRQ_WAIT, %rax
    xorl %edi, %edi
    movq %r14, %rsi
    syscall
    cmpq $ERRNO_PERM, %rax
    jne .Lirq_wait_fail
    cmpl $KEPT_COUNT, WR_OUT_COUNT(%r14)
    jne .Lirq_wait_fail

    movl $4, %r15d                       # 4: parks until its IRQ is latched
    movl $2, %esi
    call .Lirq_wait_call_cap
    cmpq $0, %rax
    jne .Lirq_wait_fail
    cmpl $1, WR_OUT_COUNT(%r14)
    jne .Lirq_wait_fail
    cmpq %r13, WR_EVENTS+WE_HANDLE(%r14)
    jne .Lirq_wait_fail
    cmpl $EVENT_DATA, WR_EVENTS+WE_BITS(%r14)
    jne .Lirq_wait_fail
    cmpq %rbx, WR_EVENTS+WE_SIZE+WE_HANDLE(%r14)
    jne .Lirq_wait_fail

    movl $5, %r15d                       # 5: seen = latched: the deadline
    movl $2, %esi
    call .Lirq_wait_call_cap
    cmpq $1, %rax
    jne .Lirq_wait_fail
    cmpl $0, WR_OUT_COUNT(%r14)
    jne .Lirq_wait_fail
    cmpq %rbx, WR_EVENTS+WE_HANDLE(%r14)
    jne .Lirq_wait_fail

    movl $6, %r15d                       # 6: a long deadline, capped
    movl $2, %esi
    movq $SHM_WAIT_LONG_MS, %rdx
    call .Lirq_wait_call_deadline
    cmpq $1, %rax
    jne .Lirq_wait_fail
    cmpl $0, WR_OUT_COUNT(%r14)
    jne .Lirq_wait_fail

    movl $7, %r15d                       # 7: deadline 0 checks once
    movl $2, %esi
    xorl %edx, %edx
    call .Lirq_wait_call_deadline
    cmpq $1, %rax
    jne .Lirq_wait_fail
    cmpl $0, WR_OUT_COUNT(%r14)
    jne .Lirq_wait_fail

    xorl %r15d, %r15d                    # every check held
.Lirq_wait_fail:
    movl %r15d, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Fill the request for out_cap ESI (no sources, out = the two slots,
# deadline DEVICE_WAIT_MS, out_count KEPT_COUNT, both slots the untouched
# pattern) and call DrvIrqWait with the granted handle (r13). RAX = the
# result.
.Lirq_wait_call_cap:
    call .Lirq_wait_fill
    movq $SYS_DRV_IRQ_WAIT, %rax
    movq %r13, %rdi
    movq %r14, %rsi
    syscall
    ret

# The same with deadline RDX ms.
.Lirq_wait_call_deadline:
    pushq %rdx
    call .Lirq_wait_fill
    popq %rdx
    movq %rdx, WR_DEADLINE(%r14)
    movq $SYS_DRV_IRQ_WAIT, %rax
    movq %r13, %rdi
    movq %r14, %rsi
    syscall
    ret

.Lirq_wait_fill:
    movq $0, WR_SOURCES(%r14)
    movl $0, WR_SOURCE_COUNT(%r14)
    movl %esi, WR_OUT_CAP(%r14)
    leaq WR_EVENTS(%r14), %rax
    movq %rax, WR_OUT(%r14)
    movq $DEVICE_WAIT_MS, WR_DEADLINE(%r14)
    movl $KEPT_COUNT, WR_OUT_COUNT(%r14)
    movl $0, WR_PAD(%r14)
    movq %rbx, WR_EVENTS+WE_HANDLE(%r14)
    movq %rbx, WR_EVENTS+WE_BITS(%r14)
    movq %rbx, WR_EVENTS+WE_SIZE+WE_HANDLE(%r14)
    movq %rbx, WR_EVENTS+WE_SIZE+WE_BITS(%r14)
    ret

# Mode 4: poll { 0, POLLIN } for r13 ms.
.Ldriver_stub_console_poll:
    subq $16, %rsp
    movl $0, PFD_FD(%rsp)
    movw $POLLIN, PFD_EVENTS(%rsp)
    movw $0x7777, PFD_REVENTS(%rsp)     # the kernel must write it
    movq $SYS_POLL, %rax
    movq %rsp, %rdi
    movl $1, %esi
    movq %r13, %rdx
    syscall
    movzbl %al, %edi
    movzwl PFD_REVENTS(%rsp), %eax
    shll $8, %eax
    orl %eax, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Mode 5: a skipped entry and a number that names no file, no timeout.
.Ldriver_stub_poll_nval:
    subq $16, %rsp
    movl $-1, PFD_FD(%rsp)
    movw $POLLIN, PFD_EVENTS(%rsp)
    movw $0x7777, PFD_REVENTS(%rsp)
    movl $POLL_NOT_OPEN, PFD_SIZE+PFD_FD(%rsp)
    movw $POLLIN, PFD_SIZE+PFD_EVENTS(%rsp)
    movw $0x7777, PFD_SIZE+PFD_REVENTS(%rsp)
    movq $SYS_POLL, %rax
    movq %rsp, %rdi
    movl $2, %esi
    movq $-1, %rdx
    syscall
    movl $1, %edi
    cmpq $1, %rax
    jne .Lpoll_nval_exit
    cmpw $0, PFD_REVENTS(%rsp)
    jne .Lpoll_nval_exit
    cmpw $POLLNVAL, PFD_SIZE+PFD_REVENTS(%rsp)
    jne .Lpoll_nval_exit
    xorl %edi, %edi
.Lpoll_nval_exit:
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Mode 21. r15 = the step reported if a check fails.
.Ldriver_stub_mmio_map:
    movl $1, %r15d                       # 1: a handle it does not hold
    movq $SYS_DRV_MMIO_MAP, %rax
    xorl %edi, %edi
    syscall
    cmpq $ERRNO_PERM, %rax
    jne .Lmmio_fail
    movl $2, %r15d                       # 2: the double, at the window base
    movq $SYS_DRV_MMIO_MAP, %rax
    movq %r13, %rdi
    syscall
    movabsq $DRV_MMIO_BASE, %rcx
    cmpq %rcx, %rax
    jne .Lmmio_fail
    movl $3, %r15d                       # 3: its byte, read uncached
    cmpb $MMIO_TEST_BYTE, MMIO_TEST_OFFSET(%rax)
    jne .Lmmio_fail
    movl $4, %r15d                       # 4: a second map, the next page
    movq $SYS_DRV_MMIO_MAP, %rax
    movq %r13, %rdi
    syscall
    movabsq $DRV_MMIO_BASE+4096, %rcx
    cmpq %rcx, %rax
    jne .Lmmio_fail
    xorl %r15d, %r15d
.Lmmio_fail:
    movl %r15d, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Mode 22. r14 = the DmaAlloc, on the user stack; r15 = the failing step.
.Ldriver_stub_dma_alloc:
    subq $16, %rsp
    movq %rsp, %r14
    movl $1, %r15d                       # 1: a handle it does not hold
    xorl %edi, %edi
    movl $4096, %esi
    movq %r14, %rdx
    call .Ldma_call
    cmpq $ERRNO_PERM, %rax
    jne .Ldma_fail
    movl $2, %r15d                       # 2: size 0
    movq %r13, %rdi
    xorl %esi, %esi
    movq %r14, %rdx
    call .Ldma_call
    cmpq $ERRNO_INVAL, %rax
    jne .Ldma_fail
    movl $3, %r15d                       # 3: above DMA_ALLOC_MAX
    movq %r13, %rdi
    movl $DMA_OVER_MAX, %esi
    movq %r14, %rdx
    call .Ldma_call
    cmpq $ERRNO_NOMEM, %rax
    jne .Ldma_fail
    movl $4, %r15d                       # 4: a DmaAlloc it can't write
    movq %r13, %rdi
    movl $4096, %esi
    movabsq $KERNEL_ADDR, %rdx
    call .Ldma_call
    cmpq $ERRNO_FAULT, %rax
    jne .Ldma_fail
    movl $5, %r15d                       # 5: two pages at the window base
    movq %r13, %rdi
    movl $DMA_TEST_SIZE, %esi
    movq %r14, %rdx
    call .Ldma_call
    movabsq $DRV_DMA_BASE, %rcx
    cmpq %rcx, %rax
    jne .Ldma_fail
    cmpq $0, DA_IOVA(%r14)
    jne .Ldma_fail
    cmpq $DMA_TEST_PAGES_BYTES, DA_SIZE(%r14)
    jne .Ldma_fail
    movl $6, %r15d                       # 6: zeroed, and writable
    xorl %ecx, %ecx
.Ldma_zeroed:
    cmpq $0, (%rax,%rcx,8)
    jne .Ldma_fail
    notq (%rax,%rcx,8)
    incq %rcx
    cmpq $DMA_TEST_PAGES_BYTES/8, %rcx
    jb .Ldma_zeroed
    movl $7, %r15d                       # 7: the next run follows it
    movq %r13, %rdi
    movl $1, %esi
    movq %r14, %rdx
    call .Ldma_call
    movabsq $DRV_DMA_BASE+DMA_TEST_PAGES_BYTES, %rcx
    cmpq %rcx, %rax
    jne .Ldma_fail
    xorl %r15d, %r15d
.Ldma_fail:
    movl %r15d, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Mode 6. r14 = the request, its two out slots and one source, on the user
# stack; r15 = the step number reported if a check fails; r13 = the IRQ
# handle.
.Ldriver_stub_shm_wait:
    subq $96, %rsp
    movq %rsp, %r14
    movabsq $0xEEEEEEEEEEEEEEEE, %rbx   # the untouched out-slot pattern

    movl $1, %r15d                       # 1: a userspace PEER_CLOSE
    movabsq $SHM_H_FRAME, %rdi
    movl $EVENT_PEER_CLOSE, %esi
    call .Lshm_notify
    cmpq $ERRNO_INVAL, %rax
    jne .Lshm_wait_fail

    movl $2, %r15d                       # 2: no bits
    movabsq $SHM_H_FRAME, %rdi
    xorl %esi, %esi
    call .Lshm_notify
    cmpq $ERRNO_INVAL, %rax
    jne .Lshm_wait_fail

    movl $3, %r15d                       # 3: no other holder
    movabsq $SHM_H_LONE, %rdi
    movl $EVENT_DATA, %esi
    call .Lshm_notify
    cmpq $ERRNO_NODEV, %rax
    jne .Lshm_wait_fail

    movl $4, %r15d                       # 4: a handle it does not hold
    xorl %edi, %edi
    movl $EVENT_DATA, %esi
    call .Lshm_notify
    cmpq $ERRNO_PERM, %rax
    jne .Lshm_wait_fail

    movl $5, %r15d                       # 5: IRQ and frame hot, room for one
    movl $1, %esi
    xorl %edx, %edx
    call .Lshm_fill
    call .Lshm_irq_wait
    cmpq $0, %rax
    jne .Lshm_wait_fail
    cmpl $1, WR_OUT_COUNT(%r14)
    jne .Lshm_wait_fail
    cmpq %r13, WR_EVENTS+WE_HANDLE(%r14)
    jne .Lshm_wait_fail
    cmpl $EVENT_DATA, WR_EVENTS+WE_BITS(%r14)
    jne .Lshm_wait_fail
    cmpq %rbx, WR_EVENTS+WE_SIZE+WE_HANDLE(%r14)
    jne .Lshm_wait_fail

    movl $6, %r15d                       # 6: the frame event it left latched
    movl $2, %esi
    xorl %edx, %edx
    call .Lshm_fill
    call .Lshm_irq_wait
    cmpq $2, %rax
    jne .Lshm_wait_fail
    call .Lshm_frame_record
    jne .Lshm_wait_fail

    movl $7, %r15d                       # 7: SPACE to pid 1
    movabsq $SHM_H_FRAME, %rdi
    movl $EVENT_SPACE, %esi
    call .Lshm_notify
    cmpq $0, %rax
    jne .Lshm_wait_fail

    movl $8, %r15d                       # 8: nothing hot, deadline 0
    movl $2, %esi
    xorl %edx, %edx
    call .Lshm_fill
    call .Lshm_wait_call
    cmpq $1, %rax
    jne .Lshm_wait_fail
    cmpl $0, WR_OUT_COUNT(%r14)
    jne .Lshm_wait_fail
    cmpq %rbx, WR_EVENTS+WE_HANDLE(%r14)
    jne .Lshm_wait_fail

    movl $9, %r15d                       # 9: parks until pid 1 posts DATA
    movl $2, %esi
    movl $SHM_WAIT_LONG_MS, %edx
    call .Lshm_fill
    call .Lshm_wait_call
    cmpq $2, %rax
    jne .Lshm_wait_fail
    call .Lshm_frame_record
    jne .Lshm_wait_fail

    xorl %r15d, %r15d                    # every check held
.Lshm_wait_fail:
    movl %r15d, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# DrvDmaAlloc(RDI, RSI, RDX): r10 is not an argument here. RAX = the result.
.Ldma_call:
    movq $SYS_DRV_DMA_ALLOC, %rax
    syscall
    ret

# Mode 23. r14 = the DmaAlloc, on the user stack; r15 = the failing step;
# rbx = DRV_DMA_BASE.
.Ldriver_stub_dma_free:
    subq $16, %rsp
    movq %rsp, %r14
    movabsq $DRV_DMA_BASE, %rbx
    movl $1, %r15d                       # 1: a handle it does not hold
    xorl %edi, %edi
    movq %rbx, %rsi
    movl $4096, %edx
    call .Ldma_free_call
    cmpq $ERRNO_PERM, %rax
    jne .Lfree_fail
    movl $2, %r15d                       # 2: two pages at the window base
    movl $DMA_TEST_SIZE, %esi
    call .Lfree_alloc
    cmpq %rbx, %rax
    jne .Lfree_fail
    movl $3, %r15d                       # 3: the right VA, one page short
    movq %rbx, %rsi
    movl $1, %edx
    call .Lfree_mine
    cmpq $ERRNO_INVAL, %rax
    jne .Lfree_fail
    movl $4, %r15d                       # 4: inside the run, not its start
    leaq 4096(%rbx), %rsi
    movl $4096, %edx
    call .Lfree_mine
    cmpq $ERRNO_INVAL, %rax
    jne .Lfree_fail
    movl $5, %r15d                       # 5: the run, its size unrounded
    movq %rbx, %rsi
    movl $DMA_TEST_SIZE, %edx
    call .Lfree_mine
    testq %rax, %rax
    jne .Lfree_fail
    movl $6, %r15d                       # 6: it is gone
    movq %rbx, %rsi
    movl $DMA_TEST_SIZE, %edx
    call .Lfree_mine
    cmpq $ERRNO_INVAL, %rax
    jne .Lfree_fail
    movl $7, %r15d                       # 7: bigger than it: past it, fresh
    movl $12288, %esi
    call .Lfree_alloc
    leaq 8192(%rbx), %rcx
    cmpq %rcx, %rax
    jne .Lfree_fail
    movl $8, %r15d                       # 8: the freed range, front first
    movl $4096, %esi
    call .Lfree_alloc
    cmpq %rbx, %rax
    jne .Lfree_fail
    movl $9, %r15d                       # 9: then the rest of it
    movl $4096, %esi
    call .Lfree_alloc
    leaq 4096(%rbx), %rcx
    cmpq %rcx, %rax
    jne .Lfree_fail
    movl $10, %r15d                      # 10: then a fresh page
    movl $4096, %esi
    call .Lfree_alloc
    leaq 20480(%rbx), %rcx
    cmpq %rcx, %rax
    jne .Lfree_fail
    movl $11, %r15d                      # 11: its free is quarantined: still 0
    leaq 20480(%rbx), %rsi
    movl $4096, %edx
    call .Lfree_mine
    testq %rax, %rax
    jne .Lfree_fail
    movl $12, %r15d                      # 12: that VA is not handed out again
    movl $4096, %esi
    call .Lfree_alloc
    leaq 24576(%rbx), %rcx
    cmpq %rcx, %rax
    jne .Lfree_fail
    xorl %r15d, %r15d
.Lfree_fail:
    movl %r15d, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# DrvDmaAlloc(r13, RSI, r14). RAX = the result.
.Lfree_alloc:
    movq %r13, %rdi
    movq %r14, %rdx
    jmp .Ldma_call

# DrvDmaFree(r13, RSI, RDX). RAX = the result.
.Lfree_mine:
    movq %r13, %rdi
# DrvDmaFree(RDI, RSI, RDX). RAX = the result.
.Ldma_free_call:
    movq $SYS_DRV_DMA_FREE, %rax
    syscall
    ret

# ShmNotify(RDI, RSI). RAX = the result.
.Lshm_notify:
    movq $SYS_SHM_NOTIFY, %rax
    syscall
    ret

.Lshm_irq_wait:
    movq $SYS_DRV_IRQ_WAIT, %rax
    movq %r13, %rdi
    movq %r14, %rsi
    syscall
    ret

.Lshm_wait_call:
    movq $SYS_SHM_WAIT, %rax
    movq %r14, %rdi
    syscall
    ret

# ZF set if the call stored one record, { frame, DATA }, and kept out[1].
.Lshm_frame_record:
    cmpl $1, WR_OUT_COUNT(%r14)
    jne 1f
    movabsq $SHM_H_FRAME, %rax
    cmpq %rax, WR_EVENTS+WE_HANDLE(%r14)
    jne 1f
    cmpl $EVENT_DATA, WR_EVENTS+WE_BITS(%r14)
    jne 1f
    cmpq %rbx, WR_EVENTS+WE_SIZE+WE_HANDLE(%r14)
1:
    ret

# Fill the request for out_cap ESI and deadline RDX ms: one source, the
# frame handle for DATA; out = the two slots, both the untouched pattern;
# out_count KEPT_COUNT.
.Lshm_fill:
    leaq WR_SOURCE(%r14), %rax
    movq %rax, WR_SOURCES(%r14)
    movl $1, WR_SOURCE_COUNT(%r14)
    movl %esi, WR_OUT_CAP(%r14)
    leaq WR_EVENTS(%r14), %rax
    movq %rax, WR_OUT(%r14)
    movq %rdx, WR_DEADLINE(%r14)
    movl $KEPT_COUNT, WR_OUT_COUNT(%r14)
    movl $0, WR_PAD(%r14)
    movq %rbx, WR_EVENTS+WE_HANDLE(%r14)
    movq %rbx, WR_EVENTS+WE_BITS(%r14)
    movq %rbx, WR_EVENTS+WE_SIZE+WE_HANDLE(%r14)
    movq %rbx, WR_EVENTS+WE_SIZE+WE_BITS(%r14)
    movabsq $SHM_H_FRAME, %rax
    movq %rax, WR_SOURCE+WS_HANDLE(%r14)
    movl $EVENT_DATA, WR_SOURCE+WS_MASK(%r14)
    movl $0, WR_SOURCE+WS_PAD(%r14)
    ret

# Mode 7. r14 = the request and eight out slots; r15 = records so far; rbx
# = refused << 8 | maps; r12 walks the records one return copied.
.Ldriver_stub_service:
    subq $192, %rsp
    movq %rsp, %r14
    xorl %r15d, %r15d
    xorl %ebx, %ebx
.Lservice_wait:
    movq $0, WR_SOURCES(%r14)
    movl $0, WR_SOURCE_COUNT(%r14)
    movl $SERVICE_OUT_CAP, WR_OUT_CAP(%r14)
    leaq WR_EVENTS(%r14), %rax
    movq %rax, WR_OUT(%r14)
    movq $SHM_WAIT_LONG_MS, WR_DEADLINE(%r14)
    movl $0, WR_OUT_COUNT(%r14)
    movl $0, WR_PAD(%r14)
    movq $SYS_SHM_WAIT, %rax
    movq %r14, %rdi
    syscall
    cmpq $2, %rax
    jne .Lservice_fail
    movl WR_OUT_COUNT(%r14), %eax
    testl %eax, %eax
    jz .Lservice_fail
    shlq $4, %rax                        # * WE_SIZE
    leaq WR_EVENTS(%r14,%rax), %rax
    movq %rax, SERVICE_END(%r14)
    leaq WR_EVENTS(%r14), %r12
.Lservice_record:
    cmpl $EVENT_ATTACH, WE_BITS(%r12)
    jne .Lservice_fail
    movq $SYS_SHM_MAP, %rax
    movq WE_HANDLE(%r12), %rdi
    xorl %esi, %esi                      # least 0: no size check, address only
    syscall
    cmpq $ERRNO_PERM, %rax
    je .Lservice_refused
    cmpq $ERRNO_NODEV, %rax              # retired since the copy-out (#4729)
    je .Lservice_refused
    testq %rax, %rax
    jle .Lservice_fail
    incq %rbx                            # mapped
    jmp .Lservice_next
.Lservice_refused:
    addq $0x100, %rbx                    # dropped with its retired record
.Lservice_next:
    incq %r15
    addq $WE_SIZE, %r12
    cmpq SERVICE_END(%r14), %r12
    jb .Lservice_record
    cmpq %r13, %r15
    jb .Lservice_wait
    movq %r15, %rdi
    shlq $16, %rdi
    orq %rbx, %rdi
    movq $SYS_EXIT, %rax
    syscall
    ud2
.Lservice_fail:
    movl $0xFF, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Mode 8: attach, then attach again while holding the handle.
.Ldriver_stub_app:
    movq $SYS_NET_ATTACH, %rax
    syscall
    movl $1, %edi
    testq %rax, %rax
    js .Lapp_exit
    movq $SYS_NET_ATTACH, %rax
    syscall
    movl $2, %edi
    cmpq $ERRNO_EXIST, %rax
    jne .Lapp_exit
    xorl %edi, %edi
.Lapp_exit:
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Mode 9. r14 = a NetInfo buffer; r12 = the mapped link page; r15 = the
# step number reported if a check fails.
.Ldriver_stub_link:
    subq $32, %rsp
    movq %rsp, %r14
    movl $1, %r15d                       # 1: nothing published
    movq $SYS_NET_INFO, %rax
    movq %r14, %rdi
    syscall
    cmpq $ERRNO_NODEV, %rax
    jne .Llink_fail
    testq %r13, %r13
    jz .Llink_done
    movl $2, %r15d                       # 2: link_seq 0 is unpublished
    call .Llink_publish
    cmpq $ERRNO_AGAIN, %rax
    jne .Llink_fail
    movl $3, %r15d                       # 3: map the link page
    movq $SYS_SHM_MAP, %rax
    movq %r13, %rdi
    xorl %esi, %esi                      # least 0: no size check, address only
    syscall
    testq %rax, %rax
    jle .Llink_fail
    movq %rax, %r12
    movl $4, %r15d                       # 4: link_seq 1, a write in progress
    movq $1, LINK_SEQ_OFF(%r12)
    mfence
    call .Llink_publish
    cmpq $ERRNO_AGAIN, %rax
    jne .Llink_fail
    movabsq $LINK_MAC_WORD, %rax
    movq %rax, 0(%r12)
    movl $LINK_MTU, 8(%r12)
    mfence
    movq $2, LINK_SEQ_OFF(%r12)          # generation 2
    movl $5, %r15d                       # 5: no CAP_RIGHT_PUBLISH
    movq $SYS_NET_PUBLISH, %rax
    movabsq $LINK_H_PLAIN, %rdi
    syscall
    cmpq $ERRNO_PERM, %rax
    jne .Llink_fail
    movl $6, %r15d                       # 6: the publish
    call .Llink_publish
    testq %rax, %rax
    jne .Llink_fail
    movl $7, %r15d                       # 7: NetInfo copies the snapshot
    movq $0, 0(%r14)
    movq $0, 8(%r14)
    movq $SYS_NET_INFO, %rax
    movq %r14, %rdi
    syscall
    testq %rax, %rax
    jne .Llink_fail
    movabsq $LINK_MAC_WORD, %rax
    cmpq %rax, 0(%r14)
    jne .Llink_fail
    cmpl $LINK_MTU, 8(%r14)
    jne .Llink_fail
    movl $8, %r15d                       # 8: not the caller's memory
    movq $SYS_NET_INFO, %rax
    movabsq $KERNEL_ADDR, %rdi
    syscall
    cmpq $ERRNO_FAULT, %rax
    jne .Llink_fail
    movl $9, %r15d                       # 9: link_seq 3 over scribbled bytes
    movq $3, LINK_SEQ_OFF(%r12)
    mfence
    movq $0, 0(%r12)
    call .Llink_publish
    cmpq $ERRNO_AGAIN, %rax
    jne .Llink_fail
.Llink_done:
    xorl %r15d, %r15d
.Llink_fail:
    movl %r15d, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# NetPublish with the publish handle (r13). RAX = the result.
.Llink_publish:
    movq $SYS_NET_PUBLISH, %rax
    movq %r13, %rdi
    syscall
    ret

# Mode 15. r14 = a wait request, eight out slots and a NetAddr buffer at
# ADDR_BUF; r12 = the mapped address page; r15 = the step number reported
# if a check fails.
.Ldriver_stub_addr:
    subq $ADDR_FRAME, %rsp
    movq %rsp, %r14
    movl $1, %r15d                       # 1: nothing published
    call .Laddr_read
    cmpq $ERRNO_NODEV, %rax
    jne .Laddr_fail
    testq %r13, %r13
    jz .Laddr_done
    movl $2, %r15d                       # 2: seq 0 is unpublished
    call .Laddr_publish
    cmpq $ERRNO_AGAIN, %rax
    jne .Laddr_fail
    movl $3, %r15d                       # 3: map the address page
    movl $SYS_SHM_MAP, %eax
    movq %r13, %rdi
    xorl %esi, %esi                      # least 0: no size check, address only
    syscall
    testq %rax, %rax
    jle .Laddr_fail
    movq %rax, %r12
    movl $4, %r15d                       # 4: seq 1, a write in progress
    movq $1, ADDR_SEQ_OFF(%r12)
    mfence
    call .Laddr_publish
    cmpq $ERRNO_AGAIN, %rax
    jne .Laddr_fail
    # The cleared record: the page is fresh, so its bytes are already 0.
    mfence
    movq $2, ADDR_SEQ_OFF(%r12)          # generation 2, configured 0
    movl $5, %r15d                       # 5: the first publish
    call .Laddr_publish
    testq %rax, %rax
    jne .Laddr_fail
    movl $6, %r15d                       # 6: NetAddr copies the cleared record
    call .Laddr_read
    testq %rax, %rax
    jne .Laddr_fail
    cmpq $0, ADDR_BUF(%r14)
    jne .Laddr_fail
    cmpq $0, ADDR_BUF+8(%r14)            # netmask, counts and search_len
    jne .Laddr_fail
    cmpq $0, ADDR_BUF+NA_DNS(%r14)
    jne .Laddr_fail
    cmpq $0, ADDR_BUF+NA_NTP(%r14)
    jne .Laddr_fail
    cmpq $0, ADDR_BUF+NA_SEARCH(%r14)
    jne .Laddr_fail
    cmpq $2, ADDR_BUF+NA_GENERATION(%r14)
    jne .Laddr_fail
    cmpb $0, ADDR_BUF+NA_DNS6_COUNT(%r14)
    jne .Laddr_fail
    cmpq $0, ADDR_BUF+NA_ADDRESS6(%r14)
    jne .Laddr_fail
    cmpq $0, ADDR_BUF+NA_LINK_LOCAL6(%r14)
    jne .Laddr_fail
    cmpq $0, ADDR_BUF+NA_ROUTER6(%r14)
    jne .Laddr_fail
    cmpb $0, ADDR_BUF+NA_PREFIX6_LEN(%r14)
    jne .Laddr_fail
    movl $7, %r15d                      # 7: the attached app's record
    xorl %eax, %eax                      # no sources, out_count and _pad 0
    movq %rax, WR_SOURCES(%r14)
    movl %eax, WR_SOURCE_COUNT(%r14)
    movq %rax, WR_OUT_COUNT(%r14)
    movl $SERVICE_OUT_CAP, WR_OUT_CAP(%r14)
    leaq WR_EVENTS(%r14), %rax
    movq %rax, WR_OUT(%r14)
    movq $SHM_WAIT_LONG_MS, WR_DEADLINE(%r14)
    movl $SYS_SHM_WAIT, %eax
    movq %r14, %rdi
    syscall
    cmpq $2, %rax
    jne .Laddr_fail
    cmpl $1, WR_OUT_COUNT(%r14)
    jne .Laddr_fail
    cmpl $EVENT_ATTACH, WR_EVENTS+WE_BITS(%r14)
    jne .Laddr_fail
    movl $8, %r15d                       # 8: an exchange handle can't publish
    movl $SYS_NET_PUBLISH, %eax
    movq WR_EVENTS+WE_HANDLE(%r14), %rdi
    syscall
    cmpq $ERRNO_PERM, %rax
    jne .Laddr_fail
    movl $9, %r15d                       # 9: the lease, generation 4
    movq $3, ADDR_SEQ_OFF(%r12)
    mfence
    movl $ADDR_ADDR, ADDR_RECORD_OFF+0(%r12)
    movl $ADDR_GW, ADDR_RECORD_OFF+4(%r12)
    movl $ADDR_NETMASK, ADDR_RECORD_OFF+8(%r12)
    movb $2, ADDR_RECORD_OFF+NA_DNS_COUNT(%r12)
    movb $2, ADDR_RECORD_OFF+NA_NTP_COUNT(%r12)
    movb $1, ADDR_RECORD_OFF+NA_CONFIGURED(%r12)
    movb $3, ADDR_RECORD_OFF+NA_SEARCH_LEN(%r12)
    movb $1, ADDR_RECORD_OFF+NA_DNS6_COUNT(%r12)
    movabsq $ADDR_ADDRESS6_HI, %rax
    movq %rax, ADDR_RECORD_OFF+NA_ADDRESS6(%r12)
    movabsq $ADDR_ROUTER6_HI, %rax
    movq %rax, ADDR_RECORD_OFF+NA_ROUTER6(%r12)
    movb $ADDR_PREFIX6_LEN, ADDR_RECORD_OFF+NA_PREFIX6_LEN(%r12)
    movl $ADDR_DNS1, ADDR_RECORD_OFF+NA_DNS+0(%r12)
    movl $ADDR_DNS2, ADDR_RECORD_OFF+NA_DNS+4(%r12)
    movl $ADDR_NTP1, ADDR_RECORD_OFF+NA_NTP+0(%r12)
    movl $ADDR_NTP2, ADDR_RECORD_OFF+NA_NTP+4(%r12)
    movb $1, ADDR_RECORD_OFF+NA_SEARCH+0(%r12)
    movb $0x61, ADDR_RECORD_OFF+NA_SEARCH+1(%r12)
    movb $0, ADDR_RECORD_OFF+NA_SEARCH+2(%r12)
    mfence
    movq $4, ADDR_SEQ_OFF(%r12)
    call .Laddr_publish
    testq %rax, %rax
    jne .Laddr_fail
    movl $10, %r15d                      # 10: NetAddr copies the lease
    call .Laddr_read
    testq %rax, %rax
    jne .Laddr_fail
    movabsq $ADDR_LEASE_LO, %rax
    cmpq %rax, ADDR_BUF(%r14)
    jne .Laddr_fail
    movabsq $ADDR_LEASE_NM, %rax
    cmpq %rax, ADDR_BUF+8(%r14)
    jne .Laddr_fail
    movabsq $ADDR_DNS_PAIR, %rax
    cmpq %rax, ADDR_BUF+NA_DNS(%r14)
    jne .Laddr_fail
    movabsq $ADDR_NTP_PAIR, %rax
    cmpq %rax, ADDR_BUF+NA_NTP(%r14)
    jne .Laddr_fail
    movl ADDR_BUF+NA_SEARCH(%r14), %eax
    cmpl $0x006101, %eax
    jne .Laddr_fail
    cmpq $4, ADDR_BUF+NA_GENERATION(%r14)
    jne .Laddr_fail
    cmpb $1, ADDR_BUF+NA_DNS6_COUNT(%r14)
    jne .Laddr_fail
    movabsq $ADDR_ADDRESS6_HI, %rax
    cmpq %rax, ADDR_BUF+NA_ADDRESS6(%r14)
    jne .Laddr_fail
    cmpq $0, ADDR_BUF+NA_LINK_LOCAL6(%r14)
    jne .Laddr_fail
    movabsq $ADDR_ROUTER6_HI, %rax
    cmpq %rax, ADDR_BUF+NA_ROUTER6(%r14)
    jne .Laddr_fail
    cmpb $ADDR_PREFIX6_LEN, ADDR_BUF+NA_PREFIX6_LEN(%r14)
    jne .Laddr_fail
    movl $11, %r15d                      # 11: not the caller's memory
    movl $SYS_NET_ADDR, %eax
    movabsq $KERNEL_ADDR, %rdi
    syscall
    cmpq $ERRNO_FAULT, %rax
    jne .Laddr_fail
    xorl %eax, %eax
    movq (%rax), %rax                    # the service faults: never returns
    ud2
.Laddr_done:
    xorl %r15d, %r15d
.Laddr_fail:
    movl %r15d, %edi
    movl $SYS_EXIT, %eax
    syscall
    ud2

# NetPublish with the address handle (r13). RAX = the result.
.Laddr_publish:
    movl $SYS_NET_PUBLISH, %eax
    movq %r13, %rdi
    syscall
    ret

# NetAddr into the buffer, first filled with 0xEE bytes so a field the copy
# skips shows. RAX = the result.
.Laddr_read:
    movabsq $0xEEEEEEEEEEEEEEEE, %rax
    leaq ADDR_BUF(%r14), %rdi
    movl $ADDR_SIZE_QWORDS, %ecx
1:
    movq %rax, (%rdi)
    addq $8, %rdi
    decl %ecx
    jnz 1b
    movl $SYS_NET_ADDR, %eax
    leaq ADDR_BUF(%r14), %rdi
    syscall
    ret

.size driver_stub_start, . - driver_stub_start

# Modes 10-14. r14 = a WaitRequest, its two out slots and one WaitSource on
# the user stack; rbp = the address RETIRE_H is mapped at; rbx = the bits
# the waits have returned on RETIRE_H (an ATTACH record adds EVENT_ATTACH
# and leaves its handle in r13); r15 = the step reported if a check fails.
.Ldriver_stub_retire:
    subq $RETIRE_FRAME, %rsp
    movq %rsp, %r14
    xorl %ebx, %ebx
    movl $1, %r15d                       # 1: map the object
    movq $SYS_SHM_MAP, %rax
    movabsq $RETIRE_H, %rdi
    xorl %esi, %esi                      # least 0: no size check, address only
    syscall
    testq %rax, %rax
    jle .Lretire_fail
    movq %rax, %rbp
    cmpq $DRIVER_STUB_EXITER, %r12
    je .Lretire_exiter
    cmpq $DRIVER_STUB_HUNG, %r12
    je .Lretire_hung
    cmpq $DRIVER_STUB_REPLACED, %r12
    je .Lretire_replaced
    cmpq $DRIVER_STUB_FRESH, %r12
    je .Lretire_fresh
    cmpq $DRIVER_STUB_RING_RX, %r12
    jae .Lring

    # Mode 10: the kernel bit and DATA, and nothing else
    movl $2, %r15d
.Lsurvivor_wait:
    call .Lretire_wait
    cmpq $2, %rax
    jne .Lretire_fail
    movq %r13, %rax
    orq $EVENT_DATA, %rax
    movq %rbx, %rcx
    andq %rax, %rcx
    cmpq %rax, %rcx
    jne .Lsurvivor_wait
    movl $3, %r15d
    notq %rax
    testq %rax, %rbx
    jnz .Lretire_fail
    movl $4, %r15d                       # 4: the exited peer's store is there
    movabsq $RETIRE_MARKER, %rax
    cmpq %rax, (%rbp)
    jne .Lretire_fail
    movl $5, %r15d                       # 5: detach
    movq $SYS_CAP_REVOKE, %rax
    movabsq $RETIRE_H, %rdi
    syscall
    testq %rax, %rax
    jnz .Lretire_fail
    movl $6, %r15d                       # 6: the handle is gone
    movq $SYS_SHM_MAP, %rax
    movabsq $RETIRE_H, %rdi
    xorl %esi, %esi                      # least 0: no size check, address only
    syscall
    cmpq $ERRNO_PERM, %rax
    jne .Lretire_fail
    jmp .Lretire_pass

.Lretire_exiter:
    movabsq $RETIRE_MARKER, %rax
    movq %rax, (%rbp)
    jmp .Lretire_pass

.Lretire_hung:
    movl $2, %r15d
    call .Lretire_wait
    cmpq $2, %rax
    jne .Lretire_fail
    testq $EVENT_PEER_CLOSE, %rbx
    jz .Lretire_fail
.Lhung_spin:                             # never detaches
    movq (%rbp), %rax
    pause
    jmp .Lhung_spin

.Lretire_replaced:
    movl $2, %r15d
    xorl %r13d, %r13d
.Lreplaced_wait:
    call .Lretire_wait
    cmpq $2, %rax
    jne .Lretire_fail
    movq %rbx, %rax
    andq $(EVENT_PEER_CLOSE | EVENT_ATTACH), %rax
    cmpq $(EVENT_PEER_CLOSE | EVENT_ATTACH), %rax
    jne .Lreplaced_wait
    movl $3, %r15d                       # 3: a new handle
    testq %r13, %r13
    jz .Lretire_fail
    movabsq $RETIRE_H, %rax
    cmpq %rax, %r13
    je .Lretire_fail
    movl $4, %r15d                       # 4: detach from the retired object
    movq $SYS_CAP_REVOKE, %rax
    movabsq $RETIRE_H, %rdi
    syscall
    testq %rax, %rax
    jnz .Lretire_fail
    movl $5, %r15d                       # 5: map the new one at a new address
    movq $SYS_SHM_MAP, %rax
    movq %r13, %rdi
    xorl %esi, %esi                      # least 0: no size check, address only
    syscall
    cmpq %rbp, %rax
    jle .Lretire_fail
    movabsq $RETIRE_MARKER2, %rcx
    movq %rcx, (%rax)
    movl $6, %r15d                       # 6: publish on it
    movq $SYS_SHM_NOTIFY, %rax
    movq %r13, %rdi
    movq $EVENT_DATA, %rsi
    syscall
    testq %rax, %rax
    jnz .Lretire_fail
    jmp .Lretire_pass

.Lretire_fresh:
    movabsq $DRV_RING_BASE, %rax         # 1: the kernel's mapping
    cmpq %rax, %rbp
    jne .Lretire_fail
    movl $2, %r15d
.Lfresh_wait:
    call .Lretire_wait
    cmpq $2, %rax
    jne .Lretire_fail
    testq $EVENT_DATA, %rbx
    jz .Lfresh_wait
    movl $3, %r15d                       # 3: DATA, and the driver's exit at most
    testq $~(EVENT_DATA | EVENT_PEER_CLOSE), %rbx
    jnz .Lretire_fail
    movl $4, %r15d
    movabsq $RETIRE_MARKER2, %rax
    cmpq %rax, (%rbp)
    jne .Lretire_fail
.Lretire_pass:
    xorl %r15d, %r15d
.Lretire_fail:
    movl %r15d, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Modes 30-32: rbp = the frame region.
.Lring:
    movl $2, %r15d
    cmpq $DRIVER_STUB_RING_TX, %r12
    je .Lring_tx
    movl $RING_OVERFULL, %eax
    cmpq $DRIVER_STUB_RING_OVERFULL, %r12
    je .Lring_publish
    # Mode 30: slot 0 good, slot 1 at arena_off 0 (bad), slot 2 good
    movq $RING_FRAME_LEN, RING_RX_DESC(%rbp)          # length; flags 0
    movq $RING_FRAME_LEN, RING_RX_DESC+16(%rbp)
    movq $RING_FRAME_LEN, RING_RX_DESC+32(%rbp)
    movl $4096, RING_RX_DESC+40(%rbp)                 # slot 2's arena_off
    movabsq $RING_MARKER, %rax
    movq %rax, RING_RX_ARENA(%rbp)
    incq %rax
    movq %rax, RING_RX_ARENA+4096(%rbp)
    movl $3, %eax
.Lring_publish:
    xchgq %rax, (%rbp)                   # RX write_idx, a seq_cst store
    movq $SYS_SHM_NOTIFY, %rax
    movabsq $RETIRE_H, %rdi
    movl $EVENT_DATA, %esi
    syscall
    testq %rax, %rax
    jnz .Lretire_fail
    movl $3, %r15d
    call .Lretire_wait
    cmpq $2, %rax
    jne .Lretire_fail
    jmp .Lretire_pass

# Mode 32: r12 = the private TX read_idx, r13 = the frames to take.
.Lring_tx:
    xorl %r12d, %r12d
.Lring_tx_load:
    movq RING_TX_CTRL(%rbp), %rcx        # pid 1's write_idx
.Lring_tx_slot:
    cmpq %rcx, %r12
    jae .Lring_tx_wait
    movl $4, %r15d
    movzbl %r12b, %eax                   # the slot, seq & 255
    movq %rax, %rdx
    shlq $4, %rdx                        # its FrameDesc
    shlq $11, %rax                       # its arena offset
    cmpl $RING_FRAME_LEN, RING_TX_DESC(%rbp,%rdx)
    jne .Lretire_fail
    cmpl $0, RING_TX_DESC+4(%rbp,%rdx)
    jne .Lretire_fail
    cmpl %eax, RING_TX_DESC+8(%rbp,%rdx)
    jne .Lretire_fail
    cmpb %r12b, RING_TX_ARENA(%rbp,%rax)
    jne .Lretire_fail
    incq %r12
    movq %r12, RING_TX_CTRL+0x40(%rbp)   # read_idx
    cmpq %r13, %r12
    jb .Lring_tx_slot
    jmp .Lretire_pass
.Lring_tx_wait:
    movl $5, %r15d
    call .Lretire_wait
    cmpq $2, %rax
    jne .Lretire_fail
    jmp .Lring_tx_load

# One ShmWait listing RETIRE_H for DATA; rax = its return. On 2, each
# record's bits go into rbx (an ATTACH record's handle into r13; a record
# for another handle adds RETIRE_STRAY).
.Lretire_wait:
    leaq WR_SOURCE(%r14), %rax
    movq %rax, WR_SOURCES(%r14)
    movl $1, WR_SOURCE_COUNT(%r14)
    movl $2, WR_OUT_CAP(%r14)
    leaq WR_EVENTS(%r14), %rax
    movq %rax, WR_OUT(%r14)
    movq $SHM_WAIT_LONG_MS, WR_DEADLINE(%r14)
    movl $0, WR_OUT_COUNT(%r14)
    movl $0, WR_PAD(%r14)
    movabsq $RETIRE_H, %rax
    movq %rax, WR_SOURCE+WS_HANDLE(%r14)
    movl $EVENT_DATA, WR_SOURCE+WS_MASK(%r14)
    movl $0, WR_SOURCE+WS_PAD(%r14)
    movq $SYS_SHM_WAIT, %rax
    movq %r14, %rdi
    syscall
    cmpq $2, %rax
    jne .Lretire_wait_done
    leaq WR_EVENTS(%r14), %rcx
    movl WR_OUT_COUNT(%r14), %edx
.Lretire_record:
    testl %edx, %edx
    jz .Lretire_wait_done
    movl WE_BITS(%rcx), %esi
    movabsq $RETIRE_H, %rdi
    cmpq %rdi, WE_HANDLE(%rcx)
    je .Lretire_bits
    cmpl $EVENT_ATTACH, %esi
    jne .Lretire_stray
    movq WE_HANDLE(%rcx), %r13
    jmp .Lretire_bits
.Lretire_stray:
    movl $RETIRE_STRAY, %esi
.Lretire_bits:
    orq %rsi, %rbx
    addq $WE_SIZE, %rcx
    decl %edx
    jmp .Lretire_record
.Lretire_wait_done:
    ret

# Modes 40-43. r14 = the DmaAlloc, on the user stack; r15 = the failing
# step; r13 = the IRQ handle.
.Ldriver_stub_quiesce:
    subq $16, %rsp
    movq %rsp, %r14
    cmpq $DRIVER_STUB_QUIESCE, %r12
    jne .Lquiesce_dma
    movl $1, %r15d                       # 1: map the frame object, store
    movq $SYS_SHM_MAP, %rax
    movabsq $RETIRE_H, %rdi
    xorl %esi, %esi                      # least 0: no size check, address only
    syscall
    testq %rax, %rax
    jle .Lquiesce_fail
    movabsq $RETIRE_MARKER, %rcx
    movq %rcx, (%rax)
.Lquiesce_dma:
    movl $2, %r15d                       # 2: a run at the window base
    movq %r13, %rdi
    movl $DMA_TEST_SIZE, %esi
    movq %r14, %rdx
    call .Ldma_call
    movabsq $DRV_DMA_BASE, %rcx
    cmpq %rcx, %rax
    jne .Lquiesce_fail
    movq $-1, (%rax)
    cmpq $DRIVER_STUB_QUIESCE_TRUSTED, %r12
    je .Lquiesce_trusted
    cmpq $DRIVER_STUB_QUIESCE_REVOKE, %r12
    jne .Lquiesce_pass
    movl $3, %r15d                       # 3: let go of the device
    movq $SYS_CAP_REVOKE, %rax
    movq %r13, %rdi
    syscall
    testq %rax, %rax
    jnz .Lquiesce_fail
    movl $4, %r15d                       # 4: the handle is gone
    movq $SYS_DRV_DMA_FREE, %rax
    movq %r13, %rdi
    movabsq $DRV_DMA_BASE, %rsi
    movl $DMA_TEST_SIZE, %edx
    syscall
    cmpq $ERRNO_PERM, %rax
    jne .Lquiesce_fail
.Lquiesce_pass:
    xorl %r15d, %r15d
    jmp .Lquiesce_fail
.Lquiesce_trusted:
    movl $3, %r15d                       # 3: a trusted run is not freed live
    movq $SYS_DRV_DMA_FREE, %rax
    movq %r13, %rdi
    movabsq $DRV_DMA_BASE, %rsi
    movl $DMA_TEST_SIZE, %edx
    syscall
    cmpq $ERRNO_BUSY, %rax
    jne .Lquiesce_fail
    movl $4, %r15d                       # 4: and stays mapped
    movabsq $DRV_DMA_BASE, %rcx
    movq $-2, (%rcx)
    xorl %r15d, %r15d
.Lquiesce_fail:
    movl %r15d, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Mode 52. rbx is the register the paranoid stubs keep their GS note in, rax
# one the handler may use freely.
.Ldriver_stub_event_trap:
    movl $0x7571, %ebx
    movl $0x1757, %eax
    movl $1, %edi
    int $2
    int $18
    cmpq $0x7571, %rbx
    jne .Ldriver_stub_event_exit
    cmpq $0x1757, %rax
    jne .Ldriver_stub_event_exit
    xorl %edi, %edi
.Ldriver_stub_event_exit:
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Mode 60. One VmCreate; the exit status is its errno negated (1 for Perm),
# or 0xFF when it made a VM.
.Ldriver_stub_vm_create:
    movq $SYS_VM_CREATE, %rax
    syscall
    testq %rax, %rax
    js .Ldriver_stub_vm_refused
    movl $0xFF, %edi
    jmp .Ldriver_stub_vm_exit
.Ldriver_stub_vm_refused:
    xorl %edi, %edi
    subq %rax, %rdi
.Ldriver_stub_vm_exit:
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Mode 61. VmCreate until one is refused, at most 16 tries, then exit
# holding every VM it made: the status is the refusal's errno negated,
# shifted left 8, or'd with how many it made.
.Ldriver_stub_vm_hold:
    xorl %r14d, %r14d
.Ldriver_stub_vm_hold_next:
    movq $SYS_VM_CREATE, %rax
    syscall
    testq %rax, %rax
    js .Ldriver_stub_vm_hold_done
    incq %r14
    cmpq $16, %r14
    jb .Ldriver_stub_vm_hold_next
    xorl %eax, %eax
.Ldriver_stub_vm_hold_done:
    xorl %edi, %edi
    subq %rax, %rdi
    shlq $8, %rdi
    orq %r14, %rdi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Modes 50-51. r14 = the spin deadline (0 in mode 51, which traps instead);
# r8 = P, r9 = P+1, the values the process leaves in xmm0 and xmm2; r15 = the
# lane that differed. P = the pid repeated in every byte plus 0x56170000, so
# two concurrent processes load distinct values the kernel can tell apart.
.Ldriver_stub_simd_spin:
    movq %r13, %r14
    jmp .Lsimd_setup
.Ldriver_stub_simd_trap:
    xorl %r14d, %r14d
.Lsimd_setup:
    movq $SYS_GETPID, %rax
    syscall
    movq %rax, %r8
    movl $7, %ecx
1:
    shlq $8, %r8
    orq %rax, %r8
    decl %ecx
    jnz 1b
    movabsq $0x56170000, %rax
    addq %rax, %r8                   # P
    movq %r8, %r9
    incq %r9                         # P+1
    movq %r8, %xmm0                  # MOVQ clears xmm0's upper half
    movq %r9, %xmm2
    testq %r14, %r14
    jz .Lsimd_trap
    rdtsc
    shlq $32, %rdx
    orq %rdx, %rax
    addq %rax, %r14                  # the deadline: now + arg1 cycles
.Lsimd_spin:
    pause
    rdtsc
    shlq $32, %rdx
    orq %rdx, %rax
    cmpq %r14, %rax
    jb .Lsimd_spin
    jmp .Lsimd_check
.Lsimd_trap:
    int3                             # RIP resumes after it
.Lsimd_check:
    movl $1, %r15d                   # 1: xmm0 low
    movq %xmm0, %rax
    cmpq %r8, %rax
    jne .Lsimd_fail
    movl $2, %r15d                   # 2: xmm2 low
    movq %xmm2, %rax
    cmpq %r9, %rax
    jne .Lsimd_fail
    xorl %r15d, %r15d
.Lsimd_fail:
    movl %r15d, %edi
    movq $SYS_EXIT, %rax
    syscall
    ud2

# Mode 33, last in the image so it lies past its first page (postinit.ritz
# spawn-pages checks the offset): report as mode 0 does.
.global driver_stub_tail
driver_stub_tail:
    jmp .Ldriver_stub_report

.global driver_stub_end
driver_stub_end:
