from pathlib import Path
import os
import sys
import tomllib

import yaml
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))

# Read from the file: the metadata of an editable install keeps the old number until pip runs again.
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]

CONFIG = ROOT / "config"
# The only places where an instance may add items or remove them with null. Everywhere else a new name is a typing error.
NAMED_ITEMS = {("datasets.yaml", "datasets"), ("models.yaml", "prices"), ("models.yaml", "groq.model_options")}


class ConfigError(ValueError):
    """CONFIG_DIR holds something that cannot be used. The message names the file and the setting."""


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
    # Questions a day for each guest network address, within the limit above. Empty sets no such limit.
    guest_address_daily_limit: int | None = Field(default=None, ge=1)
    # Overrides rerank_enabled in config/retrieval.yaml for this machine. Empty keeps the value of the file.
    rerank_enabled: bool | None = None
    # Absolute path of a folder with only what this instance changes in config/. Empty changes nothing.
    config_dir: str = ""
    database_url: str = "postgresql://rag:rag@localhost:5432/rag"

    @field_validator("rerank_enabled", "guest_address_daily_limit", mode="before")
    @classmethod
    def empty_is_unset(cls, value):
        return None if value == "" else value


def instance_dir() -> Path | None:
    value = Settings().config_dir.strip()
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute() or not path.is_dir():
        raise ConfigError(f"CONFIG_DIR must be the absolute path of a folder: {value}")
    return path


def read_yaml(path: Path):
    with path.open(encoding="utf-8") as file:
        return yaml.safe_load(file)


def kind(value) -> type:
    return float if type(value) is int else type(value)


def fits(key: str, default, value) -> bool:
    if isinstance(default, list) and isinstance(value, list):
        kinds = {kind(item) for item in default}
        # Lists of numbers have a place for each number, such as rrf_weights.
        return not default or ({kind(item) for item in value} <= kinds and (kinds != {float} or len(value) == len(default)))
    if type(default) is int and isinstance(value, float) and key != "temperature":
        return False
    return kind(default) is kind(value)


def check_items(name: str, config: dict) -> None:
    """Items an instance adds have no default to compare with, so check what the code reads from them."""
    def need(ok: bool, place: str, expected: str) -> None:
        if not ok:
            raise ConfigError(f"{name}: {place} must be {expected}")

    if name == "datasets.yaml":
        for key, item in config["datasets"].items():
            place = f"datasets.{key}"
            need(isinstance(item, dict), place, "a dataset with description, as_of and views")
            for field in ("description", "as_of"):
                need(isinstance(item.get(field), str), f"{place}.{field}", "text, in quotes if it is a date")
            need(isinstance(item.get("views"), dict), f"{place}.views", "a list of views with names")
            for view, details in item["views"].items():
                need(isinstance(details, dict) and isinstance(details.get("columns"), dict),
                     f"{place}.views.{view}", "a view with columns")
    if name == "models.yaml":
        for key, price in config["prices"].items():
            need(isinstance(price, list) and len(price) == 2 and all(kind(item) is float for item in price),
                 f"prices.{key}", "two numbers")
        for key, options in config["groq"]["model_options"].items():
            need(isinstance(options, dict), f"groq.model_options.{key}", "options with names")


def merge(name: str, default: dict, changes: dict, parent: str = "") -> dict:
    result = dict(default)
    for key, value in changes.items():
        place = f"{parent}.{key}" if parent else str(key)
        named = (name, parent) in NAMED_ITEMS
        if key not in default and (not named or value is None):
            raise ConfigError(f"{name}: {place} is not a known setting")
        if value is None:
            if not named:
                raise ConfigError(f"{name}: {place} cannot be removed")
            del result[key]
        elif key not in default:
            result[key] = value
        elif not fits(key, default[key], value):
            raise ConfigError(f"{name}: {place} does not have the type of the default: {default[key]!r:.80}")
        else:
            result[key] = merge(name, default[key], value, place) if isinstance(value, dict) else value
    return result


def load_config(name: str) -> dict:
    config = read_yaml(CONFIG / name)
    folder = instance_dir()
    if folder and (folder / name).is_file():
        try:
            changes = read_yaml(folder / name)
        except (yaml.YAMLError, UnicodeDecodeError) as exc:
            raise ConfigError(f"{name}: not valid YAML: {exc}") from exc
        # A file with only comments reads as None.
        if changes is not None and not isinstance(changes, dict):
            raise ConfigError(f"{name}: needs settings with names")
        config = merge(name, config, changes or {})
        check_items(name, config)
    if name == "retrieval.yaml" and (override := Settings().rerank_enabled) is not None:
        config["rerank_enabled"] = override
    return config


def load_prompt(path: str) -> str:
    """The prompt at a path from models.yaml. A file of the same name in CONFIG_DIR/prompts replaces it."""
    folder = instance_dir()
    own = folder / "prompts" / Path(path).name if folder else None
    if not own or not own.is_file():
        return (ROOT / path).read_text(encoding="utf-8")
    try:
        text = own.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(f"prompts/{own.name}: is not UTF-8") from exc
    if not text.strip():
        raise ConfigError(f"prompts/{own.name}: is empty")
    return text


def check_config() -> list[str]:
    """Read everything an instance changes, so that a mistake stops the start. Returns the names of its files."""
    folder = instance_dir()
    if not folder:
        return []
    known = {path.relative_to(CONFIG).as_posix() for path in CONFIG.rglob("*") if path.suffix in (".yaml", ".md")}
    found = []
    for path in folder.rglob("*"):
        name = path.relative_to(folder)
        if any(part.startswith(".") for part in name.parts):
            continue
        if path.is_symlink() and path.is_dir():
            raise ConfigError(f"{name.as_posix()}: a linked folder is not checked, use a real one")
        if path.suffix not in (".yaml", ".yml", ".md") or name.name == "README.md":
            continue
        if name.as_posix() not in known:
            raise ConfigError(f"{name.as_posix()}: no file of config/ has this name")
        found.append(name.as_posix())
    for name in found:
        if name.endswith(".yaml"):
            load_config(name)
        else:
            load_prompt(name)
    for alias, model in load_config("models.yaml")["models"].items():
        try:
            load_prompt(model["prompt"])
        except OSError as exc:
            raise ConfigError(f"models.yaml: models.{alias}.prompt cannot be read: {model['prompt']}") from exc
    return sorted(found)


if __name__ == "__main__":
    try:
        print("\n".join(check_config()) or "No file of CONFIG_DIR changes the defaults")
    except ConfigError as error:
        sys.exit(str(error))
