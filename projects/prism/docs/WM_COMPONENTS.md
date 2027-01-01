# prism-wm: component apps on Iris flex

Status: **design (T0), decided.** §8 records the decisions; T1-T3 (§7)
build on them.

This is prism-wm (`src/prism_wm.ritz`, `src/wmd/`, `src/wm/`), Prism's window manager,
extended with two things it doesn't have today: apps that are
[Iris](../../iris/docs/DESIGN.md) components in their own processes, and a
workspace laid out by Iris's own flex engine. The WM decides where every
window goes. An app never positions itself: it draws at the size it's
configured to, and it says how big it likes to be through a size hint.

Tempest (`projects/tempest`) is the web browser, not the WM (§8 D1). To the
WM it is one more client.

Read first: [ARCHITECTURE_V2.md](ARCHITECTURE_V2.md) (the process model and
the display protocol) and Iris [DESIGN.md](../../iris/docs/DESIGN.md) §4
(the programming model) and §5.6 (prism-wm on the same engine).

## 1. A component app

A **component app** is an Iris `App<M>` (DESIGN.md §4.1) running as its own
process, holding a display connection and nothing else, and mapped as one
`toplevel` surface.

| It has | It doesn't have |
|---|---|
| a display channel to prismd, granted at spawn | `CAP_SPAWN`, `CAP_INPUT`, `CAP_DISPLAY` |
| the `toplevel` role (and `popup`, if it has menus) | the WM role, `layer` or `fullscreen` |
| its state, `view` and `update` | a position, a stacking order or a grab |
| a size hint (§4) | a say over its final size |

Its `main` is one call, `iris.ui.run(app)`. The runner owns the display
connection: it turns `Configure` into a layout at that size, input events
into `Msg` values, `Effect.Close` into `DestroySurface`, and a damage set
into `Attach` and `Commit`. App code sees none of the protocol.

