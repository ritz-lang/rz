# calc

The calculator app: its engine, its view on `iris.ui`, and `/bin/calc`,
which Indium ships and the registry lists as Calculator (a `direct`
toplevel), started from the launcher of the split session's window
manager.

| Module | What it is |
|---|---|
| `lib/decimal.ritz` | `Decimal`: exact decimal arithmetic, 34 significant digits (IEEE 754 decimal128's precision and exponent range), half-even rounding, `DecimalError` for overflow and division by zero, display formatting with digit grouping and scientific notation |
| `lib/calc.ritz` | the calculator as Elm-style state: `Calc`, `Msg`, `Calc.update`, `Calc.display` |
| `lib/keys.ritz` | `key_msg`: the `Msg` an `iris.ui` key press sends |
| `lib/view.ritz` | `Calculator`, the `App<Msg>`: a display over a 4 by 5 grid of buttons, keys through `key_msg`, fixed size (`Resize.Fixed`) |
| `lib/report.ritz` | `Report`: the lines calc prints on stdout, each once, as they change: `calc: shows N` (the display) and `calc: window WxH, fixed WxH` (the size given beside the size asked for) |
| `src/main.ritz`, `src/window.ritz` | `/bin/calc`: the app on the prismd surface this process was granted on stdin, through `prism.apphost` |
| `lib/preview.ritz`, `src/preview_main.ritz` | `calc-preview`: the window on the Linux host, one scene to a PNG ([iris-preview](../iris-preview/README.md)) |

The calculator works to 34 digits and shows 16 (`DISPLAY_DIGITS`), so
1 / 3 x 3 shows 1 and 0.1 + 0.2 shows 0.3.

```bash
./rz test calc
PRISM_STAGES=apps PRISM_APPS=launch bash projects/indium/tools/test_prism_boot.sh   # the QEMU gate: 12*3 typed and clicked show 36
```
