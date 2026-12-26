# iris-preview

Runs an Iris app on the Linux host with no display: one of its scenes to a
PNG, or live in a browser tab that follows every save. The app is the real
one under prism's `Host`, with angelo's glyphs, on a display held in memory.
The design is [`iris/docs/DESIGN.md`](../iris/docs/DESIGN.md) §14.

## Live in a tab

```bash
./rz build iris-preview
projects/iris-preview/build/debug/iris-preview jamz --scene stopped --size 400x480
# prints http://127.0.0.1:PORT/?t=TOKEN: open it (forward the port from a remote host)
```

Run it from the workspace root. It builds `<package>-preview` with rz and
starts it with `--serve`, and every quarter second stamps the sources of the
package and its dependencies. On a change it builds again, starts the new
program and replays the **input log** to it, so the app comes back where you
left it. A build that fails leaves the old program running and its frame up,
with the compiler's words beside it; a program that dies leaves the frame
up with its standard error.

The log holds what you did, not what the app was told: `click button
"Shuffle" at 12,8`, `press Down`, `type "foo"`, `resize 400x480 at 2`,
`wait 1200`. A pointer step names its node by role, name and which twin,
and its point from the node's top-left, so it still lands when an edit
moved the button. A step whose node is gone stops the replay there (`stopped
at step 2 of 3: no button "Shuffle"`); the steps after it are kept for an
edit that brings the node back, and dropped once you act on what is shown.
**reset** empties the log. Time stands still but for a `wait`; the tab logs
the time between two clicks, so a double-click replays as one and two
clicks a second apart as two. Replay costs about 20 ms of CPU a click for
jamz at `-O0`.

The tab listens on 127.0.0.1 only, wants the token it printed in every
request and refuses any `Host` but `127.0.0.1:PORT` and `localhost:PORT`.

A preview program with `--serve` reads one JSON request a line and answers
one a line (`iris_preview.session`): a step, as `iris_preview.step` writes
it; `click_at`, `drag_at` or `wheel_at` a point, which it answers with the
step it made; `frame`, the pixels; `tree`, the accessibility tree. Each
answer has `ok`, an `error` when it is false, and `asked` when the app made
a request of its window, which nothing carries out.

```bash
./rz build jamz --target-os linux
projects/jamz/build/debug/jamz-preview --list
projects/jamz/build/debug/jamz-preview --scene playing --size 400x480 --scale 2 --png x.png
```

`--size` is in logical pixels, up to 2048 a side, and defaults to the size the
app asks for; `--scale` is 1 to 4. With no `--scene` the first is drawn.

| Module | What it is |
|---|---|
| `iris_preview.scene` | `Scene<A>` (a name and a `fn() -> A`) and `Scenes<A>`, an app's list of them |
| `iris_preview.preview` | `run_preview`, a preview's whole `main`; `run_preview_pictures` and `run_preview_canvases` for an app with `AppImages` or `AppCanvas`; `draw_plain`, `draw_pictures`, `draw_canvases` for the frame itself |
| `iris_preview.display` | `PreviewDisplay`, prism's `DisplayPort` in memory: a commit shows only the damage it names |
| `iris_preview.args` | the command line |
| `iris_preview.face` | `checkout_face`, the text face from this checkout's angelo |
| `iris_preview.golden` | `scenes_match_goldens`, for a package's test |
| `iris_preview.session` | `Session`, a preview driven a JSON line at a time; `serve` and its two shapes |
| `iris_preview.step`, `iris_preview.keys` | the input log's steps, their JSON and lines; a `Key` by name |
| `iris_preview.live` | `Live`, the supervisor's core: build, restart, replay, the frame and what is wrong, over a `Preview` |
| `iris_preview.child` | `ProcessPreview`, the `Preview` that builds with rz and runs `--serve` |
| `iris_preview.watch` | the sources of a package and its dependencies, and their stamp |
| `iris_preview.page`, `iris_preview.server` | the tab, its gate and routes; the loop that serves it and reloads |
| `iris_preview.cli`, `iris_preview.lines` | the supervisor's command line; JSON lines cut from bytes |

## Giving a package a preview

1. Write its scenes, as `jamz/lib/preview.ritz` does: each a `fn() -> A` that
   makes the app over fakes and puts it in a state worth looking at.
2. Add a `[[bin]]` whose `main` is one call of `run_preview`
   (`jamz/src/preview_main.ritz`). Give it `target_os = "linux"` and, in
   `[bin.<name>.flags]`, `opt-level = 0`, which is what makes a rebuild quick.
3. Add a test that calls `scenes_match_goldens`. `GOLDEN_BLESS=1 ./rz test <pkg>`
   writes the images; look at them before you commit them.

The clock stands at 0 and no event arrives, so a frame is the same each time.
The app runs unoptimised: the preview says nothing about its speed.
