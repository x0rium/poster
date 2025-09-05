# -*- coding: utf-8 -*-
"""
Agent module: EN Copywriter

Example usage (pseudo):
    # Prepare LLM (injected from outside)
    # from crew.llm.openrouter_llm import OpenRouterLLM  # [crew/llm/openrouter_llm.py](crew/llm/openrouter_llm.py)
    # llm = OpenRouterLLM(model="...", api_key="...", endpoint="...")

    # No tools required by default (monolith behavior).
    # tools = []

    # Build agent
    # from crew.agents.en_copy import make_agent
    # agent = make_agent(llm=llm, tools=[])

Notes:
- No hard imports of CrewAI at module level (import inside make_agent()).
- LLM and tools are injected by the caller.
- Import-safe: no I/O performed at module import.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, List

from crew.config.settings import get_logger  # [python.get_logger()](crew/config/settings.py:75)


def get_agent_config() -> Dict[str, Any]:
    """
    Return static configuration of the EN Copywriter agent (1:1 with monolith).

    Fields:
      - role: str
      - goal: str
      - backstory: str
      - instructions: str
      - tool_choice: Any | None
      - response_format: dict | None
    """
    role = "EN Copywriter"
    goal = "Делать лаконичные X-треды (EN) с чётким hook и 2–5 твитов."
    backstory = "Tech writer focused on clarity."
    # Instructions mirror en_posts_task.description in the monolith
    instructions = (
        "Create English posts for X/Twitter based on the project analysis from previous tasks.\n\n"
        "REQUIREMENTS:\n"
        "1) Write ONLY about the analyzed project using data from scan + plan tasks\n"
        "2) DO NOT invent features - stick to real project information\n"
        "3) Mention specific technologies and actual project characteristics\n"
        "4) Create engaging X/Twitter thread: hook + 2-5 tweets, respect character limits\n"
        "5) Adapt tone to project type (library/framework/tool/app)\n"
        "6) Be concrete and technical, avoid generic marketing speak\n"
        "7) Use 0-2 relevant hashtags, no spam\n\n"
        "Return response as plain string with thread parts separated by double newlines.\n"
        "Example: 'Tweet 1 about the specific project\\n\\nTweet 2\\n\\nTweet 3'"
    )

    # Monolith used base LLM defaults; keep explicit for clarity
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
    log = get_logger("poster.agent.en_copy")

    cfg = get_agent_config()
    if overrides:
        cfg.update(overrides or {})

    eff_tools: List[Any] = list(tools or [])
    log.debug(
        "Preparing EN Copywriter with tools=%d, tool_choice=%r, has_response_format=%s",
        len(eff_tools), cfg.get("tool_choice"), "yes" if cfg.get("response_format") else "no"
    )

    try:
        from crewai import Agent  # [python.from ... import ...](crew_prototype.py:14)
        import inspect
    except Exception:
        log.warning("CrewAI is not installed; returning configuration stub for '%s'", cfg.get("role"))
        return {"agent_config": cfg, "note": "crewai not installed"}

    # Build kwargs; pass 'instructions' only if Agent supports it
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