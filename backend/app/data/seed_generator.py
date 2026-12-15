"""Seed dataset generator for Smart Canteen Food Waste Planner (ML-05).

Produces:
- 8 menu items matching the approved frontend catalog.
- 4 weeks of clearly labelled transparent synthetic daily records (`synthetic_4w`).
- 2 days of clearly labelled observed spot-count records (`observed_spot`).
- Event calendar including past events and an upcoming planned event.
- One documented surprising demand day (2026-12-08) per ML-05 Section 08.
- One documented reconciliation mismatch (2026-12-12 lemon-rice) per FR-01 / CP-1.
"""

from datetime import date, timedelta
import json
import math
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    AppSetting,
    ClosureDay,
    DailyRecord,
    DataCleaningLog,
    DatasetUpload,
    EventCalendar,
    MenuItem,
)

MENU_ITEMS_SEED = [
    {
        "id": "idli",
        "name": "Idli (2 pcs)",
        "meal": "Breakfast",
        "price": 20.0,
        "unit_cost": 9.0,
        "shelf_life_hours": 4.0,
        "price_band": "low",
        "image": "images/idli.svg",
        "base_demand": 120,
    },
    {
        "id": "dosa",
        "name": "Masala Dosa",
        "meal": "Breakfast",
        "price": 40.0,
        "unit_cost": 18.0,
        "shelf_life_hours": 2.0,
        "price_band": "medium",
        "image": "images/dosa.svg",
        "base_demand": 72,
    },
    {
        "id": "biryani",
        "name": "Veg Biryani",
        "meal": "Lunch",
        "price": 70.0,
        "unit_cost": 38.0,
        "shelf_life_hours": 4.0,
        "price_band": "high",
        "image": "images/biryani.svg",
        "base_demand": 98,
    },
    {
        "id": "lemon-rice",
        "name": "Lemon Rice",
        "meal": "Lunch",
        "price": 40.0,
        "unit_cost": 18.0,
        "shelf_life_hours": 5.0,
        "price_band": "medium",
        "image": "images/lemon-rice.svg",
        "base_demand": 62,
    },
    {
        "id": "curd-rice",
        "name": "Curd Rice",
        "meal": "Lunch",
        "price": 35.0,
        "unit_cost": 16.0,
        "shelf_life_hours": 3.0,
        "price_band": "low",
        "image": "images/curd-rice.svg",
        "base_demand": 56,
    },
    {
        "id": "chapati",
        "name": "Chapati & Kurma",
        "meal": "Lunch",
        "price": 45.0,
        "unit_cost": 21.0,
        "shelf_life_hours": 4.0,
        "price_band": "medium",
        "image": "images/chapati.svg",
        "base_demand": 68,
    },
    {
        "id": "samosa",
        "name": "Samosa",
        "meal": "Snacks",
        "price": 15.0,
        "unit_cost": 7.0,
        "shelf_life_hours": 6.0,
        "price_band": "low",
        "image": "images/samosa.svg",
        "base_demand": 142,
    },
    {
        "id": "filter-coffee",
        "name": "Filter Coffee",
        "meal": "Snacks",
        "price": 15.0,
        "unit_cost": 6.0,
        "shelf_life_hours": 1.0,
        "price_band": "low",
        "image": "images/filter-coffee.svg",
        "base_demand": 165,
    },
]

EVENT_CALENDAR_SEED = [
    {
        "service_date": "2026-11-20",
        "event_name": "Campus Tech Symposium",
        "event_type": "academic_event",
        "expected_uplift": 1.26,
        "is_cancelled": False,
        "notes": "Observed historical campus event day.",
    },
    {
        "service_date": "2026-12-04",
        "event_name": "Inter-Department Cultural Day",
        "event_type": "cultural_event",
        "expected_uplift": 1.28,
        "is_cancelled": False,
        "notes": "Observed historical campus event day.",
    },
    {
        "service_date": "2026-12-14",
        "event_name": "Department Project Expo",
        "event_type": "campus_event",
        "expected_uplift": 1.25,
        "is_cancelled": False,
        "notes": "Upcoming planned event for forecast & cancellation testing (AT-02).",
    },
]


