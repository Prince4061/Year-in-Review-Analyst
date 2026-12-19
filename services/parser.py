"""Multi-format data ingestion, normalization, and privacy filtering service."""

from __future__ import annotations

import csv
import io
import json
import os
import re
from typing import Any

ALLOWED_EXTENSIONS = {".csv", ".txt", ".md", ".json"}
MAX_PROMPT_CHARS = 30_000
MAX_RECORDS = 600
MAX_UPLOAD_FILES = 20
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_LABEL_CHARS = 120

# A 2MB upload can contain a single long CSV cell. Raising the stdlib limit
# prevents csv.Error from turning a valid (if large) entry into a 500 response.
csv.field_size_limit(MAX_FILE_BYTES)


def get_extension(filename: str) -> str:
    """Return lowercase file extension including leading dot."""
    if not filename:
        return ""
    return os.path.splitext(filename.strip())[1].lower()


def is_allowed_file(filename: str) -> bool:
    """Validate file extension against the strict whitelist."""
    return get_extension(filename) in ALLOWED_EXTENSIONS


def is_truthy(value: Any) -> bool:
    """Safely interpret boolean-like values such as ``private`` flags."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "private", "y"}
    return False


# Backwards-compatible private alias for callers of the original module.
_is_truthy = is_truthy


def _clean_label(value: Any, fallback: str) -> str:
    """Keep IDs and source names on one line and within a sane length."""
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return (cleaned or fallback)[:MAX_LABEL_CHARS]


def _clean_content(value: Any) -> str:
    return str(value or "").replace("\x00", "").strip()


def _make_record(
    record_id: str,
    source: str,
    content: str,
    private: bool = False,
) -> dict[str, Any]:
    """Create a normalized record dictionary."""
    return {
        "id": _clean_label(record_id, "REC"),
        "source": _clean_label(source, "manual"),
        "content": _clean_content(content),
        "private": bool(private),
    }


def ensure_unique_record_ids(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return copies with collision-free IDs.

    Duplicate IDs make citations ambiguous and could hide a private record behind
    a public record with the same ID. Suffixes (``-2``, ``-3``) keep every record
    distinct before analysis or privacy filtering.
    """
    used: set[str] = set()
    unique: list[dict[str, Any]] = []
    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            continue
        base_id = _clean_label(record.get("id"), f"REC-{index:03d}")
        candidate = base_id
        suffix = 2
        while candidate.casefold() in used:
            candidate = f"{base_id}-{suffix}"
            suffix += 1
        used.add(candidate.casefold())
        unique.append({**record, "id": candidate})
    return unique


def parse_csv(
    text: str, source_name: str = "upload.csv", start_index: int = 1
) -> list[dict[str, Any]]:
    """Parse CSV text into normalized records."""
    records: list[dict[str, Any]] = []
    cleaned = text.strip()
    if not cleaned:
        return records

    reader = csv.DictReader(io.StringIO(cleaned))
    if not reader.fieldnames:
        return parse_text(cleaned, source_name=source_name, start_index=start_index)

    idx = start_index
    try:
        for row in reader:
            parts = []
            is_private = False
            custom_id = None
            for key, value in row.items():
                if key is None:
                    continue
                k = key.strip()
                v = (value or "").strip()
                if not v:
                    continue
                if k.lower() == "private":
                    is_private = is_truthy(v)
                    continue
                if k.lower() == "id" and not custom_id:
                    custom_id = v
                    continue
                parts.append(f"{k}: {v}")

            if not parts:
                continue

            record_id = custom_id or f"REC-{idx:03d}"
            records.append(_make_record(record_id, source_name, " | ".join(parts), is_private))
            idx += 1
    except csv.Error as exc:
        raise ValueError(
            f"Could not parse CSV file '{source_name}'. Check its formatting."
        ) from exc

    return ensure_unique_record_ids(records)


def parse_json(
    text: str, source_name: str = "upload.json", start_index: int = 1
) -> list[dict[str, Any]]:
    """Parse JSON text (array or object) into normalized records."""
    cleaned = text.strip()
    if not cleaned:
        return []

    try:
        data = json.loads(cleaned)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f"Could not parse JSON file '{source_name}'. Check its syntax.") from exc
    items: list[Any]
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        # Support common wrapper keys like {"records": [...]} or {"entries": [...]}
        for key in ("records", "entries", "items", "events", "notes", "data"):
            if key in data and isinstance(data[key], list):
                items = data[key]
                break
        else:
            items = [data]
    else:
        items = [data]

    records: list[dict[str, Any]] = []
    idx = start_index
    for item in items:
        if isinstance(item, dict):
            is_private = is_truthy(item.get("private", False))
            record_id = str(item.get("id") or f"REC-{idx:03d}")
            source = str(item.get("source") or source_name)
            if "content" in item and item["content"] is not None:
                content = str(item["content"])
            else:
                filtered = {
                    k: v for k, v in item.items() if k.lower() not in {"id", "source", "private"}
                }
                content = " | ".join(
                    f"{k}: {v}" for k, v in filtered.items() if v not in (None, "")
                )
        else:
            is_private = False
            record_id = f"REC-{idx:03d}"
            source = source_name
            content = str(item)

        if content.strip():
            records.append(_make_record(record_id, source, content, is_private))
            idx += 1

    return ensure_unique_record_ids(records)


