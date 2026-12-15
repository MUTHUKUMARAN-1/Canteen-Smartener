PAGES.planner = async el => {
  const menu = await API.menu();
  const byId = Object.fromEntries(menu.map(m => [m.id, m]));
  el.innerHTML = `${UI.head('Preparation planner', 'The kitchen list for one service day. Manager changes are applied automatically.')}
    <div class="filters">
      <div><label for="date">Service date</label><input id="date" type="date" value="${UI.tomorrow()}"></div>
      <div><label for="penalty">Shortage penalty</label><select id="penalty"><option value="0.5">0.5× (Low)</option><option value="1" selected>1.0× (Balanced)</option><option value="2">2.0× (High)</option><option value="3.5">3.5× (Strict)</option></select></div>
      <div><label class="check"><input id="event" type="checkbox"> Campus event planned</label></div>
      <button class="btn btn-secondary" id="print">Print list</button>
    </div>
    <div id="out"></div>`;
  const run = async () => {
    const date = el.querySelector('#date').value, out = el.querySelector('#out');
    if (!date) return;
    out.innerHTML = '<div class="card empty">Calculating optimized kitchen plan...</div>';
    try {
      const [rows, saved] = await Promise.all([
        API.forecast({ date, meal: 'All', event: el.querySelector('#event').checked, penalty: Number(el.querySelector('#penalty').value) }),
        API.overrides(date)
      ]);
      const plan = rows.filter(f => byId[f.item_id]).map(f => ({ ...f, final: saved[f.item_id]?.quantity ?? f.recommended, changed: f.item_id in saved }));
      out.innerHTML = `<div class="stats mb">${UI.stat('Items', plan.length)}${UI.stat('Units to prepare', UI.num(UI.sum(plan, p => p.final)))}
          ${UI.stat('Ingredient cost', UI.money(UI.sum(plan, p => p.final * byId[p.item_id].unit_cost)))}${UI.stat('Manager changes', plan.filter(p => p.changed).length)}</div>
        ${['Breakfast', 'Lunch', 'Snacks'].map(meal => `<h2>${meal}</h2><div class="table-wrap mb"><table>
          <thead><tr><th>Item</th><th>Prepare</th><th>Likely demand</th><th>Shelf life & batches</th><th>Est. waste / lost</th><th>Source</th></tr></thead>
          <tbody>${plan.filter(p => byId[p.item_id].meal === meal).map(p => `<tr><td>${UI.thumb(byId[p.item_id])}</td><td><b>${UI.num(p.final)}</b></td>
            <td>${UI.num(p.lower)}–${UI.num(p.upper)}</td><td>${UI.num(byId[p.item_id].shelf_life_hours)} h (${p.shelf_life_batches || 1}× ≤ ${UI.num(p.max_batch_units || p.final)})</td>
            <td>${UI.money(p.estimated_waste_cost || 0)} / ${UI.money(p.estimated_lost_cost || 0)}</td>
            <td><span class="badge${p.changed ? ' badge-low' : ''}">${p.changed ? 'Manager' : 'Forecast'}</span></td></tr>`).join('')}</tbody></table></div>`).join('')}
        <p class="assumptions">Cook in batches that fit each item's shelf life (NFR-01). Expected waste and lost-sales costs assume unit cost and (price − unit cost) × penalty (NFR-02). This planner does not judge food safety.</p>`;
    } catch (e) { out.innerHTML = `<div class="card empty">${UI.esc(e.message)}</div>`; }
  };
  el.querySelectorAll('#date, #event, #penalty').forEach(i => i.addEventListener('change', run));
  el.querySelector('#print').addEventListener('click', () => window.print());
  await run();
};
