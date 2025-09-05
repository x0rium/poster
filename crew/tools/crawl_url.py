"""
crew.tools.crawl_url
- HTTP fetcher for web pages using stdlib (urllib).
- Extracts <title> and readable text (optionally via trafilatura), deterministic JSON output.
- No side effects on import; all I/O occurs only inside functions/classes.
"""

from __future__ import annotations

import json
import re
import time
import zlib
from io import BytesIO
from html import unescape as _html_unescape
from typing import Optional, Union, Dict, Any
from urllib import request as _request
from urllib import error as _error
from urllib import parse as _parse
from html.parser import HTMLParser

from crew.config.settings import get_logger, get_env  # noqa: F401 (get_env reserved for future config knobs)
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
        class CrawlArgs(BaseModel):  # type: ignore
            url: str
            timeout: Optional[float] = 10.0
            max_bytes: Optional[int] = None
            max_chars: Optional[int] = None
            model_config = ConfigDict(extra="allow")
    except Exception:
        class CrawlArgs(BaseModel):  # type: ignore
            url: str
            timeout: Optional[float] = 10.0
            max_bytes: Optional[int] = None
            max_chars: Optional[int] = None
            class Config:
                extra = "allow"
except Exception:
    CrawlArgs = object  # type: ignore


# --- Helpers (no I/O) ---------------------------------------------------------


def _safe_int(x: Any, default: int) -> int:
    try:
        v = int(x)
        return v if v > 0 else default
    except Exception:
        return default


def _guess_charset_from_content_type(ct: str) -> Optional[str]:
    """
    Extract charset from Content-Type header if present.
    Example: 'text/html; charset=UTF-8' -> 'utf-8'
    """
    if not ct:
        return None
    m = re.search(r"charset\s*=\s*([^\s;]+)", ct, flags=re.IGNORECASE)
    if not m:
        return None
    return (m.group(1) or "").strip().strip('"').strip("'").lower()


def _extract_title(html_text: str) -> str:
    """
    Fast <title> extraction from the first ~64KB of HTML text.
    - Normalizes spaces.
    """
    buf = html_text[: 64 * 1024]
    m = re.search(r"<\s*title[^>]*>(.*?)<\s*/\s*title\s*>", buf, flags=re.IGNORECASE | re.DOTALL)
    if not m:
        return ""
    raw = m.group(1)
    raw = _html_unescape(raw)
    # Collapse whitespace
    tit = " ".join(raw.split()).strip()
    return tit


