/* Specification tree drag-and-drop moves.
   Server-rendered tree rows expose data attributes; this small module only
   collects the drop intent and posts it to the authoritative Flask routes. */
(function () {
  "use strict";

  var tree = document.querySelector("[data-spec-dnd]");
  if (!tree) { return; }

  var caseMoveUrl = tree.getAttribute("data-case-move-url");
  var csrfToken = tree.getAttribute("data-csrf-token") || "";
  var errorBox = document.querySelector("[data-spec-dnd-error]");
  var dragState = null;
  var currentTarget = null;
  var pending = false;

  function showError(message) {
    if (!errorBox) { return; }
    errorBox.textContent = message;
    errorBox.hidden = false;
  }

  function clearError() {
    if (!errorBox) { return; }
    errorBox.textContent = "";
    errorBox.hidden = true;
  }

  function itemFrom(element) {
    return element && element.closest ? element.closest('[role="treeitem"]') : null;
  }

  function selectedCaseIds(item, fallbackId) {
    var box = item.querySelector(".spec-case-check");
    if (!box || !box.checked) { return [fallbackId]; }
    var ids = Array.prototype.slice.call(
      tree.querySelectorAll(".spec-case-check:checked")
    ).map(function (checked) { return checked.value; }).filter(Boolean);
    return ids.length ? ids : [fallbackId];
  }

  function clearCurrentTarget() {
    if (!currentTarget) { return; }
    currentTarget.element.classList.remove("spec-drop-target");
    currentTarget.element.classList.remove("spec-drop-invalid");
    currentTarget = null;
  }

  function containingSuiteRow(element) {
    var item = itemFrom(element);
    while (item && tree.contains(item)) {
      if (item.getAttribute("data-drag-kind") === "suite") {
        var row = item.querySelector(":scope > [data-drop-suite-id]");
        if (row) { return row; }
      }
      var parent = item.parentElement;
      item = parent && parent.closest ?
        parent.closest('[role="treeitem"]') : null;
    }
    return null;
  }

  function targetFromEvent(event) {
    var element = event.target;
    if (element && element.nodeType === Node.TEXT_NODE) { element = element.parentElement; }
    if (!element || !element.closest) { return null; }
    var suiteRow = element.closest("[data-drop-suite-id]");
    if (suiteRow && !tree.contains(suiteRow)) { suiteRow = null; }
    if (!suiteRow) {
      suiteRow = containingSuiteRow(element);
    }
    if (suiteRow) {
      return {
        type: "suite",
        id: suiteRow.getAttribute("data-drop-suite-id"),
        element: suiteRow
      };
    }
    var root = element.closest("[data-spec-root-drop]");
    if (root) {
      return {type: "root", id: "", element: root};
    }
    return null;
  }

  function validTarget(target) {
    if (!target || !dragState) { return false; }
    if (target.type !== "suite" || dragState.kind !== "suite") { return true; }
    var targetItem = itemFrom(target.element);
    return targetItem !== dragState.item && !dragState.item.contains(targetItem);
  }

  function paintTarget(target) {
    clearCurrentTarget();
    if (!target) { return; }
    var valid = validTarget(target);
    target.element.classList.add(valid ? "spec-drop-target" : "spec-drop-invalid");
    currentTarget = target;
  }

  function clearDrag() {
    if (dragState && dragState.item) {
      dragState.item.classList.remove("spec-dragging");
    }
    dragState = null;
    clearCurrentTarget();
  }

  function fallbackMessage(status) {
    if (status === 403) { return "You do not have permission to apply this move."; }
    if (status === 409) { return "A suite cannot be moved into itself or its own descendant."; }
    if (status === 400) { return "The selected move target is not valid for this project."; }
    if (status === 404) { return "The moved object or target was not found."; }
    return "The move could not be applied.";
  }

  function postMove(url, params) {
    if (csrfToken) { params.set("csrf_token", csrfToken); }
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "X-Requested-With": "XMLHttpRequest"
      },
      body: params.toString()
    }).then(function (response) {
      return response.json().catch(function () {
        return {};
      }).then(function (payload) {
        if (!response.ok || payload.ok === false) {
          throw new Error(payload.message || fallbackMessage(response.status));
        }
        return payload;
      });
    });
  }

  function submitMove(target) {
    if (!dragState || pending) { return; }
    var params = new URLSearchParams();
    var url;
    if (dragState.kind === "case") {
      url = caseMoveUrl;
      dragState.ids.forEach(function (caseId) {
        params.append("case_ids", caseId);
      });
      params.set("target_suite_id", target.type === "suite" ? target.id : "");
    } else {
      url = dragState.item.getAttribute("data-move-url");
      params.set("parent_id", target.type === "suite" ? target.id : "");
    }
    if (!url) {
      showError("The move endpoint is unavailable.");
      return;
    }
    pending = true;
    postMove(url, params).then(function () {
      window.location.reload();
    }).catch(function (error) {
      showError(error && error.message ? error.message : "The move could not be applied.");
    }).finally(function () {
      pending = false;
    });
  }

  tree.addEventListener("dragstart", function (event) {
    var handle = event.target && event.target.closest ?
      event.target.closest("[data-spec-drag-handle]") : null;
    if (!handle || !tree.contains(handle)) { return; }
    if (pending) {
      event.preventDefault();
      return;
    }
    var item = itemFrom(handle);
    if (!item) { return; }
    var kind = item.getAttribute("data-drag-kind");
    var id = kind === "case" ? item.getAttribute("data-case-id") :
      item.getAttribute("data-suite-id");
    if (!kind || !id) { return; }
    dragState = {
      kind: kind,
      id: id,
      ids: kind === "case" ? selectedCaseIds(item, id) : [id],
      item: item
    };
    clearError();
    item.classList.add("spec-dragging");
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = "move";
      try {
        event.dataTransfer.setData("application/x-tm-spec-move", JSON.stringify({
          kind: kind,
          ids: dragState.ids
        }));
        event.dataTransfer.setData("text/plain", "test specification item");
      } catch (error) {
        /* Drag data is advisory; the in-memory state is authoritative here. */
      }
    }
  });

  tree.addEventListener("dragend", function () {
    clearDrag();
  });

  document.addEventListener("dragover", function (event) {
    if (!dragState) { return; }
    var target = targetFromEvent(event);
    if (!target) {
      clearCurrentTarget();
      return;
    }
    paintTarget(target);
    if (validTarget(target)) {
      event.preventDefault();
      if (event.dataTransfer) { event.dataTransfer.dropEffect = "move"; }
    }
  });

  document.addEventListener("dragleave", function (event) {
    if (!dragState || !currentTarget) { return; }
    if (event.relatedTarget && currentTarget.element.contains(event.relatedTarget)) {
      return;
    }
    if (event.target === currentTarget.element ||
        currentTarget.element.contains(event.target)) {
      clearCurrentTarget();
    }
  });

  document.addEventListener("drop", function (event) {
    if (!dragState) { return; }
    var target = targetFromEvent(event);
    if (!target || !validTarget(target)) { return; }
    event.preventDefault();
    submitMove(target);
  });
})();
