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
  var rootDrop = document.querySelector("[data-spec-root-drop]");
  var scrollArea = tree.closest(".spec-tree-scroll");
  var dragState = null;
  var dragOrigin = null;
  var currentTarget = null;
  var dropLine = null;
  var pending = false;
  var interactiveSelector = [
    "a", "button", "input", "select", "textarea", "label", "summary",
    "[contenteditable]"
  ].join(",");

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

  function eventElement(target) {
    if (target && target.nodeType === Node.TEXT_NODE) { return target.parentElement; }
    return target && target.nodeType === Node.ELEMENT_NODE ? target : null;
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

  function ensureDropLine() {
    if (!scrollArea) { return null; }
    if (!dropLine) {
      dropLine = document.createElement("div");
      dropLine.className = "spec-drop-position";
      dropLine.hidden = true;
      scrollArea.appendChild(dropLine);
    }
    return dropLine;
  }

  function hideDropLine() {
    if (dropLine) { dropLine.hidden = true; }
  }

  function suiteRow(item) {
    return item ? item.querySelector(":scope > .spec-tree-row") : null;
  }

  function parentSuiteItem(item) {
    var group = item ? item.parentElement : null;
    var parent = group ? group.parentElement : null;
    return parent && parent.getAttribute &&
      parent.getAttribute("data-drag-kind") === "suite" ? parent : null;
  }

  function parentSuiteId(item) {
    var parent = parentSuiteItem(item);
    return parent ? parent.getAttribute("data-suite-id") : "";
  }

  function directItems(parentItem, kind) {
    var group = parentItem ?
      parentItem.querySelector(":scope > ul[role='group']") :
      tree.querySelector(":scope > ul.tree-root");
    if (!group) { return []; }
    return Array.prototype.slice.call(group.children).filter(function (child) {
      return child.getAttribute && child.getAttribute("data-drag-kind") === kind &&
        child.offsetParent !== null;
    });
  }

  function insertionReference(parentItem, kind) {
    var movingIds = dragState && dragState.kind === kind ? dragState.ids : [];
    var notMoving = function (item) {
      var id = kind === "case" ? item.getAttribute("data-case-id") :
        item.getAttribute("data-suite-id");
      return movingIds.indexOf(id) === -1;
    };
    var suites = directItems(parentItem, "suite").filter(notMoving);
    var cases = directItems(parentItem, "case").filter(notMoving);
    if (kind === "suite") {
      if (suites.length) {
        return { element: suites[suites.length - 1], edge: "after" };
      }
      if (cases.length) {
        return { element: cases[0], edge: "before" };
      }
    } else {
      if (cases.length) {
        return { element: cases[cases.length - 1], edge: "after" };
      }
      if (suites.length) {
        return { element: suites[suites.length - 1], edge: "after" };
      }
    }
    if (parentItem) {
      return {
        element: suiteRow(parentItem),
        edge: "after",
        leftOffset: 22
      };
    }
    return { element: rootDrop || tree, edge: "after" };
  }

  function withInsertionLine(target, parentItem, kind) {
    var line = insertionReference(parentItem, kind);
    target.referenceElement = line.element;
    target.edge = line.edge;
    target.leftOffset = line.leftOffset || 0;
    return target;
  }

  function appendTarget(parentItem, kind) {
    var row = parentItem ? suiteRow(parentItem) : rootDrop;
    return withInsertionLine({
      parentSuiteId: parentItem ? parentItem.getAttribute("data-suite-id") : "",
      anchorCaseId: "",
      anchorSuiteId: "",
      position: "",
      appendAtEnd: true,
      element: row || rootDrop || tree
    }, parentItem, kind);
  }

  function pointerPosition(event, row) {
    if (!row || typeof event.clientY !== "number") { return "after"; }
    var rect = row.getBoundingClientRect();
    return event.clientY < rect.top + (rect.height / 2) ? "before" : "after";
  }

  function suitePointerZone(event, row) {
    if (!row || typeof event.clientY !== "number") { return null; }
    var rect = row.getBoundingClientRect();
    if (!rect.height) { return null; }
    var ratio = (event.clientY - rect.top) / rect.height;
    if (ratio <= 0.28) { return "before"; }
    if (ratio >= 0.72) { return "after"; }
    return null;
  }

  function caseAnchorTarget(caseItem, event) {
    var parentItem = parentSuiteItem(caseItem);
    var parentRow = parentItem ? suiteRow(parentItem) : rootDrop;
    var position = pointerPosition(event, caseItem);
    return {
      parentSuiteId: parentSuiteId(caseItem),
      anchorCaseId: caseItem.getAttribute("data-case-id"),
      anchorSuiteId: "",
      position: position,
      appendAtEnd: false,
      element: parentRow || caseItem,
      referenceElement: caseItem,
      edge: position,
      leftOffset: 0
    };
  }

  function suiteAnchorTarget(suiteItem, position) {
    var parentItem = parentSuiteItem(suiteItem);
    var parentRow = parentItem ? suiteRow(parentItem) : rootDrop;
    return {
      parentSuiteId: parentItem ? parentItem.getAttribute("data-suite-id") : "",
      anchorCaseId: "",
      anchorSuiteId: suiteItem.getAttribute("data-suite-id"),
      position: position,
      appendAtEnd: false,
      element: parentRow || suiteRow(suiteItem) || suiteItem,
      referenceElement: suiteItem,
      edge: position,
      leftOffset: 0
    };
  }

  function rootTarget() {
    return appendTarget(null, dragState.kind);
  }

  function suiteTargetFromSuite(suiteItem, event, element) {
    var row = suiteRow(suiteItem);
    if (row && row.contains(element)) {
      var siblingPosition = suitePointerZone(event, row);
      if (siblingPosition) {
        return suiteAnchorTarget(suiteItem, siblingPosition);
      }
    }
    return appendTarget(suiteItem, "suite");
  }

  function targetFromEvent(event) {
    var element = eventElement(event.target);
    if (!element || !element.closest) { return null; }
    if (element.closest("[data-spec-root-drop]")) { return rootTarget(); }
    var hoveredItem = itemFrom(element);
    if (!hoveredItem || !tree.contains(hoveredItem)) {
      return element.closest("[data-spec-dnd]") ? rootTarget() : null;
    }
    var hoveredKind = hoveredItem.getAttribute("data-drag-kind");
    if (dragState.kind === "case") {
      if (hoveredKind === "case") { return caseAnchorTarget(hoveredItem, event); }
      return appendTarget(hoveredItem, "case");
    }
    if (hoveredKind === "suite") {
      return suiteTargetFromSuite(hoveredItem, event, element);
    }
    return appendTarget(parentSuiteItem(hoveredItem), "suite");
  }

  function suiteItemById(suiteId) {
    return tree.querySelector('[data-suite-id="' + suiteId + '"]');
  }

  function validTarget(target) {
    if (!target || !dragState) { return false; }
    if (dragState.kind === "case") {
      return !target.anchorCaseId ||
        dragState.ids.indexOf(target.anchorCaseId) === -1;
    }
    if (target.anchorSuiteId === dragState.id) { return false; }
    if (!target.parentSuiteId) { return true; }
    if (target.parentSuiteId === dragState.id) { return false; }
    var parentItem = suiteItemById(target.parentSuiteId);
    return !parentItem || !dragState.item.contains(parentItem);
  }

  function showDropLine(target) {
    var line = ensureDropLine();
    if (!line) { return; }
    var reference = target.referenceElement || target.element;
    if (!reference) {
      hideDropLine();
      return;
    }
    var rect = reference.getBoundingClientRect();
    if (!rect.width && !rect.height && target.element) {
      reference = target.element;
      rect = reference.getBoundingClientRect();
    }
    var areaRect = scrollArea.getBoundingClientRect();
    var treeRect = tree.getBoundingClientRect();
    var edge = target.edge === "before" ? rect.top : rect.bottom;
    var left = rect.left + (target.leftOffset || 0) - areaRect.left +
      scrollArea.scrollLeft - scrollArea.clientLeft;
    var top = edge - areaRect.top + scrollArea.scrollTop -
      scrollArea.clientTop;
    var right = Math.max(treeRect.right, rect.right) - areaRect.left +
      scrollArea.scrollLeft - scrollArea.clientLeft;
    var width = Math.max(64, right - left);
    line.style.left = Math.max(0, Math.round(left)) + "px";
    line.style.top = Math.round(top - 1) + "px";
    line.style.width = Math.round(width) + "px";
    line.hidden = false;
  }

  function clearCurrentTarget() {
    if (currentTarget) {
      currentTarget.element.classList.remove("spec-drop-target");
      currentTarget.element.classList.remove("spec-drop-invalid");
      currentTarget = null;
    }
    hideDropLine();
  }

  function paintTarget(target) {
    clearCurrentTarget();
    if (!target) { return; }
    var valid = validTarget(target);
    target.element.classList.add(valid ? "spec-drop-target" : "spec-drop-invalid");
    currentTarget = target;
    if (valid) { showDropLine(target); }
  }

  function clearDrag() {
    if (dragState && dragState.item) {
      dragState.item.classList.remove("spec-dragging");
    }
    dragState = null;
    dragOrigin = null;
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
      params.set("target_suite_id", target.parentSuiteId);
      if (target.anchorCaseId) {
        params.set("anchor_case_id", target.anchorCaseId);
        params.set("drop_position", target.position);
      }
    } else {
      url = dragState.item.getAttribute("data-move-url");
      params.set("parent_id", target.parentSuiteId);
      if (target.anchorSuiteId) {
        params.set("anchor_suite_id", target.anchorSuiteId);
        params.set("drop_position", target.position);
      }
    }
    if (target.appendAtEnd) { params.set("append_at_end", "1"); }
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

  function rememberDragOrigin(event) {
    dragOrigin = eventElement(event.target);
  }

  function beganOnInteractiveControl(event, row) {
    var origin = dragOrigin && tree.contains(dragOrigin) ? dragOrigin :
      eventElement(event.target);
    if (!origin || !origin.closest) { return false; }
    var interactive = origin.closest(interactiveSelector);
    return !!(interactive && row.contains(interactive));
  }

  tree.addEventListener("pointerdown", rememberDragOrigin, true);
  tree.addEventListener("mousedown", rememberDragOrigin, true);

  tree.addEventListener("dragstart", function (event) {
    var source = eventElement(event.target);
    var row = source && source.closest ?
      source.closest("[data-spec-drag-row]") : null;
    if (!row || !tree.contains(row)) { return; }
    if (beganOnInteractiveControl(event, row)) {
      event.preventDefault();
      dragOrigin = null;
      return;
    }
    if (pending) {
      event.preventDefault();
      return;
    }
    var item = itemFrom(row);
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
    var target = eventElement(event.target);
    if (target === currentTarget.element ||
        (target && currentTarget.element.contains(target))) {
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
