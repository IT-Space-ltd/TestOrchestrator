// Plotly init loader — CSP-safe (no inline JS).
// States: the server renders a loading placeholder inside each figure
// div; this script replaces it with the chart, an honest error, or —
// when Plotly itself failed to load — a visible unavailable message.
function initPlots() {
  document.querySelectorAll('[data-plotly-fig]').forEach(function (el) {
    if (typeof Plotly === 'undefined') {
      el.textContent = 'Chart unavailable: the plotting library did not ' +
        'load — the data table below carries the same values.';
      el.classList.add('chart-error');
      return;
    }
    try {
      var fig = JSON.parse(el.getAttribute('data-plotly-fig'));
      if (!fig.layout) { fig.layout = {}; }
      if (!fig.layout.autosize && !fig.layout.width && el.clientWidth) {
        fig.layout.width = el.clientWidth;
      }
      el.style.minHeight = '300px';
      el.textContent = '';  // clear the loading placeholder
      Plotly.newPlot(el, fig.data, fig.layout,
        {responsive: true, displaylogo: false}).catch(function (err) {
        el.textContent = 'Chart failed to render: ' + err.message +
          ' — the data table below carries the same values.';
        el.classList.add('chart-error');
      });
    } catch (e) {
      el.textContent = 'Chart unavailable: ' + e.message +
        ' — the data table below carries the same values.';
      el.classList.add('chart-error');
    }
  });
}
window.addEventListener('load', initPlots);   // after CSS/fonts settle
window.addEventListener('resize', function () {
  document.querySelectorAll('[data-plotly-fig]').forEach(function (el) {
    if (el.classList.contains('js-plotly-plot')) { Plotly.Plots.resize(el); }
  });
});

// Shared client-side figure builder mirroring charts.py so the live
// poll can update the same Plotly chart without an inline script.
window.TOCharts = {
  palette: {passed:'#2e7d32', failed:'#c62828', error:'#ef6c00',
            skipped:'#757575'},
  base: function(){ return {font:{family:'system-ui,sans-serif',
    size:12}, height:300, margin:{l:46,r:16,t:10,b:46},
    paper_bgcolor:'rgba(0,0,0,0)', plot_bgcolor:'rgba(0,0,0,0)',
    showlegend:true, legend:{orientation:'h', y:-0.28},
    xaxis:{tickangle:0}}; },
  outcomeTrend: function(rows){
    var P=this.palette, days=rows.map(r=>r.day), out=[];
    ['passed','failed','error','skipped'].forEach(function(k){
      if(rows.some(r=>r[k])) out.push({type:'bar',
        name:k.charAt(0).toUpperCase()+k.slice(1),
        x:days, y:rows.map(r=>r[k]||0),
        marker:{color:P[k]}});
    });
    var lay=this.base(); lay.barmode='stack';
    lay.yaxis={title:'Test cases'}; return {data:out, layout:lay};
  }
};
