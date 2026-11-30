// sage: projects/sage/test/test_interp.ritz::test_array_push_pop
let a = [];
let n = a.push(1, 2);
console.log(n, a, a.length);
console.log(a.push());
let p = a.pop();
console.log(p, a);
p = a.pop();
let q = a.pop();
console.log(p, q, a.length, a)
