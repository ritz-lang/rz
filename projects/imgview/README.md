# imgview

The image viewer: its engine, which says where an image sits in its window,
how large and which way up, and which file in its folder comes next; and
`imgview.app`, the iris.ui app that decodes, draws and reads input and
drives the engine with messages. prism-open's built-in registry names it
the handler for every format `imaging` decodes.

## Using it

```ritz
import imgview.folder { folder_open }
import imgview.geometry { Extent }
import imgview.viewer { Msg, Then, Viewer }

fn open(path: StrView, window: Extent) -> Result<Viewer, FolderError>
    Ok(Viewer.new(folder_open(path)?, window))

# Every event becomes a Msg; `Then` says what to do next.
match viewer.update(Msg.ZoomInAt(cursor))
    Redraw => paint(viewer.view().visible_rect(), viewer.view().dest_rect())
    Load => decode_and_send_loaded(viewer.folder().current_path())
```

| Module | API |
|---|---|
| `imgview.app` | `ImgView` (`open`, `status`, `canvas`, `image_view`, `loader`, `wake_in`) as `App<Input>` and `AppImages`, `Input`, `Loader`, `FileLoader`, `LoadError`, `TOOLBAR_HEIGHT` |
| `imgview.playback` | `Playback` (`new(delays_ms, looping)`, `frame`, `advance(ms)`, `wake_in`): which frame of an animation shows |
| `imgview.viewer` | `Viewer` (`new`, `update`, `view`, `folder`), `Msg`, `Then` |
| `imgview.view` | `View`: `show`, `resize`, `fit`, `fitted`, `actual_size[_at]`, `zoom_in[_at]`, `zoom_out[_at]`, `pan`, `rotate_cw`, `rotate_ccw`, `flip_horizontal`, `flip_vertical`, `zoom`, `to_image`, `visible_rect`, `shown_rect`, `dest_rect`, `viewport`, `orientation`, `wider_than_viewport`; `MIN_ZOOM`, `MAX_ZOOM` |
| `imgview.orientation` | `Orientation`: the eight turns and mirrors, `eq`, `apply_size`, `apply_image`, `to_display`, `to_source` |
| `imgview.folder` | `folder_open(path)`, `folder_from(dir, @&names, current)`, `Folder` (`len`, `position`, `current_name`, `current_path`, `next`, `prev`), `NameSource`, `FolderError` |
| `imgview.geometry` | `Extent`, `Coord`, `Region` (`empty`, `eq`) |

## The view

- **Fit** is the largest zoom, no more than 1:1, at which the whole image
  shows. It is kept, through window resizes and turns, until the user picks
  a zoom; loading an image fits it again, upright.
- **Zoom** steps by 1.25 and stays within 1/32 to 32. Zooming about a point
  keeps the source pixel under it where it is.
- **Pan**: an image larger than the window along an axis always covers it
  there; a smaller one is centred.
- **Turns and mirrors** keep the source pixel at the window's centre where
  it is.
- `visible_rect` is the source pixels any part of which shows;
  `dest_rect` is where the painter draws them, turned by the orientation.
  It may run past the window's edge by less than one scaled pixel, so the
  painter clips.

## The app

A toolbar (Fit, 1:1, Rotate, the status line, Previous, Next) over a canvas
that fills the rest of the window. The canvas is an iris.ui `image_part`:
the app keeps the decoded file's frames, and a copy of the one shown turned
as the view displays it when it is turned, and paints `shown_rect` of it at
`dest_rect`, scaled by nearest pixel and cut to the canvas. Its `images()`
(`AppImages`) are what the surface's render indexes: Prism's app host draws
them with `start_pictures`, `step_pictures` and `present_pictures`.

An animated GIF plays: the host sends `Input.Tick(ms)` as time passes, and
`wake_in()` says how many milliseconds until the next frame is due (None
for a still, or an animation that has played out). Each frame shows for its
delay, a delay under 20 ms for 100 ms as browsers do; the NETSCAPE loop
count plays the animation once and then that many times more, 0 forever,
and without one it plays once and stays on its last frame. Paging to
another file and back starts it again.

