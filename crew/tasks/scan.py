"""
crew.tasks.scan
- Repo scanning task module (list/read files + optional web tools).
- Import-safe: no CrewAI import at module level. Lazy inside make_task().

Example usage (do not execute on import):
    # 1) Build agent (lazily inside your code)
    #    from crew.agents.analyst import make_agent as make_analyst
    #    analyst = make_analyst(llm=my_llm)
    #
    # 2) Prepare tools (from crew.tools.* or custom)
    #    tools = [list_dir_safe, read_file_safe, serper_search, crawl_url]
    #
    # 3) Create task
    #    from crew.tasks.scan import get_task_config, make_task
    #    task = make_task(agent=analyst, tools=tools)
    #
    # No postprocess_save for scan (it returns summary in-memory).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from crew.config.settings import get_logger


# Shared logger (import-safe)
log = get_logger("poster")


def get_task_config() -> Dict[str, Any]:
    """
    Return static configuration describing the scanning task.
    - No strict JSON: model can return text or loose JSON.
    - Tools are expected: repo listing/reading and optionally web tools.
    """
    return {
        "name": "scan",
        "description": (
            "1) Use safe directory listing tool with empty pattern.\n"
            "2) If Count: 0 — retry with pattern='**/*'.\n"
            "3) If still 0 — return summary with readme=false and empty arrays (no invention).\n"
            "4) Otherwise pick README*, requirements*, package*.json, docs/**, src/** from 'File paths:' "
            "and read them via safe file tool. Extract facts: mission, features, metrics, constraints, audience, links, roadmap, readme."
        ),
        "expected_output": "Текстовое резюме и/или свободный JSON с фактами по проекту.",
        "notes": [
            "Отключён строгий JSON: важнее фактические вызовы инструментов.",
            "Инструменты: list_dir_safe, read_file_safe, опционально serper_search/crawl_url.",
        ],
        "requires_tools": True,
        "agents_refs": ["Analyst"],
        "meta": {
            "strict_json": False,
        },
    }


def make_task(
    agent: Any,
    tools: Optional[List[Any]] = None,
    overrides: Optional[Dict[str, Any]] = None,
):
    """
    Lazy-creates a CrewAI Task if CrewAI is available; otherwise returns a safe stub dict.

    Params:
      - agent: Analyst agent (crewai.Agent or stub)
      - tools: list of repo/web tools objects compatible with CrewAI (optional)
      - overrides: dict to override selected Task kwargs (description, expected_output, context, tools)

    Returns:
      - crewai.Task instance when CrewAI is installed, else
      - {"task_config": ..., "note": "..."} stub.
    """
    cfg = get_task_config()
    overrides = overrides or {}
    log.debug(
        "scan.make_task: agent=%s tools=%s overrides_keys=%s",
        getattr(agent, "__class__", type("X", (), {})).__name__ if agent is not None else None,
        bool(tools),
        list(overrides.keys()) if overrides else [],
    )

    params: Dict[str, Any] = {
        "description": overrides.get("description", cfg["description"]),
        "expected_output": overrides.get("expected_output", cfg["expected_output"]),
        "agent": agent,
    }
    # tools
    if tools:
        params["tools"] = tools
    if "tools" in overrides and overrides.get("tools") is not None:
        params["tools"] = overrides["tools"]
    # optional context passthrough
    if "context" in overrides:
        params["context"] = overrides["context"]

    try:
        from crewai import Task  # [python.from ... import ...](crew_prototype.py:14)
        task = Task(**params)
        return task
    except Exception as e:
        log.warning("scan.make_task: CrewAI unavailable or Task init failed: %s", str(e))
        return {
            "task_config": cfg,
            "note": "crewai not installed or Task init failed",
            "error": str(e),
        }