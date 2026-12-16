// Recursion: naive Fibonacci, all calls and integer arithmetic.
function fib(n) {
    return n < 2 ? n : fib(n - 1) + fib(n - 2);
}
console.log(fib(25));
