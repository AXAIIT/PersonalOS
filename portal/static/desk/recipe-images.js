(() => {
  const editor = document.querySelector("[data-recipe-upload-url]");
  if (!editor) return;
  const form = editor.closest("form");
  const csrf = form.elements.csrfmiddlewaretoken.value;
  const save = form.querySelector("button[type=submit]");
  let pending = 0;

  function registerImage(image) {
    const selector = "select[data-recipe-asset-options]";
    const selectFields = [...editor.querySelectorAll(selector)];
    for (const template of editor.querySelectorAll("template")) {
      selectFields.push(...template.content.querySelectorAll(selector));
    }
    for (const select of selectFields) {
      if ([...select.options].some(option => option.value === image.id)) continue;
      const option = new Option(image.name, image.id);
      option.dataset.image = "yes";
      select.append(option);
    }
  }

  function linkImage(slot, image) {
    const target = slot.dataset.imageUpload;
    if (target === "body") {
      slot.dispatchEvent(new CustomEvent("personalos-editor-insert-asset", {detail: image}));
      return;
    }
    if (target === "choice" && slot.closest("[data-row][hidden]")) return;
    const select = target === "files" ? form.elements.files
      : slot.closest("[data-recipe-image]").querySelector("select[data-recipe-asset-options]");
    if (select.multiple) [...select.options].find(option => option.value === image.id).selected = true;
    else select.value = image.id;
    select.dispatchEvent(new Event("change", {bubbles: true}));
  }

  async function upload(slot, images) {
    if (!images.length || slot.hasAttribute("aria-busy")) return;
    const status = slot.querySelector("[data-image-status]");
    slot.setAttribute("aria-busy", "true");
    slot.dispatchEvent(new Event("personalos-editor-upload-start"));
    slot.querySelector("button").disabled = true;
    pending++;
    save.disabled = true;
    let count = 0;
    const failures = [];
    status.textContent = "正在上传图片…";
    try {
      for (const file of images) {
        try {
          const body = new FormData();
          body.set("image", file, file.name || "粘贴图片.png");
          const reply = await fetch(editor.dataset.recipeUploadUrl, {
            method: "POST", body, headers: {Accept: "application/json", "X-CSRFToken": csrf},
          });
          const data = await reply.json();
          if (!reply.ok) throw new Error(data.error || "图片上传失败。");
          registerImage(data);
          linkImage(slot, data);
          count++;
        } catch (error) {
          const message = error instanceof SyntaxError ? "上传失败，请重新登录后重试。" : error.message;
          failures.push(`${file.name || "粘贴图片"}：${message}`);
        }
      }
      status.textContent = [count && `已上传 ${count} 张图片。`, ...failures].filter(Boolean).join(" ");
    } finally {
      slot.dispatchEvent(new Event("personalos-editor-upload-end"));
      slot.removeAttribute("aria-busy");
      slot.querySelector("button").disabled = false;
      pending--;
      save.disabled = pending > 0;
    }
  }

  editor.addEventListener("click", event => {
    const choose = event.target.closest("[data-choose-image]");
    if (choose) choose.closest("[data-image-upload]").querySelector("[data-image-file]").click();
  });
  editor.addEventListener("change", event => {
    const field = event.target;
    if (field.matches("[data-image-file]")) {
      const files = [...field.files];
      field.value = "";
      upload(field.closest("[data-image-upload]"), files);
    }
    const imageControl = field.closest("[data-recipe-image]");
    if (imageControl && field.matches("select[data-recipe-asset-options]")) {
      const preview = imageControl.querySelector("[data-image-preview]");
      const empty = imageControl.querySelector("[data-image-empty]");
      preview.hidden = !field.value;
      if (empty) empty.hidden = Boolean(field.value);
      if (field.value) preview.src = "/files/" + encodeURIComponent(field.value) + "/";
      else preview.removeAttribute("src");
    }
  });
  editor.addEventListener("paste", event => {
    const target = event.target;
    if (!target.matches("[data-image-paste]")) return;
    event.preventDefault();
    const slot = target.closest("[data-image-upload]");
    const files = [...(event.clipboardData?.files || [])].filter(file => file.type.startsWith("image/"));
    if (files.length) upload(slot, files);
    else slot.querySelector("[data-image-status]").textContent = "剪贴板没有图片，可用「上传图片」选择文件。";
  });
  editor.addEventListener("beforeinput", event => {
    if (event.target.matches("[data-image-paste]")) event.preventDefault();
  });
  editor.addEventListener("recipe-image-paste", event => upload(event.target, event.detail));
  form.addEventListener("submit", event => {
    if (pending) event.preventDefault();
  });
  for (const slot of editor.querySelectorAll("[data-image-upload]")) slot.hidden = false;
  for (const template of editor.querySelectorAll("template")) {
    for (const slot of template.content.querySelectorAll("[data-image-upload]")) slot.hidden = false;
  }
})();
