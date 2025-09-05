"""
crew.utils.output_writer
- Модуль записи результатов: Markdown-посты и изображения.
- Без побочных эффектов при импорте (директории создаются только при явном вызове функций записи).
- Использует общий логгер и аксессоры путей из crew.config.settings.
"""

from __future__ import annotations

from pathlib import Path
from datetime import date, datetime
import base64
import re
import json  # импорт по требованиям задания
import os    # импорт по требованиям задания
from typing import Optional, Tuple, Union

from crew.config.settings import (
    get_env,
    get_logger,
    ensure_output_dirs,
    get_out_dir,
    get_images_dir,
)

# Единый логгер
log = get_logger("poster")

# Допустимые значения для нормализации
_ALLOWED_PLATFORMS = {"linkedin", "telegram", "x"}
_ALLOWED_LANGS = {"ru", "en"}

def _transliterate_ru_to_lat(value: str) -> str:
    """
    Грубая транслитерация кириллицы (ru) в латиницу для slug.
    - Приводит к нижнему регистру.
    - Заменяет русские буквы на латинские последовательности.
    - Прочие символы оставляет как есть (дальше их обработает _sanitize_slug()).
    """
    if value is None:
        return ""
    s = str(value).lower()
    table = {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d",
        "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i",
        "й": "i", "к": "k", "л": "l", "м": "m", "н": "n",
        "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
        "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch",
        "ш": "sh", "щ": "shch", "ъ": "",  "ы": "y", "ь": "",
        "э": "e", "ю": "yu", "я": "ya",
    }
    return "".join(table.get(ch, ch) for ch in s)

def _sanitize_slug(value: str) -> str:
    """
    Санация slug:
      - транслитерация кириллицы → латиница
      - нижний регистр
      - заменить пробелы/подчёркивания и прочие символы на '-'
      - оставить [a-z0-9-]
      - схлопнуть повторяющиеся '-'
      - обрезать ведущие/замыкающие '-'
    """
    base = "" if value is None else str(value)
    # Сначала транслитерация (например, "Черновик поста" -> "chernovik posta"), затем нормализация
    try:
        base = _transliterate_ru_to_lat(base)
    except Exception:
        # В маловероятном случае ошибки — продолжаем с исходной строкой
        pass
    s = base.lower()
    # Пробелы/подчёркивания/прочее -> '-'
    s = re.sub(r"[\s_]+", "-", s)
    s = re.sub(r"[^a-z0-9-]", "-", s)
    # Схлопывание '-'
    s = re.sub(r"-{2,}", "-", s)
    # Обрезка краёв
    s = s.strip("-")
    return s


def _normalize_platform(platform: str) -> str:
    """
    Нормализация платформы: нижний регистр.
    Если не в {linkedin, telegram, x} — логируем WARNING, но используем как есть (в нижнем регистре).
    """
    p = ("" if platform is None else str(platform)).strip().lower()
    if p and p not in _ALLOWED_PLATFORMS:
        log.warning("output_writer: unexpected platform=%r; using as-is (lowercased)", p)
    return p


def _normalize_lang(lang: str) -> str:
    """
    Нормализация языка: нижний регистр.
    Если не в {ru, en} — логируем WARNING, но используем как есть (в нижнем регистре).
    """
    l = ("" if lang is None else str(lang)).strip().lower()
    if l and l not in _ALLOWED_LANGS:
        log.warning("output_writer: unexpected lang=%r; using as-is (lowercased)", l)
    return l


def _normalize_date(d: Optional[Union[date, datetime, str]]) -> str:
    """
    Приведение входной даты к строке 'YYYY-MM-DD'.
    Поддержка:
      - datetime.date
      - datetime.datetime
      - ISO-строка 'YYYY-MM-DD'
      - None -> сегодняшняя дата (локальное время)
    Некорректная строка -> WARNING и сегодняшняя дата.
    """
    if d is None:
        dd = date.today()
        return f"{dd:%Y-%m-%d}"

    if isinstance(d, datetime):
        dd = d.date()
        return f"{dd:%Y-%m-%d}"

    if isinstance(d, date):
        return f"{d:%Y-%m-%d}"

    if isinstance(d, str):
        s = d.strip()
        # Разрешим ровно YYYY-MM-DD, но если строка длиннее и начинается с шаблона, возьмём первую часть
        m = re.match(r"^\s*(\d{4}-\d{2}-\d{2})", s)
        if m:
            try:
                dd = date.fromisoformat(m.group(1))
                return f"{dd:%Y-%m-%d}"
            except Exception:
                pass
        log.warning("output_writer: invalid date string=%r; falling back to today", s)
        dd = date.today()
        return f"{dd:%Y-%m-%d}"

    # Неизвестный тип — осторожно идём в сегодняшний день
    log.warning("output_writer: unexpected date type=%r; falling back to today", type(d).__name__)
    dd = date.today()
    return f"{dd:%Y-%m-%d}"


