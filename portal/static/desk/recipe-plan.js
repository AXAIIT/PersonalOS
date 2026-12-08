for (const form of document.querySelectorAll("[data-recipe-pick]")) {
  const search = form.querySelector("[data-pick-search]");
  const filter = search.querySelector("input");
  const empty = form.querySelector("[data-pick-empty]");
  const choices = [...form.querySelectorAll("[data-pick-choice]")];
  const count = form.querySelector("[data-pick-count]");
  const submit = form.querySelector('button[type="submit"]');

  function showCount() {
    const selected = form.querySelectorAll('input[name="recipes"]:checked').length;
    count.textContent = `已选 ${selected} 项`;
    submit.disabled = selected === 0;
  }

  filter.addEventListener("input", () => {
    const words = filter.value.normalize("NFKC").toLowerCase().trim().split(/\s+/);
    for (const choice of choices) {
      const title = choice.dataset.pickChoice.normalize("NFKC").toLowerCase();
      choice.hidden = !words.every(word => title.includes(word));
    }
    empty.hidden = choices.some(choice => !choice.hidden);
  });
  form.addEventListener("change", showCount);
  search.hidden = false;
  count.hidden = false;
  showCount();
}
