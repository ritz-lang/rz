# A real GPU for Prism under QEMU

Prism draws on the CPU today. The cube in [VULKAN.md](VULKAN.md) runs on
Ritz's software device, and on Harland the compositor blits to the GOP
framebuffer or to a virtio-gpu 2D resource (`src/backend/virtio_gpu.ritz`).
This note covers the next step: Vulkan shaders on a real GPU while Harland
runs under QEMU. It records what the two KVM hosts can do, the path we
chose, what Harland needs for it, and the cards that follow.

The evidence below was probed on 2026-12-05. Re-run the commands before
relying on a version number.

## Verdict

| Path | huburght | bangerang |
|---|---|---|
| virtio-gpu **Venus** (Vulkan forwarded to the host) | no: no host GPU Vulkan driver, no render node, no udmabuf, no render server | **yes**: a Linux guest runs `vulkaninfo` and `vkcube` through Venus on ANV, and on NVIDIA with fence feedback off |
| virtio-gpu-gl **virgl** (OpenGL only) | software only: EGL falls back to llvmpipe | yes (NVIDIA EGL on `renderD129`) |
| **VFIO** passthrough | no: the GPU belongs to Windows; WSL2 has no IOMMU groups | possible on paper (the RTX is in its own group with its audio function), not worth it: see below |

**Chosen path: Venus on bangerang.** Harland gets one guest driver, a Venus
protocol encoder written in Ritz over the virtio-gpu 3D and blob commands.
That driver works on whatever Vulkan GPU the host has (Intel ANV, NVIDIA,
AMD RADV, or lavapipe in CI), and it renders the SPIR-V Prism already ships.

A Linux guest on bangerang has run `vulkaninfo` and `vkcube` under Venus
(see "Venus Linux-guest smoke" below). On ANV it works with Mesa's defaults.
On NVIDIA the guest never sees fence feedback, so a Ritz driver must not
wait on it there.

## huburght

huburght is a WSL2 VM on a Windows host. The only "GPU" Linux sees is
Microsoft's paravirtual dxgkrnl device. Behind it is an NVIDIA GTX 970.
(`projects/harland/docs/hardware/asrock-x99m-extreme4` lists the X99 with a
GTX 1070, and the VULKAN.md table calls the X99 "via WSL". Either huburght is
not the X99, or the card was swapped. Settle that before trusting either
table.)

```
$ uname -r                       6.6.87.2-microsoft-standard-WSL2 (Ubuntu 25.10, 12 cores, 47 GiB)
$ lspci -nnk | grep -A1 -E '3D|VGA'
41f3:00:00.0 3D controller [0302]: Microsoft Corporation Basic Render Driver [1414:008e]
        Kernel driver in use: dxgkrnl
$ /usr/lib/wsl/lib/nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv
NVIDIA GeForce GTX 970, 560.94, 4096 MiB
$ qemu-system-x86_64 --version
QEMU emulator version 10.1.0 (Debian 1:10.1.0+ds-5ubuntu2.7)
$ ls /dev/dri /dev/udmabuf       neither exists; /dev/dxg and /dev/kvm do
$ /proc/config.gz                CONFIG_UDMABUF is not set; CONFIG_DRM_VIRTIO_GPU is not set
$ ls /sys/kernel/iommu_groups    empty
```

Mesa is 25.2.8 and virglrenderer is 1.1.0. `virgl_render_server` is not
installed: it ships in `virgl-server`, which is a candidate here but not
installed. QEMU's `virtio-gpu-gl-pci` has `venus`, `blob`, `hostmem` and
`max_hostmem`. It has no DRM native-context option, and QEMU is built without
rutabaga, so gfxstream is out as well.

`vulkaninfo` is not installed. A ctypes probe through `libvulkan.so.1` finds
one device:

```
llvmpipe (LLVM 20.1.8, 256 bits) vendor=0x10005 type=CPU api=1.4.318
  VK_KHR_external_memory_fd yes   VK_EXT_external_memory_dma_buf yes
  VK_EXT_image_drm_format_modifier NO   VK_EXT_queue_family_foreign yes
  VK_KHR_external_semaphore_fd NO   VK_KHR_external_fence_fd NO
```

