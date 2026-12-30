# Buddhafinger

A modal (Vim-style) terminal code editor written in Ritz, for Linux first and
then Harland. [`docs/BUDDHAFINGER_PROPOSAL.md`](../../docs/BUDDHAFINGER_PROPOSAL.md)
is the design and AGAST epic #4782 tracks the work. The core (buffer,
screen, modes and the first-release commands), the Linux save, the Linux
event loop, lexical colors and the ritz-lsp client are in: `buddhafinger
[FILE]` edits FILE on the terminal on stdin.
On Harland, `buddhafinger [--rows N] [--cols N] [FILE]` edits it on the
serial console (AGAST #4833), or in a terminal pane on the Prism desktop.
Started by prism-session (the launcher's Buddhafinger row, a file the
launcher found, or `prism-open FILE` at a Prism terminal's prompt), it is a
window of its own: a Prism display client drawing
the editor's cells in pixels.

## Pickers

`:Files` shows the working directory as a tree in a pane on the left, as
NERDTree does (`.git` and `build` left out, at most 20000 entries): the
root's path, `.. (up a dir)`, then directories (`▸` closed, `▾` open, a
`/` after the name) before files, each by name with case aside, two
columns further in per level; an executable ends in `*`, a link shows
` -> ` and its target, and directories, executables and links take the
theme's colors. The selected row is a cursor line across the pane, the
current file is bold, and the pane opens on it. `:Files` again closes
the pane, which keeps what was open for the next time.

| Keys in the tree | What they do |
|---|---|
| `o` Enter | open the file beside the pane (which stays) and go to it; open or close a directory; on `..` go up |
| `go` | open the file, staying in the tree |
| `i` `s` | open the file in a new window above, beside |
| `O`, `x`, `X` | open a directory and all below it; close the parent; close all below |
| `p` `P`, `K` `J` | to the parent, the root; to the first, the last sibling |
| `C`, `u` `U` | the directory becomes the root; its parent does (`U`: the old root kept open) |
| `r` `R` | read the listing again, keeping what was open |
| `I`, `?`, `q` | hidden files shown or hidden; the help; close the pane |
| `j` `k` `h` `l`, arrows | move; close (or go to the parent), open |
| Escape, Ctrl-W `l` | back to the window; Ctrl-W `h` from the leftmost window comes back |

NERDTree's `t` (a tab) has no Buddhafinger counterpart, and its file menu
(`m`: create, rename, delete) is not here yet.

`:Buffers` opens a picker over the buffer list, a buffer with pending
edits marked `[+]`. Type to narrow it: the letters in order anywhere in
the name, runs and word starts ranked first. Up/Down or Ctrl-P/Ctrl-N
move, Enter shows the buffer (as `:b` would), Escape closes. Vim's
lower-case `:files` and `:buffers` are still `:ls`.

## Workspace search and quickfix

`:vimgrep /pattern/[g][j] [glob ...]` searches the working directory's
files (the picker's list) for a pattern in Vim's regular expressions, only
the files a glob names when there are globs (`*.ritz`, `src/**`,
`**/test_*.ritz`): a file with a buffer as the buffer holds it, a binary
one (a NUL in its first 8000 bytes) not at all. `g` lists every match on a
line, not only the first; `j` stays put rather than going to the first.
`:grep pattern [glob ...]` is the same with a bare pattern. The matches,
at most 10000, are the quickfix list: `:cn [N]` and `:cp [N]` (`:cN`) go
through it, `:cc [N]`, `:cfirst [N]` (`:crewind`) and `:clast [N]` to an
entry, each showing `(k of n): text`; an entry follows edits to its
buffer. `:copen` shows the list in the picker, `file|line col c| text`.

## Substitution and registers

`:[range]s/pattern/replacement/[flags] [count]` substitutes as Vim's does.
The range is `%`, `.`, `$`, a line number, two of them split by `,`, or
`'<,'>` (the last Visual selection's lines; `:` in Visual mode types it),
each with `+N` / `-N` after. In the replacement `&` and `\0` are the
match, `\1`..`\9` its groups, `\r` a line break, `\u` `\l` `\U` `\L`
`\e` change case and `~` is the last replacement; an empty pattern is the
last search's, and a bare `:s` repeats the last substitution. Flags: `g`
every match on a line, `c` ask at each (y/n/a/q/l), `i` / `I` ignore or
respect case, `e` no error when nothing matches. One undo step per
command; the cursor ends on the last line substituted, and more than two
substitutions say "N substitutions on M lines".

`"x` before an operator, a put or a Visual command names its register:
`"a`..`"z` (upper case appends), `"0` the last yank, `"1`..`"9` deletes of
a line or more, `"-` small deletes, `"_` the black hole, and the read-only
`"/` (last search), `":` (last command), `".` (last insert) and `"%` (the
file name); with no name the unnamed register is used as before.
`:reg[isters]` / `:di[splay] [names]` lists them, and Ctrl-R and a name
types one in Insert mode or on the command line.

`"+` and `"*` are one register, the clipboard. In a window on the Prism
desktop it is shared with the other programs: Ctrl+Shift+C copies a Visual
selection into it (`"+y`), and Ctrl+Shift+V pastes it over a selection
(`"+p`) or at the cursor in Insert mode (Ctrl-R `+`). A paste that cannot
be read changes nothing and says why. In a terminal it is a register like
any other.

## Mappings and the config file

`:map {lhs} {rhs}` maps keys as Vim's does, in Normal, Visual and
Operator-pending mode; `:nmap`, `:vmap` / `:xmap`, `:omap`, `:imap` and
`:cmap` in one mode, `:map!` in Insert mode and on the command line. Each
has a `noremap` form (`:nnoremap`, `:inoremap`, `:noremap!` ...), whose
rhs isn't mapped again, and an `unmap` form (`:nunmap`, `:unmap!` ...);
with no rhs they list the mappings. Keys are written in Vim's notation
(`<CR>` `<Esc>` `<Tab>` `<BS>` `<Space>` `<lt>` `<Bar>` `<C-x>` `<F5>`
`<Up>` `<Nop>` ...), and `<leader>` is `:let mapleader = ","`'s key (`\`
until one is set) when the mapping is defined. Keys that may still become
a longer mapping wait a second for the rest, then go in as typed. A
mapping that keeps mapping itself stops at 1000 (E223).

At start `$XDG_CONFIG_HOME/buddhafinger/init`, else
`~/.config/buddhafinger/init`, runs: a command a line as typed after `:`
(`set sw=2`, `nnoremap <leader>w :w<CR>`), `"` starting a comment. No file
is fine; its errors show on the message line with their line numbers.
Then `<leader>f` opens `:Files` and `<leader>b` `:Buffers`, unless the file
mapped those keys itself.

## Indenting and brackets

`:set` takes `autoindent` (`ai`, on), `shiftwidth` (`sw`, 4), `expandtab`
(`et`, on) and `tabstop` (`ts`, 8) in Vim's forms (`:set noai sw=2`,
`:set et!`, `:set sw?`, `:set sw+=2`, `:set ts&`). The defaults are
Ritz's, four-space levels and no tabs (the Ritz lexer refuses a tab in an
indent).

