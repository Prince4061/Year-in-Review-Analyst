# YearLens

**See your year clearly.**

A GenAI-powered Flask app that turns a year of scattered notes, logs, CSVs, JSON exports, and retrospectives into honest, evidence-backed reflection.

It covers the full warm-up challenge workflow:

- Multi-format ingestion (`.csv`, `.txt`, `.md`, `.json`, or pasted notes) with server-side validation.
- Evidence-backed Patterns, Turning Points, Blind Spots, and explicit Thin Evidence areas.
- Interactive Q&A plus **Challenge / Reshape** pushback on any insight.
- A realistic Next-Year Action Plan with Q1–Q4 milestones.
- A shareable Markdown story generated only from backend-filtered public data.

## Architecture

The orchestrator is deterministic Python routing. Each specialist role still uses a real GenAI call with a validated Pydantic response schema:

```text
Flask API
  ├─ evidence-analyst   → one structured GenAI call
  ├─ challenge-coach    → one structured GenAI call
  └─ plan-story-writer  → plan call + public-only story call (run in parallel)
```

This is a deliberate efficiency improvement over the first version, which used LangChain DeepAgents to route each request through an additional LLM tool-selection round-trip. The specialist boundaries and outputs are unchanged, but every request now uses one fewer model call (two fewer for export), imports fewer dependencies, and keeps prompts compact and bounded. See `services/ai_engine.py` for the implementation.

The shareable story has a hard backend privacy boundary: private records are removed first, and any insight that is marked private or cites a private record ID is removed before the story prompt is built. If nothing is shareable, the app returns an honest fallback instead of calling the model.

## Interface

The deployed UI is a chat-first workspace:

- **Left data panel** — upload/paste/sample ingestion, record counts, and per-record privacy controls.
- **Assistant timeline** — one scrollable conversation containing the analysis message (summary, thin-evidence warnings, insight cards), chat bubbles, and the plan/story message.
- **Fixed composer** — status/live region, quick prompts, analyze/export actions, and the chat input stay visible without page-level scrolling on desktop.
- On narrow screens the data panel stacks above the conversation; on desktop both panels manage their own scroll regions.

## Project Structure

```text
├── app.py                       # Flask app factory, API routes, security headers
├── services/
│   ├── parser.py                # Ingestion, normalization, prompt budgets, privacy filters
│   └── ai_engine.py             # Specialists, schemas, structured GenAI calls, orchestration
├── templates/
│   └── index.html               # Semantic, accessible single-page UI
├── static/
│   ├── app.js                   # Event wiring and application entry point
│   ├── js/
│   │   ├── core.js              # Shared state, API helper, status and session storage
│   │   └── render.js            # XSS-safe records, analysis, chat and export rendering
│   ├── styles.css               # Locally compiled Tailwind CSS (no CDN)
│   └── favicon.svg
├── assets/tailwind.css          # Source for the compiled stylesheet
├── tests/                       # 90 pytest tests (parser, engine, API, security, markup)
├── sample_data/
├── requirements.txt
├── requirements-dev.txt         # runtime requirements + Ruff
├── pyproject.toml               # Ruff and pytest settings
├── .github/workflows/ci.yml     # lint + tests on pushes and pull requests
├── render.yaml
└── Procfile
```

## Quick Start

1. **Install dependencies**
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\activate
   # macOS/Linux: source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. **Configure environment variables**
   ```bash
   copy .env.example .env    # macOS/Linux: cp .env.example .env
   ```
   Set `OPENAI_API_KEY` in `.env`. Keep `FLASK_DEBUG=false` unless you are actively debugging locally.
3. **Run the app**
   ```bash
   python app.py
   ```
   Open <http://127.0.0.1:5000>. Click **Load Sample Year Data** for a complete demo, then run the four steps in order.

## Tests and Checks

```bash
python -m pytest -q
python -m ruff check app.py services tests
```

The suite mocks the GenAI boundary, so it is fast and does not spend API credits. It covers parser edge cases, privacy filtering, prompt budgets, specialist call counts, parallel export, structured-output error handling, API validation, upload limits, security headers, CSP, and accessible markup.

The same checks run in GitHub Actions via `.github/workflows/ci.yml`.

A live browser smoke test was also run against the local server for the full flow: sample load, analysis, chat, plan/story export, private-data exclusion, copy/download, keyboard focus retention, and axe accessibility checks.

## Security and Privacy

- API key comes only from the environment; `.env` is git-ignored.
- 2MB request cap, 20-file cap, 600-record cap, and 2000-character chat-question cap.
- Strict file-extension whitelist; uploaded files are parsed in memory and never written to disk.
- Uploaded content is treated as untrusted data in prompts, with an explicit prompt-injection boundary.
- Unexpected server errors return generic messages; exception details stay in server logs.
- `FLASK_DEBUG` defaults to off.
- Strict CSP, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, and cross-origin isolation headers are set centrally.
- API responses containing personal data use `Cache-Control: no-store`.
- Frontend rendering uses `createElement` + `textContent`; there is no raw HTML insertion from model output.
- Evidence grounding uses format-tolerant alphanumeric token matching (`REC-004`, `rec 004`, `REC_004` all match), so citation verification does not depend on brittle punctuation regexes.
- Records, insights, and chat history are preserved across a page refresh in tab-scoped `sessionStorage`; they are cleared when the tab closes or **Clear All** is used.
- There is no server-side database; only the browser tab holds the session snapshot. When you run analysis, chat, or export, the relevant text is sent to OpenAI for generation.

## Accessibility

- Skip link, semantic landmarks, logical heading order, and labelled form controls.
- `aria-live` status messages, an error alert role, section-level `aria-busy`, and a dedicated screen-reader announcer.
- Keyboard focus is kept on the control after toggling privacy, moved to result headings after async operations, and returned to the originating Challenge button when a challenge is cancelled.
- Reduced-motion support for spinners, transitions, and smooth scrolling.
- Visible focus outlines and generous control targets.
- Local CSS removes the former CDN dependency and allows the strict Content Security Policy.

## Efficiency

- One structured model call per specialist; plan and story calls overlap with `ThreadPoolExecutor`.
- Native `json_schema` structured output avoids the extra tool-call wrapper.
- Reusable `ChatOpenAI` clients per model/temperature.
- Compact JSON in prompts, targeted prompt sections, and hard budgets on records, insights, history, and questions.
- Privacy toggles update only the affected record row or insight card in the DOM instead of rebuilding the full list.
- Private-only exports skip the story call instead of asking the model to write from nothing.
- Local compiled CSS and static assets replace the runtime Tailwind CDN.
- Gunicorn uses a threaded worker so slow GenAI requests do not block every other browser request.

The Tailwind stylesheet is committed, so Node is **not** required to run the app. To rebuild it after changing UI classes:

```bash
npx tailwindcss@3.4.17 -c tailwind.config.js -i assets/tailwind.css -o static/styles.css --minify
```

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/` | Single-page UI |
| GET | `/api/health` | Health check |
| GET | `/api/sample` | Sample dataset |
| POST | `/api/parse` | Multipart upload / pasted notes → normalized records |
| POST | `/api/analyze` | Evidence-backed analysis |
| POST | `/api/chat` | Grounded Q&A or target-insight reshaping |
| POST | `/api/export` | Next-year plan + privacy-filtered shareable story |

## Deployment

`render.yaml` and `Procfile` run Gunicorn with one threaded worker. Set `OPENAI_API_KEY` in the hosting environment; `OPENAI_MODEL` defaults to `gpt-4o-mini`.
