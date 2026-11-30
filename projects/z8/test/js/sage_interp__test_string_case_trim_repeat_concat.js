// sage: projects/sage/test/test_interp.ritz::test_string_case_trim_repeat_concat
{ let s = 'Hello, World';
  console.log(s.toUpperCase(), s.toLowerCase()); }
{ console.log('  pad  '.trim(), '  pad  '.trim().length, 'x'.trim()); }
{ console.log('ab'.repeat(3), 'x'.repeat(0), ''.repeat(5)); }
{ console.log('a'.concat('b', 'c', 1)); }
{ console.log('abc'.charAt(), 'abc'.charCodeAt()); }
