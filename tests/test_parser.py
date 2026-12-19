"""Parser, normalization, prompt-budget, and privacy-filter tests."""

from __future__ import annotations

import json

import pytest

from services.parser import (
    MAX_PROMPT_CHARS,
    MAX_RECORDS,
    ensure_unique_record_ids,
    filter_public_insights,
    filter_public_records,
    format_records_for_prompt,
    get_sample_year_data,
    is_allowed_file,
    normalize_records,
    parse_content_by_extension,
    parse_csv,
    parse_json,
    parse_text,
)


@pytest.mark.parametrize(
    "filename,expected",
    [
        ("journal.md", True),
        ("notes.txt", True),
        ("expenses.csv", True),
        ("events.JSON", True),
        ("report.final.md", True),
        ("script.py", False),
        ("malware.exe", False),
        ("report.pdf", False),
        ("noextension", False),
        ("", False),
        ("archive.csv.exe", False),
    ],
)
def test_extension_whitelist(filename: str, expected: bool):
    assert is_allowed_file(filename) is expected


def test_parse_csv_keeps_custom_ids_and_privacy_flags():
    csv_text = "id,date,note,private\nC1,2026-01-10,Shipped v2 launch,false\nC2,2026-02-14,Doctor appointment,true\n"
    records = parse_csv(csv_text, source_name="log.csv")

    assert len(records) == 2
    assert records[0]["id"] == "C1"
    assert records[0]["private"] is False
    assert "Shipped v2 launch" in records[0]["content"]
    assert records[1]["id"] == "C2"
    assert records[1]["private"] is True


def test_parse_csv_deduplicates_ids_and_honors_string_booleans():
    csv_text = (
        "id,note,private\n"
        "C1,First version,no\n"
        "C1,Second version,YES\n"
        ",Third version,private\n"
    )
    records = parse_csv(csv_text, source_name="log.csv", start_index=5)

    assert [record["id"] for record in records] == ["C1", "C1-2", "REC-007"]
    assert [record["private"] for record in records] == [False, True, True]


def test_parse_csv_handles_large_cells():
    big_note = "x" * 150_000
    records = parse_csv(f"id,note\nBIG,{big_note}\n", source_name="big.csv")
    assert len(records) == 1
    assert len(records[0]["content"]) > 150_000


def test_parse_json_record_wrapper_and_privacy():
    raw = json.dumps(
        {
            "entries": [
                {"id": "J1", "content": "Started morning walks", "private": False},
                {"id": "J2", "content": "Private salary review", "private": True},
                {"id": "J3", "date": "2026-01-01", "note": "Structured fields", "private": "0"},
            ]
        }
    )
    records = parse_json(raw, source_name="events.json")

    assert [record["id"] for record in records] == ["J1", "J2", "J3"]
    assert records[1]["private"] is True
    assert "date: 2026-01-01" in records[2]["content"]
    assert records[2]["private"] is False


def test_parse_json_rejects_invalid_syntax_as_value_error():
    with pytest.raises(ValueError, match="Could not parse JSON"):
        parse_json("{broken", source_name="bad.json")


def test_parse_text_splits_paragraphs_and_horizontal_rules():
    text = "2026-01-01: First entry.\r\n\r\n2026-02-01: Second entry.\r\n---\r\n2026-03-01: Third entry."
    records = parse_text(text, source_name="notes.txt")

    assert len(records) == 3
    assert records[0]["id"] == "REC-001"
    assert records[2]["content"] == "2026-03-01: Third entry."


def test_parse_text_splits_single_block_with_multiple_lines():
    records = parse_text("Line one\nLine two\nLine three", source_name="notes.txt")
    assert [record["content"] for record in records] == [
        "Line one",
        "Line two",
        "Line three",
    ]


def test_parse_content_dispatch_rejects_unknown_extensions():
    with pytest.raises(ValueError, match="Unsupported file type"):
        parse_content_by_extension("x", filename="notes.exe")


def test_ensure_unique_record_ids_suffixes_collisions_case_insensitively():
    records = [
        {"id": "Rec-1", "content": "a"},
        {"id": "REC-1", "content": "b"},
        {"id": "REC-1-2", "content": "c"},
        {"content": "d"},
    ]
    unique = ensure_unique_record_ids(records)

    assert [record["id"] for record in unique] == ["Rec-1", "REC-1-2", "REC-1-2-2", "REC-004"]
    assert records[1]["id"] == "REC-1"  # originals are not mutated


