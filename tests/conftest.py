"""Shared pytest fixtures for Year-in-Review Analyst."""

from __future__ import annotations

import pytest

from app import create_app
from services import ai_engine


@pytest.fixture(autouse=True)
def clear_ai_client_cache():
    """Keep cached OpenAI clients from leaking between tests."""
    ai_engine.clear_model_cache()
    yield
    ai_engine.clear_model_cache()


@pytest.fixture()
def flask_app():
    application = create_app()
    application.config.update(TESTING=True)
    return application


@pytest.fixture()
def client(flask_app):
    with flask_app.test_client() as test_client:
        yield test_client


@pytest.fixture()
def sample_records():
    return [
        {
            "id": "REC-001",
            "source": "journal.md",
            "content": "2026-02-02: Protected Tuesday mornings for deep work.",
            "private": False,
        },
        {
            "id": "REC-002",
            "source": "health.txt",
            "content": "2026-03-03: Private medical appointment.",
            "private": True,
        },
        {
            "id": "REC-003",
            "source": "retro.md",
            "content": "2026-05-05: Delegated triage and approval cycles got faster.",
            "private": False,
        },
    ]
