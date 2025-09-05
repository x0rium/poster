"""
crew.tasks.en_posts
- EN post generation task module (X/Twitter threads).
- Import-safe: no CrewAI import at module level. Lazy inside make_task().

Example usage (do not execute on import):
    # 1) Build agent (EN Copywriter)
    #    from crew.agents.en_copy import make_agent as make_en_copy
    #    en_agent = make_en_copy(llm=my_llm)
    #
    # 2) Create task
    #    from crew.tasks.en_posts import get_task_config, make_task, postprocess_save
    #    task = make_task(agent=en_agent)
    #
    # 3) After task completion, save output
    #    abs_path, rel_link = postprocess_save(output, meta={
    #        "date": "2025-09-04",
    #        "title": "Release notes",
    #        "slug": "release",
    #        "index": 2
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
    Return static configuration describing the EN posts task.

    - Platform: x
    - Language: en
    - Expected output: EN thread text (single or multi-post)
    """
    return {
        "name": "en_posts",
        "description": (
            "Сгенерируй посты/треды на английском для X: hook + 2–5 твитов, "
            "жёсткие лимиты символов, 0–2 хэштега, без спама."
        ),
        "expected_output": "Text/EN thread for X (Markdown ok).",
        "notes": [
            "Может возвращать единый текст (string) или структуру с тредом/списком постов.",
            "Сохранение .md выполняется через вспомогательную функцию postprocess_save().",
        ],
        "requires_tools": False,
        "agents_refs": ["EN Copywriter"],
        "meta": {
            "platforms": ["x"],
            "lang": "en",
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
      - agent: EN Copywriter agent (crewai.Agent or stub)
      - tools: accepted but unused
      - overrides: dict to override Task kwargs (description, expected_output, context)

    Returns:
      - crewai.Task instance when CrewAI is installed, else
      - {"task_config": ..., "note": "..."} stub.
    """
    cfg = get_task_config()
    overrides = overrides or {}
    log.debug(
        "en_posts.make_task: agent=%s overrides_keys=%s",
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
        log.warning("en_posts.make_task: CrewAI unavailable or Task init failed: %s", str(e))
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
    Heuristic to detect meaningful content:
      - non-empty string after strip()
      - not equal to markers like "[no content]"
      - after removing markup characters, something remains
      - length >= 10
    """
    if not isinstance(s, str):
        return False
    t = s.strip()
    if not t:
        return False
    low = t.lower()
    if low in {"[no content]", "[no-content]", "(no content)", "(empty)", "n/a"}:
        return False
    if len(re.sub(r"[#\\-\\s`*_]+", "", t)) == 0:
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
        # common shapes: {"x": "..."} or {"twitter": "..."}, {"texts": {...}}, {"posts":[{"platform":"x","text":".."}]}
        if isinstance(output.get("x"), str):
            candidate = _first_heading_or_line(output.get("x") or "")
        if not candidate and isinstance(output.get("twitter"), str):
            candidate = _first_heading_or_line(output.get("twitter") or "")
        if not candidate and isinstance(output.get("texts"), dict):
            texts = output["texts"]
            for k in ("x", "twitter"):
                if isinstance(texts.get(k), str):
                    candidate = _first_heading_or_line(texts.get(k) or "")
                    if candidate:
                        break
        if not candidate and isinstance(output.get("posts"), list):
            for it in output["posts"]:
                if isinstance(it, dict) and str(it.get("platform") or "").strip().lower() in {"x", "twitter"}:
                    candidate = _first_heading_or_line(it.get("text") or "")
                    if candidate:
                        break
    if candidate:
        return candidate
    return f"post-{index}"


def _extract_x_text(output: Union[str, Dict[str, Any]]) -> str:
    """
    Normalize the output into a single X-thread text.

    Supported shapes:
      - str: single text
      - {"x": str} / {"twitter": str}
      - {"texts": {"x": str, ...}}
      - {"posts": [{"platform": "x"/"twitter", "text": str}, ...]} -> joined by blank lines
      - {"threads": [str, ...]} -> joined
    """
    if isinstance(output, str):
        return output

    if not isinstance(output, dict):
        return ""

    # direct fields
    for k in ("x", "twitter"):
        v = output.get(k)
        if isinstance(v, str) and v.strip():
            return v

    # nested "texts"
    texts = output.get("texts")
    if isinstance(texts, dict):
        for k in ("x", "twitter"):
            v = texts.get(k)
            if isinstance(v, str) and v.strip():
                return v

    # list of posts with platform+text
    posts = output.get("posts")
    if isinstance(posts, list):
        parts: List[str] = []
        for it in posts:
            if not isinstance(it, dict):
                continue
            p = str(it.get("platform") or "").strip().lower()
            t = it.get("text")
            if p in {"x", "twitter"} and isinstance(t, str) and t.strip():
                parts.append(t.strip())
        if parts:
            return "\n\n".join(parts)

    # threads list
    threads = output.get("threads")
    if isinstance(threads, list):
        parts = [str(x).strip() for x in threads if isinstance(x, (str, int, float)) and str(x).strip()]
        if parts:
            return "\n\n".join(parts)

    return ""


def postprocess_save(
    output: Union[str, Dict[str, Any], Any],  # Accept TaskOutput objects too
    meta: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str]:
    """
    Save EN/X thread into out/ as a Markdown file via writer.

    Rules:
      - Platform: x
      - lang="en"
      - slug from meta.slug | meta.title | first heading/line of text | 'post-<index>'
      - date from meta.date (optional; defaults to today inside writer)

    Returns:
      (abs_path: str, rel_or_md_link: str)
    """
    from crew.utils.output_writer import write_post_markdown  # lazy import

    # Handle TaskOutput objects
    if hasattr(output, 'raw'):
        actual_output = output.raw
        log.debug("en_posts.postprocess_save: extracting from TaskOutput.raw")
    elif hasattr(output, 'output'):
        actual_output = output.output
        log.debug("en_posts.postprocess_save: extracting from TaskOutput.output")
    else:
        actual_output = output
        log.debug("en_posts.postprocess_save: using output directly")
    
    meta = meta or {}
    date_like = meta.get("date")
    try:
        idx = int(meta.get("index") or 1)
    except Exception:
        log.warning("en_posts.postprocess_save: invalid index in meta; using 1")
        idx = 1

    text = _extract_x_text(actual_output)
    if not _is_meaningful_text(text):
        log.warning("en_posts.postprocess_save: no text detected; skipping file creation")
        return "", ""

    slug = _pick_slug(output, meta, idx)
    log.debug(
        "en_posts.postprocess_save: date=%r slug=%r platform=x",
        date_like, slug,
    )

    try:
        abs_path, rel_path = write_post_markdown(date_like, "x", "en", slug, text, final_suffix=False)
        log.info("en_posts.postprocess_save: saved %s", rel_path)
        return abs_path, rel_path
    except Exception as e:
        log.error("en_posts.postprocess_save: failed to save: %s", str(e))
        return "", ""


__all__ = ["get_task_config", "make_task", "postprocess_save"]