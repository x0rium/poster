# -*- coding: utf-8 -*-
"""
Agent module: RU Copywriter

Example usage (pseudo):
    # Prepare LLM (injected from outside)
    # from crew.llm.openrouter_llm import OpenRouterLLM
    # llm = OpenRouterLLM(model="...", api_key="...", endpoint="...")

    # No tools are required by default for RU Copywriter in the monolith.
    # tools = []

    # Build agent
    # from crew.agents.ru_copy import make_agent
    # agent = make_agent(llm=llm, tools=[])

Notes:
- No hard imports of CrewAI at module level (import inside make_agent()).
- LLM and tools are injected from the caller.
- Import-safe: no I/O performed at import time.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, List

from crew.config.settings import get_logger  # [python.get_logger()](crew/config/settings.py:75)


def get_agent_config() -> Dict[str, Any]:
    """
    Return static configuration of the RU Copywriter agent (1:1 with monolith).

    Fields:
      - role: str
      - goal: str
      - backstory: str
      - instructions: str
      - tool_choice: Any | None
      - response_format: dict | None
    """
    role = "RU Copywriter"
    goal = (
        "Писать естественные русские посты без клише; LinkedIn — 800–1200 зн.; "
        "Telegram — 200–600 слов; опираться на факты из кода/коммитов/внешних источников."
    )
    backstory = "Редактор техсообщества, влюблён в конкретику."
    # Instructions mirror ru_posts_task.description (monolith)
    instructions = (
        "Создай тексты постов на русском языке для LinkedIn и Telegram на основе анализа проекта.\n\n"
        "ТРЕБОВАНИЯ:\n"
        "1) Используй ТОЛЬКО информацию о проекте из предыдущих задач (scan + plan)\n"
        "2) НЕ придумывай функции - опирайся на реальные данные о проекте\n"
        "3) Упоминай конкретные технологии и особенности проекта\n"
        "4) Стиль: конкретика, живая разговорность, без маркетинговых клише\n"
        "5) Адаптируй тон под тип проекта (библиотека/фреймворк/утилита/приложение)\n"
        "6) Добавь 2-3 варианта заголовков, placeholders для UTM-меток\n\n"
        "Верни ответ в JSON формате:\n"
        "{\n"
        '  "linkedin": "пост для LinkedIn про конкретный проект",\n'
        '  "telegram": "пост для Telegram про конкретный проект"\n'
        "}"
    )

    # Monolith used base LLM defaults (tool_choice='auto' by default)
    tool_choice: Optional[Any] = "auto"
    response_format: Optional[Dict[str, Any]] = None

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
    - Overrides dictionary can replace any config keys (role, goal, backstory, instructions, tool_choice, response_format).

    Returns:
      - crewai.Agent instance when CrewAI is installed, else
      - {"agent_config": ..., "note": "crewai not installed"}
    """
    log = get_logger("poster.agent.ru_copy")

    cfg = get_agent_config()
    if overrides:
        cfg.update(overrides or {})

    eff_tools: List[Any] = list(tools or [])
    log.debug(
        "Preparing RU Copywriter with tools=%d, tool_choice=%r, has_response_format=%s",
        len(eff_tools), cfg.get("tool_choice"), "yes" if cfg.get("response_format") else "no"
    )

    try:
        from crewai import Agent  # [python.from ... import ...](crew_prototype.py:14)
        import inspect
    except Exception:
        log.warning("CrewAI is not installed; returning configuration stub for '%s'", cfg.get("role"))
        return {"agent_config": cfg, "note": "crewai not installed"}

    # Prepare Agent kwargs; pass 'instructions' only if Agent signature supports it
    agent_kwargs: Dict[str, Any] = {
        "role": cfg["role"],
        "goal": cfg["goal"],
        "backstory": cfg["backstory"],
        "llm": llm,
        "tools": eff_tools,
        "verbose": True,
        "allow_delegation": False,  # 1:1 with monolith
    }
    try:
        sig = inspect.signature(Agent)
        if "instructions" in sig.parameters:
            agent_kwargs["instructions"] = cfg["instructions"]
    except Exception:
        pass

    agent = Agent(**agent_kwargs)

    log.debug(
        "Built Agent(role=%r, tools=%d, response_format=%s, tool_choice=%r)",
        cfg["role"], len(eff_tools), "no", cfg.get("tool_choice"),
    )
    return agent