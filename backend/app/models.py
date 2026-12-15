from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class MenuItem(Base):
    __tablename__ = "menu_items"

    id = Column(String(64), primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    meal = Column(String(32), nullable=False)  # Breakfast, Lunch, Snacks
    price = Column(Float, nullable=False)
    unit_cost = Column(Float, nullable=False)
    shelf_life_hours = Column(Float, nullable=False)
    price_band = Column(String(24), nullable=False, default="medium")  # low, medium, high
    image = Column(String(255), nullable=False, default="images/idli.svg")
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    records = relationship("DailyRecord", back_populates="item", cascade="all, delete-orphan")


class DatasetUpload(Base):
    __tablename__ = "dataset_uploads"

    id = Column(Integer, primary_key=True, autoincrement=True)
    filename = Column(String(255), nullable=False)
    source_type = Column(String(64), nullable=False)  # synthetic_plus_spot, csv_upload, canteen_log
    source_label = Column(String(255), nullable=False)
    license_info = Column(String(255), nullable=False, default="Internal synthetic / user-supplied")
    rows_received = Column(Integer, nullable=False, default=0)
    rows_inserted = Column(Integer, nullable=False, default=0)
    rows_updated = Column(Integer, nullable=False, default=0)
    rows_rejected = Column(Integer, nullable=False, default=0)
    duplicates_removed = Column(Integer, nullable=False, default=0)
    missing_imputed = Column(Integer, nullable=False, default=0)
    reconciliation_mismatches = Column(Integer, nullable=False, default=0)
    censored_rows = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class DailyRecord(Base):
    __tablename__ = "daily_records"
    __table_args__ = (UniqueConstraint("service_date", "meal_slot", "item_id", name="uq_service_slot_item"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    service_date = Column(String(10), nullable=False, index=True)  # YYYY-MM-DD
    meal_slot = Column(String(32), nullable=False)
    item_id = Column(String(64), ForeignKey("menu_items.id", ondelete="CASCADE"), nullable=False, index=True)
    units_prepared = Column(Integer, nullable=False)
    units_sold = Column(Integer, nullable=False)
    leftover_units = Column(Integer, nullable=False)
    other_disposal = Column(Integer, nullable=False, default=0)
    price_band = Column(String(24), nullable=False, default="medium")
    event_flag = Column(Integer, nullable=False, default=0)
    day_type = Column(String(24), nullable=False, default="weekday")  # weekday, saturday, holiday_eve
    is_censored = Column(Boolean, nullable=False, default=False)
    estimated_true_demand = Column(Float, nullable=True)
    reconciliation_ok = Column(Boolean, nullable=False, default=True)
    data_source = Column(String(64), nullable=False, default="synthetic_4w")  # synthetic_4w | observed_spot | csv_upload
    notes = Column(String(255), nullable=True)
    upload_id = Column(Integer, ForeignKey("dataset_uploads.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    item = relationship("MenuItem", back_populates="records")


class DataCleaningLog(Base):
    __tablename__ = "data_cleaning_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    upload_id = Column(Integer, ForeignKey("dataset_uploads.id", ondelete="CASCADE"), nullable=True)
    service_date = Column(String(10), nullable=True)
    item_id = Column(String(64), nullable=True)
    issue_type = Column(String(64), nullable=False)  # missing_value, duplicate, reconciliation_mismatch, censored_stockout, type_coercion, invalid_row
    severity = Column(String(16), nullable=False, default="warning")  # info, warning, error
    action_taken = Column(String(255), nullable=False)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class ClosureDay(Base):
    __tablename__ = "closure_days"

    service_date = Column(String(10), primary_key=True)
    reason = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class EventCalendar(Base):
    __tablename__ = "event_calendar"

    service_date = Column(String(10), primary_key=True)
    event_name = Column(String(160), nullable=False)
    event_type = Column(String(64), nullable=False, default="campus_event")
    expected_uplift = Column(Float, nullable=False, default=1.25)
    is_cancelled = Column(Boolean, nullable=False, default=False)
    notes = Column(String(255), nullable=True)


class ModelVersion(Base):
    __tablename__ = "model_versions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    version_tag = Column(String(64), unique=True, nullable=False)
    model_name = Column(String(64), nullable=False)
    artifact_path = Column(String(255), nullable=False)
    censoring_method = Column(String(64), nullable=False)
    train_rows = Column(Integer, nullable=False)
    val_rows = Column(Integer, nullable=False)
    test_rows = Column(Integer, nullable=False)
    mae = Column(Float, nullable=False)
    rmse = Column(Float, nullable=False)
    mape = Column(Float, nullable=False)
    baseline_mae = Column(Float, nullable=False)
    baseline_rmse = Column(Float, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    metrics_json = Column(Text, nullable=False)
    artifact_blob = Column(LargeBinary, nullable=True)
    trained_at = Column(DateTime(timezone=True), default=utcnow)


class ExperimentResult(Base):
    __tablename__ = "experiment_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    model_version_id = Column(Integer, ForeignKey("model_versions.id", ondelete="CASCADE"), nullable=True)
    candidate_name = Column(String(64), nullable=False)
    split_name = Column(String(24), nullable=False)  # validation | test
    mae = Column(Float, nullable=False)
    rmse = Column(Float, nullable=False)
    mape = Column(Float, nullable=False)
    r2 = Column(Float, nullable=False)
    hyperparameters_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime(timezone=True), default=utcnow)


class ForecastRecord(Base):
    __tablename__ = "forecast_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    service_date = Column(String(10), nullable=False, index=True)
    item_id = Column(String(64), ForeignKey("menu_items.id", ondelete="CASCADE"), nullable=False, index=True)
    model_version_tag = Column(String(64), nullable=False)
    event_flag = Column(Integer, nullable=False, default=0)
    shortage_penalty = Column(Float, nullable=False, default=1.0)
    forecast_demand = Column(Float, nullable=False)
    lower_bound = Column(Integer, nullable=False)
    upper_bound = Column(Integer, nullable=False)
    recommended_qty = Column(Integer, nullable=False)
    expected_waste_units = Column(Float, nullable=False, default=0.0)
    expected_lost_units = Column(Float, nullable=False, default=0.0)
    stockout_risk = Column(Float, nullable=False, default=0.0)
    factors_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime(timezone=True), default=utcnow)


class ManagerOverride(Base):
    __tablename__ = "manager_overrides"
    __table_args__ = (UniqueConstraint("service_date", "item_id", name="uq_override_date_item"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    service_date = Column(String(10), nullable=False, index=True)
    item_id = Column(String(64), ForeignKey("menu_items.id", ondelete="CASCADE"), nullable=False)
    original_recommended = Column(Integer, nullable=False)
    override_quantity = Column(Integer, nullable=False)
    reason = Column(String(255), nullable=False, default="")
    estimated_cost_delta = Column(Float, nullable=False, default=0.0)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ManagerOverrideHistory(Base):
    __tablename__ = "manager_override_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    service_date = Column(String(10), nullable=False, index=True)
    item_id = Column(String(64), ForeignKey("menu_items.id", ondelete="CASCADE"), nullable=False)
    original_recommended = Column(Integer, nullable=False)
    override_quantity = Column(Integer, nullable=False)
    reason = Column(String(255), nullable=False, default="")
    estimated_cost_delta = Column(Float, nullable=False, default=0.0)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key = Column(String(64), primary_key=True)
    value = Column(String(255), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