Mesa's `dzn` (Vulkan on D3D12) is not built into Ubuntu's
`mesa-vulkan-drivers`, so the GTX 970 has no Vulkan driver inside WSL.

Paused QEMU (`-S`, 128M, no guest disk), killed after a few seconds:

| `-display` / `-device` | Result |
|---|---|
| `egl-headless` + `virtio-gpu-gl-pci` | `egl: no drm render node available` |
| `egl-headless,rendernode=/dev/dxg` + `virtio-gpu-gl-pci,blob=on,hostmem=256M,venus=on` | starts, but the process maps `libLLVM` and not `libd3d12`: llvmpipe |
| the same, with `GALLIUM_DRIVER=d3d12` | `egl: EGL_MESA_image_dma_buf_export not supported` |
| `none` + `virtio-gpu-pci,blob=on` | `need rutabaga or udmabuf for blob resources` |

huburght is still useful for the CPU end of the work. The host tests drive
the wire through `virtio_gpu_mock.ritz` and need no GPU. Venus on lavapipe
is a possible CI target once a host has the render server. The
drm-format-modifier gap above makes that a guess until it is tried.

## bangerang

A ThinkPad P16 Gen 2 (i7-13850HX, 28 threads, 61 GiB) on Ubuntu 26.04,
kernel 7.0.0-44. huburght's key is not authorised there, so the
`adele-bangerang` room ran the probe read-only and sent the output back.

```
$ lspci -nnk
00:02.0 VGA [0300]: Intel Raptor Lake-S UHD Graphics [8086:a788]          driver i915
01:00.0 VGA [0300]: NVIDIA AD104GLM [RTX 3500 Ada Generation Laptop GPU] [10de:27bb]  driver nvidia
$ ls /dev/dri /dev/udmabuf       card1 card2 renderD128 renderD129, /dev/udmabuf (CONFIG_UDMABUF=y)
$ qemu-system-x86_64 --version
QEMU emulator version 10.2.1 (Debian 1:10.2.1+ds-1ubuntu3.1)
$ vulkaninfo --summary
GPU0  Intel(R) Graphics (RPL-S)                  INTEGRATED  Mesa 26.0.3 (ANV)   api 1.4.335
GPU1  NVIDIA RTX 3500 Ada Generation Laptop GPU  DISCRETE    NVIDIA 580.178.04   api 1.4.312
GPU2  llvmpipe (LLVM 21.1.8, 256 bits)           CPU         Mesa 26.0.3         api 1.4.335
```

