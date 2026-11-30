// sage: projects/sage/test/test_interp.ritz::test_const_reassign_fails
const c = 1;
console.log(c);
c = 2;
console.log('unreached')
