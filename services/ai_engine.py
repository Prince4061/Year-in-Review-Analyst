"""LangChain DeepAgents multi-agent orchestration engine for Year-in-Review Analyst."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Literal

from dotenv import load_dotenv
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from services.parser import (
    MAX_PROMPT_CHARS,
    filter_public_insights,
    filter_public_records,
    format_records_for_prompt,
)

load_dotenv()


# ---------------------------------------------------------------------------
# Pydantic Schemas for Structured Multi-Agent Outputs
# ---------------------------------------------------------------------------


class InsightItem(BaseModel):
    id: str = Field(description="Short unique ID such as INS-001")
    category: Literal["Pattern", "Turning Point", "Blind Spot", "Thin Evidence"] = Field(
        description="Insight category"
    )
    title: str = Field(description="Concise headline for the insight")
    finding: str = Field(description="Honest, evidence-backed finding")
    evidence: list[str] = Field(
        default_factory=list,
        description="Exact record citations like 'REC-002 (2026-02-08): ...'",
    )
    confidence: Literal["High", "Medium", "Thin"] = Field(
        description="Confidence level grounded in the quantity and clarity of evidence"
    )
    evidence_note: str = Field(
        description="Why confidence is High, Medium, or Thin; plainly admit gaps when data is sparse"
    )


class AnalysisResult(BaseModel):
    summary: str = Field(description="Honest executive summary of the year")
    insights: list[InsightItem] = Field(
        default_factory=list,
        description="Extracted patterns, turning points, and blind spots with citations",
    )
    thin_evidence_areas: list[str] = Field(
        default_factory=list,
        description="Periods or topics where evidence is too thin to draw strong conclusions",
    )


class ChallengeResponse(BaseModel):
    answer: str = Field(description="Direct, evidence-grounded answer to the user's question or pushback")
    citations: list[str] = Field(
        default_factory=list,
        description="Record IDs/dates cited to support the answer",
    )
    confidence: Literal["High", "Medium", "Thin"] = Field(
        description="Confidence level based on available evidence"
    )
    updated_insight: InsightItem | None = Field(
        default=None,
        description="If the user challenged/reshaped a specific insight, return the revised insight here",
    )


class QuarterMilestone(BaseModel):
    quarter: Literal["Q1", "Q2", "Q3", "Q4"]
    focus: str
    milestone: str


class NextYearPlan(BaseModel):
    theme: str = Field(description="One-line theme for next year")
    stop_doing: list[str] = Field(default_factory=list, description="Specific habits/patterns to stop")
    keep_doing: list[str] = Field(default_factory=list, description="Strengths and habits to keep")
    quarters: list[QuarterMilestone] = Field(
        default_factory=list,
        description="Realistic Q1-Q4 milestones grounded in insights",
    )


class ShareableStory(BaseModel):
    title: str = Field(description="Title of the shareable story")
    markdown: str = Field(
        description="Clean Markdown narrative built STRICTLY from public records and insights"
    )


# ---------------------------------------------------------------------------
# Model & DeepAgents Helpers
# ---------------------------------------------------------------------------


def _get_model_name() -> str:
    return os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"


def _require_api_key() -> str:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or api_key == "your_openai_api_key_here":
        raise RuntimeError(
            "OPENAI_API_KEY is not configured. Copy .env.example to .env and add your real OpenAI API key."
        )
    return api_key


def _build_llm(temperature: float = 0.2) -> ChatOpenAI:
    api_key = _require_api_key()
    return ChatOpenAI(
        model=_get_model_name(),
        api_key=api_key,
        temperature=temperature,
    )


def _import_create_deep_agent():
    """Import create_deep_agent from deepagents (PRD standard) or deep_agents fallback."""
    try:
        from deepagents import create_deep_agent  # type: ignore
        return create_deep_agent
    except ImportError:
        try:
            from deep_agents import create_deep_agent  # type: ignore
            return create_deep_agent
        except ImportError as exc:
            raise RuntimeError(
                "The 'deepagents' package is not installed. Run: pip install -r requirements.txt"
            ) from exc


def _extract_json_block(raw_text: str) -> dict[str, Any]:
    """Robustly parse JSON from an agent's final message content."""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Agent returned an empty response.")

    # Direct JSON parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Extract fenced ```json ... ``` block
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        return json.loads(fenced.group(1))

    # Extract outermost JSON object
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return json.loads(text[start : end + 1])

    raise ValueError("Could not parse structured JSON from agent response.")


