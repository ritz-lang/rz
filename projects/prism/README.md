# Prism

Display server and window compositor for Harland - capability-based windowing with async scanline compositing.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Overview

Prism is the display server for the Harland microkernel ecosystem. It sits between applications and the GOP framebuffer hardware, managing windows, routing input events, and compositing the final display. Prism uses a hybrid rendering model where clients can either render into shared memory buffers (Wayland-style) or send drawing commands for Prism to execute (X11-style).

Security is enforced via capabilities: each client receives a `WindowCapability` token that grants write access to their specific buffer region and command ringbuffer. The compositor uses an async scanline approach where the virtual scanline advances at frame_rate x screen_height per second, allowing parallel rendering of non-overlapping screen regions.

Prism uses Angelo for all font rendering and text display, and is in turn used by Iris (the browser rendering engine) for compositing browser output to the screen.

## Features

> **Planned/partial.** The list below describes the design. See [Status](#status) — there is no display-server binary yet; on Harland, Prism runs the boot session.

- Capability-based window security model
- Hybrid rendering: client-side buffer mode and server-side command mode
- Async scanline compositor with parallel render workers
- Triple buffering for smooth animation
- Damage tracking - only redraws changed regions
- Shared memory ring buffer IPC for commands and events
- Remote protocol - commands are serializable (no pointers)
- Angelo integration for font rendering
- Input event routing (keyboard, mouse, touch)
- Window management (create, resize, focus, close)

## Installation

```bash
# Build from source (run from the monorepo root; `rz` sets RITZ_PATH itself)
./rz build prism
```

There is no `prism` display server yet: the host `prism` binary is a
compositing self-check on the mock backend. The Harland targets are
freestanding, `target_os = "harland"` images:

```
projects/prism/build/debug/prism_session.elf   # the boot session
projects/prism/build/debug/prism_demo.elf
projects/prism/build/debug/hello_gfx.elf
```

`prism_session` is the v1 single-process session: `mode=prism-session` boots
it directly, and `mode=prism` falls back to it while the split pair is not in
the image. It maps
the GOP framebuffer (`src/backend/`), paints the Indium splash art and a
one-field login from `/usr/share/indium` (the splash pre-decoded as
`indium.xrgb`, which the image build writes from its PNG; the wallpaper a
PNG, decoded with `imaging`),
then runs one interactive `/bin/rzsh` on a pseudo-terminal over the
wallpaper (`src/session/`, `src/boot.ritz`). The console's stdin is raw, so every key goes to the pty
master as it arrives and the shell's line editor echoes it through the pty;
the master's output is drawn as a terminal draws it. A program the shell
runs gets the same terminal: an interactive full-screen program
(buddhafinger) works, and Ctrl-C reaches the command. A shell that exits is
replaced by a new one.

The rzsh builtin `vkcube` asks the session for a guest tile: it writes an
OSC request to its terminal, and the session splits the screen so the
terminal keeps one tile and the spinning cube takes the other
(`src/session/cube_surface.ritz`, drawn by the software device the host
`prism_vk` uses). The cube's surface gets a resize event when the layout
changes, so its viewport follows the tile. `Ctrl-T` swaps the split between
side-by-side and stacked, and `Ctrl-Q` or `vkcube --off` closes the tile,
giving the pane back to the terminal.
`vkcube --gpu` shows the same cube drawn by the host GPU instead: rzsh runs
`vulkan-samples cube`, which draws each frame through Venus, reads it back
and publishes it in a shared frame the session's tile shows; once the
renderer exits, rzsh closes the tile
(`src/protocol/guest_frame.ritz`, `src/session/shared_guest.ritz`;
[docs/VULKAN.md](docs/VULKAN.md)). In the split session (`mode=prism-v2`)
the same command asks the session to launch `/bin/vkcube`, which draws the
cube in a prismd window of its own.
`projects/indium/tools/test_prism_boot.sh` drives it in QEMU. These images
need a booted Harland; they do not run on the host.

The session's baked text face, its cell grid and how to change the size are
in [docs/FONT.md](docs/FONT.md).

The host binary `prism_vk` is the cube on Ritz's software Vulkan device
(the mesh, an MVP, an offscreen readback). It is not the session.
See [docs/VULKAN.md](docs/VULKAN.md).

## Usage

```ritz
import prism { connect, Window, WindowCapability }

# Connect to Prism server
let display = prism_connect()

# Create a window
let window = display.create_window(WindowSpec {
    title: "My App",
    width: 800,
    height: 600,
    x: 100,
    y: 100,
})

# Send drawing commands
let cmd = FillRect { x: 0, y: 0, width: 800, height: 600, color: 0xFFFFFF }
window.send_command(cmd)

let text_cmd = DrawText { x: 10, y: 10, text: "Hello, Prism!", font_size: 14 }
window.send_command(text_cmd)

# Flush to display
window.flush()

# Poll events
let event = display.poll_event()
match event.kind
    EventKind.KeyPress   => handle_key(event.key)
    EventKind.MouseMove  => handle_mouse(event.x, event.y)
    EventKind.Close      => shutdown()
```

## Dependencies

- `angelo` - Font loading and glyph rasterization

## Status

**Alpha — split session landing.** `mode=prism` starts the v2 pair: `/bin/init`
spawns `prismd` with the display, input and one channel end, then spawns
`prismterm` with the other end (the M1 handshake in
[docs/ARCHITECTURE_V2.md](docs/ARCHITECTURE_V2.md)). The v1 single-process
session (`prism_session`) remains the fallback while `prismd` and `prismterm`
are in flight, and `mode=prism-session` selects it directly.
`./rz test prism` covers the session, the GOP mode and pixel packing on a
memory frame, and the compositor, text and protocol pieces on the mock
backend. How far the desktop's arrow may trail the pointer, and how a boot
measures it, is in [docs/POINTER.md](docs/POINTER.md).

## License

MIT License - see LICENSE file
