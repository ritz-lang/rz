# imgview

The image viewer's engine: where an image sits in its window, how large and
which way up, and which file in its folder comes next. Nothing here draws,
decodes or reads input; the UI does those and drives the engine with
messages, as `calc` drives its calculator.

## Using it

```ritz
import imgview.folder { folder_open }
import imgview.geometry { Size }
import imgview.viewer { Effect, Msg, Viewer }

fn open(path: StrView, window: Size) -> Result<Viewer, FolderError>
    Ok(Viewer.new(folder_open(path)?, window))

# Every event becomes a Msg; the Effect says what to do next.
match viewer.update(Msg.ZoomInAt(cursor))
    Redraw => paint(viewer.view().visible_rect(), viewer.view().dest_rect())
    Load => decode_and_send_loaded(viewer.folder().current_path())
```

| Module | API |
|---|---|
| `imgview.viewer` | `Viewer` (`new`, `update`, `view`, `folder`), `Msg`, `Effect` |
| `imgview.view` | `View`: `show`, `resize`, `fit`, `actual_size`, `zoom_in[_at]`, `zoom_out[_at]`, `pan`, `rotate_cw`, `rotate_ccw`, `flip_horizontal`, `flip_vertical`, `zoom`, `to_image`, `visible_rect`, `dest_rect`; `MIN_ZOOM`, `MAX_ZOOM` |
| `imgview.orientation` | `Orientation`: the eight turns and mirrors, `apply_size`, `to_display`, `to_source` |
| `imgview.folder` | `folder_open(path)`, `folder_from(dir, @&names, current)`, `Folder` (`len`, `position`, `current_name`, `current_path`, `next`, `prev`), `NameSource`, `FolderError` |
| `imgview.geometry` | `Size`, `Point`, `Rect` |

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

## The folder

The images beside the one opened: the directory's files whose extension
names a decoder in `imaging` (`format_for_extension`), in natural order
(`img2` before `img10`, `StrView.cmp_natural`), with `next` and `prev`
wrapping around. A file that turns out not to decode is the loader's to
report.

```bash
./rz test imgview
```