def _extract_message_text(result: Any) -> str:
    """Safely extract the final message text from a LangGraph/DeepAgent result."""
    if isinstance(result, dict):
        messages = result.get("messages") or []
        if messages:
            last = messages[-1]
            content = getattr(last, "content", None)
            if content is None and isinstance(last, dict):
                content = last.get("content", "")
            if isinstance(content, list):
                return "\n".join(
                    part.get("text", str(part)) if isinstance(part, dict) else str(part)
                    for part in content
                )
            return str(content or "")
    return str(result)


def _create_orchestrator(llm: ChatOpenAI, worker_tools: list[Any]):
    """Build the Lead Orchestrator DeepAgent delegating to specialized subagent tools."""
    create_deep_agent = _import_create_deep_agent()

    orchestrator_prompt = (
        "You are the Lead Orchestrator (deep_agent) for Year-in-Review Analyst.\n"
        "Always delegate specialized analysis to the appropriate subagent tool provided.\n"
        "Verify evidence compliance: every insight must cite record IDs/dates, never fabricate facts, "
        "and plainly admit when evidence is thin.\n"
        "Return ONLY the final valid JSON object produced by the subagent tool with no extra commentary."
    )

    try:
        return create_deep_agent(
            model=llm,
            tools=worker_tools,
            system_prompt=orchestrator_prompt,
        )
    except TypeError:
        # Compatibility fallback for older deepagents versions using `instructions`
        return create_deep_agent(
            model=llm,
            tools=worker_tools,
            instructions=orchestrator_prompt,
        )


# ---------------------------------------------------------------------------
# Subagent 1: evidence-analyst
# ---------------------------------------------------------------------------


