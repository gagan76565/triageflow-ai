"use strict";

for (const preview of document.querySelectorAll("[data-category-preview]")) {
  const select = preview.querySelector("select");
  const output = preview.querySelector("[data-preview-route]");
  const reset = preview.querySelector("button");
  const original = select.value;

  function update() {
    const option = select.selectedOptions[0];
    output.textContent = `${option.textContent.trim()} → ${option.dataset.team}`;
    reset.disabled = select.value === original;
  }

  select.addEventListener("change", update);
  reset.addEventListener("click", () => {
    select.value = original;
    update();
    select.focus();
  });
  update();
  preview.hidden = false;
}
