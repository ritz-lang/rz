# Iris: the Ritz UI toolkit

Status: **API signed off (2026-12-05).** The decisions in §1 and the API in
§4 and §9 are accepted (§13). Nothing is open.

Iris is how a Ritz program draws a user interface. You describe what the
screen *is* as a tree of components built from your state, and Iris works out
where everything goes, paints it, routes input back to you, and sends Prism
only the pixels that changed. App code never writes a pixel offset.

The model is modern React's (functional components, one-way data, one store),
written in Ritz's own shape: an indented tree of plain function calls, enums for
messages, and no closures, hooks or garbage collector.

This replaces `projects/iris/DESIGN.md`, which described Iris as Tempest's CSS
render tree. That code (17 files, 4 tests, `i32` constants for enums) was
deleted; §11 says what became of it.

## 1. Decisions (accepted 2026-12-05)

| # | Question | Answer |
|---|---|---|
| 1 | Scope | **One shared core.** `iris.core` is the box/flex/grid layout, paint, damage, hit-test and focus engine; `iris.ui` is the app toolkit on top. prism-wm's tiling is laid out by `iris.core`. Tempest lowers CSS boxes onto `iris.core` and keeps only CSS-only behaviour (inline flow, floats, margin collapse) in its own layer. |
| 2 | State and events | **Elm-style messages into one store.** `view(@State) -> Node<Msg>` builds a value tree; widgets emit `Msg` values; `update(@&State, Msg)` is the only place app state changes. |
| 3 | Layout | **Flex + grid, no offsets.** A flex subset and a track grid; intrinsic sizes from angelo (text) and imaging (images). The only escape hatch is a `canvas` leaf that owns its own pixels. |
| 4 | Syntax | **Indented builder functions.** An indented block under a call supplies that node's children. This needs one language feature (§10, L1). |
| 5 | Components | **Props functions plus the store, no hooks.** A component is `fn name(props..) -> Node<Msg>`. Purely visual state (hover, pressed, caret, selection-in-field, scroll offset) belongs to the Iris widget, keyed by node identity. |
| 6 | Rendering | **Retained tree with damage; theme tokens.** Iris diffs the new tree against the last by key, re-lays out only dirty subtrees, repaints only what moved or changed, and submits damage rects to prismd (#5731). Layout is in logical pixels with a per-surface scale factor for HiDPI. |
| 7 | Input and accessibility | **All four, staged:** hit testing and pointer input, focus with keyboard navigation, an accessibility tree, and IME/compose. The first three ship with the first consumer; IME is its own milestone. |
| 8 | Proof | **The ALT+` launcher** is the worked example (§9) and the first consumer, followed by the greeter, prism-open's chooser and Buddhafinger's graphical driver (#5588). |
| 9 | Closures | **None.** R56 (closures removed) and R80 (no `dyn`) stand. Events are message values plus `fn(T) -> M` pointers (§4.5); Iris neither needs nor waits on any closure form, including inline block arguments. |

## 2. Why

Every Prism screen to date places its pixels by hand. `prism/src/wm/launcher.ritz`
carries `PANEL_MAX_W = 560`, `FIELD_H = 52`, `ROW_H = 36`, `TEXT_PAD = 12` and
`SCREEN_MARGIN = 48`. Its `panel_rect` works out geometry, `launcher_paint`
draws that geometry, and `click` maps a click back through the same
arithmetic. That's three copies of one layout, kept consistent by hand.
The greeter has a fourth. Each new screen (prism-open's chooser,
Buddhafinger's graphical driver, settings, the browser chrome) would repeat
it, and none of them would be keyboard-navigable or readable by a screen
reader or a test.

prism-wm already proves the alternative: its workspace is a tree of splits with
weights (`wm/layout.ritz`), which is a one-axis flex container. Iris
generalises that tree into a toolkit and gives every screen the same one.

## 3. Layering

```
  app (launcher, greeter, chooser, buddhafinger, settings, ...)
     │ view(@State) -> Node<Msg>          update(@&State, Msg)
     ▼                                         ▲
  iris.ui ── widgets (text, field, button, list, ...), App runner, Theme
     │                                         │ Msg
     ▼                                         │
  iris.core ── node tree · diff by key · layout (flex, grid, measure)
              · paint list · damage · hit test · focus · a11y tree
     │            │               │                 ▲
     ▼            ▼               ▼                 │ input events
  angelo       imaging     prismd surface (shm buffer + damage rects)
  (shape,      (decode     ── one Iris surface per app window/layer
   measure,     to RGBA8)
   raster)

  prism-wm ── uses iris.core layout only: a workspace is a flex/grid
              container whose leaves are client surfaces, not widgets.
  tempest ──  lowers styled DOM boxes to iris.core boxes; inline flow,
              floats and margin collapse stay in tempest.
```

`iris.core` has no knowledge of Prism. It lays out and paints into an RGBA
buffer it is lent, and it reports damage. That keeps it host-testable: a layout
or paint test runs on Linux with no display server, and a golden image is a
byte comparison. `iris.ui`'s `App` runner is the one piece that talks to
prismd, through a `DisplayPort` trait that the greeter (`greeter/app.ritz`)
already uses as its display seam.

## 4. The programming model

### 4.1 One store, one writer

```ritz
# The launcher's whole state. Nothing else in the app changes.
struct Launcher
    query: String
    hits: Vec<LaunchItem>
    selected: i64

# Everything a user can do to the launcher.
enum Msg
    QueryChanged(String)
    Move(i64)               # +1 down, -1 up
    Pick(i64)               # a row, by index
    Run                     # Enter on the selection
    Dismiss                 # Escape, or a click outside

impl App<Msg> for Launcher
    fn view(self: @Launcher) -> Node<Msg>
        ...
    fn update(self: @&Launcher, msg: Msg) -> Effect
        ...
```

A frame goes one way:

```
input event ─► hit test / focus ─► Msg ─► update(@&State, Msg) ─► Effect
                                                     │
            prismd ◄─ damage ◄─ paint ◄─ layout ◄─ diff ◄─ view(@State)
```

`update` is the only `@&State` in the program. `view` reads state through
`@State` and returns an owned tree, so it can't change anything. There's no
two-way binding: a text field shows the `query` it was given and reports an
edit as `QueryChanged`. The tree owns its nodes, the store owns the state,
and the borrow rules have nothing shared to argue about.

`update` returns an `Effect` for work that leaves the app: `Effect.None`,
`Effect.Close`, `Effect.Request(...)` for a capability call such as a launch.
`Effect` keeps `update` testable as a pure function: a test feeds messages and
checks the state and the effects, with no display.

An app also answers three questions about its window, each a method of
`App<M>`:

- `fn resize(self: @Self) -> Resize`: `Resize.Free`, or `Resize.Fixed` for an
  app drawn at one size (a calculator).
- `fn preferred(self: @Self) -> Option<Preferred>`: for a text-heavy app, the
  size it likes in **theme units**, `Preferred { columns, lines }` of body
  text. Never pixels. `None` takes the max-content size of the layout.
- `fn on_close(self: @Self) -> Option<M>`: offered a close request after the
  host has acknowledged it. `None` closes; `Some(msg)` goes to `update` and
  the app keeps running, typically with an "unsaved changes" prompt.

Ritz traits have no default methods yet, so every impl writes the defaults
out: `Resize.Free`, `None`, `None`. They become real defaults when traits
gain them.

The host turns these into the window manager's size hint
(`iris.ui.size.window_sizes`): min is the root's min-content size, preferred
is its max-content size (`Ui.content_size`), or `Preferred` converted with
the theme (a column is 0.6 of the body size wide, a line is the body size
times the line-height factor, plus one `Space.M` on each side), never below
min. `Fixed` sets min and max to the preferred size.

### 4.2 Nodes are values

```ritz
pub struct Node<M>          # opaque: kind, props, modifiers, children, key
```

An element function returns a `Node<M>`. Its required inputs are positional
arguments. Everything optional is a chained modifier that consumes and returns
the node, which compiles today:

```ritz
text(hit.label()).grow(1).tone(Tone.Strong)
```

### 4.3 Children are an indented block (language feature L1)

An indented block under a call whose type has `add_child(self: @&T, child: C)`
(`Children<C>` once generic traits land, L3) supplies that node's children, one
per expression line (LANGUAGE_SPEC §7.12):

```ritz
column()
    .gap(Space.M)
    .pad(Space.L)
    text_field(@s.query, on_query)
    row().align(Align.Center)
        icon(Icon.Search)
        text(hint).tone(Tone.Muted)
```

The block is ordinary Ritz. `let`, `if` and `for` work in it, and each
expression statement becomes the next child:

```ritz
column()
    for i in 0..s.hits.len()
        hit_row(s.hits.get(i), i == s.selected, i)
    if s.hits.len() == 0
        text(HINT).tone(Tone.Muted)
```

Lines that begin with `.` before the first child continue the call's modifier
chain, as above, so a node's props sit directly under its name.

It desugars to a `var` and `add_child` calls, with no allocation the plain
form wouldn't make:

```ritz
var n: Node<Msg> = column()
n = n.gap(Space.M)
for i in 0..s.hits.len()
    n.add_child(hit_row(s.hits.get(i), i == s.selected, i))
n
```

That is all the "DSL" is. The feature is general: anything with
`add_child` (an HTML builder in valet, a test fixture, a TOML writer) gets the
same syntax. It goes into the compiler first, with tests on both compilers,
before any Iris code uses it (§10).

### 4.4 Components are functions

```ritz
# One result of a `list`, which marks it when it is selected and sends its
# index when it is chosen.
fn hit_option(hit: @LaunchItem, index: i64) -> Node<Msg>
    option(hit.label())
        .key(index)
        text(hit.label()).grow(1)
        text(hit.command()).tone(Tone.Muted).truncate(Truncate.Middle)
```

A component takes props, returns a node and holds no state. To share one,
call it. To give it new behaviour, pass a different message. There is
nothing to register and no lifecycle.

### 4.5 Events without closures

Ritz has no closures (`|x| ...` is refused, LARB R56), and a stored callback
would need the type erasure R80 rules out. Decision 9 keeps it that way, so an
event carries a **message value**, not a callback:

- `.on_click(Msg.Pick(index))`: the message is built while `view` runs, with
  the data it needs already inside it.
- An event that produces data (a field's new text, a slider's value) takes
  a `fn(T) -> M` pointer and Iris calls it with the data. A variant with that
  payload is such a fn (L2, §10), so it is passed directly:
  `text_field(@s.query, Msg.QueryChanged)`. A named `fn(T) -> M` is for a
  message that needs more than the data.
- A press that needs to know where it landed (an editor placing its caret,
  a canvas) takes `.on_press(fn(Point) -> M)`. Iris calls it on every press,
  before the release, with the point from the node's own top-left in logical
  pixels: the node's offset and the surface's scale are already taken off.
- A canvas that zooms and pans takes `.on_wheel(fn(WheelAt) -> M)`,
  `.on_drag(fn(DragStep) -> M)` and `.on_double_click(fn(Point) -> M)`
  (`iris.ui.gesture`), their points measured as `on_press`'s is. `WheelAt` is
  a point and the notches turned; `DragStep` is `Start(Point)`, `To(Point)`
  or `End`. §7.1 says which node gets each.
- A key the focused widget doesn't consume bubbles up to the nearest
  `.on_key(fn(Key) -> Option<M>)`. That is how an app gets Escape, and how a
  `list` marked `.hears_keys()` gets Up/Down from the field above it (§7.2).
- A node's `.on_size(fn(Size) -> M)` tells the app the size layout gave it,
  after the first frame and after each that changes it: how a page that
  scrolls itself learns its viewport. Its messages are delivered by
  `show_app` (`iris.ui.ui`), which every host shows an app's view through.

### 4.6 Widget-local visual state

Hover, pressed, the caret, the selection inside a field, a list's scroll
offset and an animation's progress don't belong in the app store, and putting
them there would make every app re-implement a text field. Iris keeps each in
the retained node, found again by the node's key path on the next frame. App
state is what the app means; visual state is what the toolkit draws. If an app
needs one of these as data (for example, "scroll to the selection"), it states
it as a prop (`.scroll_to(index)`), and Iris applies it.

A `scroll` is the first: layout places its child whole, from the viewport's
start, and the runtime (`iris.ui.scrolls`) holds how far it is scrolled and
works out where each node shows. So scrolling lays nothing out again, and
hit testing, paint, damage and `Ui.bounds` all read the same moved box and
clip.

## 5. Layout

### 5.1 Model

Every node is a box with padding and an optional border. App code never
sets `x`, `y` or a pixel size. Units:

```ritz
pub enum Length
    Auto                    # from content (intrinsic size)
    Px(f32)                 # logical pixels; scaled per surface
    Fr(f32)                 # a share of the free space (flex grow / grid fr)
    Pct(f32)                # of the parent's content box
```

Spacing, radii and type sizes come from theme tokens (`Space.S/M/L`,
`Radius.M`, `Type.Body`), so a screen built only from tokens rescales and
rethemes without edits. `Px` exists for the rare fixed thing (an icon's 24 px).

### 5.2 Flex

`row()` and `column()` are flex containers. The supported set is CSS flexbox
without its legacy corners:

| Container | Item |
|---|---|
| `.gap(Space)` | `.grow(f32)`, `.shrink(f32)`, `.basis(Length)` |
| `.pad(Space)`, `.pad_x`, `.pad_y` | `.width(Length)`, `.height(Length)` |
| `.align(Align)`: cross axis | `.min_w/.max_w/.min_h/.max_h(Length)` |
| `.justify(Justify)`: main axis | `.align_self(Align)` |
| `.wrap(bool)` | `.aspect(f32)` |

There's no `order` and no negative margins. `margin` exists only as `gap` and
`pad`.

### 5.3 Grid

`grid(cols, rows)` takes track lists (`[Length]`, `Fr` for shares), with
`.cell(col, row)` and `.span(cols, rows)` on items. That covers forms (label
column + field column), icon grids, the chooser's app tiles and prism-wm's
Bento preset.

### 5.4 Overlays without offsets

`stack()` lays its children on top of each other in the same box, each
aligned by `.align_self`. A popover is a `stack` with the popup aligned to an
**anchor** node by key (`.anchor(key, Edge.Below)`), not placed at a
coordinate. The launcher's "a quarter of the way down the screen" is a
column with a `Fr(1)` spacer above and a `Fr(3)` spacer below.

`scroll()` is a stack whose content box is as long as its child asks on one
axis (down, or across with `.horizontal()`). The child is measured with that
axis unbounded, so a percentage of it is sized by content. The scroll itself
is as long as its content where there is room and gives up room before its
siblings do, so a header over it keeps its height, and a window's min-content
size counts none of what it hides.

### 5.5 Intrinsic size

Layout is two passes over dirty subtrees: **measure** (min-content and
max-content per axis, under the parent's constraints) and then **arrange**.
Leaves measure themselves:

- `text` asks angelo to shape the string at the theme's face and size, and
  returns the line box. Wrapping text measures at the available width.
- `image` reports its natural size, which its app gives with the image's
  index, shrunk to the space offered and kept to its aspect. An `icon` is
  a square as high as its type role's text.
- `canvas(id)` takes a size from its props and the app draws it (a terminal
  grid, DOOM's framebuffer, a game). It is the only node that sees pixels.

### 5.6 prism-wm on the same engine

A workspace becomes an `iris.core` box tree whose leaves are client surfaces.
`Vsplit` is a row of `Fr(1)` leaves, `Hsplit` a column, `Bento` a grid with a
`Fr(2)` master, and `Full` a stack. The `GAP` constant becomes the container's
`gap`. `places()` and `configure_all` keep their contract (one `Rect` per live
surface) and are computed by `iris.core.layout`, so the tests in
`test_wm_layout.ritz` stay as they are and act as the regression gate.

Apps as Iris components in their own processes, floating windows and the
WM's chrome are prism-wm's design:
[WM_COMPONENTS.md](../../prism/docs/WM_COMPONENTS.md).

## 6. Rendering

### 6.1 Retained tree, diff by key

Iris keeps the last frame's tree. A new `view` result is matched to it
child by child: by `.key` where one is given, and by position and kind
otherwise. Each matched node compares its props:

- no change: its layout and pixels are reused;
- paint-only change (colour, surface, text of equal measure): the node is
  repainted;
- size-affecting change: measure re-runs up to the first ancestor whose size
  does not change, then arrange runs down from there.

Unmatched nodes are created or dropped, and their widget-local state goes with
them. Lists that reorder must set `.key`. The diff reports a missing key on a
`for`-built child as a warning in debug builds.

### 6.2 Paint and damage

Paint walks dirty nodes into a paint list (fill rect, rounded rect, border,
glyph run, image blit, canvas) and rasterises it into the surface's buffer,
clipped to the damaged rects. An item inside a `scroll` carries the viewport as
its clip: it neither draws nor damages anything outside it. The union of the rects that changed is sent to
prismd with the buffer (#5731's damage model). The greeter's rule from #5724
holds for every Iris app: park on events, not timers, and damage only what
changed. A caret blink or a hover damages one small rect.

Pixels are premultiplied RGBA (as prismterm's #5577), so `Surface` tokens may be
semitransparent and composite correctly over the workspace.

### 6.3 Theme

```ritz
pub struct Theme
    surfaces: SurfaceColors     # Plain, Raised, Sunken, Selected, Overlay
    tones: ToneColors           # Strong, Normal, Muted, Accent, Danger
    space: SpaceScale           # S, M, L, XL in logical px
    radius: RadiusScale
    type_ramp: TypeRamp         # Body, Small, Title, Mono: face + size
    focus_ring: Color
    press_limits: PressLimits   # a double-click's interval, a still press's slop
```

Components refer to **roles** (`Surface.Selected`, `Tone.Muted`, `Space.M`),
never colours. The App runner resolves roles against the session's `Theme`, so
a theme change damages the whole surface and nothing else in the app changes.
The launcher's six `LAUNCHER_*` colour constants become the default theme.

### 6.4 Scale

Layout runs in logical pixels. Each surface has a scale factor (1.0, 1.25,
1.5, 2.0) from prismd. Iris multiplies at paint time and asks angelo for
glyphs at the physical size, so text is crisp rather than scaled bitmaps.
Hit testing divides back.

## 7. Input

### 7.1 Pointer

prismd delivers pointer events in surface coordinates. Iris hit-tests the
retained layout, top-most first and respecting clips and `stack` order. It
updates hover and pressed state (visual state, §4.6) and fires the node's
`.on_press(fn(Point) -> M)` message on the press, with the point from the
node's top-left, and its `.on_click` or `.on_drag` messages after.
`Ui.point_at_pixel` turns prismd's physical surface pixel into the logical
point the runtime takes. The wheel (`Ui.wheel`) goes to the
innermost node under the pointer that takes it, and only to it: one with an
`.on_wheel`, or a `scroll` that has more content than shows, even at its end.
A press captures the pointer to its node until release.

A press on an `.on_drag` node becomes a drag once the pointer strays past
the theme's slop (`press_limits`). It then sends `Start` with where the press
landed, `To` for each place the pointer moves to, on the node, off it or off
the surface (where prismd clips the point to the surface's edge), and `End`
at the release, which clicks nothing. A press that never strays that far is
a click. A node that leaves the view in mid-drag gets no more `To`, but its
`End` still comes. Two presses on one node within the theme's interval and
slop are a double-click: the second sends `.on_double_click` in place of
`.on_press`, and each still clicks on its release. The host gives a press its
time (`Ui.pointer_down_at`).

A click outside every node of a `.modal()` root fires that root's
`.on_outside(Msg)`; the launcher's dismiss uses this.

### 7.2 Focus and the keyboard

Focusable widgets (fields, buttons, lists, anything marked
`.focusable()`) form a focus order in tree order. Tab and Shift+Tab move
through it, and `.focus_scope()` traps it inside a popup. A widget handles
the keys that are its job: a field edits text, moves the caret and selects;
a button takes Space and Enter; a `list` is one stop, whose Enter
sends `chose(index)`, as a click on an option does, and whose Up, Down, Home
and End send `.on_move` the index they move to. The app holds the selection:
the list marks the option at `selected` and scrolls it into view when it
moves. Up and Down stop at the ends, or go round with `.wraps()`. A list
marked `.hears_keys()` is no focus stop: it takes the keys that bubble to its
parent unused, after the parent's own `.on_key`, so the launcher's field keeps
focus while the arrow keys move the results under it. Keys
a widget doesn't use bubble up to `.on_key`, and PageUp, PageDown, Home and End to
the nearest `scroll` with more content than shows. Focus moving to a node a
`scroll` hides scrolls it into view, by the least that shows it. A node marked `.takes_tab()` gets Tab
and Shift+Tab through its `.on_key` while it has focus, and focus stays: an
editor's page, where Tab is text; one marked `.draws_focus()` shows its
focus itself, as the page's cursor does, and gets no ring. `.autofocus()` says where focus starts
when the surface maps. A button marked `.unfocusable()` is clicked but never
focused, so keys after a click go where they went before it: a calculator's
Enter stays =. The focus ring is drawn by Iris from the theme, so no app
forgets it.

A `Key` is a press after the layout: `Char(c)` for a key that types, the
rest by name. Modifiers are carried only where an app has a use for them,
each as its own variant, so a widget that matches `Left` never sees
Shift+Left: Shift+Tab is `BackTab`, Alt+Up and Alt+Down are `AltUp` and
`AltDown`, Ctrl+Up and Ctrl+Down are `CtrlUp` and `CtrlDown`, Ctrl with a
key that types is `Ctrl(c)` of the lower case of what it types, Alt with one is `Alt(c)`, Alt with Enter, Tab, Backspace
or Escape is `Alt` of the key's control code (`ENTER_CODE`, `TAB_CODE`,
`BACKSPACE_CODE`, `ESCAPE_CODE`), F1..F12 are `F(n)`, Insert is `Insert`, a
modifier pressed on its own is `Mod(m)`, and Shift with a navigation key is
`Shift(nav)`. `Nav` is the eight navigation keys (Up,
Down, Left, Right, Home, End, PageUp, PageDown), so a shifted key is one an
editor can extend a selection with, and nothing else, by construction;
`nav.key()` is the same key unshifted, for an app that moves the caret the
same way and only keeps the anchor. The runner maps prismd's key codes and
modifiers to these; `TestUi.press` takes them directly.

### 7.3 The accessibility tree

Every node has a role (`Button`, `TextField`, `List`, `Choice` for its options, `Heading`, `Image`,
...), an accessible name (its text, or `.label(...)` where there's no visible
text), and state (focused, selected, disabled, expanded, value). Iris derives
it from the tree it already has. It serves two consumers:

1. **Tests.** `ui.find(Role.Choice, "Terminal")`, `ui.focused()`,
   `ui.press(Key.Down)`, `ui.click(node)` drive an app headlessly, by meaning
   rather than coordinates; `ui.click_at(node, Point { x, y })` presses at a
   point measured from a node's top-left, for an app that asks where. This is the API every Iris consumer's tests use.
2. **Assistive technology**, through a prismd endpoint, later. The tree's
   shape is fixed now so that endpoint is a transport, not a redesign.

A text field's node reports its text as its value (`ui.value(node)`). A
password field's is a `Role.Password` node with no value: it reports only
how many masks it shows (`ui.masks(node)`), and with no `.label` it has no
name, never its text. A `scroll` is a
`Role.Scroll` node that reports its offset and the most it can be
(`ui.scroll_range(node)`). `ui.describe()` prints the whole tree, a line a node,
so a test can assert over everything the tree exposes.

### 7.4 IME and compose

A text field holds a **pre-edit** span: text that is composed but not yet
committed, drawn underlined at the caret. It gets a protocol with prismd for
the candidate window's anchor rect. The pre-edit lives in the runtime, not
the app: `text_field`'s API is unchanged, and the app sees only committed
text through its edit message.

An input method (`iris.ui.compose`) turns key presses into `Composed`
steps, which `Ui.compose` applies to the focused field: `Pass(key)` is an
ordinary press, `Preedit(text)` replaces the pre-edit, `Commit(text)` inserts
at the caret (within `.max_len`) and `Cancel` drops it. A focused password
field refuses every step but `Pass`: nothing composed reaches it, and it
never shows a pre-edit. Focus leaving the
field drops its pre-edit. `Ui.candidate_anchor()` is the pre-edit's box in
physical surface pixels, which the runner sends to prismd as
`set_text_anchor` whenever it changes, and clears when composing ends.

The first method is the compose key (Right Alt in Prism, `Key.Compose`):
Compose and two keys make one character, by RFC 1345's mnemonics. A letter
and `*` is Greek (`l*` λ, `*s` ς), a letter and `=` Cyrillic (`m=` м), and an
accent before or after a Latin letter puts it on (`'e` é, `u"` ü). Backspace
takes a key back, a modifier pressed on its own (Shift for a capital) leaves
the sequence as it is, and Escape or any other named key cancels.

## 8. The widget set for the first consumers

| Widget | Kind | First user |
|---|---|---|
| `row`, `column`, `grid`, `stack`, `spacer` | layout | all |
| `text`, `icon`, `image` | leaf | all |
| `text_field`, `password_field` | focusable | launcher, greeter |
| `button` | focusable | greeter, chooser |
| `list` + `option` | focusable, keyed, scrolls | launcher, chooser |
| `scroll` | container | chooser, Buddhafinger |
| `canvas` | leaf, owns pixels | Buddhafinger, prismterm, DOOM |

Each widget is a component in `iris.ui` written against `iris.core`, the same
way an app would write one. Nothing in the set is privileged.

## 9. Worked example: the launcher

This is the ALT+` launcher as built in I4: `prism/src/wm/launcher.ritz`, 179
lines against the 336 it replaces, of which `view` and `update` below are the
whole UI. The geometry, painting, hit testing and field editing it used to
carry are gone; ranking and the registry (`launcher/`) don't change, and a
launch is an `Effect.Request("launch", command)` the session answers.

```ritz
impl App<Msg> for Launcher
    # A card a quarter of the way down: the field over the hits.
    fn view(self: @Launcher) -> Node<Msg>
        column<Msg>().align(Align.Center)
            spacer<Msg>(1.0)
            column<Msg>()
                .width(Length.Px(PANEL_WIDTH))
                .surface(Surface.Overlay)
                .pad(Space.M)
                .gap(Space.S)
                .on_key(panel_keys)
                .on_outside(Msg.Dismiss)
                text_field<Msg>(self.query.as_view(), on_query)
                    .placeholder(HINT)
                    .max_len(MAX_QUERY)
                    .autofocus()
                    .label("Run")
                list<Msg>(self.active, Msg.Choose)
                    .on_move(Msg.Select)
                    .wraps()
                    .hears_keys()
                    .visible_rows(VISIBLE_ROWS)
                    .key(self.files.generation())
                    .label("Results")
                    for i in 0..self.hits.len()
                        hit_option(@self.hits[i], i)
            spacer<Msg>(3.0)

    fn update(self: @&Launcher, msg: Msg) -> Effect
        match msg
            Open => ...
            QueryChanged(text) => ...
            Select(i) => ...
            Choose(i) => self.launch(i, Modifiers.none())
            OpenWith => self.launch(self.active, Modifiers.none().with_ctrl())
            Dismiss => Effect.Close

fn hit_option(hit: @LaunchItem, index: i64) -> Node<Msg>
    option<Msg>(hit.label()).key(index)
        text<Msg>(hit.label()).grow(1.0)
        text<Msg>(hit.command()).tone(Tone.Muted)
```

What changed in the API against the sketch this section first held, because
the launcher needed it to be shorter and clearer:

- `list(selected, chose)` holds `option(name)`s: Up, Down and Enter are its
  own, `Select(i)` and `Choose(i)` the messages it makes of them. The list
  hears those keys while focus stays in the field (`.hears_keys()`, §7.2), and
  the card's `on_key` is left with Escape and Ctrl+Enter.
- `.visible_rows(8)` caps the list's height; the rest scroll. Keyed by the
  search's generation, it starts each new search at its top.
- `text_field(value, edited)` is real: typing, Backspace and `Ui.paste` send
  the text the field would hold, `.max_len` bounds it, `.placeholder` shows
  when empty (after the caret, in `.placeholder_tone`), and `Ui.copy` gives
  its text. `password_field(value, edited)` edits the same way but draws one
  `*` a character (a grapheme cluster, not a byte), gives no copy and takes
  no pre-edit; the greeter asks for its password in one.
- `.on_outside(msg)` replaces `.modal()`: a press outside the node's box.
- `Panel<A, M>` (`prism/src/wm/iris_panel.ritz`) runs an app on the session's
  own frame: it maps session keys to Iris keys and blends the painted card
  over the workspace. The greeter and chooser (I5) reuse it.
- Imported names share one namespace across projects, so Iris's `Axis` is
  `LayoutAxis` and `rasterize` is `paint_into` (both clashed with angelo's and
  prism's in one build).

What you no longer write:

- **Geometry.** `PANEL_MAX_W`, `FIELD_H`, `ROW_H`, `TEXT_PAD`, `BORDER` and
  `SCREEN_MARGIN` are gone. The field's height is its font's line box plus
  `Space.S`, a row's height is its text, and the panel is placed by two spacers.
- **Hit testing.** `click(x, y, area)` is gone; `.on_click` is on the row.
- **Field editing and selection.** The caret, typing, backspace, Up/Down,
  Home/End and scrolling the list to the active row belong to `text_field` and
  `list`.
- **Painting.** No `launcher_paint`; the theme's `Overlay` surface replaces
  the six colour constants.
- **Damage.** Typing a character damages the field and the rows whose text
  changed, without code in the launcher to say so.

How it is tested:

```ritz
[[test]]
fn test_launcher_down_then_enter_launches_the_second_hit() -> i32
    var ui: TestUi<Launcher, Msg> = opened()
    ui.type_text("t")
    ui.press(Key.Down)
    let effect: Effect = ui.press(Key.Enter)
    assert effect.requests("launch", ui.app().command_of(1)), "the second hit runs"
    0
```

## 10. Language and ritzlib prerequisites

No Concessions: Iris doesn't work around the language. These land in
`projects/ritz` first, with tests on ritz0 and ritz1, and a `LANGUAGE_SPEC.md`
section each:

| Id | Feature | Why | Needed by |
|---|---|---|---|
| **L1** | **Trailing child block**: an indented block under an expression statement whose type implements `Children<C>` desugars to `add_child` calls; `for`/`if`/`let` allowed inside; leading `.` lines continue the modifier chain. | The tree reads as its shape (§4.3). Without it the tree is method chains or bracketed arrays, which Aaron declined. | I1 onward |
| L2 | **An enum variant is a fn value**: `Msg.QueryChanged` where a `fn(String) -> Msg` is expected. Landed: `LANGUAGE_SPEC.md` §10.2, "A variant as a fn value". | Removes the one-line adapter fns (§4.5). | nice to have; I3 |
| L3 | **A generic trait** `App<M>` with `view`/`update`, if `impl Trait<T> for S` is not already supported in both compilers. | The runner is generic over the app and its message type. | I3 |
| R1 | `ritzlib` `f32` helpers the layout math needs (`min`, `max`, `clamp`, `round`, `floor`), if missing. | Layout is float math in logical px. | I1 |

L1 is LANGUAGE_SPEC §7.12, in both compilers. L2, L3 and R1 were checked
against the spec and both compilers while L1 was built, and none exists yet:
L2 is AGAST #5760 (ritz0 refuses it; ritz1 miscompiles it), L3 is #5761 (no
generic traits in either parser) and R1 is #5762 (ritzlib has only `f64`
`floor`/`round`, and no `min`/`max`/`clamp`).

## 11. What happened to the old Iris code

The old `lib/` (style types as `i32` constants, a block-layout start, a
render-node tree, a layer stub, and hit testing and paint that never built),
the `iris` demo binary in `src/main.ritz` and their four tests predated the
standard and modelled a CSS cascade, not an app toolkit. They were replaced,
not migrated, and are deleted; Iris is now `lib/core/` and `lib/ui/` only.

- The box model became `iris.core.geom` (`Size`, `Rect`, `Insets`, `Length`)
  and `iris.core.style`'s `Style`, as typed enums and structs. The layer
  stub's transforms and opacity have no counterpart yet: nothing needs them.
- `lib/style/` (computed CSS styles) had nothing left to move. Tempest keeps
  its own computed styles (`tempest/lib/styles/`) and lowers its CSS boxes
  onto `iris.core` (`tempest/lib/layout/flow.ritz`), and no package imported
  the old modules.
- The root `DESIGN.md` was deleted in favour of this document, and the README
  and `AGENT.md` describe Iris as the UI toolkit.

## 12. Milestones

| Id | Milestone | Gate |
|---|---|---|
| I0 | Language prerequisites L1 (and L2/L3/R1 as confirmed) in ritz0 and ritz1 | spec section, tests on both compilers |
| I1 | `iris.core` layout: boxes, flex, grid, stack, measure protocol, diff by key, dirty propagation | host tests of layout results; a property test that arranging twice is a fixed point |
| I2 | `iris.core` paint: paint list, raster into a lent RGBA buffer, damage rects, theme roles, scale; text through angelo and images through imaging | golden-image tests at 1.0 and 2.0 scale; a test that one-node changes damage only that node |
| I3 | `iris.ui` runtime: `App<M>`, `Effect`, the runner on a prismd surface through `DisplayPort`, pointer, focus, keyboard nav, the accessibility tree, `TestUi` | headless tests through `TestUi`; one QEMU boot that maps an Iris surface |
| I4 | **The launcher on Iris** (first consumer); `wm/launcher.ritz` loses its geometry | launcher tests rewritten on `TestUi`; QEMU gate: ALT+`, type, Down, Enter launches |
| I5 | Greeter and prism-open's chooser (#5587) on Iris | their existing QEMU gates stay green |
| I6 | prism-wm's workspace layout computed by `iris.core` | `test_wm_layout.ritz` unchanged and green |
| I7 | Buddhafinger's graphical driver (#5588) as an Iris app with a `canvas` text grid | Buddhafinger opens and edits a file in Prism |
| I8 | IME and compose: pre-edit, candidate anchor, a compose-key input method | a test composing a non-Latin string |
| I9 | Tempest lowers CSS boxes onto `iris.core` (under the parked P9 browser milestone) | Tempest renders a flex page through Iris |

I1 and I2 are host-only and can run in parallel once I0's L1 lands. I3 needs
both. The launcher (I4) is the sign-off of the whole design: if the launcher
isn't clearly shorter and clearer than today's file, the API is wrong and
changes before I5.

### 12.1 Where I3 stands

The headless half of I3 is in `lib/ui/`: `Node<M>` and its builders and
modifiers (`node.ritz`), `App<M>` and `Effect` (`app.ritz`), the frame runtime
`Ui<M, G>` with pointer capture, hit testing, focus by identity, Tab order, key
bubbling, the accessibility tree, paint and damage (`ui.ritz`), and `TestUi`
(`testui.ritz`). Of §8's leaves, `image_part` is
a rect of an image's pixels scaled into a rect of the node's box and cut to it
(`PaintOp.ImagePart`), which the image viewer's canvas is. `image(index, size)`
is a whole image at its natural size in logical pixels, painted through the
same `ImagePart` at the output scale and shrunk to its room keeping its aspect.
`icon(index)` is an image's alpha drawn as a mask in the node's `Tone`
(`PaintOp.Icon`), a square its `TypeRole` high, so an icon beside a label
takes the label's size and ink and draws over a selected fill as text does.
Both are `Role.Image` nodes named by their `.label`; `ui.unlabelled()` finds a
focusable node with no name, as an icon-only button with no `.label`. `canvas(id)`
is built: a leaf sized by layout whose pixels the runtime keeps at its box's
size in physical pixels (`iris.core.canvas`), tells the app through
`.on_resize(fn(Size) -> M)` once per size, and lends to an `AppCanvas` app to
draw into after each update (`paint_canvases`; prism's `step_canvases`). Only
the boxes the app marks become damage (`PaintOp.Canvas`), so a frame that
marks nothing on a canvas never repaints it, and one that marks nothing at all
commits nothing. `scroll` is built (§4.6, §5.4). `TestUi` lends its canvases too (`canvas`, `canvas_mut`,
`paint_test_canvases`) and renders to a surface a test can read. `text_page` is a leaf for an app that sets its own text, as an editor does: runs, each with its pen position, baseline, size and look (bold, italic, underline), and marks such as a caret over them (`PaintOp.Page`, `iris.core.page`). A key pressed with Ctrl and a key that types reaches an app as `Key.Ctrl` of the lower case of what it types, and with Alt as `Key.Alt` of it. A canvas app may draw through its own surface over `CanvasPixels.rows()`, every row's bytes at once. One difference from §4 remains until the language catches up: a builder
names its message type, `column<Msg>()`, `text<Msg>(..)`, because a generic
call's type parameter is not yet inferred from the expected type.

The runner on a prismd surface through `DisplayPort` is prism's
`apphost/run.ritz`: it lays an app out at each size prismd configures,
turns keys into messages, the left button's presses, motion and releases into
`on_press`, `on_double_click`, `on_drag` and `on_click` and the wheel into
`on_wheel` or a scroll, lights the node under the pointer in the theme's
`Surface.Hovered` fill as the pointer moves (repainting only the node it
left and the node it reached), renders the images the app's image nodes
index, and commits only frames that changed. `TestUi.move_to` hovers as
the pointer would. The greeter (I5) is the QEMU boot that maps
an Iris surface: the `mode=prism-v2` stage of `test_prism_boot.sh`.

`iris.core`'s layout node is `LayoutNode`, so that it and `iris.ui`'s `Node<M>`
can be imported together.

## 13. Sign-off

1. **Accepted:** the API sketch in §4 and §9 (builder functions, positional
   required props with chained modifiers, the trailing child block, messages
   as values, and `fn(T) -> M` pointers for data-carrying events).
2. **Accepted:** leading-`.` modifier lines (§4.3), as part of L1's grammar.
3. **Accepted: no named arguments.** Ritz stays positional; optional props
   are modifiers. Revisit as a language question only if ritzlib shows many
   unreadable bool or number call sites.
