// GC stress: values stringified and parsed back, the intermediates dropped.
(function () {
    let value = { n: 0, list: [1, "two", true, null], inner: { deep: [{}] } };
    for (let i = 0; i < 100; i++) {
        const text = JSON.stringify(value);
        value = JSON.parse(text);
        value.n = value.n + 1;
    }
    console.log(JSON.stringify(value));
})();
