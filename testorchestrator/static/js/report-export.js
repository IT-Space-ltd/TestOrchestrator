// Report export bridge: POSTs filter state; charts are rendered server-side.
(function () {
  function appendField(form, name, value) {
    var input = document.createElement('input');
    input.type = 'hidden';
    input.name = name;
    input.value = value == null ? '' : value;
    form.appendChild(input);
  }

  function copyFields(source, target) {
    source.querySelectorAll('input, select, textarea').forEach(function (el) {
      if (!el.name || el.disabled) { return; }
      var type = (el.type || '').toLowerCase();
      if (type === 'submit' || type === 'button' || type === 'reset') { return; }
      if ((type === 'checkbox' || type === 'radio') && !el.checked) { return; }
      if (el.tagName === 'SELECT' && el.multiple) {
        Array.prototype.forEach.call(el.selectedOptions, function (opt) {
          appendField(target, el.name, opt.value);
        });
        return;
      }
      appendField(target, el.name, el.value);
    });
  }

  document.addEventListener('click', function (event) {
    var button = event.target.closest('[data-export-pdf],[data-export-docx],[data-export-xlsx]');
    if (!button) { return; }
    event.preventDefault();
    var sourceForm = button.closest('form');
    if (!sourceForm) { return; }
    var oldText = button.textContent;
    button.disabled = true;
    button.textContent = button.hasAttribute('data-export-xlsx') ? 'Preparing XLSX…' : (button.hasAttribute('data-export-docx') ? 'Preparing DOCX…' : 'Preparing PDF…');
    try {
      var form = document.createElement('form');
      form.method = 'post';
      form.action = button.getAttribute('data-export-url');
      form.style.display = 'none';
      appendField(form, 'csrf_token', button.getAttribute('data-csrf'));
      copyFields(sourceForm, form);
      document.body.appendChild(form);
      form.submit();
    } finally {
      window.setTimeout(function () {
        button.disabled = false;
        button.textContent = oldText;
      }, 1000);
    }
  });
}());
