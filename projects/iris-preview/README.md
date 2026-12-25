# iris-preview

Runs an Iris app on the Linux host with no display and writes one of its
scenes to a PNG. The app is the real one under prism's `Host`, with angelo's
glyphs, on a display held in memory. The design is
[`iris/docs/DESIGN.md`](../iris/docs/DESIGN.md) §14.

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
