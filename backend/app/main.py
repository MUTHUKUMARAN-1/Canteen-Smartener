"""FastAPI application entrypoint for Smart Canteen Food Waste Planner (ML-05)."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, text

from app.config import settings
from app.data.seed_generator import seed_database_if_empty
from app.database import Base, SessionLocal, engine
from app.routers.api import router as api_router
from app.services.ml_pipeline import get_or_load_active_bundle
from app.services.reporting import generate_all_reports

logging.basicConfig(
    level=logging.INFO if not settings.DEBUG else logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("smart_canteen")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing database tables and seed data...")
    Base.metadata.create_all(bind=engine)
    # Lightweight schema guard for existing SQLite databases upgrading to artifact_blob
    inspector = inspect(engine)
    if "model_versions" in inspector.get_table_names():
        cols = {c["name"] for c in inspector.get_columns("model_versions")}
        if "artifact_blob" not in cols:
            col_type = "BYTEA" if not settings.DATABASE_URL.startswith("sqlite") else "BLOB"
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE model_versions ADD COLUMN artifact_blob {col_type}"))

    with SessionLocal() as db:
        seeded = seed_database_if_empty(db)
        if seeded:
            logger.info("Seeded baseline 4-week synthetic + 2-day observed spot-count dataset.")
        bundle = get_or_load_active_bundle(db)
        logger.info("Active ML model ready: %s (%s)", bundle["model_name"], bundle["version_tag"])
        rep_dir = Path(settings.REPORTS_DIR)
        if not (rep_dir / "final_report.pdf").exists() or not (rep_dir / "SRS.pdf").exists():
            generate_all_reports(db)
            logger.info("Generated initial report artifacts in %s", rep_dir)
    yield
    logger.info("Smart Canteen backend shutting down.")


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="Demand forecasting, censoring adjustment, and Newsvendor preparation optimization API (ML-05).",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api")


@app.get("/health")
def health_check():
    db_ok = False
    model_version = None
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
            db_ok = True
            bundle = get_or_load_active_bundle(db)
            model_version = bundle.get("version_tag")
    except Exception as exc:
        logger.exception("Health check failed: %s", exc)
        return {"status": "degraded", "database": False, "error": str(exc)}

    return {
        "status": "ok",
        "environment": settings.APP_ENV,
        "database": db_ok,
        "model_version": model_version,
    }


# Serve the approved static frontend directly when deployed or run locally
frontend_dir = Path(settings.FRONTEND_DIR)
for sub in ("css", "js", "images"):
    sub_path = frontend_dir / sub
    if sub_path.exists():
        app.mount(f"/{sub}", StaticFiles(directory=str(sub_path)), name=sub)


@app.get("/")
def serve_index():
    return FileResponse(frontend_dir / "index.html")
