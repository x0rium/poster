"""
crew.tools.repo_safe_file
- Safe file reading function and lightweight tool wrapper.
- No side effects on import; all I/O inside functions.
"""

from __future__ import annotations

import os
import json
import codecs
from pathlib import Path
from typing import Optional, Union

from crew.config.settings import get_logger
from crew.config.constants import LIMITS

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
        class ReadFileArgs(BaseModel):  # type: ignore
            path: str
            max_bytes: Optional[int] = None
            model_config = ConfigDict(extra="allow")
    except Exception:
        class ReadFileArgs(BaseModel):  # type: ignore
            path: str
            max_bytes: Optional[int] = None
            class Config:
                extra = "allow"
except Exception:
    ReadFileArgs = object  # type: ignore


def safe_read_file(
    path: Union[str, Path],
    max_bytes: Optional[int] = None,
    encoding: str = "utf-8",
    errors: str = "replace",
    normalize_newlines: bool = True,
) -> str:
    """
    Safely read a text file with byte cap and deterministic JSON output.

    Returns a JSON string with keys sorted as: "path", "size", "text".
    """
    log = get_logger("poster")

    # Validate path type early
    if not isinstance(path, (str, Path)) or (isinstance(path, str) and path.strip() == ""):
        log.warning("read_file_safe: invalid 'path' value: %r", path)
        return json.dumps({"path": str(path), "size": 0, "text": ""}, ensure_ascii=False, sort_keys=True)

    str_path = str(path)
    p = Path(str_path)

    if not p.exists():
        log.warning("read_file_safe: path does not exist: %s", str_path)
        return json.dumps({"path": str_path, "size": 0, "text": ""}, ensure_ascii=False, sort_keys=True)
    if p.is_dir():
        log.warning("read_file_safe: given path is a directory: %s", str_path)
        return json.dumps({"path": str_path, "size": 0, "text": ""}, ensure_ascii=False, sort_keys=True)

    # Resolve max_bytes default from LIMITS
    try:
        cap = LIMITS.get("MAX_BYTES_FILE", 300_000) if max_bytes is None else int(max_bytes)
    except Exception:
        # If provided max_bytes cannot be coerced, treat as invalid
        log.warning("read_file_safe: non-integer max_bytes=%r", max_bytes)
        return json.dumps({"path": str_path, "size": 0, "text": ""}, ensure_ascii=False, sort_keys=True)

    if cap <= 0:
        log.warning("read_file_safe: non-positive max_bytes=%r -> returning empty result", cap)
        return json.dumps({"path": str_path, "size": 0, "text": ""}, ensure_ascii=False, sort_keys=True)

    try:
        size = int(os.path.getsize(str(p)))
        read_bytes = 0
        text = ""

        with open(str(p), "rb") as f:
            data = f.read(int(cap))
            read_bytes = len(data)

        # Decode with incremental decoder to avoid breaking UTF-8 sequences
        try:
            decoder_factory = codecs.getincrementaldecoder(encoding)
        except Exception:
            # Fallback to utf-8 if unknown encoding
            decoder_factory = codecs.getincrementaldecoder("utf-8")
            encoding = "utf-8"
        decoder = decoder_factory(errors)
        text = decoder.decode(data, final=True)

        # Remove BOM if present
        if text.startswith("\ufeff"):
            text = text[1:]

        # Normalize newlines
        if normalize_newlines:
            text = text.replace("\r\n", "\n").replace("\r", "\n")

        truncated = size > read_bytes

        if truncated:
            remaining = int(size - read_bytes)
            # Ensure clear separation
            if text and not text.endswith("\n"):
                text += "\n"
            text += f"\n[... truncated {remaining} bytes ...]\n"

        log.debug(
            "read_file_safe: path=%s max_bytes=%d read=%d size=%d truncated=%s",
            str_path, int(cap), int(read_bytes), int(size), str(truncated),
        )

        return json.dumps({"path": str_path, "size": int(size), "text": text}, ensure_ascii=False, sort_keys=True)
    except Exception as e:
        log.error("read_file_safe: unexpected error: %s", str(e))
        return json.dumps({"path": str_path, "size": 0, "text": ""}, ensure_ascii=False, sort_keys=True)


