# Venus: the Vulkan device under wx, against DXVK and VKD3D-Proton

wx's games track (`WINDOWS_PERSONALITY.md` §5.2) runs Direct3D through
DXVK (D3D9/10/11) and VKD3D-Proton (D3D12) on a Ritz Vulkan driver that
speaks Venus to the host. Whatever the host's Venus exposes is the ceiling.
This page is G1 (#6853): what that device exposes on the hosts we boot,
what each layer needs, and which layer each gap belongs to.

## Verdict

- **Every hard requirement of DXVK and VKD3D-Proton is met through Venus,
  on both bangerang GPUs.** Venus reports Vulkan 1.4.307; both layers need
  1.3. No required extension, feature or limit is missing. G2–G4 are not
  blocked by the host.
- **D3D12 reaches feature level 12_1 on both, not 12_2.** Sparse residency,
  fragment-shader interlock (ROVs) and conservative rasterization all come
  through; typed-UAV-load format support was not checked. 12_2 needs mesh
  shaders: the Intel host has none, and Venus drops NVIDIA's.
- **Ours, not the host's:**
  - **Readback on NVIDIA is broken by the guest's mapping.** GPU writes to
    NVIDIA's uncached host-visible memory read back stale (below); #6913.
  - **The guest driver's identity costs NVIDIA shader models.** Mesa's
    Venus driver reports `VK_DRIVER_ID_MESA_VENUS`, so VKD3D-Proton's
    NVIDIA waivers (keyed on `NVIDIA_PROPRIETARY`) never apply, and with
    NVIDIA's denorm flags it stops at shader model 6.1. The Ritz driver
    should report the host driver's identity (G2b, #6898).
  - **The encoder is the bulk of G2.** Prism's `venus_cs` encodes 45 of the
    321 functions DXVK loads; 155 more are core or required (G2a, #6897).
    The window-system ones (surface, swapchain, present) never cross Venus:
    the driver implements them over Prism (G2c, #6899).
- **Host-side gaps, upstream of us** (Venus does not forward them):
  `VK_EXT_descriptor_buffer` (DXVK's and VKD3D-Proton's faster binding
  path), `VK_EXT_shader_module_identifier`, `VK_KHR_maintenance8`,
  `VK_EXT_external_memory_host`, and on NVIDIA `VK_EXT_mesh_shader`,
  `VK_EXT_device_generated_commands`, memory priority and pageable memory.
  The layers fall back without them. They cost speed and FL 12_2, not
  correctness, so none is filed.

## How it was measured

Prism's own Venus path (`prism/src/gpu/venus_device.ritz`) sends commands
but decodes no replies yet, so it cannot ask the device anything. The
measurement uses the Linux-guest harness instead: a guest on bangerang
boots under the same QEMU device Harland gets
(`virtio-gpu-gl-pci,blob=on,hostmem=1G,venus=on`) and runs `vulkaninfo
--json` through Mesa's Venus ICD, once per host driver. The host's own
`vulkaninfo --json` of the same driver goes beside it.

A requirement the Venus device lacks is blamed on the first layer that
drops it:

| Blame | Meaning |
|---|---|
| `host` | the host driver does not expose it |
| `venus` | the host has it; the Venus renderer (virglrenderer's extension table, read from the host's `libvirglrenderer`) cannot forward it |
| `guest` | the renderer forwards it; Mesa's guest driver does not expose it. Harland's driver talks to the renderer directly, so it can |

Features have no renderer table: a feature the host has and Venus lacks is
`venus`.

The requirement lists are read from source and pinned in
`prism/tools/venus/d3d_requirements.toml`: DXVK v3.2.1 (master `104cf5c7`
has the same lists), `src/dxvk/dxvk_device_info.cpp`, and VKD3D-Proton v3.2
(master `f5210c14`), `libs/vkd3d/device.c` and `state.c`. The function
lists beside it come from DXVK's `src/vulkan/vulkan_loader.h` and
VKD3D-Proton's `libs/vkd3d/vulkan_procs.h`. Re-read the sources when a pin
moves.

Regenerate (about 90 s, both GPUs; take turns with other rooms on the
Venus host):

```bash
MODE=features projects/prism/tools/venus_linux_smoke.sh out/venus-features
python3 projects/prism/tools/venus_gaps.py out/venus-features \
    --write projects/harland/docs/VENUS_FEATURES.md
```

Measured 2026-12-22 on bangerang: QEMU 10.2.1, virglrenderer 1.2.0, Mesa
26.0.3 (ANV and the guest's Venus ICD), NVIDIA 580.196.07, kernel 7.0.0-48.

## GPU writes on NVIDIA

A probe in the same guest fills a 64 KiB buffer with `vkCmdFillBuffer` in
each host-visible memory type, waits on its fence and reads the buffer
through the mapping:

| Host | Memory type | Words read back |
|---|---|---|
| ANV | 1 (coherent), 2 (coherent, cached) | all |
| NVIDIA | 2 (coherent, **not cached**, not device-local) | **1664 of 16384**: the rest still hold the CPU's earlier value |
| NVIDIA | 3 (coherent, cached), 4 (device-local, ReBAR) | all |

The host drivers pass natively. With Mesa's defaults the NVIDIA run never
gets that far: its fence feedback lives in the same memory, so the fence
wait times out. That is GPU.md's vkcube hang.

NVIDIA's uncached system memory is not snooped. A guest that maps it
write-back keeps cache lines from its own writes and never sees the GPU's.
virtio-gpu's `RESOURCE_MAP_BLOB` reply carries the cache mode to map with
(`map_info`: cached, uncached or write-combined). Harland ignores it today:
`GpuMap` maps every blob write-back (`syscall/runtime/gpu.ritz`,
`mm/devmap.ritz` `VmmPages.device()`), so the Ritz driver would hit the
same bug. #6913 maps each blob with its `map_info`. Until then, Venus on
NVIDIA must not read GPU-written data from an uncached memory type.

## D3D12 feature level and shader model

From VKD3D-Proton's rules (`device.c`, `d3d12_device_caps_init_feature_level`
and `_shader_model`), against the measured features:

| | ANV | NVIDIA |
|---|---|---|
| Tiled resources tier 2+ (sparse residency, standard block shapes, strict non-resident) | yes | yes |
| ROVs, conservative rasterization (FL 12_1) | yes | yes |
| Mesh and task shaders (FL 12_2) | no: host | no: Venus |
| DXR | no: host | forwarded |
| Shader model | 6.7+ conditions met | **6.1**: `shaderDenormFlushToZeroFloat32` is false and the `NVIDIA_PROPRIETARY` waiver does not see through `MESA_VENUS` |

## Generated

The rest of this page is `tools/venus_gaps.py`'s output. Met requirements
are counted, not listed. `VK_KHR_swapchain` counts as met because Mesa's
guest driver implements it; in wx the Ritz driver does, over Prism.

<!-- venus-gaps:begin (tools/venus_gaps.py writes this section) -->
| Host | Venus device | Venus API | Host API | Driver ID (Venus / host) | Extensions (Venus / host) |
|---|---|---|---|---|---|
| anv | Virtio-GPU Venus (Intel(R) Graphics (RPL-S)) | 1.4.307 | 1.4.335 | MESA_VENUS / INTEL_OPEN_SOURCE_MESA | 166 / 185 |
| nvidia | Virtio-GPU Venus (NVIDIA RTX 3500 Ada Generation Laptop GPU) | 1.4.307 | 1.4.312 | MESA_VENUS / NVIDIA_PROPRIETARY | 167 / 253 |

### DXVK

Source: dxvk v3.2.1 (83247ae0; master 104cf5c7 has the same lists), src/dxvk/dxvk_device_info.cpp getFeatureList() and checkDeviceCompatibility().

- anv: Vulkan 1.4.307 meets 1.3; 6/6 extensions, 51/51 features, 1/1 limits
- nvidia: Vulkan 1.4.307 meets 1.3; 6/6 extensions, 51/51 features, 1/1 limits

Required: every required extension and feature is exposed.

Optional: 22/34 exposed on every host.

| Requirement | anv | nvidia | Gates |
|---|---|---|---|
| `VK_EXT_descriptor_buffer` | venus | venus | the faster binding model |
| `VK_EXT_descriptor_heap` | host | host | the newest binding model; lifts the push-constant limit |
| `VK_EXT_memory_priority` | host | venus | residency priorities |
| `VK_EXT_pageable_device_local_memory` | host | venus | VRAM overcommit |
| `VK_EXT_memory_budget` | guest | guest | DXGI memory budget reporting |
| `VK_EXT_shader_module_identifier` | venus | venus | pipeline cache lookups |
| `VK_EXT_shader_stencil_export` | ok | host | stencil reference from shaders |
| `VK_KHR_maintenance8` | venus | venus | newer maintenance fixes |
| `VK_KHR_maintenance9` | venus | host | newer maintenance fixes |
| `VK_KHR_external_memory_win32` | host | host | D3D11 shared resources |
| `VK_KHR_external_semaphore_win32` | host | host | D3D11 shared fences |
| `VK_NV_low_latency2` | host | venus | Reflex |

### VKD3D-Proton

Source: vkd3d-proton v3.2 (16ff748b; master f5210c14 has the same lists), libs/vkd3d/device.c vkd3d_init_device_caps() and state.c vkd3d_bindless_state_init().

- anv: Vulkan 1.4.307 meets 1.3; 7/7 extensions, 13/13 features, 6/6 limits
- nvidia: Vulkan 1.4.307 meets 1.3; 7/7 extensions, 13/13 features, 6/6 limits

Required: every required extension and feature is exposed.

Optional: 23/41 exposed on every host.

| Requirement | anv | nvidia | Gates |
|---|---|---|---|
| `VK_EXT_descriptor_buffer` | venus | venus | the fast descriptor-heap path (README: should have) |
| `VK_EXT_mesh_shader` | host | venus | mesh shaders (FL 12_2) |
| `VK_KHR_ray_tracing_pipeline` | host | ok | DXR 1.0 (FL 12_2) |
| `VK_KHR_acceleration_structure` | host | ok | DXR (FL 12_2) |
| `VK_KHR_ray_query` | host | ok | DXR 1.1 (FL 12_2) |
| `VK_EXT_device_generated_commands` | host | venus | ExecuteIndirect without CPU fallbacks |
| `VK_EXT_shader_module_identifier` | venus | venus | pipeline cache lookups |
| `VK_EXT_shader_stencil_export` | ok | host | PSSpecifiedStencilRef |
| `VK_EXT_memory_priority` | host | venus | residency priorities |
| `VK_EXT_pageable_device_local_memory` | host | venus | VRAM overcommit |
| `VK_EXT_memory_budget` | guest | guest | DXGI memory budget reporting |
| `VK_EXT_external_memory_host` | venus | venus | placed host resources |
| `VK_KHR_cooperative_matrix` | host | venus | WaveMatrix / shader model 6.9 |
| `VK_KHR_maintenance8` | venus | venus | newer maintenance fixes |
| `VK_KHR_maintenance9` | venus | host | shader model 6.9 |
| `VK_KHR_external_memory_win32` | host | host | shared resources |
| `VK_KHR_external_semaphore_win32` | host | host | shared fences |
| `VK_NV_low_latency2` | host | venus | Reflex |

### Encoders

| Layer | Loaded | WSI (ours, over Prism) | Encoded today | To encode | Optional | Not forwardable | Newer than the registry |
|---|---|---|---|---|---|---|---|
| DXVK | 321 | 37 | 45 | 155 | 32 | 50 | 2 |
| VKD3D-Proton | 304 | 25 | 37 | 131 | 23 | 63 | 25 |

<details><summary>DXVK: 155 functions to encode</summary>

`vkAllocateDescriptorSets`, `vkCmdBeginQuery`, `vkCmdBeginRenderPass2`, `vkCmdBeginRendering`, `vkCmdBindDescriptorBufferEmbeddedSamplers2EXT`, `vkCmdBindDescriptorSets`, `vkCmdBindDescriptorSets2KHR`, `vkCmdBindIndexBuffer`, `vkCmdBindIndexBuffer2KHR`, `vkCmdBindVertexBuffers2`, `vkCmdBlitImage`, `vkCmdBlitImage2`, `vkCmdClearAttachments`, `vkCmdClearColorImage`, `vkCmdClearDepthStencilImage`, `vkCmdCopyBuffer`, `vkCmdCopyBuffer2`, `vkCmdCopyBufferToImage`, `vkCmdCopyBufferToImage2`, `vkCmdCopyImage`, `vkCmdCopyImage2`, `vkCmdCopyImageToBuffer`, `vkCmdCopyImageToBuffer2`, `vkCmdCopyQueryPoolResults`, `vkCmdDispatch`, `vkCmdDispatchIndirect`, `vkCmdDrawIndexed`, `vkCmdDrawIndexedIndirect`, `vkCmdDrawIndexedIndirectCount`, `vkCmdDrawIndirect`, `vkCmdDrawIndirectCount`, `vkCmdEndQuery`, `vkCmdEndRenderPass2`, `vkCmdEndRendering`, `vkCmdExecuteCommands`, `vkCmdFillBuffer`, `vkCmdNextSubpass`, `vkCmdNextSubpass2`, `vkCmdPipelineBarrier`, `vkCmdPipelineBarrier2`, `vkCmdPushConstants`, `vkCmdPushConstants2KHR`, `vkCmdPushDescriptorSet2KHR`, `vkCmdPushDescriptorSetWithTemplate2KHR`, `vkCmdResetEvent`, `vkCmdResetEvent2`, `vkCmdResetQueryPool`, `vkCmdResolveImage`, `vkCmdResolveImage2`, `vkCmdSetBlendConstants`, `vkCmdSetCullMode`, `vkCmdSetDepthBias`, `vkCmdSetDepthBiasEnable`, `vkCmdSetDepthBounds`, `vkCmdSetDepthBoundsTestEnable`, `vkCmdSetDepthCompareOp`, `vkCmdSetDepthTestEnable`, `vkCmdSetDepthWriteEnable`, `vkCmdSetDescriptorBufferOffsets2EXT`, `vkCmdSetEvent`, `vkCmdSetEvent2`, `vkCmdSetFrontFace`, `vkCmdSetLineWidth`, `vkCmdSetPrimitiveRestartEnable`, `vkCmdSetPrimitiveTopology`, `vkCmdSetRasterizerDiscardEnable`, `vkCmdSetScissor`, `vkCmdSetScissorWithCount`, `vkCmdSetStencilCompareMask`, `vkCmdSetStencilOp`, `vkCmdSetStencilReference`, `vkCmdSetStencilTestEnable`, `vkCmdSetStencilWriteMask`, `vkCmdSetViewport`, `vkCmdSetViewportWithCount`, `vkCmdUpdateBuffer`, `vkCmdWaitEvents`, `vkCmdWaitEvents2`, `vkCmdWriteTimestamp`, `vkCmdWriteTimestamp2`, `vkCreateBufferView`, `vkCreateComputePipelines`, `vkCreateDescriptorPool`, `vkCreateDescriptorSetLayout`, `vkCreateDescriptorUpdateTemplate`, `vkCreateEvent`, `vkCreatePipelineCache`, `vkCreateQueryPool`, `vkCreateRenderPass2`, `vkCreateSampler`, `vkCreateSemaphore`, `vkDestroyBufferView`, `vkDestroyDescriptorPool`, `vkDestroyDescriptorSetLayout`, `vkDestroyDescriptorUpdateTemplate`, `vkDestroyEvent`, `vkDestroyInstance`, `vkDestroyPipelineCache`, `vkDestroyQueryPool`, `vkDestroySampler`, `vkDestroySemaphore`, `vkDeviceWaitIdle`, `vkEnumerateDeviceExtensionProperties`, `vkEnumerateInstanceExtensionProperties`, `vkEnumerateInstanceLayerProperties`, `vkFlushMappedMemoryRanges`, `vkFreeDescriptorSets`, `vkGetBufferDeviceAddress`, `vkGetBufferMemoryRequirements`, `vkGetBufferMemoryRequirements2`, `vkGetDeviceBufferMemoryRequirements`, `vkGetDeviceImageMemoryRequirements`, `vkGetDeviceImageSubresourceLayoutKHR`, `vkGetDeviceMemoryCommitment`, `vkGetEventStatus`, `vkGetFenceStatus`, `vkGetImageMemoryRequirements`, `vkGetImageMemoryRequirements2`, `vkGetImageSparseMemoryRequirements`, `vkGetImageSparseMemoryRequirements2`, `vkGetImageSubresourceLayout`, `vkGetImageSubresourceLayout2KHR`, `vkGetPhysicalDeviceExternalSemaphoreProperties`, `vkGetPhysicalDeviceFeatures2`, `vkGetPhysicalDeviceFormatProperties`, `vkGetPhysicalDeviceFormatProperties2`, `vkGetPhysicalDeviceImageFormatProperties`, `vkGetPhysicalDeviceImageFormatProperties2`, `vkGetPhysicalDeviceMemoryProperties2`, `vkGetPhysicalDeviceProperties`, `vkGetPhysicalDeviceProperties2`, `vkGetPhysicalDeviceQueueFamilyProperties2`, `vkGetPhysicalDeviceSparseImageFormatProperties`, `vkGetPhysicalDeviceSparseImageFormatProperties2`, `vkGetPipelineCacheData`, `vkGetQueryPoolResults`, `vkGetRenderAreaGranularity`, `vkGetRenderingAreaGranularityKHR`, `vkGetSemaphoreCounterValue`, `vkInvalidateMappedMemoryRanges`, `vkMergePipelineCaches`, `vkQueueBindSparse`, `vkQueueSubmit2`, `vkQueueWaitIdle`, `vkResetCommandBuffer`, `vkResetCommandPool`, `vkResetDescriptorPool`, `vkResetEvent`, `vkResetFences`, `vkResetQueryPool`, `vkSetEvent`, `vkSignalSemaphore`, `vkUpdateDescriptorSetWithTemplate`, `vkUpdateDescriptorSets`, `vkWaitSemaphores`

</details>

<details><summary>DXVK: 2 functions newer than the registry</summary>

`vkGetDeviceFaultDebugInfoKHR`, `vkGetDeviceFaultReportsKHR`

</details>

<details><summary>VKD3D-Proton: 131 functions to encode</summary>

`vkAllocateDescriptorSets`, `vkBindBufferMemory2`, `vkBindImageMemory2`, `vkCmdBeginQuery`, `vkCmdBeginQueryIndexedEXT`, `vkCmdBeginRendering`, `vkCmdBeginTransformFeedbackEXT`, `vkCmdBindDescriptorSets`, `vkCmdBindIndexBuffer`, `vkCmdBindIndexBuffer2KHR`, `vkCmdBindTransformFeedbackBuffersEXT`, `vkCmdBindVertexBuffers2`, `vkCmdBlitImage`, `vkCmdBlitImage2`, `vkCmdClearAttachments`, `vkCmdClearColorImage`, `vkCmdClearDepthStencilImage`, `vkCmdCopyBuffer2`, `vkCmdCopyBufferToImage2`, `vkCmdCopyImage2`, `vkCmdCopyImageToBuffer2`, `vkCmdCopyQueryPoolResults`, `vkCmdDispatch`, `vkCmdDispatchIndirect`, `vkCmdDrawIndexed`, `vkCmdDrawIndexedIndirect`, `vkCmdDrawIndexedIndirectCount`, `vkCmdDrawIndirect`, `vkCmdDrawIndirectCount`, `vkCmdEndQuery`, `vkCmdEndQueryIndexedEXT`, `vkCmdEndRendering`, `vkCmdEndTransformFeedbackEXT`, `vkCmdExecuteCommands`, `vkCmdFillBuffer`, `vkCmdNextSubpass`, `vkCmdPipelineBarrier2`, `vkCmdPushConstants`, `vkCmdPushDescriptorSetKHR`, `vkCmdResetEvent2`, `vkCmdResetQueryPool`, `vkCmdResolveImage2`, `vkCmdSetBlendConstants`, `vkCmdSetDepthBias`, `vkCmdSetDepthBiasEnable`, `vkCmdSetDepthBounds`, `vkCmdSetDepthWriteEnable`, `vkCmdSetEvent2`, `vkCmdSetLineWidth`, `vkCmdSetPrimitiveRestartEnable`, `vkCmdSetPrimitiveTopology`, `vkCmdSetScissor`, `vkCmdSetScissorWithCount`, `vkCmdSetStencilCompareMask`, `vkCmdSetStencilReference`, `vkCmdSetStencilWriteMask`, `vkCmdSetViewport`, `vkCmdSetViewportWithCount`, `vkCmdUpdateBuffer`, `vkCmdWaitEvents2`, `vkCmdWriteTimestamp2`, `vkCreateBufferView`, `vkCreateComputePipelines`, `vkCreateDescriptorPool`, `vkCreateDescriptorSetLayout`, `vkCreateEvent`, `vkCreatePipelineCache`, `vkCreateQueryPool`, `vkCreateSampler`, `vkCreateSemaphore`, `vkDestroyBufferView`, `vkDestroyDescriptorPool`, `vkDestroyDescriptorSetLayout`, `vkDestroyEvent`, `vkDestroyInstance`, `vkDestroyPipelineCache`, `vkDestroyQueryPool`, `vkDestroySampler`, `vkDestroySemaphore`, `vkDeviceWaitIdle`, `vkEnumerateDeviceExtensionProperties`, `vkEnumerateDeviceLayerProperties`, `vkFreeDescriptorSets`, `vkGetBufferDeviceAddress`, `vkGetBufferMemoryRequirements`, `vkGetBufferMemoryRequirements2`, `vkGetDescriptorSetLayoutSupport`, `vkGetDeviceBufferMemoryRequirements`, `vkGetDeviceImageMemoryRequirements`, `vkGetDeviceImageSparseMemoryRequirements`, `vkGetDeviceImageSubresourceLayoutKHR`, `vkGetDeviceMemoryCommitment`, `vkGetDeviceProcAddr`, `vkGetEventStatus`, `vkGetFenceStatus`, `vkGetImageMemoryRequirements`, `vkGetImageMemoryRequirements2`, `vkGetImageSparseMemoryRequirements`, `vkGetImageSparseMemoryRequirements2`, `vkGetImageSubresourceLayout`, `vkGetImageSubresourceLayout2KHR`, `vkGetPhysicalDeviceExternalSemaphoreProperties`, `vkGetPhysicalDeviceFeatures2`, `vkGetPhysicalDeviceFormatProperties`, `vkGetPhysicalDeviceFormatProperties2`, `vkGetPhysicalDeviceImageFormatProperties`, `vkGetPhysicalDeviceImageFormatProperties2`, `vkGetPhysicalDeviceMemoryProperties2`, `vkGetPhysicalDeviceProperties`, `vkGetPhysicalDeviceProperties2`, `vkGetPhysicalDeviceQueueFamilyProperties2`, `vkGetPhysicalDeviceSparseImageFormatProperties`, `vkGetPhysicalDeviceSparseImageFormatProperties2`, `vkGetPipelineCacheData`, `vkGetQueryPoolResults`, `vkGetRenderingAreaGranularityKHR`, `vkGetSemaphoreCounterValue`, `vkMergePipelineCaches`, `vkQueueBindSparse`, `vkQueueSubmit2`, `vkQueueWaitIdle`, `vkResetCommandBuffer`, `vkResetCommandPool`, `vkResetDescriptorPool`, `vkResetEvent`, `vkResetFences`, `vkResetQueryPool`, `vkSetEvent`, `vkSignalSemaphore`, `vkUpdateDescriptorSets`, `vkWaitSemaphores`

</details>

<details><summary>VKD3D-Proton: 25 functions newer than the registry</summary>

`vkCmdBeginConditionalRendering2EXT`, `vkCmdBeginTransformFeedback2EXT`, `vkCmdBindIndexBuffer3KHR`, `vkCmdBindTransformFeedbackBuffers2EXT`, `vkCmdBindVertexBuffers3KHR`, `vkCmdCopyImageToMemoryKHR`, `vkCmdCopyMemoryKHR`, `vkCmdCopyMemoryToImageKHR`, `vkCmdCopyQueryPoolResultsToMemoryKHR`, `vkCmdDispatchIndirect2KHR`, `vkCmdDrawIndexedIndirect2KHR`, `vkCmdDrawIndexedIndirectCount2KHR`, `vkCmdDrawIndirect2KHR`, `vkCmdDrawIndirectByteCount2EXT`, `vkCmdDrawIndirectCount2KHR`, `vkCmdDrawMeshTasksIndirect2EXT`, `vkCmdDrawMeshTasksIndirectCount2EXT`, `vkCmdEndTransformFeedback2EXT`, `vkCmdFillMemoryKHR`, `vkCmdUpdateMemoryKHR`, `vkCmdWriteMarkerToMemoryAMD`, `vkCreateAccelerationStructure2KHR`, `vkGetDeviceFaultDebugInfoKHR`, `vkGetDeviceFaultReportsKHR`, `vkGetPhysicalDeviceCooperativeMatrixProperties2EXT`

</details>
<!-- venus-gaps:end -->
