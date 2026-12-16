var n = 0;
function count() {
  n++;
  document.getElementById('title').textContent = 'clicked ' + n;
}
document.getElementById('go').addEventListener('click', count);
