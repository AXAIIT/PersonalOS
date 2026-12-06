"use strict";

for (const article of document.querySelectorAll("[data-paper-math]")) {
  window.renderMathInElement?.(article, {
    delimiters: [
      {left: "\\(", right: "\\)", display: false},
      {left: "\\[", right: "\\]", display: true},
    ],
    trust: false,
    throwOnError: false,
  });
}
