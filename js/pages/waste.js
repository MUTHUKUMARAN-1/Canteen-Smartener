PAGES.waste = async el => {
  const [{ menu, records, byId }, polEval, eda] = await Promise.all([
    UI.load(),
    CONFIG.USE_SAMPLE_DATA ? Promise.resolve(null) : API.policiesEvaluate(1.0).catch(() => null),
    CONFIG.USE_SAMPLE_DATA ? Promise.resolve(null) : API.eda().catch(() => null)
  ]);
  const dates = [...new Set(records.map(r => r.service_date))].sort();
  if (!dates.length) { el.innerHTML = '<div class="card empty">No service records yet.</div>'; return; }
  const lost = r => API.soldOut(r) ? r.units_sold * .12 * (byId[r.item_id].price - byId[r.item_id].unit_cost) : 0;
  const daily = dates.map(d => UI.wasteCost(records.filter(r => r.service_date === d), byId));
  const max = Math.max(1, ...daily), x = i => 45 + i * 640 / Math.max(1, dates.length - 1), y = v => 180 - v / max * 160;
  const per = f => menu.map(m => [m.name, f(records.filter(r => r.item_id === m.id))]).sort((a, b) => b[1] - a[1]);

  el.innerHTML = `${UI.head('Waste analytics', `${UI.day(dates[0])} to ${UI.day(dates.at(-1))} · ${dates.length} service days`)}
    <div class="stats mb">
      ${UI.stat('Leftover units', UI.num(UI.sum(records, r => r.leftover_units)))}
      ${UI.stat('Waste cost', UI.money(UI.sum(daily, v => v)))}
      ${UI.stat('Estimated lost margin', UI.money(UI.sum(records, lost)), 'From sold-out records')}
      ${UI.stat('Sold-out records', UI.num(records.filter(API.soldOut).length))}
    </div>
    <div class="card mb"><h2>Daily waste cost</h2>
      <svg class="trend" viewBox="0 0 700 205" role="img" aria-label="Daily waste cost trend, peak ${UI.money(max)}">
        ${[0, .5, 1].map(f => `<line x1="45" x2="685" y1="${y(max * f)}" y2="${y(max * f)}" stroke="#E7EDE7"/><text x="0" y="${y(max * f) + 4}">${UI.money(max * f)}</text>`).join('')}
        <polyline fill="none" stroke="#228B62" stroke-width="3" stroke-linejoin="round" points="${daily.map((v, i) => `${x(i)},${y(v)}`).join(' ')}"/>
        ${daily.map((v, i) => `<circle cx="${x(i)}" cy="${y(v)}" r="4" fill="#228B62"><title>${UI.day(dates[i])}: ${UI.money(v)}</title></circle>`).join('')}
        <text x="45" y="202">${UI.day(dates[0])}</text><text x="685" y="202" text-anchor="end">${UI.day(dates.at(-1))}</text>
      </svg></div>
    <div class="grid mb">
      <div class="card"><h2>Waste cost by item</h2>${UI.bars(per(rows => UI.wasteCost(rows, byId)), UI.money)}</div>
      <div class="card"><h2>Lost margin by item</h2>${UI.bars(per(rows => UI.sum(rows, lost)), UI.money, true)}</div>
    </div>
    <p class="assumptions mb">Waste cost = leftover units × unit cost. Lost margin assumes 12% unmet demand on sold-out records, valued at price minus unit cost. It is an estimate, not an observed sale. Closed days are excluded.</p>
    ${polEval ? `<section class="section">
      <h2>Three-policy holdout comparison</h2>
      <p class="range mb">${UI.esc(polEval.per_item_note)} Shortage penalty ${polEval.penalty}×.</p>
      <div class="table-wrap mb"><table>
        <thead><tr><th>Policy</th><th>Prepared</th><th>Units sold</th><th>Leftover</th><th>Waste cost</th><th>Lost-sales cost</th><th>Total cost</th></tr></thead>
        <tbody>${polEval.policies.map(p => `<tr><td><b>${UI.esc(p.policy)}</b></td><td>${UI.num(p.total_prepared)}</td><td>${UI.num(p.total_sold)}</td>
          <td>${UI.num(p.waste_units)}</td><td>${UI.money(p.waste_cost)}</td><td>${UI.money(p.lost_cost)}</td><td><b>${UI.money(p.total_cost)}</b></td></tr>`).join('')}</tbody>
      </table></div>
    </section>` : ''}
    ${eda && !eda.empty ? `<section class="card">
      <h2>EDA & data quality summary</h2>
      <p class="range mb">Records: ${eda.total_records} · Censored stock-outs: ${eda.censored_records} · Outliers flagged (IQR): ${eda.outliers.length} · Chronological train/test split disjoint: <b>${eda.leakage_checks.train_test_date_disjoint ? 'Verified' : 'Check'}</b> (cutoff ${UI.esc(eda.leakage_checks.train_cutoff_date)}).</p>
      <div class="grid mb">
        <div><h3>Meal-slot mean demand</h3>${UI.bars(eda.meal_slot_demand.map(m => [m.meal_slot, m.estimated_true_demand]), UI.num)}</div>
        <div><h3>Day-type mean demand</h3>${UI.bars(eda.day_type_demand.map(d => [d.day_type, d.estimated_true_demand]), UI.num, true)}</div>
      </div>
      <p class="range">Generated EDA charts: ${eda.figures.map(f => `<a href="${API.reportDownloadUrl(f)}" target="_blank" rel="noopener">${UI.esc(f)}</a>`).join(' · ')}</p>
    </section>` : ''}`;
};
