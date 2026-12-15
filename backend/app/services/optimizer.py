"""Preparation quantity optimization, Newsvendor cost math, shelf-life batching (NFR-01), and 3-policy comparison."""

import math
from typing import Any, Dict, List, Optional

import numpy as np
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AppSetting, DailyRecord, MenuItem
from app.services.ml_pipeline import _load_training_frame, predict_demand_for_date


def _norm_ppf(p: float) -> float:
    """Inverse standard normal CDF (Abramowitz & Stegun 26.2.23)."""
    p = min(0.99, max(0.01, p))
    t = math.sqrt(-2.0 * math.log(p if p < 0.5 else 1.0 - p))
    v = t - (2.515517 + 0.802853 * t + 0.010328 * t * t) / (
        1.0 + 1.432788 * t + 0.189269 * t * t + 0.001308 * t * t * t
    )
    return -v if p < 0.5 else v


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def expected_waste_and_lost(q: int, mean: float, sigma: float) -> tuple[float, float, float]:
    """Analytical Normal-distribution expected leftover, lost units, and stock-out probability."""
    if sigma <= 1e-6:
        waste = max(0.0, q - mean)
        lost = max(0.0, mean - q)
        risk = 1.0 if q < mean else 0.0
        return waste, lost, risk
    z = (q - mean) / sigma
    cdf = _norm_cdf(z)
    pdf = _norm_pdf(z)
    # E[max(0, D - Q)] = sigma * (pdf(z) - z * (1 - cdf(z)))
    exp_lost = max(0.0, sigma * (pdf - z * (1.0 - cdf)))
    # E[max(0, Q - D)] = Q - mean + E[max(0, D - Q)]
    exp_waste = max(0.0, (q - mean) + exp_lost)
    stockout_risk = max(0.0, min(1.0, 1.0 - cdf))
    return round(exp_waste, 2), round(exp_lost, 2), round(stockout_risk, 3)


def compute_service_level(price: float, unit_cost: float, penalty: float, waste_multiplier: float = 1.0) -> float:
    shortage_cost = max(0.5, (price - unit_cost) * penalty)
    waste_cost = max(0.5, unit_cost * waste_multiplier)
    return min(0.98, max(0.05, shortage_cost / (shortage_cost + waste_cost)))


def shelf_life_batching(recommended_qty: int, shelf_life_hours: float, meal: str) -> tuple[int, int, str]:
    """Enforce food-safety / shelf-life batching advisory (NFR-01). Assumes a 4-hour service window."""
    service_window_hours = 4.0 if meal in {"Lunch", "Snacks"} else 3.5
    batches = max(1, math.ceil(service_window_hours / max(0.5, shelf_life_hours)))
    max_batch_units = max(1, math.ceil(recommended_qty / batches)) if recommended_qty > 0 else 0
    note = (
        f"Prepare in {batches} batch(es) of <= {max_batch_units} units "
        f"(shelf life {shelf_life_hours:.1f} h over {service_window_hours:.1f} h service)."
    )
    return batches, max_batch_units, note


