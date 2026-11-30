// sage: projects/sage/test/test_interp.ritz::test_string_char_and_search
{ let s = 'Hello, World';
  console.log(s.charAt(0), s.charAt(4), s.charAt(-1), s.charAt(99)); }
{ let s = 'Hello, World';
  console.log(s.charCodeAt(0), s.charCodeAt(7), s.charCodeAt(99)); }
{ let s = 'Hello, World';
  console.log(s.indexOf('o'), s.indexOf('o', 5), s.indexOf('zz'),
              s.indexOf(''), s.indexOf('', 3), s.indexOf('o', -2)); }
{ let s = 'Hello, World';
  console.log(s.includes('World'), s.includes('world'),
              s.includes('World', 8), s.includes('')); }