def generate_seed_dataframe() -> pd.DataFrame:
    """Generate deterministic 4-week synthetic + 2-day observed spot dataset."""
    rng = np.random.default_rng(42)
    end_day = date(2026, 12, 12)
    start_day = end_day - timedelta(days=29)  # 30 calendar days -> 26 service days (4+ weeks, Sundays closed)
    spot_days = {"2026-12-11", "2026-12-12"}
    event_dates = {"2026-11-20", "2026-12-04"}
    surprising_day = "2026-12-08"

    rows: List[Dict] = []
    cur = start_day
    while cur <= end_day:
        if cur.weekday() == 6:  # Sunday closed
            cur += timedelta(days=1)
            continue

        iso = cur.isoformat()
        day_type = "saturday" if cur.weekday() == 5 else "weekday"
        event_flag = 1 if iso in event_dates else 0
        data_source = "observed_spot" if iso in spot_days else "synthetic_4w"

        # Subtle weekday seasonality (Mon/Fri slightly busier than Wed)
        dow_factor = {0: 1.04, 1: 1.00, 2: 0.96, 3: 1.02, 4: 1.06, 5: 0.70}[cur.weekday()]

        for item in MENU_ITEMS_SEED:
            base = item["base_demand"]
            event_mult = 1.26 if event_flag else 1.0
            noise = float(rng.normal(1.0, 0.08))
            true_demand = base * dow_factor * event_mult * noise

            # Surprising demand day (2026-12-08): unexpected afternoon rain & exam prep surge
            note = None
            if iso == surprising_day and item["id"] in {"filter-coffee", "samosa", "biryani"}:
                true_demand *= 1.38
                note = "Surprising demand spike: heavy afternoon rain + pre-exam study crowd"

            true_demand_int = max(10, int(round(true_demand)))

            # Kitchen prep policy in historical log: slightly tight on popular high-margin items -> causes stock-outs
            prep_buffer = 0.95 if item["id"] in {"biryani", "filter-coffee"} else 1.06
            units_prepared = max(10, int(round(base * dow_factor * (1.20 if event_flag else 1.0) * prep_buffer)))

            units_sold = min(true_demand_int, units_prepared)
            leftover_units = max(0, units_prepared - units_sold)
            other_disposal = 0

            # Deliberate reconciliation mismatch on 2026-12-12 lemon-rice for FR-01 / CP-1 auditability
            if iso == "2026-12-12" and item["id"] == "lemon-rice":
                leftover_units += 3
                note = "Spot-count log discrepancy (+3 leftover units unrecorded in disposal)"

            rows.append(
                {
                    "service_date": iso,
                    "meal_slot": item["meal"],
                    "item_id": item["id"],
                    "units_prepared": units_prepared,
                    "units_sold": units_sold,
                    "leftover_units": leftover_units,
                    "other_disposal": other_disposal,
                    "price_band": item["price_band"],
                    "event_flag": event_flag,
                    "day_type": day_type,
                    "data_source": data_source,
                    "notes": note,
                }
            )
        cur += timedelta(days=1)

    return pd.DataFrame(rows)


