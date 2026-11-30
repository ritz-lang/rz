// sage: projects/sage/test/test_interp.ritz::test_for_loop
let s = '';
for (let i = 0; i < 3; i++) { s = s + i; }
for (;;) { break; }
console.log(s)
