// Production API configuration (served on same origin as FastAPI backend).
window.CONFIG = {
  USE_SAMPLE_DATA: false,
  API_BASE: window.__API_BASE__ || '/api'
};
