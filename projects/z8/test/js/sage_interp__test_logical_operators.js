// sage: projects/sage/test/test_interp.ritz::test_logical_operators
let n = 0;
function bump() { n += 1; return n; }
console.log(0 || 'x', 1 && 2, null ?? 3, 0 ?? 3, false && bump(),
            true || bump(), n)
