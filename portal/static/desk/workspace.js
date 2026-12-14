document.addEventListener("submit", event => {
  const {confirm} = event.target.dataset;
  if (confirm && !window.confirm(confirm)) event.preventDefault();
});
