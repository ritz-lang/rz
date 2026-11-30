// sage: projects/sage/test/test_interp.ritz::test_object_properties
let o = {a: 1, 'b': 'x'};
o.c = o.a + 2;
o['a'] = 5;
console.log(o.a, o.c, o['b'], o.z)