Packages: `libvirglrenderer1` 1.2.0, `virgl-server` 1.2.0 (with
`/usr/libexec/virgl_render_server`), `qemu-system-modules-opengl` 10.2.1,
`nvidia-driver-580-open`, `mesa-vulkan-drivers` 26.0.3. The guest-side ICD
`virtio_icd.json` (Mesa's Venus driver) ships on both hosts.

The paused QEMU (`-display egl-headless`) stays up with both
`virtio-gpu-gl-pci` and `virtio-gpu-gl-pci,blob=on,hostmem=256M,venus=on`.
It opens `/dev/dri/renderD129` and maps `libEGL_nvidia`, `libvirglrenderer`
1.10.0 and `libvulkan`. The only warning is QEMU's usual `svm` CPUID notice.

Kernel 7.0 is past 6.13. Before 6.13, KVM could not map host GPU memory
that has no `struct page` (non-refcounted `VM_PFNMAP` pages) into a guest.
Venus needs that to map host-visible `VkDeviceMemory` through the hostmem
BAR, and NVIDIA's memory is the case that used to fail.

### VFIO on bangerang

The IOMMU is on (23 groups, with no `intel_iommu=` on the command line).
The RTX sits in group 13 with only its HDA function `01:00.1`. The iGPU is
alone in group 0. Passthrough is still the wrong path:

- both GPUs are in use by the host (`i915` and `nvidia_drm` hold them); a
  passthrough means unbinding one, which is a host config change on a
  shared gate machine;
- Harland would then need a native driver for that exact GPU. For the RTX
  that means NVIDIA's GSP firmware interface. For the iGPU it means an
  i915/Xe-class driver. Each is a project the size of Harland's whole
  display stack, and it ties Prism to one laptop;
- laptop dGPUs bring vBIOS and reset problems, and Raptor Lake has no GVT-g;
  SR-IOV on the iGPU needs an out-of-tree i915.

Venus gives the same shader hardware through one stable, documented
protocol, and it works under any QEMU host with a Vulkan driver.

### What the Venus device exposes

`harland/docs/VENUS_FEATURES.md` has the Venus device's version,
extensions, features and limits on both GPUs, checked against what DXVK and
VKD3D-Proton need (`MODE=features tools/venus_linux_smoke.sh`, then
`tools/venus_gaps.py`). It also has the NVIDIA readback finding below in
detail: only the uncached host-visible memory type reads GPU writes stale.

### Venus Linux-guest smoke

`tools/venus_linux_smoke.sh` reproduces this. It boots bangerang's own
kernel (7.0.0-48) under QEMU 10.2.1 with a busybox initramfs. The guest
mounts the host's `/usr` and `/etc` read-only over virtio-9p and runs the
host's Mesa 26.0.3 Venus ICD (`virtio_icd.json`), `vulkaninfo` and `vkcube`
in a chroot. vkcube presents through XCB to an Xorg (modesetting, glamor on
virgl) on the guest's virtio-gpu. Each host driver gets one boot, pinned by
`rendernode` and `VK_LOADER_DRIVERS_SELECT` (which reaches
`virgl_render_server`):

```
qemu-system-x86_64 -machine q35,accel=kvm -cpu host -smp 4 -m 2G \
  -display egl-headless,rendernode=/dev/dri/renderD128 \
  -device virtio-gpu-gl-pci,blob=on,hostmem=1G,venus=on ...
```

The guest's driver sees the device ready for Venus:

```
[drm] Host memory window: 0xfff80000000 +0x40000000
[drm] features: +virgl +edid +resource_blob +host_visible
[drm] features: +context_init
[drm] cap set 0: id 1, max-version 1, max-size 308      virgl
[drm] cap set 1: id 2, max-version 2, max-size 1408     virgl2
[drm] cap set 2: id 4, max-version 0, max-size 160      venus
```

Results, 2026-12-19, NVIDIA driver 580.196.07:

| Host driver | `vulkaninfo --summary` (guest) | `vkcube --c 300` | with `VN_PERF=no_fence_feedback` |
|---|---|---|---|
| ANV, `renderD128` | `Virtio-GPU Venus (Intel(R) Graphics (RPL-S))`, `DRIVER_ID_MESA_VENUS`, api 1.4.307, conformance 1.4.0.0 | passes, 8.1 s, the textured cube on screen | passes, 8.1 s |
| NVIDIA, `renderD129` | `Virtio-GPU Venus (NVIDIA RTX 3500 Ada Generation Laptop GPU)`, `DRIVER_ID_MESA_VENUS`, api 1.4.307 | **hangs** before its first present; killed at the timeout | passes, 4.5 s, the textured cube on screen |

QEMU's peak RSS was 0.75 GB for a 2G guest with the 1G hostmem window. The
whole two-boot run takes about 85 s.

**NVIDIA and fence feedback.** Venus normally reports a fence's completion
by having the host GPU write a value into a feedback buffer. That buffer is
host-visible `VkDeviceMemory`, mapped into the guest through the hostmem
BAR, and the guest polls it. Under NVIDIA the guest never sees the write.
The vkcube thread sleeps in Venus's poll back-off (`hrtimer_nanosleep`, no
CPU time) and its window never maps. The host render server is alive and
idle. `VN_PERF=no_fence_feedback` alone fixes it; turning off semaphore,
event or query feedback alone does not. With fence feedback off, Venus
waits on fences with a round trip to the host. Guest-to-host traffic
through host-visible memory works on NVIDIA: the ring, uniform uploads and
the cube itself. The fault is in reading back, through the BAR, a value the
NVIDIA GPU wrote. The likely cause is a stale or wrongly cached guest
mapping of NVIDIA's `VM_PFNMAP` memory, not the Venus protocol. It was not
traced further.

