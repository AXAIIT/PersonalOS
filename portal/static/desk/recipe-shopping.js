const rangePicker = document.querySelector("[data-range-picker]");
if (rangePicker) {
  const form = rangePicker.querySelector(".recipe-range-form");
  const start = form.elements.start;
  const end = form.elements.end;
  const status = rangePicker.querySelector("[data-range-status]");
  const days = [...rangePicker.querySelectorAll("button[data-calendar-date]")];
  const navigation = rangePicker.querySelectorAll("[data-range-month]");

  function paintRange() {
    const first = start.value;
    const last = end.value;
    for (const day of days) {
      const date = day.dataset.calendarDate;
      const within = Boolean(first && last && first <= date && date <= last);
      const edge = date === first || date === last;
      day.toggleAttribute("data-in-range", within);
      day.toggleAttribute("data-range-edge", edge);
      day.setAttribute("aria-pressed", String(within || edge));
    }
    for (const link of navigation) {
      const target = new URL(link.href);
      target.searchParams.set("start", first);
      target.searchParams.set("end", last);
      link.href = target.href;
    }
    const span = first && last ? (end.valueAsNumber - start.valueAsNumber) / 86400000 + 1 : 0;
    const error = first && last && (span < 1 || span > 31);
    const message = error ? "结束日期须在开始日期之后或当天，范围最多 31 天。" : "";
    end.setCustomValidity(message);
    status.toggleAttribute("data-range-error", Boolean(error));
    status.textContent = message || (first && last ? `已选 ${span} 天` :
      (first ? "请选择结束日期，可切换月份。" : "请在日历上选择开始日期。"));
  }

  for (const day of days) {
    day.disabled = false;
    day.addEventListener("click", () => {
      const date = day.dataset.calendarDate;
      if (!start.value || end.value) {
        start.value = date;
        end.value = "";
      } else if (date < start.value) {
        end.value = start.value;
        start.value = date;
      } else {
        end.value = date;
      }
      paintRange();
    });
  }
  form.addEventListener("input", paintRange);
  status.hidden = false;
  paintRange();
}

document.querySelector("[data-copy-shopping]")?.addEventListener("click", async () => {
  const text = document.querySelector("[data-shopping-text]");
  const status = document.querySelector("[data-copy-status]");
  try {
    await navigator.clipboard.writeText(text.value);
    status.textContent = "已复制。";
  } catch {
    text.closest("details").open = true;
    text.focus();
    text.select();
    status.textContent = "请复制已选中的文本。";
  }
});
