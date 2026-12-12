get = (function () { let o = { n: 41 }; return () => o.n + 1; })(); var junk = []; for (let i = 0; i < 20; i++) junk = [i]; console.log(get());
