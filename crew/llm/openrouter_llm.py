"""
crew.llm.openrouter_llm

Назначение:
- Полная миграция кастомного OpenRouter‑совместимого LLM‑адаптера из монолита
  (OpenRouterLLM) с сохранением поведения 1:1, без побочных эффектов при импорте.

Особенности реализации:
- Отправка tools в КАЖДОМ запросе к /chat/completions (если tools переданы в call()).
- Поддержка tool_choice ("any"/"auto" и форс конкретной функции) и parallel_tool_calls.
- Поддержка structured outputs (response_format) с фолбэком при 400/422 (как в монолите).
- Локальная обработка tool_calls (вызов python-инструментов) и повторный запрос с role="tool".
- Заголовки строятся через build_headers(...) с guard на пустой ключ.
- Конфиг берётся из crew.config.settings.get_env()/get_openrouter_* при None в конструкторе.
- Сетевые вызовы только через stdlib urllib, ретраи и подробные логи.

Пример использования (не выполняется при импорте):
    from crew.llm.openrouter_llm import OpenRouterLLM  # [python.from ... import ...](crew/llm/openrouter_llm.py:1)
    llm = OpenRouterLLM(  # [python.OpenRouterLLM.__init__()](crew/llm/openrouter_llm.py:78)
        model=None,                # возьмётся из ENV OPENROUTER_MODEL
        api_key=None,              # возьмётся из ENV OPENROUTER_API_KEY
        api_base=None,             # возьмётся из ENV OPENROUTER_BASE
        temperature=0.4,
        tool_choice="auto",
        parallel_tool_calls=True,
    )
    result = llm.call(  # [python.OpenRouterLLM.call()](crew/llm/openrouter_llm.py:160)
        messages=[{"role": "user", "content": "hi"}],
        tools=[],                  # отправим пустой список только если явно передан
        tool_choice="auto",
    )
    # result — строка (assistant.content) как в монолите.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, Optional, Union, List

from urllib import request as _request
from urllib import error as _error

from crew.config.settings import (
    get_env,  # [python.get_env()](crew/config/settings.py:49)
    get_logger,  # [python.get_logger()](crew/config/settings.py:75)
    get_openrouter_api_key,
    get_openrouter_base,
    get_openrouter_model,
)
from crew.llm.openai_client import build_headers  # [python.build_headers()](crew/llm/openai_client.py:18)


from crewai import BaseLLM

class OpenRouterLLM(BaseLLM):
    """
    OpenRouter‑совместимый LLM‑клиент (drop‑in замена монолитной реализации).

    Совместимость:
    - Сигнатуры и смысл методов как в монолите, с расширениями:
      • __init__(..., model: str|None, api_base: str|None, api_key: str|None, timeout: float|int|None,
                 parallel_tool_calls: bool|None, tool_choice: str|dict|None, response_format: dict|None,
                 extra_headers: dict|None, **kwargs)
      • get_context_window_size() -> int
      • call(messages, tools=None, tool_choice=None, parallel_tool_calls=None,
             response_format=None, available_functions=None, callbacks=None, **kwargs) -> str|dict
      • _handle_function_calls(...)
      • _post(payload: dict) -> dict

    Замечания:
    - Без I/O при импорте. Сеть используется только внутри _post().
    """

    def __init__(
        self,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        endpoint: Optional[str] = None,
        api_base: Optional[str] = None,  # alias для совместимости (могут прокинуть из CrewAI)
        temperature: Optional[float] = None,
        extra_headers: Optional[Dict[str, str]] = None,
        timeout: Optional[Union[int, float]] = 60,
        max_retries: int = 2,
        tool_choice: Optional[Union[str, Dict[str, Any]]] = "auto",
        parallel_tool_calls: Optional[bool] = True,
        response_format: Optional[Dict[str, Any]] = None,
        fallback_if_unsupported: bool = True,
        **kwargs: Any,  # проглатываем лишние поля от CrewAI/вызовов
    ) -> None:
        # Конфиг по умолчанию — из ENV через settings
        self.model = model or get_openrouter_model()
        base_env = get_openrouter_base()

        # endpoint предпочитается, иначе api_base, иначе ENV
        chosen_base = (endpoint or api_base or base_env or "").rstrip("/")
        self.endpoint = chosen_base

        # API key: явный > ENV
        self.api_key = api_key if api_key is not None else get_openrouter_api_key()

        self.temperature = temperature
        self.extra_headers = extra_headers or {}
        self.timeout = float(timeout) if timeout is not None else 60.0
        self.max_retries = int(max_retries)
        self.tool_choice = tool_choice
        self.parallel_tool_calls = parallel_tool_calls
        self.response_format = response_format
        self.fallback_if_unsupported = bool(fallback_if_unsupported)

        # Совместимость со старыми вызовами (BaseLLM имел .stop)
        self.stop = kwargs.get("stop")

        # Логгер
        self.log = get_logger("poster.llm.openrouter")

    # === Interface parity ===

    def _completions_url(self) -> str:
        base = self.endpoint or get_openrouter_base()
        return base if base.endswith("/chat/completions") else f"{base}/chat/completions"

    def supports_function_calling(self) -> bool:
        return True

    def supports_stop_words(self) -> bool:
        return True

    def get_context_window_size(self) -> int:
        # Как в монолите
        return 32768

    def call(
        self,
        messages: Union[str, List[Dict[str, Any]]],
        tools: Optional[List[dict]] = None,
        callbacks: Optional[List[Any]] = None,
        available_functions: Optional[Dict[str, Any]] = None,
        tool_choice: Optional[Union[str, Dict[str, Any]]] = None,
        parallel_tool_calls: Optional[bool] = None,
        response_format: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Union[str, Any]:
        # Нормализация сообщений (как в монолите)
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]

        # Эффективные параметры (вызов может переопределять инстанс‑значения)
        eff_tool_choice = self.tool_choice if tool_choice is None else tool_choice
        eff_parallel = self.parallel_tool_calls if parallel_tool_calls is None else parallel_tool_calls
        eff_response_format = self.response_format if response_format is None else response_format

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        if eff_response_format:
            payload["response_format"] = eff_response_format
        if tools:  # отправляем tools в КАЖДОМ запросе, если они заданы
            payload["tools"] = tools
            if eff_tool_choice is not None:
                payload["tool_choice"] = eff_tool_choice
            if eff_parallel is not None:
                payload["parallel_tool_calls"] = eff_parallel

        # stop из self или kwargs (совместимость с BaseLLM)
        stop_val = kwargs.get("stop", None)
        if stop_val is None:
            stop_val = getattr(self, "stop", None)
        if stop_val:
            payload["stop"] = stop_val

        # Логируем intent
        self._debug_payload("call:first", payload)

        try:
            result = self._post(payload)
        except _error.HTTPError as e:
            # Фолбэк при ошибках structured outputs (как в монолите)
            status = getattr(e, "code", None)
            if (
                self.fallback_if_unsupported
                and eff_response_format
                and status in (400, 422)
            ):
                self.log.warning(
                    "openrouter_llm.response_format_fallback: status=%s; retrying without response_format",
                    str(status),
                )
                pf = dict(payload)
                pf.pop("response_format", None)
                self._debug_payload("call:fallback", pf)
                result = self._post(pf)
            else:
                self.log.error(
                    "openrouter_llm.http_error: status=%s url=%s",
                    str(status),
                    self._completions_url(),
                )
                raise

        # Нормализация ответа
        try:
            message = result["choices"][0]["message"]
        except Exception:
            self.log.warning("openrouter_llm.unexpected_response: no choices[0].message")
            return result  # отдадим сыро, если вдруг формат иной

        # Tool calling → локальный вызов инструментов
        if message.get("tool_calls") and available_functions:
            return self._handle_function_calls(
                message["tool_calls"], messages, tools, available_functions,
                eff_tool_choice, eff_parallel, eff_response_format,
            )

        # Ensure non-empty textual return to satisfy CrewAI expectations
        raw_content = message.get("content", "")
        try:
            text = raw_content if isinstance(raw_content, str) else (
                json.dumps(raw_content, ensure_ascii=False) if raw_content is not None else ""
            )
        except Exception:
            text = str(raw_content or "")
        if not isinstance(text, str):
            text = str(text)
        return text if text.strip() else "[no content]"

    def _handle_function_calls(
        self,
        tool_calls: List[Dict[str, Any]],
        messages: List[Dict[str, Any]],
        tools: Optional[List[dict]],
        available_functions: Dict[str, Any],
        tool_choice: Optional[Union[str, Dict[str, Any]]] = None,
        parallel_tool_calls: Optional[bool] = None,
        response_format: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> str:
        # Добавляем assistant с tool_calls
        messages.append({"role": "assistant", "content": None, "tool_calls": tool_calls})

        # Локально исполняем функции и добавляем role="tool" сообщения
        for tc in tool_calls:
            fn_name = (tc.get("function") or {}).get("name")
            args_raw = (tc.get("function") or {}).get("arguments", "{}")
            call_id = tc.get("id")

            if not fn_name or fn_name not in available_functions:
                continue

            try:
                fn_args = json.loads(args_raw) if isinstance(args_raw, str) else (args_raw or {})
            except Exception:
                fn_args = {}

            try:
                result = available_functions[fn_name](**fn_args)
            except Exception as e:
                result = f"Tool execution error: {e}"

            messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "name": fn_name,
                "content": json.dumps(result, ensure_ascii=False),
            })

        # Второй запрос с включенными tools/tool_choice/parallel_tool_calls/response_format (как в монолите)
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        if response_format:
            payload["response_format"] = response_format
        if tools:
            payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
            if parallel_tool_calls is not None:
                payload["parallel_tool_calls"] = parallel_tool_calls

        stop_val = getattr(self, "stop", None)
        if stop_val:
            payload["stop"] = stop_val

        self._debug_payload("call:second", payload)
        result2 = self._post(payload)

        try:
            raw2 = result2["choices"][0]["message"].get("content", "")
            try:
                text2 = raw2 if isinstance(raw2, str) else (
                    json.dumps(raw2, ensure_ascii=False) if raw2 is not None else ""
                )
            except Exception:
                text2 = str(raw2 or "")
            if not isinstance(text2, str):
                text2 = str(text2)
            return text2 if text2.strip() else "[no content]"
        except Exception:
            self.log.warning("openrouter_llm.unexpected_response_second_call")
            fallback = json.dumps(result2, ensure_ascii=False)
            return fallback if fallback.strip() else "[no content]"

    # === Low-level HTTP ===

    def _headers(self) -> Dict[str, str]:
        # Заголовки через build_headers с guard на пустой ключ
        referer = get_env("OPENROUTER_HTTP_REFERER")
        title = get_env("OPENROUTER_X_TITLE")
        return build_headers(
            openrouter_api_key=self.api_key,
            referer=referer,
            title=title,
            extra=self.extra_headers,
        )

    def _post(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        HTTP POST на /chat/completions с ретраями и логами.
        Возвращает разобранный JSON dict или выбрасывает последний _error.URLError/_error.HTTPError.
        """
        url = self._completions_url()
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = self._headers()

        # Безопасный лог (не показываем креды)
        auth_on = "Authorization" in headers
        hdr_keys = [k for k in headers.keys()]
        self.log.debug(
            "openrouter_llm.post: url=%s bytes=%d headers=%s auth=%s timeout=%.1fs",
            url, len(body), ",".join(hdr_keys), "on" if auth_on else "off", self.timeout,
        )

        last_exc: Optional[BaseException] = None
        for attempt in range(self.max_retries + 1):
            t0 = time.perf_counter()
            try:
                req = _request.Request(url, data=body, headers=headers, method="POST")
                with _request.urlopen(req, timeout=float(self.timeout)) as resp:
                    raw: bytes = resp.read()
                    status = getattr(resp, "status", None) or resp.getcode()
                dur = time.perf_counter() - t0

                self.log.info("openrouter_llm.ok: status=%s duration=%.3fs bytes=%d", str(status), dur, len(raw))

                try:
                    data = json.loads(raw.decode("utf-8", errors="replace"))
                except Exception as je:
                    self.log.error("openrouter_llm.json_decode_error: %s", str(je))
                    raise

                # Предупреждаем о нестандартных ответах
                if not isinstance(data, dict) or "choices" not in data:
                    self.log.warning("openrouter_llm.weird_response_shape")
                return data

            except _error.HTTPError as e:
                last_exc = e
                dur = time.perf_counter() - t0
                self.log.error(
                    "openrouter_llm.http_error: status=%s attempt=%d/%d duration=%.3fs",
                    str(getattr(e, "code", None)), attempt + 1, self.max_retries + 1, dur,
                )
                # Не проглатываем — нужен для фолбэка в call(); но соблюдаем ретраи.
                if attempt >= self.max_retries:
                    raise
            except _error.URLError as e:
                last_exc = e
                dur = time.perf_counter() - t0
                self.log.error(
                    "openrouter_llm.url_error: reason=%s attempt=%d/%d duration=%.3fs",
                    str(getattr(e, "reason", e)), attempt + 1, self.max_retries + 1, dur,
                )
                if attempt >= self.max_retries:
                    raise
            except Exception as e:
                last_exc = e
                dur = time.perf_counter() - t0
                self.log.error(
                    "openrouter_llm.unexpected_error: %s attempt=%d/%d duration=%.3fs",
                    str(e), attempt + 1, self.max_retries + 1, dur,
                )
                if attempt >= self.max_retries:
                    raise

        # Теоретически не дойдём сюда, но для завершённости:
        raise RuntimeError(f"LLM request failed after retries: {last_exc}")

    # === Logging helpers ===

    def _debug_payload(self, stage: str, payload: Dict[str, Any]) -> None:
        # Безопасная сводка для DEBUG, без чувствительных данных
        msg_cnt = len(payload.get("messages") or [])
        tools_seq = payload.get("tools", None)
        tools_cnt = len(tools_seq) if isinstance(tools_seq, list) else 0
        has_tools = tools_seq is not None
        has_choice = "tool_choice" in payload
        has_parallel = "parallel_tool_calls" in payload
        has_rf = "response_format" in payload
        stop_present = "stop" in payload

        self.log.debug(
            "openrouter_llm.payload[%s]: model=%r temp=%r messages=%d tools=%s(%d) tool_choice=%s parallel=%s resp_fmt=%s stop=%s",
            stage,
            payload.get("model"),
            payload.get("temperature"),
            msg_cnt,
            "yes" if has_tools else "no",
            tools_cnt,
            ("yes:" + json.dumps(payload.get("tool_choice"), ensure_ascii=False)) if has_choice else "no",
            ("yes:" + json.dumps(payload.get("parallel_tool_calls"))) if has_parallel else "no",
            "yes" if has_rf else "no",
            "yes" if stop_present else "no",
        )


__all__ = ["OpenRouterLLM"]