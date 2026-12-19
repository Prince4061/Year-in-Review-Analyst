# Product Requirements Document (PRD): Year-in-Review Analyst (DeepAgents Edition)

## 1. Product Overview & Objective
**Year-in-Review Analyst** is a GenAI-powered multi-agent web application that transforms an individual's or team's scattered annual data (journal notes, calendar exports, expense/activity CSVs, project logs, and retrospectives) into an honest, evidence-backed reflection.

Instead of generating generic summaries, the system uses a **LangChain DeepAgent** orchestrator that delegates work to specialized subagents to uncover patterns, turning points, and blind spots—tying every insight to specific evidence, plainly admitting when evidence is thin, allowing users to interrogate or challenge conclusions, and converting findings into a realistic next-year plan plus a strictly privacy-filtered shareable story.

---

## 2. Judging Criteria Alignment
This architecture is designed to score across all six evaluation parameters:

| Impact Level | Parameter | Implementation Strategy |
| :--- | :--- | :--- |
| **High Impact** | **Problem Statement Alignment** | Multi-format ingestion, evidence-backed insights, thin-evidence admission, interactive Q&A/pushback, next-year plan, and backend-enforced privacy filtering for shareable stories. |
| **High Impact** | **Code Quality** | Modular Flask backend (`app.py`, `services/parser.py`, `services/ai_engine.py`), clean separation of concerns, and structured multi-agent delegation via LangChain DeepAgents. |
| **Medium Impact** | **Security** | `.env` API key isolation, 2MB upload cap, strict file extension whitelist (`.csv`, `.txt`, `.md`, `.json`), and XSS-safe frontend rendering. |
| **Medium Impact** | **Efficiency** | Character-bounded prompt payloads (`30,000` chars), fast `gpt-4o-mini` execution, async UI loading states during subagent delegation, and graceful error handling. |
| **Low Impact** | **Testing** | Automated `pytest` suite covering extension validation, CSV/text parsing, and backend privacy filtering. |
| **Low Impact** | **Accessibility** | Semantic HTML5 (`<main>`, `<section>`, `<label>`), keyboard-navigable controls, `aria-live="polite"` status updates, and high-contrast UI. |

---

## 3. Multi-Agent Architecture (LangChain DeepAgents)
To deliver a resilient, thoughtfully connected workflow, the AI layer uses `create_deep_agent` (built on LangGraph) powered by OpenAI `gpt-4o-mini`.

### Lead Orchestrator (`deep_agent`)
Receives user intent, routes tasks to the appropriate specialist subagent, verifies evidence compliance and honesty, and returns a structured response.

### Specialized Subagents
* **`evidence-analyst`**: Analyzes raw uploaded/pasted records to extract **Patterns**, **Turning Points**, and **Blind Spots**. Enforces strict citation of record IDs/dates/quotes and explicitly flags **Thin Evidence** areas where data is sparse.
* **`challenge-coach`**: Handles interactive user Q&A (e.g., *"Which months drained me most, and why?"*) and **Challenge/Reshape** requests. Incorporates user pushback or additional context to revise conclusions with updated citations.
* **`plan-story-writer`**: Generates two distinct outputs—a realistic **Next-Year Action Plan** (using full insights) and a **Shareable Year-in-Review Story** (built strictly from backend-filtered public records and insights).

---

## 4. End-to-End User Flow
1. **Ingest Data**: User uploads `.csv`, `.txt`, `.md`, or `.json` files, pastes raw notes, or clicks **Load Sample Year Data** for an instant demo.
2. **Set Privacy Boundaries**: User toggles **Mark as Private** on any sensitive entry (e.g., medical notes, financial details, personal conflicts).
3. **Deep Analysis**: Orchestrator delegates to `evidence-analyst` to display Summary, Patterns, Turning Points, Blind Spots, Evidence Citations, Confidence Levels, and Thin Evidence Areas.
4. **Interrogate & Challenge**: User asks follow-up questions in chat or clicks **Challenge / Reshape** on any insight; orchestrator delegates to `challenge-coach` to answer or update the conclusion live.
5. **Export Plan & Story**: Backend strips all `private: true` entries before delegating to `plan-story-writer`, returning a realistic quarterly plan and a copyable/downloadable privacy-safe story.

