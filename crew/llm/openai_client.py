"""
crew.llm.openai_client

Назначение:
- Перенос клиентских функций из монолита: chat() и временная заглушка generate_image().
- Без побочных эффектов при импорте; сеть вызывается только внутри функций.

Важные детали:
- Заголовки собираются через build_headers(...); Authorization отсутствует при пустом ключе.
- Базовые параметры берём из crew.config.settings.* при None в аргументах.
- HTTP: stdlib urllib; логирование подробное.

Примеры использования (не выполняются на импорт):
    # chat:
    # from crew.llm.openai_client import chat  # [python.from ... import ...](crew/llm/openai_client.py:1)
    # resp = chat(
    #     messages=[{"role": "user", "content": "hi"}],
    #     tool_choice="auto",
    # )
    # print(resp)  # сырой JSON dict, как возвращает OpenRouter/OpenAI

    # generate_image (заглушка):
    # from crew.llm.openai_client import generate_image  # [python.from ... import ...](crew/llm/openai_client.py:1)
    # resp = generate_image(prompt="A minimal geometric illustration in brand colors")
    # print(resp)  # при ошибке: {"error": "...", "prompt": "..."}
"""

from __future__ import annotations

import json
import time
from typing import Optional, Dict, Any, List, Union
from urllib import request as _request
from urllib import error as _error

from crew.config.settings import (  # [python.from ... import ...](crew/config/settings.py:1)
    get_env,                       # [python.get_env()](crew/config/settings.py:49)
    get_logger,                    # [python.get_logger()](crew/config/settings.py:75)
    get_openrouter_api_key,        # [python.get_openrouter_api_key()](crew/config/settings.py:146)
    get_openrouter_base,           # [python.get_openrouter_base()](crew/config/settings.py:150)
    get_openrouter_model,          # [python.get_openrouter_model()](crew/config/settings.py:154)
    get_openrouter_model_image,    # [python.get_openrouter_model_image()](crew/config/settings.py:162)
)

# -------------------------- headers helper --------------------------


