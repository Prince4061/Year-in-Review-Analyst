"""Flask API, security-header, and accessible-markup tests."""

from __future__ import annotations

import io
from html.parser import HTMLParser

from werkzeug.datastructures import MultiDict

import app as app_module
from app import _env_flag
from services import ai_engine


class _MarkupAudit(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.label_targets: list[str] = []
        self.described_by: list[str] = []
        self.labelled_by: list[str] = []
        self.controls_without_id: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        attributes = dict(attrs)
        if attributes.get("id"):
            self.ids.append(attributes["id"])
        if tag == "label" and attributes.get("for"):
            self.label_targets.append(attributes["for"])
        if tag in {"input", "textarea", "select"} and not attributes.get("id"):
            self.controls_without_id.append(tag)
        self.described_by.extend((attributes.get("aria-describedby") or "").split())
        self.labelled_by.extend((attributes.get("aria-labelledby") or "").split())


def _markup_audit(html: str) -> _MarkupAudit:
    parser = _MarkupAudit()
    parser.feed(html)
    return parser


def _post_records(client, records):
    return client.post("/api/analyze", json={"records": records})


FRONTEND_SCRIPTS = (
    "/static/js/core.js",
    "/static/js/render.js",
    "/static/app.js",
)


def _frontend_js(client) -> str:
    return "\n".join(client.get(path).get_data(as_text=True) for path in FRONTEND_SCRIPTS)


# ---------------------------------------------------------------------------
# Public pages and assets
# ---------------------------------------------------------------------------


def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_index_renders_semantic_accessible_html(client):
    response = client.get("/")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert '<html lang="en">' in html
    assert '<main id="main-content" tabindex="-1"' in html
    assert 'aria-live="polite"' in html
    assert "Skip to main content" in html
    assert "Year-in-Review Analyst" in html
    assert 'href="/static/styles.css?v=' in html
    for script in FRONTEND_SCRIPTS:
        assert f'src="{script}?v=' in html
    assert "DeepAgents" not in html
    assert "cdn.tailwindcss.com" not in html


def test_index_has_no_inline_script_or_style(client):
    html = client.get("/").get_data(as_text=True)

    assert "<script>" not in html
    assert "<style>" not in html
    assert "onclick=" not in html
    assert "style=" not in html


def test_index_ids_are_unique_and_aria_references_resolve(client):
    audit = _markup_audit(client.get("/").get_data(as_text=True))

    assert audit.controls_without_id == []
    assert len(audit.ids) == len(set(audit.ids))
    ids = set(audit.ids)
    assert set(audit.label_targets) <= ids
    assert set(audit.described_by) <= ids
    assert set(audit.labelled_by) <= ids


def test_static_assets_are_served_locally(client):
    css = client.get("/static/styles.css")

    for script in FRONTEND_SCRIPTS:
        js = client.get(script)
        assert js.status_code == 200
        assert "javascript" in js.content_type
    assert css.status_code == 200
    assert "css" in css.content_type
    assert len(css.get_data()) > 10_000


def test_frontend_uses_text_only_rendering(client):
    script = _frontend_js(client)

    assert "innerHTML" not in script
    assert "textContent" in script
    assert "fetch(" in script


def test_frontend_handles_reduced_motion_and_loading_states(client):
    script = _frontend_js(client)
    markup = client.get("/").get_data(as_text=True)

    assert "prefers-reduced-motion" in script
    assert "aria-busy" in script
    assert "sessionStorage" in script
    assert "restoreSession" in script
    assert 'aria-busy="false"' in markup
    assert 'role="log"' in markup


# ---------------------------------------------------------------------------
# Security headers and cache policy
# ---------------------------------------------------------------------------


def test_security_headers(client):
    response = client.get("/")
    csp = response.headers["Content-Security-Policy"]

    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "object-src 'none'" in csp
    assert "script-src 'self'" in csp
    assert "style-src 'self'" in csp
    assert "unsafe-inline" not in csp
    assert "unsafe-eval" not in csp
    assert "http://" not in csp
    assert "https://" not in csp
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "camera=()" in response.headers["Permissions-Policy"]
    assert response.headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"


def test_static_assets_also_receive_security_headers(client):
    response = client.get("/static/app.js")

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]


