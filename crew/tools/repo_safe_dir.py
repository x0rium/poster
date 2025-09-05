"""
crew.tools.repo_safe_dir
- Safe directory listing function and lightweight tool wrapper.
- No side effects on import; all I/O inside functions.
"""

from __future__ import annotations

import os
import json
from pathlib import Path, PurePosixPath
from typing import Iterable, List, Optional, Sequence, Tuple, Union

from crew.config.settings import get_logger
from crew.config.constants import EXCLUDE_DIRS, DEFAULT_INCLUDE_GLOBS, PRIORITY_PATTERNS, LIMITS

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
        class ListDirArgs(BaseModel):  # type: ignore
            path: str
            pattern: Optional[str] = None
            include_globs: Optional[List[str]] = None
            max_files: Optional[int] = None
            max_depth: Optional[int] = None
            model_config = ConfigDict(extra="allow")
    except Exception:
        class ListDirArgs(BaseModel):  # type: ignore
            path: str
            pattern: Optional[str] = None
            include_globs: Optional[List[str]] = None
            max_files: Optional[int] = None
            max_depth: Optional[int] = None
            class Config:
                extra = "allow"
except Exception:
    ListDirArgs = object  # type: ignore


def _norm_pattern(pattern: Optional[str]) -> str:
    """
    Normalize the incoming pattern. Treat None or '' the same as '**/*'.
    Also normalize '*' and '**' to '**/*' for intuitive recursive matching.
    """
    if pattern is None:
        return "**/*"
    s = str(pattern).strip()
    if s in {"", "*", "**"}:
        return "**/*"
    return s


def _posix_rel(root: Path, abs_path: Union[str, Path]) -> str:
    rel = os.path.relpath(str(abs_path), str(root))
    return Path(rel).as_posix()


def _matches_any(rel_posix: str, patterns: Sequence[str]) -> bool:
    p = PurePosixPath(rel_posix)
    for pat in patterns:
        try:
            if p.match(pat):
                return True
        except Exception:
            # Ignore invalid patterns
            continue
    return False


def _priority_index(rel_posix: str, patterns: Sequence[str]) -> int:
    """
    Return the first matched index in patterns; if none matched, return len(patterns).
    """
    p = PurePosixPath(rel_posix)
    for idx, pat in enumerate(patterns):
        try:
            if p.match(pat):
                return idx
        except Exception:
            continue
    return len(patterns)


def safe_list_directory(
    root: Union[str, Path],
    pattern: Optional[str] = "**/*",
    include_globs: Optional[List[str]] = None,
    exclude_dirs: Optional[Iterable[str]] = None,
    max_files: Optional[int] = None,
    max_depth: Optional[int] = None,
    priority_patterns: Optional[List[str]] = None,
) -> str:
    """
    Safely list files under root with filtering and deterministic prioritization.

    Parameters:
      - root: absolute path to scan root.
      - pattern: glob pattern for files; '', None, '*', '**' are treated as '**/*'.
      - include_globs: additional include patterns for highlighting/prioritization;
        if None, uses DEFAULT_INCLUDE_GLOBS.
      - exclude_dirs: directory names to exclude anywhere in path; defaults to EXCLUDE_DIRS.
      - max_files: cap number of returned files after sorting; defaults to LIMITS['MAX_FILES_DIR'].
      - max_depth: maximum directory depth relative to root; defaults to LIMITS['MAX_DEPTH'].
      - priority_patterns: order-sensitive patterns for top priority; defaults to PRIORITY_PATTERNS.

    Returns:
      Text block:
        Root: <abs path>
        Count: <N>
        File paths:
         - relative/path
    """
    log = get_logger("poster")

    try:
        root_path = Path(root).resolve()
    except Exception:
        log.warning("list_dir_safe: invalid 'root' value: %r", root)
        return "Root: {0}\nCount: 0\nFile paths:\n".format(str(root))

    if not root_path.exists() or not root_path.is_dir():
        log.warning("list_dir_safe: path does not exist or not a directory: %s", str(root_path))
        return "Root: {0}\nCount: 0\nFile paths:\n".format(str(root_path))

    # Defaults
    pat = _norm_pattern(pattern)
    includes = DEFAULT_INCLUDE_GLOBS if include_globs is None else list(include_globs)
    excl_names = set(EXCLUDE_DIRS if exclude_dirs is None else set(exclude_dirs))
    cap = LIMITS.get("MAX_FILES_DIR", 1500) if max_files is None else int(max_files)
    depth_cap = LIMITS.get("MAX_DEPTH", 12) if max_depth is None else int(max_depth)
    prio = PRIORITY_PATTERNS if priority_patterns is None else list(priority_patterns)

    if cap <= 0:
        log.warning("list_dir_safe: non-positive max_files=%r &#45;> returning empty result", cap)
        return "Root: {0}\nCount: 0\nFile paths:\n".format(str(root_path))

    log.debug("list_dir_safe: root=%s pattern=%s max_files=%d max_depth=%d", str(root_path), pat, cap, depth_cap)

    files: List[str] = []

    try:
        for dirpath, dirnames, filenames in os.walk(str(root_path), topdown=True, followlinks=False):
            rel_dir = os.path.relpath(dirpath, str(root_path))
            parts = [] if rel_dir == "." else rel_dir.split(os.sep)

            # Depth guard: do not descend deeper than depth_cap
            if len(parts) >= int(depth_cap):
                dirnames[:] = []

            # Exclude directories: hidden (start with '.') and explicit excluded names
            dirnames[:] = [
                d for d in dirnames
                if (d not in excl_names) and (not d.startswith("."))
            ]

            for fname in filenames:
                if fname.startswith("."):
                    continue
                abs_path = os.path.join(dirpath, fname)
                rel = os.path.relpath(abs_path, str(root_path))
                # Skip if any path segment is excluded
                rel_parts = rel.split(os.sep)
                if any(seg in excl_names or seg.startswith(".") for seg in rel_parts):
                    continue
                rel_posix = Path(rel).as_posix()
                files.append(rel_posix)
    except Exception as e:
        log.error("list_dir_safe: error during walk: %s", str(e))
        return "Root: {0}\nCount: 0\nFile paths:\n".format(str(root_path))

    # Filter by main pattern
    try:
        filtered = [f for f in files if PurePosixPath(f).match(pat)]
    except Exception:
        # If pattern invalid, fall back to unfiltered
        log.warning("list_dir_safe: invalid pattern=%r; using '**/*'", pat)
        filtered = [f for f in files if PurePosixPath(f).match("**/*")]

    # Deterministic prioritization and sorting
    def sort_key(rel: str) -> Tuple[int, int, str]:
        idx = _priority_index(rel, prio)
        inc = 0 if (includes and _matches_any(rel, includes)) else 1
        return (idx, inc, rel)

    filtered.sort(key=sort_key)

    # Apply cap
    limited = filtered[:cap]

    lines = [f"Root: {str(root_path)}", f"Count: {len(limited)}", "File paths:"]
    for rel in limited:
        lines.append(f" - {rel}")
    result = "\n".join(lines)

    log.debug("list_dir_safe: collected=%d after_filter=%d returned=%d", len(files), len(filtered), len(limited))
    return result


