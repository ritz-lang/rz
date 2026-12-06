# DOOM performance and the GPU plan

Aaron, 2026-12-06: DOOM still runs badly (5-6 fps on the train tip). This
note stages the work from cheapest to largest. Each stage is measured before
the next starts.

## Where the time goes

DOOM renders a 320x200 frame on the CPU (`lib/raster.ritz`, a column
renderer). A GPU does not speed up that renderer; it can only take over the
scale and blit. On Harland, `src/harland.ritz` writes straight into the
mapped GOP framebuffer each tic:

- `draw_level` zeroes the whole view every frame (`raster.ritz` `color.zero()`);
- `present_nearest` writes the whole 1600x900 screen every frame (5.76 MB),
  allocates two frame-width `Vec`s per frame, and at 900/200 = 4.5 takes the
  non-integer path with a bounds check and an RGBA to BGRX pack per output
  pixel;
- no damage: every pixel is written whether it changed or not.

No profile exists yet. Stage 0 gets one before anything else changes.

## Stages

| Stage | What | Expect | Label |
|---|---|---|---|
| 0 | Profile DOOM on Harland with rprof (as `prism/tools/profile_greeter.sh` does), KVM and TCG; record in this file | Names the top 10 | heavy |
| 1 | CPU fast path: integer scale with letterbox (`Fit.for_surface`), mapping tables built once, rows packed once and copied N times, no per-frame allocation, no full-view clear when the renderer covers every pixel | Several-fold at 1600x900 | code |
| 2 | DOOM as a Prism client (`lib/client.ritz`, already written): changed rows only as damage, prismd composites; fixes #5661 input on the same path | Less written per frame, and DOOM stops owning the framebuffer | heavy |
| 3 | GPU blit (#5826): the frame is a texture, the GPU scales it | Removes the scale cost entirely | heavy |

Stage 3 sits behind the GPU epic (#5884): the Harland virtio-gpu device
(#5821), the 3D and blob wire (#5822), the Venus encoder (#5823), the first
triangle (#5824) and the GPU compositor (#5825). Venus was chosen over virgl
(OpenGL only) and VFIO in `prism/docs/GPU.md` (#5819).

A software rasteriser for 3D apps already exists (`prism/src/gpu/`, a CPU
Vulkan device); DOOM does not use it for play. Making it faster is not on
DOOM's path and is not planned here.

Gameplay speed is separate: #5818 ties tics to the clock, #5827 adds
momentum.
