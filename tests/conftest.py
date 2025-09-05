# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path
import os
import pytest


@pytest.fixture
def env_tmp_out(monkeypatch, tmp_path: Path):
    """
    Переназначает каталоги вывода на временные для теста.
    - OUT_DIR = <tmp>/out
    - IMAGES_DIR = <tmp>/out/images
    - LOG_LEVEL = INFO (опционально, для более стабильных логов в CI)
    - PROJECT_DIR = CWD (чтобы инструменты, если дернутся, видели репозиторий)
    Возвращает словарь с путями.
    """
    out_dir = tmp_path / "out"
    images_dir = out_dir / "images"

    monkeypatch.setenv("OUT_DIR", str(out_dir))
    monkeypatch.setenv("IMAGES_DIR", str(images_dir))
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    monkeypatch.setenv("PROJECT_DIR", str(Path.cwd()))

    return {"out_dir": out_dir, "images_dir": images_dir}


@pytest.fixture
def project_dir() -> Path:
    """
    Путь к текущему репозиторию через Path.cwd().
    """
    return Path.cwd()