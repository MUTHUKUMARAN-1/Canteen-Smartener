"""Comprehensive backend, ML, ingestion, optimization, and acceptance test suite (AT-01, AT-02, AT-03)."""

import os
from pathlib import Path
import sys
import tempfile

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

# Isolate test DB & artifacts inside a temporary directory
_TMP = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP.name) / 'test_canteen.db'}"
os.environ["MODEL_DIR"] = str(Path(_TMP.name) / "models")
os.environ["REPORTS_DIR"] = str(Path(_TMP.name) / "reports")
os.environ["DATA_DIR"] = str(Path(_TMP.name) / "data")

from fastapi.testclient import TestClient  # noqa: E402
from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c
    engine.dispose()


def test_health_and_seed_data(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"] is True
    assert body["model_version"].startswith("v")

    menu = client.get("/api/menu").json()
    assert len(menu) == 8

    records = client.get("/api/records").json()
    # 26 open service days * 8 items = 208 records (4+ weeks synthetic + 2 days observed spot)
    assert len(records) >= 200
    sources = {rec["data_source"] for rec in records}
    assert "synthetic_4w" in sources
    assert "observed_spot" in sources


def test_at01_stockout_censoring(client):
    """AT-01: Best-selling item sells out early -> model cannot treat observed sales as unconstrained demand."""
    acc = client.get("/api/reports/acceptance").json()
    assert acc["AT-01"]["passed"] is True
    assert acc["AT-01"]["censored_rows_detected"] > 0
    assert acc["AT-01"]["censor_adjusted_mean_pred"] > acc["AT-01"]["naive_model_mean_pred"]


def test_at02_event_cancellation(client):
    """AT-02: Planned event gets cancelled -> forecast & prep recommendations respond."""
    r_ev = client.get("/api/forecast?date=2026-12-14&meal=All&event=1&save_history=false")
    r_no = client.get("/api/forecast?date=2026-12-14&meal=All&event=0&save_history=false")
    assert r_ev.status_code == 200 and r_no.status_code == 200
    tot_ev = sum(x["recommended"] for x in r_ev.json())
    tot_no = sum(x["recommended"] for x in r_no.json())
    assert tot_ev > tot_no

    # Also test live EventCalendar toggle endpoint on 2026-12-14
    t1 = client.post("/api/events/2026-12-14/toggle").json()
    assert t1["is_cancelled"] is True
    r_cal_cancelled = client.get("/api/forecast?date=2026-12-14&meal=All&save_history=false").json()
    assert sum(x["recommended"] for x in r_cal_cancelled) == tot_no
    # Restore event
    t2 = client.post("/api/events/2026-12-14/toggle").json()
    assert t2["is_cancelled"] is False


def test_at03_shortage_penalty_shift(client):
    """AT-03: Mentor changes shortage penalty -> recommended prep & cost trade-off recalculate."""
    low = client.post(
        "/api/simulate",
        json={"item_id": "biryani", "date": "2026-12-14", "event": False, "penalty": 0.5},
    ).json()
    high = client.post(
        "/api/simulate",
        json={"item_id": "biryani", "date": "2026-12-14", "event": False, "penalty": 4.0},
    ).json()
    assert len(low) == 3 and len(high) == 3
    opt_low = next(p for p in low if p["policy"] == "Cost-optimized")
    opt_high = next(p for p in high if p["policy"] == "Cost-optimized")
    assert opt_high["quantity"] > opt_low["quantity"]
    assert opt_high["waste_cost"] >= opt_low["waste_cost"]


def test_csv_upload_validation_missing_and_duplicates(client):
    # Invalid CSV missing required columns -> 422
    bad_csv = b"service_date,item_id\n2026-12-13,idli\n"
    r_bad = client.post(
        "/api/records/upload",
        files={"file": ("bad.csv", bad_csv, "text/csv")},
    )
    assert r_bad.status_code == 422

    # Valid CSV with 1 duplicate, 1 missing units_sold, and 1 reconciliation mismatch
    good_csv = (
        "service_date,meal_slot,item_id,units_prepared,units_sold,leftover_units,price_band,event_flag,day_type\n"
        "2026-12-13,Breakfast,idli,100,,10,low,0,weekday\n"
        "2026-12-13,Breakfast,idli,100,90,10,low,0,weekday\n"
        "2026-12-13,Lunch,biryani,90,85,1,high,0,weekday\n"
    ).encode("utf-8")
    r_ok = client.post(
        "/api/records/upload",
        files={"file": ("spot.csv", good_csv, "text/csv")},
    )
    assert r_ok.status_code == 200
    summary = r_ok.json()["summary"]
    assert summary["duplicates_removed"] == 1
    assert summary["missing_imputed"] >= 1
    assert summary["reconciliation_mismatches"] == 1


def test_overrides_and_closures_persistence(client):
    r_save = client.post(
        "/api/overrides",
        json={
            "date": "2026-12-15",
            "items": {"biryani": {"quantity": 125, "reason": "Hostel alumni lunch", "original": 100}},
        },
    )
    assert r_save.status_code == 200
    ov = client.get("/api/overrides?date=2026-12-15").json()
    assert ov["biryani"]["quantity"] == 125
    assert ov["biryani"]["reason"] == "Hostel alumni lunch"

    hist = client.get("/api/overrides/history").json()
    assert any(h["item_id"] == "biryani" and h["quantity"] == 125 for h in hist)

    # Closures persistence (NFR-03)
    c_res = client.post("/api/closures", json={"dates": ["2026-12-01"]})
    assert c_res.status_code == 200
    assert "2026-12-01" in client.get("/api/closures").json()
    client.post("/api/closures", json={"dates": []})


def test_eda_model_retrain_and_reports_generation(client):
    eda = client.get("/api/eda").json()
    assert eda["empty"] is False
    assert eda["leakage_checks"]["target_leakage_guarded"] is True
    assert len(eda["figures"]) == 3

    retrain = client.post("/api/model/train").json()
    assert retrain["status"] == "trained"
    assert len(retrain["metrics"]["candidates"]) == 4  # baseline + 3 ML candidates

    pol = client.get("/api/policies/evaluate?penalty=1.0").json()
    assert len(pol["policies"]) == 3

    gen = client.post("/api/reports/generate").json()
    assert gen["status"] == "generated"
    assert gen["files"]["srs_pdf"] == "SRS.pdf"
    assert gen["files"]["final_report_pdf"] == "final_report.pdf"

    dl_pdf = client.get("/api/reports/download/final_report.pdf")
    assert dl_pdf.status_code == 200
    assert dl_pdf.content[:4] == b"%PDF"


def test_model_blob_restoration_on_ephemeral_restart(client):
    """Simulate Render ephemeral disk wipe: delete .joblib file & clear cache, verify exact model restores from DB blob."""
    from app.database import SessionLocal
    from app.models import ModelVersion
    from app.services import ml_pipeline

    info_before = client.get("/api/model/info").json()["active"]["version_tag"]
    with SessionLocal() as db:
        mv = db.query(ModelVersion).filter(ModelVersion.is_active == True).order_by(ModelVersion.id.desc()).first()
        assert mv is not None and mv.artifact_blob is not None
        p = Path(mv.artifact_path)
        if p.exists():
            p.unlink()
        ml_pipeline._LOADED_BUNDLE_CACHE.clear()

    r = client.get("/api/forecast?date=2026-12-14&meal=Lunch&save_history=false")
    assert r.status_code == 200
    assert r.json()[0]["model_version"] == info_before
