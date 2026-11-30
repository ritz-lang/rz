// sage: projects/sage/test/test_interp.ritz::test_catch_runtime_error
try { nope; } catch (e) { console.log(e.name, e.message + '|' + e); }
