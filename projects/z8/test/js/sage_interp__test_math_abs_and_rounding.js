// sage: projects/sage/test/test_interp.ritz::test_math_abs_and_rounding
{ console.log(Math.abs(-3), Math.abs(3), Math.abs(-0), Math.abs(NaN)); }
{ console.log(Math.floor(1.7), Math.floor(-1.2), Math.floor(-0),
              Math.floor(2), Math.floor(NaN)); }
{ console.log(Math.ceil(1.2), Math.ceil(-1.7), Math.ceil(-0), Math.ceil(NaN)); }
{ console.log(Math.round(2.5), Math.round(-2.5), Math.round(-0.5),
              Math.round(0.5), Math.round(1.4), Math.round(-0.4)); }
{ console.log(Math.trunc(1.9), Math.trunc(-1.9), Math.trunc(-0.9), Math.trunc(NaN)); }
{ console.log(Math.sign(-5), Math.sign(5), Math.sign(0), Math.sign(-0),
              Math.sign(NaN)); }
