// GC stress: closures capturing loop bindings, each made and dropped per turn.
(function () {
    const fns = [];
    for (let i = 0; i < 200; i++) {
        const k = i * 2;
        fns.push(() => i + k);
        if (fns.length > 10) fns.shift();
    }
    let total = 0;
    for (const f of fns) total += f();
    const counters = [];
    for (let j = 0; j < 5; j++) {
        let n = j;
        counters.push({ next: () => ++n });
    }
    for (const c of counters) { c.next(); c.next(); }
    console.log(fns.length, total, counters.map(c => c.next()).join(","));
})();