def parse_text(
    text: str, source_name: str = "pasted_notes.txt", start_index: int = 1
) -> list[dict[str, Any]]:
    """Parse plain text or markdown notes into normalized paragraph/entry records."""
    cleaned = text.replace("\r\n", "\n").strip()
    if not cleaned:
        return []

    # Split on blank lines or markdown horizontal rules
    chunks = [
        chunk.strip()
        for chunk in re.split(r"\n\s*\n+|^\s*---+\s*$", cleaned, flags=re.MULTILINE)
        if chunk.strip()
    ]

    # If everything is one block with multiple lines, split non-empty lines when there are >= 3 lines
    if len(chunks) == 1:
        lines = [line.strip() for line in chunks[0].splitlines() if line.strip()]
        if len(lines) >= 3:
            chunks = lines

    records: list[dict[str, Any]] = []
    idx = start_index
    for chunk in chunks:
        # Collapse excessive internal whitespace while preserving readability
        normalized = re.sub(r"[ \t]+", " ", chunk)
        records.append(_make_record(f"REC-{idx:03d}", source_name, normalized, private=False))
        idx += 1

    return ensure_unique_record_ids(records)


def parse_content_by_extension(
    content: str,
    filename: str,
    start_index: int = 1,
) -> list[dict[str, Any]]:
    """Dispatch parsing based on validated file extension."""
    ext = get_extension(filename)
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type '{ext or filename}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
        )

    if ext == ".csv":
        return parse_csv(content, source_name=filename, start_index=start_index)
    if ext == ".json":
        return parse_json(content, source_name=filename, start_index=start_index)
    return parse_text(content, source_name=filename, start_index=start_index)


