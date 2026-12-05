# Tempest: the window manager for component apps

Status: **design (T0).** §8 lists the decisions still open, each with a
recommendation. Until they're settled, nothing here renames a project or
moves code.

Tempest is Prism's window manager rebuilt around two things it doesn't have
today: apps that are [Iris](../../iris/docs/DESIGN.md) components in their own
processes, and a workspace laid out by Iris's own flex engine. The WM decides
where every window goes. An app never positions itself: it draws at the size
it's configured to, and it says how big it likes to be through a size hint.

The name is provisional. `projects/tempest` is the browser today, and the WM
is prism-wm (`src/wm/`, `src/prismd/wm.ritz`), so all Tempest code lands in
prism-wm until §8 D1 is decided. This document lives with that code.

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

1. **Registry entry.** An app is one line of `/etc/prism/apps.conf`:
   `id | name | exec | accepts | role`, with role `toplevel`
   ([`broker/registry.ritz`](../src/broker/registry.ritz) already parses it).
2. **Launch.** The launcher sends a `LaunchRequest` and nothing else; it
   has no spawn authority ([`wm/launcher.ritz`](../src/wm/launcher.ritz)).
   Today the request is a command line, and prism-session runs it in a new
   terminal pane ([`session/launch.ritz`](../src/session/launch.ritz)). A
   registered app's request names its registry `id` instead, so the session
   spawns it with its registered role rather than under a terminal (T3).
