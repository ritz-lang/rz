# Prism v2: a capability-separated desktop

Prism today is one process. `prism_session` maps the GOP framebuffer, paints
the splash and the login, checks the password, reads the keyboard, runs the
terminal emulator, owns every pane's pty, and hosts the Vulkan guest. That
was the shortest path to a booting desktop; it is not the shape a desktop
can grow in.

This document is the target architecture. It splits the boot session into
five processes with disjoint authority, defines the display protocol
between them, and sets the order of work. [DESIGN.md](../DESIGN.md) remains
the protocol sketch it always was; where the two disagree, this document
wins. How the display, input and session fit the rest of the OS is
summarised in Harland's [`SYSTEM.md`](../../harland/docs/SYSTEM.md) §7.

## Decisions

| Question | Decision |
|---|---|
| Window manager | Separate `prism-wm` process, a privileged client |
| Compositor lifetime | One persistent `prismd` for the life of the machine |
| Session broker | Separate `prism-session`, owns spawn and capability grants |
| ALT+Space scope | The whole workspace's layout mode |
| ALT+Tab order | Spatial, row-major |
| Terminal granularity | One `prismterm` process per pane |
| ALT+0 | Desktop 10 (X11 numbering: 1..9, 0 = 10) |
| Launcher | Resident in `prism-wm`: a popup surface kept between shows, with file search |
| Launcher file action | `prism-open` dispatcher; "Open with" chooser |
| Buddhafinger in Prism | Terminal first; a native graphical driver later |

The mega key is **ALT**. It is a configuration value, not a constant.

## Process model

```
                        PID 1: init
                           │
              ┌────────────┴─────────────┐
              │                          │
          prismd                    prism-session
   display server / compositor     session broker + supervisor
   CAP_DISPLAY, CAP_INPUT          CAP_SPAWN, cap grants
   SHM creation, scanout           no display authority
              ▲                          │
              │ display connections       ├── prism-greeter   (login, fullscreen layer)
              │ + granted buffers         ├── prism-wm        (WM role)
              │                          ├── prismterm × N   (one per pane)
              │                          └── doom, browser, ...
              └─────────── all clients ──┘
```

| Process | Authority | Responsibility |
|---|---|---|
| `prismd` | `CAP_DISPLAY`, `CAP_INPUT`, SHM create | scanout, scene graph, compositing, frame pacing, input routing, grab table |
| `prism-session` | broker channel, authd's login and seat lines, GRANT on each session's job | the seat: runs the greeter while nobody is logged in, connection brokering for each session |
| `session` | its login's job, the account's bundle and view | one per login, spawned by authd: app registry, spawn with a capability bundle, force-quit for the WM, session lifetime |
| `prism-greeter` | display client, authd's login channel | splash and login as an ordinary fullscreen client; exits once someone logs in |
| `prism-wm` | display client + WM role | layout tree, focus, desktops, grabs registration, animation requests; hosts the launcher on a resident popup surface |
| `prismterm` | display client + pty | one pane: pty, shell, VT parser, cell grid, RGBA surface |
| `prism-open` | session-control client | resolves a path to a handler and asks the session to launch it |
| apps | display client + what they need | DOOM, browser, editors; no special path |

The invariant: **`CAP_DISPLAY` never leaves `prismd`. `CAP_SPAWN` never
leaves `prism-session`.** A client gets a connection to `prismd` and
buffers it was granted; it cannot map the GOP frame and cannot start a
process on its own authority.

## Why pristine separation is the safe choice

The user asked what is safest. Three properties follow directly from the
split, and none of them survives an embedded WM or a per-session
compositor:

1. **A crashing client cannot take the desktop with it.** The terminal
   parser, the layout code and the launcher are the three most churn-prone
   pieces; each now dies alone. The compositor is small and stable enough
   to restart from init without losing the machine.
2. **Revocation is real.** "Log out" is `prism-session` revoking the
   session's display connections and buffers, not a convention inside one
   address space. The greeter's capability set is disjoint from the user
   session's and dies at the boundary.
3. **The trusted core is auditable.** `prismd` reads input and writes
   pixels. It does not parse command lines, launch programs, or decide
   policy. `prism-session` decides policy and never sees a pixel.

A per-session compositor (one `prismd` per login) would look simpler but
makes login a hand-off of the hardware between two processes: a stateful,
hard-to-test transition, and one that cannot show a greeter during logout
without a second display owner. One persistent `prismd` that shows the
greeter whenever no session is attached is both simpler and safer.

## Login hand-off

Before any of this, the storage volume must be unlocked. That is a
short-lived `unlock` client that runs after the kernel and before
`prismd`: it draws on the raw framebuffer, reads the keyboard, derives the
volume key and installs it, then exits. The passphrase must not be typed
into `prismd`, which owns input and routes every key to clients. It also
moves the filesystem mount after `init`, so `prismd` starts with a
filesystem behind it. See
[`projects/harland/docs/FULL_DISK_ENCRYPTION.md`](../../harland/docs/FULL_DISK_ENCRYPTION.md).

Then:

1. `init` spawns `prismd` with `CAP_DISPLAY` and `CAP_INPUT`, and waits.
2. `prismd` maps the frame, opens the input device, and starts its loop.
3. `init` starts the svcd that runs `authd` (projects/harland/docs/USERS.md,
   "Login") and `prism-session`, the seat. prism-session has no display authority.
4. `prism-session` spawns `prism-greeter` with a display connection and a
   copy of authd's login channel, and tells `prismd` to map its fullscreen
   layer surface.
5. The greeter draws the splash and the login, which asks for a name, then
   its password, and logs them in through authd. A refusal comes after
   authd's fixed delay and is shown in the field. It never holds spawn
   authority or a user namespace.