With `autoindent`, Enter, `o` and `O` start the new line with the line's
indent; in a `.ritz` file Enter and `o` add a level after a line that
opens a block (one ending in `:`, `=>` or an open bracket, or starting
with `fn`, `if`, `else`, `while`, `for`, `loop`, `match`, `struct`,
`enum`, `trait` or `impl`), read through the lexer so strings and comments
don't count. An indent left with nothing typed after it goes again on
Escape or Enter. With `expandtab` Tab types spaces. `>>` and `<<` (with a
count, the lines), `>{motion}` and `<{motion}`, and Visual `>` and `<`
(the count is the levels) shift lines by `shiftwidth`; `tabstop` is also
how wide a tab is drawn.

`%` goes from the first bracket at or after the cursor to its match, `()`
`[]` `{}`, across lines, and is a target for an operator (`d%`); in a
`.ritz` file brackets in strings and comments are skipped. `{count}%`
goes that percent of the way through the file. When the cursor is on a
bracket whose match is in the window, both are drawn on a cyan
background.

## Text size

In its own window on the Prism desktop, Ctrl+= and Ctrl+- (or the keypad's
+ and -) make the text a pixel larger or smaller, from 8 to 48 pixels, and
Ctrl+0 goes back to the size the window opened with. The window keeps its
size, the status line its own, and the grid is laid out again to fit.
`:set fontsize=20` asks for
a size and `:set fontsize=0`, the default, for the display's own. A
terminal draws its own text, so there the option changes nothing.

