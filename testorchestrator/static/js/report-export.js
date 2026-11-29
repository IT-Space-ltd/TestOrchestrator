// Report export bridge: browser-rendered Plotly PNGs + POSTed filter state.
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

  document.addEventListener('click', async function (event) {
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
      if (typeof Plotly !== 'undefined') {
        var plots = Array.prototype.slice.call(
          document.querySelectorAll('[data-plotly-fig].js-plotly-plot'));
        for (var i = 0; i < plots.length && i < 8; i += 1) {
          try {
            var png = await Plotly.toImage(plots[i], {
              format: 'png', width: 1200, height: 675, scale: 2
            });
            var chartKey = plots[i].getAttribute('data-chart-key') || String(i);
            appendField(form, 'chart_png__' + chartKey, png);
          } catch (chartError) {
            // A chart rendering failure must not block data export; the PDF
            // discloses how many chart images were actually embedded.
          }
        }
      }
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