def run_evidence_analysis(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Delegate raw records to the evidence-analyst subagent via the DeepAgent orchestrator."""
    if not records:
        raise ValueError("No records provided for analysis.")

    records_text, was_truncated = format_records_for_prompt(records, max_chars=MAX_PROMPT_CHARS)
    llm = _build_llm(temperature=0.1)
    structured_analyst = llm.with_structured_output(AnalysisResult)

    @tool
    def evidence_analyst(task: str) -> str:
        """Specialized subagent (evidence-analyst): extracts Patterns, Turning Points,
        Blind Spots, and Thin Evidence areas with strict record citations."""
        prompt = (
            "You are the `evidence-analyst` subagent for Year-in-Review Analyst.\n"
            "Analyze ONLY the records below. NEVER fabricate facts or infer missing months.\n\n"
            "Rules:\n"
            "1. Extract Patterns, Turning Points, and Blind Spots (aim for 5-8 sharp insights).\n"
            "2. Every insight MUST cite exact record IDs and dates/quotes in `evidence[]`.\n"
            "3. Assign `confidence`: 'High' (multiple strong records), 'Medium' (partial/1-2 records), "
            "or 'Thin' (sparse/missing evidence).\n"
            "4. Plainly list time periods or topics lacking data in `thin_evidence_areas` and include "
            "at least one 'Thin Evidence' insight if gaps exist in the records.\n"
            "5. Be honest, warm, grounded, and specific — avoid generic motivational fluff.\n\n"
            f"TASK: {task}\n\n"
            f"RECORDS:\n{records_text}"
        )
        result: AnalysisResult = structured_analyst.invoke(prompt)
        return result.model_dump_json(indent=2)

    orchestrator = _create_orchestrator(llm, [evidence_analyst])
    response = orchestrator.invoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Delegate to the `evidence_analyst` tool to analyze the user's year records "
                        "and return the exact JSON output from the tool."
                    ),
                }
            ]
        }
    )

    payload = _extract_json_block(_extract_message_text(response))
    validated = AnalysisResult.model_validate(payload)
    data = validated.model_dump()
    data["truncated"] = was_truncated
    data["agent"] = "deep_agent -> evidence-analyst"
    return data


# ---------------------------------------------------------------------------
# Subagent 2: challenge-coach
# ---------------------------------------------------------------------------


def run_challenge_chat(
    records: list[dict[str, Any]],
    insights: list[dict[str, Any]],
    question: str,
    target_insight: dict[str, Any] | None = None,
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Delegate Q&A or Challenge/Reshape pushback to the challenge-coach subagent."""
    clean_question = (question or "").strip()
    if not clean_question:
        raise ValueError("Question or challenge text cannot be empty.")

    records_text, _ = format_records_for_prompt(records, max_chars=MAX_PROMPT_CHARS)
    insights_text = json.dumps(insights[:20], indent=2)[:8000]
    history_text = json.dumps((history or [])[-8:], indent=2)
    target_text = json.dumps(target_insight, indent=2) if target_insight else "None"

    llm = _build_llm(temperature=0.25)
    structured_coach = llm.with_structured_output(ChallengeResponse)

    @tool
    def challenge_coach(user_prompt: str) -> str:
        """Specialized subagent (challenge-coach): answers grounded Q&A and incorporates
        user pushback to reshape an insight with updated citations."""
        prompt = (
            "You are the `challenge-coach` subagent for Year-in-Review Analyst.\n"
            "Your job is to answer questions honestly using ONLY the provided records and insights, "
            "and to welcome user pushback.\n\n"
            "Rules:\n"
            "1. Cite exact record IDs in `citations[]`. Admit clearly when evidence is thin.\n"
            "2. If a `TARGET INSIGHT` is provided, the user is challenging or reshaping it. "
            "Carefully incorporate their new context/pushback and return a revised `updated_insight` "
            "with the SAME `id` and updated `finding`, `confidence`, `evidence`, and `evidence_note`.\n"
            "3. If no `TARGET INSIGHT` is provided, set `updated_insight` to null.\n\n"
            f"USER REQUEST: {user_prompt}\n\n"
            f"TARGET INSIGHT:\n{target_text}\n\n"
            f"CURRENT INSIGHTS:\n{insights_text}\n\n"
            f"RECENT CHAT HISTORY:\n{history_text}\n\n"
            f"RECORDS:\n{records_text}"
        )
        result: ChallengeResponse = structured_coach.invoke(prompt)
        return result.model_dump_json(indent=2)

    orchestrator = _create_orchestrator(llm, [challenge_coach])
    response = orchestrator.invoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": (
                        f"Delegate to the `challenge_coach` tool with this user request and return "
                        f"the exact JSON output: {clean_question}"
                    ),
                }
            ]
        }
    )

    payload = _extract_json_block(_extract_message_text(response))
    validated = ChallengeResponse.model_validate(payload)
    data = validated.model_dump()
    data["agent"] = "deep_agent -> challenge-coach"
    return data


# ---------------------------------------------------------------------------
# Subagent 3: plan-story-writer
# ---------------------------------------------------------------------------


