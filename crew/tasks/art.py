"""
crew.tasks.art
- Visual briefs (+ optional generation) task module.
- Import-safe: no CrewAI import at module level. Lazy inside make_task().
- No disk I/O integration for images at this step (helpers exist in writer; actual generation/saving will be wired later).

Example usage (do not execute on import):
    # 1) Build agent (Art Director)
    #    from crew.agents.art import make_agent as make_art
    #    art_agent = make_art(llm=my_llm)
    #
    # 2) Create task
    #    from crew.tasks.art import get_task_config, make_task
    #    task = make_task(agent=art_agent, overrides={"context": [plan_task]})
    #
    # 3) Post-processing:
    #    At this step we do NOT save images; expect text briefs and (optionally) links/base64 from LLM.

References:
- Logger factory: [python.get_logger()](crew/config/settings.py:75)
"""

from __future__ import annotations

from typing import Any, Dict, Optional, List

from crew.config.settings import get_logger

# Shared logger (import-safe)
log = get_logger("poster")


def get_task_config() -> Dict[str, Any]:
    """
    Return static configuration describing the visual brief / optional generation task.

    Expected behavior:
      - For each planned post, prepare a concise image brief (objects, style, color, captions).
      - Optionally call image generation via upstream tools/LLM (links/base64 in text form).
      - At this migration step: do NOT write image files from here.
    """
    return {
        "name": "art",
        "description": (
            "Для каждого запланированного поста сделай короткий image‑brief (объекты, стиль, цвет, надписи). "
            "Опционально добавь генерацию изображений через модель (ссылки/base64). "
            "Верни текстовый brief и/или ссылки на изображения и alt‑тексты."
        ),
        "expected_output": "Текстовый brief и/или ссылки/base64 изображений; alt‑тексты.",
        "notes": [
            "На этом шаге запись изображений на диск не интегрирована; подключим позже.",
            "Если модель вернула base64 — сохраняйте как текст/ссылки, не вызывая I/O.",
        ],
        "requires_tools": False,
        "agents_refs": ["Art Director"],
        "meta": {
            "image_generation": "optional",
            "save_images": False,
        },
    }


def make_task(
    agent: Any,
    tools: Optional[List[Any]] = None,  # accepted for API symmetry; unused by default
    overrides: Optional[Dict[str, Any]] = None,
):
    """
    Lazy-creates a CrewAI Task if CrewAI is available; otherwise returns a safe stub dict.

    Params:
      - agent: Art Director agent (crewai.Agent or stub)
      - tools: accepted but unused
      - overrides: dict to override Task kwargs (description, expected_output, context)

    Returns:
      - crewai.Task instance when CrewAI is installed, else
      - {"task_config": ..., "note": "..."} stub.
    """
    cfg = get_task_config()
    overrides = overrides or {}
    log.debug(
        "art.make_task: agent=%s overrides_keys=%s",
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
        log.warning("art.make_task: CrewAI unavailable or Task init failed: %s", str(e))
        return {
            "task_config": cfg,
            "note": "crewai not installed or Task init failed",
            "error": str(e),
        }


__all__ = ["get_task_config", "make_task"]