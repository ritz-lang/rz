try {
  document.body.appendChild(document.documentElement)
} catch (e) {
  console.log(e instanceof TypeError, e.message)
}
try {
  document.querySelector('a > b')
} catch (e) {
  console.log(e.message)
}
try {
  document.body.appendChild({})
} catch (e) {
  console.log(e.message)
}
