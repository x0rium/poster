# -*- coding: utf-8 -*-
"""
Smoke тест пайплайна без CrewAI на mock LLM.

Примеры запуска:
- python -m pytest -q tests/test_tasks_flow.py
- PROJECT_DIR=$PWD python main.py --mock --max-posts 2
- PROJECT_DIR=$PWD python main.py --dry-run
"""
from __future__ import annotations

from pathlib import Path
from argparse import Namespace

# Импортируем конструкторы и хелперы точки входа
from main import (  # [python.build_llm()](main.py:85) [python.build_tools()](main.py:144) [python.build_agents()](main.py:165) [python.build_tasks()](main.py:201) [python.run_crew()](main.py:245) [python.save_outputs()](main.py:337)
    build_llm,
    build_tools,
    build_agents,
    build_tasks,
    run_crew,
    save_outputs,
)


def _make_args(project: Path, *, mock: bool, dry_run: bool, debug: bool = False, plan_structured: bool = False, max_posts: int = 2) -> Namespace:
    return Namespace(
        mock=bool(mock),
        dry_run=bool(dry_run),
        debug=bool(debug),
        plan_structured=bool(plan_structured),
        max_posts=int(max_posts),
        project=project,
    )


def _collect_md_files(out_dir: Path) -> list[Path]:
    if not out_dir.exists():
        return []
    # На всякий случай rglob, хотя writer пишет прямо в out/
    return [p for p in out_dir.rglob("*.md") if p.is_file()]


def test_pipeline_mock_saves_md(env_tmp_out):
    """
    mock=True, dry_run=False — ожидаем, что .md файлы создаются в переназначенном OUT_DIR.
    """
    # Подготовка аргументов
    args = _make_args(Path.cwd(), mock=True, dry_run=False, debug=False, plan_structured=False, max_posts=2)

    # Сборка компонентов
    llm = build_llm(args)
    tools = build_tools(args)
    agents = build_agents(llm, tools, args)
    tasks = build_tasks(agents, tools, args)

    # Запуск пайплайна (без CrewAI при mock)
    results = run_crew(tasks, inputs={"project_dir": str(Path.cwd())}, args=args)
    assert isinstance(results, dict)

    # Сохранение результатов
    save_outputs(results, args)

    out_dir = env_tmp_out["out_dir"]
    md_files = _collect_md_files(out_dir)
    assert len(md_files) >= 1, f"Ожидается хотя бы один .md в {out_dir}, найдено: {md_files}"
    assert all(p.exists() and p.stat().st_size > 0 for p in md_files), "Все найденные .md должны существовать и иметь размер > 0"


def test_dry_run_no_files(env_tmp_out):
    """
    mock=True, dry_run=True — ожидаем, что .md файлы НЕ создаются.
    """
    args = _make_args(Path.cwd(), mock=True, dry_run=True, debug=False, plan_structured=False, max_posts=2)

    llm = build_llm(args)
    tools = build_tools(args)
    agents = build_agents(llm, tools, args)
    tasks = build_tasks(agents, tools, args)

    results = run_crew(tasks, inputs={"project_dir": str(Path.cwd())}, args=args)
    assert isinstance(results, dict)

    # В dry-run режиме save_outputs ничего не пишет
    save_outputs(results, args)

    out_dir = env_tmp_out["out_dir"]
    md_files = _collect_md_files(out_dir)
    assert len(md_files) == 0, f"В dry-run не должно быть .md в {out_dir}, найдено: {md_files}"