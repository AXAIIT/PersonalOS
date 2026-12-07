"use strict";

const paperQuery = document.querySelector('.paper-query input[name="q"]');
paperQuery.addEventListener("input", () => {
  const value = paperQuery.value.trim();
  for (const tab of document.querySelectorAll(".paper-tabs a:not([aria-current])")) {
    const destination = new URL(tab.href);
    if (value) destination.searchParams.set("q", value);
    else destination.searchParams.delete("q");
    tab.href = destination;
  }
});
