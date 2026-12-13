# Live display resize under QEMU/KVM

Aaron, 2026-12-06: "live display resize like VMware guest additions". This
note says what QEMU can do, what Harland does today and what we build.

## Today

- The UEFI loader picks the largest GOP mode up to 1920x1080 and sets it
  once (`harland/boot/src/main.ritz` `init_graphics`, `boot_abi/src/gop.ritz`
  `choose_mode`). The kernel only reports and maps that framebuffer
  (`syscall/runtime/framebuffer.ritz`); nothing changes the mode later.
- `make prism` runs QEMU with `-vga none -device
  virtio-gpu-pci,edid=on,xres=1600,yres=900,hostmem=256M` (`indium/Makefile`
  `PRISM_VIDEO`, #5961): the window's size reaches the guest live.
  `GPU=vga` boots `-device VGA,edid=on,xres=1600,yres=900`, the GOP-only
  fallback, whose size is fixed when QEMU starts. The Prism boot gate runs
  every session on the virtio-gpu and one, the `vga` stage, on the VGA.
- Prism's 2D virtio-gpu wire (`prism/src/backend/virtio_gpu*.ritz`) runs
  on the kernel's virtio-gpu device (#5821), which rescans and re-scans out
  on a display-change event (#5959); prismd and prism-wm follow the new
  size (#5960). The gate's `resize` stage proves it.
- prism-wm already re-lays out and sends `Configure` to every surface when
  the area changes, so the client side of a resize exists.

## What QEMU offers

| Device | Runtime resize | How the guest learns the size |
|---|---|---|
| std `VGA` / `bochs-display` | No notification. The EDID blob carries a preferred mode, read at probe | The guest would have to poll EDID and reprogram the DISPI registers itself |
| `virtio-gpu-pci` (2D) | Yes | The UI reports its window size (`ui_info`); virtio-gpu stores it, sets `VIRTIO_GPU_EVENT_DISPLAY` in config `events_read` and raises a config-change interrupt. The guest answers with `GET_DISPLAY_INFO`, which returns the new preferred size |
| `virtio-gpu-gl` / Venus | Yes, same path | Same as 2D |
| `qxl` + SPICE agent | Yes | Needs a guest agent (`spice-vdagent`); not worth it for us |

The display backends that send `ui_info` include GTK (window resize, HiDPI
converted to buffer pixels), SDL, SPICE and the D-Bus display. GTK's
"zoom to fit" must be off, or QEMU scales instead of resizing.

GOP itself can't change mode after ExitBootServices; that is firmware.

## Recommendation

Do it on virtio-gpu, natively, with no agent:

1. #5821 lands the Harland virtio-gpu device with Prism's 2D wire.
2. The driver acks `VIRTIO_GPU_EVENT_DISPLAY` (write `events_clear`), calls
   `GET_DISPLAY_INFO`, creates a resource at the new size, attaches backing
   and calls `SET_SCANOUT`, then frees the old resource.
3. The kernel tells the display owner. prismd gets a `DisplayChanged
   {width, height}` input event, reallocates its back buffer, and prism-wm
   re-lays out with the new area (the existing `Configure` path).
4. `make prism` switches to `-device virtio-gpu-pci` once the gate passes
   on it, keeping `VGA` for the GOP-only fallback and real hardware (done,
   #5961).

Real hardware and std VGA keep the boot-time mode; a later card can offer a
mode list from EDID at boot, but not live resize.

## Cards

- R1 [heavy]: virtio-gpu display-change event, rescan and re-scanout.
  Depends on #5821. The gate needs a headless way to send `ui_info`; the
  D-Bus display's `SetUIInfo` is the candidate. If no headless trigger
  exists, the mock device covers the event path in CI and Aaron checks a
  GTK window resize by hand.
- R2 [code]: prismd `DisplayChanged` and prism-wm re-layout on a new area,
  host-tested with the mock device.
- R3 [heavy]: `make prism` on virtio-gpu by default.
