(function () { const o = {}; o['dyn' + 'amic'] = 1; for (let i = 0; i < 10; i++) [i]; console.log(Object.keys(o)[0]); })();