**Why a process per app:** the capability split in ARCHITECTURE_V2.md holds
only if an app can't reach anything it wasn't granted, and a crash is one
window. In-process components (one WM process hosting every app's tree)
would put every app's state in the WM's address space and make the WM's
grants every app's grants.

## 2. The lifecycle

```
apps.conf ─► launcher ─► prism-session ─► app process ─► prismd ─► prism-wm
 registry     LaunchRequest   spawn with     Connect,       records,     place: tile
 entry                        display grant  CreateSurface, forwards     or float,
                                             SetSizeHint,                Configure
                                             first Commit
```

1. **Registry entry.** An app is one line of `/etc/prism/apps.conf`, or of
   the file an installed package brings
   ([`PACKAGES.md`](../../indium/docs/PACKAGES.md) section 2.4):
   `id | name | exec | accepts | role | launch`, with role `toplevel`
   ([`broker/registry.ritz`](../src/broker/registry.ritz) parses it; the
   launcher ranks the same entries). `launch` may be left out (a `terminal`
   role defaults to `pane`, every other role to `direct`): `pane` runs `exec` in a new
   terminal pane, `direct` spawns it as its own client (§8 D7).
2. **Launch.** The launcher sends a `LaunchRequest` and nothing else; it
   has no spawn authority ([`wm/launcher.ritz`](../src/wm/launcher.ritz)).
   Today the request is a command line, and prism-session runs it in a new
   terminal pane ([`session/launch.ritz`](../src/session/launch.ritz)). A
   registered app's request names its registry `id` instead, so the session
   launches it as its entry says: a `direct` app is spawned with its
   registered role rather than under a terminal (T3).
3. **Spawn.** prism-session starts `exec` with an explicit capability list
   (#5550): one display channel and its grants. prismd learns them with
   the channel ([`prismd/peers.ritz`](../src/prismd/peers.ritz)'s
   `ClientEnd`): whether a layer it creates covers the output, and whether
   it holds the WM authority that `Place`, `FocusSurface`, `Assign`,
   `SwitchTo`, `SetFrame`, `SetBorders`, `ClaimChords` and `GrabKeys` need.
4. **Create.** The runner sends `Connect`, `CreateSurface(app_id, title,
   Toplevel, width, height, flags)` with its preferred size, then
   `SetSizeHint` (§4). The surface exists but isn't shown. `flags` has
   two bits so far: `SURFACE_MODAL`, sent with the `parent` surface it is
   modal over (§9), and `SURFACE_OPAQUE`; the chrome opt-out (§8 D2) will
   be the next.
5. **Map.** A surface maps at its **first `Commit`**, not at
   `CreateSurface`. By then the WM has the hint, so it places the window
   once: a fixed-size app never flashes as a tile before it floats.
6. **Configure.** The WM picks the rect (§3, §4) and sends `Configure(width,
   height, scale, serial)`. The runner lays out at that size, commits, and
   sends `AckConfigure`. The WM never waits on the ack (ARCHITECTURE_V2.md,
   "Configuration"); a late one shows the old size for a frame.
7. **Close.** The close button (§5) or a chord makes the WM send
   `Close(surface)`; what follows is §5.1. A process that exits or crashes
   is the same to the WM: prismd's `disconnect` drops its surfaces, and the
   WM removes the window and gives focus to the window focused before it.

An app window closing is never restarted. That rule belongs to terminal
panes ([`wm/panes.ritz`](../src/wm/panes.ritz)): a desktop's last terminal
restarts, but an empty desktop is a valid one (`wm/tiling.ritz`).

## 3. Tiling as Iris flex

A workspace is an `iris.core` box tree whose leaves are client surfaces
(DESIGN.md §5.6). The WM uses `iris.core` layout only; it builds no widgets
for the tiles. Today's tree in [`wm/layout.ritz`](../src/wm/layout.ritz)
maps onto it one for one:

| Preset | Today | As `iris.core` |
|---|---|---|
| Tiled | the workspace's `wm/splits.ritz` tree: nested `Split(Columns)` / `Split(Rows)`, each child with its own weight (an equal share when it opens; a resize moves it) | the same nesting of `row`s and `column`s, each child `.grow(weight)` |
| Vsplit | one `Split(Columns)` over the panes in order, each pane weighted by the desktop's flat list, which Vsplit and Hsplit share | `row().gap(GAP)`, each leaf `.grow(weight)` |
| Hsplit | one `Split(Rows)`, weighted by the same list as Vsplit | `column().gap(GAP)`, each leaf `.grow(weight)` |
| Bento | fixed trees: 1 fills, 2 side by side, 3 a 2:1 master and two stacked, 4 a 2×2, 5+ two balanced rows | the same nesting: `row` of a `.grow(2)` master and a `column`; a 2×2 `grid`; 5+ a `column` of two `row`s |
| Full | every leaf at the whole area, only the focused one visible | `stack()`: every leaf fills it, the unfocused ones hidden |

Bento stays nested flex, not a grid, for 3 and 5+: its cells don't line up
on shared tracks, and the nesting is what `bento()` builds today. Bento and
Full refuse a resize: their shapes are fixed.

The workspace root is a `stack` of two layers: the tiled tree, and a
floating layer that places each floating window (§4). A leaf's
`.min_w`/`.min_h` come from its window's hint, so flex does the "respect min
size where the split allows" work and the WM does no arithmetic of its own.

**Relation to Iris I6 (#5756).** I6 replaces `child_rects`' arithmetic with
`iris.core.layout` and keeps `places()` and `configure_all` exactly as they
are; `test_wm_layout.ritz`, unchanged, is its gate. So `iris.core` has to
reproduce today's pixels: the gap clamped when panes are narrower than
`GAP`, and the rounding remainder left to the last children. prism-wm
doesn't wait for I6: T1 puts the floating layer beside today's tree, behind
the same `Place` list, and I6 later folds both into one `iris.core` tree.
Whichever lands second does the merge.

## 4. Size hints and floating

A new client message, sent by the runner after `CreateSurface` and again
whenever the app's hint changes:

```
SetSizeHint    u32 surface, u32 min_w, u32 min_h, u32 pref_w, u32 pref_h,
               u32 max_w, u32 max_h
```

All sizes are logical pixels (Iris units, scaled per surface); `max` of 0 on
an axis means unbounded. **Fixed size** is `min == max` on both axes. No
hint means min 0, preferred from `CreateSurface`, max unbounded: today's
terminals and DOOM need no change.

The app doesn't write pixel sizes (§8 D3). Iris measures the root node
(DESIGN.md §5.5): min is the min-content size, preferred is the max-content
size. Two defaulted methods on `App<M>` refine that:

- `fn resize(self: @Self) -> Resize`, `Resize.Free` by default. An app that
  must not resize returns `Resize.Fixed`, and the runner sets min and max to
  the preferred size.
- An optional preferred size **in theme units**, never pixels, for a
  text-heavy app whose max-content size means nothing (an editor wants about
  80 columns by 40 lines of body text, not one line as wide as its longest
  paragraph). The runner converts it with the theme's type and spacing
  tokens; T3 settles its exact shape.

The calculator's size then comes from its button grid and the theme's
tokens, and rescales with them.

**What floats.** A window floats when any of these holds:

- it is fixed size;
- its min size doesn't fit the tile it would get;
- it is a `popup` (positioned by its parent; it never enters the tree).

Everything else tiles. Which windows float is the WM's rule from the hint,
not the app's choice: an app asks for a size, never for a placement. A
user's "float this tile" toggle comes later (§8 D8).

**How a floating window sits.**

- At its preferred size, clamped to `[min, max]` and to the workspace area.
- **Cascaded** (§8 D5). The first float on a desktop is centred over the
  workspace. Each next one is offset from the last by one theme spacing
  step, right and down, so every title strip stays visible; an offset that
  would leave the workspace starts the cascade again from the centre.
- **Alt+Shift+C** re-centres the focused float (§8 D5). It is not
  Alt+Shift+Space: that chord is reserved for cycling the layouts
  backwards, as Shift reverses Alt+Tab.
- *Shipped so far:* every float is centred; the cascade and Alt+Shift+C
  are not built yet, and the chord is unbound.
- Stacked above every tile and below the launcher's layer. Floats belong to
  a desktop, as tiles do (`SetDesktop`), and switch with it.
- Mapping or closing a float never moves a tile, and Alt+Space reflows only
  the tiles. In `Full`, floats stay drawn over the shown tile.
- A newly mapped float takes the focus. Alt+Tab visits the tiles in the
  workspace's order (ARCHITECTURE_V2.md), then the floats in map order;
  Alt+Shift+Tab reverses that.
- `configure_all` delivers float rects through the same `SurfaceSink` as
  tiles, so the protocol side and the test mock stay one caller.

## 5. Chrome

Chrome is each toplevel's title, focus ring and close button. Either the WM
draws it (server-side) or every app draws its own (client-side).

| | WM-side | Client-side |
|---|---|---|
| A hung or crashed app | still has a working close button | has none |
| Non-Iris clients (prismterm, DOOM, the browser) | get chrome for free | each draws its own, or goes without |
| Focus ring | follows the WM's focus with no round trip | waits for a `Focus` message and a repaint |
| Title spoofing | the WM shows the `app_id` it launched | an app can draw any title it likes |
| Resize | two surfaces move together | one surface |
| App-specific title bars (tabs, toolbar) | not possible | possible |

**Decided: the WM draws the chrome, from Iris components** (§8 D2). The
first three rows are why: the user's way out of a window must not depend on
that window's process, and a WM for terminals and DOOM can't assume every
client links Iris. `CreateSurface`'s reserved `flags` (§2) leave room for a
later client opt-out, for an app that needs tabs in its title.

How it's drawn:

- **The focus ring** is a per-surface frame attribute that prismd paints
  when it composites the surface: rim colour, width and corner radius, set by
  the WM with a WM-only `SetFrame(surface, rim, width, radius)`. It is what
  [`session/chrome.ritz`](../src/session/chrome.ritz) paints by hand today,
  moved to the compositor. It costs no buffer and is repainted on a focus
  change with no client involved. On the wire it is `SetFrame(client,
  surface, rim, width, radius)`: surface ids are per connection, so the WM
  names the client as `PointerEntered` does. The ring sits outside the
  surface's rect. The colours come from the Iris theme
  (DESIGN.md §6.3): `focus_ring` when focused, `Tone.Muted` otherwise.
- **The title strip** is a small WM-owned surface above each window, drawn
  by `iris.ui` like any other Iris surface: a `row` holding the title `text`
  (`.grow(1)`, `.truncate(Truncate.End)`) and a close `button` that emits
  `WmMsg.Close(surface)`. Its height comes from `Type.Small` and `Space.S`,
  not a constant. Each window's place is a column of its strip and its
  client (`wm/chrome.ritz`, `framed`): the strip takes the place's top and
  the client is configured to the rest, so the tiling itself is unchanged.
  A hidden window keeps the strip's room, so showing it resizes nothing.
- **Strips on every window**, tiles and floats alike (§8 D6). In `Full`
  only the shown window's strip is drawn. Strips off for tiles becomes a
  theme option later.

T2 (#5842) builds the strip and the frame: `wm/chrome.ritz` (`TitleStrip`,
`Chrome`, `arrange_chrome` and `handle_chrome` over a `ChromeSink`, the
chrome's counterpart of `SurfaceSink`), `types/frame.ritz`, and prismd's
`SetFrame` and ring (`prismd/ring.ritz`).

### 5.1 Closing

An app may intercept a close (§8 D4), and a hung app must still be
closable. The protocol separates "the request arrived" from "the app
agreed":

1. The WM sends `Close(surface)`. The Iris runner answers `CloseAck(surface)`
   at once, before the app's code runs, so the ack proves only that the
   process is alive and reading.
2. The runner offers the close to the app as an optional `fn on_close(self:
   @Self) -> Option<M>`. `None`, the default, closes: the runner answers
   `Effect.Close`, sends `DestroySurface` and exits. `Some(msg)` hands the
   app a message, typically one that shows an "unsaved changes" prompt.
3. **No ack within about 2 s** means the app is hung: the WM offers the
   user a force-quit, and prism-session ends the process only if the user
   takes it.
4. **A second close click while the app's prompt shows** offers the
   force-quit too. An app that dismisses its prompt and stays open asks
   the host for `cancel-close` (`Effect.Request`); the host acks again, and
   a second `CloseAcked` makes the WM forget the request, so a later click
   only asks again.
5. The WM never kills an app on its own. An app waiting at a prompt has
   acked; it is not hung, however long the user leaves it.

T3 (#5843) builds the runner's side (`src/apphost/run.ritz`) and the WM's
timer (`src/wm/closing.ritz`); T2's close button sends the `Close`. The ack
is client op 15, `CloseAck u32 surface`; prismd forwards it to the WM
connection as server op 16, `CloseAcked`. T3b (#6318) wires them: `Chrome`
holds the `Closing` tracker (`handle_chrome`, `chrome_close_acked`,
`chrome_expire_closes`, offers go out through `ChromeSink.offer_force_quit`),
`DisplayClient.take_close_acked` hands the WM its acks, and the desktop sends
the launcher's direct choices to the session as `launch <id>`
(`session/launches.ritz`).

## 6. Worked example: the calculator

The calculator (`projects/calc`, #5845) is fixed size and floats.

```
calc | Calculator | /bin/calc | | toplevel | direct
```

1. Alt+` opens the launcher; `calc` ranks Calculator first; Enter sends
   a `LaunchRequest` naming `calc`.
2. prism-session spawns `/bin/calc` with a display channel and a
   `toplevel` grant. `main` is `iris.ui.run(Calculator.new())`.
3. The runner builds the first `view`: a display row over a 4×5 `grid` of
   buttons, sized by theme tokens. It measures the root at, say, 320×480
   logical px, sees `resize()` return `Resize.Fixed`, and sends
   `CreateSurface("calc", "Calculator", Toplevel, 320, 480, 0)` then
   `SetSizeHint(320, 480, 320, 480, 320, 480)`.
4. The first `Commit` maps it. The WM reads min == max: it floats, and as
   the first float on the desktop it is centred.
   - On a 1280×800 screen at scale 1 it is centred at (480, 160) and
     configured 320×480 at scale 1.
   - On a 3840×2160 screen at scale 2 the logical workspace is 1920×1080;
     the rect is (800, 300, 320, 480) logical, configured 640×960 at scale
     2.

   The tiles behind it don't move. It takes the focus; the WM sets its frame
   to the accent rim and maps its title strip, "Calculator" and ×. A second
   calculator would open one spacing step right of and below it.
5. Typing `12*3` and Enter goes to the focused surface; the runner turns
   each key into a `Msg` through calc's key map, `update` runs, and only the
   display row is damaged and committed. It reads 36.
6. A click on × makes the WM send `Close`. The runner acks it, calc has no
   `on_close`, so the default answers `Effect.Close`; calc sends
   `DestroySurface` and exits. The WM drops the float and its strip, and
   focus returns to the tile that had it.

Nothing in calc names a pixel, a position or a protocol message.

## 7. Order of work

| Card | What | Waits on |
|---|---|---|
| T0 #5840 | this document | — |
| T1 #5841 | `SetSizeHint`, the floating layer with its cascade and re-centre chord, focus and Alt+Tab over floats | T0 |
| T2 #5842 | chrome: the title strip on `iris.ui` on every window, `SetFrame` and the focus ring from the theme, the close button | T0, Iris I3 #5753 |
| T3 #5843 | the component-app host: `iris.ui.run`, `Resize` and the theme-unit preferred size (D3), `CloseAck`, `on_close` and force-quit (D4), launch by registry id with the merged registry and its `launch` field (D7) | T0, Iris I3 #5753 |
| Iris I6 #5756 | the workspace tree computed by `iris.core`, floats folded in | Iris I4 #5754 |
| Calc C1 #5846 | the calculator engine, host only | — |
| Calc C2 #5847 | the calculator view on `iris.ui` | Iris I3, C1 |
| Calc C3 #5848 | calc in Indium; the QEMU gate types 12*3 and reads 36 from a float | C2, T1 |

T1 and C1 run now, in parallel: neither needs Iris. T2 and T3 run in
parallel once I3 lands. The calculator's QEMU gate (C3) is the proof of the
epic: a component app, launched from the registry, floating at its own size,
closed from WM chrome.

## 8. Decisions

Decided by Aaron on 2026-12-05.

| # | Question | Decision |
|---|---|---|
| D1 | The name (#5880): `projects/tempest` is the browser | **Tempest stays the browser; the WM is prism-wm.** The code stays in `prism/src/wm` and `prism/src/wmd`. |
| D2 | Chrome: who draws it | **The WM** (§5): close must work when the app is hung, and non-Iris clients need chrome too. `CreateSurface` gets a reserved `flags` field for a later client opt-out; it also carries the modal flag (#5895). |
| D3 | How an app states its size | **Iris measures the app**, with `App<M>.resize() -> Resize`, plus an optional preferred size in theme units, never pixels, for text-heavy apps (§4). It adds defaulted methods to the signed-off `App<M>` (DESIGN.md §4.1), so Iris's §4 gets them in T3. |
| D4 | What `Close` does to an app | **The app may intercept it** with `on_close`. The runner acks the request at once; no ack within about 2 s means hung, and the WM offers a force-quit; a second close click while a prompt shows offers it too. An app waiting at a prompt is never killed (§5.1). |
| D5 | Several floats on one desktop | **Cascade**: the first is centred, each next one offset by one theme spacing step from the last so every title strip stays visible. **Alt+Shift+C** re-centres the focused float; Alt+Shift+Space stays reserved for the reverse layout cycle. |
| D6 | Title strips on tiles | **Every window**; in `Full` only the shown window's. Strips off for tiles becomes a theme option later. |
| D7 | Two app registries: [`launcher/registry.ritz`](../src/launcher/registry.ritz) (`gui`/`terminal`) and [`broker/registry.ritz`](../src/broker/registry.ritz) (compositor roles) parse the same file differently | **Merge them in T3**, with a `launch` field (`pane` or `direct`) beside the compositor role. prism-session is what spawns, so its parser is the authority; the launcher reads the same entries for ranking. |
| D8 | A user's "float this tile" toggle | **Later.** The hint decides for T1; a toggle is a chord and one flag on the window when someone asks for it. |

## 9. Follow-ups

Work these decisions opened, outside T1-T3:

- **Modal windows (#5895), landed in prismd.** A surface created with
  `SURFACE_MODAL` and a parent floats centred on the parent, which a black
  scrim at the theme's opacity (`WmTheme`, 20% by default) dims and which
  takes no pointer or focus until its modals close; other windows stay
  usable. Closing the parent closes its modals first, and prismd sends
  each a `Close`. The secure layer (ELEVATION.md §4.2) reuses the scrim
  over the whole screen.
- **Pointer (#5889, milestone M8).** A mouse from the kernel to prismd's
  cursor and hit-testing, then focus follows the mouse in prism-wm. Until
  it lands, the close button and title strip are reachable only in tests.
- **Bento focus and reorder keys (#5894).** Focus never reorders panes;
  Alt+] and Alt+[ move the focus, Alt+Shift+] and Alt+Shift+[ move the pane.
  This is the tile order Alt+Tab follows in §4.
- **Trusted prompt (#5896).** Capability escalation through a prompt that a
  privileged process draws on prismd's secure layer, never the asking app
  (ELEVATION.md).
