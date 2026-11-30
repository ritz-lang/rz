// sage: projects/sage/test/test_interp.ritz::test_object_keys_values_entries
{ let o = {a: 1, b: 'x'};
  console.log(Object.keys(o), Object.values(o), Object.entries(o)); }
{ console.log(Object.keys([10, 20]), Object.values([10, 20])); }
{ console.log(Object.keys(1), Object.keys('ab')); }
