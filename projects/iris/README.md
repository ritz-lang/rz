# Iris

The Ritz UI toolkit: describe the screen as a tree of components built from
your state, and Iris lays it out, paints it, routes input back to you and
sends Prism only the pixels that changed.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Overview

Every Prism screen so far places its pixels by hand: the launcher, the
greeter and each new dialog keep one copy of their layout arithmetic for
painting and another for mapping clicks back. Iris replaces that with one
model, React's (functional components, one-way data, one store), written the
Ritz way: an indented tree of plain function calls, enums for messages, and
no closures, hooks or garbage collector.

An app supplies two functions:

- `view(@State) -> Node<Msg>` builds the tree for the current state.
- `update(@&State, Msg)` is the only place app state changes. Widgets emit
  `Msg` values; they never call back into app code.

Iris diffs each new tree against the last by key, re-lays out only the dirty
subtrees, repaints only what moved or changed, and submits damage rects to
prismd. App code never writes a pixel offset.

The toolkit has two layers:

| Layer | What it is |
|---|---|
| `iris.ui` | Widgets (text, field, button, list, ...), the `App` runner, the theme, and `TestUi` to drive an app headlessly by role and name |
| `iris.core` | Node tree, diff by key, layout (flex, grid, stack, measure), paint list, damage, hit testing, focus and the accessibility tree |

prism-wm's tiling and Tempest's CSS boxes are laid out by `iris.core` as
well. Text is measured and drawn through angelo, images through imaging.

The design, API and milestones are in [`docs/DESIGN.md`](docs/DESIGN.md).

## Usage

`iris.core` layout as it works today: build a tree, give it a `Measure` that
sizes leaf content, and lay it out into a viewport.

```ritz
import iris.core.geom { Insets, Size }
import iris.core.layout { Measure, layout }
import iris.core.style { Style }
import iris.core.tree { LayoutTree, NodeId, layout_tree_new }

# Lays out an icon and a label side by side in a 300x100 viewport.
fn place<M: Measure>(m: @&M, icon: i64, label: i64)
    var t: LayoutTree = layout_tree_new()
    let root: NodeId = t.row(Style.new().pad(Insets.all(5.0)).gap(10.0))
    let a: NodeId = t.leaf(icon, Style.new())
    let b: NodeId = t.leaf(label, Style.new())
    t.add_child(root, a)
    t.add_child(root, b)
    layout(@&t, root, Size { width: 300.0, height: 100.0 }, m)
```

A second `layout` of an unchanged tree arranges nothing; `mark_dirty` on a
node re-lays out that node and its ancestors only.

## Building and testing

```bash
# From the monorepo root; `rz` sets RITZ_PATH itself
./rz build iris
./rz test iris
```

## Status

**Milestone I1 (`iris.core` layout) in progress.** `iris.core` has the node
tree, flex rows and columns, the track grid, stacks, the measure protocol and
diff by key (`test_core_tree`, `test_core_layout`, `test_core_diff`). Paint,
damage and `iris.ui` are not built yet; the launcher is the first app to move
onto Iris. `./rz test iris` passes 7 files, 83 tests.

The older `lib/` code (`style`, `tree`, `layout/box`, `composite`, `paint`,
`hit`) is the CSS render tree Iris used to be. It is replaced, not migrated:
its box model and layer ideas carry into `iris.core`, and computed CSS styles
move to Tempest (`docs/DESIGN.md` §11).

## License

MIT License - see LICENSE file
