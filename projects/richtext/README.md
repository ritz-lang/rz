# richtext

The document model under the Ritz stack's rich-text editing: a document of
blocks, each holding UTF-8 text and the inline styles over it, the edits a
user makes to it, and undo and redo that restore it exactly. It loads and
saves documents as Markdown, and sets blocks into lines for display: the
caret's place for a position and the position under a point. It has no
views of its own beyond `richtext.app`, the editor as an iris.ui app, and
`richtext`, the program that runs it in a window on Prism. It depends on
ritzlib, angelo (font measurement), iris (geometry, the measure protocol
and the app runtime) and prism (the app host on a prismd surface, for the
program only).

## Using it

```toml
# ritz.toml
[dependencies]
richtext = { path = "../richtext" }
```

```ritz
import ritzlib.result { Result }

import richtext.document { EditError, Pos, TextRange }
import richtext.editor { Editor }
import richtext.style { InlineStyle }

fn demo() -> Result<(), EditError>
    var ed = Editor.new()
    let end = ed.type_text(Pos.new(0, 0), "Hello world")?
    ed.toggle_style(TextRange.new(Pos.new(0, 6), end), InlineStyle.Bold)?
    ed.split_block(Pos.new(0, 5))?          # Enter after "Hello"
    ed.undo()                               # the split
    Ok(())
```

