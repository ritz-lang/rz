# Vulkan on Prism

Prism the display server does not own a GPU. The Harland session
(`prism_session`) paints through the GOP framebuffer and Scanout, and stays
off Vulkan. This note is the host-side Vulkan reference: what `prism_vk`
draws, how, and how it is linked.

## What Prism owns

Windows, capabilities, damage, and the scanline compositor. On Harland,
`prism_session` maps the GOP framebuffer, paints the splash, the login,
and the terminal. `prism_demo` and `hello_gfx` stay freestanding images
for that framebuffer. None of them create a Vulkan device.

The host `prism` binary is the mock-backend compositing self-check. It
does not link Vulkan.

## What the GPU path owns

`prism_vk` (`src/vk_cube.ritz`, built with `./rz build prism`) is a Linux
program. It creates a Vulkan 1.0 instance and a device with no extensions,
builds one graphics pipeline from one vertex shader and one fragment
shader, and draws a closed cube.

| Module | Holds |
|---|---|
| `gpu/cube.ritz` | the mesh, the face colors, the yaw and the MVP; no device |
| `gpu/shaders.ritz` | the two SPIR-V modules, written by `tools/gen_cube_spirv.py` |
| `gpu/frame.ritz` | a read-back frame, its tally, and the check against a yaw; no device |
| `gpu/report.ritz` | the text of `report.txt`; no device |
| `gpu/vk_enums.ritz`, `gpu/vk_types.ritz` | the Vulkan 1.0 enums, flags and structs, sizes locked by `test/test_cube.ritz` |
| `gpu/vk_call.ritz` | `DrawError`, the `VkResult` check, NUL-terminated names |
| `gpu/instance.ritz` | the instance, physical devices, and a device with its graphics queue |
| `gpu/objects.ritz` | device objects that destroy themselves, attachments and host buffers |
| `gpu/pipeline.ritz` | the render pass and the graphics pipeline |
| `gpu/renderer.ritz` | `Gpu`: everything a draw needs, and `Gpu.draw` |

Every Vulkan object is owned by a value whose `Drop` destroys it, and each
owner is declared so the objects it holds drop before the device that made
them: `Gpu` drops its device last, and `main` drops the `Gpu` before the
`Instance`.

The vertex shader reads a position and a color and multiplies the position
by a push-constant column-major matrix. The fragment shader writes that
color with alpha 1. Both are SPIR-V 1.0 modules.

The matrix at angle 0 is an exact orthographic projection: +Z is nearer
than −Z. A positive yaw about Y is right-handed, so a quarter turn brings
the −X face to the front.

Each face is one flat color: +Z red, −Z green, −X yellow, +X blue, +Y
magenta, −Y cyan. The clear color is black, which is not a face color.
Depth test is less-than, culling is off, so a missing depth test would
show the later opposite face instead of the front one.

Angles come from the command line, not from the clock:

```
prism_vk --out DIR 0 1.5707963267948966
```

## How a frame is read back

There is no window and no swapchain. The pass renders a 128×128
R8G8B8A8 image and a D32 depth image. The color attachment's final layout
is transfer-source. The command buffer copies it into a host-visible
buffer. `prism_vk` writes `frameN.rgba` (raw bytes, width × height × 4)
and `report.txt` (device name, vendor, device id, size, background, and
per-angle face counts plus the inside-margin check), and prints the report.

It exits 1 when a frame is not the cube its angle should show
(`gpu/frame.ritz` `check_frame`): non-background pixels must stay inside a
one-pixel margin, red must strictly lead face-on, and yellow after the
quarter turn. Every frame and the report are written first. The same angles
produce the same bytes.

The loader enumerates every ICD. Hardware devices are tried first; a device
that reports the CPU type (lavapipe, SwiftShader) only after every hardware
device has failed to build, so a real GPU wins when one works and lavapipe
still covers a host without one.

## Link

`rld --hosted` records no `DT_NEEDED`, so it cannot bind `libvulkan.so.1`.
`prism_vk` is the one binary with `[bin.prism_vk.linker] libs = ["vulkan"]`.
That link is clang `-no-pie -nostdlib -lvulkan` with the system dynamic
linker. A version script makes the binary's symbols local, so the loader
binds libc's `access` rather than ritzlib's. The Vulkan calls stay in
`src/gpu/`. The freestanding images do not use it.

Building `prism_vk` needs the loader's development files (`libvulkan-dev`
on Debian/Ubuntu), which provide the `libvulkan.so` symlink `-lvulkan`
resolves; the runtime package (`libvulkan1`) alone does not. CI installs it
in `.github/actions/setup`, and a gate host running `build-all` without it
fails the link.

## GPUs on the team's machines

The ids match `projects/harland/docs/hardware/`.

| Machine | Command | GPU |
|---|---|---|
| chungus | `ssh chungus` | AMD/ATI Mendocino [Radeon 610M] `[1002:1506]` at 03:00.0. `acer-aspire-a315-24pt` |
| the X99, via WSL | `powershell.exe` `Win32_VideoController` | NVIDIA GeForce GTX 1070 `VEN_10DE&DEV_1B81`, driver 32.0.15.8266. `asrock-x99m-extreme4` |
| bangerang | `ssh bangerang` | Intel Raptor Lake-S UHD `[8086:a788]` at 00:02.0 and NVIDIA AD104GLM [RTX 3500 Ada] `[10de:27bb]` at 01:00.0. `thinkpad-p16-gen2` |

WSL's ICD directory has lavapipe, not an NVIDIA ICD. The GTX 1070 is not
the device `prism_vk` opens there unless an ICD enumerates it.