6. On success authd creates a job under `users`, spawns `/bin/session`
   into it with exactly the account's bundle and view, grants prism-session
   GRANT on the job and one end of a grant line to the session
   (`protocol/grant`), says `SessionStarted` on the seat line, and answers
   the greeter, which exits.
7. `session` spawns `prism-wm` and `prismterm` in its
   job and asks prism-session on the grant line for each one's display
   connection. prism-session makes it only for a pid inside the session's
   job (the kernel's word for it) and answers with where the client's end
   landed; the session sends it down the child's stdin.
   With the connection prism-session grants the child the session's line
   (`protocol/line`, `broker/line`), a channel every process below it
   inherits. A program the session did not start (typed at a terminal's
   shell, run by a script, an app's child) asks there for a connection of its
   own; `term/endpoint granted_display` does it for every app. The same
   check decides: the kernel's word that the sender is in the session's job.
   Such a connection is never the WM's and never covers the output, and
   prism-session ends it when its process exits. A process started without
   the line, or outside the session, gets none.
8. Logout: the session's last program exits, or the WM asks for it
   (`Alt+Shift+Q`), and `session` ends its job, which takes everything in
   it. authd sees the session exit, revokes everything it and the seat were
   given for it, and says `SessionEnded`; prism-session drops the session's
   connections and starts the greeter. With the WM's connection gone,
   prismd shows desktop 1 again, where the next login's WM starts.

"Belongs to the user" means **a capability bundle and a job**, not a uid.
Harland has no ambient identity to inherit. authd mints the session's
bundle; the greeter's is a different, disjoint one.

### Boot: the broker channel

`init` never brokers a client. It joins `prismd` and `prism-session` with
one channel, the **broker channel** (`protocol/broker`), and keeps
neither end:

1. `mode=prism-v2` starts `/bin/prismd --broker`, grants it the bootstrap
   INPUT and DISPLAY handles, and sends it one end of the broker channel
   on its stdin pipe (`prismd/handles`). A server still running after its
   500 ms display-grant window is up.
2. `init` starts `/bin/prism-session` and sends it the other end the same
   way. `prismd` says `Ready` on the channel; its sender pid is how
   `prism-session` learns whom to grant connection ends to.
3. For each child, `prism-session` creates a channel, grants one end to
   `prismd` and sends `Connect { connection, endpoint, client, fullscreen }`
   on the broker channel, grants the other end to the child, and sends the
   child its handle down the child's stdin pipe. The greeter's auth channel
   follows on the same pipe. `Revoke { connection }` withdraws one.
4. `prismd` serves every connection it is handed, side by side, and
   outlives every client: each surface belongs to the connection that made
   it, keys go to the client of the focused surface, and a client that
   leaves takes its surfaces with it, the focus passing to the topmost
   surface left. It stops only when the broker channel closes.
5. `init` supervises the pair. If either binary, a grant or a start-up
   window is missing, or either process exits, `init` stops the other and
   runs the v1 single-process `/bin/prism_session` instead.
   `mode=prism` (and the laptop image's `mode=prism-session`) selects
   that session directly: it is what `make prism` boots until M3 gives
   the split session its window manager, the wallpaper and the chords.
   `mode=prismd` runs `prismd` without `--broker`: its one client is
   `init`'s, and it stops when that client leaves.

M0.3 (#5550) will remove ambient DISPLAY inheritance; the grant order above
does not change, only the indices the children derive from it.

## Display protocol

### Transport

- **Control:** one Harland IPC channel per client (`IpcSend`/`IpcRecv`,
  4096-byte messages). Lifecycle, configuration, focus, grabs, launch
  requests. Never pixels.
- **Buffers:** `prismd` creates an SHM object, grants the client a
  `CAP_TYPE_SHM` handle directly with `SYS_CAP_GRANT`, then sends the
  buffer id and geometry over the control channel. The client already
  holds the mapping. This works before capability transfer over IPC is
  implemented, and keeps pixel authority in `prismd`.
- **Data rings (later):** input events and commits move to SPSC rings in
  SHM with `ShmNotify` doorbells, so a keystroke costs no wakeup of the
  server's control loop. Start with channel messages; add rings when the
  profile says to.

### Client → server

```
Connect { version }
CreateSurface { app_id, title, role, initial_size, flags, parent, buffers }
DestroySurface { surface }
Attach { surface, buffer, damage: [Rect], serial }
Commit { surface }
AckConfigure { surface, serial }
SetTitle { surface, title }
SetAppId { surface, app_id }
SetLayer { surface, layer }
LaunchReply { request, pid }        # from prism-session only
SwitchTo { desktop, transition, edge }   # from the window manager
SetDesktop { surface, desktop }
SetSizeHint { surface, min, preferred, max }
SetFrame { client, surface, rim, width, radius }   # from the window manager
ClaimChords { mega }                # from the window manager: the grab table
Place { client, surface, rect }     # from the window manager
CloseAck { surface }                # the surface's Close arrived
RequestClose { client, surface }    # from the window manager: Close to its owner
FocusSurface { client, surface }    # from the window manager
Assign { client, surface, desktop, visible }   # from the window manager
GrabKeys { on }                     # from the window manager: every key is its, until off
SetBorders { borders: [gap, mark] } # from the window manager: what the pointer may drag
Offer { mimes: [str] }              # copy: the sender's data is the selection
Receive { mime }                    # paste: ask for the selection as `mime`
```

### Server → client

```
Welcome { client_id, seat }
Configure { surface, width, height, scale, serial }
SurfaceRefused { surface }          # no surface made for that CreateSurface
FrameCallback { surface, serial }
BufferRelease { buffer }
Focus { surface, focused }          # when keys start or stop going to the surface
Close { surface }
Key { code, mods, pressed, repeat }
Pointer { x, y, buttons, axis }
SurfaceEnter / SurfaceLeave
GrabChord { action, mods }          # to the WM only
PointerEntered { client, surface }  # to the WM only
SurfacePressed { client, surface }  # to the WM only: a press on the surface began
BorderDrag { x, y, held }           # to the WM only: the pointer, from a press on a border to its release
ToplevelHint { client, surface, min, preferred, max }   # to the WM only
CloseAcked { client, surface }      # to the WM only: the owner answered its Close
PaneMapped { client, surface }      # to the WM only
PaneGone { client, surface }        # to the WM only
ToplevelTitle { client, surface, title }   # to the WM only: at creation and each SetTitle
ToplevelGone { client, surface }    # to the WM only: a toplevel, not a pane, went
DisplayChanged { width, height }    # to the WM, on connect and each mode change
SessionState { attached: bool }     # to displays that care
SendSelection { mime, handle }      # to the owner: write the selection on `handle`
ReceiveReady { mime, handle }       # to the asker: read the selection from `handle`
ReceiveRefused { reason }           # NotFocused, Empty, NoSuchMime, Failed or Busy
SelectionLost                       # to the owner: a later Offer replaced its own
```

### Roles

| Role | Behaviour |
|---|---|
| `toplevel` | WM-managed, may be tiled or fullscreen |
| `pane` | a toplevel the WM tiles: buffers the size of the screen, filling it until placed |
| `fullscreen` | fills an output; greeter, kiosk, DOOM |
| `popup` | positioned relative to a parent (menus, tooltips) |
| `layer` | wallpaper, panels, greeter, launcher; not WM-managed |
| `cursor` | hardware or software cursor surface |
| `overlay` | the WM's alone: above every window, taking neither the keyboard nor the pointer; refused from any other client |

Roles are a bootstrap property in a `CreateSurface`; a client cannot take
a role it was not granted by `prism-session` (the greeter's role is
`layer` + fullscreen, the launcher's is `layer` + popup, and so on).

### Buffers

- Format: **premultiplied RGBA8888**, u32 little-endian in R, G, B, A byte
  order, stride in bytes rounded up to 64. Defined once and tested.
- 1–3 slots per surface (`CreateSurface.buffers`, 2 by default), a
  `CreateBuffer` each. A client attaches any of its buffers and commits a
  serial; from then on `prismd` samples that buffer and no other, and
  nothing before the first commit. The buffer a commit replaces comes back
  in a `BufferRelease` after the first composite that no longer reads it;
  the buffer on screen is never released. A client never writes a buffer it
  has committed, so it draws the next frame into another, and its damage
  names what differs from the frame on screen.
- The surface is marked opaque (`SURFACE_OPAQUE`) when the client's theme
  is opaque, so the compositor does a straight copy over the damage;
  otherwise it blends.
- **No row origin.** A commit names a buffer and its damage, never an
  offset into it: `prismd` samples row `y` of the buffer as row `y` of the
  surface. A client that scrolls moves the pixels of its own buffer (one
  word-copied `Surface.move_rows_up`) and damages what changed. A ring
  buffer with a row origin on `Commit` was weighed and declined on the
  profile: the pixel move is 4.8% of a v2 scrolled line under KVM (4.4-5.3
  over three passes, 2.3% under TCG) against 63% for `prismd`'s blend
  ([`PROFILE_TERM.md`](PROFILE_TERM.md), "The two numbers M4.10 reads").
  The rule was a row origin at 10% or more. Revisit it only when a profile
  puts the move there, which takes the blend coming down first.

### The clipboard

The clipboard is a protocol offer/receive pair, after Wayland's
`data_device` (Aaron, #6605, 2026-12-18), not a store. prismd never holds
the bytes:

1. A client copies with `Offer { mimes }`, 1 to 8 mime types (text first:
   `text/plain;charset=utf-8`; images can follow without a protocol
   change). It keeps the data. The latest offer wins; the owner it
   replaced gets `SelectionLost`, and the owner's connection going clears
   the selection.
2. A client pastes with `Receive { mime }`. prismd makes a channel, grants
   one end to the owner, send-only, in a `SendSelection`, and the other to
   the asker, receive-only, in a `ReceiveReady`, and keeps neither.
3. The owner writes the bytes on its end as `MSG_CLIP_DATA` messages,
   then an empty `MSG_CLIP_END`, and closes it. The asker reads to the
   end (`api/clipboard.ritz`).

Policy stays minimal: prismd takes an `Offer` or a `Receive` only from the
client whose surface has the keyboard focus, so a background client can
neither read the clipboard nor replace it; a refused `Receive` gets
`ReceiveRefused { NotFocused }`. A client that asks more than 8 times in a
second, or whose own or whose owner's outbox is full, gets `Busy`.

Neither side waits: the client library moves a transfer along each time the
app polls, so a stalled peer never holds up its keys or its frames. A
transfer is capped at 16 MiB (`TooLarge`), and either side silent for 2 s, or
a transfer running past 10 s, gives `Stalled`; an owner closing before the
end gives `Broken`.

prismterm types a paste as the program on its pty expects one: line ends as
Enter, every other control character and every byte that is not UTF-8
dropped, and between the bracketed-paste marks (`CSI 200 ~`, `CSI 201 ~`)
when the program turned them on (`CSI ? 2004 h`). It goes in 1 KiB a turn, so
a program that is not reading holds up neither the terminal nor its keys. rzsh does, wherever `TERM` names a terminal that is not
`dumb`, and a pasted line end is a space there: nothing pasted runs before
the user presses Enter. There is no primary selection and no history.

### Accessibility

prismd serves the name `prism.a11y`, on which a program of the logged-in user
reads what the windows on show say of themselves: `/bin/prism-a11y`, for
`iris-mcp --prism` (`projects/iris/docs/DESIGN.md` §14.7). Reading another
window's text is a capability, and three things guard it:

- **The boot.** init gives prismd the name only when the boot line has
  `a11y=on` and the image has `/bin/prism-a11y`. The Makefile puts it in the
  developer's image alone, so a release has no endpoint to turn on.
- **CONNECT on the name**, which sshd's sessions hold. A program of the
  desktop session holds none, so an app can't read its neighbours.
- **The session's key.** prismd makes a random one when a session's window
  manager connects and sends it in `TreeKey`; prism-wm keeps it in the
  user's home (`~/.prism-a11y`, mode 0600). An ask without it is refused, so
  one user's login can't read another's desktop. The key dies with the
  session, and nothing is answered while the secure layer is up.

A connection carries one ask (`protocol/tree.ritz`). prismd answers one about
the desk itself, with the screen and its windows. For one about a window it
lends the connection to the app in `DescribeTree { surface, handle, check }`,
and the app's `Host` writes its tree there as JSON (`apphost/told.ritz`), so
no window's text passes through prismd. A client that is no Iris `Host`
writes an empty text, and its window has no tree. prismd takes the app's end
back when the asker hangs up, and after ten seconds at most.

### Configuration

`Configure` carries the size the WM chose. A client redraws at that size
and acks. The WM never waits synchronously on an ack for layout: it
computes geometry, sends `Configure`, and keeps going; a late ack only
means the client shows its old size for a frame.

### Size hints

`SetSizeHint` tells the WM the sizes a toplevel can be drawn at, in
logical pixels: its `min`, its `preferred` size and its `max`. Each is a
width and a height (u32 each on the wire); a `max` of 0 on an axis means
no limit on that axis. A hint that does not satisfy
`min <= preferred <= max` on both axes is refused (`BadSizeHint`). A
surface that never sends one has none: any size will do.
`types.hints.SizeHints` is the decoded form, and
`DisplayClient.set_size_hint` sends it. docs/TEMPEST.md §4 is the design.

The WM's policy (`wm.layout`):

- **Fixed size** (`min == max`, a calculator, a dialog): the window floats.
- **Resizable**: the window tiles. Its least size is its min, and never
  less than the minimum tile (`MIN_TILE_WIDTH` by `MIN_TILE_HEIGHT`). A
  split gives each child at least its least size along the split where the
  split's length can hold every child's; the other children share what is
  left by their weights. A split too short for them all (a display that
  shrank) keeps every least size and lets its last child run past the
  area's edge: tiles never overlap. `Alt+V` and a border drag stop where a
  tiled pane would drop below its least size.
- **A min its tile can't hold**: the newest such window floats and the rest
  are laid out again without it, until every tile holds its window.
- **Floating** windows are centred over the workspace at their preferred
  size, clamped to the workspace, and stacked above every tile and below
  the launcher: `places` lists the tiles first, then the floating windows
  in their order, the last on top. A floating window never moves a tile.
- Floating windows are in the focus order: Alt+Tab (and Alt+]) visits the
  tiles in their order, then the floating windows in map order, and
  Alt+Shift+Tab reverses it. In `full` the floating windows stay shown over
  the one tile shown. `configure_all` sends a floating window's rect
  through the same `SurfaceSink` as a tile's.

## Input and the mega key

`prismd` is the only reader of the input device. It tracks modifier state
and owns a **grab table** the WM registers:

- The WM claims the chord table (`input/chords.ritz`) with `ClaimChords`,
  naming its mega key by modifier bits; the table goes when the WM's
  connection does (`prismd/grabs.ritz`).
- A key matching a grab is consumed and sent to the WM as `GrabChord`.
- While the WM holds the **key grab** (`GrabKeys`, which only the holder of
  the chord table may ask for) every other key press goes to it as a `Key`
  and to no client. Releases still go where their press went, so a key held
  as the grab began does not stick down. The Secure Attention chord and the
  secure layer come before the grab, and the grab goes with the WM's
  connection. The grab is a message behind the chord that asks for it: a
  key struck before prismd reads the `GrabKeys` still goes to the client,
  and one struck before the grab's end is read still goes to the WM, which
  drops it.
- Everything else goes to the focused surface.
- Key repeats are flagged; a grab fires on the initial press only.

This keeps ALT chords from leaking into a terminal and costs no round trip
on ordinary typing.

The mega key defaults to **ALT** and is a value in `prismd`'s config.
`Alt+Space` and `Alt+Tab` can be swallowed by a host window manager in
some QEMU/GTK modes, and with `-nographic` there are no modifiers at all,
so it must be rebindable and the serial path needs either a prefix key
(e.g. `Ctrl-A`, as tmux does) or no desktop chords.

| Chord | Action |
|---|---|
| **Alt+Enter** | `prism-session` launches a terminal; the pane splits the selected one in the workspace's tiled tree, the new pane beside it, and takes focus |
| **Alt+Shift+Enter** | as `Alt+Enter`, the new pane below the selected one |
| **Alt+Space** | cycle the workspace layout: `tiled → vsplit → hsplit → bento → full → tiled`; the new layout's name shows over the tiles for 800 ms. A new desktop is `tiled`, and coming back to it restores its tree |
| **Alt+\\** | an alias of `Alt+Space`, for a host that keeps `Alt+Space` for its own system menu (Windows) |
| **Alt+Shift+Space** | *(reserved, not yet bound)* cycle the layout backwards; Shift reverses, as with `Alt+Tab` |
| **Alt+Shift+C** | *(reserved, not yet bound)* re-centre the focused floating window (WM_COMPONENTS.md §8 D5). Every float is centred today; the chord comes with D5's cascade |
| **Alt+]** | focus the next pane in the workspace's order, wrapping; `Alt+[` the previous. Focus never reorders the panes, in any preset |
| **Alt+Shift+]** | move the focused pane one place later in the order; `Alt+Shift+[` one place earlier. The focus follows it; the ends do not wrap, and in `bento` the first pane is the master. In `tiled` the order is the tree's leaves, left to right and top to bottom: the pane trades places with its neighbour there and takes that slot's size, and the tree's shape and weights stay as they were |
| **Alt+arrows** | focus the nearest tile across that edge of the focused one: of the tiles there, the one sharing the most of the edge, then the first in the order. Nothing happens at the edge of the workspace, from a floating window or in `full` |
| **Alt+Shift+arrows** | the focused pane trades places with the tile `Alt+`arrow would focus. The focus follows it and each slot keeps its size, as with `Alt+Shift+]` |
| **Alt+Tab** | an alias of `Alt+]`; `Alt+Shift+Tab` of `Alt+[` |
| **Alt+1..9, Alt+0** | switch to desktop 1..9, 10 |
| **Alt+`** | toggle the launcher |
| **Alt+V** | resize mode: select the pane's bottom border (else top, right, left); arrows (with Alt still held or not) move it one spacing step, Shift four; Alt+V again picks the next border; Esc or Enter leaves, and every other key is swallowed |
| **Alt+Shift+Q** | quit: log out. Every program the session started is stopped and the greeter comes back. Shift keeps `Alt+Q` a key a program can read |

Repeats of a chord are ignored, but for an arrow held in resize mode; in `full`, `Alt+]` and `Alt+[` change which
pane is shown.

Resize mode follows the focused pane. Hovering does not move the focus
while it is on (nor during a border drag), so the selected border stays
put while the pointer wanders; a click still focuses the pane it lands on.
When the focus moves, by a click or because the focused pane closed, the
new pane's first border is selected (bottom, else top, right, left), and
closing a pane that took the selected border away selects the focused
pane's first one. A pane with no border left ends resize mode, and keys
reach it again.

The mouse resizes too: within a few pixels of the gap between two tiles
(`tiled`, `vsplit`, `hsplit`) the pointer turns into a double arrow across
it, and a left drag from there moves that border with the pointer, stopping
at the same least tile sizes as `Alt+V`. The drag moves no focus.

The login opens an empty desktop: no terminal, the wallpaper, the desktop
dots and a clock (the wall clock's `HH:MM`, at the right end of the top
margin). A terminal closing, by `exit` or by its window closing, closes its
pane and never the session, even the last one; only **Alt+Shift+Q** logs
out. A console with no modifiers types the chords after `Ctrl-A`, as tmux
does: `Ctrl-A Enter` opens a terminal and `Ctrl-A Q` logs out.

## Window manager

`prism-wm` is a client that decides geometry, focus and stacking intent.
`prismd` executes: it composites, applies transforms, and routes input.

The `prism-wm` the session starts today (`src/prism_wm.ritz`) claims the
chords under Alt and acts on each of them. A terminal's surface has the
`Pane` role: buffers the size of the screen, so the WM can give it any
tile. prismd tells the WM each pane as it comes and goes (`PaneMapped`,
`PaneGone`; a WM that connects late hears of the panes already up), and
the WM's Desk (`wmd/desk.ritz`, over the tiling every prism WM shares,
`wm/tiling.ritz`: the layout tree, the ten desktops and their focus, with
`wm/actions.ritz` mapping the chords onto it) answers every
pane and every chord with the messages that show it: `Assign` puts a pane
on a desktop and says whether it is drawn (`full` draws one), `Place`
gives it its tile, which prismd applies by moving the surface and
configuring it to the rect within the buffers it granted, and
`FocusSurface` gives it the keyboard. `Alt+Enter` and `Alt+Shift+Enter`
ask the session for `launch prismterm` on the WM's session-control line,
and the pane joins the tree, beside or below the focus, when its surface
arrives; a desktop chord sends `SwitchTo` before the new desktop's panes.
prismd forwards each toplevel's `SetSizeHint` as `ToplevelHint`; a fixed
hint floats the window, a pane through the Desk and any other toplevel
through `wmd/placer.ritz`, framed (Chrome, below). `` Alt+` `` shows the launcher
(`wm/launcher.ritz`) on the WM's resident popup surface (`wm/resident.ritz`); the row chosen there
goes to the session as `launch <id>`, `open <path>` or `run <line>`
(`wmd/launch.ritz`). Every one of these
messages is the WM's alone: prismd refuses it from any other connection.

`Alt+V` puts the Desk in resize mode ("Input and the mega key"): the WM
takes the key grab, so the arrows, Escape and Enter reach the Desk and no
terminal, and gives it back when the mode ends. An arrow answers with a
`Place` for the tiles it changed and no others. An arrow with Alt held is
a chord and moves the border all the same; prismd sends its repeats to the
WM as keys. Any chord but those and `Alt+V` ends the mode and then acts.

A chord that cycles the layout (`Alt+Space`, `` Alt+\ ``) shows the new
layout's name at the centre of the screen for 800 ms after the last one
(`wm/layout_osd.ritz`, which the v1 session shares). The WM draws it on an
`overlay` surface made at start (`wmd/overlay.ritz`), so the keys and the
pointer stay with the tiles under it: a new name is a commit, a `Place` that
crops the surface to it and an `Assign` that shows it; expiry is an `Assign`
that hides it. The WM waits no longer than the name has left.

The WM names the borders of the shown desktop with `SetBorders`: each
border's gap, and the colour the selected one is marked in. prismd draws
the mark above the windows and works the pointer over a border
(`prismd/borders.ritz`): within a few pixels of the gap the pointer is the
double arrow, and a left press there goes to no client. From that press to
its release every sample goes to the WM as a `BorderDrag`, which moves the
split in the shared `wm/tiling.ritz` and answers with `Place`. A window
floating over the gap, a popup, a client holding the pointer and the secure
layer each keep the pointer from the border, and a lock ends a drag. Of the
samples one turn of the WM reads, only the last moves the border, so a
terminal redraws once for them. The Desk also learns from `SurfacePressed`
which terminal a click selected, so a split or a resize acts on that one.

`Alt+Shift+Q` (log out) has the WM send `log-out` on its session-control
line. The session takes it from the WM alone and ends the login's job, as
when the last program exits (Login hand-off, step 8).

### Chrome

The WM draws each floating window's chrome itself, so a hung client still
has a working close button and a client that links no Iris still gets a
title; prismd learns no text. prismd tells the WM each toplevel's title
(`ToplevelTitle`, from `CreateSurface` and each `SetTitle`, replayed to a
WM that connects late) and when a toplevel other than a pane goes
(`ToplevelGone`). For a window it floats, the WM (`wmd/frames.ritz`) makes
a title strip: an Iris app (`wm/chrome.ritz`: the title, truncated to fit,
and a close button) on a surface of the WM's own, `Place`d directly above
the client and as wide. The strip and the client float as one column,
centred, and the client keeps exactly its fixed size. The ring round the
window is a `SetFrame`, which prismd paints: the focus colour while the WM
last gave the window the keyboard (it floats with it, and a press on its
strip gives it back), muted once the Desk focuses a pane. The strip's
pointer samples reach the WM as any client's do; a click on the close
button sends `RequestClose`. A close left unanswered for
`CLOSE_ACK_TIMEOUT_MS`, or a second click while the client is at its own
prompt (it acked), turns the button into **Force quit**
(`wm/closing.ritz`), whose click sends `force-quit <pid>`. The strip goes
with the client's surface. Panes are framed by their tiles, which the
terminal draws.

### Closing a window

The WM closes a client's toplevel in two steps, neither of which trusts the
client. It sends `RequestClose { client, surface }`; prismd sends `Close`
for that surface to the connection holding it (`prismd/close.ritz`) and
drops the request when it comes from any connection but the WM's, or names
a surface nobody holds. A client that is alive answers with `CloseAck`,
which reaches the WM as `CloseAcked`, and destroys the surface when it is
ready. A client that never answers is hung: the WM sends `force-quit <pid>`
on its session-control line, and the session tears that child down as if it
had exited (revoke its display connection, kill, reap; `broker/session.ritz`),
ending the login if it was the last user's app. The session refuses a
force-quit from any line but the WM's, and of any pid it did not launch,
and logs the reason.

### Layout tree

A workspace is a recursive tree, not an enum, stored flat in preorder
(`wm/splits.ritz`): a split's cell is followed by its children's subtrees,
one after another, and every cell carries a weight, its share of its
parent split against its siblings'.

```ritz
pub enum Cell
    Split(SplitDir, i64)    # a split, and how many child subtrees follow it
    Leaf(SurfaceId)         # one pane

pub struct Splits
    cells: Vec<Cell>        # preorder; empty for a workspace with no pane
    weights: Vec<f32>       # one per cell, in step with `cells`
```

`tiled` is the workspace's own tree (`wm/splits.ritz`), edited rather
than rebuilt: a new pane replaces the selected leaf with a split of the
old pane and the new one, and a closed pane's split collapses into its
sibling. The workspace keeps it through the other presets, and every new
pane joins it whichever preset is shown. `vsplit` and `hsplit` are root
presets; `bento` is a fixed tree (1 fills,
2 side-by-side, 3 = master left with two stacked right, 4 = 2×2, 5+ =
two balanced rows) over the panes in their order, so the first pane is
the master and only `Alt+Shift+[`/`]` and `Alt+Shift+`arrows change which; `full` is a flag that
shows one leaf and keeps the others alive and configured.

A resize (`Alt+V`, or a pointer drag on a gap; "Input and the mega key")
changes weights and nothing else, so it needs no protocol change: prismd
sees only new `Place`s. In `tiled` it edits the tree's weights. `vsplit`
and `hsplit` share one flat list of weights per desktop, one per pane in
the panes' order, so a resize in one shows in the other; a new pane joins
it at an equal share. `bento` and `full` have no border to move, and a
resize there does nothing. Floating windows sit
outside the tree (see "Size hints").

### Desktops

Ten workspaces, each with its own tree and focus. Switching sends
`SwitchTo(desktop, transition)` to `prismd`, which owns the execution:

- each workspace is a scene subtree: the WM puts a client's surface in one
  with `Assign(client, surface, desktop, visible)` (a client may put its
  own with `SetDesktop(surface, desktop)`), and a surface in none (a layer,
  the cursor) is drawn on every desktop;
- a transition is a transform on the outgoing and incoming subtrees;
- a 2D slide, fade or both moves the two subtrees' transforms;
- the carousel (`prismd/carousel.ritz`, the WM's default) renders each
  workspace it shows to an offscreen RGBA texture, puts the ten on the
  faces of a decagonal cylinder and turns it the short way round, the
  faces drawn in perspective by the software rasteriser.

Every scene node carries a 4×4 transform **from the first protocol
version**, so the carousel is one more transition code on the same
SwitchTo. The 2D path uses the affine subset; a carousel face samples its
texture through the inverse homography.

## Terminal

One `prismterm` per pane. It owns the pty, the shell, the VT parser, the
cell grid, the scrollback and its RGBA surface. The compositor knows
nothing about cells, cursors or escape sequences. A terminal crash kills
one pane.

### Rendering

Cells remain the source of truth. Rasterisation is per **row strip**:

1. Rasterise a visible text row into its own RGBA strip when that row
   changes.
2. Scrolling reuses the rows still on screen and rasterises only the rows
   that enter. v1 turns a ring of strips and moves no pixels; `prismterm`
   moves its buffer's rows up in one word-copied pass and then rasterises
   the entering rows (no row origin: see "Buffers" above). The move is
   within the client's own buffer, which holds only the pane in
   premultiplied RGBA, so no composed backdrop moves with the text.
3. Cache glyph coverage per (face, codepoint) in an atlas. For an opaque
   theme, precomposite foreground over background into the strip; never
   blend per pixel in the paint loop.
4. Mark rows dirty from cell writes; coalesce into damage rects; send the
   damage with the commit. The cursor is a one-cell damage rect.
5. Store the surface as premultiplied RGBA. A semitransparent theme then
   just works: `prismd` blends the whole surface over the wallpaper.
6. Batch: drain the pty until `EAGAIN` or a 64 KiB budget, parse the
   batch, paint once. Never repaint per character or per read.
7. Counters: bytes parsed, cells changed, strips rasterised, rects
   composited, frame milliseconds. A bench streams ~100 MB through a pane.
   The budget is enforced in CI.

Scrollback stores cells, not pixels. In v1 only visible rows hold strips:
the viewport is a ring of `rows` strips (`session/strips.ritz`), each tagged
with the line it belongs to and that line's revision. In `prismterm` the
renderer keeps a record of what each of its buffers shows, row by row. In
both, a one-line scroll rasterises one row.

## Launcher

The launcher is hosted in `prism-wm`, not a process of its own. prism-wm
makes its surface once, at start, with the `popup` role, and shows and
hides it with `Assign` rather than destroying it (`wm/resident.ritz`); its
buffers stay mapped and its file index stays built between shows, so
`Alt+\`` maps it in one frame, focused. Pressing the chord again or `Esc`
hides it; a button press outside it hides it too: prismd stacks every
popup above the other surfaces and sends a shown popup's owner `Close` when
a press lands anywhere else (`prismd/popups.ritz`). The "Open with" chooser
takes the launcher's place on the same surface.

prism-wm has **no spawn authority**: Enter sends a launch request to
`prism-session` on the WM's session-control line.

### Sources, ranked

1. **Registered apps** — `Terminal`, `Doom`, `Buddhafinger`, browser.
2. **Executables on `PATH`** (`/bin`).
3. **Files**, from a small path index.
4. **Fallback** — anything that looks like a command line runs in a
   terminal.

Results update asynchronously; the field never blocks on a search.

Apps and programs are ranked by a fuzzy subsequence score: a prefix, a run
and a word start score higher, a gap lower (`src/launcher/rank.ritz`). The
registry and its built-ins are `src/broker/registry.ritz`, the one parser
prism-session spawns from and the launcher ranks; the `/bin`
listing is `src/launcher/executables.ritz`.

### File search

The launcher's host holds the file index (`src/index/indexer.ritz`): on
the desktop that is the session's workspace, which starts the walk the
first time Alt+` shows the launcher and walks a bounded number of entries
per turn over a bounded set of roots (`/bin`, `/test`, `/home`, `/var`,
`/share`). Harland has no inotify, so the index is explicitly refreshed
rather than watched. Each change to the field issues a `Search(prefix,
limit)` with a generation (`src/index/launcher.ritz`); the host answers it
once the index is built and the launcher applies the answer to the search
it is for. A missing or building index is not an error: the launcher keeps
its apps and `PATH`, and its files join the rows when the answer comes.

### What Enter does

| Selection | Action |
|---|---|
| App | `prism-session` spawns it; GUI apps get a display connection, terminal apps get a pty |
| Executable | spawn in a new terminal pane |
| Directory | not listed |
| File | the session-control request `open PATH`: `prism-session` spawns the app registered for it. The single-process desktop, with no `prism-session`, runs that app on the file in a new pane |
| Command line with arguments or no match | the session-control request `run LINE`: `prism-session` starts the registry's terminal as `prismterm --hold -e LINE`, which runs `rzsh -c LINE` and keeps what it printed on the screen until a key is typed; a line that leaves the screen blank, as a full-screen program does, closes its pane when it exits. The single-process desktop runs the same `rzsh -c LINE` in a new pane |

`Ctrl+Enter` on a file opens the **"Open with"** chooser instead of the
default handler. The chooser lists handlers registered for the file's
extension first, then every registered app.

## Opening files, and Buddhafinger

`prism-open PATH` is the single entry point for "open this file":

1. read the handler registry (`/etc/prism/apps.conf`, then the installed
   packages' `/etc/prism/apps/*.conf`; line-oriented:
   `id | name | exec | accepts | role [| launch [| caps [| elevate]]]`;
   `broker/registry.ritz`);
2. match the path's extension to a handler: the first app registered for
   the exact extension, else the first that takes any file (`*`), else
   ask: nothing is sent and the caller shows the chooser
   (`Registry.handler_for`, `Registry.chooser`);
3. send the session-control line `open --with APP PATH` to
   `prism-session` (`broker/request.ritz`; the client is
   `open/client.ritz`);
4. the session spawns the handler on the file with the right capability
   bundle: `EXEC PATH`, or `prismterm -e EXEC PATH` for a terminal app.

`prism-open` holds no authority. From a shell in a Prism terminal,
`/bin/prism-open FILE` (also installed as `/bin/open`; `open/command.ritz`)
resolves FILE against the working directory and reaches the same path
through that terminal: it prints the request as the OSC 5466 quoting the
token the terminal handed its shell, and prismterm relays it on the
session-control endpoint it was spawned with (`open/terminal.ritz`,
`term/control.ritz`). `open --with APP FILE` skips the registry; the
session checks the app. The path is the rest of the line, so it may hold
spaces; a tab or other control byte in it is refused before it is sent.
It exits 0 once the session is asked, 1 when no app is registered for FILE
(the apps `--with` can name are listed) or the request failed, and 2 for a
bad command line or outside a Prism terminal.

Defaults: source and text files → `buddhafinger`; directories → a
terminal at that directory; unknown → the chooser.

### Buddhafinger's two drivers

Buddhafinger already separates its core from its platform: `core/editor`
and `core/paint`'s `Painter` are platform-agnostic, and
`platform/harland.ritz` / `platform/linux.ritz` only provide the loop, the
keys and the output.

- **v1, terminal driver (today).** `prismterm -e "buddhafinger FILE"`.
  Zero new code; works over the pty; colors from SGR.
- **v2, graphical driver (`platform/prism.ritz`).** A `direct` app: the
  session grants it a display connection on stdin, and it creates a
  `toplevel`, rasterises the `Painter`'s rows into an RGBA surface
  (`platform/window.ritz`, `platform/raster.ritz`), takes keys from the
  seat and its size from `Configure`. No pty, no escape round trip and
  no winsize race; real colors, mouse selection and multiple windows
  become possible. `buddhafinger FILE` runs this way in a session, whether
  `prism-open` started it or a shell; `bf FILE` stays the terminal driver.
  The `apps` stage of `test_prism_boot.sh` opens a file with `prism-open`
  and edits and saves it in the window.

`prism-open` does not care which driver runs.

## Application precedent

There is no special path for DOOM or the browser:

- buffer mode is the primary protocol (create surface, attach buffer,
  damage, commit, frame callback);
- command mode remains for tiny clients and remote display;
- DOOM is a `fullscreen` client at an integer scale with letterboxing;
- the browser is an ordinary `toplevel` with multiple surfaces later;
- the compositor drives ~60 Hz, sends frame callbacks only to visible
  surfaces, and bounds the rate. Pacing is a timer until a real vsync or
  virtio-gpu page flip exists;
- clients render CPU-side into SHM now; GPU grants are a later backend,
  and clients still never touch the scanout.

This fixes today's `fb_epoch` model, where any child that maps the frame
steals the screen.

## Harland prerequisites

Verified against the tree at the time of writing.

| Gap | Today | Needed |
|---|---|---|
| Channel endpoints | A parallel integer table owned by pid (`ipc/syscall.ritz`); `sys_cap_grant` cannot move one | Fold endpoints into the capability table (`CAP_TYPE_CHANNEL`, SEND/RECV) so grant, revoke and inherit work uniformly |
| SHM creation | `shm_create` is kernel-internal; userspace has only `ShmMap` (227) | `shm_create(size, rights) -> CapHandle` (grantable), plus ritzlib wrapper |
| Spawn with caps | Landed (#5550): `spawn_io` carries a `SpawnCaps` seed list; children inherit only CHANNEL/NAMESPACE/RESOLVER ambiently | Explicit capability list at spawn; no ambient DISPLAY |
| Display authority | Landed (#5550): `cap_inherit_ambient` no longer copies `CAP_TYPE_DISPLAY`; init seeds it to the display server at spawn | Seed DISPLAY to init only; grant to `prismd` explicitly; never inherit |
| Input authority | `InputPoll` (50) / `InputRead` (51) are ungated | `CAP_TYPE_INPUT`; the unlock client and `prismd` hold it, no one else |
| Storage unlock | The plain build's `kfs_mount` runs at kernel boot, before any process exists | `CAP_TYPE_BLOCK` and `BlockKeyInstall`; mount deferred until the `unlock` client has installed the volume key |
| Cap transfer over IPC | `MSG_FLAG_CAPS_FOLLOW` is defined, not implemented | Not needed for v1: grant the SHM handle by pid; implement later for generality |
| Process limit | `MAX_PROCS = 32` | 128 |
| PTY limit | `PTY_MAX = 8` | 64 |
| Control queue depth | 16 messages of 4 KiB per channel | Fine for control; pixels never go through it |
| vsync | none (GOP blit) | timer pacing first; page flip / virtio-gpu later |

## Milestones

| Milestone | Goal | Gate |
|---|---|---|
| **M0** | Harland prerequisites above | QEMU: a parent grants a channel and an SHM buffer to a child; the child reads it; display and input are gated |
| **M1** | Split the boot session: `prismd` + one fullscreen `prismterm` | `make prism` boots to a shell in a terminal surface |
| **M2** | Greeter and `prism-session` hand-off | boot → login → terminal; logout returns to the greeter |
| **M3** | `prism-wm`: layout tree, focus, the ALT chords, ten desktops, the wallpaper | every chord in the table works once, and repeats are ignored; selecting a pane never reorders the tiles, and moving one stops at either end; `mode=prism` boots the split session again |
| **M4** | Terminal performance and alpha | streaming bench meets its budget; a semitransparent theme composites correctly |
| **M5** | Application precedent: DOOM and the browser as clients | DOOM fullscreen at native scale; two clients composited |
| **M6** | Launcher, file index, `prism-open`, Buddhafinger graphical driver | `Alt+\`` finds a file, opens it in the chosen app, starts DOOM and runs a command line, on `mode=prism-v2` (`test_prism_boot.sh`'s `launch` stage) |
| **M7** | Carousel and GPU | workspace transitions render offscreen; virtio-gpu page flip |

M0 is first because every later slice depends on clients holding real
capabilities. Building M1 on ambient DISPLAY inheritance would bake in the
wrong shape and have to be undone.

## Acceptance

Each milestone ships with a QEMU gate and tests at the lowest layer that
can hold it:

- pure tests for the layout tree, chord matching, protocol encoding,
  damage merging, row-strip mapping, registry matching and launcher
  ranking;
- mock-backend compositor tests for z-order, damage and transforms;
- a Harland integration test for capability grant and revocation;
- a boot gate that asserts the screen, not just the exit code: the
  existing `indium/tools/test_prism_boot.sh` pattern, extended per
  milestone.
