"""CSV dataset ingestion, schema validation, cleaning, duplicate detection, and reconciliation."""

from datetime import datetime
import io
from typing import Any, Dict, List, Tuple

import pandas as pd
from sqlalchemy.orm import Session

from app.config import settings
from app.models import DailyRecord, DataCleaningLog, DatasetUpload, MenuItem

REQUIRED_COLUMNS = {
    "service_date",
    "meal_slot",
    "item_id",
    "units_prepared",
    "units_sold",
    "leftover_units",
    "price_band",
    "event_flag",
    "day_type",
}
VALID_MEALS = {"Breakfast", "Lunch", "Snacks"}
VALID_DAY_TYPES = {"weekday", "saturday", "weekend", "holiday_eve", "special"}
VALID_PRICE_BANDS = {"low", "medium", "high"}


class CSVValidationError(ValueError):
    def __init__(self, message: str, details: List[str] | None = None):
        super().__init__(message)
        self.details = details or []


def _parse_int(val: Any) -> Tuple[int | None, bool]:
    if pd.isna(val) or str(val).strip() == "":
        return None, True
    try:
        num = float(str(val).strip())
        if num < 0 or not num.is_integer():
            return int(round(max(0.0, num))), True
        return int(num), False
    except Exception:
        return None, True


def ingest_csv_bytes(
    db: Session,
    content: bytes,
    filename: str,
    source_label: str = "User CSV Upload",
    source_type: str = "csv_upload",
    license_info: str = "User-supplied canteen / project CSV",
    censor_uplift: float | None = None,
) -> Dict[str, Any]:
    """Validate, clean, reconcile, and persist an uploaded CSV dataset."""
    if not content:
        raise CSVValidationError("Uploaded file is empty.")

    try:
        df = pd.read_csv(io.BytesIO(content))
    except Exception as exc:
        raise CSVValidationError(f"Unable to parse CSV file: {exc}")

    df.columns = [str(c).strip().lower() for c in df.columns]
    missing_cols = sorted(REQUIRED_COLUMNS - set(df.columns))
    if missing_cols:
        raise CSVValidationError(
            f"Missing required column(s): {', '.join(missing_cols)}",
            details=[f"Required columns: {', '.join(sorted(REQUIRED_COLUMNS))}"],
        )

    if df.empty:
        raise CSVValidationError("CSV has header columns but zero data rows.")

    menu_map = {m.id: m for m in db.query(MenuItem).all()}
    uplift = censor_uplift if censor_uplift is not None else settings.DEFAULT_CENSOR_UPLIFT

    upload = DatasetUpload(
        filename=filename,
        source_type=source_type,
        source_label=source_label,
        license_info=license_info,
        rows_received=len(df),
    )
    db.add(upload)
    db.flush()

    logs: List[DataCleaningLog] = []
    seen_keys = set()
    inserted = 0
    updated = 0
    rejected = 0
    duplicates_removed = 0
    missing_imputed = 0
    reconciliation_mismatches = 0
    censored_rows = 0

    for idx, raw in df.iterrows():
        row_num = int(idx) + 2  # 1-based + header
        sdate = str(raw.get("service_date", "")).strip()
        try:
            datetime.strptime(sdate, "%Y-%m-%d")
        except ValueError:
            rejected += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate[:10] if sdate else None,
                    item_id=str(raw.get("item_id", ""))[:64],
                    issue_type="invalid_row",
                    severity="error",
                    action_taken=f"Rejected row {row_num}: invalid service_date '{sdate}' (expected YYYY-MM-DD)",
                )
            )
            continue

        item_id = str(raw.get("item_id", "")).strip()
        if item_id not in menu_map:
            rejected += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id[:64],
                    issue_type="invalid_row",
                    severity="error",
                    action_taken=f"Rejected row {row_num}: unknown item_id '{item_id}'",
                )
            )
            continue

        item_obj = menu_map[item_id]
        meal_slot = str(raw.get("meal_slot", "")).strip().title()
        if meal_slot not in VALID_MEALS:
            meal_slot = item_obj.meal
            missing_imputed += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id,
                    issue_type="missing_value",
                    severity="warning",
                    action_taken=f"Row {row_num}: normalized meal_slot to menu item meal '{meal_slot}'",
                )
            )

        dedup_key = (sdate, meal_slot, item_id)
        if dedup_key in seen_keys:
            duplicates_removed += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id,
                    issue_type="duplicate",
                    severity="warning",
                    action_taken=f"Removed duplicate row {row_num} for ({sdate}, {meal_slot}, {item_id})",
                )
            )
            continue
        seen_keys.add(dedup_key)

        prep, prep_warn = _parse_int(raw.get("units_prepared"))
        sold, sold_warn = _parse_int(raw.get("units_sold"))
        left, left_warn = _parse_int(raw.get("leftover_units"))
        disp, _ = _parse_int(raw.get("other_disposal", 0))
        disp = disp if disp is not None else 0

        # Missing value handling for numeric quantities
        if sold is None and prep is not None and left is not None:
            sold = max(0, prep - left - disp)
            missing_imputed += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id,
                    issue_type="missing_value",
                    severity="warning",
                    action_taken=f"Row {row_num}: imputed missing units_sold={sold} from prepared-leftover-disposal",
                )
            )
        elif left is None and prep is not None and sold is not None:
            left = max(0, prep - sold - disp)
            missing_imputed += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id,
                    issue_type="missing_value",
                    severity="warning",
                    action_taken=f"Row {row_num}: imputed missing leftover_units={left} from prepared-sold-disposal",
                )
            )
        elif prep is None and sold is not None and left is not None:
            prep = sold + left + disp
            missing_imputed += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id,
                    issue_type="missing_value",
                    severity="warning",
                    action_taken=f"Row {row_num}: imputed missing units_prepared={prep} from sold+leftover+disposal",
                )
            )

        if prep is None or sold is None or left is None:
            rejected += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id,
                    issue_type="invalid_row",
                    severity="error",
                    action_taken=f"Rejected row {row_num}: multiple core numeric fields missing or non-numeric",
                )
            )
            continue

        if prep_warn or sold_warn or left_warn:
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id,
                    issue_type="type_coercion",
                    severity="info",
                    action_taken=f"Row {row_num}: coerced/clamped numeric quantity values to non-negative integers",
                )
            )

        price_band = str(raw.get("price_band", "")).strip().lower()
        if price_band not in VALID_PRICE_BANDS:
            price_band = item_obj.price_band
            missing_imputed += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id,
                    issue_type="missing_value",
                    severity="info",
                    action_taken=f"Row {row_num}: defaulted missing/invalid price_band to '{price_band}'",
                )
            )

        ev_raw = raw.get("event_flag", 0)
        if pd.isna(ev_raw) or str(ev_raw).strip() == "":
            event_flag = 0
            missing_imputed += 1
        else:
            event_flag = 1 if str(ev_raw).strip().lower() in {"1", "1.0", "true", "yes"} else 0

        day_type = str(raw.get("day_type", "")).strip().lower()
        if day_type not in VALID_DAY_TYPES:
            weekday = datetime.strptime(sdate, "%Y-%m-%d").weekday()
            day_type = "saturday" if weekday == 5 else "weekday"
            missing_imputed += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id,
                    issue_type="missing_value",
                    severity="info",
                    action_taken=f"Row {row_num}: derived day_type='{day_type}' from service_date",
                )
            )

        reconciled = prep == sold + left + disp
        if not reconciled:
            reconciliation_mismatches += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id,
                    issue_type="reconciliation_mismatch",
                    severity="warning",
                    action_taken="Flagged reconciliation_ok=False (prepared != sold + leftover + other_disposal)",
                    details=f"prepared={prep}, sold={sold}, leftover={left}, other_disposal={disp}",
                )
            )

        censored = left <= 0 and sold >= prep
        if censored:
            censored_rows += 1
            logs.append(
                DataCleaningLog(
                    upload_id=upload.id,
                    service_date=sdate,
                    item_id=item_id,
                    issue_type="censored_stockout",
                    severity="info",
                    action_taken="Flagged right-censored stock-out observation (sold >= prepared, leftover <= 0)",
                )
            )

        est_true = float(round(sold * (1.0 + uplift), 2)) if censored else float(sold)
        row_source = str(raw.get("data_source", "")).strip() or source_type
        notes_val = None if pd.isna(raw.get("notes")) else str(raw.get("notes"))[:255]

        existing = (
            db.query(DailyRecord)
            .filter(
                DailyRecord.service_date == sdate,
                DailyRecord.meal_slot == meal_slot,
                DailyRecord.item_id == item_id,
            )
            .first()
        )
        if existing:
            existing.units_prepared = prep
            existing.units_sold = sold
            existing.leftover_units = left
            existing.other_disposal = disp
            existing.price_band = price_band
            existing.event_flag = event_flag
            existing.day_type = day_type
            existing.is_censored = censored
            existing.estimated_true_demand = est_true
            existing.reconciliation_ok = reconciled
            existing.data_source = row_source
            existing.notes = notes_val
            existing.upload_id = upload.id
            updated += 1
        else:
            db.add(
                DailyRecord(
                    service_date=sdate,
                    meal_slot=meal_slot,
                    item_id=item_id,
                    units_prepared=prep,
                    units_sold=sold,
                    leftover_units=left,
                    other_disposal=disp,
                    price_band=price_band,
                    event_flag=event_flag,
                    day_type=day_type,
                    is_censored=censored,
                    estimated_true_demand=est_true,
                    reconciliation_ok=reconciled,
                    data_source=row_source,
                    notes=notes_val,
                    upload_id=upload.id,
                )
            )
            inserted += 1

    upload.rows_inserted = inserted
    upload.rows_updated = updated
    upload.rows_rejected = rejected
    upload.duplicates_removed = duplicates_removed
    upload.missing_imputed = missing_imputed
    upload.reconciliation_mismatches = reconciliation_mismatches
    upload.censored_rows = censored_rows

    if logs:
        db.add_all(logs)
    db.commit()

    return {
        "upload_id": upload.id,
        "filename": filename,
        "source_type": source_type,
        "source_label": source_label,
        "rows_received": upload.rows_received,
        "rows_inserted": inserted,
        "rows_updated": updated,
        "rows_rejected": rejected,
        "duplicates_removed": duplicates_removed,
        "missing_imputed": missing_imputed,
        "reconciliation_mismatches": reconciliation_mismatches,
        "censored_rows": censored_rows,
        "cleaning_events_logged": len(logs),
    }
