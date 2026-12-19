"""Flask backend for Year-in-Review Analyst (DeepAgents Edition)."""

from __future__ import annotations

import os
from typing import Any

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import RequestEntityTooLarge

from services.ai_engine import (
    run_challenge_chat,
    run_evidence_analysis,
    run_export_plan_and_story,
)
from services.parser import (
    ALLOWED_EXTENSIONS,
    get_sample_year_data,
    is_allowed_file,
    normalize_records,
    parse_content_by_extension,
    parse_text,
)

load_dotenv()


def create_app() -> Flask:
    app = Flask(__name__)
    # Security: strict 2MB upload limit
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
    app.config["JSON_SORT_KEYS"] = False

    @app.errorhandler(RequestEntityTooLarge)
    def handle_file_too_large(_err: RequestEntityTooLarge):
        return (
            jsonify({"error": "Upload exceeds the 2MB maximum size limit."}),
            413,
        )

    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html")

    @app.route("/api/health", methods=["GET"])
    def health():
        return jsonify({"status": "ok"})

    @app.route("/api/sample", methods=["GET"])
    def sample_data():
        records = get_sample_year_data()
        return jsonify({"records": records, "count": len(records)})

    @app.route("/api/parse", methods=["POST"])
    def parse_input():
        records: list[dict[str, Any]] = []
        errors: list[str] = []
        next_idx = 1

        try:
            # Handle multipart/form-data (file uploads + optional pasted_text)
            if request.content_type and "multipart/form-data" in request.content_type:
                files = request.files.getlist("files")
                if not files and "file" in request.files:
                    files = [request.files["file"]]

                for f in files:
                    filename = (f.filename or "").strip()
                    if not filename:
                        continue
                    if not is_allowed_file(filename):
                        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
                        return (
                            jsonify(
                                {
                                    "error": f"Unsupported file '{filename}'. Allowed extensions: {allowed}."
                                }
                            ),
                            400,
                        )
                    raw_bytes = f.read()
                    text = raw_bytes.decode("utf-8", errors="replace")
                    parsed = parse_content_by_extension(
                        text, filename=filename, start_index=next_idx
                    )
                    records.extend(parsed)
                    next_idx += len(parsed)

                pasted = (request.form.get("pasted_text") or "").strip()
                if pasted:
                    parsed = parse_text(
                        pasted, source_name="pasted_notes.txt", start_index=next_idx
                    )
                    records.extend(parsed)
                    next_idx += len(parsed)
            else:
                # Handle application/json body
                body = request.get_json(silent=True) or {}
                pasted = str(body.get("pasted_text") or body.get("text") or "").strip()
                filename = str(body.get("filename") or "pasted_notes.txt").strip()
                if pasted:
                    if not is_allowed_file(filename):
                        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
                        return (
                            jsonify(
                                {
                                    "error": f"Unsupported file '{filename}'. Allowed extensions: {allowed}."
                                }
                            ),
                            400,
                        )
                    records.extend(
                        parse_content_by_extension(
                            pasted, filename=filename, start_index=next_idx
                        )
                    )

            if not records:
                return (
                    jsonify(
                        {
                            "error": "No readable records found. Upload a valid file or paste some notes."
                        }
                    ),
                    400,
                )

            return jsonify(
                {
                    "records": records,
                    "count": len(records),
                    "warnings": errors,
                }
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"error": f"Failed to parse input: {exc}"}), 500

    @app.route("/api/analyze", methods=["POST"])
    def analyze():
        body = request.get_json(silent=True) or {}
        records = normalize_records(body.get("records") or [])
        if not records:
            return jsonify({"error": "Add or load at least one record before analyzing."}), 400

        try:
            result = run_evidence_analysis(records)
            return jsonify(result)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except RuntimeError as exc:
            return jsonify({"error": str(exc)}), 503
        except Exception as exc:
            return jsonify({"error": f"Analysis failed: {exc}"}), 500

    @app.route("/api/chat", methods=["POST"])
    def chat():
        body = request.get_json(silent=True) or {}
        records = normalize_records(body.get("records") or [])
        insights = body.get("insights") or []
        question = str(body.get("question") or "").strip()
        target_insight = body.get("target_insight")
        history = body.get("history") or []

        if not records:
            return jsonify({"error": "Load your year records before asking questions."}), 400
        if not question:
            return jsonify({"error": "Please enter a question or challenge note."}), 400

        try:
            result = run_challenge_chat(
                records=records,
                insights=insights,
                question=question,
                target_insight=target_insight,
                history=history,
            )
            return jsonify(result)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except RuntimeError as exc:
            return jsonify({"error": str(exc)}), 503
        except Exception as exc:
            return jsonify({"error": f"Challenge coach failed: {exc}"}), 500

    @app.route("/api/export", methods=["POST"])
    def export():
        body = request.get_json(silent=True) or {}
        records = normalize_records(body.get("records") or [])
        insights = body.get("insights") or []
        summary = str(body.get("summary") or "").strip()

        if not records:
            return jsonify({"error": "No records available to export."}), 400

        try:
            result = run_export_plan_and_story(
                records=records,
                insights=insights,
                summary=summary,
            )
            return jsonify(result)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except RuntimeError as exc:
            return jsonify({"error": str(exc)}), 503
        except Exception as exc:
            return jsonify({"error": f"Export failed: {exc}"}), 500

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "true").lower() in {"1", "true", "yes"}
    app.run(host="0.0.0.0", port=port, debug=debug)
