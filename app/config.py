from pathlib import Path
import os
import tomllib

import yaml
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))

# Read from the file: the metadata of an editable install keeps the old number until pip runs again.
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    groq_api_key: str = ""
    jwt_secret: str = ""
    log_level: str = "INFO"
    # Load the local models before accepting requests. Without it, the first question waits for them.
    preload_models: bool = False
    # Web addresses allowed to call the API from a browser, separated by commas. Empty allows none.
    cors_origins: str = ""
    # Lets people without an account ask about public documents. They get answers without sources.
    guest_questions: bool = False
    # Questions a day for all guests together. The day follows Vietnam time.
    guest_daily_limit: int = Field(default=50, ge=0)
    # Overrides rerank_enabled in config/retrieval.yaml for this machine. Empty keeps the value of the file.
    rerank_enabled: bool | None = None
    database_url: str = "postgresql://rag:rag@localhost:5432/rag"

    @field_validator("rerank_enabled", mode="before")
    @classmethod
    def empty_is_unset(cls, value):
        return None if value == "" else value


def load_config(name: str) -> dict:
    with (ROOT / "config" / name).open(encoding="utf-8") as file:
        config = yaml.safe_load(file)
    if name == "retrieval.yaml" and (override := Settings().rerank_enabled) is not None:
        config["rerank_enabled"] = override
    return config
