// sage: projects/sage/test/test_interp.ritz::test_string_starts_ends_and_slicing
{ let s = 'Hello, World';
  console.log(s.startsWith('Hello'), s.startsWith('World'),
              s.startsWith('World', 7)); }
{ let s = 'Hello, World';
  console.log(s.endsWith('World'), s.endsWith('Hello'),
              s.endsWith('Hello', 5)); }
{ let s = 'Hello, World';
  console.log(s.slice(7), s.slice(0, 5), s.slice(-5), s.slice(-5, -1),
              s.slice(5, 2)); }
{ let s = 'Hello, World';
  console.log(s.substring(7), s.substring(0, 5), s.substring(5, 2),
              s.substring(-3, 2)); }
