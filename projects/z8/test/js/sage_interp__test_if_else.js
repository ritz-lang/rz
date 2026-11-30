// sage: projects/sage/test/test_interp.ritz::test_if_else
function s(n) { if (n < 0) { return 'neg'; } else if (n === 0) { return 'zero'; } else return 'pos'; }
console.log(s(-1), s(0), s(1))
