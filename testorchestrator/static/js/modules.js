// Module toggle confirmation (SET-02): every state change is confirmed
// with a dialog stating the consequences. Switching a module OFF never
// deletes data; switching Test Orchestrator off additionally requires
// the active-execution consequence choice (OFF-08).
(function () {
  var pendingForm = null;
  var pendingTrigger = null;
  var dialog = document.getElementById('module-confirm-dialog');
  var text = document.getElementById('module-confirm-text');
  var toWarning = document.getElementById('module-to-warning');
  var confirmForm = document.getElementById('module-confirm-form');
  if (!dialog || !confirmForm) return;
  var reasonInput = confirmForm.querySelector('input[name="reason"]');

  function close() {
    dialog.hidden = true;
    pendingForm = null;
    confirmForm.reset();
    if (pendingTrigger) pendingTrigger.focus();
    pendingTrigger = null;
  }

  function setHidden(form, name, value) {
    var input = form.querySelector('input[type="hidden"][name="' + name + '"]');
    if (!input) {
      input = document.createElement('input');
      input.type = 'hidden';
      input.name = name;
      form.appendChild(input);
    }
    input.value = value;
  }

  document.querySelectorAll('form.module-toggle-form').forEach(function (form) {
    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      pendingForm = form;
      pendingTrigger = ev.submitter || document.activeElement;
      confirmForm.reset();
      var name = form.getAttribute('data-module-name');
      var enable = form.getAttribute('data-enable') === '1';
      if (enable) {
        text.textContent = 'Switching ' + name + ' on makes its workspace, ' +
          'navigation, API and reports available. Existing data is unchanged.';
        toWarning.hidden = true;
      } else {
        text.textContent = 'Switching ' + name + ' off hides its workspace, ' +
          'navigation, API and reports and pauses its background work. ' +
          'No data is deleted — switching it back on restores everything ' +
          'exactly as it was.';
        toWarning.hidden = form.getAttribute('data-module-id') !== 'to';
      }
      dialog.hidden = false;
      (reasonInput || document.getElementById('module-confirm-ok')).focus();
    });
  });

  document.getElementById('module-confirm-cancel').addEventListener('click', close);
  dialog.addEventListener('click', function (ev) {
    if (ev.target === dialog) close();
  });
  document.addEventListener('keydown', function (ev) {
    if (dialog.hidden) return;
    if (ev.key === 'Escape') {
      close();
      return;
    }
    if (ev.key !== 'Tab') return;
    var focusable = Array.prototype.slice.call(dialog.querySelectorAll(
      'input:not([type="hidden"]), select, textarea, button, [tabindex]'
    )).filter(function (node) {
      return !node.disabled && node.offsetParent !== null && node.tabIndex !== -1;
    });
    if (!focusable.length) return;
    var first = focusable[0];
    var last = focusable[focusable.length - 1];
    if (ev.shiftKey && document.activeElement === first) {
      ev.preventDefault();
      last.focus();
    } else if (!ev.shiftKey && document.activeElement === last) {
      ev.preventDefault();
      first.focus();
    }
  });

  confirmForm.addEventListener('submit', function (ev) {
    ev.preventDefault();
    if (!pendingForm) return;
    setHidden(pendingForm, 'reason', reasonInput ? reasonInput.value : '');
    var choice = confirmForm.querySelector('input[name="module_active_runs"]:checked');
    if (choice && !toWarning.hidden) {
      setHidden(pendingForm, 'active_runs', choice.value);
    }
    var form = pendingForm;
    close();
    form.submit();
  });
})();
