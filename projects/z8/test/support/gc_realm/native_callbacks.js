(function () { const r = [1, 2, 3].map(x => ({ v: x })).map(o => [o.v * 2]); console.log(r.join()); })();