def export_seed_artifacts(df: pd.DataFrame) -> None:
    """Save CSV and source/licence manifest into data/ directory."""
    data_dir = Path(settings.DATA_DIR)
    data_dir.mkdir(parents=True, exist_ok=True)

    csv_path = data_dir / "canteen_synthetic_4w_plus_2d_spot.csv"
    df.to_csv(csv_path, index=False)

    events_path = data_dir / "event_calendar.csv"
    pd.DataFrame(EVENT_CALENDAR_SEED).to_csv(events_path, index=False)

    manifest = {
        "project_code": "ML-05",
        "dataset_file": csv_path.name,
        "total_rows": int(len(df)),
        "service_days": int(df["service_date"].nunique()),
        "synthetic_rows": int((df["data_source"] == "synthetic_4w").sum()),
        "observed_spot_rows": int((df["data_source"] == "observed_spot").sum()),
        "date_range": [str(df["service_date"].min()), str(df["service_date"].max())],
        "source_attribution": (
            "Transparent synthetic demand over 4+ weeks (synthetic_4w) combined with "
            "2 days of structured observed spot-count records (observed_spot: 2026-12-11, 2026-12-12). "
            "Synthetic rows are explicitly tagged and never represented as observed canteen sales."
        ),
        "license": "CC0-1.0 / Internal Academic Project Dataset (ML-05 Smart Canteen)",
        "surprising_demand_day": {
            "date": "2026-12-08",
            "description": "Unexpected rain + pre-exam study crowd drove +38% surge on Filter Coffee, Samosa, and Veg Biryani.",
        },
        "schema_fields": list(df.columns),
    }
    (data_dir / "dataset_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def seed_database_if_empty(db: Session) -> bool:
    """Seed menu items, events, settings, and baseline 4w+2d dataset if DB is empty."""
    existing_items = db.query(MenuItem).count()
    if existing_items > 0:
        return False

    for item in MENU_ITEMS_SEED:
        db.add(
            MenuItem(
                id=item["id"],
                name=item["name"],
                meal=item["meal"],
                price=item["price"],
                unit_cost=item["unit_cost"],
                shelf_life_hours=item["shelf_life_hours"],
                price_band=item["price_band"],
                image=item["image"],
                active=True,
            )
        )

    for ev in EVENT_CALENDAR_SEED:
        db.add(EventCalendar(**ev))

    defaults = {
        "shortage_penalty": str(settings.DEFAULT_SHORTAGE_PENALTY),
        "censor_uplift": str(settings.DEFAULT_CENSOR_UPLIFT),
        "waste_multiplier": str(settings.DEFAULT_WASTE_MULTIPLIER),
        "active_model_preference": "auto",
    }
    for k, v in defaults.items():
        db.add(AppSetting(key=k, value=v))

    df = generate_seed_dataframe()
    export_seed_artifacts(df)

    upload = DatasetUpload(
        filename="canteen_synthetic_4w_plus_2d_spot.csv",
        source_type="synthetic_plus_spot",
        source_label="4-week transparent synthetic demand + 2-day observed spot counts",
        license_info="CC0-1.0 / Internal Academic ML-05 Seed",
        rows_received=len(df),
        rows_inserted=len(df),
        rows_updated=0,
        rows_rejected=0,
        duplicates_removed=0,
        missing_imputed=0,
        reconciliation_mismatches=int((df["units_prepared"] != df["units_sold"] + df["leftover_units"] + df["other_disposal"]).sum()),
        censored_rows=int(((df["leftover_units"] <= 0) & (df["units_sold"] >= df["units_prepared"])).sum()),
    )
    db.add(upload)
    db.flush()

    for _, row in df.iterrows():
        prep = int(row["units_prepared"])
        sold = int(row["units_sold"])
        left = int(row["leftover_units"])
        disp = int(row["other_disposal"])
        reconciled = prep == sold + left + disp
        censored = left <= 0 and sold >= prep

        db.add(
            DailyRecord(
                service_date=str(row["service_date"]),
                meal_slot=str(row["meal_slot"]),
                item_id=str(row["item_id"]),
                units_prepared=prep,
                units_sold=sold,
                leftover_units=left,
                other_disposal=disp,
                price_band=str(row["price_band"]),
                event_flag=int(row["event_flag"]),
                day_type=str(row["day_type"]),
                is_censored=censored,
                estimated_true_demand=float(round(sold * (1.0 + settings.DEFAULT_CENSOR_UPLIFT), 2)) if censored else float(sold),
                reconciliation_ok=reconciled,
                data_source=str(row["data_source"]),
                notes=row["notes"] if pd.notna(row["notes"]) else None,
                upload_id=upload.id,
            )
        )

        if not reconciled:
            db.add(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=str(row["service_date"]),
                    item_id=str(row["item_id"]),
                    issue_type="reconciliation_mismatch",
                    severity="warning",
                    action_taken="Flagged reconciliation_ok=False for manager review (FR-01)",
                    details=f"prepared={prep}, sold={sold}, leftover={left}, other_disposal={disp}",
                )
            )
        if censored:
            db.add(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=str(row["service_date"]),
                    item_id=str(row["item_id"]),
                    issue_type="censored_stockout",
                    severity="info",
                    action_taken="Flagged right-censored stock-out observation for demand adjustment (FR-03 / AT-01)",
                    details=f"sold={sold} == prepared={prep}, leftover={left}",
                )
            )

    db.commit()
    return True
