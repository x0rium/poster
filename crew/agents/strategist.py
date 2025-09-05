# -*- coding: utf-8 -*-
"""
Agent module: Content Strategist

Example usage (pseudo):
    # Prepare LLM (injected from outside)
    # from crew.llm.openrouter_llm import OpenRouterLLM
    # llm = OpenRouterLLM(model="...", api_key="...", endpoint="...")

    # Optional web tools (injected from outside; do not import tools here)
    # from crew.tools.serper_search import SerperSearchTool
    # from crew.tools.crawl_url import CrawlUrlTool
    # tools = [serper_search, crawl_url]

    # Build agent
    # from crew.agents.strategist import make_agent
    # agent = make_agent(llm=llm, tools=tools)

Notes:
- No hard imports of CrewAI at module level (import inside make_agent()).
- LLM and tools are injected from the caller.
- Optional JSON Schema (response_format) is attached if available (crew.schemas.plan.plan_schema).
- Import-safe: no I/O performed at import time.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, List

# Logger accessor (safe to import here; real logger created in make_agent())
from crew.config.settings import get_logger  # [python.get_logger()](crew/config/settings.py:75)

# Optional import of plan schema (can be added later in the project)
try:  # Strategist uses structured outputs for plans
    from crew.schemas.plan import plan_schema  # [python.from ... import ...](crew/schemas/__init__.py:1)
except Exception:  # schema file may not exist yet
    plan_schema = None  # type: ignore


def _build_plan_response_format() -> Optional[Dict[str, Any]]:
    """
    Mirror monolith plan_response_format:
    {
      "type": "json_schema",
      "json_schema": {"name": "content_plan", "strict": True, "schema": plan_schema}
    }
    """
    if plan_schema is None:
        return None
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "content_plan",
            "strict": True,
            "schema": plan_schema,
        },
    }


def get_agent_config() -> Dict[str, Any]:
    """
    Return static configuration of the Content Strategist agent.

    Fields:
      - role: str
      - goal: str
      - backstory: str
      - instructions: str
      - tool_choice: Any | None
      - response_format: dict | None (plan schema if available)
    """
    role = "Content Strategist"
    goal = (
        "Сформировать контент-план под LinkedIn/Telegram (RU) и X(EN) на 2–3 недели "
        "с целями, форматами, CTA и ссылками."
    )
    backstory = "Маркетолог B2B/SaaS с опытом DevRel."
    # Instructions are taken 1:1 from plan_task description in the monolith
    instructions = (
        "Создай контент-план на основе информации о проекте из предыдущей задачи.\n\n"
        "ВАЖНО:\n"
        "1) Проанализируй JSON с данными о проекте (название, назначение, технологии, аудитория)\n"
        "2) Создай посты ТОЛЬКО про проанализированный проект и его реальные возможности\n"
        "3) НЕ изобретай функции - используй только информацию из анализа кода\n"
        "4) Подготовь план на 2-3 недели для LinkedIn(RU), Telegram(RU), X(EN)\n"
        "5) Адаптируй контент под тип проекта (библиотека, приложение, инструмент и т.д.)\n"
        "6) Для каждого поста укажи: platform, lang, date, title, goal, format, cta, links, risks\n\n"
        "Верни JSON: {\"schedule\": [список постов про конкретный проект]}"
    )

    # In monolith: strategist_llm defaulted to tool_choice='auto' (not explicitly overridden)
    tool_choice: Optional[Any] = "auto"

    response_format = _build_plan_response_format()

    return {
        "role": role,
        "goal": goal,
        "backstory": backstory,
        "instructions": instructions,
        "tool_choice": tool_choice,
        "response_format": response_format,
    }


def make_agent(llm: Any, tools: Optional[List[Any]] = None, overrides: Optional[Dict[str, Any]] = None) -> Any:
    """
    Create the CrewAI Agent if CrewAI is available; otherwise return a safe stub dict.

    - Optional import of CrewAI is done inside this function.
    - If response_format is present, attach it to the provided LLM (llm.response_format), as in monolith.
    - Overrides dictionary can replace any config keys (role, goal, backstory, instructions, tool_choice, response_format).

    Returns:
      - crewai.Agent instance when CrewAI is installed, else
      - {"agent_config": ..., "note": "crewai not installed"}
    """
    log = get_logger("poster.agent.strategist")

    cfg = get_agent_config()
    if overrides:
        cfg.update(overrides or {})

    eff_tools: List[Any] = list(tools or [])

    # Try to import CrewAI Agent lazily and build a real agent
    try:
        from crewai import Agent  # [python.from ... import ...](crew_prototype.py:14)
        import inspect  # local import to avoid global dependency
    except Exception:
        log.warning("CrewAI is not installed; returning configuration stub for '%s'", cfg.get("role"))
        return {"agent_config": cfg, "note": "crewai not installed"}

    # Attach response_format to LLM if provided
    rf = cfg.get("response_format")
    if rf:
        try:
            if hasattr(llm, "response_format"):
                setattr(llm, "response_format", rf)
                log.debug("Attached response_format to LLM for '%s'", cfg.get("role"))
            else:
                log.debug("LLM has no 'response_format' attribute; skipping attach for '%s'", cfg.get("role"))
        except Exception as e:
            log.debug("Failed to set response_format on LLM: %s", e)

    # Prepare Agent kwargs; pass 'instructions' only if Agent signature supports it
    agent_kwargs: Dict[str, Any] = {
        "role": cfg["role"],
        "goal": cfg["goal"],
        "backstory": cfg["backstory"],
        "llm": llm,
        "tools": eff_tools,
        "verbose": True,
        "allow_delegation": True,  # 1:1 with monolith
    }
    try:
        sig = inspect.signature(Agent)
        if "instructions" in sig.parameters:
            agent_kwargs["instructions"] = cfg["instructions"]
    except Exception:
        # If signature inspection fails, avoid passing possibly unsupported args
        pass

    agent = Agent(**agent_kwargs)

    log.debug(
        "Built Agent(role=%r, tools=%d, response_format=%s, tool_choice=%r)",
        cfg["role"], len(eff_tools), "yes" if rf else "no", cfg.get("tool_choice"),
    )
    return agent