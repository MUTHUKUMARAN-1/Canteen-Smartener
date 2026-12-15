(() => {
  const routes = [['home', 'Home'], ['overview', 'Overview'], ['inventory', 'Inventory'], ['forecast', 'Forecast'],
    ['planner', 'Planner'], ['waste', 'Waste'], ['simulator', 'Simulator'], ['override', 'Manager']];
  const nav = document.querySelector('.nav-links'), app = document.getElementById('app');
  nav.innerHTML = routes.map(([id, label]) => `<a href="#/${id}" data-id="${id}">${label}</a>`).join('');
  if (CONFIG.USE_SAMPLE_DATA) {
    const b = document.getElementById('banner');
    b.hidden = false; b.textContent = 'Preview mode: sample data and simple preview calculations, not real canteen results.';
  }
  let turn = 0;
  async function render(moved) {
    const mine = ++turn, asked = location.hash.slice(2), id = PAGES[asked] ? asked : 'home';
    nav.querySelectorAll('a').forEach(a => a.toggleAttribute('aria-current', false));
    const link = nav.querySelector(`[data-id="${id}"]`);
    link.setAttribute('aria-current', 'page');
    nav.scrollLeft = link.offsetLeft - nav.offsetLeft - (nav.clientWidth - link.offsetWidth) / 2;
    const page = document.createElement('div');
    try { await PAGES[id](page); }
    catch (e) { page.innerHTML = `<div class="card empty"><h2>Could not load this page</h2><p>${UI.esc(e.message)}</p><p>Check that your backend is running and js/config.js is correct.</p></div>`; }
    if (mine !== turn) return;
    app.replaceChildren(page);
    window.scrollTo(0, 0);
    if (moved) app.focus({ preventScroll: true });
  }
  window.addEventListener('hashchange', () => render(true));
  render(false);
})();
