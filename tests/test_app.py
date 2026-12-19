"""Automated pytest suite for Year-in-Review Analyst."""

from __future__ import annotations

import io
import json

import pytest

from app import create_app
from services.parser import (
    MAX_PROMPT_CHARS,
    filter_public_insights,
    filter_public_records,
    format_records_for_prompt,
    get_sample_year_data,
    is_allowed_file,
    parse_csv,
    parse_json,
    parse_text,
)


@pytest.fixture()
def client():
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Parser & Extension Validation Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "filename,expected",
    [
        ("journal.md", True),
        ("notes.txt", True),
        ("expenses.csv", True),
        ("events.JSON", True),
        ("script.py", False),
        ("malware.exe", False),
        ("report.pdf", False),
        ("noextension", False),
        ("", False),
    ],
)
def test_extension_whitelist(filename: str, expected: bool):
    assert is_allowed_file(filename) is expected


def test_parse_csv_with_privacy_flag():
    csv_text = (
        "id,date,note,private\n"
        "C1,2026-01-10,Shipped v2 launch,false\n"
        "C2,2026-02-14,Doctor appointment,true\n"
    )
    records = parse_csv(csv_text, source_name="log.csv")
    assert len(records) == 2
    assert records[0]["id"] == "C1"
    assert records[0]["private"] is False
    assert "Shipped v2 launch" in records[0]["content"]
    assert records[1]["id"] == "C2"
    assert records[1]["private"] is True


def test_parse_json_records():
    raw = json.dumps(
        {
            "entries": [
                {"id": "J1", "content": "Started morning walks", "private": False},
                {"id": "J2", "content": "Private salary review", "private": True},
            ]
        }
    )
    records = parse_json(raw, source_name="events.json")
    assert len(records) == 2
    assert records[0]["id"] == "J1"
    assert records[1]["private"] is True


def test_parse_text_splits_paragraphs():
    text = "2026-01-01: First entry.\n\n2026-02-01: Second entry.\n\n2026-03-01: Third entry."
    records = parse_text(text, source_name="notes.txt")
    assert len(records) == 3
    assert records[0]["id"] == "REC-001"
    assert records[2]["content"] == "2026-03-01: Third entry."


# ---------------------------------------------------------------------------
# Backend-Enforced Privacy Filter Tests
# ---------------------------------------------------------------------------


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
    assert [r["id"] for r in public_records] == ["1", "5"]


def test_filter_public_insights_excludes_private():
    insights = [
        {"id": "INS-1", "title": "Deep work mornings", "private": False},
        {"id": "INS-2", "title": "Personal health dip", "private": True},
    ]
    public_insights, excluded = filter_public_insights(insights)
    assert excluded == 1
    assert len(public_insights) == 1
    assert public_insights[0]["id"] == "INS-1"


def test_filter_public_insights_blocks_indirect_private_record_leaks():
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
            "evidence": ["REC-004 (2026-03-03): Doctor visit"],
            "private": False,
        },
    ]
    public_insights, excluded = filter_public_insights(insights, private_record_ids={"REC-004"})
    assert excluded == 1
    assert [i["id"] for i in public_insights] == ["INS-1"]


def test_format_records_respects_30k_char_budget():
    big_records = [
        {"id": f"REC-{i:03d}", "source": "log.txt", "content": "A" * 1000}
        for i in range(1, 50)
    ]
    formatted, truncated = format_records_for_prompt(big_records, max_chars=MAX_PROMPT_CHARS)
    assert truncated is True
    assert "truncated" in formatted.lower()
    assert len(formatted) < MAX_PROMPT_CHARS + 300


def test_sample_data_has_private_and_public_items():
    sample = get_sample_year_data()
    public_records, excluded = filter_public_records(sample)
    assert len(sample) >= 10
    assert excluded >= 2
    assert len(public_records) == len(sample) - excluded


# ---------------------------------------------------------------------------
# Flask API Endpoint Tests
# ---------------------------------------------------------------------------


def test_health_endpoint(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.get_json() == {"status": "ok"}


def test_index_renders_semantic_html(client):
    res = client.get("/")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert "<main" in html
    assert 'aria-live="polite"' in html
    assert "Year-in-Review Analyst" in html


def test_api_sample_endpoint(client):
    res = client.get("/api/sample")
    assert res.status_code == 200
    data = res.get_json()
    assert data["count"] == len(data["records"])
    assert data["count"] >= 10


def test_api_parse_rejects_disallowed_extension(client):
    res = client.post(
        "/api/parse",
        data={"files": (io.BytesIO(b"print('hi')"), "bad.py")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 400
    assert "Unsupported file" in res.get_json()["error"]


def test_api_parse_accepts_csv_upload_and_pasted_text(client):
    csv_bytes = b"id,note,private\nR1,Finished course,false\nR2,Private therapy note,true\n"
    res = client.post(
        "/api/parse",
        data={
            "files": (io.BytesIO(csv_bytes), "year.csv"),
            "pasted_text": "2026-12-01: Built an AI app.",
        },
        content_type="multipart/form-data",
    )
    assert res.status_code == 200
    data = res.get_json()
    assert data["count"] == 3
    assert data["records"][1]["private"] is True


def test_api_analyze_requires_records(client):
    res = client.post("/api/analyze", json={"records": []})
    assert res.status_code == 400


def test_api_chat_requires_question(client):
    res = client.post(
        "/api/chat",
        json={"records": [{"id": "REC-1", "content": "Note"}], "question": ""},
    )
    assert res.status_code == 400


def test_api_export_requires_records(client):
    res = client.post("/api/export", json={"records": []})
    assert res.status_code == 400
