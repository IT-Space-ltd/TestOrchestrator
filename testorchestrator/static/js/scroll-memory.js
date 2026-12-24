/* Shared session-scroll memory primitives plus persistent sidebar memory. */
(function () {
  "use strict";

  function readStoredState(storageKey, remove) {
    try {
      const raw = window.sessionStorage.getItem(storageKey);
      if (remove) {
        window.sessionStorage.removeItem(storageKey);
      }
      return raw ? JSON.parse(raw) : null;
    } catch (_) {
      return null;
    }
  }

  function writeStoredState(storageKey, state) {
    try {
      window.sessionStorage.setItem(storageKey, JSON.stringify(state));
      return true;
    } catch (_) {
      return false;
    }
  }

  function finiteOffset(value) {
    const number = Number(value);
    return Number.isFinite(number) ? number : 0;
  }

  function restoreAfterLayout(restore) {
    restore();
    window.requestAnimationFrame(restore);
    window.addEventListener("load", restore, { once: true });
  }

  window.TOScrollMemory = Object.freeze({
    readStoredState: readStoredState,
    writeStoredState: writeStoredState,
    finiteOffset: finiteOffset,
    restoreAfterLayout: restoreAfterLayout
  });
})();

(function () {
  "use strict";

  const memory = window.TOScrollMemory;
  const sidebarNav = document.querySelector(".sidebar > nav");
  if (!memory || !sidebarNav) {
    return;
  }

  const storageKey = "to-sidebar-scroll";

  function captureScroll() {
    memory.writeStoredState(storageKey, {
      x: sidebarNav.scrollLeft,
      y: sidebarNav.scrollTop,
      capturedAt: Date.now()
    });
  }

  let captureTimer = 0;
  function scheduleCapture() {
    if (captureTimer) {
      return;
    }
    captureTimer = window.setTimeout(() => {
      captureTimer = 0;
      captureScroll();
    }, 100);
  }

  sidebarNav.addEventListener("scroll", scheduleCapture, { passive: true });
  window.addEventListener("pagehide", captureScroll);

  sidebarNav.addEventListener("click", (event) => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey ||
        event.shiftKey || event.altKey) {
      return;
    }
    const element = event.target instanceof Element ? event.target : null;
    const link = element && element.closest("a[href]");
    if (!link || !sidebarNav.contains(link) ||
        (link.target && link.target !== "_self")) {
      return;
    }
    captureScroll();
  }, true);

  const state = memory.readStoredState(storageKey, false);
  if (!state || typeof state !== "object" ||
      !Number.isFinite(Number(state.x)) ||
      !Number.isFinite(Number(state.y))) {
    return;
  }
  const sidebarX = memory.finiteOffset(state.x);
  const sidebarY = memory.finiteOffset(state.y);
  function restoreScroll() {
    sidebarNav.scrollLeft = sidebarX;
    sidebarNav.scrollTop = sidebarY;
  }

  memory.restoreAfterLayout(restoreScroll);
})();