def test_normalize_records_sanitizes_and_deduplicates():
    normalized = normalize_records(
        [
            {"id": "C1", "source": "a\nb", "content": "First\x00 entry", "private": "yes"},
            {"id": "C1", "content": "Second entry", "private": 1},
            {"id": "", "content": "   "},
            "not-an-object",
            {"content": "No explicit ID"},
        ]
    )

    assert [record["id"] for record in normalized] == ["C1", "C1-2", "REC-005"]
    assert normalized[0]["source"] == "a b"
    assert normalized[0]["content"] == "First entry"
    assert normalized[0]["private"] is True
    assert normalized[1]["private"] is True


def test_normalize_records_rejects_non_lists_and_oversized_collections():
    with pytest.raises(ValueError, match="must be a list"):
        normalize_records({"id": "REC-1", "content": "not a list"})

    with pytest.raises(ValueError, match="Too many records"):
        normalize_records([{"content": "x"}] * (MAX_RECORDS + 1))


def test_filter_public_records_excludes_all_private_variants():
    records = [
        {"id": "1", "content": "Public note", "private": False},
        {"id": "2", "content": "Medical note", "private": True},
        {"id": "3", "content": "Salary note", "private": "true"},
        {"id": "4", "content": "Conflict note", "private": 1},
        {"id": "5", "content": "Another public note"},
    ]
    public_records, excluded = filter_public_records(records)

    assert excluded == 3
    assert [record["id"] for record in public_records] == ["1", "5"]


def test_filter_public_insights_excludes_private_flag():
    insights = [
        {"id": "INS-1", "title": "Deep work mornings", "private": False},
        {"id": "INS-2", "title": "Personal health dip", "private": True},
    ]
    public_insights, excluded = filter_public_insights(insights)

    assert excluded == 1
    assert [insight["id"] for insight in public_insights] == ["INS-1"]


def test_filter_public_insights_blocks_indirect_and_case_insensitive_leaks():
    insights = [
        {
            "id": "INS-1",
            "title": "Deep work mornings",
            "finding": "Protected mornings boosted velocity.",
            "evidence": ["REC-006 (2026-04-12): Velocity increased 22%"],
            "private": False,
        },
        {
            "id": "INS-2",
            "title": "Stress and sleep warning",
            "finding": "Elevated blood pressure reported during intense sprints.",
            "evidence": ["rec-004 (2026-03-03): Doctor visit"],
            "private": False,
        },
        {
            "id": "INS-3",
            "title": "A longer but unrelated ID",
            "finding": "An unrelated evidence string.",
            "evidence": ["REC-0042"],
            "private": False,
        },
    ]
    public_insights, excluded = filter_public_insights(insights, private_record_ids={"REC-004"})

    assert excluded == 1
    assert [insight["id"] for insight in public_insights] == ["INS-1", "INS-3"]


def test_format_records_respects_30k_char_budget():
    big_records = [
        {"id": f"REC-{i:03d}", "source": "log.txt", "content": "A" * 1000}
        for i in range(1, 50)
    ]
    formatted, truncated = format_records_for_prompt(big_records, max_chars=MAX_PROMPT_CHARS)

    assert truncated is True
    assert "truncated" in formatted.lower()
    assert len(formatted) < MAX_PROMPT_CHARS + 300


def test_format_records_clips_an_oversized_first_record_instead_of_dropping_everything():
    records = [
        {"id": "BIG", "source": "log.txt", "content": "A" * 5_000},
        {"id": "SMALL", "source": "log.txt", "content": "This will not fit"},
    ]
    formatted, truncated = format_records_for_prompt(records, max_chars=200)

    assert truncated is True
    assert "[BIG]" in formatted
    assert "[SMALL]" not in formatted
    assert len(formatted) < 400


def test_format_records_under_budget_is_not_truncated():
    records = [{"id": "R1", "source": "log.txt", "content": "A small note"}]
    formatted, truncated = format_records_for_prompt(records, max_chars=MAX_PROMPT_CHARS)

    assert truncated is False
    assert formatted == "[R1] (log.txt): A small note"


def test_sample_data_has_private_and_public_items():
    sample = get_sample_year_data()
    public_records, excluded = filter_public_records(sample)

    assert len(sample) >= 10
    assert excluded >= 2
    assert len(public_records) == len(sample) - excluded
