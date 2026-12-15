PAGES.overview = async el => {
  const { today, records, latest, byId } = await UI.load();
  if (!latest) { el.innerHTML = '<div class="card empty">No service records yet.</div>'; return; }
  const sold = UI.sum(today, r => r.units_sold), prepared = UI.sum(today, r => r.units_prepared);
  const [next, modelInfo] = await Promise.all([
    API.forecast({ date: UI.tomorrow(), meal: 'All', save_history: false }),
    CONFIG.USE_SAMPLE_DATA ? Promise.resolve(null) : API.modelInfo().catch(() => null)
  ]);
  const alerts = today.flatMap(r => {
    const name = UI.esc(byId[r.item_id].name), a = [];
    if (UI.mismatch(r)) a.push(`<li><b>${name}</b>: counts do not reconcile. Check the log.</li>`);
    if (API.soldOut(r)) a.push(`<li><b>${name}</b>: sold out, so true demand was probably higher.</li>`);
    return a;
  });
  const syntheticCount = records.filter(r => r.data_source === 'synthetic_4w').length;
  const spotCount = records.filter(r => r.data_source === 'observed_spot').length;
  const uploadCount = records.filter(r => r.data_source === 'csv_upload').length;

  el.innerHTML = `${UI.head('Canteen overview', 'Latest service day: ' + UI.day(latest))}
    <div class="stats mb">
      ${UI.stat('Units prepared', UI.num(prepared))}
      ${UI.stat('Units sold', UI.num(sold), `${UI.num(sold / (prepared || 1) * 100)}% of prepared`)}
      ${UI.stat('Leftover units', UI.num(UI.sum(today, r => r.leftover_units)))}
      ${UI.stat('Waste cost', UI.money(UI.wasteCost(today, byId)), 'Leftover × unit cost')}
    </div>
    <div class="grid mb">
      <div class="card"><h2>Next demand</h2><p class="range">Forecast units for ${UI.day(UI.tomorrow())}</p>
        ${UI.bars(next.filter(f => byId[f.item_id]).map(f => [byId[f.item_id].name, f.forecast]), UI.num)}
        <a class="more" href="#/forecast">Open forecast</a></div>
      <div class="card"><h2>Food waste</h2><p class="range">Cost of leftovers, last 6 service days</p>
        ${UI.bars([...new Set(records.map(r => r.service_date))].sort().slice(-6).map(d => [UI.day(d), UI.wasteCost(records.filter(r => r.service_date === d), byId)]), UI.money, true)}
        <a class="more" href="#/waste">Open analytics</a></div>
    </div>
    <div class="card mb"><h2>Needs attention</h2>${alerts.length ? `<ul>${alerts.join('')}</ul>` : '<p>Nothing to check.</p>'}</div>
    ${modelInfo ? `<section class="card">
      <h2>ML model, dataset sources & reports</h2>
      <p class="range">Active model: <b>${UI.esc(modelInfo.active.model_name)}</b> (${UI.esc(modelInfo.active.version_tag)}) · Test MAE ${modelInfo.active.metrics.test.mae} vs Baseline ${modelInfo.active.metrics.baseline_test.mae} · Sources: ${syntheticCount} synthetic_4w, ${spotCount} observed_spot${uploadCount ? `, ${uploadCount} csv_upload` : ''}</p>
      <div class="actions mb">
        <button class="btn" id="gen-rep">Generate reports & PDFs</button>
        <a class="btn btn-secondary" href="${API.reportDownloadUrl('SRS.pdf')}" target="_blank" rel="noopener">Download SRS.pdf</a>
        <a class="btn btn-secondary" href="${API.reportDownloadUrl('final_report.pdf')}" target="_blank" rel="noopener">Download Final Report PDF</a>
        <a class="btn btn-secondary" href="${API.reportDownloadUrl('reconciled_item_ledger.csv')}" target="_blank" rel="noopener">Ledger CSV</a>
        <button class="btn btn-secondary" id="retrain">Retrain ML model</button>
        <button class="btn btn-secondary" id="run-at">Run AT-01 / AT-02 / AT-03</button>
      </div>
      <div id="rep-out" class="range" aria-live="polite"></div>
    </section>` : ''}`;

  if (modelInfo) {
    const out = el.querySelector('#rep-out');
    el.querySelector('#gen-rep').onclick = async e => {
      e.target.disabled = true;
      out.textContent = 'Generating EDA plots, ledger, acceptance evidence, SRS.pdf and final_report.pdf...';
      try {
        const res = await API.generateReports();
        out.innerHTML = `Generated: ${Object.values(res.files).map(f => `<a href="${API.reportDownloadUrl(f)}" target="_blank" rel="noopener">${UI.esc(f)}</a>`).join(' · ')}`;
        UI.toast('Reports and PDFs generated.');
      } catch (err) { out.textContent = err.message; UI.toast(err.message); }
      finally { e.target.disabled = false; }
    };
    el.querySelector('#retrain').onclick = async e => {
      e.target.disabled = true;
      out.textContent = 'Training and evaluating Baseline, Ridge, Random Forest, and Gradient Boosting...';
      try {
        const res = await API.trainModel();
        out.textContent = `Trained ${res.model_name} (${res.version_tag}) — Test MAE ${res.metrics.test.mae}, Test RMSE ${res.metrics.test.rmse}.`;
        UI.toast('Model retrained and saved.');
      } catch (err) { out.textContent = err.message; UI.toast(err.message); }
      finally { e.target.disabled = false; }
    };
    el.querySelector('#run-at').onclick = async e => {
      e.target.disabled = true;
      out.textContent = 'Running mandatory acceptance tests AT-01, AT-02, AT-03...';
      try {
        const a = await API.acceptanceTests();
        out.innerHTML = `<ul>
          <li><b>AT-01 (Stock-out censoring)</b>: ${a['AT-01'].passed ? 'PASS' : 'FAIL'} — ${a['AT-01'].censored_rows_detected} censored rows; adjusted mean ${a['AT-01'].censor_adjusted_mean_pred} vs naive ${a['AT-01'].naive_model_mean_pred}</li>
          <li><b>AT-02 (Event cancellation)</b>: ${a['AT-02'].passed ? 'PASS' : 'FAIL'} — Event prep ${a['AT-02'].total_recommended_with_event} vs cancelled ${a['AT-02'].total_recommended_event_cancelled}</li>
          <li><b>AT-03 (Penalty change)</b>: ${a['AT-03'].passed ? 'PASS' : 'FAIL'} — Biryani qty ${a['AT-03'].penalty_0_5x.quantity} (0.5×) → ${a['AT-03'].penalty_3_5x.quantity} (3.5×)</li>
        </ul>`;
      } catch (err) { out.textContent = err.message; }
      finally { e.target.disabled = false; }
    };
  }
};
