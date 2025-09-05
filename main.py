#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Poster — полноценная точка входа.

Функциональность:
- Парсит CLI флаги (--project, --debug, --dry-run, --mock, --plan-structured, --max-posts)
- Инициализирует окружение/логгер, печатает конфиг (модель, базовый URL, директории out/)
- Создаёт LLM (OpenRouterLLM) или MockLLM (при --mock) с безопасными дефолтами
- Инициализирует инструменты (safe repo + web)
- Собирает агентов (аналитик, стратег, RU/EN копирайтеры, редактор, арт)
- Создаёт задачи (scan → plan → ru/en → edit → art)
- При наличии CrewAI: собирает Crew и выполняет kickoff по сценарию
- Вызывает postprocess_save() для RU/EN/Edit (с учётом --max-posts), writer сохраняет .md
- Поддерживает --dry-run (без сетевых вызовов/записи файлов) и отсутствие CrewAI (печать сухого плана)

Примеры запуска (как комментарии, НЕ выполнять на импорт):
  # python main.py --project /abs/path/to/repo --debug
  # python main.py --project /abs/path/to/repo --dry-run
  # python main.py --project /abs/path/to/repo --mock --max-posts 2
"""

from __future__ import annotations

import argparse
import logging
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

# Import-safe: только аксессоры/логгер/пути (без I/O)
from crew.config.settings import (
    load_env,            # [python.load_env()](crew/config/settings.py:36)
    get_env,             # [python.get_env()](crew/config/settings.py:49)
    get_logger,          # [python.get_logger()](crew/config/settings.py:75)
    get_project_dir,     # [python.get_project_dir()](crew/config/settings.py:102)
    get_out_dir,         # [python.get_out_dir()](crew/config/settings.py:115)
    get_images_dir,      # [python.get_images_dir()](crew/config/settings.py:124)
    ensure_output_dirs,  # [python.ensure_output_dirs()](crew/config/settings.py:133)
    get_openrouter_model,  # [python.get_openrouter_model()](crew/config/settings.py:154)
    get_openrouter_base,   # [python.get_openrouter_base()](crew/config/settings.py:150)
)

# Типы для результатов
ResultType = Union[str, Dict[str, Any], List[Any], None]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Poster — multi-agent content crew")
    parser.add_argument(
        "--project",
        type=str,
        default=None,
        help="Путь к репозиторию (abs/rel). Если не указано — берётся из ENV PROJECT_DIR или '.'.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Включить подробные DEBUG-логи.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Сухой прогон: инициализация без сетевых вызовов и записи файлов.",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Заменить LLM заглушкой (детерминированные ответы).",
    )
    parser.add_argument(
        "--plan-structured",
        action="store_true",
        help="Включить строгий JSON для плана (если схема доступна).",
    )
    parser.add_argument(
        "--max-posts",
        type=int,
        default=999999,
        help="Максимум постов для сохранения (ограничение списка в результатах). По умолчанию без ограничений.",
    )
    return parser.parse_args()


def build_llm(args: argparse.Namespace) -> Any:
    """
    Вернуть инстанс LLM:
      - OpenRouterLLM по умолчанию, с безопасными дефолтами для tool_choice/parallel_tool_calls
      - MockLLM при --mock (для smoke-тестов; без сетевых вызовов)
    """
    log = get_logger("poster")
    if args.mock:
        class MockLLM:
            # Эмулируем атрибуты, которые могут присваиваться агентами/тасками
            tool_choice: Optional[Union[str, Dict[str, Any]]] = "auto"
            parallel_tool_calls: Optional[bool] = True
            response_format: Optional[Dict[str, Any]] = None
            stop: Optional[Union[str, List[str]]] = None
            model: str = "mock/model"
            temperature: float = 0.0

            def __init__(self) -> None:
                self.log = get_logger("poster.llm.mock")

            def supports_function_calling(self) -> bool:
                return True

            def get_context_window_size(self) -> int:
                return 32768

            def call(self, messages, tools=None, callbacks=None, available_functions=None,
                     tool_choice=None, parallel_tool_calls=None, response_format=None, **kwargs) -> Union[str, Dict[str, Any]]:
                # Возвращаем простой эхo/заготовки по последней фазе пайплайна.
                user_txt = ""
                try:
                    if isinstance(messages, list) and messages:
                        last = messages[-1]
                        user_txt = (last.get("content") or "") if isinstance(last, dict) else str(last)
                except Exception:
                    pass
                return f"[MOCK LLM] {user_txt}".strip() or "[MOCK LLM]"
        llm = MockLLM()
        log.info("LLM: using MockLLM (mock enabled)")
        return llm

    # Реальный адаптер OpenRouterLLM
    from crew.llm.openrouter_llm import OpenRouterLLM  # [python.OpenRouterLLM](crew/llm/openrouter_llm.py:54)
    llm = OpenRouterLLM(
        model=None,               # из ENV
        api_key=None,             # из ENV
        api_base=None,            # из ENV
        endpoint=None,            # из ENV
        temperature=0.4,
        tool_choice="auto",
        parallel_tool_calls=True,
        response_format=None,     # план при необходимости включим через агента-стратега
        timeout=180,
        max_retries=3,
    )
    log.info("LLM: OpenRouterLLM model=%s base=%s", llm.model, get_openrouter_base())
    return llm


def build_tools(args: argparse.Namespace) -> Dict[str, Any]:
    """
    Инициализация repo/web инструментов:
      - list_dir_safe, read_file_safe, serper_search, crawl_url

    При mock=False и наличии CrewAI, оборачиваем инструменты в совместимый BaseTool.
    """
    from crew.tools.repo_safe_dir import ListDirSafeTool  # [python.ListDirSafeTool](crew/tools/repo_safe_dir.py:177)
    from crew.tools.repo_safe_file import ReadFileSafeTool  # [python.ReadFileSafeTool](crew/tools/repo_safe_file.py:107)
    from crew.tools.serper_search import SerperSearchTool  # [python.SerperSearchTool](crew/tools/serper_search.py:163)
    from crew.tools.crawl_url import CrawlUrlTool        # [python.CrawlUrlTool](crew/tools/crawl_url.py:400)
    from crew.tools.image_gen import make_image_generate_tool

    def _wrap_tool_for_crewai(tool_obj: Any) -> Any:
        """
        Попытка обернуть наш tool_obj в совместимый с CrewAI BaseTool.
        - Не тянет зависимость при отсутствии CrewAI: возвращает исходный объект.
        - args_schema — максимально разрешительный (extra='allow').
        - _run делегирует в tool_obj.run(kwargs).
        - run реализован для совместимости с разными версиями CrewAI (str|dict).
        """
        log = get_logger("poster")

        # Совместимый импорт BaseTool из разных пакетов/версий CrewAI
        CrewBaseTool = None
        base_src = None
        try:
            from crewai.tools import BaseTool as CrewBaseTool  # type: ignore
            base_src = "crewai.tools"
        except Exception:
            try:
                from crewai.tools.base_tool import BaseTool as CrewBaseTool  # type: ignore
                base_src = "crewai.tools.base_tool"
            except Exception:
                try:
                    from crewai_tools import BaseTool as CrewBaseTool  # type: ignore
                    base_src = "crewai_tools"
                except Exception:
                    CrewBaseTool = None
                    base_src = None
        try:
            if CrewBaseTool is not None:
                log.debug("CrewAI BaseTool import resolved from %s", base_src)
        except Exception:
            pass

        # Если CrewAI недоступен — остаёмся на легковесных объектах (логируем один раз)
        if CrewBaseTool is None:
            if not getattr(_wrap_tool_for_crewai, "_warned_no_crewai", False):
                try:
                    log.warning("CrewAI BaseTool не найден. Остаёмся на легковесных инструментах.")
                except Exception:
                    pass
                setattr(_wrap_tool_for_crewai, "_warned_no_crewai", True)
            return tool_obj

        # Если уже совместим — возвращаем как есть
        try:
            if isinstance(tool_obj, CrewBaseTool):  # type: ignore
                return tool_obj
        except Exception:
            pass

        # Универсальная pydantic‑схема аргументов (extra='allow')
        try:
            from pydantic import BaseModel  # type: ignore
            try:
                # Pydantic v2
                from pydantic import ConfigDict  # type: ignore
                class AnyArgs(BaseModel):  # type: ignore
                    model_config = ConfigDict(extra="allow")
            except Exception:
                # Fallback for Pydantic v1
                class AnyArgs(BaseModel):  # type: ignore
                    class Config:  # pydantic v1; в v2 совместимо через shim
                        extra = "allow"
        except Exception:
            # Если pydantic внезапно недоступен, продолжаем без строгой схемы
            AnyArgs = object  # type: ignore

        # Извлекаем name/description из исходного объекта
        try:
            tool_name = getattr(tool_obj, "name", None) or getattr(getattr(tool_obj, "__class__", None), "__name__", "tool")
        except Exception:
            tool_name = "tool"
        try:
            tool_desc = getattr(tool_obj, "description", None) or tool_name
        except Exception:
            tool_desc = tool_name

        # Динамический класс-обёртка
        try:
            # Внутренний класс, чтобы захватить tool_name/tool_desc/AnyArgs
            import typing as _typing
            try:
                # try to import BaseModel type for precise typing; fall back to Any
                from pydantic import BaseModel as _PydBaseModel  # type: ignore
                _ArgsType = _typing.Type[_PydBaseModel]
            except Exception:
                _ArgsType = _typing.Type  # type: ignore
            class _Wrapped(CrewBaseTool):  # type: ignore
                name: str = str(tool_name)
                description: str = str(tool_desc)
                # Pydantic v2 требует явной аннотации типа для override; оставляем как поле модели (НЕ ClassVar)
                args_schema: _ArgsType = AnyArgs  # type: ignore
                # Некоторые версии BaseTool имеют валидаторы на служебное поле '_default_args_schema';
                # объявим его, чтобы удовлетворить проверке полей в наследнике.
                _default_args_schema: _typing.Optional[_ArgsType] = AnyArgs  # type: ignore

                def __init__(self, _orig: Any) -> None:
                    try:
                        super().__init__()
                    except Exception:
                        # Старые версии могут не требовать вызова super()
                        pass
                    self._orig = _orig

                def _run(self, **kwargs: Any) -> Any:
                    # Делегируем вызов в исходный инструмент
                    # Всегда распаковываем kwargs в метод run исходного инструмента.
                    # Это правильный способ обработки инструментов, ожидающих именованные аргументы.
                    return self._orig.run(**kwargs)

                # Совместимость: разные версии могут дергать run(input) напрямую
                def run(self, input: Any = None, **kwargs: Any) -> Any:  # type: ignore[override]
                    payload = {}
                    try:
                        if isinstance(input, dict):
                            payload = dict(input)
                        elif isinstance(input, str):
                            import json  # локальный импорт чтобы избежать побочных эффектов
                            try:
                                payload = json.loads(input) or {}
                            except Exception:
                                payload = {"input": input}
                        if kwargs:
                            payload.update(kwargs)
                    except Exception:
                        pass
                    return self._run(**payload)
            wrapped = _Wrapped(tool_obj)
            try:
                is_bt = isinstance(wrapped, CrewBaseTool)  # type: ignore
            except Exception:
                is_bt = False
            try:
                log.debug("wrapped tool %r with CrewAI BaseTool (src=%s, isinstance=%s)", tool_name, base_src, str(is_bt))
            except Exception:
                pass
            return wrapped
        except Exception as e:
            # В случае любой ошибки обёртки — безопасный откат (с логом)
            try:
                log.warning("wrap tool %r to CrewAI BaseTool failed: %s; using lightweight tool", tool_name, str(e))
            except Exception:
                pass
            return tool_obj

    tools = {
        "dir": ListDirSafeTool(),
        "file": ReadFileSafeTool(),
        "serper": SerperSearchTool(),
        "crawl": CrawlUrlTool(),
        "image_gen": make_image_generate_tool(),
    }
    log = get_logger("poster")
    log.debug("Tools initialized: %s", list(tools.keys()))

    # Оборачиваем только при реальном запуске (mock=False)
    if not getattr(args, "mock", False):
        for k, v in list(tools.items()):
            tools[k] = _wrap_tool_for_crewai(v)
    else:
        log.debug("MOCK mode: оставляем легковесные версии инструментов (без CrewAI BaseTool)")

    return tools


def build_agents(llm: Any, tools: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """
    Создание агентов через их фабрики (инъекция llm и инструментов по необходимости).
    - Analyst: repo+web инструменты
    - Strategist: web инструменты; response_format по --plan-structured
    - Остальные: без инструментов (или пустой список)
    """
    # В MOCK-режиме избегаем жёсткой зависимости от CrewAI:
    # возвращаем безопасные "заглушки" агентов, чтобы не инициализировать crewai.Agent.
    if getattr(args, "mock", False):
        log = get_logger("poster")
        log.info("MOCK mode: building agent stubs without CrewAI")
        from crew.agents.analyst import get_agent_config as analyst_cfg  # [python.get_agent_config()](crew/agents/analyst.py:35)
        from crew.agents.strategist import get_agent_config as strat_cfg  # [python.get_agent_config()](crew/agents/strategist.py:60)
        from crew.agents.ru_copy import get_agent_config as ru_cfg  # [python.get_agent_config()](crew/agents/ru_copy.py:30)
        from crew.agents.en_copy import get_agent_config as en_cfg  # [python.get_agent_config()](crew/agents/en_copy.py:30)
        from crew.agents.editor import get_agent_config as editor_cfg  # [python.get_agent_config()](crew/agents/editor.py:30)
        from crew.agents.art import get_agent_config as art_cfg  # [python.get_agent_config()](crew/agents/art.py:32)

        def _stub(cfg: Dict[str, Any]) -> Dict[str, Any]:
            return {"agent_config": cfg, "note": "mock mode; crewai bypassed"}

        agents = {
            "analyst": _stub(analyst_cfg()),
            "strategist": _stub(strat_cfg()),
            "ru_copy": _stub(ru_cfg()),
            "en_copy": _stub(en_cfg()),
            "editor": _stub(editor_cfg()),
            "art": _stub(art_cfg()),
        }
        log.debug("Agent stubs created: %s", list(agents.keys()))
        return agents

    from crew.agents.analyst import make_agent as make_analyst   # [python.make_agent()](crew/agents/analyst.py:78)
    from crew.agents.strategist import make_agent as make_strat  # [python.make_agent()](crew/agents/strategist.py:99)
    from crew.agents.ru_copy import make_agent as make_ru        # [python.make_agent()](crew/agents/ru_copy.py:69)
    from crew.agents.en_copy import make_agent as make_en        # [python.make_agent()](crew/agents/en_copy.py:65)
    from crew.agents.editor import make_agent as make_editor     # [python.make_agent()](crew/agents/editor.py:67)
    from crew.agents.art import make_agent as make_art           # [python.make_agent()](crew/agents/art.py:68)

    repo_web_tools = [tools["dir"], tools["file"], tools["serper"], tools["crawl"]]
    web_tools = [tools["serper"], tools["crawl"]]

    strat_overrides: Dict[str, Any] = {}
    # Управляем strict JSON для плана
    if not args.plan_structured:
        strat_overrides["response_format"] = None  # выключаем принудительно
    # иначе — оставить как есть: агент сам прикрепит schema если доступна

    agents = {
        "analyst": make_analyst(llm=llm, tools=repo_web_tools),
        "strategist": make_strat(llm=llm, tools=web_tools, overrides=strat_overrides or None),
        "ru_copy": make_ru(llm=llm, tools=[]),
        "en_copy": make_en(llm=llm, tools=[]),
        "editor": make_editor(llm=llm, tools=[]),
        "art": make_art(llm=llm, tools=[tools["image_gen"]]),
    }
    log = get_logger("poster")
    log.debug("Agents created: %s", list(agents.keys()))
    return agents


def build_tasks(agents: Dict[str, Any], tools: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """
    Создание задач через их фабрики (инъекция агентов и инструментов где нужно).
    Последовательность: scan → plan → ru_posts → en_posts → edit → art
    """
    from crew.tasks.scan import make_task as make_scan      # [python.make_task()](crew/tasks/scan.py:60)
    from crew.tasks.plan import make_task as make_plan      # [python.make_task()](crew/tasks/plan.py:77)
    from crew.tasks.ru_posts import make_task as make_ru_t  # [python.make_task()](crew/tasks/ru_posts.py:67)
    from crew.tasks.en_posts import make_task as make_en_t  # [python.make_task()](crew/tasks/en_posts.py:66)
    from crew.tasks.edit import make_task as make_edit_t    # [python.make_task()](crew/tasks/edit.py:69)
    from crew.tasks.art import make_task as make_art_t      # [python.make_task()](crew/tasks/art.py:63)

    repo_web_tools = [tools["dir"], tools["file"], tools["serper"], tools["crawl"]]

    scan_task = make_scan(agent=agents["analyst"], tools=repo_web_tools)
    plan_task = make_plan(agent=agents["strategist"])
    # Feed plan into RU/EN generation tasks as context so copywriters see schedule/topics
    ru_task = make_ru_t(agent=agents["ru_copy"], overrides={"context": [plan_task]})
    en_task = make_en_t(agent=agents["en_copy"], overrides={"context": [plan_task]})
    edit_task = make_edit_t(agent=agents["editor"], overrides={"context": [ru_task, en_task]})
    art_task = make_art_t(agent=agents["art"], overrides={"context": [plan_task]})

    tasks = {
        "scan": scan_task,
        "plan": plan_task,
        "ru_posts": ru_task,
        "en_posts": en_task,
        "edit": edit_task,
        "art": art_task,
    }
    log = get_logger("poster")
    log.debug("Tasks created: %s", list(tasks.keys()))
    return tasks


def _summarize_pipeline(agents: Dict[str, Any], tasks: Dict[str, Any], project_dir: Path) -> str:
    lines = [
        f"Pipeline plan:",
        f" - project_dir: {str(project_dir)}",
        f" - agents: {', '.join(agents.keys())}",
        f" - tasks order: scan → plan → ru_posts → en_posts → edit → art",
    ]
    return "\n".join(lines)


def run_crew(tasks_map: Dict[str, Any], inputs: Dict[str, Any], args: argparse.Namespace) -> Dict[str, ResultType]:
    """
    Выполнить пайплайн через CrewAI (ленивый импорт).
    Возвращает dict с ключами задач (значения — сырые outputs, если удалось получить).
    В текущей реализации безопасно возвращает пустые значения, если не удаётся извлечь outputs из Crew.
    """
    log = get_logger("poster")

    # Локальные помощники извлечения outputs из разных версий Crew/Task
    def _get_attr(obj: Any, names: List[str]) -> Any:
        for n in names:
            try:
                v = getattr(obj, n, None)
                if callable(v):
                    try:
                        v = v()
                    except Exception:
                        v = None
                if v is not None and v != "":
                    return v
            except Exception:
                continue
        return None

    def _extract_from_task(task_obj: Any) -> Any:
        # Попробовать несколько распространённых полей, встречающихся в разных версиях CrewAI
        return _get_attr(task_obj, ["output", "result", "raw_output", "final_output", "response", "value", "content"])

    # Сухой прогон или mock → не выполняем реальный kickoff
    if args.dry_run:
        log.warning("DRY-RUN: пропускаем запуск Crew.kickoff(); печатаем сухой план.")
        return {}

    if args.mock:
        # Возвращаем минимальные заглушки для smoke сохранения (без I/O — это обработает save_outputs)
        log.info("MOCK mode: не запускаем Crew.kickoff(); генерируем заглушечные результаты.")
        mock_results: Dict[str, ResultType] = {
            "scan": {"readme": True, "features": ["mock"], "links": []},
            "plan": {
                "schedule": [
                    {"platform": "linkedin", "lang": "ru", "date": None, "title": "Введение в проект"},
                    {"platform": "x", "lang": "en", "date": None, "title": "Release notes"},
                ]
            },
            "ru_posts": {"linkedin": "# Заголовок RU\nТекст...", "telegram": "Текст TG..."},
            "en_posts": "Intro thread part 1\n\nPart 2",
            "edit": {"final": "# Итоговая редакция\nФинальный текст..."},
            "art": {"briefs": ["image brief 1", "image brief 2"]},
        }
        return mock_results

    # Реальный запуск Crew (если установлен)
    try:
        # Отключаем OpenTelemetry/телеметрию CrewAI, чтобы избежать сетевых таймаутов на telemetry.crewai.com
        import os as _os
        _os.environ.setdefault("OTEL_SDK_DISABLED", "true")
        _os.environ.setdefault("OTEL_EXPORTER_OTLP_ENDPOINT", "")
        from crewai import Crew  # ленивый импорт
    except Exception:
        log.warning("CrewAI не установлен. Выполним сухой план без ошибок.")
        return {}

    # Собираем список задач в фиксированном порядке
    ordered_tasks = [
        tasks_map["scan"],
        tasks_map["plan"],
        tasks_map["ru_posts"],
        tasks_map["en_posts"],
        tasks_map["edit"],
        tasks_map["art"],
    ]

    # Агентов можно извлечь из задач, но Crew требует agents list — положимся на auto/из задач
    crew = Crew(
        tasks=ordered_tasks,
        verbose=bool(args.debug),
    )

    try:
        result = crew.kickoff(inputs=inputs)  # тип зависит от версии CrewAI
        log.info("Crew.kickoff() завершён; тип результата: %s", type(result).__name__)
    except Exception as e:
        # Не прерываем пайплайн: понижаем до WARNING и продолжаем (fallback сохранит заготовки)
        log.warning("Crew.kickoff(): деградация — %s", str(e))
        return {}  # безопасное завершение без ошибок, дальше сработает fallback-сохранение

    # Постараемся извлечь outputs задач максимально надёжно (разные версии Crew могут отличаться)
    extracted: Dict[str, Any] = {}

    # 1) Попытка через crew.tasks (после kickoff поля часто заполняются)
    try:
        # Use fixed order mapping instead of description-based matching
        # Order: scan, plan, ru_posts, en_posts, edit, art
        task_keys = ["scan", "plan", "ru_posts", "en_posts", "edit", "art"]
        tasks_list = getattr(crew, "tasks", []) or []
        
        for i, t in enumerate(tasks_list):
            out_val = _extract_from_task(t)
            if out_val is None:
                continue
                
            # Map by index position
            if i < len(task_keys):
                key = task_keys[i]
                if key not in extracted:
                    extracted[key] = out_val
                    log.debug("run_crew: mapped task[%d] to %s", i, key)
    except Exception as e:
        log.debug("run_crew: extraction from crew.tasks failed: %s", str(e))

    # 2) Попытка через сам result (часто содержит tasks_output / tasks_results)
    try:
        for attr in ("tasks_output", "tasks_results", "tasks", "results", "outputs"):
            seq = getattr(result, attr, None)
            if isinstance(seq, (list, tuple)):
                for item in seq:
                    try:
                        # Описание
                        if isinstance(item, dict):
                            desc = str(item.get("description") or "").lower()
                            role = str(item.get("agent_role") or "").lower()
                            out_val = item.get("output") or item.get("result") or item.get("final_output") or item.get("response")
                        else:
                            desc = str(getattr(item, "description", "") or "").lower()
                            role = str(getattr(item, "agent_role", "") or getattr(getattr(item, "agent", None), "role", "") or "").lower()
                            out_val = _get_attr(item, ["output", "result", "final_output", "response", "value", "content"])
                        if out_val is None or out_val == "":
                            continue

                        def _maybe_set2(key: str):
                            if key not in extracted:
                                extracted[key] = out_val

                        if "scan" in desc:
                            _maybe_set2("scan")
                        if "plan" in desc:
                            _maybe_set2("plan")
                        if "ru" in desc or ("copywriter" in role and "ru" in role):
                            _maybe_set2("ru_posts")
                        if any(k in desc for k in ("en", "x", "twitter")) or ("copywriter" in role and "en" in role):
                            _maybe_set2("en_posts")
                        if "edit" in desc or "final" in desc or "editor" in role:
                            _maybe_set2("edit")
                        if "art" in desc or "image" in desc or "art director" in role:
                            _maybe_set2("art")
                    except Exception:
                        continue
            # Если нашли что-то — достаточно
            if extracted:
                break
    except Exception as e:
        log.debug("run_crew: extraction from result.* failed: %s", str(e))

    # 3) Фоллбек к прежней логике (через task.output по подстроке в описании)
    def _fallback_find(substr: str) -> Any:
        try:
            return next((getattr(task, "output", None) for task in crew.tasks if substr in str(getattr(task, "description", "")).lower()), None)
        except Exception:
            return None

    scan_val = extracted.get("scan") or _fallback_find("scan")
    plan_val = extracted.get("plan") or _fallback_find("plan")
    ru_val = extracted.get("ru_posts") or _fallback_find("ru")
    en_val = extracted.get("en_posts") or _fallback_find("en")
    edit_val = extracted.get("edit") or _fallback_find("edit")
    art_val = extracted.get("art") or _fallback_find("art")

    # Информативный DEBUG-превью, чтобы понимать что именно удалось вытащить
    try:
        def _brief(x: Any) -> str:
            try:
                if isinstance(x, str):
                    s = x.strip().replace("\n", " ")
                    return (s[:120] + "...") if len(s) > 120 else s
                if isinstance(x, dict):
                    return json.dumps({k: str(type(v).__name__) for k, v in list(x.items())[:10]}, ensure_ascii=False)
                if isinstance(x, list):
                    return f"list[{len(x)}]"
                return str(type(x).__name__)
            except Exception:
                return "<unrepr>"

        log.debug(
            "run_crew: extracted outputs preview — scan=%s plan=%s ru=%s en=%s edit=%s art=%s",
            _brief(scan_val), _brief(plan_val), _brief(ru_val), _brief(en_val), _brief(edit_val), _brief(art_val),
        )
        
        # Add detailed logging for each task
        for key, val in [("scan", scan_val), ("plan", plan_val), ("ru_posts", ru_val), ("en_posts", en_val), ("edit", edit_val), ("art", art_val)]:
            if val is not None:
                try:
                    if hasattr(val, 'raw'):
                        content_preview = str(val.raw)[:200] + "..." if val.raw else "No raw content"
                    elif hasattr(val, 'output'):
                        content_preview = str(val.output)[:200] + "..." if val.output else "No output content"  
                    elif hasattr(val, 'description'):
                        content_preview = f"Description: {val.description[:200]}"
                    else:
                        content_preview = str(val)[:200] + "..."
                    log.debug("run_crew: %s = %s", key, content_preview)
                except Exception as e:
                    log.debug("run_crew: %s = <error getting preview: %s>", key, str(e))
        
    except Exception:
        pass

    # Не полагаемся на конкретную форму результата. Возвращаем всё, что смогли собрать.
    return {
        "crew_result": result,
        "scan": scan_val,
        "plan": plan_val,
        "ru_posts": ru_val,
        "en_posts": en_val,
        "edit": edit_val,
        "art": art_val,
    }


def _limit_posts_like(output: ResultType, max_posts: int) -> ResultType:
    """Best-effort ограничение количества постов в произвольной структуре."""
    if max_posts is None or max_posts <= 0:
        return output
    try:
        if isinstance(output, list):
            return output[:max_posts]
        if isinstance(output, dict):
            data = dict(output)
            if isinstance(data.get("posts"), list):
                data["posts"] = data["posts"][:max_posts]
            elif isinstance(data.get("items"), list):
                data["items"] = data["items"][:max_posts]
            return data
    except Exception:
        return output
    return output


def _pick_first_plan_item(plan_out: ResultType, want_lang: Optional[str], want_platforms: Optional[List[str]]) -> Optional[Dict[str, Any]]:
    """
    Извлечь первый пункт расписания из результата плана (если есть), соответствующий языку/платформе.
    Ожидаем форму: {"schedule": [ { "platform": "linkedin"|"telegram"|"x", "lang": "ru"|"en", "date": "...", "title": "..." }, ... ]}
    """
    try:
        if not isinstance(plan_out, dict):
            return None
        schedule = plan_out.get("schedule")
        if not isinstance(schedule, list):
            return None
        for it in schedule:
            if not isinstance(it, dict):
                continue
            pl = str(it.get("platform") or "").strip().lower()
            lg = str(it.get("lang") or "").strip().lower()
            if want_lang and lg and lg != want_lang:
                continue
            if want_platforms and pl not in want_platforms:
                continue
            return it
    except Exception:
        return None
    return None


def _synth_ru_text(title: str, plan_item: Optional[Dict[str, Any]] = None) -> str:
    """
    Синтетический RU‑текст на случай пустого ответа LLM.
    Использует данные из пункта плана, если доступны: дата, платформа, image_brief.
    """
    tit = (title or "").strip() or "Черновик поста"
    pl = str(((plan_item or {}).get("platform") or "linkedin")).strip().lower()
    dt = (plan_item or {}).get("date")
    img_brief = (plan_item or {}).get("image_brief")
    img_parts: List[str] = []
    if isinstance(img_brief, dict):
        for k, v in img_brief.items():
            if isinstance(v, str) and v.strip():
                img_parts.append(f"{k}: {v}")
    outline: List[str] = [
        "Кому и зачем: кратко об аудитории и боли.",
        "3 ключевые мысли/пользы.",
        "Призыв к действию (CTA).",
    ]
    if img_parts:
        outline.append("Идея изображения: " + ", ".join(img_parts))
    body = "\n".join(f"- {x}" for x in outline)
    dt_line = f"_Дата: {dt}._\n\n" if dt else ""
    return f"# {tit}\n\n{dt_line}{body}\n\n(автозаготовка по плану; платформа: {pl})\n"


def _synth_en_text(title: str, plan_item: Optional[Dict[str, Any]] = None) -> str:
    """
    Synthetic EN text for fallback when LLM yields nothing.
    Uses plan item details if available.
    """
    tit = (title or "").strip() or "Draft post"
    pl = str(((plan_item or {}).get("platform") or "x")).strip().lower()
    dt = (plan_item or {}).get("date")
    img_brief = (plan_item or {}).get("image_brief")
    img_parts: List[str] = []
    if isinstance(img_brief, dict):
        for k, v in img_brief.items():
            if isinstance(v, str) and v.strip():
                img_parts.append(f"{k}: {v}")
    outline: List[str] = [
        "Who it's for and why it matters (pain/benefit).",
        "3 key takeaways.",
        "Clear CTA.",
    ]
    if img_parts:
        outline.append("Image idea: " + ", ".join(img_parts))
    body = "\n".join(f"- {x}" for x in outline)
    dt_line = f"_Date: {dt}._\n\n" if dt else ""
    return f"# {tit}\n\n{dt_line}{body}\n\n(auto-generated scaffold from plan; platform: {pl})\n"

def _strip_code_fences(text: str) -> str:
    """Убирает обрамление тройными бэктиками ```...``` (с/без языка) у строк."""
    try:
        t = str(text)
    except Exception:
        return ""
    s = t.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].lstrip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return t


def _parse_json_maybe(s: str) -> Optional[Union[Dict[str, Any], List[Any]]]:
    try:
        return json.loads(s)
    except Exception:
        return None


def _coerce_output(obj: Any, _depth: int = 0) -> ResultType:
    """
    Привести произвольный объект результата CrewAI (в т.ч. TaskOutput) к базовым типам:
    dict | list | str | None. Понимает .output/.result/.final_output/.response/.value/.content
    и пытается распарсить JSON или снять Markdown-кодовые ограждения.
    """
    if _depth > 3:
        return obj if isinstance(obj, (str, dict, list, type(None))) else str(obj)

    if obj is None or isinstance(obj, (dict, list)):
        return obj

    if isinstance(obj, str):
        stripped = _strip_code_fences(obj)
        parsed = _parse_json_maybe(stripped)
        return parsed if parsed is not None else stripped

    # Пытаемся извлечь распространённые атрибуты результатов
    for name in ("output", "result", "final_output", "response", "value", "content", "raw_output"):
        try:
            val = getattr(obj, name, None)
            if callable(val):
                try:
                    val = val()
                except Exception:
                    val = None
        except Exception:
            val = None
        if val not in (None, ""):
            return _coerce_output(val, _depth + 1)

    # Попытка сериализации моделью (pydantic/attrs)
    for name in ("model_dump", "dict"):
        try:
            fn = getattr(obj, name, None)
            if callable(fn):
                dumped = fn()
                if isinstance(dumped, (dict, list)):
                    return dumped
        except Exception:
            pass

    # Фоллбек: str() и попытка JSON-парсинга
    try:
        s = str(obj)
    except Exception:
        return ""
    stripped = _strip_code_fences(s)
    parsed = _parse_json_maybe(stripped)
    return parsed if parsed is not None else stripped


def save_outputs(results: Dict[str, ResultType], args: argparse.Namespace) -> None:
    """
    Сохранить результаты для RU/EN/Edit через их postprocess_save().
    - Учитывает --max-posts
    - В dry-run режиме: только логирует, без записи
    """
    log = get_logger("poster")

    # В dry-run режиме просто перечисляем, что было бы сохранено
    if args.dry_run:
        for key in ("ru_posts", "en_posts", "edit"):
            out = results.get(key)
            if out is None:
                log.info("DRY-RUN: %s — нет данных к сохранению", key)
                continue
            limited = _limit_posts_like(out, max(0, int(args.max_posts)))
            if key == "ru_posts":
                # Оценим количество элементов best-effort
                cnt = 1
                if isinstance(limited, list):
                    cnt = len(limited)
                elif isinstance(limited, dict):
                    posts = limited.get("posts") or limited.get("items")
                    cnt = len(posts) if isinstance(posts, list) else 1
                log.info("DRY-RUN: ru_posts — было бы сохранено %d RU пост(ов)", max(1, cnt))
            elif key == "en_posts":
                log.info("DRY-RUN: en_posts — был бы сохранён 1 EN тред")
            elif key == "edit":
                log.info("DRY-RUN: edit — был бы сохранён финальный Markdown (_final.md)")
        return

    # Перед записью — гарантируем наличие директорий
    ensure_output_dirs(out_dir=get_out_dir(), images_dir=get_images_dir())

    # Импорты лениво, чтобы не тянуть лишнего при dry-run
    from crew.tasks.ru_posts import postprocess_save as ru_save   # [python.postprocess_save()](crew/tasks/ru_posts.py:207)
    from crew.tasks.en_posts import postprocess_save as en_save   # [python.postprocess_save()](crew/tasks/en_posts.py:216)
    from crew.tasks.edit import postprocess_save as edit_save     # [python.postprocess_save()](crew/tasks/edit.py:270)
    # Очистка пустых Markdown после сохранений
    from crew.utils.output_writer import cleanup_empty_markdowns as _cleanup_md  # [python.cleanup_empty_markdowns()](crew/utils/output_writer.py:328)
    from crew.utils.output_writer import write_post_markdown as _write_md        # [python.write_post_markdown()](crew/utils/output_writer.py:117)

    # RU posts
    ru_out = results.get("ru_posts")
    log.debug("save_outputs: RU task result type=%s, value=%s", type(ru_out), repr(ru_out)[:500] if ru_out else None)
    ru_saved = False
    if ru_out is not None:
        ru_out = _limit_posts_like(ru_out, max(0, int(args.max_posts)))
        log.debug("save_outputs: RU output after limit: %s", repr(ru_out)[:500])
        try:
            abs_path, rel = ru_save(ru_out, meta={})
            if abs_path:
                log.info("Saved RU post(s): %s (abs=%s)", rel, abs_path)
                ru_saved = True
            else:
                log.warning("save_outputs: ru_save returned empty path")
        except Exception as e:
            log.error("save_outputs: RU save failed: %s", str(e), exc_info=True)
    # RU fallback when nothing saved or no output
    if not ru_saved:
        plan_out = results.get("plan")
        item = _pick_first_plan_item(plan_out, want_lang="ru", want_platforms=["linkedin", "telegram"]) if isinstance(plan_out, dict) else None
        title = (item.get("title") if item else "") or "Черновик поста"
        date_like = item.get("date") if item else None
        platform = (str(item.get("platform")) if item else "linkedin").strip().lower() or "linkedin"
        text = _synth_ru_text(title, item)
        try:
            abs_f, rel_f = _write_md(date_like, platform, "ru", title or "post", text, final_suffix=False)
            if abs_f:
                log.info("Saved RU fallback: %s (abs=%s)", rel_f, abs_f)
        except Exception as ee:
            log.warning("RU fallback save failed: %s", str(ee))

    # EN posts
    en_out = results.get("en_posts")
    log.debug("save_outputs: EN task result type=%s, value=%s", type(en_out), repr(en_out)[:500] if en_out else None)
    en_saved = False
    if en_out is not None:
        en_out = _limit_posts_like(en_out, max(0, int(args.max_posts)))
        log.debug("save_outputs: EN output after limit: %s", repr(en_out)[:500])
        try:
            abs_path, rel = en_save(en_out, meta={})
            if abs_path:
                log.info("Saved EN post: %s (abs=%s)", rel, abs_path)
                en_saved = True
            else:
                log.warning("save_outputs: en_save returned empty path")
        except Exception as e:
            log.error("save_outputs: EN save failed: %s", str(e))
    # EN fallback when nothing saved or no output
    if not en_saved:
        plan_out = results.get("plan")
        item = _pick_first_plan_item(plan_out, want_lang="en", want_platforms=["x", "twitter"]) if isinstance(plan_out, dict) else None
        title = (item.get("title") if item else "") or "Draft post"
        date_like = item.get("date") if item else None
        text = _synth_en_text(title, item)
        try:
            abs_f, rel_f = _write_md(date_like, "x", "en", title or "post", text, final_suffix=False)
            if abs_f:
                log.info("Saved EN fallback: %s (abs=%s)", rel_f, abs_f)
        except Exception as ee:
            log.warning("EN fallback save failed: %s", str(ee))

    # Final edit
    ed_out = results.get("edit")
    if ed_out is not None:
        ed_out = _limit_posts_like(ed_out, max(0, int(args.max_posts)))
        try:
            abs_path, rel = edit_save(ed_out, meta={})
            if abs_path:
                log.info("Saved FINAL Markdown: %s (abs=%s)", rel, abs_path)
        except Exception as e:
            log.error("save_outputs: EDIT save failed: %s", str(e))

    # Финальная очистка пустых Markdown файлов в out/
    try:
        removed = _cleanup_md()
        if removed:
            log.info("Cleanup: removed %d empty Markdown file(s) from out/", removed)
    except Exception as e:
        log.warning("Cleanup failed: %s", str(e))


def main() -> int:
    # Явная загрузка .env (если python-dotenv доступен)
    load_env()

    logger = get_logger("poster")
    args = parse_args()

    # Настройка уровня логирования при --debug
    if args.debug:
        try:
            # Повысим уровень для единого логгера
            logger.setLevel(logging.DEBUG)
        except Exception:
            pass

    # Определение путей
    project_dir: Path = Path(args.project).resolve() if args.project else get_project_dir()
    out_dir = get_out_dir()
    images_dir = get_images_dir()

    # Конфигурация (без сетевых вызовов/побочных эффектов)
    model = get_openrouter_model()
    base_url = get_openrouter_base()

    logger.info("Configuration:")
    logger.info(" - Model: %s", model)
    logger.info(" - Base URL: %s", base_url)
    logger.info(" - Project directory: %s", str(project_dir))
    logger.info(" - OUT_DIR: %s", str(out_dir))
    logger.info(" - IMAGES_DIR: %s", str(images_dir))
    logger.info(" - Flags: debug=%s dry_run=%s mock=%s plan_structured=%s max_posts=%s",
                bool(args.debug), bool(args.dry_run), bool(args.mock), bool(args.plan_structured), str(args.max_posts))

    # Валидация project_dir при реальном запуске (для dry-run/без CrewAI не критично)
    if not args.dry_run:
        if not project_dir.exists() or not project_dir.is_dir():
            logger.error("Некорректный путь проекта: %s", str(project_dir))
            return 2

    # Построение компонентов
    try:
        llm = build_llm(args)
        tools = build_tools(args)
        agents = build_agents(llm, tools, args)
        tasks = build_tasks(agents, tools, args)
    except Exception as e:
        logger.error("Инициализация компонентов не удалась: %s", str(e))
        return 3

    # Печать сухого плана (всегда INFO; подробнее в DEBUG)
    logger.info("\n%s", _summarize_pipeline(agents, tasks, project_dir))

    # DRY-RUN: прекращаем перед запуском Crew
    if args.dry_run:
        logger.warning("DRY-RUN: Инициализация завершена. Запуск Crew и запись файлов пропущены.")
        return 0

    # Запуск Crew (если установлен) и сохранение результатов
    inputs = {"project_dir": str(project_dir)}
    results: Dict[str, ResultType] = {}
    try:
        results = run_crew(tasks, inputs, args)
    except Exception as e:
        logger.error("Ошибка выполнения пайплайна: %s", str(e))
        # Не падаем трейсами; продолжаем к безопасному завершению
        results = {"error": str(e)}

    # Сохранение (или логирование при пустых результатах)
    try:
        save_outputs(results, args)
    except Exception as e:
        logger.error("Ошибка пост-сохранения: %s", str(e))

    logger.info("Готово.")
    return 0


if __name__ == "__main__":
    # ВАЖНО: без I/O при импортировании — исполняем только при прямом запуске
    raise SystemExit(main())