/* CSP-safe replacements for former inline <script>/onX= handlers.
 * Everything here is delegated or element-presence-guarded — included
 * once from base.html and inert on pages without the target elements. */
(function () {
  "use strict";

  var adminNav = document.querySelector("[data-nav-admin]");
  if (adminNav) {
    var navCookie = "to_admin_nav_open";
    var legacyKey = "to.nav.administration.open";
    function navCookieValue() {
      var match = document.cookie.match(new RegExp("(?:^|; )" + navCookie + "=([^;]*)"));
      return match ? match[1] : "";
    }
    var stored = navCookieValue();
    if (!stored) {
      try {
        stored = window.localStorage.getItem(legacyKey) || "";
        if (stored) {
          document.cookie = navCookie + "=" + stored + "; path=/; SameSite=Lax";
          window.localStorage.removeItem(legacyKey);
        }
      } catch (e) { stored = ""; }
    }
    adminNav.open = stored === "1";
    adminNav.addEventListener("toggle", function () {
      document.cookie = navCookie + "=" + (adminNav.open ? "1" : "0") +
        "; path=/; SameSite=Lax";
    });
  }
  var settingsNav = document.querySelector("[data-nav-settings]");
  if (settingsNav) {
    settingsNav.addEventListener("toggle", function (e) {
      if (e.target !== settingsNav) { return; }
      document.cookie = "to_settings_nav_open=" + (settingsNav.open ? "1" : "0") +
        "; path=/; SameSite=Lax";
      // Opening Settings implies the parent Administration menu must be
      // open on the next page load as well, otherwise this state is invisible.
      if (settingsNav.open) {
        document.cookie = "to_admin_nav_open=1; path=/; SameSite=Lax";
      }
    });
  }
  var settingsGroups = document.querySelectorAll("[data-nav-settings-group]");
  Array.prototype.forEach.call(settingsGroups, function (groupNav) {
    var groupKey = groupNav.getAttribute("data-nav-settings-group");
    var groupCookie = "to_settings_nav_" + groupKey + "_open";
    groupNav.addEventListener("toggle", function (e) {
      if (e.target !== groupNav) { return; }
      document.cookie = groupCookie + "=" + (groupNav.open ? "1" : "0") +
        "; path=/; SameSite=Lax";
      if (groupNav.open) {
        document.cookie = "to_settings_nav_open=1; path=/; SameSite=Lax";
        document.cookie = "to_admin_nav_open=1; path=/; SameSite=Lax";
      }
    });
  });
  // --- data-confirm: former onsubmit/onclick="return confirm('…')" ---
  document.addEventListener("submit", function (e) {
    var msg = e.target.getAttribute &&
      e.target.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) {
      e.preventDefault();
      e.stopPropagation();
    }
  }, true);
  document.addEventListener("change", function (e) {
    var control = e.target.closest && e.target.closest("[data-submit-on-change]");
    if (!control || !control.form) { return; }
    if (control.form.requestSubmit) {
      control.form.requestSubmit();
    } else {
      control.form.submit();
    }
  });

  document.addEventListener("click", function (e) {
    var printButton = e.target.closest && e.target.closest("[data-print]");
    if (printButton) {
      e.preventDefault();
      window.print();
      return;
    }
    // data-confirm on a BUTTON/LINK (replaces onclick="return confirm")
    // — forms are handled by the submit listener above; skipping
    // FORM here is essential since a confirm-form may wrap links
    // that must stay navigable.
    var el = e.target.closest && e.target.closest("[data-confirm]");
    if (el && el.tagName !== "FORM" &&
        !window.confirm(el.getAttribute("data-confirm"))) {
      e.preventDefault();
      e.stopPropagation();
    }
    // data-check-group: select-all / clear checkboxes in a group
    var tog = e.target.closest && e.target.closest("[data-check-group]");
    if (tog) {
      var on = tog.getAttribute("data-check-on") === "1";
      document.querySelectorAll(tog.getAttribute("data-check-group"))
        .forEach(function (c) { c.checked = on; });
    }
    // data-check-radio: reveal a CSS-radiogroup tab (e.g. releases)
    var rc = e.target.closest && e.target.closest("[data-check-radio]");
    if (rc) {
      var r = document.getElementById(
        rc.getAttribute("data-check-radio"));
      if (r) { r.checked = true; }
      e.preventDefault();
    }
  });

  // --- project filter on user/project access pages ---
  var pf = document.getElementById("proj-filter");
  if (pf) {
    pf.addEventListener("input", function () {
      var q = pf.value.toLowerCase();
      document.querySelectorAll(".proj-row").forEach(function (r) {
        r.style.display = (r.dataset.name || "")
          .includes(q) ? "" : "none";
      });
    });
  }

  // --- shared Actions dropdown menus (T50) ---
  // Menu buttons are server-rendered with ARIA menu semantics. The script
  // supplies the complete keyboard contract without inline handlers: arrows
  // move within the menu, Escape closes and returns focus, and outside clicks
  // dismiss without moving focus.
  var actionMenuRoots = Array.prototype.slice.call(
    document.querySelectorAll("[data-actions-menu]"));
  var openActionMenu = null;
  function actionMenuParts(root) {
    return {
      button: root ? root.querySelector('button[aria-haspopup="menu"]') : null,
      list: root ? root.querySelector('[role="menu"]') : null
    };
  }
  function actionMenuItems(root) {
    var parts = actionMenuParts(root);
    if (!parts.list) { return []; }
    return Array.prototype.slice.call(
      parts.list.querySelectorAll('[role="menuitem"]')
    ).filter(function (item) { return !item.hidden && !item.disabled; });
  }
  function closeActionsMenu(restoreFocus) {
    if (!openActionMenu) { return; }
    var parts = actionMenuParts(openActionMenu);
    if (parts.list) { parts.list.hidden = true; }
    if (parts.button) {
      parts.button.setAttribute("aria-expanded", "false");
      if (restoreFocus) { parts.button.focus(); }
    }
    openActionMenu = null;
  }
  function openActionsMenu(root, focusLast) {
    if (!root) { return; }
    if (openActionMenu && openActionMenu !== root) { closeActionsMenu(false); }
    var parts = actionMenuParts(root);
    if (!parts.button || !parts.list) { return; }
    parts.list.hidden = false;
    parts.button.setAttribute("aria-expanded", "true");
    openActionMenu = root;
    var items = actionMenuItems(root);
    var focusTarget = focusLast ? items[items.length - 1] : items[0];
    if (focusTarget) { focusTarget.focus(); }
  }
  actionMenuRoots.forEach(function (root) {
    var parts = actionMenuParts(root);
    if (!parts.button || !parts.list) { return; }
    parts.button.addEventListener("click", function (e) {
      e.preventDefault();
      if (openActionMenu === root && !parts.list.hidden) {
        closeActionsMenu(false);
      } else {
        openActionsMenu(root, false);
      }
    });
    parts.button.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        openActionsMenu(root, false);
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        openActionsMenu(root, true);
      } else if (e.key === "Escape" && openActionMenu === root) {
        e.preventDefault();
        closeActionsMenu(true);
      }
    });
    parts.list.addEventListener("keydown", function (e) {
      var items = actionMenuItems(root);
      if (!items.length) { return; }
      var current = items.indexOf(document.activeElement);
      if (e.key === "ArrowDown") {
        e.preventDefault();
        items[(current + 1 + items.length) % items.length].focus();
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        var previous = current < 0 ? items.length - 1 :
          (current - 1 + items.length) % items.length;
        items[previous].focus();
      } else if (e.key === "Home") {
        e.preventDefault();
        items[0].focus();
      } else if (e.key === "End") {
        e.preventDefault();
        items[items.length - 1].focus();
      } else if (e.key === "Tab") {
        closeActionsMenu(false);
      }
    });
    parts.list.addEventListener("click", function (e) {
      if (e.target.closest && e.target.closest('[role="menuitem"]')) {
        closeActionsMenu(false);
      }
    });
  });
  document.addEventListener("click", function (e) {
    if (!openActionMenu) { return; }
    var inside = e.target.closest && e.target.closest("[data-actions-menu]");
    if (!inside) { closeActionsMenu(false); }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && openActionMenu) {
      e.preventDefault();
      closeActionsMenu(true);
    }
  });

  // --- Test Management shared dialog panels and specification tree filter ---
  // Dialogs are ordinary server-rendered .dialog-backdrop panels. Behaviour
  // is delegated so the templates carry no inline handlers; focus is trapped
  // while a dialog is open and returns to the invoking control on close.
  var activeTmDialog = null;
  var activeTmDialogInvoker = null;
  function tmDialogFocusable(dialog) {
    return Array.prototype.slice.call(dialog.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), ' +
      'select:not([disabled]), textarea:not([disabled]), ' +
      '[tabindex]:not([tabindex="-1"])'
    )).filter(function (el) { return !el.hidden && el.offsetParent !== null; });
  }
  function closeTmDialog() {
    if (!activeTmDialog) { return; }
    activeTmDialog.hidden = true;
    var invoker = activeTmDialogInvoker;
    activeTmDialog = null;
    activeTmDialogInvoker = null;
    if (invoker && typeof invoker.focus === "function") { invoker.focus(); }
  }
  document.addEventListener("click", function (e) {
    var opener = e.target.closest && e.target.closest("[data-dialog-open]");
    if (opener) {
      var target = document.getElementById(opener.getAttribute("data-dialog-open"));
      if (target) {
        e.preventDefault();
        activeTmDialog = target;
        activeTmDialogInvoker = opener;
        target.hidden = false;
        var focusTarget = target.querySelector("input, select, textarea, button, a[href]");
        if (focusTarget) { focusTarget.focus(); }
      }
      return;
    }
    var closer = e.target.closest && e.target.closest("[data-dialog-close]");
    if (closer && activeTmDialog && activeTmDialog.contains(closer)) {
      e.preventDefault();
      closeTmDialog();
      return;
    }
    if (activeTmDialog && e.target === activeTmDialog) {
      closeTmDialog();
    }
  });
  document.addEventListener("keydown", function (e) {
    if (!activeTmDialog) { return; }
    if (e.key === "Escape") {
      e.preventDefault();
      closeTmDialog();
      return;
    }
    if (e.key !== "Tab") { return; }
    var items = tmDialogFocusable(activeTmDialog);
    if (!items.length) { return; }
    var first = items[0];
    var last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  });

  var specTreeFilter = document.querySelector("[data-spec-tree-filter]");
  if (specTreeFilter) {
    var specTree = document.querySelector("[data-test-tree]");
    var specNodes = specTree ? Array.prototype.slice.call(
      specTree.querySelectorAll("[data-spec-node]")) : [];
    function specChildrenVisible(node) {
      var group = node.querySelector(':scope > ul[role="group"]');
      if (!group) { return false; }
      return Array.prototype.slice.call(group.children)
        .some(function (child) { return !child.hidden; });
    }
    function applySpecTreeFilter() {
      var needle = (specTreeFilter.value || "").toLowerCase().trim();
      specNodes.slice().reverse().forEach(function (node) {
        var group = node.querySelector(':scope > ul[role="group"]');
        if (!needle) {
          node.hidden = false;
          if (group) {
            group.hidden = node.getAttribute("aria-expanded") !== "true";
          }
          return;
        }
        var own = (node.getAttribute("data-search") || "").toLowerCase()
          .indexOf(needle) !== -1;
        var childVisible = specChildrenVisible(node);
        node.hidden = !own && !childVisible;
        if (group) { group.hidden = !childVisible; }
      });
    }
    specTreeFilter.addEventListener("input", applySpecTreeFilter);
    if (specTree) {
      specTree.addEventListener("click", function () {
        window.setTimeout(applySpecTreeFilter, 0);
      });
    }
  }

  // --- SPEC-13 specification bulk selection bar ---
  var specBulkForm = document.querySelector("[data-spec-bulk-form]");
  if (specBulkForm) {
    var specBulkBar = document.querySelector("[data-spec-selection-bar]");
    var specBulkCount = document.querySelector("[data-spec-selection-count]");
    var specBulkBoxes = Array.prototype.slice.call(document.querySelectorAll(
      'input[type="checkbox"][form="spec-bulk-form"]'));
    var operationSelect = specBulkForm.querySelector("[data-bulk-operation]");
    function bulkFieldKey(operation) {
      if (operation === "add_keyword" || operation === "remove_keyword") { return "keyword"; }
      if (operation === "move") { return "suite"; }
      return operation;
    }
    function updateBulkFields() {
      var wanted = bulkFieldKey(operationSelect ? operationSelect.value : "");
      specBulkForm.querySelectorAll("[data-bulk-field]").forEach(function (field) {
        field.hidden = field.getAttribute("data-bulk-field") !== wanted;
      });
    }
    function updateSpecBulkSelection() {
      var count = specBulkBoxes.filter(function (box) { return box.checked; }).length;
      if (specBulkBar) { specBulkBar.hidden = count === 0; }
      if (specBulkCount) { specBulkCount.textContent = count + " selected"; }
      var reasonConfirm = specBulkForm.querySelector("[data-reason-confirm]");
      if (reasonConfirm) {
        reasonConfirm.setAttribute(
          "data-reason-description",
          "Apply the selected bulk operation to " + count +
          " selected test case" + (count === 1 ? "" : "s") +
          ". Status changes and deletion require an audited reason.");
      }
    }
    specBulkBoxes.forEach(function (box) {
      box.addEventListener("change", updateSpecBulkSelection);
    });
    if (operationSelect) {
      operationSelect.addEventListener("change", updateBulkFields);
    }
    updateBulkFields();
    updateSpecBulkSelection();
  }

  // --- SSH fields reveal on the add-target form ---
  var sshBox = document.getElementById("ssh-fields");
  if (sshBox) {
    var syncSsh = function () {
      var sel = document.querySelector(
        '#target-type-field input[name="target_type"]:checked');
      sshBox.style.display = (sel && sel.value === "ssh") ? "" : "none";
    };
    document.querySelectorAll(
      '#target-type-field input[name="target_type"]'
    ).forEach(function (r) {
      r.addEventListener("change", syncSsh);
    });
    syncSsh();
  }

  // --- Test Management text-template insertion (TPL-03/04) ---
  // Controls are generated only for server-rendered textareas carrying a
  // project and target-field marker. Template content itself is resolved and
  // sanitised by the server at insertion time. The same compact inline group
  // is attached either inside the Tiptap toolbar or directly after a plain
  // textarea fallback; it never becomes a stacked column of controls.
  function templateInsertControl(area, adapter) {
    var projectId = area.getAttribute("data-template-project");
    var targetField = area.getAttribute("data-template-target");
    if (!projectId || !targetField) { return null; }
    var identifier = area.getAttribute("data-template-identifier") || "";
    var wrap = document.createElement("span");
    wrap.className = "template-insert-control";
    var toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "button secondary sm";
    toggle.textContent = "Insert template";
    toggle.setAttribute("aria-expanded", "false");
    var panel = document.createElement("span");
    panel.className = "template-insert-panel";
    panel.hidden = true;
    var select = document.createElement("select");
    select.setAttribute("aria-label", "Text template");
    var atCursor = document.createElement("button");
    atCursor.type = "button";
    atCursor.className = "button secondary sm";
    atCursor.textContent = "At cursor";
    var replaceAll = document.createElement("button");
    replaceAll.type = "button";
    replaceAll.className = "button secondary sm";
    replaceAll.textContent = "Replace";
    var status = document.createElement("span");
    status.className = "muted template-insert-status";
    status.setAttribute("aria-live", "polite");
    panel.appendChild(select);
    panel.appendChild(atCursor);
    panel.appendChild(replaceAll);
    panel.appendChild(status);
    wrap.appendChild(toggle);
    wrap.appendChild(panel);

    var loaded = false;
    function setStatus(text) { status.textContent = text; }
    function loadOptions() {
      if (loaded) { return; }
      loaded = true;
      select.disabled = true;
      atCursor.disabled = true;
      replaceAll.disabled = true;
      setStatus("Loading…");
      fetch("/tm/projects/" + encodeURIComponent(projectId) +
            "/template-options/" + encodeURIComponent(targetField), {
        credentials: "same-origin"
      }).then(function (response) {
        if (!response.ok) { throw new Error("template list failed"); }
        return response.json();
      }).then(function (payload) {
        select.textContent = "";
        var placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = "Choose a template…";
        select.appendChild(placeholder);
        (payload.items || []).forEach(function (row) {
          var option = document.createElement("option");
          option.value = row.id;
          option.textContent = row.name +
            (row.is_default ? " (default)" : "") +
            " — " + row.scope;
          select.appendChild(option);
        });
        select.disabled = false;
        atCursor.disabled = false;
        replaceAll.disabled = false;
        setStatus((payload.items || []).length ? "" : "No templates for this field.");
      }).catch(function () {
        setStatus("Templates could not be loaded.");
      });
    }
    toggle.addEventListener("click", function () {
      panel.hidden = !panel.hidden;
      toggle.setAttribute("aria-expanded", panel.hidden ? "false" : "true");
      if (!panel.hidden) {
        loadOptions();
        select.focus();
      }
    });

    function currentValue() {
      return adapter ? adapter.getMarkdown() : area.value;
    }
    function insertText(text) {
      if (adapter) {
        adapter.insertMarkdown(text);
        return;
      }
      var start = typeof area.selectionStart === "number" ?
        area.selectionStart : area.value.length;
      var end = typeof area.selectionEnd === "number" ?
        area.selectionEnd : start;
      area.value = area.value.slice(0, start) + text + area.value.slice(end);
      var caret = start + text.length;
      area.focus();
      if (area.setSelectionRange) { area.setSelectionRange(caret, caret); }
    }
    function useTemplate(mode) {
      var templateId = select.value;
      if (!templateId) {
        setStatus("Choose a template first.");
        return;
      }
      if (mode === "replace" && currentValue().trim() &&
          !window.confirm("Replace the entire field content with the selected template?")) {
        return;
      }
      atCursor.disabled = true;
      replaceAll.disabled = true;
      var params = new URLSearchParams();
      params.set("target_field", targetField);
      if (identifier) { params.set("identifier", identifier); }
      fetch("/tm/projects/" + encodeURIComponent(projectId) +
            "/templates/" + encodeURIComponent(templateId) +
            "/insert-text?" + params.toString(), {
        credentials: "same-origin"
      }).then(function (response) {
        if (!response.ok) { throw new Error("template resolution failed"); }
        return response.json();
      }).then(function (payload) {
        if (mode === "replace") {
          if (adapter) {
            adapter.replaceMarkdown(payload.content || "");
          } else {
            area.value = payload.content || "";
            area.focus();
          }
        } else {
          insertText(payload.content || "");
        }
        if (!adapter) {
          area.dispatchEvent(new Event("input", {bubbles: true}));
        }
        setStatus("Inserted " + (payload.name || "template") + ".");
      }).catch(function () {
        setStatus("Template could not be inserted.");
      }).finally(function () {
        atCursor.disabled = false;
        replaceAll.disabled = false;
      });
    }
    atCursor.addEventListener("click", function () { useTemplate("cursor"); });
    replaceAll.addEventListener("click", function () { useTemplate("replace"); });
    return wrap;
  }

  // --- Test Management rich Markdown editing ---
  // Tiptap is a client-side editing veneer only. The textarea remains the
  // submitted field and stores portable Markdown; rendering and sanitisation
  // stay server-side. If the vendored bundle or JavaScript is unavailable the
  // server-rendered textarea remains fully functional.
  function tmProjectIdFromPath() {
    var match = window.location.pathname.match(/^\/tm\/projects\/([^/]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function richToolbarButton(toolbar, label, title, action) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = "button secondary sm rich-editor-tool";
    button.textContent = label;
    button.title = title;
    button.setAttribute("aria-label", title);
    button.addEventListener("click", function (event) {
      event.preventDefault();
      action();
    });
    toolbar.appendChild(button);
    return button;
  }

  function updateRichButtonStates(editor, stateButtons) {
    Object.keys(stateButtons).forEach(function (name) {
      var item = stateButtons[name];
      var active = false;
      try {
        active = item.kind === "heading" ?
          editor.isActive("heading", {level: item.level}) : editor.isActive(name);
      } catch (e) { active = false; }
      item.button.classList.toggle("is-active", active);
      item.button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function appendFileToInput(input, file) {
    if (!input || typeof window.DataTransfer === "undefined") { return false; }
    try {
      var transfer = new window.DataTransfer();
      Array.prototype.forEach.call(input.files || [], function (existing) {
        transfer.items.add(existing);
      });
      transfer.items.add(file);
      input.files = transfer.files;
      input.dispatchEvent(new Event("change", {bubbles: true}));
      return true;
    } catch (e) {
      return false;
    }
  }

  function insertEvidenceImage(area, chain) {
    var inputId = area.getAttribute("data-evidence-file-input") || "";
    var evidenceInput = inputId ? document.getElementById(inputId) : null;
    if (!evidenceInput) { return false; }
    var picker = document.createElement("input");
    picker.type = "file";
    picker.accept = "image/*";
    picker.addEventListener("change", function () {
      var file = picker.files && picker.files[0];
      if (!file) { return; }
      var alt = window.prompt("Alternative text for the image", file.name || "image");
      if (alt === null) { return; }
      if (!appendFileToInput(evidenceInput, file)) {
        window.alert("This browser cannot add the image to the evidence picker automatically. " +
          "Choose it in the step evidence field before saving.");
        return;
      }
      chain().setImage({
        src: "upload:" + window.encodeURIComponent(file.name || "image"),
        alt: alt || file.name || "image"
      }).run();
    });
    picker.click();
    return true;
  }

  function initializeTiptapEditor(area) {
    if (!window.TmTiptap || area.disabled) { return null; }
    var shell = document.createElement("div");
    shell.className = "rich-editor-shell";
    var toolbar = document.createElement("div");
    toolbar.className = "rich-editor-toolbar";
    toolbar.setAttribute("role", "toolbar");
    toolbar.setAttribute("aria-label", "Rich text formatting");
    var host = document.createElement("div");
    host.className = "rich-editor-host";
    shell.appendChild(toolbar);
    shell.appendChild(host);
    area.insertAdjacentElement("afterend", shell);

    var projectId = tmProjectIdFromPath();
    var attachmentBaseUrl = projectId ?
      "/tm/projects/" + encodeURIComponent(projectId) + "/attachments/" : "";
    var editor;
    var stateButtons = {};
    function syncTextarea(notify) {
      try {
        area.value = editor.getMarkdown();
      } catch (e) {
        area.value = editor.getMarkdown ? editor.getMarkdown() : area.value;
      }
      if (notify !== false) {
        area.dispatchEvent(new Event("input", {bubbles: true}));
      }
    }
    try {
      editor = window.TmTiptap.createMarkdownEditor({
        element: host,
        content: area.value,
        attachmentBaseUrl: attachmentBaseUrl,
        onUpdate: function () { syncTextarea(true); },
        onSelectionUpdate: function () {
          updateRichButtonStates(editor, stateButtons);
        }
      });
    } catch (e) {
      shell.remove();
      return null;
    }

    function chain() { return editor.chain().focus(); }
    stateButtons.bold = {button: richToolbarButton(toolbar, "B", "Bold", function () {
      chain().toggleBold().run();
    })};
    stateButtons.italic = {button: richToolbarButton(toolbar, "I", "Italic", function () {
      chain().toggleItalic().run();
    })};
    stateButtons.strike = {button: richToolbarButton(toolbar, "S", "Strikethrough", function () {
      chain().toggleStrike().run();
    })};
    stateButtons.code = {button: richToolbarButton(toolbar, "</>", "Inline code", function () {
      chain().toggleCode().run();
    })};
    stateButtons.heading = {button: richToolbarButton(toolbar, "H2", "Heading level 2", function () {
      chain().toggleHeading({level: 2}).run();
    }), kind: "heading", level: 2};
    stateButtons.bulletList = {button: richToolbarButton(toolbar, "• List", "Bulleted list", function () {
      chain().toggleBulletList().run();
    })};
    stateButtons.orderedList = {button: richToolbarButton(toolbar, "1. List", "Numbered list", function () {
      chain().toggleOrderedList().run();
    })};
    stateButtons.blockquote = {button: richToolbarButton(toolbar, "Quote", "Block quote", function () {
      chain().toggleBlockquote().run();
    })};
    stateButtons.codeBlock = {button: richToolbarButton(toolbar, "Code block", "Code block", function () {
      chain().toggleCodeBlock().run();
    })};
    richToolbarButton(toolbar, "Table", "Insert table", function () {
      chain().insertTable({rows: 3, cols: 2, withHeaderRow: true}).run();
    });
    richToolbarButton(toolbar, "Link", "Insert or edit link", function () {
      var previous = editor.getAttributes("link").href || "";
      var url = window.prompt("Link URL (http, https, mailto, same-application path or anchor)", previous);
      if (url === null) { return; }
      url = url.trim();
      if (!url) {
        chain().unsetLink().run();
        return;
      }
      chain().setLink({href: url}).run();
    });
    var hasEvidenceInput = Boolean(
      (area.getAttribute("data-evidence-file-input") || "") &&
      document.getElementById(area.getAttribute("data-evidence-file-input")));
    var imageButton = richToolbarButton(toolbar, "Image", "Insert attached image", function () {
      if (hasEvidenceInput && insertEvidenceImage(area, chain)) { return; }
      var reference = window.prompt(
        "Attachment image reference or attachment ID (visible in the attachment manager)",
        "attachment:");
      if (reference === null) { return; }
      reference = reference.trim();
      if (reference && !reference.toLowerCase().startsWith("attachment:")) {
        reference = "attachment:" + reference;
      }
      if (reference === "attachment:") { return; }
      var alt = window.prompt("Alternative text for the image", "image");
      if (alt === null) { return; }
      chain().setImage({src: reference, alt: alt || "image"}).run();
    });
    if (hasEvidenceInput) {
      imageButton.title = "Attach an image as step evidence and insert it";
    }
    var managerUrl = area.getAttribute("data-attachment-manager-url") || "";
    if (managerUrl) {
      var manage = document.createElement("a");
      manage.className = "button secondary sm rich-editor-attachments-link";
      manage.href = managerUrl;
      manage.target = "_blank";
      manage.rel = "noopener noreferrer";
      manage.textContent = "Attachments";
      manage.title = "Upload or copy attachment image references";
      toolbar.appendChild(manage);
    } else if (!hasEvidenceInput) {
      imageButton.title = "Attached images can be inserted after the object is created";
    }

    var adapter = {
      getMarkdown: function () {
        syncTextarea(false);
        return area.value;
      },
      insertMarkdown: function (text) {
        editor.chain().focus().insertContent(text || "", {contentType: "markdown"}).run();
        syncTextarea(true);
      },
      replaceMarkdown: function (text) {
        editor.commands.setContent(text || "", {contentType: "markdown"});
        syncTextarea(true);
      }
    };
    var templateControl = templateInsertControl(area, adapter);
    if (templateControl) {
      area.dataset.templateControlAttached = "1";
      toolbar.appendChild(templateControl);
    }

    if (area.form) {
      area.form.addEventListener("submit", function () {
        if (area.isConnected) { syncTextarea(false); }
      });
    }
    area.hidden = true;
    area.setAttribute("aria-hidden", "true");
    syncTextarea(false);
    updateRichButtonStates(editor, stateButtons);
    return {editor: editor, shell: shell, adapter: adapter};
  }

  // When the vendored editor cannot initialize (for example JavaScript is
  // enabled but the offline asset failed to load), the same portable-Markdown
  // textarea remains usable. Template insertion is still offered in that
  // degraded mode; there is no second client-side editor or preview system.
  function attachPlainTextareaFallback(area) {
    if (area.disabled) { return; }
    var templateControl = templateInsertControl(area, null);
    if (templateControl) {
      area.dataset.templateControlAttached = "1";
      area.insertAdjacentElement("afterend", templateControl);
    }
  }

  function enhanceMarkdownTextarea(area) {
    if (area.dataset.richEditorAttached === "1") { return; }
    var richEditor = initializeTiptapEditor(area);
    if (richEditor) {
      area._tmTiptapEditor = richEditor.editor;
      area.dataset.richEditorAttached = "1";
      return;
    }
    attachPlainTextareaFallback(area);
    area.dataset.richEditorAttached = "1";
  }

  document.querySelectorAll("textarea[data-markdown-editor]").forEach(function (area) {
    enhanceMarkdownTextarea(area);
  });

  // Case-step authoring rows are ordinary server-submitted textarea arrays.
  // The controls below only reorder, duplicate or append DOM rows; parsing
  // and validation stay server-side. Without JavaScript the initial rows and
  // the non-overlapping bulk-paste details panel remain usable.
  function initializeCaseStepEditor() {
    var list = document.querySelector("[data-case-step-list]");
    var template = document.querySelector("[data-case-step-template]");
    if (!list || !template) { return; }
    var addButton = document.querySelector("[data-step-add]");
    if (addButton) { addButton.hidden = false; }
    list.querySelectorAll("[data-step-action]").forEach(function (control) {
      control.hidden = false;
    });

    function textArea(row, name) {
      return row.querySelector('textarea[name="' + name + '"]');
    }

    function focusRow(row) {
      var surface = row.querySelector(".tiptap-editor-surface");
      if (surface) {
        surface.focus();
        return;
      }
      var area = textArea(row, "step_action");
      if (area) { area.focus(); }
    }

    function buildRow(action, expected) {
      var fragment = template.content.cloneNode(true);
      var row = fragment.querySelector("[data-case-step-row]");
      var actionArea = textArea(row, "step_action");
      var expectedArea = textArea(row, "step_expected");
      if (actionArea) { actionArea.value = action || ""; }
      if (expectedArea) { expectedArea.value = expected || ""; }
      return row;
    }

    function insertRow(referenceRow, action, expected) {
      var row = buildRow(action, expected);
      if (referenceRow) {
        list.insertBefore(row, referenceRow.nextSibling);
      } else {
        list.appendChild(row);
      }
      row.querySelectorAll("[data-step-action]").forEach(function (control) {
        control.hidden = false;
      });
      row.querySelectorAll("textarea[data-markdown-editor]").forEach(function (area) {
        enhanceMarkdownTextarea(area);
      });
      focusRow(row);
      return row;
    }

    if (addButton) {
      addButton.addEventListener("click", function () {
        insertRow(null, "", "");
      });
    }

    list.addEventListener("click", function (event) {
      var button = event.target.closest("[data-step-action]");
      if (!button || !list.contains(button)) { return; }
      var row = button.closest("[data-case-step-row]");
      if (!row) { return; }
      event.preventDefault();
      var action = button.getAttribute("data-step-action");
      if (action === "move-up" && row.previousElementSibling) {
        list.insertBefore(row, row.previousElementSibling);
        button.focus();
      } else if (action === "move-down" && row.nextElementSibling) {
        list.insertBefore(row.nextElementSibling, row);
        button.focus();
      } else if (action === "duplicate") {
        var actionArea = textArea(row, "step_action");
        var expectedArea = textArea(row, "step_expected");
        insertRow(row,
          actionArea ? actionArea.value : "",
          expectedArea ? expectedArea.value : "");
      } else if (action === "remove") {
        row.querySelectorAll("textarea[data-markdown-editor]").forEach(function (area) {
          if (area._tmTiptapEditor && area._tmTiptapEditor.destroy) {
            area._tmTiptapEditor.destroy();
          }
        });
        row.remove();
      }
    });
  }
  initializeCaseStepEditor();

  // Template insertion is independent of rich editing: plain-text target
  // fields (notably execution notes) receive the same compact control without
  // gaining a preview or changing how existing content is rendered.
  document.querySelectorAll("textarea[data-template-target]").forEach(function (area) {
    if (area.dataset.templateControlAttached === "1") { return; }
    var control = templateInsertControl(area, null);
    if (!control) { return; }
    area.dataset.templateControlAttached = "1";
    area.insertAdjacentElement("afterend", control);
  });

  // --- account page: detected time zone suggestion ---
  try {
    var detected = Intl.DateTimeFormat().resolvedOptions().timeZone;
    var input = document.getElementById("timezone");
    if (detected && input && detected !== input.value) {
      var note = document.getElementById("tz-detect-note");
      var txt = document.getElementById("tz-detected");
      var btn = document.getElementById("tz-use-detected");
      if (note && txt && btn) {
        txt.textContent = detected;
        note.hidden = false;
        btn.addEventListener("click", function () {
          if (!input.querySelector(
            'option[value="' + detected + '"]')) {
            var o = document.createElement("option");
            o.value = o.textContent = detected;
            input.appendChild(o);
          }
          input.value = detected;
        });
      }
    }
  } catch (e) { /* detection unavailable — page works without it */ }

  // --- Test Management execution run panel (delta D20/UIX-10, EXE-10) ---
  var executionScreen = document.querySelector("[data-execution-screen]");
  if (executionScreen) {
    var entryLinks = Array.prototype.slice.call(
      executionScreen.querySelectorAll(".execution-entry-link"));
    function executionEditableTarget(target) {
      return target && target.closest &&
        target.closest("input, textarea, select, [contenteditable=true]");
    }
    function focusEntry(offset) {
      if (!entryLinks.length) { return; }
      var active = document.activeElement;
      var index = entryLinks.indexOf(active);
      if (index < 0) {
        index = entryLinks.findIndex(function (link) {
          return link.getAttribute("aria-current") === "true";
        });
      }
      if (index < 0) { index = 0; }
      var next = (index + offset + entryLinks.length) % entryLinks.length;
      entryLinks[next].focus();
    }
    document.addEventListener("keydown", function (e) {
      if (!document.contains(executionScreen) || e.ctrlKey || e.metaKey || e.altKey) {
        return;
      }
      var key = e.key;
      if (key === "ArrowDown" || key === "ArrowUp") {
        var inList = document.activeElement && document.activeElement.closest &&
          document.activeElement.closest(".execution-entry-link");
        if (inList || document.activeElement === document.body) {
          e.preventDefault();
          focusEntry(key === "ArrowDown" ? 1 : -1);
        }
        return;
      }
      if (executionEditableTarget(e.target)) { return; }
      var lowered = key.length === 1 ? key.toLowerCase() : key;
      var status = {"p": "passed", "f": "failed", "b": "blocked", "s": "skipped"}[lowered];
      if (status) {
        var button = executionScreen.querySelector(
          '[data-result-shortcut="' + status + '"]');
        if (button) {
          e.preventDefault();
          var nextAfterSave = executionScreen.querySelector("[data-next-after-save]");
          if (nextAfterSave) { nextAfterSave.value = "1"; }
          button.click();
        }
        return;
      }
      if (lowered === "n") {
        var nextLink = executionScreen.querySelector("[data-next-not-run]");
        if (nextLink) {
          e.preventDefault();
          nextLink.click();
        }
        return;
      }
      if (key === "?" || key === "/") {
        var help = executionScreen.querySelector("[data-keyboard-help]");
        if (help) {
          e.preventDefault();
          help.open = !help.open;
        }
      }
    });

    var selectionBar = executionScreen.querySelector("[data-selection-bar]");
    var selectionCount = executionScreen.querySelector("[data-selection-count]");
    var selectionBoxes = Array.prototype.slice.call(
      executionScreen.querySelectorAll('input[name="case_ids"]'));
    function updateSelectionBar() {
      if (!selectionBar) { return; }
      var count = selectionBoxes.filter(function (box) { return box.checked; }).length;
      selectionBar.hidden = count === 0;
      if (selectionCount) {
        selectionCount.textContent = count + " selected";
      }
    }
    selectionBoxes.forEach(function (box) {
      box.addEventListener("change", updateSelectionBar);
    });
    updateSelectionBar();

    executionScreen.querySelectorAll("[data-clear-autosave-key]").forEach(function (marker) {
      try { window.localStorage.removeItem(marker.getAttribute("data-clear-autosave-key")); }
      catch (e) { /* local drafts are best-effort */ }
    });
    executionScreen.querySelectorAll("[data-autosave-notes]").forEach(function (area) {
      var key = area.getAttribute("data-autosave-key");
      var statusNode = executionScreen.querySelector("[data-autosave-status]");
      function storageGet() {
        try { return window.localStorage.getItem(key) || ""; }
        catch (e) { return ""; }
      }
      function storageSet(value) {
        try { window.localStorage.setItem(key, value); return true; }
        catch (e) { return false; }
      }
      var draft = storageGet();
      if (draft) {
        area.value = draft;
        if (statusNode) { statusNode.textContent = "Notes draft restored."; }
      }
      area.addEventListener("input", function () {
        if (storageSet(area.value) && statusNode) {
          statusNode.textContent = area.value ? "Notes draft saved locally." : "";
        }
      });
      // Drafts survive submit until the server confirms the save through
      // data-clear-autosave-key; validation errors therefore never erase work.
    });
  }

})();
