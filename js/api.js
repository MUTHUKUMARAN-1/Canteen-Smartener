// Production API client: every page communicates directly with the FastAPI + ML backend.
window.API = (() => {
  const { API_BASE } = window.CONFIG;

  async function http(path, options) {
    const res = await fetch(API_BASE + path, options);
    if (!res.ok) {
      let msg = `Request ${path} failed (${res.status})`;
      try {
        const err = await res.json();
        if (typeof err?.detail === 'string') msg = err.detail;
        else if (err?.detail?.message) msg = err.detail.message;
      } catch { /* non-JSON error body */ }
      throw new Error(msg);
    }
    return res.json();
  }

  function postJson(path, body) {
    return http(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
  }

  const soldOut = r => r.leftover_units <= 0 && r.units_sold >= r.units_prepared;

  return {
    soldOut,
    API_BASE,
    async menu() { return http('/menu'); },
    async createMenuItem(item) { return postJson('/menu', item); },
    async records() { return http('/records'); },

    async uploadCsv(file, sourceLabel = 'User CSV Upload') {
      const form = new FormData();
      form.append('file', file);
      return http('/records/upload?' + new URLSearchParams({ source_label: sourceLabel }), {
        method: 'POST',
        body: form
      });
    },
    async cleaningLogs() { return http('/cleaning-logs'); },

    async forecast({ date, meal, event, penalty, demand_multiplier = 1, waste_multiplier, save_history = true }) {
      const params = new URLSearchParams({ date, meal, demand_multiplier, save_history });
      if (event !== undefined && event !== null) params.set('event', String(+Boolean(event)));
      if (penalty !== undefined && penalty !== null) params.set('penalty', String(penalty));
      if (waste_multiplier !== undefined && waste_multiplier !== null) params.set('waste_multiplier', String(waste_multiplier));
      return http('/forecast?' + params.toString());
    },
    async forecastHistory() { return http('/forecast/history'); },

    async simulate({ item_id, date, event = false, penalty = 1, demand_multiplier = 1, waste_multiplier = 1, perishability_hours = null }) {
      const body = { item_id, date, event, penalty, demand_multiplier, waste_multiplier };
      if (perishability_hours) body.perishability_hours = perishability_hours;
      return postJson('/simulate', body);
    },

    async policiesEvaluate(penalty = 1) { return http('/policies/evaluate?' + new URLSearchParams({ penalty })); },

    async overrides(date) { return http('/overrides?date=' + encodeURIComponent(date)); },
    async saveOverrides(date, items) { return postJson('/overrides', { date, items }); },
    async overridesHistory() { return http('/overrides/history'); },

    async closures() { return http('/closures'); },
    async saveClosures(dates) { return postJson('/closures', { dates }); },

    async events() { return http('/events'); },
    async toggleEvent(date) { return postJson('/events/' + encodeURIComponent(date) + '/toggle', {}); },

    async eda() { return http('/eda'); },
    async modelInfo() { return http('/model/info'); },
    async trainModel(preference) {
      const qs = preference ? '?' + new URLSearchParams({ preference }) : '';
      return postJson('/model/train' + qs, {});
    },

    async settings() { return http('/settings'); },
    async saveSettings(data) { return postJson('/settings', data); },

    async generateReports() { return postJson('/reports/generate', {}); },
    async listReports() { return http('/reports/list'); },
    async acceptanceTests() { return http('/reports/acceptance'); },
    reportDownloadUrl(name) { return `${API_BASE}/reports/download/${encodeURIComponent(name)}`; }
  };
})();