| Module | API |
|---|---|
| `richtext.style` | `InlineStyle` (bold, italic, underline, code), `StyleSet`, `StyleRun`, `Runs` (a block's runs: `as_span()`, `styles_at`, `covers`, `set_style`) |
| `richtext.block` | `BlockKind` (paragraph, heading 1-3, bullet and numbered item; `continuation()`), `Block` (`as_view()`, `len()`, `kind`, `runs`, `is_boundary`) |
| `richtext.document` | `Pos`, `TextRange`, `EditError`, `Fragment`, `Document` (`blocks()`, `block(i)`, `check`, `prev_pos`/`next_pos`, `copy`, `insert`, `delete`, `to_text`, `eq`) |
| `richtext.editor` | `Editor`: `insert_text`, `type_text`, `type_over`, `end_typing`, `split_block`, `delete`, `toggle_style`, `set_kind`, `set_kinds`, `undo`, `redo` |
| `richtext.markdown` | `load_markdown(text)` (a `Result<Document, MarkdownError>`), `save_markdown(doc)` (a `String`) |
| `richtext.layout` | `TextMetrics` (what layout asks of fonts), `layout_block` (a `Paragraph`: `line(i)`, `size`, `caret_rect`, `hit`, `offset_on_line`), `layout_document` (a `DocumentLayout`: `caret_rect`, `range_rects`, `hit`, `up`, `down`), `BlockMeasure` (iris.core's `Measure` over a document's blocks) |
| `richtext.fonts` | `AngeloMetrics` (`TextMetrics` from angelo fonts: `new(regular, sizes)`, `set_face`), `Typeface`, `TypeSizes` |
| `richtext.app` | `RichText<T: TextMetrics, F: Files>` (an iris.ui `App<Input>`: `open(path, metrics, files)`, `document`, `caret`, `saved`, `markdown`, `status`), `Input`, `Files` (`DiskFiles`, or a test's fake), `Saved` |

## The model

- **Blocks.** A document is a list of blocks, never empty. A block is a
  kind, a `String` and its `Runs`.
- **Runs.** A block's text is covered end to end by runs, each a length in
  bytes and a `StyleSet`. Runs are normal: none empty, no two neighbours
  alike. So a toggle that restores a style restores the runs, and two
  documents that look alike compare equal.
- **Positions** are a block index and a byte offset on a UTF-8 character
  boundary. Every edit checks its positions and refuses one that is outside
  the document or inside a character (`EditError`), leaving the document
  unchanged; inserted text must be well-formed UTF-8.
- **Two edits.** Everything is an insert of a `Fragment` (rich text, one
  block per line) or a delete of a range, plus a change of block kind.
  Deleting across blocks merges them into the first, which keeps its kind;
  the fragment it removes keeps the later blocks' kinds, so inserting it
  back restores every block. A style toggle is a delete and an insert of the
  same text restyled. Enter is an insert of `"\n"`: the new block continues
  a list, and after anything else is a paragraph.
- **Undo.** Each user action is one step of edits; undo reverses them in
  reverse order, redo applies them again, and any new action clears redo.
  Text typed where the last typing ended joins that step, so a typed run of
  text undoes as one; a block break, a move of the caret or any other edit
  starts a new step. Text typed over a range deletes it in the same step.
- **Toggling** a style over a range turns it off when every character in
  the range has it, and on for all of them otherwise.

Each block's text is a flat `String` edited in place
(`String.insert_str`, `String.remove_range`). That is O(block length) per
edit, which is fine at paragraph sizes; a rope is for when a measurement
says otherwise.

## Layout

`richtext.layout` sets a block's runs into lines at a width, measuring each
character in its run's styles through `TextMetrics`; `richtext.fonts`
implements it with angelo fonts, a font per face (regular, bold, italic,
bold italic, code; a face without one is measured in the regular font) and
a pixel size per block kind. Coordinates are iris.core's logical pixels.

- **Breaking.** A line breaks after its last space when the next
  character would carry it past the width; spaces at the end of a line
  hang past it, and a word too long for a line breaks between characters.
  A line holds at least one character, so any width lays out. A list item
  is indented by its metrics' `indent`.
- **Lines** are as tall as the tallest style on them (ascent plus descent);
  an empty block is one line in the style typing there would take.
- **Caret.** A caret stands before each character and at the end. At a
  wrap the position shows at the start of the next line, so a wrapped
  line's last caret stop is before its last character.
- **Hit.** A point maps to the nearest caret stop on the line at its
  height, the earlier of two as near; above or below everything it takes
  the first or last line. For text with no zero-width characters, the
  point at any caret gives back its position.
- **Up and down** go to the line above or below, across blocks, at the
  caret's x or at a goal x the caller keeps from the move before, so a
  run of moves across short lines comes back to its column.

## The editor

`richtext [FILE]` (`src/main.ritz`) edits a Markdown file in a window on
Prism; FILE need not exist yet. With no FILE (the launcher's Rich Text) the
document is untitled: the first Ctrl+S writes `$HOME/Documents/Untitled.md`,
or `Untitled-2.md`, ... when that is taken, making `Documents/` if it is
missing, and the status line names that file from then on. Prism's registry
offers richtext for `.md` in Open with (Ctrl+Enter); buddhafinger stays the
default. `richtext.app` is the app: a toolbar (B,
I, U, H1-H3, bulleted and numbered list, Save) over a page that shows the
document as `richtext.layout` sets it at a fixed page width, and a status
line saying whether the file is saved.

- **Keys.** Text types at the caret. Enter splits the block; on an empty
  list item it ends the list. Backspace and Delete remove a character and
  join blocks at a block's edge. The arrows, Home and End move the caret;
  PageUp and PageDown move it a page's height. Up, Down, PageUp and
  PageDown keep their column across short lines.
- **Pointer.** A click puts the caret at the nearest position on the line
  under it (`DocumentLayout.hit`), wherever the page is scrolled to.
- **Selection.** Shift with any of those moves, or with a click, selects from
  where the caret was. What is typed, Enter, Backspace and Delete replace the
  selection, and one Ctrl+Z brings it back. That, a move or click without
  Shift, an undo or a redo ends the selection; a style, a block kind and a
  save keep it.
- **Scrolling.** The page fills the window between the toolbar and the
  status line; iris tells the app its height (`on_size`). After every edit
  and move the page scrolls the least that shows the caret's line with the
  page margin either side, never past the document's end; PageUp and
  PageDown scroll it with the caret.
- **Styles.** Ctrl+B, Ctrl+I and Ctrl+U (and the B, I and U buttons)
  toggle the style over the selection. With none they take the word at the
  caret, the characters other than spaces on both sides of it, and with
  spaces on both sides they do nothing. A heading or list button, or
  Ctrl+1, Ctrl+2 or Ctrl+3 for a heading level, turns the caret's block, or
  every block from one end of the selection to the other, into that kind, or
  back into paragraphs when they all are that kind already.
- **History and files.** Ctrl+Z undoes, Ctrl+Y redoes, Ctrl+S saves the
  document as Markdown; Escape closes. A file that does not load (unreadable,
  or not UTF-8) opens as an empty document and is never written.
- **Drawing.** The page is an iris `text_page` leaf: the app sets each line
  of each run itself and hands iris the runs, each with its pen position,
  baseline, size and look (bold, italic, underline), the selection as a
  highlight under each line it is on, and the caret as a mark. Only the lines
  in view are set. Code shows in the accent tone.

The `prismd` boot suite's `richtext` (`harland/tools/boot_suite.sh prismd`)
is its QEMU gate: prismd with
`/test/richtext_boot` as its one client opens `test/fixtures/boot_note.md`,
`tools/richtext_keys.py` types an edit over QMP (a word typed at the end of
the paragraph and bolded, a word made italic and one underlined, the next
block made a level-2 heading with Ctrl+2, Enter after a bullet item and a
second item typed, a bold on it undone with Ctrl+Z, then Ctrl+S and
Escape), and the file saved must equal `test/fixtures/boot_note.expected.md`.
`test_the_boot_gate_edit_saves_the_expected_markdown` makes the same edit
on the host.

`indium/tools/test_prism_boot.sh`'s `apps` stage (`PRISM_STAGES=apps
PRISM_APPS=richtext` for this part alone) drives `richtext` itself in a login
session: started from prism-wm's launcher, on an untitled document, it types
`richtext_keys.py`'s `COMPOSE` and the same edit, saves, and
`~/Documents/Untitled.md` must equal
`test/fixtures/launcher_note.expected.md`.
`test_the_launcher_gate_edit_saves_the_expected_markdown` is its host twin.

## Markdown

`richtext.markdown` loads and saves a document as a subset of Markdown, and
`load_markdown(save_markdown(d))` equals `d` for every document.

- **Blocks.** `# `, `## ` and `### ` start headings, `- ` a bullet item,
  `1. ` (any number up to nine digits) a numbered item; any other line is a
  paragraph. A blank line ends a block. A line that starts no block
  continues the paragraph or item above it, joined by a space; a heading
  is one line. `<br>` alone on a line is an empty paragraph. Saving puts a
  blank line between blocks, except between items of one list, and numbers
  each list from 1.
- **Inline.** `**bold**`, `*italic*` (`***` is both), `<u>underline</u>`
  and code spans: a run of backticks up to the next run as long, its
  content taken as written, one space off each end when both ends have one.
  A `*` opens only before text that is not whitespace and closes only after
  it. Each style pairs its own delimiters, so styles may overlap.
- **Escapes.** `\` before ASCII punctuation is that character. `&#N;` and
  `&#xH;` are the character they name, except NUL and line feed. Saving
  escapes the characters that would read as markup and writes as
  references the whitespace loading would trim or that sits just inside a
  `*` (`a* b *c` keeps its spaces as `a*&#32;b&#32;*c`; the spaces in
  `one **two** three` are outside and stay as they are), and every
  carriage return outside code.
- **Unknown Markdown is text.** `####`, `* ` and `+ ` lists, quotes,
  links, `_` emphasis, other HTML and named entities, and any delimiter
  without a partner load as the characters they are; nothing is dropped.
  Text that is not UTF-8 is refused (`MalformedText`, with its offset).

`fuzz/markdown.ritz` checks, for any bytes, that loading does not crash and
that what it loads is well formed and saves and loads back to itself:
`./rz fuzz richtext markdown`.

## Tests

`./rz test richtext`. `test/test_app.ritz` drives the editor through
iris's `TestUi` over an in-memory `Files`, including a file whose writes
fail. `test/test_editor.ritz` includes a property test:
seeded random sequences of every edit, over multi-byte text, then undo-all
must give back the original document and redo-all the result.
`test/test_layout.ritz` checks breaking, caret and hit mapping on fake
round-number metrics, including a seeded property test that every caret's
point hits back to its position; `test/test_fonts.ritz` checks angelo's
measures against the fonts' own tables.
`test/test_markdown.ritz` loads the hand-written files in `test/fixtures/`
and saves and loads seeded random documents built from text that means
something to Markdown.
