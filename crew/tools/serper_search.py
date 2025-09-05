"""
crew.tools.serper_search
- Serper API search using stdlib (urllib.request).
- Pure API wrapper function + lightweight tool wrapper.
- No side effects on import; all I/O happens on explicit calls.
"""

from __future__ import annotations

import json
import time
from typing import Optional, Union, Dict, Any, List
from urllib import request as _request
from urllib import error as _error

from crew.config.settings import get_env, get_logger

# CrewAI BaseTool shim (import-safe)
try:
    from crewai.tools import BaseTool as BaseTool  # type: ignore
    _CREW_BASE_SRC = "crewai.tools"
except Exception:
    try:
        from crewai.tools.base_tool import BaseTool as BaseTool  # type: ignore
        _CREW_BASE_SRC = "crewai.tools.base_tool"
    except Exception:
        try:
            from crewai_tools import BaseTool as BaseTool  # type: ignore
            _CREW_BASE_SRC = "crewai_tools"
        except Exception:
            _CREW_BASE_SRC = None
            class BaseTool:  # type: ignore
                name: str = ""
                description: str = ""
                args_schema = None
                _default_args_schema = None
                def __init__(self, *args, **kwargs) -> None:
                    pass
                def _run(self, **kwargs):
                    raise NotImplementedError
                def run(self, *args, **kwargs):  # fallback behavior
                    return self._run(**kwargs)

# Pydantic schema (v1/v2 compatible)
try:
    from pydantic import BaseModel  # type: ignore
    try:
        from pydantic import ConfigDict  # type: ignore
        class SerperArgs(BaseModel):  # type: ignore
            query: str
            num: Optional[int] = 5
            gl: Optional[str] = "us"
            hl: Optional[str] = "en"
            model_config = ConfigDict(extra="allow")
    except Exception:
        class SerperArgs(BaseModel):  # type: ignore
            query: str
            num: Optional[int] = 5
            gl: Optional[str] = "us"
            hl: Optional[str] = "en"
            class Config:
                extra = "allow"
except Exception:
    SerperArgs = object  # type: ignore


def _as_str(value: Any) -> str:
    try:
        if isinstance(value, str):
            return value
        if value is None:
            return ""
        return str(value)
    except Exception:
        return ""


def serper_search_query(
    query: str,
    num: Optional[int] = 5,
    gl: Optional[str] = "us",
    hl: Optional[str] = "en",
    api_key: Optional[str] = None,
    timeout: float = 10.0,
) -> str:
    """
    Безопасный вызов Serper (Google-like Search) через стандартную библиотеку.

    Параметры:
      - query: поисковый запрос (обязателен, непустая строка)
      - num: желаемое число результатов (положительное целое), по умолчанию 5
      - gl: гео (например, "us")
      - hl: язык интерфейса (например, "en")
      - api_key: если None/пусто — читается SERPER_API_KEY из окружения
      - timeout: таймаут HTTP (секунды)

    Возвращает:
      Строго JSON-строку с sort_keys=True:
        {"query": "...", "num": <int>, "results": [ {"title": "...", "link": "...", "snippet": "..."}, ... ]}
      При ошибках: добавляется ключ "error" и results=[].

    Примеры:
      from crew.tools.serper_search import serper_search_query
      print(serper_search_query(query="crew ai agents", num=3))
    """
    log = get_logger("poster")

    # Эффективные параметры
    q = query if isinstance(query, str) else ""
    q = q.strip()

    default_num = 5
    eff_num = default_num
    if isinstance(num, int) and num > 0:
        eff_num = num
    elif num is not None and num != default_num:
        log.warning("serper_search_query: invalid 'num'=%r; using default %d", num, default_num)

    if not q:
        log.warning("serper_search_query: 'query' must be a non-empty string")
        return json.dumps(
            {"query": q, "num": int(eff_num), "results": [], "error": "query must be a non-empty string"},
            ensure_ascii=False,
            sort_keys=True,
        )

    # API key guard
    key_candidate = api_key if isinstance(api_key, str) else None
    key = (key_candidate or get_env("SERPER_API_KEY") or "").strip()
    if not key:
        log.warning("serper_search_query: SERPER_API_KEY is not set; returning empty results")
        return json.dumps(
            {"query": q, "num": int(eff_num), "results": [], "error": "SERPER_API_KEY is missing"},
            ensure_ascii=False,
            sort_keys=True,
        )

    # Нормализуем локали
    gl_val = gl if isinstance(gl, str) and gl else "us"
    hl_val = hl if isinstance(hl, str) and hl else "en"

    url = "https://google.serper.dev/search"
    headers = {"Content-Type": "application/json", "X-API-KEY": key}
    payload: Dict[str, Any] = {"q": q, "num": int(eff_num), "gl": gl_val, "hl": hl_val}
    body = json.dumps(payload).encode("utf-8")

    log.debug(
        "serper_search_query: params query=%r num=%d gl=%r hl=%r timeout=%.1f",
        q,
        int(eff_num),
        gl_val,
        hl_val,
        float(timeout),
    )

    req = _request.Request(url, data=body, headers=headers, method="POST")
    start = time.monotonic()
    try:
        with _request.urlopen(req, timeout=float(timeout)) as resp:
            raw: bytes = resp.read()
            status = getattr(resp, "status", None) or resp.getcode()
        dur = time.monotonic() - start
        log.debug("serper_search_query: duration=%.3fs status=%s bytes=%d", dur, str(status), len(raw))

        # Парсинг ответа
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception as e:
            log.error("serper_search_query: failed to parse JSON: %s", str(e))
            return json.dumps(
                {"query": q, "num": int(eff_num), "results": [], "error": "invalid JSON from API"},
                ensure_ascii=False,
                sort_keys=True,
            )

        organic = data.get("organic") or []
        results: List[Dict[str, str]] = []
        if isinstance(organic, list):
            for item in organic:
                if not isinstance(item, dict):
                    continue
                title = item.get("title")
                link = item.get("link")
                snippet = item.get("snippet")
                results.append({"title": _as_str(title), "link": _as_str(link), "snippet": _as_str(snippet)})

        # Сохраняем порядок и обрезаем по лимиту
        results = results[: int(eff_num)]

        out = {"query": q, "num": int(eff_num), "results": results}
        return json.dumps(out, ensure_ascii=False, sort_keys=True)

    except (_error.HTTPError, _error.URLError, TimeoutError) as e:
        dur = time.monotonic() - start
        log.error("serper_search_query: HTTP error after %.3fs: %s", dur, str(e))
        return json.dumps(
            {"query": q, "num": int(eff_num), "results": [], "error": str(e)},
            ensure_ascii=False,
            sort_keys=True,
        )
    except Exception as e:
        dur = time.monotonic() - start
        log.error("serper_search_query: unexpected error after %.3fs: %s", dur, str(e))
        return json.dumps(
            {"query": q, "num": int(eff_num), "results": [], "error": str(e)},
            ensure_ascii=False,
            sort_keys=True,
        )


