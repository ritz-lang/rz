// sage: projects/sage/test/test_interp.ritz::test_finally_keeps_pending_completion
function f() { try { return 'r'; } finally { console.log('f1'); } }
function g() { try { try { throw 'x'; } finally { console.log('f2'); } } catch (e) { return 'caught ' + e; } }
console.log(f(), g())