class ReadFileSafeTool(BaseTool):
    """
    Lightweight tool wrapper; CrewAI-compatible BaseTool with robust fallback.
    """
    name: str = "read_file_safe"
    description: str = (
        "Safely reads a text file with a byte limit. Returns JSON string with keys: path, size, text."
    )

    # Crew tool args schema (used by CrewAI BaseTool)
    try:
        args_schema: object = ReadFileArgs  # type: ignore
        _default_args_schema: object = ReadFileArgs  # type: ignore
    except Exception:
        pass

    def _run(self, **kwargs: any) -> str:
        log = get_logger("poster")
        try:
            data = dict(kwargs) if isinstance(kwargs, dict) else {}
            path = data.get("path")
            if not isinstance(path, str):
                return json.dumps({"path": str(path), "size": 0, "text": ""}, ensure_ascii=False, sort_keys=True)

            max_bytes_val = data.get("max_bytes")
            if max_bytes_val is not None and not isinstance(max_bytes_val, int):
                if isinstance(max_bytes_val, str) and max_bytes_val.isdigit():
                    max_bytes_val = int(max_bytes_val)
                else:
                    return json.dumps({"path": str(path), "size": 0, "text": ""}, ensure_ascii=False, sort_keys=True)

            return safe_read_file(
                path=path,
                max_bytes=max_bytes_val if isinstance(max_bytes_val, int) else None,
                encoding="utf-8",
                errors="replace",
                normalize_newlines=True,
            )
        except Exception as e:
            log.error("read_file_safe._run: unexpected error: %s", str(e))
            p = kwargs.get("path") if isinstance(kwargs, dict) else ""
            return json.dumps({"path": str(p), "size": 0, "text": ""}, ensure_ascii=False, sort_keys=True)

    def run(self, *args: any, **kwargs: any) -> str:  # backward compatibility with various call shapes
        """
        Accepts positional and keyword arguments and robustly extracts 'path' from multiple shapes:
          - run(path="...")
          - run({"path": "..."})
          - run('{"path":"..."}')
          - run(input='{"path":"..."}') or run(arguments='{"path":"..."}')
        Logs the first observed call shape at INFO to aid debugging.
        """
        log = get_logger("poster")

        # One-time INFO log to capture the exact incoming call shape for diagnostics
        try:
            if not getattr(self.__class__, "_logged_call_shape_once", False):
                log.info("read_file_safe.run: first call shape: args=%r kwargs=%r", args, kwargs)
                setattr(self.__class__, "_logged_call_shape_once", True)
        except Exception:
            pass

        def deep_parse(obj):
            """
            Attempt to decode nested/double-encoded JSON strings up to a few levels.
            If obj is not a JSON string, returns obj unchanged.
            """
            cur = obj
            for _ in range(6):
                if isinstance(cur, str):
                    s = cur.strip()
                    if not s:
                        break
                    try:
                        parsed = json.loads(s)
                        cur = parsed
                        continue
                    except Exception:
                        break
                break
            return cur

        data = {}

        # 1) Direct kwargs
        if "path" in kwargs:
            data = dict(kwargs)
        else:
            # 2) Common container keys in kwargs
            for key in ("input", "arguments", "payload", "data", "params"):
                if key in kwargs:
                    parsed = deep_parse(kwargs[key])
                    if isinstance(parsed, dict):
                        data = parsed
                        break
            # 3) Positional
            if not data and args:
                first = args[0]
                if isinstance(first, dict):
                    data = first
                else:
                    parsed = deep_parse(first)
                    if isinstance(parsed, dict):
                        data = parsed
            # 4) Single kw dict-like value
            if not data and len(kwargs) == 1:
                val = next(iter(kwargs.values()))
                if isinstance(val, dict) and "path" in val:
                    data = val
                else:
                    parsed = deep_parse(val)
                    if isinstance(parsed, dict) and "path" in parsed:
                        data = parsed

        if "path" not in data:
            log.warning("read_file_safe.run: 'path' is required; couldn't extract from args/kwargs")
            return "read_file_safe: 'path' is required in args or kwargs"

        path = data.get("path")
        if not isinstance(path, str):
            log.warning("read_file_safe.run: 'path' must be a string")
            return "read_file_safe: 'path' must be a string"

        max_bytes_val = data.get("max_bytes")
        if max_bytes_val is not None and not isinstance(max_bytes_val, int):
            if isinstance(max_bytes_val, str) and max_bytes_val.isdigit():
                max_bytes_val = int(max_bytes_val)
            else:
                log.warning("read_file_safe.run: 'max_bytes' must be an int")
                return "read_file_safe: 'max_bytes' must be an int"

        return self._run(path=path, max_bytes=max_bytes_val if isinstance(max_bytes_val, int) else None)


__all__ = ["safe_read_file", "ReadFileSafeTool"]