class SerperSearchTool(BaseTool):
    """
    Лёгкая обёртка инструмента; CrewAI‑совместимый BaseTool с fallback без зависимости.
    """

    name: str = "serper_search"
    description: str = "Search via Serper API and return a normalized JSON with 'results'."

    # Crew tool args schema (used by CrewAI BaseTool)
    try:
        args_schema: object = SerperArgs  # type: ignore
        _default_args_schema: object = SerperArgs  # type: ignore
    except Exception:
        pass

    def _run(self, **kwargs: Any) -> str:
        log = get_logger("poster")
        try:
            data: Dict[str, Any] = dict(kwargs) if isinstance(kwargs, dict) else {}
            q = data.get("query", None)
            if q is None:
                q = data.get("q", None)
            if not isinstance(q, str) or not q.strip():
                return json.dumps(
                    {"query": "", "num": 0, "results": [], "error": "query must be a non-empty string"},
                    ensure_ascii=False,
                    sort_keys=True,
                )
            num_val = data.get("num", None)
            gl_val = data.get("gl", None)
            hl_val = data.get("hl", None)
            # Delegate to pure function
            return serper_search_query(
                query=q.strip(),
                num=int(num_val) if isinstance(num_val, int) and num_val > 0 else None,
                gl=str(gl_val) if isinstance(gl_val, str) else None,
                hl=str(hl_val) if isinstance(hl_val, str) else None,
            )
        except Exception as e:
            log.error("serper_search._run: unexpected error: %s", str(e))
            return json.dumps({"query": "", "num": 0, "results": [], "error": str(e)}, ensure_ascii=False, sort_keys=True)

    # Backward compatibility with previous run(input_json) API
    def run(self, input_json: Union[str, Dict[str, Any]]) -> str:
        log = get_logger("poster")

        if isinstance(input_json, str):
            try:
                data = json.loads(input_json)
            except Exception:
                log.warning("serper_search.run: invalid JSON input")
                return "serper_search: invalid input (expected JSON or dict)"
        elif isinstance(input_json, dict):
            data = input_json
        else:
            log.warning("serper_search.run: input must be JSON string or dict, got %r", type(input_json).__name__)
            return "serper_search: invalid input (expected JSON or dict)"

        q = data.get("query", None)
        if q is None:
            q = data.get("q", None)
        if q is None:
            # Old CrewAI bug compatibility: dict-as-string in first key
            try:
                first_key = next(iter(data))
                if isinstance(first_key, str) and first_key.strip().startswith("{"):
                    nested_data = json.loads(first_key)
                    q = nested_data.get("query", None) or nested_data.get("q", None)
            except Exception:
                pass

        if not isinstance(q, str) or not q.strip():
            log.warning("serper_search.run: 'query' is required and must be a non-empty string")
            return "serper_search: 'query' is required and must be a non-empty string"

        num_val = data.get("num", None)
        if num_val is not None:
            if not isinstance(num_val, int):
                log.warning("serper_search.run: 'num' must be an integer > 0")
                return "serper_search: 'num' must be a positive integer"
            if num_val <= 0:
                log.warning("serper_search.run: 'num' must be > 0")
                return "serper_search: 'num' must be > 0"

        gl_val = data.get("gl", None)
        if gl_val is not None and not isinstance(gl_val, str):
            log.warning("serper_search.run: 'gl' must be a string")
            return "serper_search: 'gl' must be a string"

        hl_val = data.get("hl", None)
        if hl_val is not None and not isinstance(hl_val, str):
            log.warning("serper_search.run: 'hl' must be a string")
            return "serper_search: 'hl' must be a string"

        return serper_search_query(
            query=q.strip(),
            num=num_val if isinstance(num_val, int) and num_val > 0 else None,
            gl=gl_val if isinstance(gl_val, str) else None,
            hl=hl_val if isinstance(hl_val, str) else None,
        )


__all__ = ["serper_search_query", "SerperSearchTool"]