## Keys

The keys work as Vim's (`:help index`); a count goes before any of them.

| Mode | Keys | What they do |
|---|---|---|
| Normal | `h` `j` `k` `l`, arrows, `w` `b` `e` `ge`, `W` `B` `E` `gE` | move; the capitals take any run of non-blanks as a word |
| Normal | `0` Home, `^`, `$` End, `_`, `+` Enter, `-` | line start, first non-blank, line end; the first non-blank of a line below or above |
| Normal | `f` `F` `t` `T` and a character, `;` `,` | find it on the line (`t` `T` stop before it); again, the same way or the other |
| Normal | `gg` `G`, `{` `}`, `%`, `H` `M` `L` | a line; the next empty line; the matching bracket; the window's top, middle or bottom line |
| Normal | `gj` `gk` `g0` `g$`, `n` `N` `*` `#`, `/` `?` | screen rows; search |
| Normal | Ctrl-F Ctrl-B PageDown PageUp, Ctrl-D Ctrl-U, Ctrl-E Ctrl-Y | a page, half a window (a count sets how many lines, as Vim's `'scroll'`), a line |
| Normal | `zt` `zz` `zb`, `z<CR>` `z.` `z-` | the cursor's line to the window's top, middle or bottom (the second three also to its first non-blank) |
| Normal | `i` `a` `I` `A` `gI` `gi` `o` `O` | Insert mode: before or after the cursor, at the first non-blank, the line's end, column 0, where Insert mode last stopped; on a new line |
| Normal | `d` `c` `y` `>` `<` `g~` `gu` `gU` with a motion or a text object; doubled for lines | the operators |
| Normal | `x` Delete, `X`, `s`, `S`, `D` `C` `Y`, `p` `P` | shorthands: `dl` `dh` `cl` `cc` `d$` `c$` `yy`; put |
| Normal | `r` and a character, `R`, `~`, `J` `gJ` | replace characters (`r` Enter breaks the line), Replace mode, toggle case, join lines with or without a space |
| Normal | `u` Ctrl-R, `.`, `q` `@`, `"` | undo, redo, repeat, macros, registers |
| Normal | `v` `V` Ctrl-V, `gv`, `:` | Visual modes, the last selection, the command line |
| Normal | `ZZ` `ZQ`, Ctrl-W and a key, `K` `gd` Ctrl-O Ctrl-T Ctrl-N | write when changed and close, close dropping changes; windows; the language server |
| Text objects | `iw` `aw` `iW` `aW` `ip` `ap`, `i(` `a(` `ib` `i[` `i{` `iB` `i<` (and the closing brackets), `i"` `a"` `i'` `` i` `` | after an operator or in Visual mode; brackets nest with a count, quotes pair along the line |
| Visual | every motion, `o` `O`, `d` `x` `c` `s` `y` `>` `<` `~` `u` `U` `g~` `gu` `gU`, `r`, `p` `P`, `J` `gJ`, `:` | on the selection |
| Visual | `D` `X` `Y` `C` `S` `R` | on the selection's lines (`D` and `C` in a block: to each line's end) |
| Visual Block | `I` `A`, `$` | insert on every line; to each line's end |
| Insert | arrows, Home End, PageUp PageDown | move; the change so far is one undo step and one `.`, and what is typed after is the next (an `i` there) |
| Insert | Backspace Ctrl-H, Delete, Ctrl-W, Ctrl-U | delete before, under, the word before and the line before the cursor (Ctrl-W and Ctrl-U stop once where typing began; at a line's start they join it to the line above) |
| Insert | Enter, Tab, Ctrl-R and a register, Ctrl-N, Escape | |
| Replace | arrows, Home End, PageUp PageDown, Backspace, Escape | as in Insert mode |

Not there yet, each for its reason:

| Keys | Why |
|---|---|
| Ctrl-I / Tab in Normal mode | the jump list is a stack Ctrl-O pops: there is nothing to go forward to |
| Ctrl-Left Ctrl-Right Shift-Left Shift-Right in Insert mode | no front end tells the editor about the modifier: ritzlib.termsession folds it off an arrow, prismterm's keys and Iris's have none for left and right, so each arrives as the plain arrow |
| `m` `'` `` ` `` and the marks | the editor keeps no marks but `'<` and `'>` |
| `(` `)`, `is` `as`, `it` `at` | no sentence or tag motions yet |
| `U`, `&`, `g;` `g,`, `gp` `gP`, `g*` `g#`, `gq`, `=`, `!` | not yet: undo line, repeat `:s`, the change list, put and move past, partial-word search, formatting, indenting and filtering operators |
| Ctrl-A Ctrl-X, Ctrl-G, Ctrl-L, Ctrl-] | not yet: number increments, file info, redraw, tags |
| Insert Ctrl-O, Ctrl-T Ctrl-D, Ctrl-V, Ctrl-E Ctrl-Y, Ctrl-A, Ctrl-K, Insert | not yet: one Normal command, indent, a literal key, copy from below and above, the last insert, digraphs, toggling Replace mode |
| `I` and `A` in Visual and Visual Line mode | Vim's only insert on a block |

