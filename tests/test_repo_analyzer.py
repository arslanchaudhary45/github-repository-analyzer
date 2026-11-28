"""Unit tests for the GitHub Repository Analyzer service layer (repo_analyzer.py).

Run from the project folder with:

    pip install -r requirements-dev.txt
    pytest

Tests use a temporary data file, so they never touch the real
``analyses.json``.
"""

from __future__ import annotations

import json
import os
import zipfile

import pytest

import repo_analyzer


@pytest.fixture(autouse=True)
def isolated_data_file(tmp_path, monkeypatch):
    """Point the service at a fresh temporary data file per test."""
    monkeypatch.setattr(repo_analyzer, "DATA_FILE", str(tmp_path / "analyses.json"))


@pytest.fixture()
def repo(tmp_path):
    """A small fake repository with Python, JS and Markdown files."""
    root = tmp_path / "demo-repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "main.py").write_text("import os\n\n\ndef main():\n    print('hi')\n")
    (root / "src" / "util.py").write_text("x = 1\n")
    (root / "app.js").write_text("console.log(1);\nconsole.log(2);\n")
    (root / "README.md").write_text("# Demo\n")
    (root / ".git").mkdir()
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "main.pyc").write_text("junk")
    return root


def test_language_for_known_and_unknown():
    """Known extensions map to languages; unknown ones are Other."""
    assert repo_analyzer.language_for("app.py") == "Python"
    assert repo_analyzer.language_for("style.css") == "CSS"
    assert repo_analyzer.language_for("weird.xyz") == "Other"


def test_walk_files_skips_ignored_dirs(repo):
    """__pycache__ and friends are skipped."""
    files = repo_analyzer.walk_files(str(repo))
    names = [os.path.basename(f) for f in files]
    assert "main.pyc" not in names
    assert "main.py" in names
    assert len(files) == 4


def test_language_stats_counts_lines(repo):
    """Language stats count files and lines per language."""
    rows = repo_analyzer.language_stats(repo_analyzer.walk_files(str(repo)), str(repo))
    by_lang = {r["language"]: r for r in rows}
    assert by_lang["Python"]["files"] == 2
    assert by_lang["Python"]["lines"] == 6
    assert by_lang["JavaScript"]["lines"] == 2
    assert sum(r["share"] for r in rows) == pytest.approx(100.0, abs=0.2)


def test_analyze_path_happy_path(repo):
    """A full report covers files, lines, languages and the tree."""
    report = repo_analyzer.analyze_path(str(repo))
    assert report["total_files"] == 4
    assert report["total_lines"] == 9
    assert report["top_language"] == "Python"
    assert report["commits"] is None  # empty .git dir is not a real repo
    assert any(f["path"] == "src/main.py" for f in report["largest_files"])
    assert report["tree"]


def test_analyze_path_rejects_missing(tmp_path):
    """A missing folder is refused with a clear error."""
    with pytest.raises(repo_analyzer.AnalyzerError, match="No directory"):
        repo_analyzer.analyze_path(str(tmp_path / "nope"))


def test_analyze_path_rejects_file(repo):
    """A file (not a folder) is refused."""
    with pytest.raises(repo_analyzer.AnalyzerError, match="No directory"):
        repo_analyzer.analyze_path(str(repo / "app.js"))


def test_analyze_archive(tmp_path, repo):
    """A .zip of a repo analyzes to the same totals."""
    archive = tmp_path / "demo.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for path in repo_analyzer.walk_files(str(repo)):
            zf.write(path, os.path.relpath(path, str(repo)))
    report = repo_analyzer.analyze_archive(str(archive))
    assert report["total_files"] == 4
    assert report["top_language"] == "Python"


def test_analyze_archive_rejects_bad_file(tmp_path):
    """A non-zip file is refused."""
    bad = tmp_path / "bad.zip"
    bad.write_text("not a zip")
    with pytest.raises(repo_analyzer.AnalyzerError, match="not a valid .zip"):
        repo_analyzer.analyze_archive(str(bad))


def test_commit_stats_real_repo(tmp_path):
    """git log statistics work on a real (tiny) git repository."""
    import subprocess
    root = tmp_path / "real"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n")
    env = {**os.environ, "GIT_AUTHOR_NAME": "Ada", "GIT_AUTHOR_EMAIL": "a@x",
           "GIT_COMMITTER_NAME": "Ada", "GIT_COMMITTER_EMAIL": "a@x"}
    subprocess.run(["git", "init", "-q", str(root)], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "first"], check=True, env=env)
    stats = repo_analyzer.commit_stats(str(root))
    assert stats is not None
    assert stats["commits"] == 1
    assert stats["authors"][0]["author"] == "Ada"


def test_record_analysis_and_history():
    """Recording keeps the latest analysis at the front of the history."""
    repo_analyzer.record_analysis({"name": "demo", "path": "/tmp/demo",
                                   "total_files": 3, "total_lines": 10,
                                   "top_language": "Python", "commits": 2})
    history = repo_analyzer.load_analyses()
    assert len(history) == 1
    assert history[0]["name"] == "demo"
    assert "analyzed_at" in history[0]


def test_load_analyses_corrupt_file(tmp_path, monkeypatch):
    """A corrupt history file falls back to an empty list."""
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    monkeypatch.setattr(repo_analyzer, "DATA_FILE", str(bad))
    assert repo_analyzer.load_analyses() == []


def test_format_report_contains_key_facts(repo):
    """The text report names the repo, languages and largest files."""
    text = repo_analyzer.format_report(repo_analyzer.analyze_path(str(repo)))
    assert "Python" in text
    assert "Largest files" in text
    assert "Not a git repository" in text
