PAGES.override = async el => {
  const [{ menu, all, closed }, cfg] = await Promise.all([
    UI.load(),
    CONFIG.USE_SAMPLE_DATA ? Promise.resolve(null) : API.settings().catch(() => null)
  ]);
  el.innerHTML = `${UI.head('Manager controls', 'Change the recommended quantities and keep a reason for each change.')}
    <div class="filters"><div><label for="date">Service date</label><input id="date" type="date" value="${UI.tomorrow()}"></div></div>
    <form id="ov"></form>
    <section class="section"><h2>Unusual closure days</h2><p class="range">Ticked days are left out of forecasts and analytics.</p>
      <form id="closures" class="card">
        <div class="grid">${[...new Set(all.map(r => r.service_date))].sort().reverse().slice(0, 12).map(d => `<label class="check"><input type="checkbox" value="${UI.esc(d)}"${closed.includes(d) ? ' checked' : ''}> ${UI.day(d)}</label>`).join('')}</div>
        <button class="btn btn-secondary">Save closure days</button>
      </form></section>
    ${!CONFIG.USE_SAMPLE_DATA ? `<section class="section">
      <h2>Override history & cost implications</h2>
      <div id="ov-history" class="card mb"></div>
      ${cfg ? `<form id="settings-form" class="card">
        <h2>Operational settings</h2>
        <div class="filters">
          <div><label for="s-pen">Default shortage penalty (×)</label><input id="s-pen" type="number" min="0.25" max="10" step="0.25" value="${cfg.shortage_penalty}"></div>
          <div><label for="s-cen">Censoring floor uplift (0.12 = +12%)</label><input id="s-cen" type="number" min="0" max="0.5" step="0.02" value="${cfg.censor_uplift}"></div>
          <div><label for="s-waste">Waste multiplier (×)</label><input id="s-waste" type="number" min="0.5" max="3" step="0.1" value="${cfg.waste_multiplier}"></div>
          <div><label for="s-mod">Model preference</label><select id="s-mod">
            ${['auto', 'Linear Regression (Ridge)', 'Random Forest Regressor', 'Gradient Boosting Regressor'].map(m => `<option value="${UI.esc(m)}"${cfg.active_model_preference === m ? ' selected' : ''}>${UI.esc(m)}</option>`).join('')}
          </select></div>
        </div>
        <button class="btn btn-secondary">Save settings</button>
      </form>` : ''}
    </section>` : ''}`;

  const $ = s => el.querySelector(s);
  let seq = 0, date;

  const loadHistory = async () => {
    if (CONFIG.USE_SAMPLE_DATA) return;
    try {
      const hist = await API.overridesHistory();
      $('#ov-history').innerHTML = hist.length
        ? `<div class="table-wrap"><table><thead><tr><th>Date</th><th>Item</th><th>ML Rec.</th><th>Manager Qty</th><th>Delta</th><th>Est. Cost Impact</th><th>Reason</th></tr></thead>
            <tbody>${hist.slice(0, 12).map(h => `<tr><td>${UI.esc(h.service_date)}</td><td>${UI.esc(h.item_name)}</td><td>${UI.num(h.original)}</td><td><b>${UI.num(h.quantity)}</b></td>
              <td><span class="badge badge-low">${h.delta > 0 ? '+' : ''}${h.delta}</span></td><td>${h.estimated_cost_delta >= 0 ? '+' : ''}${UI.money(h.estimated_cost_delta)}</td><td>${UI.esc(h.reason || '—')}</td></tr>`).join('')}</tbody></table></div>`
        : '<p class="range">No manager overrides recorded yet. Original ML recommendations remain untouched.</p>';
    } catch (err) { $('#ov-history').innerHTML = `<p class="range">${UI.esc(err.message)}</p>`; }
  };

  const draw = async () => {
    const mine = ++seq, chosen = $('#date').value;
    if (!chosen) return;
    const [rows, saved] = await Promise.all([API.forecast({ date: chosen, meal: 'All', save_history: false }), API.overrides(chosen)]);
    if (mine !== seq) return;
    date = chosen;
    $('#ov').innerHTML = `<div class="table-wrap mb"><table>
        <thead><tr><th>Item</th><th>Recommended</th><th>Your quantity</th><th>Change</th><th>Reason</th></tr></thead>
        <tbody>${rows.map(f => { const m = menu.find(x => x.id === f.item_id); if (!m) return ''; const s = saved[f.item_id]; return `
          <tr data-id="${UI.esc(m.id)}" data-rec="${Number(f.recommended)}"><td>${UI.thumb(m)}</td><td data-label="Recommended">${UI.num(f.recommended)}</td>
          <td data-label="Your quantity"><input type="number" min="0" step="1" required value="${Number(s?.quantity ?? f.recommended)}" aria-label="Quantity for ${UI.esc(m.name)}"></td>
          <td class="diff" data-label="Change"></td><td data-label="Reason"><input type="text" maxlength="120" value="${UI.esc(s?.reason)}" placeholder="Optional" aria-label="Reason for ${UI.esc(m.name)}"></td></tr>`; }).join('')}</tbody></table></div>
      <div class="actions"><button class="btn">Save adjustments</button><button type="button" class="btn btn-secondary" id="reset">Reset to recommended</button></div>`;
    diffs();
    $('#reset').onclick = () => {
      el.querySelectorAll('tr[data-id]').forEach(tr => { tr.querySelector('input').value = tr.dataset.rec; tr.querySelector('[type=text]').value = ''; });
      diffs(); UI.toast('Reset. Press Save to keep it.');
    };
  };
  const diffs = () => el.querySelectorAll('tr[data-id]').forEach(tr => {
    const d = Number(tr.querySelector('input').value) - Number(tr.dataset.rec);
    tr.querySelector('.diff').innerHTML = d ? `<span class="badge badge-low">${d > 0 ? '+' : ''}${d}</span>` : '—';
  });
  $('#ov').addEventListener('input', diffs);
  $('#ov').addEventListener('submit', async e => {
    e.preventDefault();
    const items = {};
    el.querySelectorAll('tr[data-id]').forEach(tr => {
      const quantity = Number(tr.querySelector('input').value), reason = tr.querySelector('[type=text]').value.trim();
      if (quantity !== Number(tr.dataset.rec) || reason) items[tr.dataset.id] = { quantity, reason, original: Number(tr.dataset.rec) };
    });
    try { await API.saveOverrides(date, items); UI.toast(`Saved ${Object.keys(items).length} change(s).`); await loadHistory(); }
    catch (err) { UI.toast(err.message); }
  });
  $('#closures').addEventListener('submit', async e => {
    e.preventDefault();
    const boxes = [...el.querySelectorAll('#closures input')];
    const shown = boxes.map(b => b.value);
    try {
      await API.saveClosures([...closed.filter(d => !shown.includes(d)), ...boxes.filter(b => b.checked).map(b => b.value)]);
      UI.toast('Closure days saved.'); await draw();
    } catch (err) { UI.toast(err.message); }
  });
  if ($('#settings-form')) {
    $('#settings-form').addEventListener('submit', async e => {
      e.preventDefault();
      try {
        await API.saveSettings({
          shortage_penalty: Number($('#s-pen').value),
          censor_uplift: Number($('#s-cen').value),
          waste_multiplier: Number($('#s-waste').value),
          active_model_preference: $('#s-mod').value
        });
        UI.toast('Settings saved.');
        await draw();
      } catch (err) { UI.toast(err.message); }
    });
  }
  $('#date').addEventListener('change', () => draw().catch(e => UI.toast(e.message)));
  await Promise.all([draw(), loadHistory()]);
};