For Harland's driver (#5823, #5824) this means: wait on fences with the
virtio-gpu fence (`VIRTIO_GPU_FLAG_FENCE` on the context's `ring_idx`) or
with a host round trip such as `vkWaitForFences`. Never by polling
GPU-written host-visible memory. Feedback-style polling is an ANV-only
optimisation until the NVIDIA mapping is understood.

**memfd RAM, re-checked.** With `-object memory-backend-memfd,...,share=on
-machine memory-backend=mem`, QEMU 10.2.1+ds-1ubuntu3.1 still segfaults.
vkcube drew its frames, then QEMU crashed as vkcube exited ("The gate",
below). The smoke runs without memfd RAM.

## What Harland needs

### The device: virtio-gpu with 3D and blob

The eight 2D commands live in `harland/virtio_abi/src/gpu.ritz`
(`virtio_abi.gpu`), which Prism's driver and its mock device share with
Harland's kernel driver (`kernel/src/drivers/virtio/gpu.ritz`). That driver
probes the device, negotiates the features below (recording what the
device offers), sets up the control and cursor queues, records the
shared-memory capability, and shows scanout 0's frame with
`TRANSFER_TO_HOST_2D` and `RESOURCE_FLUSH`: the damaged rectangle when the
display's owner presents (`FbPresent`, `fb_present` in
`ritzlib/frame.ritz`; the session presents after each paint), the whole
frame on a 30 Hz tick until it first does. Venus adds:

