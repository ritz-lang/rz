// sage: projects/sage/test/test_interp.ritz::test_for_of_array
let out = '';
for (let x of [1, 2, 3, 4]) { if (x === 2) continue; if (x === 4) break; out += x; }
console.log(out)
