// sage: projects/sage/test/test_interp.ritz::test_try_catch
try { console.log('in'); throw 'boom'; console.log('no'); } catch (e) { console.log('caught ' + e); } finally { console.log('fin'); }
