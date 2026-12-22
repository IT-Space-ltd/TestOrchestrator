/* Shared progressive-enhancement confirmation step for actions that require
 * an audited reason. The server-rendered <details> remains the no-JS path;
 * when JS is available the same fields are presented in one accessible modal. */
(function () {
  "use strict";

  var active = null;
  var modal = null;
  var modalForm = null;
  var modalTitle = null;
  var modalDescription = null;
  var modalFields = null;
  var modalConfirm = null;
  var uid = 0;

  function controls(root) {
    return Array.prototype.slice.call(
      root.querySelectorAll("input, select, textarea"));
  }

  function rewriteReferences(root) {
    var ids = new Map();
    controls(root).concat(Array.prototype.slice.call(root.querySelectorAll("[id]")))
      .forEach(function (node) {
        if (!node.id || ids.has(node.id)) { return; }
        uid += 1;
        ids.set(node.id, "reason-modal-" + uid + "-" + node.id);
      });
    ids.forEach(function (newId, oldId) {
      var escaped = window.CSS && window.CSS.escape ? window.CSS.escape(oldId) : oldId.replace(/"/g, "\\\"");
      root.querySelectorAll("#" + escaped + ", [for='" + oldId + "']")
        .forEach(function (node) {
          if (node.id === oldId) { node.id = newId; }
          if (node.getAttribute("for") === oldId) { node.setAttribute("for", newId); }
        });
      root.querySelectorAll("[aria-describedby], [aria-labelledby]").forEach(function (node) {
        ["aria-describedby", "aria-labelledby"].forEach(function (attr) {
          var value = node.getAttribute(attr);
          if (!value) { return; }
          node.setAttribute(attr, value.split(/\s+/).map(function (token) {
            return ids.get(token) || token;
          }).join(" "));
        });
      });
    });
  }

  function copyValues(source, target) {
    var from = controls(source);
    var to = controls(target);
    for (var i = 0; i < from.length && i < to.length; i += 1) {
      if (from[i].type === "checkbox" || from[i].type === "radio") {
        to[i].checked = from[i].checked;
      } else if (from[i].type !== "file") {
        to[i].value = from[i].value;
      }
    }
  }

  function copyBack() {
    var original = active.details.querySelector("[data-reason-fields]");
    copyValues(modalFields, original);
  }

  function ensureModal() {
    if (modal) { return; }
    modal = document.createElement("div");
    modal.className = "reason-modal-backdrop";
    modal.hidden = true;
    modal.innerHTML =
      '<div class="reason-modal-dialog" role="dialog" aria-modal="true" aria-labelledby="reason-modal-title">' +
      '<h2 id="reason-modal-title"></h2>' +
      '<p class="reason-modal-description"></p>' +
      '<form class="reason-modal-form">' +
      '<div class="reason-modal-fields"></div>' +
      '<div class="form-actions reason-modal-actions">' +
      '<button type="submit" class="button primary reason-modal-confirm"></button>' +
      '<button type="button" class="button secondary" data-reason-cancel>Cancel</button>' +
      '</div></form></div>';
    document.body.appendChild(modal);
    modalForm = modal.querySelector("form");
    modalTitle = modal.querySelector("#reason-modal-title");
    modalDescription = modal.querySelector(".reason-modal-description");
    modalFields = modal.querySelector(".reason-modal-fields");
    modalConfirm = modal.querySelector(".reason-modal-confirm");
    modal.querySelector("[data-reason-cancel]").addEventListener("click", closeModal);
    modal.addEventListener("click", function (event) {
      if (event.target === modal) { closeModal(); }
    });
    modalForm.addEventListener("submit", function (event) {
      event.preventDefault();
      if (!modalForm.checkValidity()) {
        modalForm.reportValidity();
        return;
      }
      var form = active.form;
      var confirmButton = active.confirmButton;
      copyBack();
      closeModal();
      if (form.requestSubmit && confirmButton) {
        form.requestSubmit(confirmButton);
      } else if (confirmButton) {
        confirmButton.click();
      } else if (form.requestSubmit) {
        form.requestSubmit();
      } else {
        form.submit();
      }
    });
  }

  function openModal(details) {
    var summary = details.querySelector("summary");
    var sourceFields = details.querySelector("[data-reason-fields]");
    var form = details.closest("form");
    if (!summary || !sourceFields || !form) { return; }
    ensureModal();
    active = {
      details: details,
      form: form,
      summary: summary,
      confirmButton: details.querySelector(".reason-confirm-actions button[type='submit']")
    };
    modalTitle.textContent = details.getAttribute("data-reason-title") || summary.textContent.trim();
    modalDescription.textContent = details.getAttribute("data-reason-description") || modalTitle.textContent;
    modalConfirm.textContent = details.getAttribute("data-reason-confirm-label") || "Confirm";
    modalConfirm.className = (details.getAttribute("data-reason-confirm-class") || "button primary") +
      " reason-modal-confirm";
    modalFields.textContent = "";
    var clone = sourceFields.cloneNode(true);
    rewriteReferences(clone);
    copyValues(sourceFields, clone);
    while (clone.firstChild) {
      modalFields.appendChild(clone.firstChild);
    }
    details.open = false;
    modal.hidden = false;
    document.body.classList.add("modal-open");
    var first = modalFields.querySelector("input:not([type='hidden']), select, textarea");
    window.setTimeout(function () {
      (first || modalConfirm).focus();
    }, 0);
  }

  function closeModal() {
    if (!modal || modal.hidden) { return; }
    modal.hidden = true;
    modalFields.textContent = "";
    document.body.classList.remove("modal-open");
    if (active && active.summary) {
      active.summary.focus();
    }
    active = null;
  }

  document.addEventListener("click", function (event) {
    var summary = event.target.closest &&
      event.target.closest("[data-reason-confirm] > summary");
    if (!summary) { return; }
    event.preventDefault();
    event.stopPropagation();
    openModal(summary.parentElement);
  }, true);


  document.addEventListener("change", function (event) {
    if (!event.target.matches || event.target.name !== "correct") { return; }
    var form = event.target.closest("form");
    var panel = form && form.querySelector("[data-correction-reason]");
    if (panel && event.target.checked) {
      panel.open = true;
      var input = panel.querySelector("input[type='text']");
      if (input) { input.focus(); }
    }
  });

  document.addEventListener("keydown", function (event) {
    if (!modal || modal.hidden) { return; }
    if (event.key === "Escape") {
      event.preventDefault();
      closeModal();
      return;
    }
    if (event.key !== "Tab") { return; }
    var focusable = Array.prototype.slice.call(modal.querySelectorAll(
      "input:not([type='hidden']), select, textarea, button, [tabindex]"
    )).filter(function (node) { return !node.disabled && node.tabIndex !== -1; });
    if (!focusable.length) { return; }
    var first = focusable[0];
    var last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });
}());
