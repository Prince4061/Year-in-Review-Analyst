"""Flask backend for Year-in-Review Analyst."""

from __future__ import annotations

import os
from datetime import timedelta
from typing import Any

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from services.ai_engine import (
    AIConfigurationError,
    AIServiceError,
    run_challenge_chat,
    run_evidence_analysis,
    run_export_plan_and_story,
)
from services.parser import (
    ALLOWED_EXTENSIONS,
    MAX_FILE_BYTES,
    MAX_RECORDS,
    MAX_UPLOAD_FILES,
    ensure_unique_record_ids,
    get_sample_year_data,
    is_allowed_file,
    normalize_records,
    parse_content_by_extension,
    parse_text,
)

load_dotenv()

_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "base-uri 'self'; "
    "connect-src 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "img-src 'self' data:; "
    "object-src 'none'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "font-src 'self' data:"
)
_UNEXPECTED_ERROR = "An unexpected server error occurred. Please try again."


def _json_error(message: str, status: int):
    return jsonify({"error": message}), status


def _json_object() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValueError("Request body must be a JSON object.")
    return payload


def _text_field(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"Field '{key}' must be a string.")
    return value.strip()


def _list_field(payload: dict[str, Any], key: str, *, max_items: int = 500) -> list[Any]:
    value = payload.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"Field '{key}' must be a list.")
    if len(value) > max_items:
        raise ValueError(f"Field '{key}' has too many items (maximum {max_items}).")
    return value