def write_post_markdown(
    date_like: Optional[Union[date, datetime, str]],
    platform: str,
    lang: str,
    slug: str,
    text: str,
    final_suffix: bool = False,
) -> Tuple[str, str]:
    """
    Записать Markdown‑пост в OUT_DIR.

    Имя файла: 'yyyy-mm-dd_platform_lang_slug.md'
      - если final_suffix=True — добавить суффикс '_final.md' вместо '.md'
    Кодировка UTF‑8, newline='\\n', всегда завершается одной новой строкой.
    Перед записью вызывается ensure_output_dirs().

    Возвращает:
      (abs_path: str, rel_from_OUT_DIR: str)

    Логи:
      - DEBUG — входные параметры и пути
      - INFO — успешная запись с размером в байтах
      - WARNING — пустой текст; перезапись существующего файла
      - ERROR — ошибки записи

    Пример:
      from crew.utils.output_writer import write_post_markdown
      p_abs, p_rel = write_post_markdown(date.today(), "LinkedIn", "ru", "my intro", "# Заголовок", final_suffix=False)
      print(p_abs, p_rel)
    """
    log.debug(
        "write_post_markdown: date=%r platform=%r lang=%r slug=%r final_suffix=%r",
        date_like, platform, lang, slug, final_suffix,
    )

    pl = _normalize_platform(platform)
    lg = _normalize_lang(lang)
    sg = _sanitize_slug(slug)
    if not sg:
        log.warning("write_post_markdown: slug became empty after sanitization; using 'post'")
        sg = "post"

    date_str = _normalize_date(date_like)
    base_name = f"{date_str}_{pl}_{lg}_{sg}"
    filename = f"{base_name}_final.md" if final_suffix else f"{base_name}.md"

    out_dir: Path = get_out_dir()
    # Создаём каталоги (без побочных эффектов при импорте — только в явной функции)
    ensure_output_dirs(out_dir=out_dir, images_dir=get_images_dir())

    fpath: Path = out_dir / filename
    if fpath.exists():
        log.warning("write_post_markdown: overwriting existing file: %s", str(fpath))

    # Нормализуем текст и вычислим размер (в байтах) заранее
    safe_text = (text or "")
    if safe_text == "":
        log.warning("write_post_markdown: empty text")
    safe_text = safe_text.rstrip("\r\n") + "\n"
    data_bytes = safe_text.encode("utf-8")

    log.debug("write_post_markdown: out_dir=%s filename=%s abs=%s", str(out_dir), filename, str(fpath.resolve()))

    try:
        with fpath.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(safe_text)
        log.info("write_post_markdown: wrote %d bytes to %s", len(data_bytes), str(fpath))
        abs_path = str(fpath.resolve())
        rel_from_out = fpath.relative_to(out_dir).as_posix()
        return abs_path, rel_from_out
    except Exception as e:
        log.error("write_post_markdown: failed to write %s: %s", str(fpath), str(e))
        return "", ""


def _decode_base64_maybe_data_url(s: str) -> bytes:
    """
    Декодирование base64-строки.
    Поддерживает:
      - чистый base64
      - data URL вида 'data:image/png;base64,...'
    Бросает ValueError при некорректной строке.
    """
    raw = ("" if s is None else str(s)).strip()
    if raw.startswith("data:"):
        m = re.match(r"^data:(?P<mime>[\w/+.\-]+);base64,(?P<b64>[A-Za-z0-9+/=\s]+)$", raw)
        if not m:
            raise ValueError("Invalid data URL (expected 'data:<mime>;base64,<payload>').")
        b64 = re.sub(r"\s+", "", m.group("b64"))
    else:
        b64 = re.sub(r"\s+", "", raw)
    try:
        return base64.b64decode(b64, validate=True)
    except Exception as e:
        raise ValueError(f"Invalid base64 payload: {e}") from e