## Blocks, repeat and macros

Ctrl-V selects a block: the rectangle of display columns (a tab to its
stop) between the cursor and where it began, on each line between; `$`
takes it to every line's end. `d` `x` `c` `y` work on it, its pieces
going to the register as a block (`b` in `:reg`); `r` and a character
replaces every selected character (in `v` and `V` too); `I` and `A`
insert before or after it on every line (`I` skips lines too short to
reach it, `A` pads them out); `o` and `O` go to the other corners; `gv`
selects it again. `p` and `P` of a block register put its pieces on the
lines from the cursor down, at the cursor's column.

`R` overwrites: each character typed replaces the one under the cursor,
and past the end of the line extends it; Backspace puts back the last one
overwritten, Escape ends it. The session is one undo step.

`.` repeats the last change with its count (a count typed before it
replaces it), its register, its motion and what its Insert or `R`
session typed; a Visual change repeats on a selection the same size from
the cursor. A count before `i` `a` `o` `O` or `R` types the text that
many times.

`q` and a register (`a`-`z`, `A`-`Z` to append, `0`-`9`, `"`) records
the keys typed into it, `q` again stops (`recording @a` shows meanwhile);
`@` and a register plays them, with a count, `@@` the last played and
`@:` the last command line. The register holds the keys as Vim writes
them, so `"ap` shows them and yanked text plays. A key that fails (a
motion that can't move, a search that finds nothing, a key with no
meaning) stops the playing, which is how a recursive macro ends.

## Language server

A `.ritz` file starts ritz-lsp as a child process, with `RITZ1` pointing at
`ritz1`. Which server: `$BUDDHAFINGER_LSP` if set (empty turns
it off), else the monorepo's `projects/ritz-lsp/build/debug/ritz-lsp`
beside this editor, else `ritz-lsp` on `$PATH`; `RITZ1` is `$RITZ1`, else
the monorepo's `ritz1`, else the one on `$PATH`.

- Diagnostics come on their own after each change (the editor sends no
  request for them) and show underlined, errors in red, only while they are
  for the text on screen; the cursor line's message shows on the message
  line.
- Each `.ritz` buffer is its own document on the server, synced while it
  is in the buffer list and closed when `:bd` deletes it; each window shows
  its buffer's diagnostics.
- `K` shows hover on the message line; `gd` goes to the definition, in this
  file's buffer or another's; `Ctrl-O` or `Ctrl-T` goes back.
- `Ctrl-N`, in Normal or Insert mode, asks for completions at the cursor
  and shows them in a menu: Up/Down or Ctrl-P/Ctrl-N move, Enter finishes
  the word before the cursor with the selected one, Escape closes the menu.
- Files over 1 MiB are not synced (`lsp: off (large file)`): colors and
  editing are unaffected.
- When the server fails or exits the status line says so (`lsp: exited
  (status 1)`) and editing goes on.

## Layout

