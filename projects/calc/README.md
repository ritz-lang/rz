# calc

The calculator app for Tempest. This package is its engine and nothing
draws here; the view (on `iris.ui`) and the Indium gate come later.

| Module | What it is |
|---|---|
| `lib/decimal.ritz` | `Decimal`: exact decimal arithmetic, 34 significant digits (IEEE 754 decimal128's precision and exponent range), half-even rounding, `DecimalError` for overflow and division by zero, display formatting with digit grouping and scientific notation |
| `lib/calc.ritz` | the calculator as Elm-style state: `Calc`, `Msg`, `Calc.update`, `Calc.display` |
| `lib/keys.ritz` | `Key` and `Key.msg`: the key a user presses and the `Msg` it sends |

The calculator works to 34 digits and shows 16 (`DISPLAY_WIDTH`), so
1 / 3 x 3 shows 1 and 0.1 + 0.2 shows 0.3.

```bash
./rz test calc
```
