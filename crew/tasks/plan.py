"""
crew.tasks.plan
- Content plan task module (2–3 weeks schedule).
- Import-safe: no CrewAI import at module level. Lazy inside make_task().

Example usage (do not execute on import):
    # 1) Build agent (Strategist)
    #    from crew.agents.strategist import make_agent as make_strategist
    #    strategist = make_strategist(llm=my_llm)
    #
    # 2) Create task
    #    from crew.tasks.plan import get_task_config, make_task
    #    task = make_task(agent=strategist)
    #
    #    # Optional: agent.llm may receive response_format from plan_schema if available.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, List

from crew.config.settings import get_logger

# Shared logger (import-safe)
log = get_logger("poster")


def _try_get_plan_schema_response_format() -> Optional[Dict[str, Any]]:
    """
    Try to import plan_schema from crew.schemas.plan and build OpenRouter response_format.
    Returns:
      - dict suitable for OpenRouterLLM.response_format, or None if unavailable.
    """
    try:
        # Optional import: schema file may not exist yet
        from crew.schemas.plan import plan_schema  # type: ignore
    except Exception:
        log.debug("plan: crew.schemas.plan.plan_schema is unavailable; proceeding without response_format")
        return None

    if not isinstance(plan_schema, dict) or not plan_schema:
        log.warning("plan: plan_schema is invalid; expected non-empty dict")
        return None

    return {
        "type": "json_schema",
        "json_schema": {"name": "content_plan", "strict": True, "schema": plan_schema},
    }


def get_task_config() -> Dict[str, Any]:
    """
    Return static configuration describing the planning task.
    - Structured outputs: optional (applied to agent.llm if possible).
    - No disk I/O here.
    """
    return {
        "name": "plan",
        "description": (
            "На основе JSON-фактов составь контент‑план на 2–3 недели для LinkedIn (RU), "
            "Telegram (RU) и X (EN): темы, цели, формат, CTA, ссылки, риски. Верни JSON schedule[]."
        ),
        "expected_output": "JSON с ключом schedule[]: элементы включают platform, lang, date, title, goal, format, cta, links, risks.",
        "notes": [
            "Structured outputs: optional — используем plan_schema если доступно.",
            "Строгий JSON разрешён только для плана (если поддерживается моделью и адаптером).",
        ],
        "requires_tools": False,
        "agents_refs": ["Strategist"],
        "meta": {
            "structured_outputs": "optional",
            "schema_ref": "crew/schemas/plan.py:plan_schema",
        },
    }


def make_task(
    agent: Any,
    tools: Optional[List[Any]] = None,  # not used, accepted for symmetry
    overrides: Optional[Dict[str, Any]] = None,
):
    """
    Lazy-creates a CrewAI Task if CrewAI is available; otherwise returns a safe stub dict.

    Behavior:
      - If plan_schema is available and agent.llm has attribute 'response_format', attach it (optional).
      - Do not perform any I/O during import; only on function call.

    Params:
      - agent: Strategist agent (crewai.Agent or stub)
      - tools: accepted but unused by default
      - overrides: dict to override Task kwargs (description, expected_output, context)

    Returns:
      - crewai.Task instance when CrewAI is installed, else
      - {"task_config": ..., "note": "..."} stub.
    """
    cfg = get_task_config()
    overrides = overrides or {}
    log.debug(
        "plan.make_task: agent=%s overrides_keys=%s",
        getattr(agent, "__class__", type("X", (), {})).__name__ if agent is not None else None,
        list(overrides.keys()) if overrides else [],
    )

    # Optional: attach response_format onto agent.llm (if present)
    try:
        rf = _try_get_plan_schema_response_format()
        if rf is not None and hasattr(agent, "llm") and hasattr(getattr(agent, "llm"), "__dict__"):
            llm = getattr(agent, "llm")
            # Only set if attribute exists or can be added safely
            try:
                setattr(llm, "response_format", rf)
                log.debug("plan.make_task: response_format attached to agent.llm")
            except Exception as e:
                log.warning("plan.make_task: failed to set response_format on llm: %s", str(e))
    except Exception as e:
        log.warning("plan.make_task: response_format wiring failed: %s", str(e))

    params: Dict[str, Any] = {
        "description": overrides.get("description", cfg["description"]),
        "expected_output": overrides.get("expected_output", cfg["expected_output"]),
        "agent": agent,
    }
    if "context" in overrides:
        params["context"] = overrides["context"]

    try:
        from crewai import Task  # [python.from ... import ...](crew_prototype.py:14)
        task = Task(**params)
        return task
    except Exception as e:
        log.warning("plan.make_task: CrewAI unavailable or Task init failed: %s", str(e))
        return {
            "task_config": cfg,
            "note": "crewai not installed or Task init failed",
            "error": str(e),
        }