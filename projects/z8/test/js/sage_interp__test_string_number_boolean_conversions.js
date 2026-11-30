// sage: projects/sage/test/test_interp.ritz::test_string_number_boolean_conversions
{ console.log(String(123), String(-0), String(1e21), String(undefined),
              String(null), String(true), String('x'), String([1,2]),
              String({})); }
{ console.log(String()); }
{ console.log(Number('4'), Number(''), Number('  12  '), Number('-3.5'),
              Number(true), Number(false), Number(null), Number(),
              Number(undefined), Number('x'), Number('Infinity')); }
{ console.log(Boolean(0), Boolean(''), Boolean('a'), Boolean(null),
              Boolean(undefined), Boolean(NaN), Boolean([]),
              Boolean({})); }
