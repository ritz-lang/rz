// sage: projects/sage/test/test_interp.ritz::test_closure
function counter() { let n = 0; return function () { n += 1; return n; }; }
const a = counter();
const b = counter();
a(); a();
console.log(a(), b())
