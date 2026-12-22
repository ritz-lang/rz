# Vulkan on Prism

Prism the display server does not own a GPU. The Harland session
(`prism_session`) paints through the GOP framebuffer and Scanout and opens no
Vulkan device. This note is the host-side cube: what `prism_vk` draws, how
Ritz's software device renders it, and how it is linked.

The session's `vkcube` guest tile uses the same rasterizer, not a Vulkan
device (`vkcube --gpu`, below, is the one drawn by a GPU): `session/cube_surface.ritz` draws the cube into a caller-sized
`gpu/raster.Target` (heap color and depth) and blits the result into its
tile. A layout change is its resize event: the surface picks a new square
viewport for the tile and re-renders. That is the same "rebuild the
swapchain, set a new scissor" step a Vulkan app makes, without a device.

## The GPU's cube: `vkcube --gpu`

`vkcube --gpu` puts the same cube in the same tile, drawn by the host GPU
through Venus (on a `make prism GPU=venus` machine). rzsh runs
`vulkan-samples cube` (`projects/vulkan-samples/src/cube_run.ritz`):

1. It creates a shared object of `GUEST_FRAME_BYTES` laid out as a
   `GuestFrame` (`protocol/guest_frame.ritz`: a header, then three RGBA8
   slots of up to 1024×1024, the square the Venus frame window reads
   back), grants it to the session named by the `PRISM_SESSION` variable
   every pane's shell gets (`session/pane_env.ritz`), and writes
   `ESC ] 5465 ; vkcube-gpu ; <handle> BEL` on its terminal.
2. The session maps the handle (`session/shared_guest.ritz`), opens the
   guest tile on it, and writes the side the tile wants into the header.
3. Each frame the program draws the cube at that side through
   `VenusGpu.open_square` / `draw_square`. The CPU tumbles the cube, cuts
   each face into a 4×4 grid, projects it in perspective, leaves out the
   faces turned away, and lights each vertex (`cube_mesh.ritz`: a point
   key light with falloff, ambient and a Blinn-Phong highlight). The host
   GPU rasterizes the lit triangles with hello_triangle's own shaders into
   the square's colour image, depth-tested (LESS) against a D16 attachment.
   The whole frame goes to the host in one ring trip and the image comes
   back in the same trip: the copy replies into a frame window of the
   ring's blob that holds a 1024×1024 square (`vulkan-samples`
   `venus_ring.ritz`), past the window every other command replies into.
4. The program publishes the frame into a slot neither the newest frame
   nor the session's claimed one holds. The session claims the newest
   whole frame before reading it and marks it presented, so it never
   shows a frame being written. The program draws the next frame once the
   frame before its last one is presented: at most one frame ahead of the
   display, paced by it, not by a timer.
5. The session blits the frame into the tile and presents the damage
   (`FbPresent`): the kernel copies it to the host and flushes it whole,
   so the screen never shows a half-painted frame either. It prints
   `prism: guest tile N fps, worst gap ..., renderer ..., show ...` every
   two seconds.

