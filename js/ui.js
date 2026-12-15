window.PAGES = {};
window.UI = (() => {
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = v => Math.round(Number(v) || 0).toLocaleString('en-IN');
  const money = v => '₹' + num(v);
  const sum = (rows, f) => rows.reduce((a, r) => a + f(r), 0);
  const day = d => new Date(d + 'T00:00:00Z').toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' });
  const tomorrow = () => { const d = new Date(Date.now() + 864e5); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };
  const head = (title, sub) => `<div class="page-head"><h1>${title}</h1><p>${sub}</p></div>`;
  const stat = (label, value, note = '') => `<div class="card"><div class="stat-label">${label}</div><div class="stat-value">${value}</div><small class="range">${note}</small></div>`;
  const img = (m, lazy = true) => `<img src="${esc(m.image || 'images/idli.svg')}" alt="${esc(m.name)}" width="400" height="300"${lazy ? ' loading="lazy"' : ''}>`;
  const thumb = m => `<span class="thumb">${img(m)}<b>${esc(m.name)}</b></span>`;
  const bars = (rows, fmt, alt) => {
    const max = Math.max(1, ...rows.map(r => r[1]));
    return rows.map(([label, v]) => `<div class="bar-row${alt ? ' alt' : ''}"><span>${esc(label)}</span><div class="meter"><i style="width:${v / max * 100}%"></i></div><b>${fmt(v)}</b></div>`).join('');
  };
  const status = r => {
    const left = r.units_prepared - r.units_sold - (r.other_disposal || 0);
    if (left <= 0) return '<span class="badge badge-out">Sold out</span>';
    if (left <= r.units_prepared * .1) return '<span class="badge badge-low">Low stock</span>';
    return '<span class="badge">Available</span>';
  };
  const mismatch = r => r.units_prepared !== r.units_sold + r.leftover_units + (r.other_disposal || 0);

  // menu + records + figures for the latest service day
  async function load() {
    const [menu, records, closed] = await Promise.all([API.menu(), API.records(), API.closures()]);
    const open = records.filter(r => !closed.includes(r.service_date));
    const latest = open.map(r => r.service_date).sort().pop();
    const today = open.filter(r => r.service_date === latest);
    const byId = Object.fromEntries(menu.map(m => [m.id, m]));
    const known = open.filter(r => byId[r.item_id]);
    return { menu, records: known, today: today.filter(r => byId[r.item_id]), latest, byId, closed, all: records };
  }
  const wasteCost = (rows, byId) => sum(rows, r => r.leftover_units * byId[r.item_id].unit_cost);

  let timer;
  function toast(text) {
    const t = document.getElementById('toast');
    t.textContent = text; t.classList.add('show');
    clearTimeout(timer); timer = setTimeout(() => t.classList.remove('show'), 3000);
  }
  return { esc, num, money, sum, day, tomorrow, head, stat, img, thumb, bars, status, mismatch, load, wasteCost, toast };
})();
