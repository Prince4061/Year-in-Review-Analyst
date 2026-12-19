# Product Requirements Document (PRD): Year-in-Review Analyst

## 1. Product Overview & Objective
**Year-in-Review Analyst** is a GenAI-powered web application that transforms an individual's or team's scattered annual data (journal notes, calendar exports, expense/activity CSVs, project logs, and retrospectives) into an honest, evidence-backed reflection.

Instead of generating generic summaries, the system uses a deterministic orchestrator with specialized GenAI roles to uncover patterns, turning points, and blind spots. Every insight must be tied to specific evidence, evidence gaps must be admitted plainly, users can interrogate or challenge conclusions, and findings convert into a realistic next-year plan plus a strictly privacy-filtered shareable story.

The project is built for the PromptWars **Year-in-Review Analyst** warm-up challenge.

---

## 2. Judging Criteria Alignment

| Impact Level | Parameter | Implementation |
| :--- | :--- | :--- |
| **High Impact** | **Problem Statement Alignment** | Multi-format ingestion, evidence-backed insights, thin-evidence admission, interactive Q&A/pushback, next-year plan, and backend-enforced privacy filtering for shareable stories. |
| **High Impact** | **Code Quality** | Clear separation between Flask routing, ingestion/privacy (`parser.py`), and GenAI orchestration (`ai_engine.py`). Typed service boundaries, Pydantic schemas, centralized error handling, and Ruff-clean Python. |
| **Medium Impact** | **Security** | API-key isolation, strict input and upload limits, file-extension whitelist, prompt-injection boundary, safe error messages, strict CSP and security headers, `no-store` API responses, and debug defaulting to off. |
| **Medium Impact** | **Efficiency** | Deterministic routing with one structured GenAI call per specialist, parallel plan/story calls, reusable model clients, a bounded TTL response cache, compact bounded prompts, in-place frontend privacy updates, local static assets, and a threaded Gunicorn worker. |
| **Low Impact** | **Testing** | 93 automated tests covering parser edge cases, privacy, prompt budgets, specialist call counts, response-cache reuse/TTL, parallel export, API validation, upload limits, security headers, accessible markup, and GitHub Actions CI. |
| **Low Impact** | **Accessibility** | Semantic landmarks, skip link, labelled controls, logical headings, live status regions, busy states, preserved keyboard focus, reduced-motion support, and visible focus outlines. |

---

## 3. Specialist Architecture

### Deterministic Orchestrator
`services/ai_engine.py` routes each operation to its specialist based on the API task. It verifies and filters inputs, applies prompt budgets, validates structured outputs, and enforces privacy. It does **not** spend an extra LLM call just to choose which tool to invoke.

### Specialists
* **`evidence-analyst`** — One structured GenAI call. Extracts Patterns, Turning Points, Blind Spots, and Thin Evidence areas with record-ID citations. The backend downgrades confidence when no known record ID is cited.
* **`challenge-coach`** — One structured GenAI call. Answers grounded Q&A and handles **Challenge / Reshape** pushback, returning a revised insight with the same ID.
* **`plan-story-writer`** — Two independent structured GenAI calls. The plan may use all insights. The story receives only backend-filtered public records and insights, and the two calls run in parallel. If nothing is public, the story call is skipped and an honest fallback is returned.

### Why the original LLM routing layer was removed
The first iteration wrapped every specialist in a LangChain DeepAgent orchestrator. That added a model round-trip for tool selection and another for the final answer, plus a large dependency tree. Since the task-to-specialist mapping is known deterministically, the orchestrator now routes in Python while each specialist continues to use a real GenAI call. This keeps role separation, reduces latency and token cost, and makes behavior easier to test.

---

## 4. End-to-End User Flow
1. **Ingest Data**: Upload `.csv`, `.txt`, `.md`, or `.json` files, paste raw notes, or click **Load Sample Year Data**.
2. **Set Privacy Boundaries**: Toggle **Private** on any record or insight.
3. **Analyze**: `evidence-analyst` displays Summary, Patterns, Turning Points, Blind Spots, Evidence Citations, Confidence Levels, and Thin Evidence Areas.
4. **Interrogate & Challenge**: Ask follow-up questions in chat or choose **Challenge / Reshape** on any insight; `challenge-coach` answers or updates the insight.
5. **Export**: Backend strips all private records and private-citing insights before `plan-story-writer` generates the story. The user receives a Q1–Q4 plan and a copyable/downloadable story.

---

## 5. Functional Requirements

### FR-1: Multi-Format Ingestion & Sample Dataset
* Parse `.csv`, `.txt`, `.md`, `.json`, and pasted text into normalized records (`id`, `source`, `content`, `private`).
* Ensure IDs are unique across uploads so citations and privacy checks stay unambiguous.
* Include a one-click sample dataset with journal notes, activity/expense logs, intentional thin-evidence gaps, and sensitive entries.

### FR-2: Backend-Enforced Privacy Controls
* Users can mark any record or insight as **Private**.
* Before building the shareable story prompt, the backend removes every private record and every insight marked private or citing a private record ID.
* The UI displays a confirmation badge with excluded item counts and public data counts.
* If nothing is shareable, no story model call is made and the UI reports that honestly.

