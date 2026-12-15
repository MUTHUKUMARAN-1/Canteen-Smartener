PAGES.inventory = async el => {
  const { today, latest, byId } = await UI.load();
  el.innerHTML = `${UI.head('Food inventory', latest ? 'Stock from ' + UI.day(latest) : 'No service records yet')}
    <div class="filters"><div><label for="q">Search item</label><input id="q" type="search" placeholder="e.g. dosa"></div></div>
    <div class="chips">${['All', 'Breakfast', 'Lunch', 'Snacks'].map((m, i) => `<button class="chip" data-meal="${m}" aria-pressed="${!i}">${m}</button>`).join('')}</div>
    <div class="grid mb" id="cards"></div>
    ${!CONFIG.USE_SAMPLE_DATA ? `<section class="section">
      <div class="grid">
        <form id="csv-form" class="card">
          <h2>Upload service dataset (CSV)</h2>
          <p class="range mb">Columns: service_date, meal_slot, item_id, units_prepared, units_sold, leftover_units, price_band, event_flag, day_type.</p>
          <div class="field"><label for="csv-file">CSV file</label><input id="csv-file" type="file" accept=".csv" required></div>
          <div class="field"><label for="csv-label">Source label</label><input id="csv-label" type="text" value="Canteen Daily Log CSV" maxlength="100"></div>
          <button class="btn">Validate & upload CSV</button>
          <div id="csv-status" class="range" style="margin-top:.75rem" aria-live="polite"></div>
        </form>
        <form id="item-form" class="card">
          <h2>Add or update menu item</h2>
          <div class="field"><label for="m-id">Item ID</label><input id="m-id" type="text" placeholder="e.g. pongal" required></div>
          <div class="field"><label for="m-name">Item name</label><input id="m-name" type="text" placeholder="e.g. Ven Pongal" required></div>
          <div class="filters">
            <div><label for="m-meal">Meal</label><select id="m-meal"><option>Breakfast</option><option>Lunch</option><option>Snacks</option></select></div>
            <div><label for="m-band">Price band</label><select id="m-band"><option value="low">low</option><option value="medium" selected>medium</option><option value="high">high</option></select></div>
          </div>
          <div class="filters">
            <div><label for="m-price">Price (₹)</label><input id="m-price" type="number" min="1" step="1" value="30" required></div>
            <div><label for="m-cost">Unit cost (₹)</label><input id="m-cost" type="number" min="1" step="1" value="14" required></div>
            <div><label for="m-life">Shelf life (h)</label><input id="m-life" type="number" min="0.5" step="0.5" value="3" required></div>
          </div>
          <button class="btn btn-secondary">Save menu item</button>
        </form>
      </div>
      <div id="clean-log" class="card" style="margin-top:1rem"></div>
    </section>` : ''}`;

  let meal = 'All';
  const draw = () => {
    const q = el.querySelector('#q').value.trim().toLowerCase();
    const rows = today.filter(r => (meal === 'All' || byId[r.item_id].meal === meal) && byId[r.item_id].name.toLowerCase().includes(q));
    el.querySelector('#cards').innerHTML = rows.map(r => { const m = byId[r.item_id]; return `
      <article class="card food-card">${UI.img(m)}<div class="body">
        <div class="row"><h3>${UI.esc(m.name)}</h3>${UI.status(r)}</div>
        <small class="range">${UI.esc(m.meal)} · ${UI.money(m.price)} · shelf life ${UI.num(m.shelf_life_hours)} h</small>
        <div class="trio"><div><b>${UI.num(r.units_prepared)}</b><small>Prepared</small></div><div><b>${UI.num(r.units_sold)}</b><small>Sold</small></div><div><b>${UI.num(r.leftover_units)}</b><small>Leftover</small></div></div>
        <div class="meter" title="Share sold"><i style="width:${Math.min(100, r.units_sold / (r.units_prepared || 1) * 100)}%"></i></div>
        ${UI.mismatch(r) ? '<p class="assumptions">⚠ Prepared does not equal sold + leftover + other disposal.</p>' : ''}
        ${r.is_censored ? '<p class="range">Censored stock-out: true demand likely exceeded prepared units.</p>' : ''}
      </div></article>`; }).join('') || '<div class="card empty">No items match.</div>';
  };
  el.querySelector('#q').addEventListener('input', draw);
  el.querySelectorAll('.chip').forEach(b => b.addEventListener('click', () => {
    meal = b.dataset.meal;
    el.querySelectorAll('.chip').forEach(x => x.setAttribute('aria-pressed', x === b));
    draw();
  }));
  draw();

  if (!CONFIG.USE_SAMPLE_DATA) {
    const loadLogs = async () => {
      try {
        const res = await API.cleaningLogs();
        el.querySelector('#clean-log').innerHTML = `<h2>Recent data cleaning & reconciliation logs</h2>
          <p class="range mb">Latest uploads: ${res.uploads.slice(0, 3).map(u => `${UI.esc(u.filename)} (${u.rows_inserted} inserted, ${u.duplicates_removed} dupes, ${u.censored_rows} censored)`).join(' · ')}</p>
          <div class="table-wrap"><table><thead><tr><th>Date</th><th>Item</th><th>Issue</th><th>Action taken</th></tr></thead>
          <tbody>${res.logs.slice(0, 8).map(l => `<tr><td>${UI.esc(l.service_date || '—')}</td><td>${UI.esc(l.item_id || '—')}</td><td><span class="badge">${UI.esc(l.issue_type)}</span></td><td>${UI.esc(l.action_taken)}</td></tr>`).join('')}</tbody></table></div>`;
      } catch (e) { el.querySelector('#clean-log').innerHTML = `<p class="range">${UI.esc(e.message)}</p>`; }
    };
    loadLogs();

    el.querySelector('#csv-form').addEventListener('submit', async e => {
      e.preventDefault();
      const fileInput = el.querySelector('#csv-file');
      const status = el.querySelector('#csv-status');
      if (!fileInput.files.length) return;
      status.textContent = 'Validating and ingesting CSV...';
      try {
        const res = await API.uploadCsv(fileInput.files[0], el.querySelector('#csv-label').value.trim() || 'CSV Upload');
        const s = res.summary;
        status.textContent = `Uploaded ${s.filename}: ${s.rows_inserted} inserted, ${s.rows_updated} updated, ${s.duplicates_removed} duplicates removed, ${s.missing_imputed} missing values imputed, ${s.reconciliation_mismatches} reconciliation mismatches, ${s.censored_rows} censored.`;
        UI.toast('CSV validated and saved to database.');
        loadLogs();
      } catch (err) {
        status.textContent = `Validation error: ${err.message}`;
        UI.toast(err.message);
      }
    });

    el.querySelector('#item-form').addEventListener('submit', async e => {
      e.preventDefault();
      try {
        await API.createMenuItem({
          id: el.querySelector('#m-id').value.trim().toLowerCase(),
          name: el.querySelector('#m-name').value.trim(),
          meal: el.querySelector('#m-meal').value,
          price_band: el.querySelector('#m-band').value,
          price: Number(el.querySelector('#m-price').value),
          unit_cost: Number(el.querySelector('#m-cost').value),
          shelf_life_hours: Number(el.querySelector('#m-life').value),
          image: 'images/idli.svg'
        });
        UI.toast('Menu item saved.');
        PAGES.inventory(el);
      } catch (err) { UI.toast(err.message); }
    });
  }
};
