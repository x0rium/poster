"""
crew.config.constants
- Константы и дефолтные параметры для инструментов/сканера.
- Без побочных эффектов при импорте.
"""

# Базовый список исключаемых директорий (взято из монолита + безопасные добавления)
# Источник: crew_prototype.EXCLUDE_DIRS
EXCLUDE_DIRS = {
    ".pytest_cache",
    "__pycache__",
    ".git",
    ".venv",
    "node_modules",
    "out",
    "out_m2",
    "out_m2_e2e",
}

# Дополнительно безопасные исключения
EXCLUDE_DIRS |= {
    ".github",
    ".idea",
    ".vscode",
    "dist",
    "build",
    "coverage",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".cache",
}

# Дефолтные включающие паттерны (расширяемые в рантайме при необходимости)
DEFAULT_INCLUDE_GLOBS = [
    "**/*.py", "**/*.md", "**/*.txt", "**/*.json", "**/*.yaml", "**/*.yml",
    "**/*.toml", "**/*.ini", "**/*.js", "**/*.ts", "**/*.tsx",
]

# Приоритетные паттерны: сначала пытаемся читать эти пути/файлы
PRIORITY_PATTERNS = [
    "README*", "readme*",
    "requirements*", "Pipfile*", "pyproject.toml",
    "package*.json",
    "docs/**", "doc/**",
    "src/**",
]

# Лимиты (применение будет на Этапе 1+)
LIMITS = {
    "MAX_FILES_DIR": 1500,     # будущая цель
    "MAX_DEPTH": 12,
    "MAX_BYTES_FILE": 300_000, # будущая цель
}