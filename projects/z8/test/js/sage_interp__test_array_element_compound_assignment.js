// sage: projects/sage/test/test_interp.ritz::test_array_element_compound_assignment
let a = [1, 2];
a[0] += 4;
a[1]++;
console.log(a);
let old = a[0]++;
console.log(old, a[0])