| Piece | What it is (virtio 1.2 §5.7, plus Linux's `virtio_gpu.h` for blob and context-init) |
|---|---|
| Feature bits | `VIRTIO_GPU_F_VIRGL` (0), `F_RESOURCE_BLOB` (3), `F_CONTEXT_INIT` (4); `F_EDID` (1) is optional |
| Shared memory region | the virtio PCI capability type 8 (`VIRTIO_PCI_CAP_SHARED_MEMORY_CFG`), shmid 1 "host visible". `common.ritz` records it (`vio_shm_region`) but maps nothing; this BAR is where host `VkDeviceMemory` and the Venus ring get mapped |
| Capsets | `GET_CAPSET_INFO` 0x0108, `GET_CAPSET` 0x0109; find capset id 4 (`VIRTIO_GPU_CAPSET_VENUS`) and read its wire-format and protocol version |
| Contexts | `CTX_CREATE` 0x0200 with the capset id in `context_init`, `CTX_DESTROY` 0x0201, `CTX_ATTACH_RESOURCE` 0x0202, `CTX_DETACH_RESOURCE` 0x0203 |
| Submission | `SUBMIT_3D` 0x0207: an opaque command stream for the context. For Venus it carries the ring setup and the commands that bypass the ring |
| Blobs | `RESOURCE_CREATE_BLOB` 0x010c (mem `HOST3D` 2, flags `USE_MAPPABLE`), `RESOURCE_MAP_BLOB` 0x0208 (returns an offset into the shared region), `RESOURCE_UNMAP_BLOB` 0x0209, `SET_SCANOUT_BLOB` 0x010d for presenting a guest-memory blob, `RESOURCE_ASSIGN_UUID` 0x010b if images are shared across contexts |
| Fences | `VIRTIO_GPU_FLAG_FENCE` with a `fence_id`, plus `FLAG_INFO_RING_IDX` and the header's `ring_idx` (byte 20), completed through the used ring |

The 24-byte header already in the wire module is right. Its `ctx_id`,
`ring_idx` and `fence_id` fields just go unused today. The 3D commands
`RESOURCE_CREATE_3D` and `TRANSFER_*_3D` belong to virgl. Venus does not
need them.

The scanout belongs to `prismd`, as in
[ARCHITECTURE_V2.md](ARCHITECTURE_V2.md). A session program gets the GPU
at runtime, not at spawn: the session process holds the login's GPU
without CAP_RIGHT_INHERIT, so nothing it starts inherits it, and a program
sends `gpu` on its session-control line (`api/gpu_access.ritz`). The
session grants it a copy holding WRITE alone when the app registry lists
`gpu` in the app's `caps` field, and answers `Refused` with the reason
(`NotPermitted`, `NoGpu`, `GrantFailed`, `NotStarted`) otherwise
(`broker/session.ritz`, `protocol/control.ritz`). test_prism_boot.sh's
`gpu` stage shows both on a virtio-gpu with `/bin/gpu-probe`. A program
in a terminal pane holds no line of its own: it prints `gpu <its pid>` as
a session-control OSC, prismterm relays it, and types the session's answer
back into the pane as `ESC ] 5466 ; gpu ; <pid> ; granted <handle>` or
`refused <why>` (`term/request_osc.ritz`, `request_gpu_in_pane`). Whoever
waits for an answer skips one that names another pid: it is late, and its
handle is in that process's table. The session
grants it when the pid descends from that terminal and the terminal's
registry entry lists `gpu`; the built-in `prismterm` entry does.
`vulkan-samples` asks so before it opens the device, and the `gpu` stage's
GPUPANE step shows the grant. A program may instead ask the session to
launch an app whose entry lists `gpu`, as `vkcube --gpu` asks for
`/bin/vkcube` (VULKAN.md, "In the split session"). In the v1 desktop
(`make prism`) the shell inherits the session's GPU, and `vkcube --gpu`
shows the first frames on screen a GPU drew: VULKAN.md, "The GPU's cube".

### The guest Vulkan driver: a Venus encoder in Ritz

Venus is a serialisation of the Vulkan API itself, not a separate GPU ISA.
Each `vkFoo` call is encoded as a command id, flags and its arguments, with
handles replaced by guest-chosen object ids. Commands go into a ring in a
mapped `HOST3D` blob, and `SUBMIT_3D` kicks the ring. The host's
`virgl_render_server` decodes each command and calls the real driver.
Mesa's C encoder (`src/virtio/venus-protocol/vn_protocol_driver_*.h`) is
generated from `vk.xml` plus the `VK_MESA_venus_protocol` XML in the
venus-protocol repository.

The Ritz driver should be generated the same way. A tool beside
`tools/gen_cube_spirv.py` reads those XMLs and writes Ritz encoders, for the
subset a triangle needs first: about forty commands (instance, physical
device, device, queue, memory, buffer, image, image view, shader module,
pipeline layout, graphics pipeline, render pass, framebuffer, command pool
and buffer, the recording commands, submit, fence). `vk_types.ritz` in
`projects/venus` already pins the Vulkan 1.0 structs. Those structs become the encoder's
input, and the `Gpu` interface in `gpu/renderer.ritz` gains a Venus device
next to the software device. The shaders are the SPIR-V modules Prism
already ships; the host driver compiles them.

The alternatives are worse fits. Porting Mesa's C Venus driver to Harland
means hosting Mesa's winsys in a freestanding OS, and it breaks the
"no concessions" rule. virgl only gives OpenGL with TGSI shaders. gfxstream
needs rutabaga, which neither QEMU has. DRM native contexts need a
per-vendor kernel protocol (amdgpu, msm, Intel) and so tie Harland to one
host GPU again.

### The gate

A Venus gate runs only on a host like bangerang: a render node, udmabuf,
`virgl-server`, kernel 6.13 or later, and the QEMU of
`projects/indium/tools/venus_qemu/build.sh`. The QEMU line is:

```
qemu-system-x86_64 -machine q35 -accel kvm,honor-guest-pat=on -m 2G \
  -display egl-headless,rendernode=/dev/dri/renderD128 \
  -device virtio-gpu-gl-pci,blob=on,hostmem=1G,venus=on ...
```

`honor-guest-pat=on` clears KVM_X86_QUIRK_IGNORE_GUEST_PAT. Without it, KVM
on a CPU with self-snoop maps all guest memory WB whatever the guest's PAT
says, and a guest's WC or UC map of NVIDIA's host-visible, uncached memory
reads stale lines: on bangerang's renderD129, type 2 read back 160 to 2240
of a vkCmdFillBuffer's 16384 words, and every word with the switch. The
switch came with QEMU 11.0. `venus_qemu/build.sh` backports it alone to
10.2.1, the release every other boot runs, into a per-user cache; a Venus
stage of `test_prism_boot.sh` refuses to start without that build
(`VENUS_QEMU` names another).

Guest RAM is not fd-backed. With `-object memory-backend-memfd ...
-machine memory-backend=mem`, QEMU 10.2.1 segfaults on its RCU thread when
it frees a blob that was unmapped: `qemu_ram_free` calls `cpr_delete_fd`
with the name of the blob's region, which is NULL once the region is
unparented, and `strcmp`s it against the memfd's CPR entry. The kernel
unmaps and unreferences every blob of a GPU process that exits, so that
line crashes QEMU at the first exit. Shared memfd RAM is what lets QEMU
turn guest-memory blobs into dma-bufs through udmabuf for
`SET_SCANOUT_BLOB`; the kernel presents with the 2D commands today, so
nothing needs it until the compositor scans out a blob (#5825), which
needs a QEMU with that fixed first. `rendernode` and
`VK_LOADER_DRIVERS_SELECT` pin the GPU (`renderD128` is
the Intel UHD on bangerang; ANV is the Venus reference host driver). Run it
with NVIDIA as well before claiming the result works on any GPU. On NVIDIA
the guest never sees fence feedback (see "Venus Linux-guest smoke"), so the
driver waits on virtio-gpu fences. huburght keeps the host tests and the CPU
gates.

### Frame comparison

A Venus readback of the `prism_vk` cube is accepted by `Tally.check_venus`
in `gpu/frame.ritz`: the same rules as `Tally.check` (some face pixels,
some background, and the yaw's face strictly leading) plus a bounded
edge-pixel tolerance. `edge_pixels` may be at most the budget the caller
passes; past that the frame is `TouchesEdge`. Per-GPU golden images are
not the rule, because a host that cannot run the Venus gate cannot
produce them. A frame from the software rasteriser is not a Venus
readback and is not compared in its place.

The encoder is the `venus` package (`projects/venus`), which Prism, doom,
vulkan-samples and wx's Vulkan driver share. `venus_cs.ritz` has the command
encoders and reply decoders, generated by `tools/gen_venus.py` from `vk.xml`,
`VK_MESA_venus_protocol.xml` and `VK_EXT_command_serialization.xml`;
`wire.ritz` has the wire form (8-byte pointers and counts) and `venus_ring.ritz`
brings a ring up on a virtio-gpu device. `gpu_open_venus` in
`gpu/renderer.ritz` is the Venus device beside `gpu_open`: it writes the
cube's command stream into the mapped HOST3D blob and kicks that ring
with SUBMIT_3D of `vkNotifyRingMESA`.

## Cards

Filed in AGAST, in dependency order:

| Card | AGAST | Depends on |
|---|---|---|
| Venus Linux-guest smoke on bangerang: `vulkaninfo` and `vkcube` in a small Linux guest, on ANV and on NVIDIA, with rz's go-ahead for the memory | #5820 | — |
| Harland virtio-gpu device: PCI probe, feature negotiation, control queue and the shared-memory capability; Prism's 2D wire on the real virtqueue | #5821 | — |
| virtio-gpu 3D and blob wire: capsets, `CTX_CREATE` with context-init, attach, `SUBMIT_3D`, blob create, map and unmap, fences; the mock device learns them | #5822 | #5821 |
| Venus encoder in Ritz, generated from `vk.xml` and venus-protocol, with the ring | #5823 | #5822 |
| First triangle on the GPU: the `prism_vk` cube through Venus under QEMU on bangerang, read back and compared with `Tally.check_venus` | #5824 | #5820, #5823 |
| Compositor on the GPU: `prismd` composites surfaces as textured quads and presents with `SET_SCANOUT_BLOB` | #5825 | #5824 |
| DOOM blit on the GPU: DOOM's frame uploaded as a texture and scaled by the GPU | #5826 | #5825 |
