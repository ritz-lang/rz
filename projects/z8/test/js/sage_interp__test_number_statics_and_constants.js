// sage: projects/sage/test/test_interp.ritz::test_number_statics_and_constants
{ console.log(Number.isInteger(5), Number.isInteger(5.5),
              Number.isInteger('5'), Number.isInteger(Infinity),
              Number.isInteger(NaN)); }
{ console.log(Number.isNaN(NaN), Number.isNaN('NaN'), Number.isNaN(1)); }
{ console.log(Number.isFinite(1), Number.isFinite(Infinity),
              Number.isFinite(NaN), Number.isFinite('1')); }
{ console.log(Number.isSafeInteger(9007199254740991),
              Number.isSafeInteger(9007199254740992),
              Number.isSafeInteger(1.5)); }
{ console.log(Number.MAX_SAFE_INTEGER, Number.MIN_SAFE_INTEGER,
              Number.EPSILON, Number.MAX_VALUE, Number.MIN_VALUE); }
{ console.log(Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY,
              Number.NaN); }
