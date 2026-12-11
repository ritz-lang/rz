# calc

The calculator app for Tempest: its engine, and its view on `iris.ui`.
Running it in Indium comes later.

| Module | What it is |
|---|---|
| `lib/decimal.ritz` | `Decimal`: exact decimal arithmetic, 34 significant digits (IEEE 754 decimal128's precision and exponent range), half-even rounding, `DecimalError` for overflow and division by zero, display formatting with digit grouping and scientific notation |
| `lib/calc.ritz` | the calculator as Elm-style state: `Calc`, `Msg`, `Calc.update`, `Calc.display` |
| `lib/keys.ritz` | `key_msg`: the `Msg` an `iris.ui` key press sends |
| `lib/view.ritz` | `Calculator`, the `App<Msg>`: a display over a 4 by 5 grid of buttons, keys through `key_msg`, fixed size (`Resize.Fixed`) |

The calculator works to 34 digits and shows 16 (`DISPLAY_WIDTH`), so
1 / 3 x 3 shows 1 and 0.1 + 0.2 shows 0.3.

```bash
./rz test calc
```
