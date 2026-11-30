// sage: projects/sage/test/test_interp.ritz::test_throw_through_function
function f() { throw 42; }
try { f(); } catch (e) { console.log(e + 1); }
