const decimal = /^-?(?:\d{1,12}(?:\.\d{1,10})?|\.\d{1,10})$/;

// Match Decimal bounds and step checks on the server without floating-point rounding.
function scaled(value) {
  return BigInt((value.startsWith("-") ? "-" : "") + value.replace(/^-/, "").split(".")[0] +
    (value.split(".")[1] || "").padEnd(10, "0"));
}

function safeReference(value) {
  if (!/^https:\/\/[^/?#]+/i.test(value) || /[\\\s\u0000-\u001f\u007f]/u.test(value)) return false;
  try {
    const url = new URL(value);
    const authority = value.slice(8).split(/[/?#]/)[0];
    const host = url.hostname;
    return url.protocol === "https:" && !authority.includes("@") && !authority.includes("%") &&
      (host === "localhost" || host.includes(".") || host.startsWith("["));
  } catch {
    return false;
  }
}

export function parseComponentSource(raw, fields) {
  if (raw.length > 65536) throw new Error("组件源码过长。");
  let object;
  try {
    object = JSON.parse(raw);
  } catch {
    throw new Error("JSON 格式不正确，请检查双引号、逗号和括号。");
  }
  if (!object || typeof object !== "object" || Array.isArray(object)) {
    throw new Error("组件源码必须是一个 JSON 对象。");
  }
  const values = Object.create(null);
  for (const [key, item] of Object.entries(object)) {
    if (!Object.hasOwn(fields, key)) throw new Error("该组件不支持字段：" + key.slice(0, 80));
    const spec = fields[key];
    const bad = () => { throw new Error("请检查「" + spec.label + "」的值。"); };
    const rawValue = typeof item === "number" && spec.type === "number" ? String(item) : item;
    if (typeof rawValue !== "string" || [...rawValue].length > (spec.maxLength || 48)
        || /[\uD800-\uDFFF]/u.test(rawValue)) bad();
    const value = rawValue.trim();
    if (value === spec.default || value === "") continue;
    if (spec.type === "url" && !safeReference(value)) {
      throw new Error("「" + spec.label + "」须为不含账号或密码的 HTTPS 网址。");
    }
    if (spec.type === "select" && !Object.hasOwn(spec.options, value)) bad();
    if (spec.type === "number") {
      if (!decimal.test(value)) bad();
      const number = scaled(value), min = scaled(spec.min), max = scaled(spec.max);
      if (number < min || number > max || (spec.step !== "any" && (number - min) % scaled(spec.step) !== 0n)) bad();
    }
    values[key] = value;
  }
  return values;
}

function control(tag, text) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (tag === "button") element.type = "button";
  return element;
}

export function setupComponentSource(id, fields, apply) {
  const menu = control("details");
  menu.className = "strategy-component-source";
  menu.append(control("summary", "编辑源码（JSON）"));
  const note = control("p", "这里编辑的是组件配置，不是运行脚本。删除字段即可恢复该项默认值。应用后右侧预览会更新。");
  const label = control("label", "组件源码 · " + id);
  const editor = control("textarea");
  editor.dataset.componentSource = "";
  editor.rows = 9;
  editor.spellcheck = false;
  editor.autocapitalize = "off";
  editor.autocomplete = "off";
  label.append(editor);
  const actions = control("div");
  actions.className = "strategy-component-source-actions";
  const submit = control("button", "应用源码");
  submit.dataset.componentSourceApply = "";
  const restore = control("button", "撤回未应用修改");
  restore.dataset.componentSourceRestore = "";
  actions.append(submit, restore);
  const status = control("p");
  status.dataset.componentSourceStatus = "";
  status.setAttribute("role", "status");
  const guide = control("details");
  guide.append(control("summary", "可编辑字段和值"));
  const definitions = control("dl");
  for (const [key, spec] of Object.entries(fields)) {
    definitions.append(control("dt", key + " · " + spec.label));
    const options = spec.options && Object.entries(spec.options).map(([value, label]) => JSON.stringify(value) + "：" + label);
    const hint = options?.join("；") || (spec.type === "number" ? spec.min + " 至 " + spec.max +
      (spec.step === "any" ? "" : "，步长 " + spec.step) : spec.type === "url" ? "HTTPS 网址" : "文本");
    definitions.append(control("dd", hint));
  }
  guide.append(definitions);
  menu.append(note, label, actions, status, guide);

  let baseline = "";
  let dirty = false;

  function say(text = "", invalid = false) {
    status.textContent = text;
    editor.setAttribute("aria-invalid", String(invalid));
  }

  function saveSource() {
    try {
      const values = parseComponentSource(editor.value, fields);
      dirty = false;
      apply(values);
      editor.value = baseline;
      say("已应用到组件，可继续预览或保存草稿。");
      restore.disabled = true;
    } catch (error) {
      say(error.message + " 当前组件未更改。", true);
      editor.focus();
    }
  }
  menu.addEventListener("toggle", () => {
    if (menu.open && !dirty) say();
  });
  editor.addEventListener("input", () => {
    dirty = editor.value !== baseline;
    restore.disabled = !dirty;
    say(dirty ? "有未应用的修改。" : "");
  });
  editor.addEventListener("keydown", event => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      saveSource();
    }
  });
  submit.addEventListener("click", saveSource);
  restore.addEventListener("click", () => {
    dirty = false;
    editor.value = baseline;
    restore.disabled = true;
    say("已恢复当前组件的源码。");
  });

  return {
    menu,
    sync(values) {
      baseline = JSON.stringify(Object.fromEntries(Object.entries(fields).map(([key, spec]) =>
        [key, typeof values[key] === "string" ? values[key] : spec.default])), null, 2);
      if (!dirty) editor.value = baseline;
      restore.disabled = !dirty;
    },
    pending: () => dirty,
    focusPending() {
      menu.open = true;
      say("请先应用源码，或撤回未应用的修改。", true);
      editor.focus();
    },
  };
}