def run_export_plan_and_story(
    records: list[dict[str, Any]],
    insights: list[dict[str, Any]],
    summary: str = "",
) -> dict[str, Any]:
    """Generate Next-Year Plan (full insights) and Shareable Story (strictly public data)."""
    # Backend-enforced privacy boundary: private records AND any insights citing them
    # NEVER enter the shareable story prompt.
    public_records, excluded_records_count = filter_public_records(records)
    public_ids = {str(r.get("id", "")).strip() for r in public_records if r.get("id")}
    private_record_ids = {
        str(r.get("id", "")).strip()
        for r in records
        if isinstance(r, dict) and r.get("id") and str(r.get("id", "")).strip() not in public_ids
    }
    public_insights, excluded_insights_count = filter_public_insights(
        insights,
        private_record_ids=private_record_ids,
    )

    public_records_text, _ = format_records_for_prompt(public_records, max_chars=MAX_PROMPT_CHARS)
    full_insights_text = json.dumps(insights[:20], indent=2)[:10000]
    public_insights_text = json.dumps(public_insights[:20], indent=2)[:10000]

    llm = _build_llm(temperature=0.35)
    structured_planner = llm.with_structured_output(NextYearPlan)
    structured_storyteller = llm.with_structured_output(ShareableStory)

    @tool
    def build_next_year_plan(context_note: str) -> str:
        """Specialized subagent (plan-story-writer / plan mode): generates a realistic
        Next-Year Action Plan with theme, Stop Doing, Keep Doing, and Q1-Q4 milestones."""
        prompt = (
            "You are the `plan-story-writer` subagent (Next-Year Plan mode).\n"
            "Create a realistic, grounded Next-Year Action Plan using the insights below.\n"
            "Include:\n"
            "- A memorable one-line `theme`\n"
            "- 3-5 concrete `stop_doing` items\n"
            "- 3-5 concrete `keep_doing` items\n"
            "- Realistic `Q1`, `Q2`, `Q3`, `Q4` milestones (each with focus + milestone)\n\n"
            f"NOTE: {context_note}\n\n"
            f"YEAR SUMMARY:\n{summary}\n\n"
            f"INSIGHTS:\n{full_insights_text}"
        )
        result: NextYearPlan = structured_planner.invoke(prompt)
        return result.model_dump_json(indent=2)

    @tool
    def build_shareable_story(context_note: str) -> str:
        """Specialized subagent (plan-story-writer / story mode): writes a clean, shareable
        Markdown story strictly from backend-filtered PUBLIC records and PUBLIC insights."""
        prompt = (
            "You are the `plan-story-writer` subagent (Shareable Story mode).\n"
            "Write a warm, honest, concise Year-in-Review story in clean Markdown suitable for "
            "sharing with peers, a mentor, or a team.\n\n"
            "STRICT PRIVACY RULE: You are ONLY given public records and public insights. "
            "Never speculate about missing/redacted personal, medical, financial, or private topics.\n"
            "Include a short heading, highlights, turning points, honest lessons learned, and "
            "a forward-looking closing.\n\n"
            f"NOTE: {context_note}\n\n"
            f"PUBLIC INSIGHTS:\n{public_insights_text}\n\n"
            f"PUBLIC RECORDS:\n{public_records_text}"
        )
        result: ShareableStory = structured_storyteller.invoke(prompt)
        return result.model_dump_json(indent=2)

    orchestrator = _create_orchestrator(llm, [build_next_year_plan, build_shareable_story])
    response = orchestrator.invoke(
        {
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Call both `build_next_year_plan` and `build_shareable_story`. "
                        "Then return ONLY a single valid JSON object with keys `plan` (the JSON from "
                        "build_next_year_plan) and `story` (the JSON from build_shareable_story)."
                    ),
                }
            ]
        }
    )

    payload = _extract_json_block(_extract_message_text(response))
    plan = NextYearPlan.model_validate(payload.get("plan", {})).model_dump()
    story = ShareableStory.model_validate(payload.get("story", {})).model_dump()

    return {
        "plan": plan,
        "story": story,
        "privacy": {
            "excluded_records_count": excluded_records_count,
            "excluded_insights_count": excluded_insights_count,
            "total_excluded": excluded_records_count + excluded_insights_count,
            "public_records_used": len(public_records),
            "public_insights_used": len(public_insights),
        },
        "agent": "deep_agent -> plan-story-writer",
    }
