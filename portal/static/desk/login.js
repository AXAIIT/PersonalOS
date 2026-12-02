"use strict";

const toggle = document.querySelector(".login-toggle");
if (toggle) {
  const password = document.getElementById(toggle.getAttribute("aria-controls"));
  if (password) {
    toggle.hidden = false;
    toggle.addEventListener("click", () => {
      const reveal = password.type === "password";
      password.type = reveal ? "text" : "password";
      toggle.textContent = reveal ? "隐藏密码" : "显示密码";
    });
  }
}