def get_recommendations(
    db: Session,
    service_date: str,
    meal: str = "All",
    event_override: Optional[bool] = None,
    penalty: Optional[float] = None,
    waste_multiplier: Optional[float] = None,
    demand_multiplier: float = 1.0,
) -> List[Dict[str, Any]]:
    """Compute ML forecast + Newsvendor cost-optimized prep quantities + NFR-01 shelf-life batching."""
    if penalty is None:
        row = db.query(AppSetting).filter(AppSetting.key == "shortage_penalty").first()
        penalty = float(row.value) if row else settings.DEFAULT_SHORTAGE_PENALTY
    if waste_multiplier is None:
        row = db.query(AppSetting).filter(AppSetting.key == "waste_multiplier").first()
        waste_multiplier = float(row.value) if row else settings.DEFAULT_WASTE_MULTIPLIER

    preds = predict_demand_for_date(
        db,
        service_date=service_date,
        meal=meal,
        event_override=event_override,
        demand_multiplier=demand_multiplier,
    )

    out: List[Dict[str, Any]] = []
    for p in preds:
        item: MenuItem = p["item"]
        mean = float(p["forecast_raw"])
        sigma = float(p["sigma"])
        sl = compute_service_level(item.price, item.unit_cost, penalty, waste_multiplier)
        rec = max(0, int(round(mean + _norm_ppf(sl) * sigma)))

        # Perishability cap: very short shelf-life items (<= 1.5 h) cap over-buffering above 90th pct
        if item.shelf_life_hours <= 1.5:
            rec = min(rec, int(round(mean + _norm_ppf(0.85) * sigma)))

        exp_waste, exp_lost, risk = expected_waste_and_lost(rec, mean, sigma)
        batches, max_batch, batch_note = shelf_life_batching(rec, item.shelf_life_hours, item.meal)

        est_waste_cost = round(exp_waste * item.unit_cost * waste_multiplier, 2)
        est_lost_cost = round(exp_lost * max(0.5, item.price - item.unit_cost) * penalty, 2)

        out.append(
            {
                "item_id": item.id,
                "forecast": p["forecast"],
                "forecast_raw": p["forecast_raw"],
                "lower": p["lower"],
                "upper": p["upper"],
                "recommended": rec,
                "historical_avg": p["historical_avg"],
                "expected_leftover": exp_waste,
                "stockout_risk": risk,
                "estimated_waste_cost": est_waste_cost,
                "estimated_lost_cost": est_lost_cost,
                "shelf_life_batches": batches,
                "max_batch_units": max_batch,
                "censoring_note": (
                    f"{p['censored_history_days']} sold-out day(s) adjusted via censoring model; {batch_note}"
                ),
                "factors": {**p["factors"], "service_level": round(sl, 3), "shortage_penalty": penalty},
                "model_version": p["model_version"],
            }
        )
    return out


