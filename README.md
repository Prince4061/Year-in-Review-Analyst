# Year-in-Review Analyst (DeepAgents Edition)

A GenAI-powered multi-agent Flask web app that turns scattered annual data (`.csv`, `.txt`, `.md`, `.json`, or pasted notes) into honest, evidence-backed reflections, interactive Q&A/pushback, a realistic next-year plan, and a backend privacy-filtered shareable story.

## Architecture

- **Lead Orchestrator (`deep_agent`)** — Built with LangChain DeepAgents (`create_deep_agent`) and OpenAI `gpt-4o-mini`.
- **Specialized Subagents**:
  1. `evidence-analyst` — Extracts Patterns, Turning Points, Blind Spots, and explicit Thin Evidence areas with record ID citations.
  2. `challenge-coach` — Answers grounded follow-up questions and handles **Challenge / Reshape** pushback to revise insights live.
  3. `plan-story-writer` — Generates a realistic **Next-Year Action Plan** (`Stop Doing`, `Keep Doing`, `Q1–Q4` milestones) and a **Shareable Markdown Story** built strictly from backend-filtered public records and insights.

## Project Structure

```text
├── .env.example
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

## Quick Start

1. **Install dependencies** (recommended with a virtualenv or `uv`):
   ```bash
   pip install -r requirements.txt
   ```
2. **Configure your OpenAI API key** in `.env` (copy from `.env.example`):
   ```env
   OPENAI_API_KEY=your_real_openai_api_key
   OPENAI_MODEL=gpt-4o-mini
   ```
3. **Run the Flask server**:
   ```bash
   python app.py
   ```
   Open http://localhost:5000 in your browser and click **Load Sample Year Data** for an instant demo.

## Running Tests

```bash
pytest -v
```