- `src/core/`: the editor core (`buffer` with its undo `history` and
  `utf8` cursor stepping, `screen`, which also draws the Visual selection,
  windows' status lines and separators, `modes`, `commands`, `normal`,
  which decodes Normal- and Visual-mode keys (counts, operators, motions
  and Ctrl-W window commands) into `actions`' commands, `motions`, where
  the word, find and paragraph motions go, `layout`, the windows' frame
  tree sized equally as Vim's, `editor`, which applies typed keys to the
  buffer list and its windows, `workspace`, `:e`, `:w`, the journal's
  prompt and `:vimgrep`, `pane_keys`, the picker's and the tree's keys, `picker`, the `:Buffers` / `:copen` overlay
  with its fuzzy matcher and ranking, `tree`, the `:Files` pane, `complete`,
  the completion menu, `replace`, an `R` session's overwrites, `textobj`, the text objects,
  `case`, `~` `g~` `gu` `gU`'s case changes, `quickfix`,
  the `:vimgrep` list and
  the way through it, `registers`, where yanks and deletes go and puts come
  from, `substitute`, `:s`'s argument, replacement and the substitution
  over a range, `mappings`, the key notation, the `:map` table and the
  typeahead that resolves typed keys through it, `options`, the `:set`
  options, `indent`, an indent measured and written, `brackets`, `%`'s
  bracket matching, and `paint`, which composes one frame
  of every window, and the picker over them, for the terminal). It does no terminal or OS
  I/O, so it is tested without a terminal: files go through the
  `FileStore` seam in `files`, which the platform implements.
- `src/syntax/`: lexical colors. `lexer` splits one line into tokens (no
  state crosses a line in Ritz); `highlight` caches each line's colored runs
  for the screen, and an edit re-lexes only the lines it touched.
  `test_lexer.ritz` fails when ritz1's keyword table and the lexer's drift.
  `marks` draws diagnostics over those colors. `blocks` says which Ritz
  lines open an indented block, for autoindent.
- `src/lsp/`: the language client, no I/O: `wire` (UTF-16 columns, JSON-RPC
  frames, the outbox that keeps a partly written frame and coalesces
  full-text changes that haven't started) and `client` (initialize and
  capabilities, sync by revision, hover and definition tied to revisions,
  timeouts, version-matched diagnostics).
