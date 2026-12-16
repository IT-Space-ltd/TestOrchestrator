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

  // --- Test Management Markdown live preview (delta D15) ---
  // The preview HTML is produced by the server-side renderer, not by a
  // second client-side Markdown implementation. This keeps sanitisation in
  // exactly one place and lets the editor work without inline scripts.
  document.querySelectorAll("textarea[data-markdown-editor]").forEach(function (area) {
    if (area.dataset.markdownPreviewAttached === "1") { return; }
    area.dataset.markdownPreviewAttached = "1";

    var wrap = document.createElement("div");
    wrap.className = "markdown-live-preview";
    var label = document.createElement("div");
    label.className = "markdown-preview-label";
    label.textContent = "Markdown preview";
    var body = document.createElement("div");
    body.className = "rich-text markdown-preview-body";
    body.setAttribute("aria-live", "polite");
    wrap.appendChild(label);
    wrap.appendChild(body);
    area.insertAdjacentElement("afterend", wrap);

    var timer = null;
    var sequence = 0;
    function csrfToken() {
      var form = area.form;
      var input = form && form.querySelector('input[name="csrf_token"]');
      return input ? input.value : "";
    }
    function plainFallback(text) {
      body.textContent = text || "Nothing to preview.";
    }
    function update() {
      var text = area.value;
      if (!text.trim()) {
        sequence += 1;
        plainFallback("");
        return;
      }
      var seq = ++sequence;
      var params = new URLSearchParams();
      params.set("text", text);
      params.set("object_type", area.getAttribute("data-markdown-object-type") || "");
      params.set("object_id", area.getAttribute("data-markdown-object-id") || "");
      var token = csrfToken();
      if (token) { params.set("csrf_token", token); }
      fetch("/tm/rich-text-preview", {
        method: "POST",
        credentials: "same-origin",
        headers: {"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
        body: params.toString()
      }).then(function (response) {
        if (!response.ok) { throw new Error("preview failed"); }
        return response.json();
      }).then(function (payload) {
        if (seq !== sequence) { return; }
        body.innerHTML = payload.html || "";
      }).catch(function () {
        if (seq !== sequence) { return; }
        plainFallback(text);
      });
    }
    function schedule() {
      window.clearTimeout(timer);
      timer = window.setTimeout(update, 250);
    }
    area.addEventListener("input", schedule);
    update();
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
})();
