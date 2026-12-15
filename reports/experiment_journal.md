# Experiment Journal — Smart Canteen Food Waste Planner (ML-05)

Generated: 2026-12-15T04:05:43.263790+00:00

## Chronological Validation & Model Selection
- **Active Model Version**: `v20261213_105143` (`Gradient Boosting Regressor`)
- **Censoring Treatment**: Tobit-style right-censored adjustment (`+12%` floor) across 80 sold-out records.
- **Train / Val / Test Split**: 16 / 5 / 5 chronological service days.

### Candidate Model Comparison (Test Holdout)
| Model | Val MAE | Val RMSE | Test MAE | Test RMSE | Test MAPE (%) |
|---|---:|---:|---:|---:|---:|
| Seasonal Rolling Baseline | 9.12 | 11.94 | 7.16 | 9.20 | 7.93% |
| Linear Regression (Ridge) | 10.23 | 12.91 | 7.45 | 9.73 | 8.39% |
| Random Forest Regressor | 10.58 | 13.99 | 7.19 | 9.57 | 8.71% |
| Gradient Boosting Regressor | 9.35 | 11.92 | 7.12 | 9.59 | 8.54% |

### Surprising Demand Day Observation (Section 08)
- **Date**: `2026-12-08` — Heavy afternoon rain + pre-exam crowd drove a +38% surge on Filter Coffee, Samosa, and Veg Biryani.

### Acceptance Test Evidence
- **AT-01 (Censoring)**: PASS (Adjusted mean 111.1 vs Naive 102.02)
- **AT-02 (Event Cancelled)**: PASS (With event 1043 vs Cancelled 846)
- **AT-03 (Penalty Shift)**: PASS (Penalty 0.5x qty 102 vs 3.5x qty 109)