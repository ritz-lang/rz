# Iris - the Ritz UI toolkit

Guidance for agents working in `projects/iris`. What Iris is, its API and its
milestones are in [`docs/DESIGN.md`](docs/DESIGN.md); read the section for the
part you are changing before you change it. The [README](README.md) is the
short tour.

---

## What Iris is

Iris is how a Ritz program draws a user interface. An app describes its
screen as a tree of components built from its state
(`view(@State) -> Node<Msg>`), and changes state in one place
(`update(@&State, Msg)`). Iris lays the tree out, paints it, routes input
back as messages and hands its host only the pixels that changed. App code
never writes a pixel offset.

It is a library (`[[lib]] iris`), with two layers:

| Layer | Directory | What it is |
|---|---|---|
| `iris.ui` | `lib/ui/` | The app toolkit: `Node<M>` and its builders and modifiers (`node`), `App<M>`, `AppCanvas` and `Effect` (`app`), the frame runtime `Ui<M, G>` with hit testing, focus, keys and the accessibility tree (`ui`), what a picture node measures and paints (`art`), how far scrolls are scrolled and where that puts each node (`scrolls`), wheel, drag and double-click steps (`gesture`), the compose-key input method and pre-edit (`compose`, `preedit`), and `TestUi` (`testui`) |
| `iris.core` | `lib/core/` | The engine: the node arena (`tree`), geometry and `Style` (`geom`, `style`), flex, grid and the measure protocol (`flex`, `grid`, `layout`), diff by key (`diff`), the paint list and damage (`paint`), a canvas leaf's pixels (`canvas`), rasterising into a lent RGBA buffer (`raster`, `pixels`, `color`), text through angelo (`text`, `page`) and theme roles (`theme`) |

`iris.ui` builds on `iris.core`; `iris.core` never imports `iris.ui`. Text is
measured and drawn through angelo, images decoded by imaging.

Who uses it: prism hosts Iris apps on a prismd surface
(`prism/src/apphost/run.ritz`) and its launcher is one; calc, imgview and
richtext are Iris apps; jamz builds an Iris theme; Tempest lowers CSS boxes
onto `iris.core` (`tempest/lib/layout/flow.ritz`).
A change to a public type or function reaches all of them.

To see a change, draw a real app on this host: `./rz build jamz --target-os
linux`, then `projects/jamz/build/debug/jamz-preview --scene playing --png
x.png` ([iris-preview](../iris-preview/README.md)). calc has one too.

Iris is not a browser engine: CSS parsing and the cascade are Lexis's and
Tempest's, and the window manager is Prism's.

---

## Testing

From the monorepo root (`./rz` sets `RITZ_PATH`):

```bash
./rz build iris
./rz test iris                     # every test/test_*.ritz
```

Tests are host tests, one file per area: `test_core_*` for `iris.core`
(layout results, diff, paint and damage, raster, golden images in
`test/golden/` at 1x and 2x) and `test_ui_*` for `iris.ui`, which drive an
app headlessly through `TestUi`, by role and name rather than coordinates.
Shared helpers are in `test/support/`: fake `Measure`s, the paint scene, and
the keypad app the `iris.ui` tests drive. A test file imports them as
`test.support.<name>`.

A change to a public API is also checked in its users: `./rz test prism`,
`./rz test tempest`, and the apps above. Build output must be free of
warnings.

---

## Writing Ritz here

Write Ritz from the rule book, not from memory and not from older code
elsewhere in the tree:

- [`.claude/rules/ritz.md`](../../.claude/rules/ritz.md), the core card: the
  syntax you will get wrong, how parameters, errors and ownership are
  written, the shape of a module, the comment rule.
- The topic pages it indexes under `.claude/skills/ritz/` (text, errors,
  ownership, types, numbers, design, performance, safety, async).
- [`projects/ritz/docs/STANDARD.md`](../ritz/docs/STANDARD.md), the rules
  themselves, and `/ritz-review` on your diff before you commit.

Where Ritz cannot yet say what the design asks for (DESIGN.md §10 and §12.1
list the gaps), fix the language; don't work around it in Iris.

---

*Part of the Ritz ecosystem. See `AGENTS.md` (repo root) for the monorepo's
doctrines: no concessions, TDD, warnings are bugs.*
