"use strict";

const wideReader = window.matchMedia("(min-width: 76rem)");
const readerPanels = document.querySelectorAll("[data-reader-panel]");
function setReaderPanels() {
  for (const panel of readerPanels) panel.open = wideReader.matches;
}
wideReader.addEventListener("change", setReaderPanels);
setReaderPanels();