### FR-3: Evidence-Backed Insights & Thin-Evidence Admission
* Each insight includes `category`, `title`, `finding`, `evidence[]`, `confidence`, and `evidence_note` with a thin-evidence admission when applicable.
* Zero fabrication: the system prompt forbids inventing facts/months, and an insight without a recognized record citation is downgraded to Thin confidence.

### FR-4: Interactive Q&A & Challenge/Reshape
* Chat interface for questions grounded in uploaded records.
* A Challenge / Reshape action lets users push back and receive a revised structured insight with the same ID.

### FR-5: Actionable Next-Year Plan & Shareable Story
* **Next-Year Plan**: one-line theme, Stop Doing, Keep Doing, and Q1–Q4 milestones.
* **Shareable Story**: Markdown narrative generated strictly from public records and public insights.

### FR-6: Resilience and Input Validation
* Per-request upload cap (2MB), file-count cap (20), record-count cap (600), and chat-question cap (2,000 characters).
* JSON request fields are type-checked before model calls.
* Missing configuration returns 503 with a safe message; unexpected failures return generic 500 responses without exception details.

---

## 6. Technical Specification

### Tech Stack
* **Backend**: Python 3.10+ (tested on 3.13), Flask 3.1, Gunicorn.
* **GenAI**: `langchain-openai` `ChatOpenAI.with_structured_output` with Pydantic schemas; default model `gpt-4o-mini`.
* **Frontend**: Semantic HTML5, locally compiled Tailwind CSS, vanilla JavaScript. No CDN and no frontend framework.
* **Testing**: pytest, Ruff, headless browser smoke + axe accessibility audit.
* **Deployment**: Render / Procfile with a threaded Gunicorn worker.

### Project Structure
```text
year-in-review-analyst/
├── .env.example
├── .gitignore
├── requirements.txt
├── app.py
├── Procfile
├── render.yaml
├── services/
│   ├── __init__.py
│   ├── parser.py
│   └── ai_engine.py
├── templates/
│   └── index.html
├── static/
│   ├── app.js
│   ├── styles.css
│   └── favicon.svg
├── assets/
│   └── tailwind.css
├── sample_data/
├── tests/
│   ├── conftest.py
│   ├── test_app.py
│   ├── test_ai_engine.py
│   └── test_parser.py
├── .github/workflows/ci.yml
├── requirements-dev.txt
├── pyproject.toml
├── README.md
└── year_in_review_analyst_prd.md
```

### REST API Endpoints

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/` | `GET` | Serves the accessible single-page UI. |
| `/api/health` | `GET` | Health check (`{"status": "ok"}`). |
| `/api/sample` | `GET` | Returns the sample dataset. |
| `/api/parse` | `POST` | Parses uploaded files and pasted text into structured records. |
| `/api/analyze` | `POST` | Runs the `evidence-analyst` structured call. |
| `/api/chat` | `POST` | Runs the `challenge-coach` structured call for Q&A or reshaping. |
| `/api/export` | `POST` | Applies backend privacy filters and runs plan/story generation. |

### Configuration
| Variable | Default | Notes |
| :--- | :--- | :--- |
| `OPENAI_API_KEY` | — | Required. Never committed. |
| `OPENAI_MODEL` | `gpt-4o-mini` | Any structured-output-capable OpenAI chat model. |
| `FLASK_DEBUG` | `false` | Keep off outside local debugging. |
| `AI_RESPONSE_CACHE_TTL_SECONDS` | `300` | Bounded in-memory cache TTL for identical GenAI requests; `0` disables it. |
| `PORT` | `5000` | Local Flask port. |

---

## 7. Non-Functional Requirements
* **Security**: Strict CSP with no inline script/style, `nosniff`, frame denial, no-referrer, permissions policy, API `no-store`, 2MB request cap, sanitized labels, prompt-injection boundary, safe error messages, and no debug mode by default. The optional response cache is process-local, bounded to 64 entries, hashed by input, and expires after 5 minutes by default.
* **Efficiency**: One model call per specialist, parallel plan/story, reusable clients, bounded TTL response cache, compact bounded prompts, in-place privacy toggles, local assets, and dependency removal.
* **Testing**: 93 tests run offline; live smoke and browser flows verified manually without committing provider secrets. CI runs lint and tests.
* **Accessibility**: Keyboard-operable controls, focus restoration, semantic labels, live announcements, reduced motion, and WCAG-friendly contrast.
* **Maintainability**: Service boundaries, typed schemas, centralized validation, Ruff lint/format configuration, and documented frontend build command.

---

## 8. Delivery Checklist
- [x] Flask server with sample data, formatting, and privacy filtering running locally.
- [x] All three specialist roles verified end-to-end.
- [x] Automated tests passing.
- [x] Clean README with setup and architecture overview.
- [x] Deployment files ready for a Render web service.
- [x] Accessibility and security headers verified in a browser.
