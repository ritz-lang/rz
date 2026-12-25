# jamz

A music player for WAV, FLAC, MP3 and Ogg Vorbis files and `.m3u` playlists.
`jamz` plays in a terminal (`jamz --help` lists its keys); `jamz-window` is the
player in a window on Prism.

## Keys in the window

| Key | Does |
|---|---|
| `z` `x` `c` `v` `b` | previous, play, pause, stop, next |
| `s`, `r` | shuffle, repeat |
| Left, Right | seek 5 seconds |
| Up, Down | volume |
| Enter | play the selected row |
| Delete | remove the selected row |
| Ctrl+Up, Ctrl+Down | move the selected row; a playing track plays on |
| Ctrl+O, Ctrl+S | add files, save the playlist |
| Ctrl+D | print the window's accessibility tree |
| Escape | close |

Alt+Up and Alt+Down move the row too, where the window manager passes them
on. Prism's does not: Alt+arrows select a tile there.

## Looking at the window

`jamz-preview` draws the window on the Linux host, with no display or sound
card, over fake tracks ([iris-preview](../iris-preview/README.md)):

```bash
./rz build jamz --target-os linux
projects/jamz/build/debug/jamz-preview --scene playing --png x.png    # --list names the scenes
```
