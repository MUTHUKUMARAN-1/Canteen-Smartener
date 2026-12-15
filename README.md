# Smart Canteen Food Waste Planner (ML-05)

Full-stack demand forecasting, stock-out censoring adjustment, and Newsvendor preparation optimization web application built behind the approved vanilla HTML/CSS/JS frontend.

## Architecture
- **Frontend (`index.html`, `css/`, `js/`)**: Approved 8-tab responsive UI (`Home`, `Overview`, `Inventory`, `Forecast`, `Planner`, `Waste`, `Simulator`, `Manager`), connected via `js/config.js` and `js/api.js` to `/api`.
- **Backend (`backend/app/`)**: FastAPI REST API (`routers/api.py`), Pydantic validation (`schemas.py`), SQLAlchemy ORM (`models.py`), SQLite default + PostgreSQL production support (`database.py`).
- **Data & EDA Pipeline (`backend/app/data/`, `backend/app/services/ingestion.py`, `eda.py`)**:
  - Seeds 4+ weeks of clearly labelled transparent synthetic demand (`synthetic_4w`) plus 2 days of observed spot counts (`observed_spot`), an event calendar, a documented surprising demand day (`2026-12-08`), and a reconciliation check example (`2026-12-12`).
  - Supports CSV upload with strict column/type validation, missing-value imputation, duplicate removal, inventory reconciliation (`prepared = sold + leftover + other_disposal`), and cleaning logs.
- **ML & Optimization (`backend/app/services/ml_pipeline.py`, `optimizer.py`)**:
  - Chronological train / validation / test split with strictly lagged (`shift(1)`) leak-free features.
  - Right-censored stock-out demand adjustment (AT-01) so sold-out observations are not treated as unconstrained demand.
  - Evaluates Seasonal Rolling Baseline vs Ridge Regression, Random Forest Regressor, and Gradient Boosting Regressor; saves the best pipeline via `joblib` with version metadata.
  - Newsvendor critical-fractile optimization with `shelf_life_hours` batching rules (NFR-01) and three-policy comparison (`Historical / Naive`, `Forecast-based`, `Cost-optimized`).
- **Reports (`backend/app/services/reporting.py`, `reports/`)**: Generates `SRS.pdf`, `final_report.pdf`, `reconciled_item_ledger.csv`, `data_cleaning_logs.csv`, `cost_assumption_sheet.md`, `model_evaluation_results.json`, `holdout_errors.csv`, `scenario_simulator_results.json`, `experiment_journal.md`, `acceptance_test_evidence.json`, and labelled EDA/model PNG charts.

## Quick Start (Local)
```powershell
cd d:\Projects\smart-canteen
python -m venv .venv
.\.venv\Scripts\pip install -r backend\requirements.txt
.\start.bat
```
Open `http://localhost:5000` (API docs at `http://localhost:5000/docs`, health check at `http://localhost:5000/health`).

## Run Tests
```powershell
.\.venv\Scripts\pytest -v backend\tests\test_api_and_ml.py
```

## API Summary
| Method | Endpoint | Purpose |
|---|---|---|
| GET / POST | `/api/menu` | List or create/update menu items |
| GET | `/api/records` | Service records with censoring & reconciliation flags |
| POST | `/api/records/upload` | Validate, clean, reconcile, and persist CSV upload |
| GET | `/api/cleaning-logs` | Upload summaries and data cleaning log entries |
| GET | `/api/forecast` | ML demand forecast, p10–p90 intervals, optimal prep & batching |
| GET | `/api/forecast/history` | Persisted forecast history |
| POST | `/api/simulate` | Three-policy scenario simulator (event, penalty, demand, waste, shelf life) |
| GET | `/api/policies/evaluate` | Aggregate three-policy evaluation on chronological holdout |
| GET / POST | `/api/overrides` | Load/save manager overrides (with `/api/overrides/history` audit log) |
| GET / POST | `/api/closures` | Manage excluded unusual closure days (NFR-03) |
| GET / POST | `/api/events` | View and cancel/restore planned campus events (AT-02) |
| GET | `/api/eda` | EDA metrics, leakage verification, and chart list |
| GET / POST | `/api/model/info`, `/api/model/train` | Model version metadata and retraining |
| GET / POST | `/api/settings` | Persistent operational assumptions |
| POST / GET | `/api/reports/generate`, `/api/reports/download/{filename}` | Generate and download PDFs, CSVs, and figures |
| GET | `/health` | Database and active model health check |

## Production Deployment
- Configure `backend/.env` (see `backend/.env.example`) with `APP_ENV=production`, `DATABASE_URL=postgresql://...`, and explicit `CORS_ORIGINS`.
- **Docker**: `docker build -t smart-canteen . && docker run -p 5000:5000 -e DATABASE_URL=... smart-canteen`
- **Render**: Blueprint provided in `render.yaml` with managed PostgreSQL (`smart-canteen-db`) and `/health` check.
- **Persistent storage**: Mount a persistent volume at `/app/backend/storage` (or set PostgreSQL `DATABASE_URL`) so uploaded CSVs, overrides, and trained `.joblib` artifacts persist across restarts.
