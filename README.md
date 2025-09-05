# Poster — AI content crew on top of CrewAI + OpenRouter

Create a small multi‑agent “content crew” that scans a codebase and ships platform‑ready posts (RU for Telegram/LinkedIn, EN for X/Twitter), with optional image generation via OpenRouter. Designed to feel **non‑AI/organic** in tone.

Now implemented as a modular pipeline without a monolith.

> Built with [CrewAI](https://github.com/joaomdmoura/crewai), a custom OpenRouter‑compatible LLM wrapper, and safe repo tools for scanning local projects.

---

## ✨ What it does

* Scans your project repository (README, docs, src) **safely** (excludes `.venv`, caches, build outputs).
* Extracts facts (mission, features, constraints, audience, links, roadmap, metrics).
* Plans a 2–3 week cross‑platform calendar: **LinkedIn (RU)**, **Telegram (RU)**, **X/Twitter (EN)**.
* Writes platform‑appropriate copy (tone = human, concrete, no clichés).
* (Optional) Generates visual briefs and calls an image model via OpenRouter.

## 🧩 Architecture

```mermaid
flowchart TD
  A[Repo on disk] -->|Safe list| B(List files tool)
  B -->|Safe read| C(Read file tool)
  C --> D[Codebase Analyst]
  D --> E[Content Strategist]
  E --> F[RU Copywriter]
  E --> G[EN Copywriter]
  F & G --> H[Editor & Fact‑checker]
  E --> I[Art Director]
  I --> J[(OpenRouter image model)]
  D -->|serper_search / crawl_url| K[(Web)]
```

* Custom LLM: [python.OpenRouterLLM](crew/llm/openrouter_llm.py:54)
* Client wrappers: [python.chat()](crew/llm/openai_client.py:155), [python.generate_image()](crew/llm/openai_client.py:264)
* Safe tools: [python.ListDirSafeTool](crew/tools/repo_safe_dir.py:177), [python.ReadFileSafeTool](crew/tools/repo_safe_file.py:107), [python.SerperSearchTool](crew/tools/serper_search.py:163), [python.CrawlUrlTool](crew/tools/crawl_url.py:400)
* Agents: [python.make_agent()](crew/agents/analyst.py:78) … (analogous for strategist, ru_copy, en_copy, editor, art)
* Tasks: [python.make_task()](crew/tasks/scan.py:60) … and post-save: [python.postprocess_save()](crew/tasks/ru_posts.py:207), [python.postprocess_save()](crew/tasks/en_posts.py:216), [python.postprocess_save()](crew/tasks/edit.py:270)
* Entry point: [python.main()](main.py:436) → build ([python.build_llm()](main.py:85), [python.build_tools()](main.py:144), [python.build_agents()](main.py:165), [python.build_tasks()](main.py:227)) → [python.run_crew()](main.py:271) → [python.save_outputs()](main.py:363)

## 📦 Requirements

* Python **3.10+** (tested on 3.11)
* A reachable OpenRouter/LiteLLM‑compatible **Chat Completions** endpoint
* (Optional) Serper API key for Google‑like search

Install deps:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## ⚙️ Configuration (.env)

Create `.env` in the project root:

```dotenv
# OpenRouter API Configuration
OPENROUTER_API_KEY=sk-...
OPENROUTER_BASE=http://litellm.catalysto.ru:4000/v1

# Use full prefixed model ids
OPENROUTER_MODEL=openrouter/google/gemini-2.5-flash
OPENROUTER_MODEL_ANALYTICS=openrouter/google/gemini-2.5-pro
OPENROUTER_MODEL_IMAGE=openrouter/google/gemini-2.5-flash-image-preview

# Serper (optional)
SERPER_API_KEY=serper_xxx

# Repo to scan (can also pass via --project)
PROJECT_DIR=/absolute/path/to/your/repo

# Helpful for libs that implicitly look for OpenAI vars
OPENAI_API_KEY=${OPENROUTER_API_KEY}
OPENAI_API_BASE=${OPENROUTER_BASE}

# Optional attribution headers for OpenRouter dashboards
OPENROUTER_HTTP_REFERER=https://your-site-or-gh-page
OPENROUTER_X_TITLE=Poster Crew
```

> **Important**: many proxies expect **OpenAI‑compatible** vars; mirroring `OPENROUTER_*` → `OPENAI_*` prevents “AuthenticationError: OPENAI\_API\_KEY must be set”.

Config getters used by the code:
- [python.get_openrouter_api_key()](crew/config/settings.py:146)
- [python.get_openrouter_base()](crew/config/settings.py:150)
- [python.get_openrouter_model()](crew/config/settings.py:154)
- [python.get_openrouter_model_image()](crew/config/settings.py:162)
## 🚀 Quick start

```bash
# Activate env first
source .venv/bin/activate

# Run the pipeline against your repo
python main.py --project /abs/path/to/your/repo
```

The script will:

1. list/scan files safely; 2) build a JSON fact sheet; 3) generate a posting plan; 4) write RU/EN posts; 5) optional images.

## 🧠 Agents & Tasks

* **Codebase Analyst** — lists & reads files via safe tools; extracts facts (mission, features, metrics, constraints, audience, links, roadmap). Uses `serper_search`/`crawl_url` if needed.
* **Content Strategist** — builds a 2–3‑week schedule across LinkedIn/Telegram/X.
* **RU Copywriter** — writes LinkedIn/Telegram posts in Russian (natural, concrete).
* **EN Copywriter** — writes concise EN threads for X.
* **Editor & Fact‑checker** — consistency, tone, platform limits.
* **Art Director** — brief + optional image generation through OpenRouter.