def test_hsts_is_only_sent_over_https(client):
    http_response = client.get("/")
    https_response = client.get("/", base_url="https://localhost")

    assert "Strict-Transport-Security" not in http_response.headers
    assert "max-age=31536000" in https_response.headers["Strict-Transport-Security"]


def test_api_and_html_responses_are_not_cached(client):
    assert client.get("/api/health").headers["Cache-Control"] == "no-store"
    assert client.get("/").headers["Cache-Control"] == "no-store"


def test_missing_api_route_returns_json(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.is_json
    assert "error" in response.get_json()


def test_wrong_method_returns_json(client):
    response = client.get("/api/analyze")
    assert response.status_code == 405
    assert response.is_json
    assert "error" in response.get_json()


# ---------------------------------------------------------------------------
# Parsing endpoint
# ---------------------------------------------------------------------------


def test_api_sample_endpoint(client):
    response = client.get("/api/sample")
    data = response.get_json()

    assert response.status_code == 200
    assert data["count"] == len(data["records"])
    assert data["count"] >= 10


def test_api_parse_rejects_disallowed_extension(client):
    response = client.post(
        "/api/parse",
        data={"files": (io.BytesIO(b"print('hi')"), "bad.py")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert "Unsupported file" in response.get_json()["error"]


def test_api_parse_rejects_disallowed_extension_in_json_payload(client):
    response = client.post(
        "/api/parse",
        json={"pasted_text": "print('hi')", "filename": "bad.py"},
    )
    assert response.status_code == 400
    assert "Unsupported file" in response.get_json()["error"]


def test_api_parse_accepts_csv_upload_and_pasted_text(client):
    csv_bytes = b"id,note,private\nR1,Finished course,false\nR2,Private therapy note,true\n"
    response = client.post(
        "/api/parse",
        data={
            "files": (io.BytesIO(csv_bytes), "year.csv"),
            "pasted_text": "2026-12-01: Built an AI app.",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    data = response.get_json()
    assert data["count"] == 3
    assert data["records"][1]["private"] is True
    assert data["warnings"] == []


def test_api_parse_deduplicates_ids_across_files(client):
    files = MultiDict(
        [
            ("files", (io.BytesIO(b"id,note\nC1,First file\n"), "one.csv")),
            ("files", (io.BytesIO(b"id,note\nC1,Second file\n"), "two.csv")),
        ]
    )
    response = client.post("/api/parse", data=files, content_type="multipart/form-data")

    assert response.status_code == 200
    records = response.get_json()["records"]
    assert [record["id"] for record in records] == ["C1", "C1-2"]


def test_api_parse_json_notes(client):
    response = client.post(
        "/api/parse",
        json={"pasted_text": "2026-01-01: First.\n\n2026-02-01: Second.", "filename": "notes.md"},
    )

    assert response.status_code == 200
    assert response.get_json()["count"] == 2


def test_api_parse_reports_invalid_json_file(client):
    response = client.post(
        "/api/parse",
        json={"pasted_text": "{broken", "filename": "events.json"},
    )

    assert response.status_code == 400
    assert "Could not parse JSON" in response.get_json()["error"]


def test_api_parse_warns_about_empty_files_and_keeps_other_records(client):
    response = client.post(
        "/api/parse",
        data={
            "files": (io.BytesIO(b""), "empty.txt"),
            "pasted_text": "2026-01-01: Still parsed.",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    data = response.get_json()
    assert data["count"] == 1
    assert any("Skipped empty file" in warning for warning in data["warnings"])


def test_api_parse_rejects_empty_input(client):
    response = client.post("/api/parse", data={}, content_type="multipart/form-data")
    assert response.status_code == 400
    assert "No readable records" in response.get_json()["error"]


def test_api_parse_rejects_non_object_json(client):
    response = client.post("/api/parse", json=["not", "an", "object"])
    assert response.status_code == 400
    assert "JSON object" in response.get_json()["error"]


def test_api_parse_rejects_too_many_files(client):
    payload = MultiDict(
        [("files", (io.BytesIO(b"note"), f"notes-{index}.txt")) for index in range(21)]
    )
    response = client.post("/api/parse", data=payload, content_type="multipart/form-data")

    assert response.status_code == 400
    assert "Too many files" in response.get_json()["error"]


def test_api_parse_rejects_oversized_request(client):
    response = client.post(
        "/api/parse",
        data={"files": (io.BytesIO(b"x" * (2 * 1024 * 1024 + 10)), "huge.txt")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 413
    assert response.is_json
    assert "2MB" in response.get_json()["error"]


def test_api_parse_rejects_more_than_max_records(client):
    pasted = "\n\n".join(f"2026-01-01: Entry {index}" for index in range(601))
    response = client.post("/api/parse", json={"pasted_text": pasted})

    assert response.status_code == 400
    assert "Too many records" in response.get_json()["error"]


# ---------------------------------------------------------------------------
# Analyze endpoint
# ---------------------------------------------------------------------------


def test_api_analyze_requires_records(client):
    response = _post_records(client, [])
    assert response.status_code == 400
    assert "at least one record" in response.get_json()["error"]


def test_api_analyze_rejects_non_list_records(client):
    response = _post_records(client, {"id": "REC-1", "content": "Not a list"})
    assert response.status_code == 400
    assert "must be a list" in response.get_json()["error"]


def test_api_analyze_normalizes_records_and_returns_agent_output(client, monkeypatch):
    captured = {}

    def fake_analysis(records):
        captured["records"] = records
        return {
            "summary": "Grounded summary",
            "insights": [],
            "thin_evidence_areas": [],
            "truncated": False,
            "agent": "orchestrator -> evidence-analyst",
        }

    monkeypatch.setattr(app_module, "run_evidence_analysis", fake_analysis)
    response = _post_records(
        client,
        [
            {"id": "C1", "source": "a\nb", "content": "First\x00 entry"},
            {"id": "C1", "content": "Second entry", "private": "yes"},
            {"content": "   "},
        ],
    )

    assert response.status_code == 200
    assert response.get_json()["summary"] == "Grounded summary"
    assert [record["id"] for record in captured["records"]] == ["C1", "C1-2"]
    assert captured["records"][0]["content"] == "First entry"
    assert captured["records"][1]["private"] is True


def test_api_analyze_returns_503_when_api_key_is_missing(client, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "")
    ai_engine.clear_model_cache()

    response = _post_records(client, [{"id": "REC-1", "content": "A real note"}])

    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.get_json()["error"]


def test_api_analyze_returns_safe_service_error(client, monkeypatch):
    def fake_analysis(_records):
        raise app_module.AIServiceError("The AI service could not complete this request.")

    monkeypatch.setattr(app_module, "run_evidence_analysis", fake_analysis)
    response = _post_records(client, [{"id": "REC-1", "content": "A real note"}])

    assert response.status_code == 503
    assert response.get_json()["error"] == "The AI service could not complete this request."


def test_api_analyze_does_not_leak_unexpected_exception_details(client, monkeypatch):
    def fake_analysis(_records):
        raise RuntimeError("provider-secret-detail")

    monkeypatch.setattr(app_module, "run_evidence_analysis", fake_analysis)
    response = _post_records(client, [{"id": "REC-1", "content": "A real note"}])

    assert response.status_code == 500
    body = response.get_data(as_text=True)
    assert "provider-secret-detail" not in body
    assert "unexpected server error" in response.get_json()["error"].lower()


# ---------------------------------------------------------------------------
# Chat endpoint
# ---------------------------------------------------------------------------


def test_api_chat_requires_records(client):
    response = client.post("/api/chat", json={"records": [], "question": "Why?"})
    assert response.status_code == 400
    assert "records" in response.get_json()["error"]


def test_api_chat_requires_question(client):
    response = client.post(
        "/api/chat",
        json={"records": [{"id": "REC-1", "content": "Note"}], "question": ""},
    )
    assert response.status_code == 400
    assert "question" in response.get_json()["error"]


def test_api_chat_validates_field_types(client):
    records = [{"id": "REC-1", "content": "Note"}]

    non_string_question = client.post(
        "/api/chat",
        json={"records": records, "question": {"not": "text"}},
    )
    invalid_insights = client.post(
        "/api/chat",
        json={"records": records, "question": "Why?", "insights": "not a list"},
    )
    invalid_target = client.post(
        "/api/chat",
        json={"records": records, "question": "Why?", "target_insight": "not an object"},
    )

    assert non_string_question.status_code == 400
    assert "must be a string" in non_string_question.get_json()["error"]
    assert invalid_insights.status_code == 400
    assert "must be a list" in invalid_insights.get_json()["error"]
    assert invalid_target.status_code == 400
    assert "object or null" in invalid_target.get_json()["error"]


def test_api_chat_rejects_overlong_questions(client):
    response = client.post(
        "/api/chat",
        json={
            "records": [{"id": "REC-1", "content": "Note"}],
            "question": "x" * 2001,
        },
    )
    assert response.status_code == 400
    assert "characters or fewer" in response.get_json()["error"]


def test_api_chat_delegates_normalized_inputs(client, monkeypatch):
    captured = {}

    def fake_chat(**kwargs):
        captured.update(kwargs)
        return {
            "answer": "February was the hardest month.",
            "citations": ["REC-1"],
            "confidence": "High",
            "updated_insight": None,
            "agent": "orchestrator -> challenge-coach",
        }

    monkeypatch.setattr(app_module, "run_challenge_chat", fake_chat)
    response = client.post(
        "/api/chat",
        json={
            "records": [{"id": "REC-1", "content": "A note", "source": "a\nb"}],
            "insights": [{"id": "INS-1"}],
            "question": "Which month was hardest?",
            "history": [{"role": "user", "content": "Earlier"}],
            "target_insight": {"id": "INS-1"},
        },
    )

    assert response.status_code == 200
    assert response.get_json()["confidence"] == "High"
    assert captured["records"][0]["source"] == "a b"
    assert captured["question"] == "Which month was hardest?"
    assert captured["insights"] == [{"id": "INS-1"}]
    assert captured["target_insight"] == {"id": "INS-1"}


# ---------------------------------------------------------------------------
# Export endpoint
# ---------------------------------------------------------------------------


def test_api_export_requires_records(client):
    response = client.post("/api/export", json={"records": []})
    assert response.status_code == 400
    assert "No records" in response.get_json()["error"]


def test_api_export_delegates_summary_and_insights(client, monkeypatch):
    captured = {}

    def fake_export(**kwargs):
        captured.update(kwargs)
        return {
            "plan": {"theme": "Focused"},
            "story": {"title": "Story", "markdown": "# Story"},
            "privacy": {"total_excluded": 1},
            "agent": "orchestrator -> plan-story-writer",
        }

    monkeypatch.setattr(app_module, "run_export_plan_and_story", fake_export)
    response = client.post(
        "/api/export",
        json={
            "records": [{"id": "REC-1", "content": "A note"}],
            "insights": [{"id": "INS-1"}],
            "summary": "A summary",
        },
    )

    assert response.status_code == 200
    data = response.get_json()
    assert data["plan"]["theme"] == "Focused"
    assert data["privacy"]["total_excluded"] == 1
    assert captured["records"][0]["id"] == "REC-1"
    assert captured["summary"] == "A summary"
    assert captured["insights"] == [{"id": "INS-1"}]


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------


def test_flask_debug_defaults_to_off(monkeypatch):
    monkeypatch.delenv("FLASK_DEBUG", raising=False)
    assert _env_flag("FLASK_DEBUG", default=False) is False

    monkeypatch.setenv("FLASK_DEBUG", "false")
    assert _env_flag("FLASK_DEBUG", default=False) is False

    monkeypatch.setenv("FLASK_DEBUG", "true")
    assert _env_flag("FLASK_DEBUG", default=False) is True


def test_templates_do_not_claim_the_removed_framework(client):
    markup = client.get("/").get_data(as_text=True)
    script = _frontend_js(client)

    assert "DeepAgents" not in markup
    assert "deep_agent" not in script.lower()
    assert "orchestrator -> evidence-analyst" in script
