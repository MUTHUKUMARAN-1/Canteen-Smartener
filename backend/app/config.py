from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Smart Canteen Food Waste Planner (ML-05)"
    APP_ENV: str = "development"
    DEBUG: bool = False
    HOST: str = "0.0.0.0"
    PORT: int = 5000

    # Database: SQLite persisted under backend/storage in local/dev; override with PostgreSQL URL in production
    DATABASE_URL: str = f"sqlite:///{(BACKEND_DIR / 'storage' / 'smart_canteen.db').as_posix()}"

    # Storage paths
    MODEL_DIR: str = str(BACKEND_DIR / "storage" / "models")
    DATA_DIR: str = str(BASE_DIR / "data")
    REPORTS_DIR: str = str(BASE_DIR / "reports")
    FRONTEND_DIR: str = str(BASE_DIR)

    # CORS
    CORS_ORIGINS: str = "*"

    # Default operational assumptions
    DEFAULT_SHORTAGE_PENALTY: float = 1.0
    DEFAULT_CENSOR_UPLIFT: float = 0.12
    DEFAULT_WASTE_MULTIPLIER: float = 1.0

    @property
    def cors_origin_list(self) -> List[str]:
        if self.CORS_ORIGINS.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


settings = Settings()

for d in [
    Path(settings.MODEL_DIR),
    Path(settings.DATA_DIR),
    Path(settings.REPORTS_DIR),
    Path(settings.REPORTS_DIR) / "figures",
    BACKEND_DIR / "storage",
]:
    d.mkdir(parents=True, exist_ok=True)
