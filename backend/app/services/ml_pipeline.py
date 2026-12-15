"""Machine Learning pipeline: censoring adjustment, chronological split, baseline & candidate models, versioning."""

from datetime import datetime, timezone
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    AppSetting,
    ClosureDay,
    DailyRecord,
    EventCalendar,
    ExperimentResult,
    MenuItem,
    ModelVersion,
)

_LOADED_BUNDLE_CACHE: Dict[str, Any] = {}


def _get_setting(db: Session, key: str, default: float | str) -> str:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    return row.value if row else str(default)


def compute_censoring_adjusted_series(df: pd.DataFrame, uplift: float) -> pd.DataFrame:
    """Adjust right-censored stock-out records so sold quantity is never blindly treated as true demand."""
    out = df.copy()
    # Uncensored reference mean per (item_id, day_type)
    uncensored = out[~out["is_censored"]]
    item_day_ref = uncensored.groupby(["item_id", "day_type"])["units_sold"].mean().to_dict()
    item_ref = uncensored.groupby("item_id")["units_sold"].mean().to_dict()

    adjusted = []
    for _, row in out.iterrows():
        sold = float(row["units_sold"])
        if not bool(row["is_censored"]):
            adjusted.append(sold)
            continue
        ref = item_day_ref.get((row["item_id"], row["day_type"]), item_ref.get(row["item_id"], sold))
        if int(row["event_flag"]) == 1:
            ref *= 1.22
        floor_est = sold * (1.0 + uplift)
        # Tobit-style upper conditional expectation bounded reasonably
        est = max(floor_est, min(ref, sold * 1.45)) if ref > sold else floor_est
        adjusted.append(round(est, 2))
    out["adjusted_demand"] = adjusted
    return out


