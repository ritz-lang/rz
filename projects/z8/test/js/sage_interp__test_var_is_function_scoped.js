// sage: projects/sage/test/test_interp.ritz::test_var_is_function_scoped
function f() { if (true) { var v = 7; } return v; }
console.log(f())
