// sage: projects/sage/test/test_interp.ritz::test_block_scope_shadowing
let x = 1;
{ let x = 2; console.log(x); }
console.log(x)