---

## 5. Functional Requirements

### FR-1: Multi-Format Ingestion & Sample Dataset
* Parse `.csv`, `.txt`, `.md`, `.json`, and pasted text into normalized records (`id`, `source`, `content`, `private`).
* Include a **1-Click Sample Year Data** button containing realistic journal notes, activity/expense logs, intentional thin-evidence gaps, and sensitive entries for frictionless evaluation.

### FR-2: Backend-Enforced Privacy Controls
* Users can mark any record or insight as **Private**.
* Before calling `plan-story-writer` for the shareable story, `parser.py` (`filter_public_records`) strictly removes all private items so they never enter the shareable story prompt.
* UI displays a clear confirmation badge: *"X private items excluded from shareable story."*

### FR-3: Evidence-Backed Insights & Thin-Evidence Admission
* Every insight must include `category`, `title`, `finding`, `evidence[]`, `confidence` (`High` | `Medium` | `Thin`), and `evidence_note`.
* Zero fabrication: if a topic or time period lacks sufficient data, the agent must plainly admit that evidence is thin.

### FR-4: Interactive Q&A & Challenge/Reshape
* Chat interface for open-ended questions grounded in uploaded records.
* Dedicated **Challenge / Reshape** action allowing users to push back on conclusions and receive an updated, reshaped insight.

### FR-5: Actionable Next-Year Plan & Shareable Story
* **Next-Year Plan**: Includes a one-line theme, `Stop Doing`, `Keep Doing`, and `Q1–Q4` milestones.
* **Shareable Story**: Clean Markdown narrative ready to copy or download, guaranteed free of private-marked content.

---

## 6. Technical Specification

### Tech Stack
* **Backend**: Python 3.10+, Flask
* **AI Framework**: LangChain (`langchain-openai`), LangChain DeepAgents (`deepagents`)
* **LLM**: OpenAI `gpt-4o-mini`
* **Frontend**: HTML5, Tailwind CSS (CDN), Vanilla JavaScript
* **Testing**: `pytest`

### Project Structure
```text
year-in-review-analyst/
├── .env
├── .gitignore
├── requirements.txt
├── app.py
├── services/
│   ├── __init__.py
│   ├── parser.py
│   └── ai_engine.py
├── templates/
│   └── index.html
└── tests/
    └── test_app.py
```

### REST API Endpoints

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/` | `GET` | Serves the accessible single-page web UI. |
| `/api/health` | `GET` | Health check (`{"status": "ok"}`). |
| `/api/parse` | `POST` | Parses uploaded files and pasted text into structured records. |
| `/api/analyze` | `POST` | Invokes `deep_agent` (`evidence-analyst`) on parsed records. |
| `/api/chat` | `POST` | Invokes `deep_agent` (`challenge-coach`) for Q&A or insight reshaping. |
| `/api/export` | `POST` | Applies backend privacy filter and invokes `deep_agent` (`plan-story-writer`). |

---

## 7. Non-Functional Requirements
* **Security**: `OPENAI_API_KEY` stored only in `.env` (excluded via `.gitignore`); `MAX_CONTENT_LENGTH = 2MB`; strict extension validation; safe DOM rendering (`textContent`).
* **Resilience & UX**: All agent calls wrapped in `try/except` with clear UI error banners; explicit loading indicators (*"Delegating to subagent..."*) to handle multi-step DeepAgent latency (typically 5–10 seconds).
* **Testing**: `pytest` suite verifying file extension checks, CSV/text parsing, and private record exclusion.
* **Accessibility**: Keyboard-accessible controls, semantic landmarks, clear focus states, and WCAG-friendly contrast.

---

## 8. Delivery Checklist
- [ ] Local Flask + DeepAgents server running cleanly on `localhost:5000`.
- [ ] All 3 subagents (`evidence-analyst`, `challenge-coach`, `plan-story-writer`) verified end-to-end.
- [ ] `pytest` passing 100%.
- [ ] Clean `README.md` with setup steps and architecture overview.
- [ ] Live deployment (Render or Cloudflare Tunnel) ready for evaluator testing.