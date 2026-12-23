/* Test tree — expand/collapse with keyboard navigation.
   roving tabindex: one tree row is tabbable at a time; arrows move
   and expand/collapse per the treeview ARIA pattern. */
(function () {
  "use strict";
  document.querySelectorAll("[data-test-tree]").forEach((tree) => {
    const items = () =>
      [...tree.querySelectorAll('[role="treeitem"]')]
        .filter((li) => li.offsetParent !== null);
    function focusable(li) {
      return li.querySelector(".spec-suite-link") ||
             li.querySelector(".tree-toggle:not([disabled])") ||
             li.querySelector(".tree-leaf") || li;
    }
    items().forEach((li, i) => {
      const f = focusable(li);
      f.tabIndex = i === 0 ? 0 : -1;
    });
    function setExpanded(li, expand) {
      const grp = li.querySelector(':scope > ul[role="group"]');
      if (!grp) return;
      grp.hidden = !expand;
      li.setAttribute("aria-expanded", String(expand));
      const tog = li.querySelector(":scope > .tree-toggle") ||
                  li.querySelector(":scope > .spec-tree-row .tree-toggle");
      if (tog) tog.textContent = expand ? "▾" : "▸";
    }
    tree.addEventListener("click", (e) => {
      const tog = e.target.closest(".tree-toggle");
      if (!tog) return;
      const li = tog.closest('[role="treeitem"]');
      setExpanded(li, li.getAttribute("aria-expanded") !== "true");
    });
    tree.addEventListener("keydown", (e) => {
      const list = items();
      const cur = document.activeElement.closest('[role="treeitem"]');
      const idx = list.indexOf(cur);
      if (idx === -1) return;
      const expanded = cur.getAttribute("aria-expanded") === "true";
      const hasGroup = !!cur.querySelector(':scope > ul[role="group"]');
      if (e.key === "ArrowDown" && list[idx + 1]) {
        focusable(list[idx + 1]).focus(); e.preventDefault();
      } else if (e.key === "ArrowUp" && list[idx - 1]) {
        focusable(list[idx - 1]).focus(); e.preventDefault();
      } else if (e.key === "ArrowRight" && hasGroup && !expanded) {
        setExpanded(cur, true); e.preventDefault();
      } else if (e.key === "ArrowLeft" && hasGroup && expanded) {
        setExpanded(cur, false); e.preventDefault();
      } else if (e.key === "Enter" || e.key === " ") {
        const link = e.target.closest && e.target.closest("a[href]");
        if (hasGroup && !link) {
          setExpanded(cur, !expanded); e.preventDefault();
        }
      }
    });
    tree.addEventListener("focusin", (e) => {
      items().forEach((li) => { focusable(li).tabIndex = -1; });
      const li = e.target.closest('[role="treeitem"]');
      if (li) focusable(li).tabIndex = 0;
    });
  });
})();

(function () {
  "use strict";

  const storageKey = "tm-tree-selection-scroll";
  const maxAgeMs = 30000;

  function readStoredState() {
    try {
      const raw = window.sessionStorage.getItem(storageKey);
      window.sessionStorage.removeItem(storageKey);
      return raw ? JSON.parse(raw) : null;
    } catch (_) {
      return null;
    }
  }

  function finiteOffset(value) {
    const number = Number(value);
    return Number.isFinite(number) ? number : 0;
  }

  document.querySelectorAll(
    "[data-test-tree][data-tree-selection-scroll]"
  ).forEach((tree) => {
    const scope = tree.getAttribute("data-tree-selection-scroll");
    const scrollArea = tree.closest(".spec-tree-scroll");

    tree.addEventListener("click", (event) => {
      if (event.button !== 0 || event.metaKey || event.ctrlKey ||
          event.shiftKey || event.altKey) {
        return;
      }
      const element = event.target instanceof Element ? event.target : null;
      const link = element && element.closest("a[data-tree-selection-link]");
      if (!link || !tree.contains(link) ||
          (link.target && link.target !== "_self")) {
        return;
      }
      const state = {
        scope: scope,
        targetUrl: link.href,
        windowX: window.scrollX,
        windowY: window.scrollY,
        treeX: scrollArea ? scrollArea.scrollLeft : 0,
        treeY: scrollArea ? scrollArea.scrollTop : 0,
        capturedAt: Date.now()
      };
      try {
        window.sessionStorage.setItem(storageKey, JSON.stringify(state));
      } catch (_) {
        return;
      }
    }, true);

    const state = readStoredState();
    if (!state || state.scope !== scope ||
        state.targetUrl !== window.location.href ||
        !Number.isFinite(Number(state.capturedAt)) ||
        Math.abs(Date.now() - Number(state.capturedAt)) > maxAgeMs) {
      return;
    }

    const windowX = finiteOffset(state.windowX);
    const windowY = finiteOffset(state.windowY);
    const treeX = finiteOffset(state.treeX);
    const treeY = finiteOffset(state.treeY);
    function restoreScroll() {
      if (scrollArea) {
        scrollArea.scrollLeft = treeX;
        scrollArea.scrollTop = treeY;
      }
      window.scrollTo(windowX, windowY);
      const currents = Array.from(
        tree.querySelectorAll("a[aria-current='true']"));
      const current = currents.find((link) =>
        link.href === window.location.href
      ) || currents[currents.length - 1];
      if (current) {
        current.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
    }

    restoreScroll();
    window.requestAnimationFrame(restoreScroll);
    window.addEventListener("load", restoreScroll, { once: true });
  });
})();
