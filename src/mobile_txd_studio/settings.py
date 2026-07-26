from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path


def app_data_dir() -> Path:
    configured = os.getenv("FLET_APP_STORAGE_DATA")
    root = Path(configured) if configured else Path.home() / ".mobile-txd-studio"
    root.mkdir(parents=True, exist_ok=True)
    return root


def app_temp_dir() -> Path:
    configured = os.getenv("FLET_APP_STORAGE_TEMP")
    root = Path(configured) if configured else app_data_dir() / "temp"
    root.mkdir(parents=True, exist_ok=True)
    return root


def configure_event_logger() -> tuple[logging.Logger, Path]:
    log_folder = app_data_dir() / "logs"
    log_folder.mkdir(parents=True, exist_ok=True)
    log_path = log_folder / "mobile-txd-studio.log"
    logger = logging.getLogger("mobile_txd_studio.events")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        handler = RotatingFileHandler(
            log_path,
            maxBytes=2 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        logger.addHandler(handler)
    return logger, log_path


def _load_settings() -> dict[str, object]:
    path = app_data_dir() / "settings.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _save_settings(data: dict[str, object]) -> None:
    path = app_data_dir() / "settings.json"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def load_last_project() -> str:
    return str(_load_settings().get("last_project", ""))


def load_language() -> str:
    language = str(_load_settings().get("language", "en"))
    return language if language in {"en", "th"} else "en"


def save_last_project(project: Path) -> None:
    data = _load_settings()
    data["last_project"] = str(project)
    _save_settings(data)


def save_language(language: str) -> None:
    data = _load_settings()
    data["language"] = language if language in {"en", "th"} else "en"
    _save_settings(data)
