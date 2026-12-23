from pathlib import Path
import os

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    groq_api_key: str = ""
    jwt_secret: str = ""
    log_level: str = "INFO"
    # Load the local models before accepting requests. Without it, the first question waits for them.
    preload_models: bool = False
    # Web addresses allowed to call the API from a browser, separated by commas. Empty allows none.
    cors_origins: str = ""
    database_url: str = "postgresql://rag:rag@localhost:5432/rag"


def load_config(name: str) -> dict:
    with (ROOT / "config" / name).open(encoding="utf-8") as file:
        return yaml.safe_load(file)
