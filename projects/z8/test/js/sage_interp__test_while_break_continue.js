// sage: projects/sage/test/test_interp.ritz::test_while_break_continue
let i = 0;
let s = 0;
while (true) { i++; if (i > 10) break; if (i % 2) continue; s += i; }
console.log(s)
