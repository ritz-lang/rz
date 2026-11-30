// sage: projects/sage/test/test_interp.ritz::test_runaway_recursion_fails
function r(n) { return r(n + 1); }
r(0)
