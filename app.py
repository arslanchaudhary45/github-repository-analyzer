#!/usr/bin/env python3
"""GitHub Repository Analyzer — web UI (Flask).

Thin routes only: each handler parses and validates its HTTP input,
calls one service function from :mod:`repo_analyzer`, then renders a
page or redirects. All analysis rules live in ``repo_analyzer.py``.

Analysis POSTs follow POST-redirect-GET: the report is written to a
one-time token file and the browser is redirected to
``/report?r=<token>``, which renders it once and deletes the file.

Run it with:

    pip install -r requirements.txt
    python app.py

Then open http://127.0.0.1:5000 in your browser.
Set the PORT environment variable to use a different port.
The command-line app still works: python3 repo_analyzer.py --help
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import tempfile

from flask import Flask, flash, redirect, render_template, request, url_for

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import repo_analyzer

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-key")

APP_NAME = "GitHub Repository Analyzer"
APP_TAGLINE = "Languages, file structure, commits and project statistics — no token needed"


def demo_path() -> str:
    """Default demo folder: the finished Smart To-Do Manager project."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "smart-to-do-manager")


def _store_report(report: dict) -> str:
    """Write ``report`` to a one-time token file; return the token."""
    token = secrets.token_hex(8)
    path = os.path.join(tempfile.gettempdir(), f"repo-analyzer-{token}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f)
    return token


def _load_report(token: str) -> dict | None:
    """Read the report for ``token`` (``None`` if unknown).

    The token file is kept (not deleted) so refreshing the report
    page still works; files live in the system temp dir and are
    small.
    """
    if not token or not all(c in "0123456789abcdef" for c in token):
        return None
    path = os.path.join(tempfile.gettempdir(), f"repo-analyzer-{token}.json")
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _record(report: dict) -> None:
    """Record a report's summary in the analysis history."""
    repo_analyzer.record_analysis(
        {"name": report["name"], "path": report["path"],
         "total_files": report["total_files"],
         "total_lines": report["total_lines"],
         "top_language": report["top_language"],
         "commits": (report["commits"] or {}).get("commits")})


@app.context_processor
def inject_globals() -> dict:
    """Make the app name and tagline available to every template."""
    return {"app_name": APP_NAME, "app_tagline": APP_TAGLINE}


@app.route("/")
def index() -> str:
    """Dashboard: analyze form, demo shortcut and analysis history."""
    return render_template("index.html", history=repo_analyzer.load_analyses(),
                           demo_path=demo_path(), report=None)


@app.route("/report")
def report() -> str:
    """Show a one-time analysis report (reached by redirect after POST)."""
    token = request.args.get("r", "")
    data = _load_report(token)
    if data is None:
        flash("That report has expired — analyze the folder again.", "error")
        return redirect(url_for("index"))
    return render_template("index.html", history=repo_analyzer.load_analyses(),
                           demo_path=demo_path(), report=data)


@app.route("/analyze", methods=["POST"])
def analyze() -> str:
    """Analyze a local folder path, then redirect to the report."""
    path = (request.form.get("path") or "").strip()
    if not path:
        flash("Enter a folder path to analyze.", "error")
        return redirect(url_for("index"))
    try:
        report = repo_analyzer.analyze_path(path)
    except repo_analyzer.AnalyzerError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    _record(report)
    return redirect(url_for("report", r=_store_report(report)))


@app.route("/upload", methods=["POST"])
def upload() -> str:
    """Analyze an uploaded .zip archive, then redirect to the report."""
    uploaded = request.files.get("archive")
    if uploaded is None or not uploaded.filename:
        flash("Choose a .zip archive to upload.", "error")
        return redirect(url_for("index"))
    if not uploaded.filename.lower().endswith(".zip"):
        flash("Only .zip archives are supported.", "error")
        return redirect(url_for("index"))
    tmp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    try:
        uploaded.save(tmp.name)
        tmp.close()
        report = repo_analyzer.analyze_archive(tmp.name)
    except repo_analyzer.AnalyzerError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)
    return redirect(url_for("report", r=_store_report(report)))


@app.route("/history/clear", methods=["POST"])
def clear_history() -> str:
    """Clear the saved analysis history."""
    repo_analyzer.save_analyses([])
    flash("Analysis history cleared.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="127.0.0.1", port=port)
