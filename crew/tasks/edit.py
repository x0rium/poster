"""
crew.tasks.edit
- Final editing/fact-check task module.
- Import-safe: no CrewAI import at module level. Lazy inside make_task().
- Provides postprocess_save() that writes final Markdown with '_final.md' suffix.

Example usage (do not execute on import):
    # 1) Build agent (Editor)
    #    from crew.agents.editor import make_agent as make_editor
    #    editor_agent = make_editor(llm=my_llm)
    #
    # 2) Create task
    #    from crew.tasks.edit import get_task_config, make_task, postprocess_save
    #    task = make_task(agent=editor_agent, overrides={"context": [ru_task, en_task]})
    #
    # 3) After task completion, save final text(s)
    #    abs_path, rel_link = postprocess_save(output, meta={
    #        "date": "2025-09-04",
    #        "title": "Итоговая редакция",
    #        "slug": "intro-final",
    #        "index": 3,
    #        # optional hints:
    #        # "platform": "linkedin", "lang": "ru"
    #    })

References:
- Logger factory: [python.get_logger()](crew/config/settings.py:75)
- Markdown writer: [python.write_post_markdown()](crew/utils/output_writer.py:117)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple, Union

from crew.config.settings import get_logger

log = get_logger("poster")


def get_task_config() -> Dict[str, Any]:
    """
    Return static configuration describing the final editing task.

    Expected behavior:
      - Review RU/EN materials for facts, tone, duplicates, clichés, platform limits.
      - Return final Markdown per platform if available; otherwise at least a unified final text.
    """
    return {
        "name": "edit",
        "description": (
            "Проверь RU/EN материалы: факты, тон, дубли, клише, лимиты. "
            "Верни финальные тексты + чек‑лист правок."
        ),
        "expected_output": "Финальный Markdown (один или по платформам) и чек‑лист правок.",
        "notes": [
            "Сохранение выполняется через postprocess_save() и добавляет суффикс '_final.md'.",
            "Если есть тексты по платформам — сохранить каждый; иначе сохранить единый финальный файл.",
        ],
        "requires_tools": False,
        "agents_refs": ["Editor & Fact‑checker"],
        "meta": {
            "final_suffix": True,
            "default_platform": "linkedin",
            "default_lang": "ru",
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
      - agent: Editor agent (crewai.Agent or stub)
      - tools: accepted but unused
      - overrides: dict to override Task kwargs (description, expected_output, context)

    Returns:
      - crewai.Task instance when CrewAI is installed, else
      - {"task_config": ..., "note": "..."} stub.
    """
    cfg = get_task_config()
    overrides = overrides or {}
    log.debug(
        "edit.make_task: agent=%s overrides_keys=%s",
        getattr(agent, "__class__", type("X", (), {})).__name__ if agent is not None else None,
        list(overrides.keys()) if overrides else [],
    )

    params: Dict[str, Any] = {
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
        log.warning("edit.make_task: CrewAI unavailable or Task init failed: %s", str(e))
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
            return s.lstrip("#").strip()
        return s
    return ""


def _pick_slug(output: Union[str, Dict[str, Any]], meta: Optional[Dict[str, Any]], index: int) -> str:
    # Prefer explicit slug, then title, then first heading/line of any text(s)
    if meta and isinstance(meta.get("slug"), str) and meta["slug"].strip():
        return meta["slug"].strip()
    if meta and isinstance(meta.get("title"), str) and meta["title"].strip():
        return meta["title"].strip()

    candidate = ""
    if isinstance(output, str):
        candidate = _first_heading_or_line(output)
    elif isinstance(output, dict):
        # Probe common shapes for any text
        keys_flat = ("linkedin", "telegram", "x", "twitter", "text")
        for k in keys_flat:
            v = output.get(k)
            if isinstance(v, str) and v.strip():
                candidate = _first_heading_or_line(v)
                if candidate:
                    break
        if not candidate and isinstance(output.get("texts"), dict):
            for v in output["texts"].values():
                if isinstance(v, str) and v.strip():
                    candidate = _first_heading_or_line(v)
                    if candidate:
                        break
        if not candidate and isinstance(output.get("posts"), list):
            for it in output["posts"]:
                if isinstance(it, dict) and isinstance(it.get("text"), str):
                    candidate = _first_heading_or_line(it.get("text") or "")
                    if candidate:
                        break
        if not candidate:
            # language buckets {"ru": {...}, "en": {...}}
            for lang_key in ("ru", "en"):
                bucket = output.get(lang_key)
                if not isinstance(bucket, dict):
                    continue
                for v in bucket.values():
                    if isinstance(v, str) and v.strip():
                        candidate = _first_heading_or_line(v)
                        if candidate:
                            break
                if candidate:
                    break

    return candidate or f"post-{index}"


def _norm_platform(p: str) -> str:
    p = (p or "").strip().lower()
    if p == "twitter":
        return "x"
    return p


def _norm_lang(l: str) -> str:
    l = (l or "").strip().lower()
    if l not in {"ru", "en"}:
        return l or "ru"
    return l


def _extract_pl_lang_texts(output: Union[str, Dict[str, Any]], default_pl: str, default_lang: str) -> List[Tuple[str, str, str]]:
    """
    Return list of (platform, lang, text) triples for final saving.
    Tries to discover per-platform texts; falls back to a single (default_pl, default_lang, text).
    Supported shapes:
      - str: single text
      - {"linkedin": str, "telegram": str, "x": str, "twitter": str}
      - {"texts": {... as above ...}}
      - {"posts": [{"platform": "...", "lang": "ru|en", "text": "..."}]}
      - {"ru": {...platforms...}, "en": {...platforms...}}
      - {"final": "..."} or {"text": "..."} accepted as generic text
    """
    triples: List[Tuple[str, str, str]] = []

    if isinstance(output, str):
        if output.strip():
            return [(default_pl, default_lang, output)]

    if not isinstance(output, dict):
        return triples

    # 1) direct platform keys
    for k in ("linkedin", "telegram", "x", "twitter"):
        v = output.get(k)
        if isinstance(v, str) and v.strip():
            triples.append((_norm_platform(k), "ru" if k in {"linkedin", "telegram"} else "en", v))

    # 2) texts bucket
    texts = output.get("texts")
    if isinstance(texts, dict):
        for k in ("linkedin", "telegram", "x", "twitter"):
            v = texts.get(k)
            if isinstance(v, str) and v.strip():
                triples.append((_norm_platform(k), "ru" if k in {"linkedin", "telegram"} else "en", v))

    # 3) language buckets
    for lang_key in ("ru", "en"):
        bucket = output.get(lang_key)
        if isinstance(bucket, dict):
            for k in ("linkedin", "telegram", "x", "twitter"):
                v = bucket.get(k)
                if isinstance(v, str) and v.strip():
                    triples.append((_norm_platform(k), _norm_lang(lang_key), v))

    # 4) posts list with explicit platform/lang
    posts = output.get("posts")
    if isinstance(posts, list):
        for it in posts:
            if not isinstance(it, dict):
                continue
            p = _norm_platform(str(it.get("platform") or ""))
            l = _norm_lang(str(it.get("lang") or ""))
            t = it.get("text")
            if p in {"linkedin", "telegram", "x"} and l in {"ru", "en"} and isinstance(t, str) and t.strip():
                triples.append((p, l, t))

    # 5) generic final/text
    if not triples:
        for k in ("final", "text", "markdown", "md"):
            v = output.get(k)
            if isinstance(v, str) and v.strip():
                triples.append((default_pl, default_lang, v))
                break

    # Deduplicate while preserving order
    seen = set()
    unique: List[Tuple[str, str, str]] = []
    for p, l, t in triples:
        key = (p, l, t.strip())
        if key in seen or not t.strip():
            continue
        seen.add(key)
        unique.append((p, l, t))

    if not unique:
        # final fallback: empty stub with defaults
        unique.append((default_pl, default_lang, ""))

    return unique


def postprocess_save(
    output: Union[str, Dict[str, Any]],
    meta: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str]:
    """
    Save final edited text(s) into out/ as Markdown via writer with '_final.md' suffix.

    Rules:
      - If multiple platform-specific texts found → write each (platform/lang).
      - Otherwise write one file using meta.platform/meta.lang or defaults (linkedin/ru).
      - slug from meta.slug | meta.title | first heading/line | 'post-<index>'.
      - date from meta.date (optional; defaults internally in writer).

    Returns:
      (abs_path: str, rel_or_md_link: str) of the last written file.
    """
    from crew.utils.output_writer import write_post_markdown  # lazy import

    meta = meta or {}
    date_like = meta.get("date")
    default_pl = _norm_platform(str(meta.get("platform") or "linkedin"))
    default_lang = _norm_lang(str(meta.get("lang") or "ru"))

    try:
        idx = int(meta.get("index") or 1)
    except Exception:
        log.warning("edit.postprocess_save: invalid index in meta; using 1")
        idx = 1

    slug = _pick_slug(output, meta, idx)
    triples = _extract_pl_lang_texts(output, default_pl, default_lang)
    log.debug(
        "edit.postprocess_save: date=%r slug=%r items=%s",
        date_like, slug, [(p, l, len(t)) for (p, l, t) in triples],
    )

    last_abs, last_rel = "", ""
    for platform, lang, text in triples:
        try:
            abs_path, rel_path = write_post_markdown(date_like, platform, lang, slug, text, final_suffix=True)
            last_abs, last_rel = abs_path, rel_path
            log.info("edit.postprocess_save: saved %s", rel_path)
        except Exception as e:
            log.error(
                "edit.postprocess_save: failed to save (platform=%s lang=%s): %s",
                platform, lang, str(e),
            )

    return last_abs, last_rel


__all__ = ["get_task_config", "make_task", "postprocess_save"]