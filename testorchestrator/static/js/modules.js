// Module toggle confirmation (SET-02): every state change is confirmed
// with a dialog stating the consequences. Switching a module OFF never
// deletes data; switching Test Orchestrator off additionally requires
// the active-execution consequence choice (OFF-08).
(function () {
  var pendingForm = null;
  var dialog = document.getElementById('module-confirm-dialog');
  var text = document.getElementById('module-confirm-text');
  var toWarning = document.getElementById('module-to-warning');
  if (!dialog) return;

  function close() { dialog.hidden = true; pendingForm = null; }

  document.querySelectorAll('form.module-toggle-form').forEach(function (form) {
    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      pendingForm = form;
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
      document.getElementById('module-confirm-ok').focus();
    });
  });

  document.getElementById('module-confirm-cancel').addEventListener('click', close);
  dialog.addEventListener('click', function (ev) {
    if (ev.target === dialog) close();
  });
  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && !dialog.hidden) close();
  });

  document.getElementById('module-confirm-ok').addEventListener('click', function () {
    if (!pendingForm) return;
    var choice = document.querySelector('input[name="module_active_runs"]:checked');
    if (choice && !toWarning.hidden) {
      var input = document.createElement('input');
      input.type = 'hidden';
      input.name = 'active_runs';
      input.value = choice.value;
      pendingForm.appendChild(input);
    }
    var form = pendingForm;
    close();
    form.submit();
  });
})();