def write_image_file(
    slug: str,
    idx: int = 1,
    data: Union[str, bytes] = b"",
    format: str = "png",
) -> Tuple[str, str]:
    """
    Записать изображение в IMAGES_DIR.

    Параметры:
      - slug: строковый идентификатор (санируется).
      - idx: номер изображения (i ≥ 1); нулевой/отрицательный нормализуется к 1 (WARNING).
      - data: bytes (готовые байты) или str (чистый base64 или data URL 'data:image/png;base64,...').
      - format: расширение файла ('png' по умолчанию).

    Имя файла: 'slug_i.<ext>' (без лидирующих нулей у i).
    Возврат:
      (abs_path: str, markdown_rel: str) — где markdown_rel = './images/slug_i.<ext>'

    Логи:
      - DEBUG — входные параметры и пути
      - INFO — успешная запись с размером в байтах
      - WARNING — idx нормализован; перезапись существующего файла
      - ERROR — декодирование base64/ошибки записи

    Пример:
      from crew.utils.output_writer import write_image_file
      p_abs, p_rel_md = write_image_file("hello world", 1, data_b64_or_bytes, "png")
      # В Markdown: f"![alt]({p_rel_md})"  # например: "![alt](./images/hello-world_1.png)"
    """
    # Санитизация и нормализация индекс/расширения
    sg = _sanitize_slug(slug)
    if not sg:
        log.warning("write_image_file: slug became empty after sanitization; using 'image'")
        sg = "image"

    try:
        i = int(idx)
    except Exception:
        log.warning("write_image_file: non-integer idx=%r; using 1", idx)
        i = 1
    if i <= 0:
        log.warning("write_image_file: non-positive idx=%d; normalized to 1", i)
        i = 1

    ext = (format or "png").strip().lower().lstrip(".") or "png"

    images_dir: Path = get_images_dir()
    out_dir: Path = get_out_dir()
    # Создание директорий перед записью
    ensure_output_dirs(out_dir=out_dir, images_dir=images_dir)

    filename = f"{sg}_{i}.{ext}"
    fpath: Path = images_dir / filename

    log.debug(
        "write_image_file: slug=%r idx=%r ext=%r images_dir=%s filename=%s abs=%s",
        slug, i, ext, str(images_dir), filename, str(fpath.resolve()),
    )

    # Получаем байты
    if isinstance(data, bytes):
        img_bytes = data
    elif isinstance(data, str):
        try:
            img_bytes = _decode_base64_maybe_data_url(data)
        except ValueError as e:
            log.error("write_image_file: base64 decode error: %s", str(e))
            return "", ""
    else:
        log.error("write_image_file: unsupported data type: %s", type(data).__name__)
        return "", ""

    if fpath.exists():
        log.warning("write_image_file: overwriting existing file: %s", str(fpath))

    try:
        with fpath.open("wb") as fh:
            fh.write(img_bytes)
        log.info("write_image_file: wrote %d bytes to %s", len(img_bytes), str(fpath))
        abs_path = str(fpath.resolve())
        md_rel = (Path("./images") / filename).as_posix()
        return abs_path, md_rel
    except Exception as e:
        log.error("write_image_file: failed to write %s: %s", str(fpath), str(e))
        return "", ""


# Примеры использования (как комментарии, не выполнять при импорте):
#
# from datetime import date
# from crew.utils.output_writer import write_post_markdown, write_image_file
#
# # Сохранение поста:
# p_abs, p_rel = write_post_markdown(date.today(), "LinkedIn", "ru", "My intro", "# Заголовок\nТекст...")
# print(p_abs, p_rel)  # Абс. путь и относительный от OUT_DIR, например: "2025-09-04_linkedin_ru_my-intro.md"
#
# # Сохранение изображения (data может быть bytes или base64 / data URL строкой):
# img_abs, img_rel_md = write_image_file("my-intro", 1, "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAA...", "png")
# print(img_abs, img_rel_md)  # Абс. путь и Markdown-ссылка вида "./images/my-intro_1.png"
#
# # Пример ссылки в Markdown:
# # f"![alt](./images/slug_1.png)"


def cleanup_empty_markdowns() -> int:
    """
    Удаляет пустые или состоящие только из пробельных символов Markdown-файлы в OUT_DIR.
    Возвращает количество удалённых файлов.
    """
    out_dir: Path = get_out_dir()
    # Гарантируем существование директорий (на случай первого запуска)
    ensure_output_dirs(out_dir=out_dir, images_dir=get_images_dir())

    removed = 0
    try:
        for p in out_dir.glob("*.md"):
            try:
                txt = p.read_text(encoding="utf-8", errors="ignore")
            except Exception as e:
                log.warning("cleanup_empty_markdowns: failed to read %s: %s", str(p), str(e))
                continue
            if (txt or "").strip() == "":
                try:
                    p.unlink()
                    removed += 1
                    log.info("cleanup_empty_markdowns: removed empty file: %s", p.name)
                except Exception as e:
                    log.warning("cleanup_empty_markdowns: failed to remove %s: %s", str(p), str(e))
    except Exception as e:
        log.warning("cleanup_empty_markdowns: iteration failed: %s", str(e))

    return removed


__all__ = [
    "write_post_markdown",
    "write_image_file",
    "cleanup_empty_markdowns",
]