def simulate_three_policies(
    db: Session,
    item_id: str,
    service_date: str,
    event_override: Optional[bool] = None,
    penalty: float = 1.0,
    demand_multiplier: float = 1.0,
    waste_multiplier: float = 1.0,
    perishability_hours: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Compare Historical/Naive, Forecast-based, and Cost-optimized policies on historical distribution."""
    item = db.query(MenuItem).filter(MenuItem.id == item_id).first()
    if not item:
        raise ValueError(f"Unknown item_id: {item_id}")

    eff_shelf_life = perishability_hours if perishability_hours is not None else item.shelf_life_hours
    preds = predict_demand_for_date(
        db,
        service_date=service_date,
        meal="All",
        event_override=event_override,
        demand_multiplier=demand_multiplier,
    )
    p = next((x for x in preds if x["item_id"] == item_id), None)
    if not p:
        raise ValueError(f"Unable to generate forecast for {item_id}")

    df_hist, _ = _load_training_frame(db)
    item_hist = df_hist[(df_hist["item_id"] == item_id) & (df_hist["service_date"] < service_date)]
    same_dt = item_hist[item_hist["day_type"] == p["day_type"]]
    eval_rows = same_dt if len(same_dt) >= 3 else item_hist

    # Evaluate counterfactual realizations scaled to target event & demand multiplier
    if not eval_rows.empty:
        realized_demands = []
        for _, r in eval_rows.iterrows():
            base_d = float(r["adjusted_demand"]) / (1.25 if int(r["event_flag"]) == 1 else 1.0)
            target_d = base_d * (1.25 if p["event_flag"] == 1 else 1.0) * demand_multiplier
            realized_demands.append(target_d)
        hist_naive_qty = max(0, int(round(float(eval_rows["units_prepared"].mean()) * demand_multiplier)))
    else:
        realized_demands = [p["forecast_raw"]]
        hist_naive_qty = p["forecast"]

    forecast_qty = max(0, int(round(p["forecast_raw"])))
    sl = compute_service_level(item.price, item.unit_cost, penalty, waste_multiplier)
    cost_opt_qty = max(0, int(round(p["forecast_raw"] + _norm_ppf(sl) * p["sigma"])))
    if eff_shelf_life <= 1.5:
        cost_opt_qty = min(cost_opt_qty, max(0, int(round(p["forecast_raw"] + _norm_ppf(0.82) * p["sigma"]))))

    margin = max(0.5, item.price - item.unit_cost)
    eff_unit_waste = item.unit_cost * waste_multiplier
    n_days = len(realized_demands)
    avg_demand = sum(realized_demands) / max(1, n_days)

    policies = [
        ("Historical / Naive", hist_naive_qty),
        ("Forecast-based", forecast_qty),
        ("Cost-optimized", cost_opt_qty),
    ]

    output: List[Dict[str, Any]] = []
    for pname, qty in policies:
        sold_list = [min(qty, d) for d in realized_demands]
        waste_list = [max(0.0, qty - d) for d in realized_demands]
        lost_list = [max(0.0, d - qty) for d in realized_demands]

        avg_sold = sum(sold_list) / max(1, n_days)
        avg_waste = sum(waste_list) / max(1, n_days)
        avg_lost = sum(lost_list) / max(1, n_days)

        waste_cost = round(avg_waste * eff_unit_waste, 2)
        lost_cost = round(avg_lost * margin * penalty, 2)
        _, _, batch_note = shelf_life_batching(qty, eff_shelf_life, item.meal)

        output.append(
            {
                "policy": pname,
                "quantity": qty,
                "actual_demand_avg": round(avg_demand, 2),
                "units_sold_avg": round(avg_sold, 2),
                "waste_units": round(avg_waste, 2),
                "lost_units": round(avg_lost, 2),
                "waste_cost": waste_cost,
                "lost_cost": lost_cost,
                "total_cost": round(waste_cost + lost_cost, 2),
                "days": n_days,
                "batch_note": batch_note,
            }
        )
    return output


def evaluate_all_items_three_policies(db: Session, penalty: float = 1.0) -> Dict[str, Any]:
    """Aggregate 3-policy evaluation across all menu items on chronological holdout test days."""
    items = db.query(MenuItem).filter(MenuItem.active == True).all()
    df_hist, _ = _load_training_frame(db)
    if df_hist.empty:
        return {"items": [], "totals": []}

    dates = sorted(df_hist["service_date"].unique())
    holdout_dates = dates[max(0, int(round(len(dates) * 0.80))) :]
    holdout_df = df_hist[df_hist["service_date"].isin(holdout_dates)]

    policy_totals = {
        "Historical / Naive": {"prepared": 0, "sold": 0, "waste_units": 0.0, "lost_units": 0.0, "waste_cost": 0.0, "lost_cost": 0.0},
        "Forecast-based": {"prepared": 0, "sold": 0, "waste_units": 0.0, "lost_units": 0.0, "waste_cost": 0.0, "lost_cost": 0.0},
        "Cost-optimized": {"prepared": 0, "sold": 0, "waste_units": 0.0, "lost_units": 0.0, "waste_cost": 0.0, "lost_cost": 0.0},
    }

    per_item_rows = []
    for d in holdout_dates:
        recs = get_recommendations(db, service_date=d, meal="All", penalty=penalty)
        rec_map = {r["item_id"]: r for r in recs}
        day_rows = holdout_df[holdout_df["service_date"] == d]
        for _, row in day_rows.iterrows():
            item = next((m for m in items if m.id == row["item_id"]), None)
            if not item or row["item_id"] not in rec_map:
                continue
            r = rec_map[row["item_id"]]
            actual_d = float(row["adjusted_demand"])
            margin = max(0.5, item.price - item.unit_cost)

            p_qtys = {
                "Historical / Naive": int(row["units_prepared"]),
                "Forecast-based": int(r["forecast"]),
                "Cost-optimized": int(r["recommended"]),
            }
            for pname, q in p_qtys.items():
                sold = min(float(q), actual_d)
                waste = max(0.0, float(q) - actual_d)
                lost = max(0.0, actual_d - float(q))
                wc = waste * item.unit_cost
                lc = lost * margin * penalty
                t = policy_totals[pname]
                t["prepared"] += q
                t["sold"] += sold
                t["waste_units"] += waste
                t["lost_units"] += lost
                t["waste_cost"] += wc
                t["lost_cost"] += lc

    summary = []
    for pname, t in policy_totals.items():
        summary.append(
            {
                "policy": pname,
                "total_prepared": int(t["prepared"]),
                "total_sold": round(t["sold"], 1),
                "waste_units": round(t["waste_units"], 1),
                "lost_units": round(t["lost_units"], 1),
                "waste_cost": round(t["waste_cost"], 2),
                "lost_cost": round(t["lost_cost"], 2),
                "total_cost": round(t["waste_cost"] + t["lost_cost"], 2),
            }
        )
    return {
        "holdout_dates": holdout_dates,
        "penalty": penalty,
        "policies": summary,
        "per_item_note": f"Evaluated across {len(holdout_dates)} chronological holdout day(s).",
    }
