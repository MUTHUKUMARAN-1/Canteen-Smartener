"""Centralized FastAPI router for Smart Canteen Food Waste Planner (ML-05)."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import (
    AppSetting,
    ClosureDay,
    DailyRecord,
    DataCleaningLog,
    DatasetUpload,
    EventCalendar,
    ForecastRecord,
    ManagerOverride,
    ManagerOverrideHistory,
    MenuItem,
    ModelVersion,
)
from app.schemas import (
    ClosuresSaveRequest,
    DailyRecordOut,
    MenuItemCreate,
    MenuItemOut,
    OverridesSaveRequest,
    SettingsUpdateRequest,
    SimulateRequest,
)
from app.services.eda import run_eda
from app.services.ingestion import CSVValidationError, ingest_csv_bytes
from app.services.ml_pipeline import get_or_load_active_bundle, train_and_evaluate
from app.services.optimizer import evaluate_all_items_three_policies, get_recommendations, simulate_three_policies
from app.services.reporting import generate_all_reports, run_acceptance_checks

router = APIRouter()


@router.get("/menu", response_model=List[MenuItemOut])
def get_menu(db: Session = Depends(get_db)):
    items = db.query(MenuItem).filter(MenuItem.active == True).order_by(MenuItem.meal, MenuItem.id).all()
    return [
        MenuItemOut(
            id=m.id,
            name=m.name,
            meal=m.meal,
            price=m.price,
            unit_cost=m.unit_cost,
            shelf_life_hours=m.shelf_life_hours,
            price_band=m.price_band,
            image=m.image,
        )
        for m in items
    ]


@router.post("/menu", response_model=MenuItemOut, status_code=201)
def create_or_update_menu_item(payload: MenuItemCreate, db: Session = Depends(get_db)):
    existing = db.query(MenuItem).filter(MenuItem.id == payload.id).first()
    if existing:
        existing.name = payload.name
        existing.meal = payload.meal
        existing.price = payload.price
        existing.unit_cost = payload.unit_cost
        existing.shelf_life_hours = payload.shelf_life_hours
        existing.price_band = payload.price_band
        existing.image = payload.image
        existing.active = True
        db.commit()
        db.refresh(existing)
        return MenuItemOut(**payload.model_dump())

    item = MenuItem(**payload.model_dump(), active=True)
    db.add(item)
    db.commit()
    return MenuItemOut(**payload.model_dump())


@router.get("/records", response_model=List[DailyRecordOut])
def get_records(
    include_closed: bool = Query(default=True),
    db: Session = Depends(get_db),
):
    closed = {c.service_date for c in db.query(ClosureDay).all()}
    rows = db.query(DailyRecord).order_by(DailyRecord.service_date, DailyRecord.item_id).all()
    out = []
    for r in rows:
        if not include_closed and r.service_date in closed:
            continue
        out.append(
            DailyRecordOut(
                service_date=r.service_date,
                meal_slot=r.meal_slot,
                item_id=r.item_id,
                units_prepared=r.units_prepared,
                units_sold=r.units_sold,
                leftover_units=r.leftover_units,
                other_disposal=r.other_disposal,
                price_band=r.price_band,
                event_flag=r.event_flag,
                day_type=r.day_type,
                is_censored=bool(r.is_censored),
                estimated_true_demand=r.estimated_true_demand,
                reconciliation_ok=bool(r.reconciliation_ok),
                data_source=r.data_source,
            )
        )
    return out


@router.post("/records/upload")
async def upload_records_csv(
    file: UploadFile = File(...),
    source_label: str = Query(default="User CSV Upload"),
    db: Session = Depends(get_db),
):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Please upload a valid .csv file.")
    content = await file.read()
    setting = db.query(AppSetting).filter(AppSetting.key == "censor_uplift").first()
    uplift = float(setting.value) if setting else settings.DEFAULT_CENSOR_UPLIFT

    try:
        summary = ingest_csv_bytes(
            db=db,
            content=content,
            filename=file.filename,
            source_label=source_label,
            source_type="csv_upload",
            censor_uplift=uplift,
        )
    except CSVValidationError as exc:
        raise HTTPException(status_code=422, detail={"message": str(exc), "details": exc.details})

    return {"status": "ok", "summary": summary}


@router.get("/cleaning-logs")
def get_cleaning_logs(limit: int = Query(default=50, ge=1, le=300), db: Session = Depends(get_db)):
    uploads = db.query(DatasetUpload).order_by(DatasetUpload.id.desc()).limit(10).all()
    logs = db.query(DataCleaningLog).order_by(DataCleaningLog.id.desc()).limit(limit).all()
    return {
        "uploads": [
            {
                "id": u.id,
                "filename": u.filename,
                "source_type": u.source_type,
                "source_label": u.source_label,
                "license_info": u.license_info,
                "rows_received": u.rows_received,
                "rows_inserted": u.rows_inserted,
                "rows_updated": u.rows_updated,
                "rows_rejected": u.rows_rejected,
                "duplicates_removed": u.duplicates_removed,
                "missing_imputed": u.missing_imputed,
                "reconciliation_mismatches": u.reconciliation_mismatches,
                "censored_rows": u.censored_rows,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in uploads
        ],
        "logs": [
            {
                "id": l.id,
                "service_date": l.service_date,
                "item_id": l.item_id,
                "issue_type": l.issue_type,
                "severity": l.severity,
                "action_taken": l.action_taken,
                "details": l.details,
            }
            for l in logs
        ],
    }


@router.get("/forecast")
def get_forecast(
    date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    meal: str = Query(default="All"),
    event: Optional[int] = Query(default=None),
    penalty: Optional[float] = Query(default=None, ge=0.25, le=10.0),
    waste_multiplier: Optional[float] = Query(default=None, ge=0.5, le=3.0),
    demand_multiplier: float = Query(default=1.0, ge=0.5, le=2.0),
    save_history: bool = Query(default=True),
    db: Session = Depends(get_db),
):
    event_override = None if event is None else bool(event)
    try:
        recs = get_recommendations(
            db=db,
            service_date=date,
            meal=meal,
            event_override=event_override,
            penalty=penalty,
            waste_multiplier=waste_multiplier,
            demand_multiplier=demand_multiplier,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if save_history and recs:
        for r in recs:
            db.add(
                ForecastRecord(
                    service_date=date,
                    item_id=r["item_id"],
                    model_version_tag=r["model_version"],
                    event_flag=int(r["factors"].get("event_flag", False)),
                    shortage_penalty=float(r["factors"].get("shortage_penalty", 1.0)),
                    forecast_demand=r["forecast_raw"],
                    lower_bound=r["lower"],
                    upper_bound=r["upper"],
                    recommended_qty=r["recommended"],
                    expected_waste_units=r["expected_leftover"],
                    expected_lost_units=0.0,
                    stockout_risk=r["stockout_risk"],
                    factors_json=json.dumps(r["factors"]),
                )
            )
        db.commit()

    return recs


@router.get("/forecast/history")
def get_forecast_history(limit: int = Query(default=40, ge=1, le=200), db: Session = Depends(get_db)):
    rows = db.query(ForecastRecord).order_by(ForecastRecord.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "service_date": r.service_date,
            "item_id": r.item_id,
            "model_version": r.model_version_tag,
            "event_flag": r.event_flag,
            "shortage_penalty": r.shortage_penalty,
            "forecast_demand": r.forecast_demand,
            "lower": r.lower_bound,
            "upper": r.upper_bound,
            "recommended": r.recommended_qty,
            "stockout_risk": r.stockout_risk,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/simulate")
def post_simulate(payload: SimulateRequest, db: Session = Depends(get_db)):
    try:
        return simulate_three_policies(
            db=db,
            item_id=payload.item_id,
            service_date=payload.date,
            event_override=payload.event,
            penalty=payload.penalty,
            demand_multiplier=payload.demand_multiplier,
            waste_multiplier=payload.waste_multiplier,
            perishability_hours=payload.perishability_hours,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/policies/evaluate")
def get_policies_evaluation(penalty: float = Query(default=1.0, ge=0.25, le=10.0), db: Session = Depends(get_db)):
    return evaluate_all_items_three_policies(db, penalty=penalty)


@router.get("/overrides")
def get_overrides(date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"), db: Session = Depends(get_db)):
    rows = db.query(ManagerOverride).filter(ManagerOverride.service_date == date).all()
    return {
        r.item_id: {
            "quantity": r.override_quantity,
            "reason": r.reason,
            "original": r.original_recommended,
            "cost_delta": r.estimated_cost_delta,
        }
        for r in rows
    }


@router.post("/overrides")
def save_overrides(payload: OverridesSaveRequest, db: Session = Depends(get_db)):
    items_map = {m.id: m for m in db.query(MenuItem).all()}
    # Replace active overrides for that date while preserving audit history!
    db.query(ManagerOverride).filter(ManagerOverride.service_date == payload.date).delete()

    saved_count = 0
    for item_id, entry in payload.items.items():
        m = items_map.get(item_id)
        if not m:
            continue
        delta_units = entry.quantity - entry.original
        # Positive delta increases ingredient cost exposure; negative increases stock-out risk exposure
        cost_delta = round(delta_units * m.unit_cost, 2)
        db.add(
            ManagerOverride(
                service_date=payload.date,
                item_id=item_id,
                original_recommended=entry.original,
                override_quantity=entry.quantity,
                reason=entry.reason,
                estimated_cost_delta=cost_delta,
            )
        )
        db.add(
            ManagerOverrideHistory(
                service_date=payload.date,
                item_id=item_id,
                original_recommended=entry.original,
                override_quantity=entry.quantity,
                reason=entry.reason,
                estimated_cost_delta=cost_delta,
            )
        )
        saved_count += 1
    db.commit()
    return {"status": "saved", "date": payload.date, "count": saved_count}


@router.get("/overrides/history")
def get_overrides_history(limit: int = Query(default=40, ge=1, le=200), db: Session = Depends(get_db)):
    items_map = {m.id: m.name for m in db.query(MenuItem).all()}
    rows = db.query(ManagerOverrideHistory).order_by(ManagerOverrideHistory.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "service_date": r.service_date,
            "item_id": r.item_id,
            "item_name": items_map.get(r.item_id, r.item_id),
            "original": r.original_recommended,
            "quantity": r.override_quantity,
            "delta": r.override_quantity - r.original_recommended,
            "reason": r.reason,
            "estimated_cost_delta": r.estimated_cost_delta,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.get("/closures")
def get_closures(db: Session = Depends(get_db)):
    rows = db.query(ClosureDay).order_by(ClosureDay.service_date).all()
    return [r.service_date for r in rows]


@router.post("/closures")
def save_closures(payload: ClosuresSaveRequest, db: Session = Depends(get_db)):
    db.query(ClosureDay).delete()
    clean_dates = sorted({d.strip() for d in payload.dates if d.strip()})
    for d in clean_dates:
        db.add(ClosureDay(service_date=d, reason="Manager-marked unusual closure day (NFR-03)"))
    db.commit()
    return {"status": "saved", "dates": clean_dates}


@router.get("/events")
def get_events(db: Session = Depends(get_db)):
    rows = db.query(EventCalendar).order_by(EventCalendar.service_date).all()
    return [
        {
            "service_date": r.service_date,
            "event_name": r.event_name,
            "event_type": r.event_type,
            "expected_uplift": r.expected_uplift,
            "is_cancelled": bool(r.is_cancelled),
            "notes": r.notes,
        }
        for r in rows
    ]


@router.post("/events/{service_date}/toggle")
def toggle_event_cancellation(service_date: str, db: Session = Depends(get_db)):
    ev = db.query(EventCalendar).filter(EventCalendar.service_date == service_date).first()
    if not ev:
        raise HTTPException(status_code=404, detail=f"No event found for {service_date}")
    ev.is_cancelled = not bool(ev.is_cancelled)
    db.commit()
    return {"service_date": ev.service_date, "event_name": ev.event_name, "is_cancelled": ev.is_cancelled}


@router.get("/eda")
def get_eda(db: Session = Depends(get_db)):
    return run_eda(db, generate_plots=True)


@router.get("/model/info")
def get_model_info(db: Session = Depends(get_db)):
    bundle = get_or_load_active_bundle(db)
    versions = db.query(ModelVersion).order_by(ModelVersion.id.desc()).limit(10).all()
    return {
        "active": {
            "version_tag": bundle["version_tag"],
            "model_name": bundle["model_name"],
            "trained_at": bundle["trained_at"],
            "censor_uplift": bundle["censor_uplift"],
            "censoring_audit": bundle["censoring_audit"],
            "metrics": bundle["metrics_summary"],
        },
        "versions": [
            {
                "version_tag": v.version_tag,
                "model_name": v.model_name,
                "mae": v.mae,
                "rmse": v.rmse,
                "mape": v.mape,
                "baseline_mae": v.baseline_mae,
                "baseline_rmse": v.baseline_rmse,
                "is_active": v.is_active,
                "trained_at": v.trained_at.isoformat() if v.trained_at else None,
            }
            for v in versions
        ],
    }


@router.post("/model/train")
def post_train_model(preference: Optional[str] = Query(default=None), db: Session = Depends(get_db)):
    try:
        res = train_and_evaluate(db, force_preference=preference)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "trained", **res}


@router.get("/settings")
def get_settings_endpoint(db: Session = Depends(get_db)):
    rows = {s.key: s.value for s in db.query(AppSetting).all()}
    return {
        "shortage_penalty": float(rows.get("shortage_penalty", settings.DEFAULT_SHORTAGE_PENALTY)),
        "censor_uplift": float(rows.get("censor_uplift", settings.DEFAULT_CENSOR_UPLIFT)),
        "waste_multiplier": float(rows.get("waste_multiplier", settings.DEFAULT_WASTE_MULTIPLIER)),
        "active_model_preference": rows.get("active_model_preference", "auto"),
    }


@router.post("/settings")
def update_settings_endpoint(payload: SettingsUpdateRequest, db: Session = Depends(get_db)):
    updates = {
        "shortage_penalty": str(payload.shortage_penalty),
        "censor_uplift": str(payload.censor_uplift),
        "waste_multiplier": str(payload.waste_multiplier),
        "active_model_preference": payload.active_model_preference,
    }
    for k, v in updates.items():
        row = db.query(AppSetting).filter(AppSetting.key == k).first()
        if row:
            row.value = v
        else:
            db.add(AppSetting(key=k, value=v))
    db.commit()
    return {"status": "saved", "settings": payload.model_dump()}


@router.post("/reports/generate")
def post_generate_reports(db: Session = Depends(get_db)):
    files = generate_all_reports(db)
    return {"status": "generated", "files": {k: Path(v).name for k, v in files.items()}}


@router.get("/reports/list")
def list_reports():
    rep_dir = Path(settings.REPORTS_DIR)
    files = sorted([p.name for p in rep_dir.iterdir() if p.is_file()]) if rep_dir.exists() else []
    figs = sorted([p.name for p in (rep_dir / "figures").iterdir() if p.is_file()]) if (rep_dir / "figures").exists() else []
    return {"files": files, "figures": figs}


@router.get("/reports/acceptance")
def get_acceptance_tests(db: Session = Depends(get_db)):
    return run_acceptance_checks(db)


@router.get("/reports/download/{filename}")
def download_report_file(filename: str, db: Session = Depends(get_db)):
    # Prevent path traversal; regenerate if ephemeral production disk was wiped
    safe_name = Path(filename).name
    target = Path(settings.REPORTS_DIR) / safe_name
    fig_target = Path(settings.REPORTS_DIR) / "figures" / safe_name
    if not target.exists() and not fig_target.exists():
        generate_all_reports(db)
    if target.exists() and target.is_file():
        return FileResponse(target, filename=safe_name)
    if fig_target.exists() and fig_target.is_file():
        return FileResponse(fig_target, filename=safe_name)
    raise HTTPException(status_code=404, detail=f"Report file '{safe_name}' not found.")
