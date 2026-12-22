# Venus blob cache modes (map_info)

How Harland maps a Venus memory blob, and what each bangerang render node
answers. This section belongs in `VENUS_FEATURES.md`, next to "GPU writes
on NVIDIA".

## What Harland does

A process maps a HOST3D blob with `RESOURCE_MAP_BLOB` through `GpuSubmit`,
then `GpuMap`. The kernel:

- **Places the blob in the host window.** virtio-gpu leaves the
  `RESOURCE_MAP_BLOB` offset to the driver, and QEMU maps the blob at that
  offset. The kernel picks the lowest page-aligned offset that no other
  placed or mapped blob holds (`GpuIdTable.place`,
  `virtio_abi/src/gpu_user.ritz`) and writes it into its own copy of the
  command. The caller's offset is ignored. The place is held from the moment
  the map is posted until the blob is unmapped, the device refuses the map,
  or the process exits.
- **Reads `map_info` from the `OK_MAP_INFO` answer** (byte 24 of
  `virtio_gpu_resp_map_info`). A map answered with `NONE`, or with a value
  past `WC`, is `Inval` and the blob is not mapped.
- **Maps with that cache mode.** `GpuMap` maps CACHED as write-back,
  UNCACHED as UC (PCD|PWT, PAT entry 3), and WC as write-combining (PAT
  entry 4, `arch/x86_64/pat.ritz`). See `mm/cache_mode.ritz` and
  `mm/devmap.ritz`.

virglrenderer 1.2.0 sets `map_info` to CACHED when a memory type is
HOST_COHERENT and HOST_CACHED, and to WC otherwise
(`src/venus/vkr_device_memory.c`).

## Per memory type

Measured with `vulkan-samples memprobe`, the `vkmem` stage of
`projects/indium/tools/test_prism_boot.sh`, on ritz1, 2026-12-22. Host:
QEMU 10.2.1, virglrenderer 1.2.0, Mesa 26.0.3, NVIDIA 580. For each
host-visible type the probe:

1. writes a sentinel through the guest mapping;
2. fills the buffer with `vkCmdFillBuffer`;
3. waits on the fence;
4. reads all 16384 words back.

| Node | Type | Flags | map_info | Mapped as | Words read back |
|---|---|---|---|---|---|
| renderD128 (ANV) | 1 | 0x7 (local, visible, coherent) | 3 (WC) | WC | 16384/16384 |
| renderD128 (ANV) | 2 | 0xf (+cached) | 1 (CACHED) | WB | 16384/16384 |
| renderD128 (ANV) | 5, 6 | 0x7, 0xf | — | — | skipped: a buffer takes types 0x7 |
| renderD129 (NVIDIA) | 2 | 0x6 (visible, coherent) | 3 (WC) | WC | **912/16384** (another run: 16368) |
| renderD129 (NVIDIA) | 3 | 0xe (+cached) | 1 (CACHED) | WB | 16384/16384 |
| renderD129 (NVIDIA) | 4 | 0x7 (local, ReBAR) | 3 (WC) | WC | 16384/16384 |

The stage runs one node per boot:

```
PRISM_STAGES=vkmem VENUS_RENDER_NODE=/dev/dri/renderD129 bash projects/indium/tools/test_prism_boot.sh
```

`VENUS_RENDER_NODE` steers only QEMU's EGL display. The Vulkan device that
`virgl_render_server` runs Venus on comes from `VK_LOADER_DRIVERS_SELECT`.
The script sets it from the node's PCI vendor, and `VENUS_VK_DRIVER`
overrides it. Without that filter, every Venus stage ran on the Intel GPU
whatever node it named.

## NVIDIA type 2 still reads back stale

Mapping type 2 WC is necessary, but on bangerang it is not enough. With
every blob forced to UC, type 2 still read back only 656/16384 words. A WC
or UC read cannot be served from the cache, so the guest's page type is
not reaching the hardware.

On an Intel CPU with self-snoop, KVM ignores guest PAT by default and
forces write-back in EPT (`KVM_X86_QUIRK_IGNORE_GUEST_PAT`). Only the VMM
can clear that quirk, and QEMU 10.2.1 does not. NVIDIA's uncached system
memory is not snooped, so a mapping that is write-back in practice keeps
stale lines. A Linux guest fails the same way, and Linux honours
`map_info`. #6934 holds the remedy: a QEMU that clears the quirk, or a
guest path that never relies on coherence for a non-cached type. Until
then, Venus on NVIDIA must not read GPU-written data from type 2.

A ring publish fences before it stores the tail
(`vulkan-samples/src/venus_gpu.ritz` `transact`). Stores to a
write-combined blob wait in the CPU's write-combining buffers until a
fence drains them.
