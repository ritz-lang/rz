// GC stress: errors thrown, caught and dropped, with finally blocks.
(function () {
    let caught = 0;
    let finals = 0;
    for (let i = 0; i < 200; i++) {
        try {
            try {
                if (i % 2 === 0) throw new Error("even " + i);
                throw new TypeError("odd " + i);
            } finally {
                finals++;
            }
        } catch (e) {
            if (e instanceof Error) caught++;
        }
    }
    let last = "";
    try {
        null.x;
    } catch (e) {
        last = e.constructor.name;
    }
    console.log(caught, finals, last);
})();
