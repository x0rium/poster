# -*- coding: utf-8 -*-
"""
Agent module: Codebase Analyst

Example usage (pseudo):
    # Prepare LLM (injected from outside)
    # from crew.llm.openrouter_llm import OpenRouterLLM  # [crew/llm.openrouter_llm.OpenRouterLLM()](crew/llm/openrouter_llm.py:73)
    # llm = OpenRouterLLM(model="...", api_key="...", endpoint="...")

    # Prepare tools (injected from outside; do not import tools here)
    # from crew.tools.repo_safe_dir import SafeDirectoryReadTool       # [python.SafeDirectoryReadTool](crew/tools/repo_safe_dir.py:1)
    # from crew.tools.repo_safe_file import SafeFileReadTool           # [python.SafeFileReadTool](crew/tools/repo_safe_file.py:1)
    # from crew.tools.serper_search import SerperSearchTool            # [python.SerperSearchTool](crew/tools/serper_search.py:1)
    # from crew.tools.crawl_url import CrawlUrlTool                    # [python.CrawlUrlTool](crew/tools/crawl_url.py:1)
    # tools = [list_dir_safe, read_file_safe, serper_search, crawl_url]

    # Build agent
    # from crew.agents.analyst import make_agent                      # [python.make_agent()](crew/agents/analyst.py:68)
    # agent = make_agent(llm=llm, tools=tools)

Notes:
- No hard imports of CrewAI at module level (import inside make_agent()).
- LLM and tools are injected from the caller.
- Import-safe: no I/O performed at import time.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, List

# Logger accessor (safe to import here; real logger created in make_agent())
from crew.config.settings import get_logger  # [python.get_logger()](crew/config/settings.py:75)


def get_agent_config() -> Dict[str, Any]:
    """
    Return static configuration of the Codebase Analyst agent.

    Fields:
      - role: str
      - goal: str
      - backstory: str
      - instructions: str
      - tool_choice: Any | None
      - response_format: dict | None
    """
    role = "Codebase Analyst"
    goal = (
        "Понять назначение проекта, ключевые фичи, преимущества, ограничения, "
        "результаты бенчмарков и планы roadmap из репозитория и внешних источников."
    )
    backstory = "Опытный разработчик/техписатель, быстро погружается в код и контекст."
    # Instructions 1:1 с описанием scan_task из монолита
    instructions = (
        "Проанализируй проект и создай подробное описание.\n\n"
        "ШАГИ:\n"
        "1) Используй list_dir_safe чтобы получить список файлов в проекте\n\n"
        "2) Найди и прочитай ключевые файлы в приоритетном порядке:\n"
        "   ПРИОРИТЕТ 1 (обязательно): README*, CLAUDE*, package.json, requirements*, setup.py, pyproject.toml\n"
        "   ПРИОРИТЕТ 2 (если полезно): главный скрипт (main.py, app.py, index.js и т.д.)\n"
        "   ПРИОРИТЕТ 3 (при необходимости): файлы конфигурации, документация\n"
        "   ИЗБЕГАЙ: больших файлов >20KB, если они не критичны для понимания проекта\n\n"
        "3) Из прочитанных файлов извлеки информацию о:\n"
        "   - Названии проекта\n"
        "   - Основном назначении и функциях\n"
        "   - Используемых технологиях и зависимостях\n"
        "   - Целевой аудитории\n"
        "   - Архитектуре (если описана)\n\n"
        "4) Верни результат в JSON формате:\n"
        "{\n"
        '  "project_name": "название из README или package.json",\n'
        '  "mission": "краткое описание назначения проекта",\n'
        '  "features": ["основные", "функции", "проекта"],\n'
        '  "technologies": ["язык", "фреймворк", "библиотеки"],\n'
        '  "audience": "целевая аудитория",\n'
        '  "architecture": "описание архитектуры если есть"\n'
        "}\n\n"
        "ВАЖНО: Анализируй реальный проект, не придумывай информацию!"
    )

    # В монолите: analyst_llm.tool_choice = "any"
    tool_choice: Optional[Any] = "any"

    # На этапе scan строгий JSON выключен — response_format=None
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
    - Attaches response_format and tool_choice to the provided LLM if applicable (attributes exist).
    - Overrides dictionary can replace any config keys (role, goal, backstory, instructions, tool_choice, response_format).

    Returns:
      - crewai.Agent instance when CrewAI is installed, else
      - {"agent_config": ..., "note": "crewai not installed"}
    """
    log = get_logger("poster.agent.analyst")

    cfg = get_agent_config()
    if overrides:
        cfg.update(overrides or {})

    # Tools are injected from outside
    eff_tools: List[Any] = list(tools or [])

    # Try to import CrewAI Agent lazily and build a real agent
    try:
        from crewai import Agent  # [python.from ... import ...](crew_prototype.py:14)
        import inspect
    except Exception:
        log.warning("CrewAI is not installed; returning configuration stub for '%s'", cfg.get("role"))
        return {"agent_config": cfg, "note": "crewai not installed"}

    # Attach response_format/tool_choice to LLM if provided and supported
    rf = cfg.get("response_format")
    if rf and hasattr(llm, "response_format"):
        try:
            setattr(llm, "response_format", rf)
            log.debug("Attached response_format to LLM for '%s'", cfg.get("role"))
        except Exception as e:
            log.debug("Failed to set response_format on LLM: %s", e)
    tc = cfg.get("tool_choice")
    if tc is not None and hasattr(llm, "tool_choice"):
        try:
            setattr(llm, "tool_choice", tc)
            log.debug("Attached tool_choice=%r to LLM for '%s'", tc, cfg.get("role"))
        except Exception as e:
            log.debug("Failed to set tool_choice on LLM: %s", e)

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
        cfg["role"], len(eff_tools), "yes" if rf else "no", tc,
    )
    return agent