def build_headers(  # [python.build_headers()](crew/llm/openai_client.py:66)
    openrouter_api_key: Optional[str],
    referer: Optional[str] = None,
    title: Optional[str] = None,
    extra: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """
    Сформировать заголовки для OpenRouter/OpenAI-совместимых вызовов.

    Guard:
    - Если ключ пустой/None — не добавляем Authorization (вообще).
    - Пустые строки для referer/title игнорируются.

    Параметры:
      openrouter_api_key: str | None — ключ (может быть пустой)
      referer: str | None — HTTP-Referer (для openrouter.ai атрибуции)
      title: str | None — X-Title (для openrouter.ai атрибуции)
      extra: dict | None — дополнительные заголовки (перекрывают стандартные при совпадении ключей)

    Возвращает:
      dict заголовков для HTTP-запроса.
    """
    headers: Dict[str, str] = {
        "Content-Type": "application/json",
    }

    if openrouter_api_key:
        key = openrouter_api_key.strip()
        if key:  # только если непустой после trim
            headers["Authorization"] = f"Bearer {key}"

    if referer:
        r = referer.strip()
        if r:
            headers["HTTP-Referer"] = r

    if title:
        t = title.strip()
        if t:
            headers["X-Title"] = t

    if extra:
        # Последним применяем extra: осознанно даём возможность перекрыть поля выше при необходимости.
        headers.update({k: v for k, v in extra.items() if v is not None})

    return headers


# -------------------------- low-level helpers --------------------------


def _completions_url(api_base: Optional[str]) -> str:
    base = (api_base or get_openrouter_base() or "").rstrip("/")
    return base if base.endswith("/chat/completions") else f"{base}/chat/completions"


def _effective_timeout(timeout: Optional[Union[int, float]]) -> float:
    if timeout is not None:
        try:
            return float(timeout)
        except Exception:
            pass
    # ENV override, иначе 60.0
    raw = get_env("OPENROUTER_TIMEOUT", "60") or "60"
    try:
        return float(raw)
    except Exception:
        return 60.0


def _headers_with_attribution(
    api_key: Optional[str],
    extra_headers: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    # Атрибуционные заголовки читаем из ENV (опциональны)
    referer = get_env("OPENROUTER_HTTP_REFERER")
    title = get_env("OPENROUTER_X_TITLE")
    return build_headers(
        openrouter_api_key=api_key,
        referer=referer,
        title=title,
        extra=extra_headers or {},
    )


def _debug_payload(log, stage: str, payload: Dict[str, Any]) -> None:
    tools_seq = payload.get("tools", None)
    tools_cnt = len(tools_seq) if isinstance(tools_seq, list) else 0
    log.debug(
        "openai_client.payload[%s]: model=%r messages=%d tools=%s(%d) tool_choice=%s parallel=%s resp_fmt=%s stop=%s",
        stage,
        payload.get("model"),
        len(payload.get("messages") or []),
        "yes" if tools_seq is not None else "no",
        tools_cnt,
        ("yes:" + json.dumps(payload.get("tool_choice"), ensure_ascii=False))
        if "tool_choice" in payload else "no",
        ("yes:" + json.dumps(payload.get("parallel_tool_calls")))
        if "parallel_tool_calls" in payload else "no",
        "yes" if "response_format" in payload else "no",
        "yes" if "stop" in payload else "no",
    )


# -------------------------- public API --------------------------


def chat(  # [python.chat()](crew/llm/openai_client.py:186)
    messages: List[Dict[str, Any]],
    model: Optional[str] = None,
    api_base: Optional[str] = None,
    api_key: Optional[str] = None,
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Optional[Union[str, Dict[str, Any]]] = None,
    response_format: Optional[Dict[str, Any]] = None,
    parallel_tool_calls: Optional[bool] = None,
    timeout: Optional[Union[float, int]] = None,
    extra_headers: Optional[Dict[str, str]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """
    Обёртка POST /chat/completions (OpenAI/OpenRouter-совместимая) с сохранением поведения монолита.

    Поведение:
    - Подставляет model/api_base/api_key/timeout из ENV при None.
    - Формирует payload в стиле Chat Completions; tools/tool_choice/parallel_tool_calls/response_format передаются как есть.
    - Делает фолбэк: при 400/422 и заданном response_format повторяет без него.
    - Логи: DEBUG — payload/размер; INFO — статус/длительность; WARNING — фолбэк; ERROR — сетевые/JSON ошибки.
    - Возвращает разобранный JSON (dict) без преобразований.
    """
    log = get_logger("poster.llm.openai_client")

    eff_model = model or get_openrouter_model()
    eff_key = api_key if api_key is not None else get_openrouter_api_key()
    eff_timeout = _effective_timeout(timeout)
    url = _completions_url(api_base)

    # Сохраняем "текущее поведение" монолита: дефолты для temperature/max_tokens из kwargs
    temperature = kwargs.get("temperature", 0.4)
    max_tokens = kwargs.get("max_tokens", 1200)

    payload: Dict[str, Any] = {
        "model": eff_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if response_format:
        payload["response_format"] = response_format
    if tools is not None:
        payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        if parallel_tool_calls is not None:
            payload["parallel_tool_calls"] = parallel_tool_calls
    # Совместимость: если передали stop
    if "stop" in kwargs and kwargs["stop"] is not None:
        payload["stop"] = kwargs["stop"]

    # Сборка заголовков (+ опциональные атрибуционные)
    headers = _headers_with_attribution(eff_key, extra_headers)

    # Отладка
    _debug_payload(log, "first", payload)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    auth_on = "Authorization" in headers
    log.debug(
        "openai_client.post: url=%s bytes=%d headers=%s auth=%s timeout=%.1fs",
        url, len(body), ",".join(headers.keys()), "on" if auth_on else "off", eff_timeout,
    )

    def _do_post(body_bytes: bytes) -> Dict[str, Any]:
        req = _request.Request(url, data=body_bytes, headers=headers, method="POST")
        t0 = time.perf_counter()
        with _request.urlopen(req, timeout=eff_timeout) as resp:
            raw: bytes = resp.read()
            status = getattr(resp, "status", None) or resp.getcode()
        dur = time.perf_counter() - t0
        log.info("openai_client.ok: status=%s duration=%.3fs bytes=%d", str(status), dur, len(raw))
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception as je:
            log.error("openai_client.json_decode_error: %s", str(je))
            return {"error": f"json_decode_error: {je}"}
        if not isinstance(data, Dict):
            log.warning("openai_client.weird_response_shape")
        return data

    # Первый запрос + фолбэк на 400/422 при response_format
    try:
        return _do_post(body)
    except _error.HTTPError as e:
        status = getattr(e, "code", None)
        if response_format and status in (400, 422):
            log.warning(
                "openai_client.response_format_fallback: status=%s; retrying without response_format",
                str(status),
            )
            pf = dict(payload)
            pf.pop("response_format", None)
            _debug_payload(log, "fallback", pf)
            try:
                return _do_post(json.dumps(pf, ensure_ascii=False).encode("utf-8"))
            except Exception as e2:
                log.error("openai_client.fallback_error: %s", str(e2))
                return {"error": f"http_error_after_fallback: {e2}", "status": status}
        log.error("openai_client.http_error: status=%s", str(status))
        return {"error": f"http_error: {e}", "status": status}
    except _error.URLError as e:
        log.error("openai_client.url_error: reason=%s", str(getattr(e, "reason", e)))
        return {"error": f"url_error: {getattr(e, 'reason', e)}"}
    except Exception as e:
        log.error("openai_client.unexpected_error: %s", str(e))
        return {"error": f"unexpected_error: {e}"}


def generate_image(  # [python.generate_image()](crew/llm/openai_client.py:318)
    prompt: str,
    model: Optional[str] = None,
    api_base: Optional[str] = None,
    api_key: Optional[str] = None,
    timeout: Optional[Union[float, int]] = None,
    extra_headers: Optional[Dict[str, str]] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """
    Временная заглушка text→image.

    Поведение:
    - Модель берётся из аргумента или ENV OPENROUTER_MODEL_IMAGE (через get_openrouter_model_image()).
    - Формирует тело запроса в стиле монолита: messages + modalities=["image","text"], max_tokens=1024.
    - POST на {api_base}/chat/completions (совместимо с LiteLLM/OpenRouter).
    - При ошибке/отсутствии модели возвращает dict с "error" и echo "prompt", без исключений.
    - Логи аналогичны chat().
    """
    log = get_logger("poster.llm.openai_client")

    eff_model = (model or get_openrouter_model_image() or "").strip()
    if not eff_model:
        return {"error": "model_not_set", "prompt": prompt}

    eff_key = api_key if api_key is not None else get_openrouter_api_key()
    eff_timeout = _effective_timeout(timeout)
    
    # Use different endpoint for image generation
    base_url = api_base or get_openrouter_base()
    if base_url and base_url.endswith('/v1'):
        base_url = base_url[:-3]  # Remove /v1
    url = f"{base_url}/v1/images/generations"

    # Standard image generation format for /v1/images/generations
    payload: Dict[str, Any] = {
        "model": eff_model,
        "prompt": f"Create a social-media illustration: {prompt}",
        "n": 1,  # Number of images
        "size": "1024x1024",  # Standard size
        "response_format": "url"  # or "b64_json"
    }
    # Опционально прокинем параметры из kwargs для изображений
    if "size" in kwargs and kwargs["size"] is not None:
        payload["size"] = kwargs["size"]
    if "response_format" in kwargs and kwargs["response_format"] is not None:
        payload["response_format"] = kwargs["response_format"]

    headers = _headers_with_attribution(eff_key, extra_headers)

    _debug_payload(log, "image", payload)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    auth_on = "Authorization" in headers
    log.debug(
        "openai_client.image_post: url=%s bytes=%d headers=%s auth=%s timeout=%.1fs",
        url, len(body), ",".join(headers.keys()), "on" if auth_on else "off", eff_timeout,
    )

    try:
        req = _request.Request(url, data=body, headers=headers, method="POST")
        t0 = time.perf_counter()
        with _request.urlopen(req, timeout=eff_timeout) as resp:
            raw: bytes = resp.read()
            status = getattr(resp, "status", None) or resp.getcode()
        dur = time.perf_counter() - t0
        log.info("openai_client.image_ok: status=%s duration=%.3fs bytes=%d", str(status), dur, len(raw))

        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception as je:
            log.error("openai_client.image_json_decode_error: %s", str(je))
            return {"error": f"json_decode_error: {je}", "prompt": prompt}
        if not isinstance(data, Dict):
            log.warning("openai_client.image_weird_response_shape")
        return data
    except _error.HTTPError as e:
        log.error("openai_client.image_http_error: status=%s", str(getattr(e, "code", None)))
        return {"error": f"http_error: {e}", "prompt": prompt, "status": getattr(e, "code", None)}
    except _error.URLError as e:
        log.error("openai_client.image_url_error: reason=%s", str(getattr(e, "reason", e)))
        return {"error": f"url_error: {getattr(e, 'reason', e)}", "prompt": prompt}
    except Exception as e:
        log.error("openai_client.image_unexpected_error: %s", str(e))
        return {"error": f"unexpected_error: {e}", "prompt": prompt}


__all__ = ["build_headers", "chat", "generate_image"]