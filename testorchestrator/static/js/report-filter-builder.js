/* Structured report comparison filter builder. CSP-safe: delegated events only. */
(function () {
  "use strict";

  function configureRow(row) {
    var key = row.querySelector("[data-filter-key]");
    var value = row.querySelector("[data-filter-value]");
    if (!key || !value) { return; }
    value.setAttribute("list", "cmp-values-" + (key.value || "none"));
  }

  document.addEventListener("change", function (event) {
    var key = event.target.closest && event.target.closest("[data-filter-key]");
    if (key) { configureRow(key.closest("tr")); }
  });

  document.addEventListener("click", function (event) {
    var add = event.target.closest && event.target.closest("[data-add-filter]");
    if (add) {
      var tbody = document.querySelector(
        '[data-filter-rows="' + add.getAttribute("data-add-filter") + '"]');
      if (!tbody) { return; }
      var rows = tbody.querySelectorAll("tr.filter-row");
      if (rows.length >= 16) { return; }
      var clone = rows[rows.length - 1].cloneNode(true);
      clone.querySelectorAll("select,input").forEach(function (el) {
        el.value = "";
      });
      tbody.appendChild(clone);
      configureRow(clone);
      return;
    }
    var remove = event.target.closest && event.target.closest("[data-remove-filter]");
    if (remove) {
      var row = remove.closest("tr");
      var body = row && row.parentElement;
      if (body && body.querySelectorAll("tr.filter-row").length > 1) {
        row.remove();
      } else if (row) {
        row.querySelectorAll("select,input").forEach(function (el) {
          el.value = "";
        });
      }
    }
  });

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("tr.filter-row").forEach(configureRow);
  });
}());
