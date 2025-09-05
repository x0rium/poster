"""
crew.tasks.ru_posts
- RU post generation task module (LinkedIn, Telegram).
- Import-safe: no CrewAI import at module level. Lazy inside make_task().

Example usage (do not execute on import):
    # 1) Build agent (RU Copywriter)
    #    from crew.agents.ru_copy import make_agent as make_ru_copy
    #    ru_agent = make_ru_copy(llm=my_llm)
    #
    # 2) Create task
    #    from crew.tasks.ru_posts import get_task_config, make_task, postprocess_save
    #    task = make_task(agent=ru_agent)
    #
    # 3) After task completion, save output
    #    abs_path, rel_link = postprocess_save(output, meta={
    #        "date": "2025-09-04",
    #        "title": "Введение в проект",
    #        "slug": "intro",
    #        "index": 1
    #    })

References:
- Logger factory: [python.get_logger()](crew/config/settings.py:75)
- Markdown writer: [python.write_post_markdown()](crew/utils/output_writer.py:117)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple, Union
import re

from crew.config.settings import get_logger

log = get_logger("poster")


def get_task_config() -> Dict[str, Any]:
    """
    Return static configuration describing the RU posts task.

    - Platforms: linkedin, telegram
    - Language: ru
    - Expected output: Markdown texts
    """
    return {
        "name": "ru_posts",
        "description": (
            "Сгенерируй тексты постов на русском (LinkedIn, Telegram) по плану. "
            "Стиль: конкретика, примеры из кода/коммитов, нормальная разговорность, без клише. "
            "Добавь 2–3 варианта заголовков, placeholders для ссылок/UTM."
        ),
        "expected_output": "Markdown‑тексты для RU (LinkedIn, Telegram).",
        "notes": [
            "Может возвращать единый текст или структуру с раздельными полями по платформам.",
            "Сохранение .md выполняется через вспомогательную функцию postprocess_save().",
        ],
        "requires_tools": False,
        "agents_refs": ["RU Copywriter"],
        "meta": {
            "platforms": ["linkedin", "telegram"],
            "lang": "ru",
            "slug_hint": "из meta.slug/title/первой строки текста; иначе post-<index>",
        },
    }


def make_task(
    agent: Any,
    tools: Optional[List[Any]] = None,  # accepted for API symmetry; unused
    overrides: Optional[Dict[str, Any]] = None,
):
    """
    Lazy-creates a CrewAI Task if CrewAI is available; otherwise returns a safe stub dict.

    Params:
      - agent: RU Copywriter agent (crewai.Agent or stub)
      - tools: accepted but unused
      - overrides: dict to override Task kwargs (description, expected_output, context)

    Returns:
      - crewai.Task instance when CrewAI is installed, else
      - {"task_config": ..., "note": "..."} stub.
    """
    cfg = get_task_config()
    overrides = overrides or {}
    log.debug(
        "ru_posts.make_task: agent=%s overrides_keys=%s",
        getattr(agent, "__class__", type("X", (), {})).__name__ if agent is not None else None,
        list(overrides.keys()) if overrides else [],
    )

    params: Dict[str, Any] = {
        "name": cfg.get("name", "ru_posts"),
        "description": overrides.get("description", cfg["description"]),
        "expected_output": overrides.get("expected_output", cfg["expected_output"]),
        "agent": agent,
    }
    if "context" in overrides:
        params["context"] = overrides["context"]

    try:
        from crewai import Task  # [python.from ... import ...](crew_prototype.py:14)
        return Task(**params)
    except Exception as e:
        log.warning("ru_posts.make_task: CrewAI unavailable or Task init failed: %s", str(e))
        return {
            "task_config": cfg,
            "note": "crewai not installed or Task init failed",
            "error": str(e),
        }


def _first_heading_or_line(text: str) -> str:
    if not text:
        return ""
    for line in (text or "").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            # strip Markdown heading marks
            return s.lstrip("#").strip()
        return s
    return ""


def _is_meaningful_text(s: str) -> bool:
    """
    Эвристика: считать текст содержательным, если:
      - это строка, не пустая после strip()
      - не равна маркеру "[no content]" и подобным
      - после удаления маркеров разметки остаётся хоть что-то
      - длина не менее 10 символов
    """
    if not isinstance(s, str):
        return False
    t = s.strip()
    if not t:
        return False
    low = t.lower()
    if low in {"[no content]", "[no-content]", "(no content)", "(empty)", "n/a"}:
        return False
    # если в тексте только служебные символы/маркировка Markdown
    if len(re.sub(r"[#\-\s`*_]+", "", t)) == 0:
        return False
    return len(t) >= 10


def _pick_slug(output: Union[str, Dict[str, Any]], meta: Optional[Dict[str, Any]], index: int) -> str:
    # Prefer explicit slug, then title, then first heading/line of text(s)
    if meta and isinstance(meta.get("slug"), str) and meta["slug"].strip():
        return meta["slug"].strip()

    if meta and isinstance(meta.get("title"), str) and meta["title"].strip():
        return meta["title"].strip()

    # Try extract from output text
    candidate = ""
    if isinstance(output, str):
        candidate = _first_heading_or_line(output)
    elif isinstance(output, dict):
        # common shapes: {"linkedin": "...", "telegram": "..."}, {"texts": {...}}, {"posts":[{"platform":"..","text":".."}]}
        if isinstance(output.get("linkedin"), str):
            candidate = _first_heading_or_line(output.get("linkedin") or "")
        if not candidate and isinstance(output.get("telegram"), str):
            candidate = _first_heading_or_line(output.get("telegram") or "")
        if not candidate and isinstance(output.get("texts"), dict):
            texts = output["texts"]
            if isinstance(texts.get("linkedin"), str):
                candidate = _first_heading_or_line(texts.get("linkedin") or "")
            if not candidate and isinstance(texts.get("telegram"), str):
                candidate = _first_heading_or_line(texts.get("telegram") or "")
        if not candidate and isinstance(output.get("posts"), list):
            for it in output["posts"]:
                if isinstance(it, dict) and isinstance(it.get("text"), str):
                    candidate = _first_heading_or_line(it.get("text") or "")
                    if candidate:
                        break
    if candidate:
        return candidate
    return f"post-{index}"


def _extract_texts_by_platform(output: Union[str, Dict[str, Any]], default_text: str = "") -> Dict[str, str]:
    """
    Normalize the output into {platform: text} for RU platforms.
    Supported shapes:
      - str: single text
      - {"linkedin": str, "telegram": str}
      - {"texts": {"linkedin": str, "telegram": str}}
      - {"posts": [{"platform": "linkedin"/"telegram", "text": str}, ...]}
    """
    result: Dict[str, str] = {}

    # Single string - try to parse as JSON first
    if isinstance(output, str):
        # Try to parse JSON
        import json
        try:
            parsed = json.loads(output.strip())
            if isinstance(parsed, dict):
                # Recursively process parsed JSON
                return _extract_texts_by_platform(parsed, default_text)
        except (json.JSONDecodeError, ValueError):
            pass
        
        # Fallback to treating as single text
        if _is_meaningful_text(output):
            result["linkedin"] = output
        return result or ({"linkedin": default_text} if _is_meaningful_text(default_text) else {})

    if not isinstance(output, dict):
        return result

    # direct fields
    for k in ("linkedin", "telegram"):
        v = output.get(k)
        if _is_meaningful_text(v if isinstance(v, str) else ""):
            result[k] = str(v)

    # nested "texts"
    texts = output.get("texts")
    if isinstance(texts, dict):
        for k in ("linkedin", "telegram"):
            v = texts.get(k)
            if _is_meaningful_text(v if isinstance(v, str) else ""):
                result[k] = str(v)

    # list of posts
    posts = output.get("posts")
    if isinstance(posts, list):
        for it in posts:
            if not isinstance(it, dict):
                continue
            p = str(it.get("platform") or "").strip().lower()
            t = it.get("text")
            if p in {"linkedin", "telegram"} and _is_meaningful_text(t if isinstance(t, str) else ""):
                result[p] = str(t)

    return result


def postprocess_save(
    output: Union[str, Dict[str, Any], Any],  # Accept TaskOutput objects too
    meta: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str]:
    """
    Save RU posts into out/ as Markdown files via writer.

    Rules:
      - Platforms: linkedin, telegram
      - lang="ru"
      - slug from meta.slug | meta.title | first heading/line of a text | 'post-<index>'
      - date from meta.date (optional; defaults to today inside writer)
      - If multiple platform texts are present, writes multiple files and returns the last (abs, rel).

    Returns:
      (abs_path: str, rel_or_md_link: str)
    """
    from crew.utils.output_writer import write_post_markdown  # lazy import

    # Handle TaskOutput objects
    if hasattr(output, 'raw'):
        actual_output = output.raw
        log.debug("ru_posts.postprocess_save: extracting from TaskOutput.raw")
    elif hasattr(output, 'output'):
        actual_output = output.output
        log.debug("ru_posts.postprocess_save: extracting from TaskOutput.output")
    else:
        actual_output = output
        log.debug("ru_posts.postprocess_save: using output directly")
    
    meta = meta or {}
    date_like = meta.get("date")
    try:
        idx = int(meta.get("index") or 1)
    except Exception:
        log.warning("ru_posts.postprocess_save: invalid index in meta; using 1")
        idx = 1

    texts_by_platform = _extract_texts_by_platform(actual_output)
    # If only a single str and no platform specified in output, allow meta.platform hint; else default linkedin
    if not texts_by_platform:
        default_text = actual_output if isinstance(actual_output, str) else ""
        platform_hint = str(meta.get("platform") or "").strip().lower()
        plat = platform_hint if platform_hint in {"linkedin", "telegram"} else "linkedin"
        if _is_meaningful_text(default_text):
            texts_by_platform = {plat: default_text}
        else:
            log.warning("ru_posts.postprocess_save: no text detected to save; skipping file creation")
            return "", ""

    slug = _pick_slug(output, meta, idx)
    log.debug(
        "ru_posts.postprocess_save: date=%r slug=%r platforms=%s",
        date_like, slug, list(texts_by_platform.keys()),
    )

    last_abs, last_rel = "", ""
    for platform, text in texts_by_platform.items():
        try:
            abs_path, rel_path = write_post_markdown(date_like, platform, "ru", slug, text, final_suffix=False)
            last_abs, last_rel = abs_path, rel_path
            log.info("ru_posts.postprocess_save: saved %s", rel_path)
        except Exception as e:
            log.error("ru_posts.postprocess_save: failed to save for platform=%s: %s", platform, str(e))

    return last_abs, last_rel


__all__ = ["get_task_config", "make_task", "postprocess_save"]