| Key | Does |
|---|---|
| `+` `=` / `-` | zoom in / out a step, about the canvas's centre |
| `0` / `1` | fit / 1:1 |
| `r` / `R` | turn a quarter clockwise / anticlockwise |
| Left, Right | pan across a picture wider than the canvas; otherwise the previous / next file |
| Up, Down | pan |
| Escape | quit |

| Pointer, over the picture's canvas | Does |
|---|---|
| wheel up / down (`Wheeled`) | zoom in / out a step per notch, about the pointer |
| drag (`Dragged`) | pan by the pointer's move; a fitted picture stays put |
| double-click (`ToggleFit`) | 1:1 about the pointer when fitted, else fit |

The status line reads `name  2/3  50%`, or `name: why` for a file that
does not load.

## The folder

The images beside the one opened: the directory's files whose extension
names a decoder in `imaging` (`format_for_extension`), in natural order
(`img2` before `img10`, `StrView.cmp_natural`), with `next` and `prev`
wrapping around. A file that turns out not to decode is the loader's to
report.

## On Indium

`/bin/imgview FILE` opens FILE in a window on prismd, which is how the
desktop launches it for a picture. It prints its status line on standard
output each time it changes. Without a display, or when FILE is not an
image it reads, it prints `imgview: <why>` on standard error and exits 1.
Typed at a shell in a Prism terminal, it asks the
session (prism's `open/relaunch`, the request `open --with imgview
/abs/FILE`) to open FILE in a viewer the session starts, and exits 0
printing nothing; FILE is resolved against the working directory, and one
that is not an image is reported at the shell and nothing is asked.
The image ships `/share/indium/imgview-sample.png`, a 64x48 picture in
one colour.

```bash
./rz test imgview
bash projects/harland/tools/boot_suite.sh prismd   # the sample on prismd, under QEMU
```

## The gate

`indium/tools/test_prism_boot.sh` (`PRISM_STAGES=apps`, KVM) boots the
split session and sends the session `open /share/imgview/gatea.png`, the
request prism-open sends. The folder is `test/gate`, written by
`tools/make_gate_fixtures.py`, and `indium/tools/prism_m1.py` checks each
step on the screen and in the status lines on COM1, printing `VIEW <LEG>`
as it passes and `FAIL: VIEW <LEG>: why` when it does not:

| Leg | Input | The screen |
|---|---|---|
| | `open` | `gatea.png`, a 160x120 PNG: its pixels of #E0307A counted |
| | Right, `=` | `gateb.jpg`, #30B050 within 12 levels, then 1.25 times larger (200x150) |
| `BMP` | Right | `gatec.bmp`, 1080x1802 in 80-pixel bands of known colours, fitted: each corner's band at the picture's corner |
| `GIF` | Right | `gated.gif`: its two solid frames, 500 ms each, shown 1, 2, 1, while the status stays `gated.gif  4/4  100%` |
| `PREVIOUS` | Left | the BMP again, fitted and upright |
| `ROTATE` | `r` | the BMP turned a quarter clockwise: its top left band at the top right |
| `PAN` | `1`, Down, Right | at 1:1 the canvas's centre shows the band of the picture's centre, then of 40 pixels down, then right |
| `FIT` | `0` | the turned BMP fitted again, its four corners in place |
| `CLICK` | click Next, Left | the GIF, its status naming it, then the BMP upright |
| `WHEEL` | `1`, two notches up off the centre | 156%: the source pixel under the pointer still there, every band where a zoom about it puts it |
| `DRAG` | `1`, a drag | at 1:1 every band moved by the drag, so the canvas's centre shows another |
| `DOUBLE` | double-click | the upright BMP fitted again, its four corners in place |
| | Escape | no band colour left on the screen |

`./rz test imgview` checks the pictures decode as the script says and that
the engine puts the turned BMP's centre where the driver expects.
The `prismd` boot suite (`harland/tools/boot_suites.md`) runs prismd with
imgview as its one client on the sample picture.
