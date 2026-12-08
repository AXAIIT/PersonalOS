for (const form of document.querySelectorAll("[data-recipe-pick]")) {
  const choices = form.elements.recipe;
  const cover = form.querySelector("[data-plan-cover]");
  const portions = form.querySelector("[data-plan-portions]");
  function update() {
    const option = choices.selectedOptions[0];
    const asset = option?.dataset.cover;
    cover.hidden = !asset;
    if (asset) cover.src = "/files/" + encodeURIComponent(asset) + "/";
    else cover.removeAttribute("src");
    portions.hidden = !option?.dataset.servings;
  }
  choices.addEventListener("change", () => {
    form.elements.target.value = "";
    update();
  });
  update();
}