A side change rebuilds the device's objects at the new size, as a
swapchain rebuild would. The frame is copied by the CPU twice (the
publish into a slot and the session's blit); scanning out the GPU image
directly is the compositor's job (GPU.md, #5825). A guest frame's slot holds
1024×1024, more than a 1600×900 screen's tile, so the tile shows the frame
pixel for pixel.

test_prism_boot.sh's `vkcube-gpu` stage proves it on a Venus host: the
tile shows Venus's clear colour and a lit face's many colours, it changes
between frames, it is drawn at the tile's own side (its colour changes at
three quarters or more of the cube's columns and rows; a frame scaled up to
the tile changes at no more than its own side's share), it stays the GPU's
after `Ctrl-T`, and for six seconds every frame read from the display
(QEMU's VNC server) carries one frame number in both stamped corners (none
torn) and is not blank. The session's rate lines must reach
`VKGPU_MIN_FPS`; Harland wakes a sleeper only on its
100 Hz tick, which holds the tile near 50 fps (#6442). `Ctrl-C` then
stops the renderer, and the tile closes with it: rzsh writes `vkcube-off`
once the renderer has gone, however it ended.

The renderer's end never takes the frame from under the session: the
shared object is anonymous, and the handle the renderer granted stays the
session's after the renderer exits (harland docs/SYSTEM.md, Delegation).
The session lets it go when the tile closes, so a renderer that dies with
nobody to close its tile (`vulkan-samples cube &`, then `kill`) leaves
its last frame up until `vkcube --off`. The stage ends the renderer every
way it can end, Ctrl-C while it opens the device and at three points in
the stream, `vkcube --gpu --frames N` (which passes `--frames N` on, so it
exits by itself) and `kill` of the background job, and after each the
session must still draw the terminal.

## In the split session: the cube's own window

In the split session (`mode=prism-v2`) a terminal pane has no
PRISM_SESSION, only the token its terminal relays requests under
(`PRISM_CONTROL_TOKEN`). There `vulkan-samples cube` asks the session to
`launch vkcube` and ends; the session starts `/bin/vkcube` (registry entry
`vkcube`, `toplevel | direct | gpu`) as a prismd client:

1. It opens a 720×720 toplevel with three buffers, fixed at that size, so
   prism-wm floats it; it asks the session for the GPU on its control line.
2. Each frame Venus draws the cube at the window's side, the program copies
   it into an idle buffer (`cube_window.ritz`) and commits it. prismd
   samples only a committed buffer (`prismd/slots.ritz`), so no frame is shown
   half written, and sends a frame callback once it has.
3. The next frame is drawn while the last waits for its callback: one frame
   ahead of the compositor, at its rate. The program prints `vkcube: window
   N fps, worst gap ..., renderer ..., show ...` every two seconds.
4. The window's close button ends it.

test_prism_boot.sh's `vkcube-window` stage (a Venus host, like
`vkcube-gpu`) reads the display over VNC: the window shows Venus's clear
colour and a shaded face, changes between frames, changes colour at more
columns and rows than a 128-pixel frame scaled up can (it is drawn at its
size), every read for six seconds shows one whole frame (both stamped
corners agree) and no blank one, the rate lines reach `VKGPU_MIN_FPS`, and
the close button ends the program.

## What Prism owns

Windows, capabilities, damage, and the scanline compositor. On Harland,
`prism_session` maps the GOP framebuffer, paints the splash, the login,
and the terminal. `prism_demo` and `hello_gfx` stay freestanding images
for that framebuffer. None of them create a Vulkan device.

The host `prism` binary is the mock-backend compositing self-check. It
does not link Vulkan either.

## What the cube owns

`prism_vk` (`src/vk_cube.ritz`, built with `./rz build prism`) is a Linux
program. It opens Ritz's software Vulkan device and draws a closed cube:
one vertex stage, one fragment stage, and an offscreen readback.

| Module | Holds |
|---|---|
| `gpu/cube.ritz` | the mesh, the face colors, the yaw and the MVP; no device |
| `gpu/shaders.ritz` | the two SPIR-V modules, written by `tools/gen_cube_spirv.py` |
| `gpu/frame.ritz` | a read-back frame, its tally, and the check against a yaw; no device |
| `gpu/report.ritz` | the text of `report.txt`; no device |
| `venus.vk_enums`, `venus.vk_types` (`projects/venus`) | the Vulkan 1.0 enums, flags and structs, sizes locked by `test/test_cube.ritz`: the ABI a hardware backend will take |
| `venus.vk_call` | `DrawError` and its description |
| `gpu/instance.ritz` | the software instance, its one CPU physical device, and the logical device's reported identity |
| `gpu/pipeline.ritz` | the fixed-function state a draw honors: R8G8B8A8 color, D32 depth, a less-than depth test and a 24-byte vertex |
| `gpu/raster.ritz` | the CPU rasterizer: viewport transform, pixel-center coverage, depth test and flat face colors |
| `gpu/renderer.ritz` | `Gpu`: the software device, the pipeline and the mesh, and `Gpu.draw` |

The two shaders are still shipped and checked as SPIR-V 1.0. The first
slice's software device draws the triangle list and flat colors those
shaders describe; it does not execute SPIR-V.

The vertex entry reads a position and a color and multiplies the position
by a push-constant column-major matrix. The fragment entry writes that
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

## How a frame is drawn

`Gpu.draw` clears a 128×128 R8G8B8A8 color frame to opaque black and a
128×128 D32 depth buffer to 1, multiplies the cube's 36 vertices by the
angle's MVP, and rasterizes the 12 triangles. A fragment whose pixel
center lies inside all three edges interpolates its window depth and
writes its flat face color when it passes the less-than depth test.

There is no window, no swapchain and no host-visible readback buffer:
the rasterizer writes the caller's frame directly.

`prism_vk` writes `frameN.rgba` (raw bytes, width × height × 4) and
`report.txt` (device name, vendor, device id, size, background, and
per-angle face counts plus the inside-margin check), and prints the report.

It exits 1 when a frame is not the cube its angle should show
(`gpu/frame.ritz` `check_frame`): non-background pixels must stay inside a
one-pixel margin, red must strictly lead face-on, and yellow after the
quarter turn. Every frame and the report are written first. The same angles
produce the same bytes.

The software device reports the reference device's identity — llvmpipe,
vendor `00010005`, device 0 — so the report's device lines stay
byte-identical to the libvulkan-built binary's.

## Golden fixtures

`test/golden/` holds `frame0.rgba`, `frame1.rgba` and `report.txt`, written
by the libvulkan build before the software device replaced it.
`test/test_cube.ritz` draws both angles through the software device and
compares each frame and the report byte for byte against them.

## Link

`prism_vk` links no shared library. `rld` produces a static host binary,
and the cube has no `[bin.prism_vk.linker] libs` entry: building prism
needs neither the Vulkan loader nor `libvulkan-dev`. `nm`/`readelf` on the
binary show no libvulkan symbols and no `DT_NEEDED`.

## GPUs on the team's machines

The ids match `projects/harland/docs/hardware/`. The current software
device does not open them; a Harland GPU backend behind the same `Gpu`
interface is the next slice.

| Machine | Command | GPU |
|---|---|---|
| chungus | `ssh chungus` | AMD/ATI Mendocino [Radeon 610M] `[1002:1506]` at 03:00.0. `acer-aspire-a315-24pt` |
| the X99, via WSL | `powershell.exe` `Win32_VideoController` | NVIDIA GeForce GTX 1070 `VEN_10DE&DEV_1B81`, driver 32.0.15.8266. `asrock-x99m-extreme4` |
| bangerang | `ssh bangerang` | Intel Raptor Lake-S UHD `[8086:a788]` at 00:02.0 and NVIDIA AD104GLM [RTX 3500 Ada] `[10de:27bb]` at 01:00.0. `thinkpad-p16-gen2` |
