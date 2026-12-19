"""Tests for the structured GenAI specialist pipeline (no network calls)."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from services import ai_engine


def _analysis_result(
    *, evidence: list[str] | None = None, confidence: str = "High"
) -> ai_engine.AnalysisResult:
    return ai_engine.AnalysisResult(
        summary="A grounded summary.",
        insights=[
            ai_engine.InsightItem(
                id="INS-001",
                category="Pattern",
                title="Protected mornings helped",
                finding="Deep-work mornings were followed by stronger output.",
                evidence=evidence if evidence is not None else ["REC-001 (2026-01-01): deep work"],
                confidence=confidence,
                evidence_note="Grounded in the supplied records.",
            )
        ],
        thin_evidence_areas=["Q3 hobby data is missing."],
    )


def _challenge_result(
    *, updated: ai_engine.InsightItem | None = None
) -> ai_engine.ChallengeResponse:
    return ai_engine.ChallengeResponse(
        answer="The evidence points to February.",
        citations=["REC-001"],
        confidence="High",
        updated_insight=updated,
    )


def _install_fake_structured(monkeypatch, handler):
    calls: list[dict[str, Any]] = []
    lock = threading.Lock()

    def fake_invoke(response_model, prompt, *, temperature, llm=None):
        with lock:
            calls.append(
                {
                    "model": response_model,
                    "prompt": prompt,
                    "temperature": temperature,
                    "llm": llm,
                }
            )
        return handler(response_model, prompt)

    monkeypatch.setattr(ai_engine, "_invoke_structured", fake_invoke)
    return calls


# ---------------------------------------------------------------------------
# evidence-analyst
# ---------------------------------------------------------------------------


def test_analysis_uses_one_structured_call_with_grounding_guard(monkeypatch, sample_records):
    calls = _install_fake_structured(monkeypatch, lambda model, prompt: _analysis_result())

    result = ai_engine.run_evidence_analysis(sample_records)

    assert len(calls) == 1
    assert calls[0]["model"] is ai_engine.AnalysisResult
    assert calls[0]["temperature"] == 0.1
    prompt = calls[0]["prompt"]
    assert "SECURITY BOUNDARY" in prompt
    assert "REC-001" in prompt
    assert "RECORDS_START" in prompt
    assert "evidence-analyst" in prompt
    assert result["agent"] == "orchestrator -> evidence-analyst"
    assert result["truncated"] is False
    assert len(result["insights"]) == 1


def test_analysis_downgrades_confidence_without_a_known_citation(monkeypatch, sample_records):
    calls = _install_fake_structured(
        monkeypatch,
        lambda model, prompt: _analysis_result(evidence=["A confident but uncited claim"]),
    )

    result = ai_engine.run_evidence_analysis(sample_records)

    assert len(calls) == 1
    assert result["insights"][0]["confidence"] == "Thin"
    assert "Backend grounding check" in result["insights"][0]["evidence_note"]


def test_analysis_accepts_case_insensitive_known_citations(monkeypatch, sample_records):
    _install_fake_structured(
        monkeypatch,
        lambda model, prompt: _analysis_result(evidence=["rec-001: deep work"]),
    )

    result = ai_engine.run_evidence_analysis(sample_records)

    assert result["insights"][0]["confidence"] == "High"


def test_analysis_sets_truncated_flag_when_records_exceed_prompt_budget(monkeypatch):
    records = [
        {"id": f"REC-{index:03d}", "source": "log.txt", "content": "A" * 1000}
        for index in range(1, 50)
    ]
    _install_fake_structured(monkeypatch, lambda model, prompt: _analysis_result())

    result = ai_engine.run_evidence_analysis(records)

    assert result["truncated"] is True


@pytest.mark.parametrize("records", [[], ["not a record"], [{"id": "R", "content": " "}], "nope"])
def test_analysis_rejects_missing_or_invalid_records(records):
    with pytest.raises(ValueError, match="Records must be a list|No records provided"):
        ai_engine.run_evidence_analysis(records)


# ---------------------------------------------------------------------------
# challenge-coach
# ---------------------------------------------------------------------------


def test_chat_uses_one_structured_call(monkeypatch, sample_records):
    calls = _install_fake_structured(monkeypatch, lambda model, prompt: _challenge_result())
    insights = _analysis_result().model_dump()["insights"]

    result = ai_engine.run_challenge_chat(
        sample_records,
        insights,
        "Which months drained me most, and why?",
        history=[{"role": "user", "content": "Earlier question"}],
    )

    assert len(calls) == 1
    assert calls[0]["model"] is ai_engine.ChallengeResponse
    prompt = calls[0]["prompt"]
    assert "Which months drained me most, and why?" in prompt
    assert "SECURITY BOUNDARY" in prompt
    assert result["agent"] == "orchestrator -> challenge-coach"
    assert result["citations"] == ["REC-001"]


def test_chat_preserves_target_id_and_clears_updated_insight_without_target(
    monkeypatch, sample_records
):
    updated = ai_engine.InsightItem(
        id="MODEL-PICKED-ID",
        category="Pattern",
        title="Revised headline",
        finding="Revised finding.",
        evidence=["REC-001"],
        confidence="Medium",
        evidence_note="Learned from the user's context.",
    )
    _install_fake_structured(monkeypatch, lambda model, prompt: _challenge_result(updated=updated))
    target = _analysis_result().model_dump()["insights"][0]

    reshaped = ai_engine.run_challenge_chat(
        sample_records,
        [target],
        "That is not what happened; here is more context.",
        target_insight=target,
    )
    plain_answer = ai_engine.run_challenge_chat(
        sample_records,
        [target],
        "What happened in April?",
    )

    assert reshaped["updated_insight"]["id"] == target["id"]
    assert plain_answer["updated_insight"] is None


def test_chat_compacts_insights_and_bounds_history(monkeypatch, sample_records):
    calls = _install_fake_structured(monkeypatch, lambda model, prompt: _challenge_result())
    insights = [
        {
            "id": "INS-001",
            "title": "Title",
            "finding": "Finding",
            "evidence": [],
            "confidence": "High",
            "evidence_note": "Note",
            "irrelevant_padding": "J" * 50_000,
        }
    ]
    history = [
        {
            "role": "user" if index % 2 == 0 else "assistant",
            "content": f"turn-{index} " + "H" * 5_000,
        }
        for index in range(20)
    ]

    ai_engine.run_challenge_chat(sample_records, insights, "What next?", history=history)

    prompt = calls[0]["prompt"]
    assert "J" * 100 not in prompt
    assert "turn-0" not in prompt
    assert "turn-19" in prompt
    assert len(prompt) < 15_000


@pytest.mark.parametrize("question", ["", "   ", "x" * (ai_engine.MAX_QUESTION_CHARS + 1)])
def test_chat_rejects_empty_or_overlong_questions(question, sample_records):
    with pytest.raises(ValueError):
        ai_engine.run_challenge_chat(sample_records, [], question)


def test_chat_keeps_the_start_of_an_oversized_target_insight(monkeypatch, sample_records):
    calls = _install_fake_structured(monkeypatch, lambda model, prompt: _challenge_result())
    target = {
        "id": "INS-BIG",
        "category": "Pattern",
        "title": "Oversized insight",
        "finding": "X" * 6_000,
        "evidence": ["REC-001"],
        "confidence": "High",
        "evidence_note": "Long note.",
    }

    ai_engine.run_challenge_chat(
        sample_records,
        [target],
        "Please reshape this insight.",
        target_insight=target,
    )

    prompt = calls[0]["prompt"]
    target_segment = prompt.split("TARGET INSIGHT:", 1)[1].split("CURRENT INSIGHTS:", 1)[0]
    assert "INS-BIG" in target_segment
    assert target_segment.count("X") < 3_000


# ---------------------------------------------------------------------------
# plan-story-writer
# ---------------------------------------------------------------------------


def _export_handler(call_records: list[dict[str, Any]], barrier: threading.Barrier | None = None):
    def handler(response_model, prompt):
        if barrier is not None:
            barrier.wait()
        if response_model is ai_engine.NextYearPlan:
            return ai_engine.NextYearPlan(
                theme="Focused year",
                stop_doing=["Late-night takeout"],
                keep_doing=["Protected mornings"],
                quarters=[
                    ai_engine.QuarterMilestone(
                        quarter="Q1",
                        focus="Reset routines",
                        milestone="Protect two deep-work mornings each week.",
                    ),
                    ai_engine.QuarterMilestone(
                        quarter="Q2",
                        focus="Delegate",
                        milestone="Hand off recurring triage.",
                    ),
                    ai_engine.QuarterMilestone(
                        quarter="Q3",
                        focus="Review",
                        milestone="Check energy and spending monthly.",
                    ),
                    ai_engine.QuarterMilestone(
                        quarter="Q4",
                        focus="Share",
                        milestone="Publish one honest retrospective.",
                    ),
                ],
            )
        if response_model is ai_engine.ShareableStory:
            return ai_engine.ShareableStory(
                title="A grounded year",
                markdown="# A grounded year\n\nProtected mornings mattered.",
            )
        raise AssertionError(f"Unexpected response model: {response_model}")

    return handler


def test_export_makes_two_parallel_calls_and_keeps_private_data_out_of_story_prompt(
    monkeypatch,
    sample_records,
):
    deadlock_guard = threading.Barrier(2, timeout=5)
    calls = _install_fake_structured(
        monkeypatch,
        _export_handler([], barrier=deadlock_guard),
    )
    records = [
        *sample_records,
        {
            "id": "REC-004",
            "source": "private.md",
            "content": "Private medical appointment details.",
            "private": True,
        },
    ]
    insights = [
        {
            "id": "INS-PUBLIC",
            "title": "Public insight",
            "finding": "Protected mornings improved output.",
            "evidence": ["REC-001"],
            "confidence": "High",
            "evidence_note": "Good evidence.",
        },
        {
            "id": "INS-DIRECT-PRIVATE",
            "title": "Private flag",
            "finding": "Private medical appointment details.",
            "evidence": ["REC-001"],
            "confidence": "Medium",
            "evidence_note": "Marked private by the user.",
            "private": True,
        },
        {
            "id": "INS-INDIRECT-PRIVATE",
            "title": "Indirect private citation",
            "finding": "Health context.",
            "evidence": ["REC-004"],
            "confidence": "High",
            "evidence_note": "Cites a private record.",
        },
    ]

    result = ai_engine.run_export_plan_and_story(
        records,
        insights,
        summary="Summary with private health context.",
    )

    assert len(calls) == 2
    plan_prompt = next(call["prompt"] for call in calls if call["model"] is ai_engine.NextYearPlan)
    story_prompt = next(
        call["prompt"] for call in calls if call["model"] is ai_engine.ShareableStory
    )

    # The plan is for the user, so it may use all insights.
    assert "INS-DIRECT-PRIVATE" in plan_prompt
    assert "INS-INDIRECT-PRIVATE" in plan_prompt
    assert "Private medical appointment details." in plan_prompt
    assert "Summary with private health context." in plan_prompt

    # Private record IDs and private insight IDs never enter the story prompt.
    assert "REC-002" not in story_prompt
    assert "REC-004" not in story_prompt

    # The story receives only public records and public insights.
    assert "INS-PUBLIC" in story_prompt
    assert "INS-DIRECT-PRIVATE" not in story_prompt
    assert "INS-INDIRECT-PRIVATE" not in story_prompt
    assert "Private medical appointment details." not in story_prompt
    assert "Summary with private health context." not in story_prompt

    assert result["privacy"] == {
        "excluded_records_count": 2,
        "excluded_insights_count": 2,
        "total_excluded": 4,
        "public_records_used": 2,
        "public_insights_used": 1,
    }
    assert result["agent"] == "orchestrator -> plan-story-writer"
    assert result["plan"]["quarters"][0]["quarter"] == "Q1"


def test_export_skips_story_call_when_nothing_is_shareable(monkeypatch):
    records = [{"id": "REC-001", "source": "private.md", "content": "Secret", "private": True}]
    insights = [
        {
            "id": "INS-1",
            "title": "Secret",
            "finding": "Secret finding",
            "evidence": ["REC-001"],
            "confidence": "High",
            "evidence_note": "Private.",
            "private": True,
        }
    ]
    calls = _install_fake_structured(monkeypatch, _export_handler([]))

    result = ai_engine.run_export_plan_and_story(records, insights)

    assert len(calls) == 1
    assert calls[0]["model"] is ai_engine.NextYearPlan
    assert "No records or insights are currently marked shareable" in result["story"]["markdown"]
    assert result["privacy"]["excluded_records_count"] == 1
    assert result["privacy"]["excluded_insights_count"] == 1


# ---------------------------------------------------------------------------
# Error handling and client reuse
# ---------------------------------------------------------------------------


def test_structured_call_failure_is_wrapped_without_exposing_details():
    class BrokenLLM:
        def with_structured_output(self, _schema):
            raise RuntimeError("provider-secret-detail")

    with pytest.raises(ai_engine.AIServiceError) as exc_info:
        ai_engine._invoke_structured(
            ai_engine.AnalysisResult,
            "prompt",
            temperature=0.1,
            llm=BrokenLLM(),
        )

    assert "provider-secret-detail" not in str(exc_info.value)
    assert "could not complete" in str(exc_info.value)


def test_missing_api_key_raises_configuration_error(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "")

    with pytest.raises(ai_engine.AIConfigurationError, match="OPENAI_API_KEY"):
        ai_engine._build_llm("gpt-test", 0.1)


def test_model_clients_are_reused_for_the_same_settings(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-only")

    first = ai_engine._build_llm("gpt-test", 0.1)
    second = ai_engine._build_llm("gpt-test", 0.1)
    other_temperature = ai_engine._build_llm("gpt-test", 0.2)

    assert first is second
    assert first is not other_temperature


def _install_counting_model(monkeypatch, result: ai_engine.AnalysisResult):
    calls: list[str] = []

    class StructuredModel:
        def invoke(self, prompt: str):
            calls.append(prompt)
            return result

    class FakeLLM:
        def with_structured_output(self, _schema):
            return StructuredModel()

    monkeypatch.setattr(ai_engine, "_build_llm", lambda *_args, **_kwargs: FakeLLM())
    return calls


def test_identical_structured_requests_reuse_a_real_cached_response(monkeypatch):
    monkeypatch.setenv("AI_RESPONSE_CACHE_TTL_SECONDS", "60")
    calls = _install_counting_model(monkeypatch, _analysis_result())

    first = ai_engine._invoke_structured(ai_engine.AnalysisResult, "same prompt", temperature=0.1)
    second = ai_engine._invoke_structured(ai_engine.AnalysisResult, "same prompt", temperature=0.1)

    assert len(calls) == 1
    assert first.model_dump() == second.model_dump()
    assert first is not second  # cached values are copied defensively


def test_cache_key_changes_when_the_prompt_changes(monkeypatch):
    monkeypatch.setenv("AI_RESPONSE_CACHE_TTL_SECONDS", "60")
    calls = _install_counting_model(monkeypatch, _analysis_result())

    ai_engine._invoke_structured(ai_engine.AnalysisResult, "first prompt", temperature=0.1)
    ai_engine._invoke_structured(ai_engine.AnalysisResult, "second prompt", temperature=0.1)

    assert len(calls) == 2


def test_response_cache_can_be_disabled_and_cleared(monkeypatch):
    calls = _install_counting_model(monkeypatch, _analysis_result())

    monkeypatch.setenv("AI_RESPONSE_CACHE_TTL_SECONDS", "0")
    ai_engine._invoke_structured(ai_engine.AnalysisResult, "prompt", temperature=0.1)
    ai_engine._invoke_structured(ai_engine.AnalysisResult, "prompt", temperature=0.1)
    assert len(calls) == 2

    monkeypatch.setenv("AI_RESPONSE_CACHE_TTL_SECONDS", "60")
    ai_engine.clear_model_cache()
    ai_engine._invoke_structured(ai_engine.AnalysisResult, "prompt", temperature=0.1)
    ai_engine.clear_model_cache()
    ai_engine._invoke_structured(ai_engine.AnalysisResult, "prompt", temperature=0.1)
    assert len(calls) == 4
