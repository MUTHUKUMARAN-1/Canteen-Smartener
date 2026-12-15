# 3–5 Minute Demonstration Guide — Smart Canteen Food Waste Planner (ML-05)

## Pre-Demo Verification (30 seconds)
1. Start the integrated server: `start.bat` (or `cd backend && ..\.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 5000`).
2. Confirm `/health` returns `{"status": "ok", "database": true, "model_version": "..."}` and open `http://localhost:5000`.

## Live Demo Script

### Minute 1 — Overview, Reconciliation (FR-01) & Data Provenance
- Show **Home** and **Overview**.
- Point out the latest service day KPIs (`Units prepared`, `Units sold`, `Leftover units`, `Waste cost`) and **Needs attention** alerts:
  - Flagged reconciliation mismatch on `Lemon Rice` (`prepared != sold + leftover + other_disposal`).
  - Flagged early stock-out censoring on `Veg Biryani` / `Filter Coffee` (`units_sold == units_prepared`).
- Show dataset source attribution (`synthetic_4w` + `observed_spot` 2-day spot counts).

### Minute 2 — Inventory, CSV Ingestion & Data Cleaning
- Open **Inventory**, filter by meal (`Breakfast`, `Lunch`, `Snacks`) or search `dosa`.
- Scroll to **Upload service dataset (CSV)** and **Recent data cleaning & reconciliation logs** to demonstrate schema validation, duplicate removal, missing value imputation, and reconciliation logging.

### Minute 3 — Demand Forecasting & AT-01 / AT-02
- Open **Forecast** for tomorrow (`2026-12-14`, `Lunch` or `All`).
- Show per-item ML forecast, `p10–p90` uncertainty interval, recommended preparation, stock-out risk, and shelf-life batching note (`NFR-01`).
- **Demonstrate AT-01**: Point to the censoring note & model evaluation table comparing naive vs censoring-adjusted demand.
- **Demonstrate AT-02**: Toggle **Campus event planned** (or click `Cancel` on `Department Project Expo` in the Planned Campus Events table) and show recommended quantities immediately update.

### Minute 4 — Three-Policy Simulator & AT-03
- Open **Simulator**, select `Veg Biryani`.
- Compare the three policies side-by-side: **Historical / Naive**, **Forecast-based**, and **Cost-optimized**.
- **Demonstrate AT-03**: Slide **Shortage penalty** from `1.0×` to `3.5×` (and optionally adjust **Demand change** or **Perishability (h)**) and observe immediate recalculation of preparation quantity, waste cost, lost-sales cost, and lowest-cost policy highlight.

### Minute 5 — Preparation Planner, Manager Override & Reports
- Open **Planner** to show the kitchen batch-ready list and `Print list`.
- Open **Manager**, change a quantity with a reason, click **Save adjustments**, and show the **Override history & cost implications** log (confirming the original ML recommendation stays intact).
- Open **Waste** for the 3-policy holdout evaluation & EDA insights, and show **SRS.pdf** / **final_report.pdf** download links on **Overview**.