3. **Spawn.** prism-session starts `exec` with an explicit capability list
   (#5550): one display channel, a role grant of `toplevel`. prismd learns
   the grant through `Contract.connect`
   ([`prismd/wm.ritz`](../src/prismd/wm.ritz)), which refuses any other role.
4. **Create.** The runner sends `Connect`, `CreateSurface(app_id, title,
   Toplevel, width, height)` with its preferred size, then `SetSizeHint`
   (§4). The surface exists but isn't shown.
5. **Map.** A surface maps at its **first `Commit`**, not at
   `CreateSurface`. By then the WM has the hint, so it places the window
   once: a fixed-size app never flashes as a tile before it floats.
6. **Configure.** The WM picks the rect (§3, §4) and sends `Configure(width,
   height, scale, serial)`. The runner lays out at that size, commits, and
   sends `AckConfigure`. The WM never waits on the ack (ARCHITECTURE_V2.md,
   "Configuration"); a late one shows the old size for a frame.
7. **Close.** The close button (§5) or a chord makes the WM send
   `Close(surface)`. The runner offers it to the app as a message (§8 D4);
   by default it answers `Effect.Close`, sends `DestroySurface` and exits. A
   process that exits or crashes is the same to the WM: prismd's
   `disconnect` drops its surfaces, and the WM removes the window and gives
   focus to the window focused before it.

An app window closing is never restarted. That rule belongs to terminal
panes ([`wm/panes.ritz`](../src/wm/panes.ritz)): a workspace keeps one
terminal, but an empty desktop is a valid one (`wm/desktops.ritz`).

## 3. Tiling as Iris flex

A workspace is an `iris.core` box tree whose leaves are client surfaces
(DESIGN.md §5.6). The WM uses `iris.core` layout only; it builds no widgets
for the tiles. Today's tree in [`wm/layout.ritz`](../src/wm/layout.ritz)
maps onto it one for one:

| Preset | Today | As `iris.core` |
|---|---|---|
| Vsplit | `Split(Columns)`, equal weights | `row().gap(GAP)`, each leaf `.grow(1)` |
| Hsplit | `Split(Rows)`, equal weights | `column().gap(GAP)`, each leaf `.grow(1)` |
| Bento | fixed trees: 1 fills, 2 side by side, 3 a 2:1 master and two stacked, 4 a 2×2, 5+ two balanced rows | the same nesting: `row` of a `.grow(2)` master and a `column`; a 2×2 `grid`; 5+ a `column` of two `row`s |
| Full | every leaf at the whole area, only the focused one visible | `stack()`: every leaf fills it, the unfocused ones hidden |

Bento stays nested flex, not a grid, for 3 and 5+: its cells don't line up
on shared tracks, and the nesting is what `bento()` builds today.

The workspace root is a `stack` of two layers: the tiled tree, and a
floating layer that centres each floating window (§4). A leaf's
`.min_w`/`.min_h` come from its window's hint, so flex does the "respect min
size where the split allows" work and the WM does no arithmetic of its own.

**Relation to Iris I6 (#5756).** I6 replaces `child_rects`' arithmetic with
`iris.core.layout` and keeps `places()` and `configure_all` exactly as they
are; `test_wm_layout.ritz`, unchanged, is its gate. So `iris.core` has to
reproduce today's pixels: the gap clamped when panes are narrower than
`GAP`, and the rounding remainder left to the last children. Tempest doesn't
wait for I6: T1 puts the floating layer beside today's tree, behind the same
`Place` list, and I6 later folds both into one `iris.core` tree. Whichever
lands second does the merge.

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

The app doesn't write pixel sizes. The runner measures the root node
(DESIGN.md §5.5): min is the min-content size, preferred is the max-content
size. An app that must not resize says so with one method on `App<M>`,
`fn resize(self: @Self) -> Resize` (`Resize.Free` by default, or
`Resize.Fixed`), and the runner sets min and max to the preferred size. The
calculator's size then comes from its button grid and the theme's tokens,
and rescales with them (§8 D3).

**What floats.** A window floats when any of these holds:

- it is fixed size;
- its min size doesn't fit the tile it would get;
- it is a `popup` (positioned by its parent; it never enters the tree).

Everything else tiles. Which windows float is the WM's rule from the hint,
not the app's choice: an app asks for a size, never for a placement.

**How a floating window sits.**

- At its preferred size, clamped to `[min, max]` and to the workspace area.
- Centred over the workspace. A second float opens centred too, above the
  first; the WM doesn't cascade (§8 D5).
- Stacked above every tile and below the launcher's layer. Floats belong to
  a desktop, as tiles do (`SetDesktop`), and switch with it.
- Mapping or closing a float never moves a tile, and Alt+Space reflows only
  the tiles. In `Full`, floats stay drawn over the shown tile.
- A newly mapped float takes the focus. Alt+Tab visits the tiles in
  spatial row-major order (ARCHITECTURE_V2.md), then the floats in map
  order; Alt+Shift+Tab reverses that.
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

**Recommendation: WM-side chrome, built from Iris components** (§8 D2).
The first three rows are why: the user's way out of a window must not depend
on that window's process, and a WM for terminals and DOOM can't assume every
client links Iris.

How it's drawn:

- **The focus ring** is a per-surface frame attribute that prismd paints
  when it composites the surface: rim colour, width and corner radius, set by
  the WM with a WM-only `SetFrame(surface, rim, width, radius)`. It is what
  [`session/chrome.ritz`](../src/session/chrome.ritz) paints by hand today,
  moved to the compositor. It costs no buffer and is repainted on a focus
  change with no client involved. The colours come from the Iris theme
  (DESIGN.md §6.3): `focus_ring` when focused, `Tone.Muted` otherwise.
- **The title strip** is a small WM-owned surface above each window, drawn
  by `iris.ui` like any other Iris surface: a `row` holding the title `text`
  (`.grow(1)`, `.truncate`) and a close `button` that emits
  `WmMsg.Close(surface)`. Its height comes from `Type.Small` and `Space.S`,
  not a constant. In the `iris.core` tree, each window is a `column` of its
  strip and its client leaf, so the strip is laid out by the same pass as
  the tiles.

T2 (#5842) builds the strip and the frame. Whether tiles carry a strip at
all is §8 D6.

## 6. Worked example: the calculator

The calculator (`projects/calc`, #5845) is fixed size and floats.

```
calc | Calculator | /bin/calc | | toplevel
```

1. Alt+` opens the launcher; `calc` ranks Calculator first; Enter sends
   a `LaunchRequest` naming `calc`.
2. prism-session spawns `/bin/calc` with a display channel and a
   `toplevel` grant. `main` is `iris.ui.run(Calc.new())`.
3. The runner builds the first `view`: a display row over a 4×5 `grid` of
   buttons, sized by theme tokens. It measures the root at, say, 320×480
   logical px, sees `resize()` return `Resize.Fixed`, and sends
   `CreateSurface("calc", "Calculator", Toplevel, 320, 480)` then
   `SetSizeHint(320, 480, 320, 480, 320, 480)`.
4. The first `Commit` maps it. The WM reads min == max: it floats.
   - On a 1280×800 screen at scale 1 it is centred at (480, 160) and
     configured 320×480 at scale 1.
   - On a 3840×2160 screen at scale 2 the logical workspace is 1920×1080;
     the rect is (800, 300, 320, 480) logical, configured 640×960 at scale
     2.

   The tiles behind it don't move. It takes the focus; the WM sets its frame
   to the accent rim and maps its title strip, "Calculator" and ×.
5. Typing `12*3` and Enter goes to the focused surface; the runner turns
   each key into a `Msg` through calc's key map, `update` runs, and only the
   display row is damaged and committed. It reads 36.
6. A click on × makes the WM send `Close`. The runner's default answers
   `Effect.Close`; calc sends `DestroySurface` and exits. The WM drops the
   float and its strip, and focus returns to the tile that had it.

Nothing in calc names a pixel, a position or a protocol message.

## 7. Order of work

| Card | What | Waits on |
|---|---|---|
| T0 #5840 | this document | — |
| T1 #5841 | `SetSizeHint`, the floating layer, focus and Alt+Tab over floats | T0 |
| T2 #5842 | chrome: the title strip on `iris.ui`, `SetFrame` and the focus ring from the theme | T0, Iris I3 #5753 |
| T3 #5843 | the component-app host: `iris.ui.run`, `Resize`, launch by registry id as a `toplevel`, `Close` handling, the registries folded (D7) | T0, Iris I3 #5753 |
| Iris I6 #5756 | the workspace tree computed by `iris.core`, floats folded in | Iris I4 #5754 |
| Calc C1 #5846 | the calculator engine, host only | — |
| Calc C2 #5847 | the calculator view on `iris.ui` | Iris I3, C1 |
| Calc C3 #5848 | calc in Indium; the QEMU gate types 12*3 and reads 36 from a float | C2, T1 |

T1 and C1 run now, in parallel: neither needs Iris. T2 and T3 run in
parallel once I3 lands. The calculator's QEMU gate (C3) is the proof of the
epic: a component app, launched from the registry, floating at its own size,
closed from WM chrome.

## 8. Open decisions

| # | Question | Options | Recommendation |
|---|---|---|---|
| D1 | The name (#5880): `projects/tempest` is the browser today | (a) Tempest is the WM and desktop shell; the browser takes a new name; prism-wm's code later moves under Tempest. (b) Tempest stays the browser; the WM stays prism-wm. | **(a).** Aaron named the WM Tempest, and the browser's rename is cheap now (2.6k lines, nothing ships it). Until decided, the code stays in `prism/src/wm`. |
| D2 | Chrome: who draws it | WM-side; client-side; both (client may opt out of WM chrome) | **WM-side** (§5): close must work when the app is hung, and non-Iris clients need chrome too. Revisit client-drawn title bars if an app needs tabs in its title. |
| D3 | How an app states its size | (a) `App<M>.resize() -> Resize` plus the runner's measure of the root. (b) The app sets explicit `Px` sizes on its root. | **(a).** No pixel constants in app code (Iris decision 3), and the size follows the theme and scale. It adds one defaulted method to the signed-off `App<M>` (DESIGN.md §4.1), so Iris's §4 gets a line in T3. |
| D4 | What `Close` does to an app | (a) The runner closes it, always. (b) The runner offers `Close` to the app as an optional `fn on_close(self: @Self) -> Option<M>`; `None` closes. | **(b).** An editor with unsaved work must be able to ask first. The default is (a)'s behaviour, so the calculator writes nothing. A hung app is still closed: the WM kills it through prism-session after a timeout. |
| D5 | Several floats on one desktop | centre each; cascade; remember the last position per `app_id` | **Centre each** for T1. Floats can't be moved yet; when drag lands, remember per `app_id`. |
| D6 | Title strips on tiles | every window; floats only, tiles get the rim and a close chord | **Every window.** One rule, mouse-closable everywhere; it costs one text line per tile. A tile without a strip can be a theme option later. |
| D7 | Two app registries: [`launcher/registry.ritz`](../src/launcher/registry.ritz) (`gui`/`terminal`) and [`broker/registry.ritz`](../src/broker/registry.ritz) (compositor roles) parse the same file differently | keep both; fold the launcher's into the broker's | **Fold them in T3.** prism-session is what spawns, so its parser is the authority; the launcher reads the same entries for ranking. A `gui` line becomes `toplevel`. |
| D8 | A user's "float this tile" toggle | a chord now; later | **Later.** The hint decides for T1; a toggle is a chord and one flag on the window when someone asks for it. |