def _unsupported_extension(filename: str) -> ValueError:
    allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
    return ValueError(f"Unsupported file '{filename}'. Allowed extensions: {allowed}.")


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def create_app() -> Flask:
    """Build the Flask application with validated routes and security headers."""
    app = Flask(__name__)
    app.config.update(
        MAX_CONTENT_LENGTH=MAX_FILE_BYTES,
        MAX_FORM_MEMORY_SIZE=MAX_FILE_BYTES,
        MAX_FORM_PARTS=MAX_UPLOAD_FILES + 10,
        SEND_FILE_MAX_AGE_DEFAULT=timedelta(days=7),
    )
    app.json.sort_keys = False

    # Cache-bust local assets whenever the deployed files change.
    static_root = app.static_folder or "static"
    versioned_assets = (
        "styles.css",
        "app.js",
        "js/core.js",
        "js/render.js",
        "favicon.svg",
    )
    try:
        asset_version = str(
            int(
                max(
                    os.path.getmtime(os.path.join(static_root, name))
                    for name in versioned_assets
                    if os.path.exists(os.path.join(static_root, name))
                )
            )
        )
    except ValueError:
        asset_version = "1"

    def unexpected_error():
        app.logger.exception("Unexpected API failure")
        return _json_error(_UNEXPECTED_ERROR, 500)

    def ai_error(exc: Exception):
        if isinstance(exc, AIConfigurationError):
            app.logger.error("AI configuration error: %s", exc)
            return _json_error(str(exc), 503)
        if isinstance(exc, AIServiceError):
            app.logger.warning("GenAI service error: %s", exc)
            return _json_error(str(exc), 503)
        return unexpected_error()

    def records_from(payload: dict[str, Any]) -> list[dict[str, Any]]:
        return normalize_records(_list_field(payload, "records", max_items=MAX_RECORDS))

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("Content-Security-Policy", _CONTENT_SECURITY_POLICY)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=()",
        )
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        if request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        # Analysis, chat, and story responses can contain personal data.
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif response.mimetype == "text/html":
            # Always fetch the latest markup after a deployment.
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(RequestEntityTooLarge)
    def handle_file_too_large(_err: RequestEntityTooLarge):
        return _json_error(
            "Request exceeds the 2MB maximum size limit. Reduce your upload or notes and try again.",
            413,
        )

    @app.errorhandler(HTTPException)
    def handle_http_exception(exc: HTTPException):
        if request.path.startswith("/api/"):
            return _json_error(exc.description or "Request failed.", exc.code or 500)
        return exc

    @app.route("/", methods=["GET"])
    def index():
        """Render the single-page UI."""
        return render_template("index.html", asset_version=asset_version)

    @app.route("/api/health", methods=["GET"])
    def health():
        """Liveness probe for local checks and Render."""
        return jsonify({"status": "ok"})

    @app.route("/api/sample", methods=["GET"])
    def sample_data():
        """Return the demo dataset with public and private records."""
        records = get_sample_year_data()
        return jsonify({"records": records, "count": len(records)})

    @app.route("/api/parse", methods=["POST"])
    def parse_input():
        """Parse uploads and pasted notes into unique, normalized records."""
        warnings: list[str] = []
        records: list[dict[str, Any]] = []

        try:
            if request.mimetype == "multipart/form-data":
                files = request.files.getlist("files")
                if not files and "file" in request.files:
                    files = [request.files["file"]]
                if len(files) > MAX_UPLOAD_FILES:
                    raise ValueError(
                        f"Too many files. Upload at most {MAX_UPLOAD_FILES} files at a time."
                    )

                for upload in files:
                    filename = (upload.filename or "").strip()
                    if not filename:
                        continue
                    if not is_allowed_file(filename):
                        raise _unsupported_extension(filename)

                    raw_bytes = upload.read(MAX_FILE_BYTES + 1)
                    if len(raw_bytes) > MAX_FILE_BYTES:
                        raise ValueError(f"File '{filename}' exceeds the 2MB maximum size limit.")
                    if not raw_bytes:
                        warnings.append(f"Skipped empty file '{filename}'.")
                        continue

                    text = raw_bytes.decode("utf-8", errors="replace")
                    parsed = parse_content_by_extension(
                        text,
                        filename=filename,
                        start_index=len(records) + 1,
                    )
                    if not parsed:
                        warnings.append(f"No readable records found in '{filename}'.")
                    records.extend(parsed)

                pasted = (request.form.get("pasted_text") or "").strip()
                if pasted:
                    records.extend(
                        parse_text(
                            pasted,
                            source_name="pasted_notes.txt",
                            start_index=len(records) + 1,
                        )
                    )
            else:
                body = _json_object()
                pasted = _text_field(body, "pasted_text")
                if not pasted:
                    pasted = _text_field(body, "text")
                filename = _text_field(body, "filename") or "pasted_notes.txt"
                if pasted:
                    if not is_allowed_file(filename):
                        raise _unsupported_extension(filename)
                    records.extend(
                        parse_content_by_extension(
                            pasted,
                            filename=filename,
                            start_index=1,
                        )
                    )

            if len(records) > MAX_RECORDS:
                raise ValueError(
                    f"Too many records. Maximum supported is {MAX_RECORDS} per request."
                )
            records = ensure_unique_record_ids(records)
            if not records:
                return _json_error(
                    "No readable records found. Upload a valid file or paste some notes.",
                    400,
                )

            return jsonify(
                {
                    "records": records,
                    "count": len(records),
                    "warnings": warnings,
                }
            )
        except ValueError as exc:
            return _json_error(str(exc), 400)
        except HTTPException:
            raise
        except Exception:
            return unexpected_error()

    @app.route("/api/analyze", methods=["POST"])
    def analyze():
        """Run evidence-backed analysis on normalized records."""
        try:
            body = _json_object()
            records = records_from(body)
            if not records:
                return _json_error("Add or load at least one record before analyzing.", 400)
            return jsonify(run_evidence_analysis(records))
        except ValueError as exc:
            return _json_error(str(exc), 400)
        except HTTPException:
            raise
        except Exception as exc:
            return ai_error(exc)

    @app.route("/api/chat", methods=["POST"])
    def chat():
        """Answer a grounded question or reshape one target insight."""
        try:
            body = _json_object()
            records = records_from(body)
            insights = _list_field(body, "insights", max_items=50)
            history = _list_field(body, "history", max_items=200)
            question = _text_field(body, "question")
            target_insight = body.get("target_insight")
            if target_insight is not None and not isinstance(target_insight, dict):
                raise ValueError("Field 'target_insight' must be an object or null.")

            if not records:
                return _json_error("Load your year records before asking questions.", 400)
            if not question:
                return _json_error("Please enter a question or challenge note.", 400)

            return jsonify(
                run_challenge_chat(
                    records=records,
                    insights=insights,
                    question=question,
                    target_insight=target_insight,
                    history=history,
                )
            )
        except ValueError as exc:
            return _json_error(str(exc), 400)
        except HTTPException:
            raise
        except Exception as exc:
            return ai_error(exc)

    @app.route("/api/export", methods=["POST"])
    def export():
        """Generate the private next-year plan and the public-only story."""
        try:
            body = _json_object()
            records = records_from(body)
            insights = _list_field(body, "insights", max_items=50)
            summary = _text_field(body, "summary")
            if not records:
                return _json_error("No records available to export.", 400)
            return jsonify(
                run_export_plan_and_story(
                    records=records,
                    insights=insights,
                    summary=summary,
                )
            )
        except ValueError as exc:
            return _json_error(str(exc), 400)
        except HTTPException:
            raise
        except Exception as exc:
            return ai_error(exc)

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = _env_flag("FLASK_DEBUG", default=False)
    # Keep debug off by default; set FLASK_DEBUG=true only for local development.
    app.run(host="0.0.0.0", port=port, debug=debug)