## 🛡️ Safe repo tools

Custom tools prevent runaway scans and provide deterministic output.

Python usage example:

```python
from crew.tools.repo_safe_dir import ListDirSafeTool  # [python.from ... import ...](crew/tools/repo_safe_dir.py:1)
print(ListDirSafeTool().run({"path": ".", "pattern": "**/*", "max_files": 10}))
```

Notes:
- Tool names are snake_case: list_dir_safe, read_file_safe.
- pattern supports "**/*".
- Limits and sorting are deterministic; heavy/secret folders are excluded by default.

## 🧰 Integrations

### OpenRouter‑compatible LLM

* Keeps exact model id (`openrouter/...`) to avoid proxy fallbacks.
* Supports **tool calling** and (optionally) **structured outputs**.
* Accepts `tool_choice` (e.g., `"any"`/`"auto"` or force a specific function for the first call) and `parallel_tool_calls`.

### Serper

```python
{ "query": "your keywords", "num": 5, "gl": "us", "hl": "en" }
```

Returns top organic results; good for quick fact enrichment.

### Crawler

Fetches a page and extracts readable text with `trafilatura` (plus a best‑effort `<title>`).

## 🧱 Structured outputs (optional)

We use JSON Schema for the **content plan** (and can add more). Set on an agent by passing `response_format={ "type": "json_schema", ... }` into `OpenRouterLLM`. For the scanning step we leave it **off** to ensure the agent actually calls tools before producing JSON.

## 🖼️ Images (optional)

Generation is abstracted via [python.generate_image()](crew/llm/openai_client.py:264) and integrated through [python.ImageGenerateTool](crew/tools/image_gen.py:18). Markdown image links are formed as "./images/slug_i.png" by the writer.

### Testing Image Generation

Test the image generation tool separately from agents:

```bash
# Test with actual API calls (fallback mode if API returns empty data)
python test_image_tool.py

# Test with realistic mock images (generates actual PNGs)
python test_realistic_images.py
```

The image tool supports:
- **Graceful fallback** — Returns text description if API fails
- **Multiple formats** — Base64 data URLs, direct base64, binary data  
- **Safe file handling** — Automatic directory creation, timestamped filenames
- **CrewAI integration** — Compatible with CrewAI BaseTool interface

## 🧪 CLI examples

```bash
# Minimal run, repo via env
PROJECT_DIR=$PWD python main.py

# Explicit repo path
python main.py --project /Users/you/dev/my-project

# Dry-run (no Crew kickoff, no file writes)
PROJECT_DIR=$PWD python main.py --dry-run

# Mock LLM + limit number of posts
PROJECT_DIR=$PWD python main.py --mock --max-posts 2

# Test image generation separately
python test_image_tool.py
python test_realistic_images.py

# Run full test suite
python -m pytest tests/
```

## 🐞 Troubleshooting

- response_format 400/422 → fallback: implemented in adapter retry inside [python.OpenRouterLLM.call()](crew/llm/openrouter_llm.py:131) (retries without strict schema).
- BadRequestError: gpt-4o-mini / no healthy deployments → do not pass `model=` into Agent; pass `llm=OpenRouterLLM(...)` with a full id like `openrouter/google/gemini-2.5-flash`.
- AuthenticationError: OPENAI_API_KEY must be set → mirror `OPENROUTER_*` → `OPENAI_*`.
- "no healthy deployments for google/gemini-2.5-flash" → use prefixed model id `openrouter/google/gemini-2.5-flash`.
- TypeError: call() got unexpected keyword argument 'from_task' → ensure your LLM `call(...)` accepts `**kwargs`.
- Agent ignores tools / returns empty JSON:
  * Don't enforce structured outputs on the scanning step.
  * Set `tool_choice="any"` or force the first tool (directory list).
  * Verify the directory tool returns actual files (`Count: N`).
- Repo scan includes .venv → use safe tools (excludes lists) instead of raw reads.

## 📤 Output spec

- Text posts (Markdown):
  - Path: out/
  - File name: yyyy-mm-dd_platform_lang_slug.md (final edit uses suffix _final.md)
- Images:
  - Path: out/images/
  - File name: slug_i.png (png by default)
  - Markdown links: ./images/slug_i.png
- Writer: [python.write_post_markdown()](crew/utils/output_writer.py:117), [python.write_image_file()](crew/utils/output_writer.py:214)

## 🗂️ Project structure (suggested)

```
poster/
  main.py                # entry point (CLI, assembly, kickoff, save)
  crew/
    config/
    llm/
    tools/
    agents/
    tasks/
    utils/
  out/                   # generated outputs (texts, images/)
  requirements.txt
  README.md
  ROAD.md
  GEMINI.md              # model notes (optional)
  tests/
```

## 🔄 What’s changed / Migration note

- Monolith removed; the entire pipeline is assembled from modules. See [python.main()](main.py:436).

## 🔧 Extending

* Add new tools (e.g., GitHub Issues/PR fetch, vector search over docs).
* New platforms (Habr, Dev.to) with their own tone/limits.
* More schemas (e.g., per‑platform post JSON with length checks).
* Better image pipelines (brand colors, templates, overlays).

## 🤝 Contributing

PRs welcome. Please keep examples reproducible and guard tools from scanning heavy/secret folders.

## 📜 License

MIT (or your choice) — update as needed.
