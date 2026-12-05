# richtext

The document model under the Ritz stack's rich-text editing: a document of
blocks, each holding UTF-8 text and the inline styles over it, the edits a
user makes to it, and undo and redo that restore it exactly. It has no
views and no UI; those are built on it by Iris. It depends on ritzlib only.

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
import richtext.style { Style }

fn demo() -> Result<(), EditError>
    var ed = Editor.new()
    let end = ed.type_text(Pos.new(0, 0), "Hello world")?
    ed.toggle_style(TextRange.new(Pos.new(0, 6), end), Style.Bold)?
    ed.split_block(Pos.new(0, 5))?          # Enter after "Hello"
    ed.undo()                               # the split
    Ok(())
```

| Module | API |
|---|---|
| `richtext.style` | `Style` (bold, italic, underline, code), `StyleSet`, `StyleRun`, `Runs` (a block's runs: `as_span()`, `styles_at`, `covers`, `set_style`) |
| `richtext.block` | `BlockKind` (paragraph, heading 1-3, bullet and numbered item; `continuation()`), `Block` (`as_view()`, `len()`, `kind`, `runs`, `is_boundary`) |
| `richtext.document` | `Pos`, `TextRange`, `EditError`, `Fragment`, `Document` (`block(i)`, `check`, `prev_pos`/`next_pos`, `copy`, `insert`, `delete`, `to_text`, `eq`) |
| `richtext.editor` | `Editor`: `insert_text`, `type_text`, `split_block`, `delete`, `toggle_style`, `set_kind`, `undo`, `redo` |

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
  starts a new step.
- **Toggling** a style over a range turns it off when every character in
  the range has it, and on for all of them otherwise.

Each block's text is a flat `String` edited in place
(`String.insert_str`, `String.remove_range`). That is O(block length) per
edit, which is fine at paragraph sizes; a rope is for when a measurement
says otherwise.

## Tests

`./rz test richtext`. `test/test_editor.ritz` includes a property test:
seeded random sequences of every edit, over multi-byte text, then undo-all
must give back the original document and redo-all the result.
