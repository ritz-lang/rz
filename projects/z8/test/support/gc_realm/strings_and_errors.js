(function () { let s = ''; for (let i = 0; i < 30; i++) { s = s + i; try { null.x; } catch (e) { s = s + e.name.length; } } console.log(s.length); })();
