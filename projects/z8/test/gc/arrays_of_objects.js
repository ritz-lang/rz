// GC stress: arrays of objects grown, trimmed and rebuilt.
(function () {
    let rows = [];
    for (let i = 0; i < 500; i++) {
        rows.push({ id: i, tags: ["t" + (i % 3), "u" + (i % 5)] });
        if (rows.length > 50) rows = rows.slice(25);
    }
    const ids = rows.map(r => r.id);
    const nested = [[{ v: 1 }], [{ v: 2 }, { v: 3 }], []];
    let sum = 0;
    for (const inner of nested) for (const o of inner) sum += o.v;
    console.log(rows.length, ids[0], ids[ids.length - 1], rows[0].tags.join("/"), sum);
})();
