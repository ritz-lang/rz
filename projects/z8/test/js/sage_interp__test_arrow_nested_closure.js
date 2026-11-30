// sage: projects/sage/test/test_interp.ritz::test_arrow_nested_closure
const mk = n => x => x + n;
const add10 = mk(10);
console.log(add10(5), mk(1)(2))
