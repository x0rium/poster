# ROADMAP: Рефакторинг Crew Prototype

Контекст и цели
- Разбить монолитный файл на модули по ответственности.
- Повысить читаемость и сопровождаемость, не меняя текущее поведение.
- Починить генерацию изображений.
- Сохранять тексты постов в out/ как .md, изображения — в out/images/.

Предпосылки и договорённости
- Строгий JSON (structured outputs) выключен.
- Генерация изображений временно нестабильна — починка включена в план.
- HTTPS не требуется: все запросы идут через локальный LiteLLM-прокси.
- Стабильность/совместимость важнее новых функций.

Предлагаемая структура каталогов
- Конфиг и entrypoint:
  - main.py — точка входа: парсинг CLI, создание Crew, kickoff.
  - crew/config/settings.py — env/CLI-конфиг (PROJECT_DIR, OUT_DIR=out, IMAGES_DIR=out/images, лимиты).
  - crew/config/constants.py — EXCLUDE_DIRS, дефолтные globs/лимиты.
- LLM-адаптеры и клиенты:
  - crew/llm/openrouter_llm.py — перенос OpenRouterLLM и методов call(), _handle_function_calls(), _post(), get_context_window_size().
  - crew/llm/openai_client.py — перенос chat(); заглушка generate_image (временная).
- Инструменты (tools):
  - crew/tools/serper_search.py — SerperSearchTool (name: serper_search).
  - crew/tools/crawl_url.py — CrawlUrlTool (name: crawl_url).
  - crew/tools/repo_safe_dir.py — SafeDirectoryReadTool (name: list_dir_safe), фикс нормализации pattern="**/*".
  - crew/tools/repo_safe_file.py — SafeFileReadTool (name: read_file_safe), снижение лимитов и сортировка.
- Схемы/форматы (как документация/для тестов):
  - crew/schemas/scan.py — scan_schema.
  - crew/schemas/plan.py — plan_schema.
- Агенты и задачи:
  - crew/agents/{analyst,strategist,ru_copy,en_copy,editor,art}.py
  - crew/tasks/{scan,plan,ru_posts,en_posts,edit,art}.py
- Утилиты и тесты:
  - crew/utils/output_writer.py — сохранение .md и изображений.
  - tests/{test_tools_repo,test_llm_adapter,test_tasks_flow,test_output_writer}.py

Спецификация сохранения результатов
- Тексты постов (Markdown):
  - Путь: out/
  - Имя файла: yyyy-mm-dd_platform_lang_slug.md
  - Примеры: 2025-09-04_linkedin_ru_intro.md, 2025-09-04_x_en_release.md
- Изображения:
  - Путь: out/images/
  - Имя файла: slug_i.png (png по умолчанию)
  - Ссылки в Markdown: ./images/slug_i.png

Этап 0 — Техническая база (день 1)
- Создать директории и каркас модулей.
- Единый логгер (INFO/DEBUG).
- Guard: не отправлять Authorization, если ключ пустой.

Этап 1 — Инструменты и стабильность (дни 2–4)
- Переименовать tool.name в snake_case (list_dir_safe, read_file_safe).
- Исправить нормализацию шаблона: разрешить pattern="**/*".
- Лимиты и детерминированный вывод:
  - read_file_safe: max_bytes ~ 200–300 KB.
  - list_dir_safe: max_files ~ 1000–1500; сортировать и приоритезировать (README*, requirements*, package*.json, src/**, docs/**).
- Строгий JSON оставляем выключенным.

Этап 2 — Сохранение результатов в out/ (дни 5–6)
- Реализовать crew/utils/output_writer.py: save_post_md(), save_image().
- Интегрировать запись .md в задачи ru_posts/en_posts; финальную редакцию — опционально с суффиксом _final.md.

Этап 3 — Генерация изображений (дни 7–9)
- Перепроверить модель/эндпоинт LiteLLM для text-to-image.
- Реализовать tool generate_image (BaseTool) с fallback на текстовый brief при ошибке.
- Сохранять base64 → .png в out/images/ и подставлять относительные ссылки в .md.

Этап 4 — Тесты и smoke (дни 10–11)
- tests/test_tools_repo.py: list_dir_safe/read_file_safe (лимиты, pattern="**/*", исключения).
- tests/test_output_writer.py: валидация путей, кодировки и форматов.
- tests/test_tasks_flow.py: smoke пайплайна scan→plan→ru/en→edit с mock LLM; art — опционально с mock.

Этап 5 — Документация (день 12)
- Обновить README (запуск, env, пути вывода, ограничения).
- Зафиксировать статусы по этапам в ROAD.md; добавить FAQ и Known Issues при необходимости.

Acceptance criteria
- Разделение на модули без циклических импортов; текущее поведение сохранено.
- Посты сохраняются в out/ как .md; изображения — в out/images/; ссылки в .md валидны.
- list_dir_safe корректно обрабатывает pattern="**/*"; имена tools валидны для API.
- Генерация изображений: при доступности модели — файлы создаются; при недоступности — текстовый brief и понятный лог.
- Smoke-тест пайплайна проходит на mock-ответах.

Бэклог (после рефакторинга)
- Кеширование результатов scan_task.
- Расширение форматов изображений (WEBP/JPEG), параметры размера/стиля.
- Пост-валидация JSON по схемам (без строгого response_format).

Статус на сегодня
- Монолит удалён.
- Точка входа — [main.py](main.py).
- Smoke на mock пройден.
- Выходы пишутся в out/ (Markdown, изображения — в out/images/).

Прогресс-трекер (чек-лист)
- [x] Этап 0 — Техническая база
- [x] Этап 1 — Инструменты и стабильность
- [x] Этап 2 — Сохранение результатов
- [ ] Этап 3 — Генерация изображений
- [ ] Этап 4 — Тесты и smoke — smoke на mock выполнен; unit‑тесты tools/writer в плане
- [x] Этап 5 — Документация — README/ROAD обновлены