class _ReadableHTML(HTMLParser):
    """
    Minimal fallback readable text extractor:
    - Drops <script> and <style>.
    - Inserts newlines for block-level elements.
    - Collapses spaces inside lines; normalizes newlines to '\n'.
    """

    _BLOCK_TAGS = {
        "p", "div", "br", "hr",
        "section", "article", "nav", "header", "footer", "main",
        "h1", "h2", "h3", "h4", "h5", "h6",
        "ul", "ol", "li", "dl", "dt", "dd",
        "table", "thead", "tbody", "tfoot", "tr", "th", "td",
        "pre", "blockquote", "figure", "figcaption",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip: int = 0  # depth of script/style
        self._last_char: str = ""

    def handle_starttag(self, tag: str, attrs):
        t = (tag or "").lower()
        if t in {"script", "style"}:
            self._skip += 1
        if t in self._BLOCK_TAGS:
            self._ensure_nl()

    def handle_endtag(self, tag: str):
        t = (tag or "").lower()
        if t in {"script", "style"} and self._skip > 0:
            self._skip -= 1
        if t in self._BLOCK_TAGS:
            self._ensure_nl()

    def handle_data(self, data: str):
        if self._skip > 0:
            return
        if not data:
            return
        # Normalize spaces in the data chunk, preserve newlines as separators
        # Split by any newline-like separator to normalize later
        parts = re.split(r"[\r\n]+", data)
        for i, part in enumerate(parts):
            s = " ".join(part.split())
            if s:
                if self._chunks and not self._chunks[-1].endswith((" ", "\n")) and self._last_char not in {"", " ", "\n"}:
                    self._chunks.append(" ")
                self._chunks.append(s)
                self._last_char = s[-1]
            if i < len(parts) - 1:
                self._ensure_nl()

    def _ensure_nl(self):
        if not self._chunks or self._chunks[-1].endswith("\n"):
            self._last_char = "\n"
            return
        self._chunks.append("\n")
        self._last_char = "\n"

    def get_text(self) -> str:
        text = "".join(self._chunks)
        # Collapse multiple blank lines to a single newline
        text = re.sub(r"\n{3,}", "\n\n", text)
        # Strip trailing spaces on lines
        text = "\n".join(line.rstrip() for line in text.splitlines())
        # Normalize newlines explicitly to '\n' (HTMLParser already normalizes char refs)
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        return text.strip()


def _decompress_incremental(encoding: str) -> Optional[zlib.decompressobj]:
    """
    Return a zlib decompressor object configured for a given Content-Encoding.
    Supports 'gzip' and 'deflate'. Returns None for unsupported encodings.
    """
    enc = (encoding or "").lower().strip()
    try:
        if enc == "gzip":
            # 16 + MAX_WBITS enables gzip header/trailer decoding
            return zlib.decompressobj(16 + zlib.MAX_WBITS)
        if enc == "deflate":
            # Try raw deflate first
            return zlib.decompressobj(-zlib.MAX_WBITS)
    except Exception:
        return None
    return None


# --- Core function (I/O) ------------------------------------------------------


def crawl_url_fetch(
    url: str,
    timeout: float = 10.0,
    max_bytes: Optional[int] = None,
    max_chars: Optional[int] = None,
) -> str:
    """
    Fetch a web page (HTTP/HTTPS), extract <title> and readable text.

    Parameters:
      - url: str (required) — only http/https schemes are allowed.
      - timeout: float = 10.0 — HTTP timeout in seconds.
      - max_bytes: int | None — byte cap for HTML; if None, use LIMITS['MAX_BYTES_FILE'].
      - max_chars: int | None — optional cap for resulting text length; when exceeded
        appends '\\n[... truncated X chars ...]\\n' marker.

    Return:
      Deterministic JSON string (sort_keys=True) with keys:
        {"title": "...", "text": "...", "url": "..."}   (+ "error": "..." on failures)

    Examples:
      from crew.tools.crawl_url import crawl_url_fetch
      print(crawl_url_fetch("https://example.com", timeout=8.0))

      from crew.tools.crawl_url import CrawlUrlTool
      tool = CrawlUrlTool()
      print(tool.run({"url": "https://example.com", "timeout": 8}))

      # Non-HTML / error:
      print(crawl_url_fetch("https://example.com/file.png"))  # {"error":"content-type not html", ...}
    """
    log = get_logger("poster")

    # Validate URL
    if not isinstance(url, str) or not url.strip():
        log.warning("crawl_url_fetch: invalid 'url' provided")
        out = {"url": str(url), "title": "", "text": "", "error": "invalid url"}
        return json.dumps(out, ensure_ascii=False, sort_keys=True)

    u = url.strip()
    try:
        parsed = _parse.urlparse(u)
    except Exception:
        log.warning("crawl_url_fetch: failed to parse URL: %r", u)
        out = {"url": u, "title": "", "text": "", "error": "invalid url"}
        return json.dumps(out, ensure_ascii=False, sort_keys=True)

    if parsed.scheme not in {"http", "https"}:
        log.warning("crawl_url_fetch: unsupported scheme: %s", parsed.scheme or "")
        out = {"url": u, "title": "", "text": "", "error": "unsupported scheme"}
        return json.dumps(out, ensure_ascii=False, sort_keys=True)

    # Effective caps
    try:
        cap_bytes = LIMITS.get("MAX_BYTES_FILE", 300_000) if max_bytes is None else int(max_bytes)
    except Exception:
        log.warning("crawl_url_fetch: non-integer max_bytes=%r", max_bytes)
        out = {"url": u, "title": "", "text": "", "error": "invalid max_bytes"}
        return json.dumps(out, ensure_ascii=False, sort_keys=True)
    if cap_bytes <= 0:
        log.warning("crawl_url_fetch: non-positive max_bytes=%r -> empty result", cap_bytes)
        out = {"url": u, "title": "", "text": "", "error": "invalid max_bytes"}
        return json.dumps(out, ensure_ascii=False, sort_keys=True)

    eff_timeout: float
    try:
        eff_timeout = float(timeout)
        if eff_timeout <= 0:
            raise ValueError("timeout must be > 0")
    except Exception:
        log.warning("crawl_url_fetch: invalid timeout=%r", timeout)
        out = {"url": u, "title": "", "text": "", "error": "invalid timeout"}
        return json.dumps(out, ensure_ascii=False, sort_keys=True)

    # Build opener with redirect support
    opener = _request.build_opener(_request.HTTPRedirectHandler)
    headers = {
        "User-Agent": "PosterCrawler/1.0 (+https://github.com/)",
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
        "Accept-Encoding": "gzip, deflate",
    }
    req = _request.Request(u, headers=headers, method="GET")

    start = time.monotonic()
    status = None
    content_type = ""
    used_trafilatura = False

    try:
        with opener.open(req, timeout=eff_timeout) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            # Content-Type validation (must contain "text/html")
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if "text/html" not in content_type:
                log.warning("crawl_url_fetch: unexpected content-type=%r", content_type)
                out = {"url": u, "title": "", "text": "", "error": "content-type not html"}
                return json.dumps(out, ensure_ascii=False, sort_keys=True)

            content_encoding = (resp.headers.get("Content-Encoding") or "").strip().lower()

            # Prepare (de)compression
            decomp = _decompress_incremental(content_encoding)
            html_buf = bytearray()
            total_decompressed = 0
            chunk_size = 65536

            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break

                if decomp is not None:
                    try:
                        out_bytes = decomp.decompress(chunk)
                    except Exception:
                        # If 'deflate' decoder set to raw fails, retry with zlib header once
                        if content_encoding == "deflate":
                            try:
                                decomp = zlib.decompressobj(zlib.MAX_WBITS)
                                out_bytes = decomp.decompress(chunk)
                            except Exception:
                                out_bytes = b""
                        else:
                            out_bytes = b""
                else:
                    out_bytes = chunk

                if out_bytes:
                    # Enforce cap on decompressed HTML bytes
                    remaining = cap_bytes - total_decompressed
                    if remaining <= 0:
                        break
                    if len(out_bytes) > remaining:
                        out_bytes = out_bytes[:remaining]
                    html_buf.extend(out_bytes)
                    total_decompressed += len(out_bytes)
                    if total_decompressed >= cap_bytes:
                        break

            # Flush remaining decompressor state (if any), respecting cap
            if decomp is not None and total_decompressed < cap_bytes:
                try:
                    tail = decomp.flush()
                    if tail:
                        remaining = cap_bytes - total_decompressed
                        if remaining > 0:
                            html_buf.extend(tail[:remaining])
                            total_decompressed += min(len(tail), remaining)
                except Exception:
                    pass

        duration = time.monotonic() - start

        # Decode HTML bytes - charset from Content-Type, then UTF-8 fallback
        encoding = _guess_charset_from_content_type(content_type) or "utf-8"
        try:
            html_text = html_buf.decode(encoding, errors="replace")
        except Exception:
            html_text = html_buf.decode("utf-8", errors="replace")

        # Normalize newlines
        html_text = html_text.replace("\r\n", "\n").replace("\r", "\n")

        # Extract title
        title = _extract_title(html_text)

        # Extract readable text:
        text = ""
        method = "fallback"
        try:
            # Optional import: trafilatura
            import trafilatura  # type: ignore

            try:
                text = trafilatura.extract(html_text, include_comments=False, include_tables=False) or ""
                method = "trafilatura"
                used_trafilatura = True
            except Exception:
                text = ""
                method = "fallback"
        except Exception:
            text = ""
            method = "fallback"

        if not text:
            # Fallback HTML stripping
            parser = _ReadableHTML()
            try:
                parser.feed(html_text)
                parser.close()
                text = parser.get_text()
            except Exception:
                text = ""

        # Enforce max_chars if provided
        if max_chars is not None:
            try:
                cap_chars = int(max_chars)
            except Exception:
                cap_chars = -1
            if cap_chars is not None and cap_chars > 0 and len(text) > cap_chars:
                truncated = len(text) - cap_chars
                sliced = text[:cap_chars]
                if sliced and not sliced.endswith("\n"):
                    sliced += "\n"
                sliced += f"\n[... truncated {truncated} chars ...]\n"
                text = sliced

        # Final normalize and trim
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip()

        log.debug(
            "crawl_url_fetch: url=%s status=%s content-type=%r bytes=%d text_len=%d method=%s duration=%.3fs",
            u,
            str(status),
            content_type,
            len(html_buf),
            len(text),
            "trafilatura" if used_trafilatura else "fallback",
            duration,
        )

        out = {"url": u, "title": title, "text": text}
        return json.dumps(out, ensure_ascii=False, sort_keys=True)

    except (_error.HTTPError, _error.URLError, TimeoutError) as e:
        duration = time.monotonic() - start
        log.error("crawl_url_fetch: HTTP error after %.3fs: %s", duration, str(e))
        out = {"url": u, "title": "", "text": "", "error": str(e)}
        return json.dumps(out, ensure_ascii=False, sort_keys=True)
    except Exception as e:
        duration = time.monotonic() - start
        log.error("crawl_url_fetch: unexpected error after %.3fs: %s", duration, str(e))
        out = {"url": u, "title": "", "text": "", "error": str(e)}
        return json.dumps(out, ensure_ascii=False, sort_keys=True)


# --- Lightweight tool wrapper (no CrewAI dependency) --------------------------


class CrawlUrlTool(BaseTool):
    """
    Лёгкая обёртка инструмента; CrewAI‑совместимый BaseTool с fallback без зависимости.
    """

    name: str = "crawl_url"
    description: str = "Fetch a web page and return normalized JSON with 'title' and 'text'."

    # Crew tool args schema (used by CrewAI BaseTool)
    try:
        args_schema: object = CrawlArgs  # type: ignore
        _default_args_schema: object = CrawlArgs  # type: ignore
    except Exception:
        pass

    def _run(self, **kwargs: Any) -> str:
        log = get_logger("poster")
        try:
            data: Dict[str, Any] = dict(kwargs) if isinstance(kwargs, dict) else {}
            url = data.get("url", None)
            if not isinstance(url, str) or not url.strip():
                return json.dumps({"url": str(url), "title": "", "text": "", "error": "invalid url"}, ensure_ascii=False, sort_keys=True)

            timeout_val = data.get("timeout", None)
            max_bytes_val = data.get("max_bytes", None)
            max_chars_val = data.get("max_chars", None)

            # Coerce timeout
            t: Optional[float] = None
            if timeout_val is not None:
                try:
                    t = float(timeout_val)
                except Exception:
                    return json.dumps({"url": url, "title": "", "text": "", "error": "invalid timeout"}, ensure_ascii=False, sort_keys=True)

            # Coerce ints
            mb: Optional[int] = None
            if isinstance(max_bytes_val, int) and max_bytes_val > 0:
                mb = int(max_bytes_val)
            mc: Optional[int] = None
            if isinstance(max_chars_val, int) and max_chars_val > 0:
                mc = int(max_chars_val)

            return crawl_url_fetch(
                url=url.strip(),
                timeout=t if t is not None else 10.0,
                max_bytes=mb,
                max_chars=mc,
            )
        except Exception as e:
            log.error("crawl_url._run: unexpected error: %s", str(e))
            return json.dumps({"url": "", "title": "", "text": "", "error": str(e)}, ensure_ascii=False, sort_keys=True)

    # Backward compatibility with previous run(input_json) API
    def run(self, input_json: Union[str, Dict[str, Any]]) -> str:
        log = get_logger("poster")

        # Decode input
        data: Dict[str, Any]
        if isinstance(input_json, str):
            try:
                data = json.loads(input_json)
            except Exception:
                log.warning("crawl_url.run: invalid JSON input")
                return "crawl_url: invalid input (expected JSON or dict)"
        elif isinstance(input_json, dict):
            data = input_json
        else:
            log.warning("crawl_url.run: input must be JSON string or dict, got %r", type(input_json).__name__)
            return "crawl_url: invalid input (expected JSON or dict)"

        # Required 'url'
        url = data.get("url", None)
        if url is None:
            # Old CrewAI bug compatibility: dict-as-string in first key
            try:
                first_key = next(iter(data))
                if isinstance(first_key, str) and first_key.strip().startswith("{"):
                    nested_data = json.loads(first_key)
                    url = nested_data.get("url", None)
            except Exception:
                pass
        if not isinstance(url, str) or not url.strip():
            log.warning("crawl_url.run: 'url' is required and must be a string")
            return "crawl_url: 'url' is required and must be a string"

        # Optional timeout
        timeout_val = data.get("timeout", None)
        if timeout_val is not None:
            try:
                t = float(timeout_val)
                if t <= 0:
                    raise ValueError("timeout must be > 0")
            except Exception:
                log.warning("crawl_url.run: 'timeout' must be a positive number")
                return "crawl_url: 'timeout' must be a positive number"

        # Optional max_bytes
        max_bytes_val = data.get("max_bytes", None)
        if max_bytes_val is not None:
            if not isinstance(max_bytes_val, int) or max_bytes_val <= 0:
                log.warning("crawl_url.run: 'max_bytes' must be a positive integer")
                return "crawl_url: 'max_bytes' must be a positive integer"

        # Optional max_chars
        max_chars_val = data.get("max_chars", None)
        if max_chars_val is not None:
            if not isinstance(max_chars_val, int) or max_chars_val <= 0:
                log.warning("crawl_url.run: 'max_chars' must be a positive integer")
                return "crawl_url: 'max_chars' must be a positive integer"

        # Delegate to pure function
        return crawl_url_fetch(
            url=url.strip(),
            timeout=float(timeout_val) if timeout_val is not None else 10.0,
            max_bytes=int(max_bytes_val) if isinstance(max_bytes_val, int) else None,
            max_chars=int(max_chars_val) if isinstance(max_chars_val, int) else None,
        )


__all__ = ["crawl_url_fetch", "CrawlUrlTool"]