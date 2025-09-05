"""
crew.config.settings
- Без побочных эффектов при импорте.
- Загрузка .env по явному вызову load_env().
- Единый логгер через get_logger().
- Аккуратные accessor'ы для переменных окружения и путей.
- Утилита ensure_output_dirs() для подготовки out/ и out/images/.
"""

from __future__ import annotations

import os
import sys
import logging
from pathlib import Path
from typing import Optional, Dict, Any

# Опциональная поддержка .env (без жёсткой зависимости)
try:
    from dotenv import load_dotenv as _load_dotenv  # type: ignore
except Exception:  # pragma: no cover
    _load_dotenv = None  # type: ignore

# Значения по умолчанию
DEFAULT_OUT_DIR = "out"
DEFAULT_IMAGES_DIR = "out/images"
DEFAULT_OPENROUTER_BASE = "http://litellm.catalysto.ru:4000/v1"
DEFAULT_OPENROUTER_MODEL = "openrouter/google/gemini-2.5-flash"

# Кеш логгера
_LOGGER: Optional[logging.Logger] = None


# ============ ENV ============

def load_env(dotenv_path: Optional[Path | str] = None, override: bool = False) -> None:
    """
    Явная загрузка .env при наличии python-dotenv.
    Не делает ничего, если модуль отсутствует.
    """
    if _load_dotenv is None:
        return
    if dotenv_path is not None:
        _load_dotenv(dotenv_path=str(dotenv_path), override=override)
    else:
        _load_dotenv(override=override)


def get_env(name: str, default: Optional[str] = None) -> Optional[str]:
    """
    Безопасное чтение переменной окружения.
    Возвращает default, если переменная не установлена.
    Пустая строка считается валидным значением и возвращается как есть.
    """
    return os.getenv(name, default)


# ============ LOGGING ============

def _to_level(level_value: Optional[str]) -> int:
    if not level_value:
        return logging.INFO
    if isinstance(level_value, str):
        s = level_value.strip()
        # Допускаем числовые уровни
        if s.isdigit():
            try:
                return int(s)
            except Exception:
                return logging.INFO
        return getattr(logging, s.upper(), logging.INFO)
    return logging.INFO


def get_logger(name: str = "poster") -> logging.Logger:
    """
    Единый логгер проекта.
    - Уровень берётся из ENV LOG_LEVEL (по умолчанию INFO).
    - Вывод в stdout, формат с временной меткой.
    - Без дублирования обработчиков при повторных вызовах.
    """
    global _LOGGER
    if _LOGGER is not None:
        return _LOGGER

    logger = logging.getLogger(name)
    logger.setLevel(_to_level(get_env("LOG_LEVEL", "INFO")))
    logger.propagate = False  # не отдаём в root

    if not logger.handlers:
        handler = logging.StreamHandler(stream=sys.stdout)
        fmt = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
        handler.setFormatter(logging.Formatter(fmt))
        logger.addHandler(handler)

    _LOGGER = logger
    return logger


# ============ PATHS / ACCESSORS ============

def get_project_dir(default: Optional[Path | str] = None) -> Path:
    """
    Проектная директория (repo root).
    Источники:
      1) ENV PROJECT_DIR
      2) default (если передан)
      3) текущая директория '.'
    """
    env_val = get_env("PROJECT_DIR")
    base = Path(env_val) if env_val else Path(default) if default is not None else Path(".")
    return base.resolve()


def get_out_dir() -> Path:
    """
    Директория вывода текстов.
    ENV OUT_DIR имеет приоритет, иначе DEFAULT_OUT_DIR.
    """
    raw = get_env("OUT_DIR", DEFAULT_OUT_DIR) or DEFAULT_OUT_DIR
    return Path(raw)


def get_images_dir() -> Path:
    """
    Директория вывода изображений.
    ENV IMAGES_DIR имеет приоритет, иначе DEFAULT_IMAGES_DIR.
    """
    raw = get_env("IMAGES_DIR") or DEFAULT_IMAGES_DIR
    return Path(raw)


def ensure_output_dirs(out_dir: Optional[Path] = None, images_dir: Optional[Path] = None) -> None:
    """
    Явное создание директорий вывода (out/ и out/images/ по умолчанию).
    Без побочных эффектов при импортировании — вызывать из main.
    """
    od = out_dir or get_out_dir()
    idp = images_dir or get_images_dir()
    od.mkdir(parents=True, exist_ok=True)
    idp.mkdir(parents=True, exist_ok=True)


# ============ OpenRouter / OpenAI совместимые ENV ============

def get_openrouter_api_key() -> Optional[str]:
    return get_env("OPENROUTER_API_KEY")


def get_openrouter_base() -> str:
    return get_env("OPENROUTER_BASE", DEFAULT_OPENROUTER_BASE) or DEFAULT_OPENROUTER_BASE


def get_openrouter_model() -> str:
    return get_env("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL) or DEFAULT_OPENROUTER_MODEL


def get_openrouter_model_analytics() -> str:
    return get_env("OPENROUTER_MODEL_ANALYTICS", get_openrouter_model()) or get_openrouter_model()


def get_openrouter_model_image() -> str:
    return get_env("OPENROUTER_MODEL_IMAGE", get_openrouter_model()) or get_openrouter_model()


def get_openrouter_attribution_headers() -> Dict[str, str]:
    """
    Вспомогательные атрибуционные заголовки для openrouter.ai (не обязательны).
    Пустые значения не добавляются.
    """
    hdrs: Dict[str, str] = {}
    ref = (get_env("OPENROUTER_HTTP_REFERER") or "").strip()
    title = (get_env("OPENROUTER_X_TITLE") or "").strip()
    if ref:
        hdrs["HTTP-Referer"] = ref
    if title:
        hdrs["X-Title"] = title
    return hdrs


__all__ = [
    # env
    "load_env", "get_env",
    # logging
    "get_logger",
    # paths
    "get_project_dir", "get_out_dir", "get_images_dir", "ensure_output_dirs",
    # openrouter
    "get_openrouter_api_key", "get_openrouter_base", "get_openrouter_model",
    "get_openrouter_model_analytics", "get_openrouter_model_image",
    "get_openrouter_attribution_headers",
    # defaults
    "DEFAULT_OUT_DIR", "DEFAULT_IMAGES_DIR",
    "DEFAULT_OPENROUTER_BASE", "DEFAULT_OPENROUTER_MODEL",
]