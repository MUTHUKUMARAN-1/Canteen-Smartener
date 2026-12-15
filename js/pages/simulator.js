PAGES.simulator = async el => {
  const menu = await API.menu();
  const byId = Object.fromEntries(menu.map(m => [m.id, m]));
  el.innerHTML = `${UI.head('Scenario simulator', 'Compare three preparation policies before you decide.')}
    <div class="split">
      <form class="card">
        <div class="field"><label for="item">Food item</label><select id="item">${menu.map(m => `<option value="${UI.esc(m.id)}">${UI.esc(m.name)}</option>`).join('')}</select></div>
        <div class="field"><label for="date">Service date</label><input id="date" type="date" value="${UI.tomorrow()}"></div>
        <div class="field"><label for="penalty">Shortage penalty: <output id="pv">1.0</output>×</label><input id="penalty" type="range" min="0.5" max="5" step="0.5" value="1"></div>
        <div class="field"><label for="demand_mult">Demand change: <output id="dv">1.00</output>×</label><input id="demand_mult" type="range" min="0.7" max="1.5" step="0.05" value="1"></div>
        <div class="field"><label for="waste_mult">Waste cost multiplier: <output id="wv">1.0</output>×</label><input id="waste_mult" type="range" min="0.5" max="2" step="0.25" value="1"></div>
        <div class="field"><label for="shelf">Perishability / shelf life (h)</label><input id="shelf" type="number" min="0.5" max="12" step="0.5" value="${menu[0]?.shelf_life_hours ?? 4}"></div>
        <label class="check"><input id="event" type="checkbox"> Campus event planned</label>
      </form>
      <div id="out" aria-live="polite"></div>
    </div>`;
  let seq = 0;
  const $ = s => el.querySelector(s);
  $('#item').addEventListener('change', () => {
    const m = byId[$('#item').value];
    if (m) $('#shelf').value = m.shelf_life_hours;
  });

  const run = async () => {
    const mine = ++seq;
    $('#pv').textContent = Number($('#penalty').value).toFixed(1);
    $('#dv').textContent = Number($('#demand_mult').value).toFixed(2);
    $('#wv').textContent = Number($('#waste_mult').value).toFixed(2);
    if (!$('#date').value) return;
    try {
      const res = await API.simulate({
        item_id: $('#item').value,
        date: $('#date').value,
        event: $('#event').checked,
        penalty: +$('#penalty').value,
        demand_multiplier: +$('#demand_mult').value,
        waste_multiplier: +$('#waste_mult').value,
        perishability_hours: +$('#shelf').value || null
      });
      if (mine !== seq) return;
      const total = r => r.waste_cost + r.lost_cost, best = Math.min(...res.map(total));
      $('#out').innerHTML = `<div class="grid mb">${res.map(r => `
          <div class="card${total(r) === best ? ' pick' : ''}"><h3>${UI.esc(r.policy)}</h3>
            ${total(r) === best ? '<span class="badge badge-low">Lowest total cost</span>' : ''}
            <div class="stat-value">${UI.num(r.quantity)}</div><div class="range">units to prepare</div>
            <p>Waste: ${UI.num(r.waste_units)} units · <b>${UI.money(r.waste_cost)}</b><br>Lost sales: ${UI.num(r.lost_units)} units · <b>${UI.money(r.lost_cost)}</b></p>
            <p>Total <b>${UI.money(total(r))}</b></p>
            ${r.batch_note ? `<small class="range">${UI.esc(r.batch_note)}</small>` : ''}</div>`).join('')}</div>
        <div class="card mb"><h2>Total cost per service day</h2>${UI.bars(res.map(r => [r.policy, total(r)]), UI.money)}</div>
        <p class="assumptions">Average per service day${res[0]?.days ? ` over ${UI.num(res[0].days)} past days` : ''}. Waste is valued at unit cost × waste multiplier. Lost sales are valued at (price − unit cost) × penalty. Sold-out demand and event uplift are ML-adjusted estimates.</p>`;
    } catch (e) { $('#out').innerHTML = `<div class="card empty">${UI.esc(e.message)}</div>`; }
  };
  el.querySelector('form').addEventListener('input', run);
  el.querySelector('form').addEventListener('submit', e => e.preventDefault());
  await run();
};