- `src/platform/`: the platform adapters that do that I/O: `linux` (the
  terminal session and event loop: raw mode on the alternate screen, one
  `poll` on the terminal and a signalfd with the Escape timeout and the
  mapping timeout as its deadlines, the config file run at start,
  Ctrl-Z/SIGTSTP suspend, SIGCONT resume, SIGWINCH resize,
  SIGTERM/SIGINT/SIGHUP exit, the terminal restored on every way out) and
  `save` (`LinuxFiles`, the Linux `core/files` `FileStore`: temp file, fsync,
  rename, directory fsync, permissions kept, external-change check against
  what each file's own last load or save saw),
  `walk` (the file picker's list: the working directory's tree through
  ritzlib's sorted walker, `.git` and `build` skipped, symlinks not entered,
  bounded in files and depth),
  `lsp` (ritz-lsp on nonblocking pipes in the same poll, a bounded amount of
  pipe work per loop turn, a bounded stderr log, EOF and EPIPE ending the
  session),
  `harland` (the console session: termsession's raw mode, the terminal's
  size when it answers, else 24 x 80, with `--rows` and `--cols` overriding,
  KeyReader's timed
  console read for the Escape timeout, input overruns reported) and
  `harland_save` (`HarlandFiles`: the whole file in one write, opened
  `O_SYNC` so that for `/var` the checked close is the durable commit, all
  or nothing; a failure keeps the buffer dirty and the old file; no file
  picker list yet, AGAST #4947), and
  `save_contract` (the cases every `FileStore` passes, generic over a disk
  fixture: Linux runs them in `test_save.ritz`, Harland in
  `bf-save-contract`).
  `window` (`TextGrid`: the editor's frame rastered by `raster` into the
  pixels of an Iris canvas, laid out a row taller than the canvas while
  one window is open so that its status line can be shown below it, and
  only the rows each frame changed marked), `editor_app` (`EditorApp`: the
  editor as an Iris app, a column of the grid canvas, which has the
  keyboard and Tab, and the status line as text), `iris_keys` and
  `term_keys` (an iris.ui `Key` as the keys a terminal would send),
  `clip_refusal` (why prismd refused a paste, in words),
  `prism` (`EditorWindow`: the app on a Prism display surface, its keys
  named by prism's `iris_key`, the pointer, clipboard and focus driven on
  the grid, each frame committed with its damaged bands, the compositor's
  Close refused while an edit is unsaved) and `desktop` (the
  window opened on the display connection prism-session grants on stdin,
  with Harland's saves; nothing when stdin is a terminal).
- `src/main.ritz`: the `buddhafinger` binary, `platform/linux`'s `run_editor`
  on stdin. `src/main_harland.ritz`: the Harland one
  (`build/debug/buddhafinger.harland.elf`): `platform/desktop` when
  prism-session granted a display, `platform/harland` otherwise.
  `src/main_save_contract.ritz`: `bf-save-contract`, the save contract on
  Harland (`run`, `prepare`, `fault`, `check` TAG, on `/var/contract-TAG-*`).
- `bench/`: the performance benchmarks (AGAST #5276), on ritzunit's BN1
  harness: buffer insert/delete, a whole-file search, and a full-screen
  render. `src/bench/workloads.ritz` generates the buffer they edit;
  `bench/baseline.json` is the checked-in reference. Run them with
  `./rz bench buddhafinger` or `make -C projects/buddhafinger bench-check`;
  `bench/README.md` says how.
- `test/`: the ritzunit suites. `test_buffer_fuzz.ritz` runs seeded random
  edits against a reference buffer; a failure prints its seed, and
  `BF_FUZZ_SEED=<seed> make -C projects/buddhafinger test` replays it alone.
  `test_lsp_wire.ritz` and `test_lsp_client.ritz` drive the language client
  with scripted messages; `test_lsp_server.ritz` runs it against scripted
  servers (`test/fake_lsp/*.sh`) on real pipes, a stalled one flooding its
  stderr included; `test_lsp_editor.ritz` runs the editor with a scripted
  server and with the real ritz-lsp on a pty (the latter skipped, saying
  so, where ritz-lsp isn't built).
  `test_mappings.ritz` drives the key notation, the mapping table and the
  typeahead; `test_config.ritz` the `:map` commands in the editor, the
  config file and the default bindings; `test_code_editing.ritz` the
  `:set` options, autoindent, shifting, `%` and the match highlight.
  `test_terminal.ritz` runs the editor on a pty: open, edit, save and exit,
  a bare Escape, Ctrl-Z and SIGTSTP then SIGCONT, SIGTERM/SIGINT/SIGHUP,
  a resize, and a config file's mappings with the mapping timeout,
  comparing the terminal's attributes before and after each.
  `test_save.ritz` runs the save contract and the Linux-only cases;
  `test_harland_save.ritz` runs the Harland save's every step and failure
  against a scripted kernel.
- `tools/test_harland_console.sh`: the Harland acceptance test. It boots the
  shell image with the editor under QEMU (KVM where it works) seven times on
  one storage disk and drives it over the serial console
  (`tools/harland_console.py`): edit, bare Escape, save, reopen, the shell's
  terminal state, an empty save, kills before and after the save's write,
  reboots, the save contract (`bf-save-contract`), the `fault-persist` and
  `fault-sync` boot options (the save fails, the old file stays, after a
  reboot too), and a boot with no storage device.

## Build and test

```bash
make -C projects/buddhafinger test            # the suites, then the QEMU test
make -C projects/buddhafinger harland-test    # the QEMU test alone
```

The editor builds and tests with `ritz1` only, and the Makefile
passes it to every `rz` call (`rz`'s default is ritz0). rz.toml's
`[workspace.exclude]` keeps the package out of the `rz build --all` /
`rz test --all` sweeps; CI's gate is main.yml's builder-matrix job, which
runs the package's tests in the published builder image (AGAST #4826).
`projects/ritz/tools/test_buddhafinger_isolation.py` pins the exclusion,
this Makefile entry, and that matrix entry.

## Benchmarks

```bash
./rz bench buddhafinger                       # the benches, results printed
make -C projects/buddhafinger bench-check     # compared with bench/baseline.json
```

`bench/README.md` describes the benches and their metrics;
`bench/baseline.json` is the checked-in reference.
