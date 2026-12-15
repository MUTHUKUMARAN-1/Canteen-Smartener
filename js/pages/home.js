PAGES.home = async el => {
  const { menu, today, latest, byId } = await UI.load();
  const top = [...today].sort((a, b) => b.units_sold - a.units_sold).slice(0, 4);
  const quick = [['forecast', '📈', 'Forecast demand', 'See what the next service needs'], ['planner', '🍳', 'Plan preparation', 'Quantities for the kitchen'],
    ['inventory', '🧺', 'Check inventory', 'Prepared, sold and leftover'], ['override', '✏️', 'Adjust quantities', 'Manager override']];
  el.innerHTML = `
    <section class="hero">
      <div>
        <h1>Cook what gets eaten. Waste less every day.</h1>
        <p>Plan each menu item with demand forecasts, clear preparation quantities and your own judgement.</p>
        <div class="actions"><a class="btn" href="#/planner">Plan next service</a><a class="btn btn-secondary" href="#/overview">View today's overview</a></div>
      </div>
      <div class="hero-art">${menu.slice(0, 4).map(m => UI.img(m, false)).join('')}</div>
    </section>
    <section class="section">
      <div class="section-head"><h2>Popular items</h2><a href="#/inventory">View all</a></div>
      <div class="grid">${top.map(r => { const m = byId[r.item_id]; return `
        <article class="card food-card">${UI.img(m)}<div class="body">
          <h3>${UI.esc(m.name)}</h3>
          <div class="row"><b>${UI.money(m.price)}</b>${UI.status(r)}</div>
          <small class="range">${UI.num(r.units_sold)} sold on ${UI.day(latest)}</small>
        </div></article>`; }).join('')}</div>
    </section>
    <section class="section">
      <h2>Quick actions</h2>
      <div class="grid">${quick.map(([to, icon, title, text]) => `<a class="card quick" href="#/${to}"><span aria-hidden="true">${icon}</span><h3>${title}</h3><p>${text}</p></a>`).join('')}</div>
    </section>`;
};