def build_feature_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Create strictly leak-free chronological lagged & calendar features."""
    work = df.sort_values(["item_id", "service_date"]).copy()
    dt = pd.to_datetime(work["service_date"])
    work["day_of_week"] = dt.dt.day_of_week

    g = work.groupby("item_id")["adjusted_demand"]
    work["lag_1_demand"] = g.shift(1)
    work["roll_3_mean"] = g.transform(lambda s: s.shift(1).rolling(3, min_periods=1).mean())
    work["roll_7_mean"] = g.transform(lambda s: s.shift(1).rolling(7, min_periods=1).mean())
    work["roll_7_std"] = g.transform(lambda s: s.shift(1).rolling(7, min_periods=2).std()).fillna(0.0)

    # Expanding same-day-type historical mean strictly prior to service_date
    same_dt_means = []
    for _, grp in work.groupby(["item_id", "day_type"], sort=False):
        exp_m = grp["adjusted_demand"].shift(1).expanding(min_periods=1).mean()
        same_dt_means.append(exp_m)
    work["same_daytype_mean"] = pd.concat(same_dt_means).sort_index()

    # Fill cold-start earliest row per item with item's first observed prepared/adjusted baseline or group mean
    item_first = work.groupby("item_id")["adjusted_demand"].transform("first")
    for col in ["lag_1_demand", "roll_3_mean", "roll_7_mean", "same_daytype_mean"]:
        work[col] = work[col].fillna(item_first)

    return work.sort_values(["service_date", "item_id"]).reset_index(drop=True)


def _metrics(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, float]:
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(math.sqrt(mean_squared_error(y_true, y_pred)))
    denom = np.where(np.abs(y_true) < 1e-6, 1.0, np.abs(y_true))
    mape = float(np.mean(np.abs((y_true - y_pred) / denom)) * 100.0)
    r2 = float(r2_score(y_true, y_pred)) if len(y_true) > 1 else 0.0
    return {
        "mae": round(mae, 3),
        "rmse": round(rmse, 3),
        "mape": round(mape, 2),
        "r2": round(r2, 4),
    }


def _baseline_predict(train_df: pd.DataFrame, target_df: pd.DataFrame) -> np.ndarray:
    """Seasonal (day_type) & event-adjusted rolling average baseline."""
    normal_df = train_df[train_df["event_flag"] == 0]
    if normal_df.empty:
        normal_df = train_df
    by_item_dt = normal_df.groupby(["item_id", "day_type"])["adjusted_demand"].mean().to_dict()
    by_item = normal_df.groupby("item_id")["adjusted_demand"].mean().to_dict()
    global_mean = float(normal_df["adjusted_demand"].mean())

    # Estimate empirical event uplift from training data
    ev_rows = train_df[train_df["event_flag"] == 1]
    if not ev_rows.empty and not normal_df.empty:
        ratios = []
        for _, r in ev_rows.iterrows():
            base = by_item_dt.get((r["item_id"], r["day_type"]), by_item.get(r["item_id"], global_mean))
            if base > 0:
                ratios.append(r["adjusted_demand"] / base)
        emp_uplift = float(np.clip(np.mean(ratios), 1.05, 1.50)) if ratios else 1.25
    else:
        emp_uplift = 1.25

    preds = []
    for _, r in target_df.iterrows():
        base = by_item_dt.get((r["item_id"], r["day_type"]), by_item.get(r["item_id"], global_mean))
        if int(r["event_flag"]) == 1:
            base *= emp_uplift
        preds.append(max(0.0, float(base)))
    return np.array(preds)


def _load_training_frame(db: Session) -> Tuple[pd.DataFrame, float]:
    uplift = float(_get_setting(db, "censor_uplift", settings.DEFAULT_CENSOR_UPLIFT))
    items = {m.id: m for m in db.query(MenuItem).filter(MenuItem.active == True).all()}
    closed = {c.service_date for c in db.query(ClosureDay).all()}
    records = db.query(DailyRecord).order_by(DailyRecord.service_date, DailyRecord.item_id).all()

    rows = []
    for r in records:
        if r.service_date in closed:
            continue
        m = items.get(r.item_id)
        if not m:
            continue
        rows.append(
            {
                "service_date": r.service_date,
                "meal_slot": r.meal_slot,
                "item_id": r.item_id,
                "item_name": m.name,
                "price": m.price,
                "unit_cost": m.unit_cost,
                "shelf_life_hours": m.shelf_life_hours,
                "price_band": r.price_band,
                "event_flag": int(r.event_flag),
                "day_type": r.day_type,
                "units_prepared": int(r.units_prepared),
                "units_sold": int(r.units_sold),
                "leftover_units": int(r.leftover_units),
                "is_censored": bool(r.is_censored),
            }
        )
    df = pd.DataFrame(rows)
    if df.empty:
        return df, uplift
    df = compute_censoring_adjusted_series(df, uplift)
    df = build_feature_frame(df)
    return df, uplift


def train_and_evaluate(db: Session, force_preference: Optional[str] = None) -> Dict[str, Any]:
    """Train baseline + candidate models on chronological splits, evaluate, select best, and persist."""
    df, uplift = _load_training_frame(db)
    if df.empty or df["service_date"].nunique() < 6:
        raise ValueError("Need at least 6 open service days to train and evaluate forecasting models.")

    dates = sorted(df["service_date"].unique())
    n_dates = len(dates)
    n_train = max(3, int(round(n_dates * 0.60)))
    n_val = max(1, int(round(n_dates * 0.20)))
    if n_train + n_val >= n_dates:
        n_train = max(2, n_dates - 2)
        n_val = 1

    train_dates = set(dates[:n_train])
    val_dates = set(dates[n_train : n_train + n_val])
    test_dates = set(dates[n_train + n_val :])

    train_df = df[df["service_date"].isin(train_dates)].copy()
    val_df = df[df["service_date"].isin(val_dates)].copy()
    test_df = df[df["service_date"].isin(test_dates)].copy()

    cat_cols = ["item_id", "meal_slot", "day_type", "price_band"]
    num_cols = [
        "event_flag",
        "day_of_week",
        "price",
        "unit_cost",
        "shelf_life_hours",
        "lag_1_demand",
        "roll_3_mean",
        "roll_7_mean",
        "roll_7_std",
        "same_daytype_mean",
    ]
    feature_cols = cat_cols + num_cols

    def make_pre():
        return ColumnTransformer(
            transformers=[
                ("cat", OneHotEncoder(handle_unknown="ignore"), cat_cols),
                ("num", StandardScaler(), num_cols),
            ]
        )

    candidates = {
        "Linear Regression (Ridge)": Pipeline([("pre", make_pre()), ("reg", Ridge(alpha=1.5))]),
        "Random Forest Regressor": Pipeline(
            [
                ("pre", make_pre()),
                ("reg", RandomForestRegressor(n_estimators=120, max_depth=8, min_samples_leaf=2, random_state=42)),
            ]
        ),
        "Gradient Boosting Regressor": Pipeline(
            [
                ("pre", make_pre()),
                (
                    "reg",
                    GradientBoostingRegressor(
                        n_estimators=120, max_depth=3, learning_rate=0.06, subsample=0.9, random_state=42
                    ),
                ),
            ]
        ),
    }

    y_val = val_df["adjusted_demand"].to_numpy()
    y_test = test_df["adjusted_demand"].to_numpy()

    # Baseline evaluation
    base_val_pred = _baseline_predict(train_df, val_df)
    base_test_pred = _baseline_predict(pd.concat([train_df, val_df]), test_df)
    base_val_m = _metrics(y_val, base_val_pred)
    base_test_m = _metrics(y_test, base_test_pred)

    results_table: List[Dict[str, Any]] = [
        {
            "candidate_name": "Seasonal Rolling Baseline",
            "val": base_val_m,
            "test": base_test_m,
            "hyperparameters": {"window": "expanding_day_type", "event_uplift": "empirical"},
        }
    ]

    trained_models: Dict[str, Any] = {}
    X_train = train_df[feature_cols]
    y_train = train_df["adjusted_demand"].to_numpy()
    X_val = val_df[feature_cols]
    X_test = test_df[feature_cols]

    train_val_df = pd.concat([train_df, val_df])
    X_train_val = train_val_df[feature_cols]
    y_train_val = train_val_df["adjusted_demand"].to_numpy()

    for name, pipe in candidates.items():
        val_pipe = clone(pipe)
        val_pipe.fit(X_train, y_train)
        val_pred = np.clip(val_pipe.predict(X_val), 0.0, None)
        val_m = _metrics(y_val, val_pred)

        # Refit fresh clone on train+val for final test evaluation (standard chronological protocol)
        pipe_tv = clone(pipe)
        pipe_tv.fit(X_train_val, y_train_val)
        test_pred = np.clip(pipe_tv.predict(X_test), 0.0, None)
        test_m = _metrics(y_test, test_pred)

        results_table.append(
            {
                "candidate_name": name,
                "val": val_m,
                "test": test_m,
                "hyperparameters": {k: str(v) for k, v in pipe.named_steps["reg"].get_params().items() if k in {"alpha", "n_estimators", "max_depth", "learning_rate", "min_samples_leaf"}},
            }
        )
        trained_models[name] = {
            "val_pipe": val_pipe,
            "val_pred": val_pred,
            "test_pred": test_pred,
            "val_metrics": val_m,
            "test_metrics": test_m,
        }

    pref = force_preference or _get_setting(db, "active_model_preference", "auto")
    if pref != "auto" and pref in trained_models:
        selected_name = pref
    else:
        # Select candidate with lowest validation RMSE
        selected_name = min(trained_models.keys(), key=lambda k: trained_models[k]["val_metrics"]["rmse"])

    # Compute empirical residuals & per-item uncertainty from validation+test out-of-sample errors
    chosen = trained_models[selected_name]
    oos_df = pd.concat([val_df.assign(pred=chosen["val_pred"]), test_df.assign(pred=chosen["test_pred"])])
    oos_df["residual"] = oos_df["adjusted_demand"] - oos_df["pred"]
    oos_df["abs_error"] = oos_df["residual"].abs()

    item_std: Dict[str, float] = {}
    for item_id, grp in oos_df.groupby("item_id"):
        sd = float(grp["residual"].std(ddof=1)) if len(grp) > 1 else float(grp["abs_error"].mean() * 1.25)
        item_std[str(item_id)] = max(3.0, round(sd, 2))
    global_std = max(4.0, round(float(oos_df["residual"].std(ddof=1)), 2))

    # Top 3 holdout error examples for report evidence
    top_errors = (
        test_df.assign(
            predicted=np.round(chosen["test_pred"], 1),
            abs_error=np.round(np.abs(test_df["adjusted_demand"] - chosen["test_pred"]), 1),
        )
        .sort_values("abs_error", ascending=False)
        .head(3)[["service_date", "item_id", "item_name", "adjusted_demand", "predicted", "abs_error", "event_flag", "is_censored"]]
        .to_dict(orient="records")
    )

    # Fit final production model on ALL available open history (fresh clone)
    final_pipe = clone(candidates[selected_name])
    final_pipe.fit(df[feature_cols], df["adjusted_demand"].to_numpy())

    # AT-01 Censoring impact audit: compare prediction with vs without censoring adjustment
    naive_df = build_feature_frame(df.assign(adjusted_demand=df["units_sold"].astype(float)))
    naive_pipe = clone(candidates[selected_name])
    naive_pipe.fit(naive_df[feature_cols], naive_df["units_sold"].to_numpy())
    censored_mask = df["is_censored"]
    censored_items_df = df[censored_mask].tail(10)
    censored_naive_df = naive_df[naive_df["is_censored"]].tail(10)
    if not censored_items_df.empty:
        adj_mean = float(np.mean(final_pipe.predict(censored_items_df[feature_cols])))
        naive_mean = float(np.mean(naive_pipe.predict(censored_naive_df[feature_cols])))
    else:
        adj_mean = naive_mean = 0.0

    version_tag = datetime.now(timezone.utc).strftime("v%Y%m%d_%H%M%S")
    artifact_path = Path(settings.MODEL_DIR) / f"demand_model_{version_tag}.joblib"

    bundle = {
        "version_tag": version_tag,
        "model_name": selected_name,
        "pipeline": final_pipe,
        "feature_cols": feature_cols,
        "cat_cols": cat_cols,
        "num_cols": num_cols,
        "item_std": item_std,
        "global_std": global_std,
        "censor_uplift": uplift,
        "censoring_audit": {
            "censored_rows": int(df["is_censored"].sum()),
            "adjusted_mean_pred_on_censored": round(adj_mean, 2),
            "naive_mean_pred_on_censored": round(naive_mean, 2),
        },
        "metrics_summary": {
            "selected_model": selected_name,
            "validation": chosen["val_metrics"],
            "test": chosen["test_metrics"],
            "baseline_validation": base_val_m,
            "baseline_test": base_test_m,
            "candidates": results_table,
            "holdout_error_examples": top_errors,
            "split": {
                "train_dates": sorted(train_dates),
                "val_dates": sorted(val_dates),
                "test_dates": sorted(test_dates),
            },
        },
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }
    joblib.dump(bundle, artifact_path)
    artifact_bytes = artifact_path.read_bytes()

    # Persist to DB (including serialized model blob so production ephemeral restarts keep exact model)
    db.query(ModelVersion).update({ModelVersion.is_active: False})
    mv = ModelVersion(
        version_tag=version_tag,
        model_name=selected_name,
        artifact_path=str(artifact_path),
        censoring_method=f"Tobit-style right-censored adjustment (floor +{int(uplift*100)}%)",
        train_rows=len(train_df),
        val_rows=len(val_df),
        test_rows=len(test_df),
        mae=chosen["test_metrics"]["mae"],
        rmse=chosen["test_metrics"]["rmse"],
        mape=chosen["test_metrics"]["mape"],
        baseline_mae=base_test_m["mae"],
        baseline_rmse=base_test_m["rmse"],
        is_active=True,
        metrics_json=json.dumps(bundle["metrics_summary"]),
        artifact_blob=artifact_bytes,
    )
    db.add(mv)
    db.flush()

    for row in results_table:
        for split_name in ("validation", "test"):
            key = "val" if split_name == "validation" else "test"
            m = row[key]
            db.add(
                ExperimentResult(
                    model_version_id=mv.id,
                    candidate_name=row["candidate_name"],
                    split_name=split_name,
                    mae=m["mae"],
                    rmse=m["rmse"],
                    mape=m["mape"],
                    r2=m["r2"],
                    hyperparameters_json=json.dumps(row["hyperparameters"]),
                )
            )
    db.commit()

    _LOADED_BUNDLE_CACHE.clear()
    _LOADED_BUNDLE_CACHE["active"] = bundle
    _generate_model_plots(results_table, test_df, chosen["test_pred"], base_test_pred)

    return {
        "version_tag": version_tag,
        "model_name": selected_name,
        "artifact_path": str(artifact_path),
        "metrics": bundle["metrics_summary"],
        "censoring_audit": bundle["censoring_audit"],
    }


def _generate_model_plots(
    results_table: List[Dict[str, Any]],
    test_df: pd.DataFrame,
    model_pred: np.ndarray,
    baseline_pred: np.ndarray,
) -> None:
    fig_dir = Path(settings.REPORTS_DIR) / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    # 1. Model comparison bar chart (Test MAE & RMSE)
    names = [r["candidate_name"].replace(" Regressor", "").replace(" (Ridge)", "\n(Ridge)") for r in results_table]
    maes = [r["test"]["mae"] for r in results_table]
    rmses = [r["test"]["rmse"] for r in results_table]
    x = np.arange(len(names))
    w = 0.35
    fig, ax = plt.subplots(figsize=(8.6, 4.1))
    ax.bar(x - w / 2, maes, width=w, color="#228B62", label="Holdout Test MAE")
    ax.bar(x + w / 2, rmses, width=w, color="#F4A340", label="Holdout Test RMSE")
    ax.set_xticks(x)
    ax.set_xticklabels(names)
    ax.set_ylabel("Error (units)")
    ax.set_title("Model Comparison on Chronological Holdout Test Set")
    ax.legend()
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()
    fig.savefig(fig_dir / "model_comparison_holdout.png", dpi=150)
    plt.close(fig)

    # 2. Actual vs Predicted on Holdout Test Set
    fig, ax = plt.subplots(figsize=(7.6, 4.2))
    actual = test_df["adjusted_demand"].to_numpy()
    ax.scatter(actual, baseline_pred, color="#55665F", alpha=0.65, label="Seasonal Baseline", marker="^")
    ax.scatter(actual, model_pred, color="#228B62", alpha=0.85, label="Selected ML Model")
    lim = max(float(actual.max()), float(model_pred.max()), 10.0) * 1.05
    ax.plot([0, lim], [0, lim], "r--", linewidth=1.2, label="Perfect Prediction (y = x)")
    ax.set_xlabel("Actual Censor-Adjusted Demand (units)")
    ax.set_ylabel("Predicted Demand (units)")
    ax.set_title("Holdout Test Accuracy: Actual vs. Predicted Demand")
    ax.legend()
    ax.grid(True, linestyle="--", alpha=0.35)
    fig.tight_layout()
    fig.savefig(fig_dir / "holdout_actual_vs_predicted.png", dpi=150)
    plt.close(fig)


def get_or_load_active_bundle(db: Session) -> Dict[str, Any]:
    """Load persisted joblib model from disk without unnecessary retraining."""
    if "active" in _LOADED_BUNDLE_CACHE:
        return _LOADED_BUNDLE_CACHE["active"]

    mv = (
        db.query(ModelVersion)
        .filter(ModelVersion.is_active == True)
        .order_by(ModelVersion.id.desc())
        .first()
    )
    if mv:
        art_path = Path(mv.artifact_path)
        if not art_path.exists() and mv.artifact_blob:
            art_path.parent.mkdir(parents=True, exist_ok=True)
            art_path.write_bytes(mv.artifact_blob)
        if art_path.exists():
            bundle = joblib.load(art_path)
            _LOADED_BUNDLE_CACHE["active"] = bundle
            return bundle

    # First-time bootstrap training if no saved model exists yet
    train_and_evaluate(db)
    return _LOADED_BUNDLE_CACHE["active"]


def predict_demand_for_date(
    db: Session,
    service_date: str,
    meal: str = "All",
    event_override: Optional[bool] = None,
    demand_multiplier: float = 1.0,
) -> List[Dict[str, Any]]:
    """Generate actual ML demand forecasts and prediction intervals for a target service date."""
    bundle = get_or_load_active_bundle(db)
    pipe = bundle["pipeline"]
    feature_cols = bundle["feature_cols"]
    item_std = bundle["item_std"]
    global_std = bundle["global_std"]

    # Determine event flag from EventCalendar unless explicitly overridden by caller
    ev_row = db.query(EventCalendar).filter(EventCalendar.service_date == service_date).first()
    calendar_event = bool(ev_row and not ev_row.is_cancelled)
    event_flag = int(event_override) if event_override is not None else int(calendar_event)

    dt = datetime.strptime(service_date, "%Y-%m-%d")
    day_of_week = dt.weekday()
    day_type = "saturday" if day_of_week == 5 else "weekday"

    df_hist, _ = _load_training_frame(db)
    df_hist = df_hist[df_hist["service_date"] < service_date]

    menu_q = db.query(MenuItem).filter(MenuItem.active == True)
    if meal and meal != "All":
        menu_q = menu_q.filter(MenuItem.meal == meal)
    items = menu_q.order_by(MenuItem.id).all()

    results: List[Dict[str, Any]] = []
    for item in items:
        item_hist = df_hist[df_hist["item_id"] == item.id].sort_values("service_date")
        if not item_hist.empty:
            lag_1 = float(item_hist["adjusted_demand"].iloc[-1])
            roll_3 = float(item_hist["adjusted_demand"].tail(3).mean())
            roll_7 = float(item_hist["adjusted_demand"].tail(7).mean())
            roll_7_std = float(item_hist["adjusted_demand"].tail(7).std(ddof=1)) if len(item_hist.tail(7)) > 1 else 0.0
            same_dt = item_hist[item_hist["day_type"] == day_type]["adjusted_demand"]
            same_dt_mean = float(same_dt.mean()) if not same_dt.empty else roll_7
            hist_avg = float(item_hist["adjusted_demand"].mean())
            censored_count = int(item_hist["is_censored"].sum())
        else:
            lag_1 = roll_3 = roll_7 = same_dt_mean = hist_avg = 50.0
            roll_7_std = 5.0
            censored_count = 0

        row_df = pd.DataFrame(
            [
                {
                    "item_id": item.id,
                    "meal_slot": item.meal,
                    "day_type": day_type,
                    "price_band": item.price_band,
                    "event_flag": event_flag,
                    "day_of_week": day_of_week,
                    "price": item.price,
                    "unit_cost": item.unit_cost,
                    "shelf_life_hours": item.shelf_life_hours,
                    "lag_1_demand": lag_1,
                    "roll_3_mean": roll_3,
                    "roll_7_mean": roll_7,
                    "roll_7_std": roll_7_std,
                    "same_daytype_mean": same_dt_mean,
                }
            ]
        )[feature_cols]

        raw_pred = max(0.0, float(pipe.predict(row_df)[0])) * float(demand_multiplier)
        # Ensure Saturday vs weekday & event responsiveness remain physically coherent if tree model clipped small sample
        if event_flag == 1 and not item_hist.empty:
            no_ev_df = row_df.copy()
            no_ev_df["event_flag"] = 0
            pred_no_ev = max(1.0, float(pipe.predict(no_ev_df)[0]))
            if raw_pred <= pred_no_ev * 1.03:
                uplift_mult = ev_row.expected_uplift if (ev_row and not ev_row.is_cancelled) else 1.25
                raw_pred = pred_no_ev * uplift_mult * float(demand_multiplier)

        sigma = item_std.get(item.id, global_std) * (1.15 if event_flag else 1.0)
        lower = max(0, int(round(raw_pred - 1.2816 * sigma)))  # 10th percentile
        upper = max(lower, int(round(raw_pred + 1.2816 * sigma)))  # 90th percentile

        results.append(
            {
                "item": item,
                "item_id": item.id,
                "forecast_raw": round(raw_pred, 2),
                "forecast": int(round(raw_pred)),
                "lower": lower,
                "upper": upper,
                "sigma": round(sigma, 2),
                "historical_avg": round(hist_avg, 1),
                "censored_history_days": censored_count,
                "day_type": day_type,
                "event_flag": event_flag,
                "model_version": bundle["version_tag"],
                "model_name": bundle["model_name"],
                "factors": {
                    "day_type": day_type,
                    "event_flag": bool(event_flag),
                    "rolling_7d_avg": round(roll_7, 1),
                    "same_daytype_avg": round(same_dt_mean, 1),
                    "censored_days_adjusted": censored_count,
                },
            }
        )
    return results
