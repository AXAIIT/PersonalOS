(() => {
  "use strict";
  const root = document.documentElement;
  const sidebarKey = "personalos.sidebar";
  try {
    root.classList.toggle("sidebar-collapsed", localStorage.getItem(sidebarKey) === "collapsed");
  } catch {
    // Default to the expanded rail when browser storage is unavailable.
  }

  function setupNavigation() {
    const railButton = document.querySelector(".rail-toggle");
    const menuButton = document.querySelector(".menu-toggle");
    const menu = document.getElementById("sidebar-content");
    if (railButton) {
      const railLinks = document.querySelectorAll(".nav-entry, .admin-link");
      function showRailState() {
        const collapsed = root.classList.contains("sidebar-collapsed");
        const label = collapsed ? "展开侧栏" : "收起侧栏";
        railButton.setAttribute("aria-expanded", String(!collapsed));
        railButton.setAttribute("aria-label", label);
        railButton.title = label;
        railLinks.forEach((link) => {
          link.title = collapsed ? link.querySelector(".nav-label").textContent.trim() : "";
        });
      }
      window.addEventListener("storage", (event) => {
        if (event.key !== sidebarKey && event.key !== null) return;
        root.classList.toggle("sidebar-collapsed", event.newValue === "collapsed");
        showRailState();
      });
      railButton.hidden = false;
      showRailState();
      railButton.addEventListener("click", () => {
        const collapsed = root.classList.toggle("sidebar-collapsed");
        try {
          localStorage.setItem(sidebarKey, collapsed ? "collapsed" : "expanded");
        } catch {
          // Let the current page keep its rail state without storage.
        }
        showRailState();
      });
    }
    if (menuButton && menu) {
      root.classList.add("js-menu");
      function setOpen(open) {
        menuButton.setAttribute("aria-expanded", String(open));
        menu.classList.toggle("is-open", open);
      }
      menuButton.addEventListener("click", () => setOpen(menuButton.getAttribute("aria-expanded") !== "true"));
      document.addEventListener("keydown", (event) => {
        if (!event.defaultPrevented && event.key === "Escape" && menuButton.getAttribute("aria-expanded") === "true") {
          setOpen(false);
          menuButton.focus();
        }
      });
    }
  }

  document.addEventListener("DOMContentLoaded", setupNavigation);
})();
