PAGES.forecast = async el => {
  const menu = await API.menu();
  el.innerHTML = `${UI.head('Demand forecast', 'Pick a date and meal to see expected demand for each item.')}
    <form class="card filters">
      <div><label for="date">Service date</label><input id="date" type="date" required value="${UI.tomorrow()}"></div>
      <div><label for="meal">Meal</label><select id="meal"><option>Breakfast</option><option selected>Lunch</option><option>Snacks</option><option>All</option></select></div>
      <div><label class="check"><input id="event" type="checkbox"> Campus event planned</label></div>
      <button class="btn">Predict demand</button>
    </form>
    <div id="out" aria-live="polite"></div>`;
  const run = async () => {
    const out = el.querySelector('#out');
    out.innerHTML = '<div class="card empty">Running ML demand forecast...</div>';
    try {
      const [rows, events, modelInfo] = await Promise.all([
        API.forecast({ date: el.querySelector('#date').value, meal: el.querySelector('#meal').value, event: el.querySelector('#event').checked }),
        CONFIG.USE_SAMPLE_DATA ? Promise.resolve([]) : API.events().catch(() => []),
        CONFIG.USE_SAMPLE_DATA ? Promise.resolve(null) : API.modelInfo().catch(() => null)
      ]);
      const byId = Object.fromEntries(menu.map(m => [m.id, m]));
      const known = rows.filter(f => byId[f.item_id]);
      out.innerHTML = known.length ? `<div class="grid mb">${known.map(f => { const m = byId[f.item_id]; return `
          <article class="card food-card">${UI.img(m)}<div class="body"><h3>${UI.esc(m.name)}</h3>
            <div class="stat-value">${UI.num(f.forecast)}</div><div class="range">expected · likely range ${UI.num(f.lower)}–${UI.num(f.upper)}</div>
            <p>Prepare <b>${UI.num(f.recommended)}</b> · <small class="range">hist avg ${UI.num(f.historical_avg)} · stock-out risk ${Math.round((f.stockout_risk || 0) * 100)}%</small></p>
            ${f.censoring_note ? `<small class="range">${UI.esc(f.censoring_note)}</small>` : ''}</div></article>`; }).join('')}</div>
        <div class="card mb"><h2>Recommended preparation</h2>${UI.bars(known.map(f => [byId[f.item_id].name, f.recommended]), UI.num)}</div>
        ${modelInfo ? `<div class="grid">
          <div class="card"><h2>Model performance (${UI.esc(modelInfo.active.version_tag)})</h2>
            <div class="table-wrap"><table><thead><tr><th>Model</th><th>Val MAE</th><th>Test MAE</th><th>Test RMSE</th></tr></thead>
            <tbody>${modelInfo.active.metrics.candidates.map(c => `<tr><td>${UI.esc(c.candidate_name)}</td><td>${c.val.mae.toFixed(2)}</td><td>${c.test.mae.toFixed(2)}</td><td>${c.test.rmse.toFixed(2)}</td></tr>`).join('')}</tbody></table></div>
          </div>
          <div class="card"><h2>Planned campus events (AT-02)</h2>
            <div class="table-wrap"><table><thead><tr><th>Date</th><th>Event</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>${events.map(ev => `<tr><td>${UI.esc(ev.service_date)}</td><td>${UI.esc(ev.event_name)}</td><td><span class="badge${ev.is_cancelled ? ' badge-out' : ''}">${ev.is_cancelled ? 'Cancelled' : 'Active'}</span></td>
              <td><button type="button" class="btn btn-secondary ev-toggle" data-date="${UI.esc(ev.service_date)}">${ev.is_cancelled ? 'Restore' : 'Cancel'}</button></td></tr>`).join('')}</tbody></table></div>
          </div>
        </div>` : ''}`
        : '<div class="card empty">No forecast for this selection.</div>';

      out.querySelectorAll('.ev-toggle').forEach(btn => btn.addEventListener('click', async () => {
        try {
          const t = await API.toggleEvent(btn.dataset.date);
          UI.toast(`${t.event_name}: ${t.is_cancelled ? 'Cancelled' : 'Active'}`);
          if (el.querySelector('#date').value === t.service_date) {
            el.querySelector('#event').checked = !t.is_cancelled;
          }
          await run();
        } catch (err) { UI.toast(err.message); }
      }));
    } catch (e) { out.innerHTML = `<div class="card empty">${UI.esc(e.message)}</div>`; }
  };
  el.querySelector('form').addEventListener('submit', e => { e.preventDefault(); run(); });
  await run();
};