def normalize_records(raw_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sanitize and normalize client-supplied record objects."""
    if not isinstance(raw_records, list):
        raise ValueError("Fields 'records' must be a list of record objects.")
    if len(raw_records) > MAX_RECORDS:
        raise ValueError(f"Too many records. Maximum supported is {MAX_RECORDS} per request.")

    normalized: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_records, start=1):
        if not isinstance(item, dict):
            continue
        content = _clean_content(item.get("content"))
        if not content:
            continue
        record_id = str(item.get("id") or f"REC-{idx:03d}").strip()
        source = str(item.get("source") or "manual").strip()
        private = is_truthy(item.get("private", False))
        normalized.append(_make_record(record_id, source, content, private))
    return ensure_unique_record_ids(normalized)


def filter_public_records(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Backend-enforced privacy filter.

    Strictly removes every record marked private=True so private content never
    enters the shareable story prompt.

    Returns:
        (public_records, excluded_count)
    """
    public_records: list[dict[str, Any]] = []
    excluded_count = 0

    for record in records:
        if not isinstance(record, dict):
            continue
        if is_truthy(record.get("private", False)):
            excluded_count += 1
        else:
            public_records.append(record)

    return public_records, excluded_count


def filter_public_insights(
    insights: list[dict[str, Any]],
    private_record_ids: set[str] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Strictly remove insights marked private=True OR citing any private record ID.

    This prevents indirect privacy leaks where an insight generated during full
    analysis quotes a record that was later excluded from the shareable story.
    """
    public_insights: list[dict[str, Any]] = []
    excluded_count = 0
    blocked_ids = [rid.strip() for rid in (private_record_ids or set()) if rid and rid.strip()]
    blocked_patterns = [
        re.compile(
            rf"(?<![A-Za-z0-9_-]){re.escape(rid)}(?![A-Za-z0-9_-])",
            flags=re.IGNORECASE,
        )
        for rid in blocked_ids
    ]

    for insight in insights:
        if not isinstance(insight, dict):
            continue
        if is_truthy(insight.get("private", False)):
            excluded_count += 1
            continue

        if blocked_patterns:
            haystack = " ".join(
                [
                    str(insight.get("title", "")),
                    str(insight.get("finding", "")),
                    str(insight.get("evidence_note", "")),
                    " ".join(str(e) for e in (insight.get("evidence") or [])),
                ]
            )
            if any(pat.search(haystack) for pat in blocked_patterns):
                excluded_count += 1
                continue

        public_insights.append(insight)

    return public_insights, excluded_count


def format_records_for_prompt(
    records: list[dict[str, Any]],
    max_chars: int = MAX_PROMPT_CHARS,
) -> tuple[str, bool]:
    """Format normalized records into a character-bounded prompt block.

    Returns:
        (formatted_text, was_truncated)
    """
    if not isinstance(records, list):
        raise ValueError("Records must be a list.")

    lines: list[str] = []
    total_chars = 0
    truncated = False
    budget = max(200, int(max_chars))

    for rec in records:
        if not isinstance(rec, dict):
            continue
        content = _clean_content(rec.get("content"))
        entry = (
            f"[{_clean_label(rec.get('id'), 'REC')}] "
            f"({_clean_label(rec.get('source'), 'unknown')}): {content}"
        )
        separator = 1 if lines else 0
        remaining = budget - total_chars - separator
        if len(entry) > remaining:
            truncated = True
            # Do not let one oversized first record crowd out every other record.
            if not lines and remaining > 80:
                clipped = content[: max(0, remaining - len(entry) + len(content) - 3)]
                lines.append(
                    f"[{_clean_label(rec.get('id'), 'REC')}] "
                    f"({_clean_label(rec.get('source'), 'unknown')}): {clipped.rstrip()}..."
                )
            break
        lines.append(entry)
        total_chars += len(entry) + separator

    text = "\n".join(lines)
    if truncated:
        text += (
            "\n\n[NOTE: Additional record content was truncated to stay within "
            f"the {budget:,}-character prompt budget.]"
        )
    return text, truncated


def get_sample_year_data() -> list[dict[str, Any]]:
    """Return a rich, realistic sample dataset with gaps and sensitive entries."""
    return [
        {
            "id": "REC-001",
            "source": "journal_jan.md",
            "content": "2026-01-14: Kicked off Q1 determined to ship the analytics platform v2. Worked 11-hour days for two weeks straight; felt energized by momentum.",
            "private": False,
        },
        {
            "id": "REC-002",
            "source": "calendar_log.csv",
            "content": "2026-02-08: Meetings jumped to 26 hrs/week. Deep work blocks dropped below 6 hrs/week. Started skipping morning walks.",
            "private": False,
        },
        {
            "id": "REC-003",
            "source": "journal_feb.md",
            "content": "2026-02-22: Delivered the v2 client demo. Leadership praised the clarity of our metrics pipeline, and two teams asked to adopt it.",
            "private": False,
        },
        {
            "id": "REC-004",
            "source": "health_note.txt",
            "content": "2026-03-03: Doctor visit — elevated blood pressure and sleep averaging 5.2 hrs. Recommended reducing caffeine and late-night screen time.",
            "private": True,
        },
        {
            "id": "REC-005",
            "source": "journal_mar.md",
            "content": "2026-03-19: Took my first full 4-day disconnect weekend. Came back with clearer priorities and immediately cancelled 5 recurring status meetings.",
            "private": False,
        },
        {
            "id": "REC-006",
            "source": "project_retro.md",
            "content": "2026-04-12: Turned point — promoted Priya to co-lead weekly sprint triage. My context switching fell sharply and team velocity increased 22%.",
            "private": False,
        },
        {
            "id": "REC-007",
            "source": "expenses.csv",
            "content": "2026-04-28: Dining/takeout spend spiked to $640 this month (2x baseline), mostly weekday dinners after 8:30 PM.",
            "private": False,
        },
        {
            "id": "REC-008",
            "source": "finance_private.csv",
            "content": "2026-05-05: Emergency car repair $2,400 and unexpected dental bill $1,100 pulled from savings buffer.",
            "private": True,
        },
        {
            "id": "REC-009",
            "source": "journal_aug.md",
            "content": "2026-08-17: Note — barely journaled during May, June, and July. No calendar exports saved for summer either; hard to tell what drove energy levels then.",
            "private": False,
        },
        {
            "id": "REC-010",
            "source": "team_conflict.txt",
            "content": "2026-09-09: Heated 1:1 with senior stakeholder over roadmap scope. Felt blindsided and spent two sleepless nights drafting a rebuttal.",
            "private": True,
        },
        {
            "id": "REC-011",
            "source": "project_retro.md",
            "content": "2026-09-24: Started writing a 1-page pre-read before every cross-team meeting. Approval cycles dropped from 3 weeks to 4 days.",
            "private": False,
        },
        {
            "id": "REC-012",
            "source": "learning_log.json",
            "content": "2026-10-15: Completed an internal workshop on LangChain & multi-agent workflows. Built a working prototype over one focused weekend.",
            "private": False,
        },
        {
            "id": "REC-013",
            "source": "expenses.csv",
            "content": "2026-10-30: Takeout spend dropped back down to $290 after batch-cooking on Sundays for three consecutive weeks.",
            "private": False,
        },
        {
            "id": "REC-014",
            "source": "journal_nov.md",
            "content": "2026-11-18: Spoke at the local AI builders meetup (first public talk in 3 years). Energized by Q&A and made two great peer connections.",
            "private": False,
        },
        {
            "id": "REC-015",
            "source": "retro_dec.md",
            "content": "2026-12-05: Year-end reflection — best work happened whenever I protected Tue/Thu mornings for deep work and delegated routine triage. Still unsure whether Q3 hobbies stayed consistent (no logs).",
            "private": False,
        },
    ]