class ListDirSafeTool(BaseTool):
    """
    Lightweight tool wrapper; does not require CrewAI to be installed.
    """
    name: str = "list_dir_safe"
    description: str = (
        "Safely lists files under a repository root. Returns TEXT block with Root, Count and 'File paths:' lines."
    )

    # Crew tool args schema (used by CrewAI BaseTool)
    try:
        args_schema: object = ListDirArgs  # type: ignore
        _default_args_schema: object = ListDirArgs  # type: ignore
    except Exception:
        pass

    def _run(self, **kwargs: any) -> str:
        log = get_logger("poster")
        try:
            data = dict(kwargs) if isinstance(kwargs, dict) else {}
            path = data.get("path")
            if not isinstance(path, str):
                return "Root: \nCount: 0\nFile paths:\n"
            pattern = data.get("pattern")
            include_globs = data.get("include_globs")
            max_files = data.get("max_files")
            max_depth = data.get("max_depth")
            if include_globs is not None and not isinstance(include_globs, list):
                include_globs = None
            return safe_list_directory(
                root=path,
                pattern=pattern if (pattern is None or isinstance(pattern, str)) else str(pattern),
                include_globs=include_globs,
                exclude_dirs=None,
                max_files=int(max_files) if max_files is not None else None,
                max_depth=int(max_depth) if max_depth is not None else None,
                priority_patterns=None,
            )
        except Exception as e:
            log.error("list_dir_safe._run: unexpected error: %s", str(e))
            return "Root: {0}\nCount: 0\nFile paths:\n".format(str(kwargs.get("path")))

    def run(self, **kwargs: any) -> str:
        """
        Accepts keyword arguments:
          - path: absolute string path to scan root (required)
          - pattern: optional string glob; '', '*', '**', '**/*' treated as '**/*'
          - include_globs: optional list[str]
          - max_files: optional int
          - max_depth: optional int
        Returns a formatted string as from safe_list_directory().
        """
        log = get_logger("poster")
        log.debug("list_dir_safe.run: received kwargs: %r", kwargs)

        data = kwargs

        if "path" not in data:
            # Handle cases where args are nested in a single dict argument
            if len(data) == 1:
                nested_val = next(iter(data.values()))
                if isinstance(nested_val, dict) and "path" in nested_val:
                    data = nested_val

        if "path" not in data:
            from crew.config.settings import get_project_dir
            data["path"] = str(get_project_dir())
            log.warning(
                "list_dir_safe.run: 'path' is missing, falling back to PROJECT_DIR=%s. Received kwargs: %r",
                data["path"],
                kwargs,
            )

        path = data.get("path")
        if not isinstance(path, str):
            log.warning("list_dir_safe.run: 'path' must be a string")
            return "Root: \nCount: 0\nFile paths:\n"

        pattern = data.get("pattern")
        include_globs = data.get("include_globs")
        max_files = data.get("max_files")
        max_depth = data.get("max_depth")

        # Validate optional types lightly
        if include_globs is not None and not isinstance(include_globs, list):
            log.warning("list_dir_safe.run: 'include_globs' must be a list of strings")
            include_globs = None

        try:
            result = safe_list_directory(
                root=path,
                pattern=pattern if (pattern is None or isinstance(pattern, str)) else str(pattern),
                include_globs=include_globs,
                exclude_dirs=None,
                max_files=int(max_files) if max_files is not None else None,
                max_depth=int(max_depth) if max_depth is not None else None,
                priority_patterns=None,
            )
            return result
        except Exception as e:
            log.error("list_dir_safe.run: unexpected error: %s", str(e))
            return f"Root: {path}\nCount: 0\nFile paths:\n"