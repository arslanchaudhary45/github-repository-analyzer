#!/usr/bin/env python3
"""GitHub Repository Analyzer — analyze a repository's languages, file
structure, commits and project statistics.

Architecture
------------
This module is the **service layer**: pure functions that own the
analysis (``analyze_path``, ``analyze_archive``, ``language_stats``,
``file_tree``, ``commit_stats``). They raise :class:`AnalyzerError`
on bad input instead of printing or exiting, so the command-line app
and the Flask web app (``app.py``) can both use them.

The ``cmd_*`` functions at the bottom are the thin command-line
wrappers. ``app.py`` does the same for HTTP requests.

No GitHub token is needed: the analyzer works on a local folder (or an
uploaded ``.zip`` archive of one) and reads commit history with
``git log`` when the folder is a git repository. Directories such as
``.git``, ``__pycache__``, ``node_modules`` and ``.venv`` are skipped.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE_DIR, "analyses.json")

# Extension -> language name. Unknown extensions are grouped by extension.
EXTENSION_LANGUAGES = {
    ".py": "Python", ".js": "JavaScript", ".ts": "TypeScript",
    ".jsx": "JavaScript", ".tsx": "TypeScript", ".java": "Java",
    ".c": "C", ".h": "C", ".cpp": "C++", ".hpp": "C++", ".cs": "C#",
    ".go": "Go", ".rb": "Ruby", ".php": "PHP", ".rs": "Rust",
    ".swift": "Swift", ".kt": "Kotlin", ".html": "HTML", ".css": "CSS",
    ".scss": "SCSS", ".md": "Markdown", ".json": "JSON", ".yml": "YAML",
    ".yaml": "YAML", ".toml": "TOML", ".xml": "XML", ".sh": "Shell",
    ".sql": "SQL", ".r": "R", ".lua": "Lua", ".pl": "Perl",
    ".txt": "Text", ".csv": "CSV",
}

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv",
             ".tox", ".eggs", "dist", "build", ".idea", ".mypy_cache"}
# Binary / generated files are counted for size but not as code lines.
BINARY_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip",
               ".tar", ".gz", ".mp3", ".mp4", ".woff", ".woff2", ".ttf",
               ".pyc", ".so", ".dll", ".exe", ".db", ".sqlite3"}


class AnalyzerError(ValueError):
    """Raised when an analysis cannot be performed (bad path, bad archive)."""


# ---------------------------------------------------------------------------
# Persistence (history of analyses)
# ---------------------------------------------------------------------------

def load_analyses() -> list[dict]:
    """Load the saved analysis history (empty list when missing/corrupt)."""
    if not os.path.exists(DATA_FILE):
        return []
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        print(f"Warning: {DATA_FILE} is corrupted; starting with an "
              "empty list.", file=sys.stderr)
        return []
    return data if isinstance(data, list) else []


def save_analyses(analyses: list[dict]) -> None:
    """Persist the analysis history as indented JSON."""
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(analyses, f, indent=2, ensure_ascii=False)


def record_analysis(summary: dict) -> dict:
    """Append a summary to the history (kept to the latest 20) and return it."""
    analyses = load_analyses()
    summary = {**summary, "analyzed_at": datetime.now().isoformat(timespec="seconds")}
    analyses.insert(0, summary)
    save_analyses(analyses[:20])
    return summary


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def language_for(filename: str) -> str:
    """Return the language name for a filename, or ``"Other"``."""
    return EXTENSION_LANGUAGES.get(os.path.splitext(filename)[1].lower(), "Other")


def count_lines(path: str) -> int:
    """Count lines in a text file; 0 when it cannot be read as text."""
    try:
        with open(path, "r", encoding="utf-8", errors="strict") as f:
            return sum(1 for _ in f)
    except (OSError, UnicodeDecodeError):
        return 0


def walk_files(root: str) -> list[str]:
    """Return all file paths under ``root``, skipping ignored directories."""
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            found.append(os.path.join(dirpath, name))
    return sorted(found)


def language_stats(files: list[str], root: str) -> list[dict]:
    """Aggregate per-language file count, lines and bytes.

    Returns rows sorted by lines descending, each with ``language``,
    ``files``, ``lines``, ``bytes`` and ``share`` (percent of code lines).
    """
    totals: dict[str, dict] = {}
    for path in files:
        ext = os.path.splitext(path)[1].lower()
        if ext in BINARY_EXTS:
            lang = "Binary"
            lines = 0
        else:
            lang = language_for(path)
            lines = count_lines(path)
        entry = totals.setdefault(lang, {"language": lang, "files": 0,
                                         "lines": 0, "bytes": 0})
        entry["files"] += 1
        entry["lines"] += lines
        try:
            entry["bytes"] += os.path.getsize(path)
        except OSError:
            pass
    total_lines = sum(e["lines"] for e in totals.values()) or 1
    rows = sorted(totals.values(), key=lambda e: (-e["lines"], e["language"]))
    for row in rows:
        row["share"] = round(100 * row["lines"] / total_lines, 1)
    return rows


def build_tree(files: list[str], root: str, max_depth: int = 4) -> list[dict]:
    """Build a nested file-tree (``{"name", "type", "children"}``) for display.

    Directories deeper than ``max_depth`` are collapsed into one node.
    """
    tree: dict = {}
    for path in files:
        rel = os.path.relpath(path, root)
        parts = rel.split(os.sep)
        node = tree
        for depth, part in enumerate(parts):
            is_file = depth == len(parts) - 1
            if depth >= max_depth and not is_file:
                part = "…"
                node.setdefault(part, {"name": part, "type": "dir", "children": {}})
                break
            child = node.setdefault(part, {"name": part,
                                           "type": "file" if is_file else "dir",
                                           "children": {}})
            node = child["children"]
    def to_list(node: dict) -> list[dict]:
        out = []
        for name in sorted(node, key=lambda n: (node[n]["type"] == "file", n.lower())):
            item = node[name]
            out.append({"name": item["name"], "type": item["type"],
                        "children": to_list(item["children"]) if item["type"] == "dir" else []})
        return out
    return to_list(tree)


def commit_stats(root: str) -> dict | None:
    """Return git commit statistics, or ``None`` when not a git repo.

    Uses ``git log`` (read-only). Returns commit count, authors ranked
    by commits, first/last commit dates and commits per month.
    """
    git_dir = os.path.join(root, ".git")
    if not os.path.isdir(git_dir):
        return None
    try:
        out = subprocess.run(
            ["git", "-C", root, "log", "--format=%H|%an|%ad", "--date=short"],
            capture_output=True, text=True, timeout=30, check=True).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired,
            FileNotFoundError, OSError):
        return None
    lines = [ln for ln in out.splitlines() if ln.strip()]
    if not lines:
        return {"is_repo": True, "commits": 0, "authors": [],
                "first_commit": None, "last_commit": None, "per_month": []}
    authors: Counter = Counter()
    months: Counter = Counter()
    dates: list[str] = []
    for line in lines:
        parts = line.split("|")
        if len(parts) == 3:
            authors[parts[1]] += 1
            dates.append(parts[2])
            months[parts[2][:7]] += 1
    return {
        "is_repo": True,
        "commits": len(lines),
        "authors": [{"author": a, "commits": c}
                    for a, c in authors.most_common(10)],
        "first_commit": min(dates),
        "last_commit": max(dates),
        "per_month": [{"month": m, "commits": c}
                      for m, c in sorted(months.items())],
    }


# ---------------------------------------------------------------------------
# Service operations
# ---------------------------------------------------------------------------

def analyze_path(path: str) -> dict:
    """Analyze the repository at ``path`` and return the full report.

    Raises :class:`AnalyzerError` when the path does not exist or is
    not a directory.
    """
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isdir(path):
        raise AnalyzerError(f"No directory at {path!r}.")
    files = walk_files(path)
    langs = language_stats(files, path)
    total_bytes = sum(r["bytes"] for r in langs)
    total_lines = sum(r["lines"] for r in langs)
    largest = sorted(
        ((os.path.relpath(p, path), os.path.getsize(p))
         for p in files if os.path.isfile(p)),
        key=lambda t: -t[1])[:10]
    report = {
        "path": path,
        "name": os.path.basename(path.rstrip(os.sep)) or path,
        "total_files": len(files),
        "total_lines": total_lines,
        "total_bytes": total_bytes,
        "languages": langs,
        "top_language": langs[0]["language"] if langs else None,
        "tree": build_tree(files, path),
        "largest_files": [{"path": p, "bytes": b} for p, b in largest],
        "commits": commit_stats(path),
    }
    return report


def analyze_archive(archive_path: str) -> dict:
    """Extract a ``.zip`` archive to a temp dir and analyze it.

    Raises :class:`AnalyzerError` on a missing or invalid archive.
    The extracted files are deleted after the analysis.
    """
    if not os.path.isfile(archive_path):
        raise AnalyzerError(f"No file at {archive_path!r}.")
    if not zipfile.is_zipfile(archive_path):
        raise AnalyzerError(f"{archive_path!r} is not a valid .zip archive.")
    with tempfile.TemporaryDirectory(prefix="repo-analyzer-") as tmp:
        try:
            with zipfile.ZipFile(archive_path) as zf:
                zf.extractall(tmp)
        except zipfile.BadZipFile:
            raise AnalyzerError(f"{archive_path!r} is not a valid .zip archive.")
        # A zip of a repo usually has one top-level folder; analyze
        # inside it — but only when nothing sits at the top level.
        top_files = [e for e in os.listdir(tmp)
                     if os.path.isfile(os.path.join(tmp, e))]
        entries = [e for e in os.listdir(tmp)
                   if os.path.isdir(os.path.join(tmp, e))]
        root = (os.path.join(tmp, entries[0])
                if len(entries) == 1 and not top_files else tmp)
        report = analyze_path(root)
        report["path"] = os.path.basename(archive_path)
        report["name"] = os.path.basename(archive_path)
        return report


def format_report(report: dict) -> str:
    """Render a report as plain text for the command line."""
    lines = [
        f"Repository: {report['name']} ({report['path']})",
        f"Files: {report['total_files']}  |  Lines: {report['total_lines']}  |  "
        f"Size: {report['total_bytes'] / 1024:.1f} KiB",
        "",
        "Languages:",
    ]
    for lang in report["languages"]:
        lines.append(f"  {lang['language']:<12} {lang['files']:>4} files  "
                     f"{lang['lines']:>7} lines  ({lang['share']}%)")
    commits = report.get("commits")
    if commits is None:
        lines.append("\nNot a git repository — no commit statistics.")
    elif commits["commits"] == 0:
        lines.append("\nGit repository with no commits yet.")
    else:
        lines.append(f"\nCommits: {commits['commits']}  "
                     f"({commits['first_commit']} → {commits['last_commit']})")
        for author in commits["authors"]:
            lines.append(f"  {author['author']:<20} {author['commits']} commits")
    lines.append("\nLargest files:")
    for item in report["largest_files"]:
        lines.append(f"  {item['bytes']:>10} bytes  {item['path']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Command-line wrappers (thin: arguments -> service -> printed output)
# ---------------------------------------------------------------------------

def cmd_analyze(args: argparse.Namespace) -> int:
    """Analyze a local folder from parsed CLI arguments."""
    try:
        report = analyze_path(args.path)
    except AnalyzerError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    record_analysis({"name": report["name"], "path": report["path"],
                     "total_files": report["total_files"],
                     "total_lines": report["total_lines"],
                     "top_language": report["top_language"],
                     "commits": (report["commits"] or {}).get("commits")})
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_report(report))
    return 0


def cmd_archive(args: argparse.Namespace) -> int:
    """Analyze a .zip archive from parsed CLI arguments."""
    try:
        report = analyze_archive(args.archive)
    except AnalyzerError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(format_report(report) if not args.json else json.dumps(report, indent=2))
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    """List saved analysis history from parsed CLI arguments."""
    analyses = load_analyses()
    if not analyses:
        print("No analyses yet.")
        return 0
    for a in analyses:
        print(f"{a.get('analyzed_at', '?')}  {a.get('name')}  "
              f"{a.get('total_files')} files, {a.get('total_lines')} lines, "
              f"top language: {a.get('top_language')}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="repo_analyzer.py",
        description="GitHub Repository Analyzer — languages, file structure, "
                    "commits and project statistics for a local repo.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("analyze", help="Analyze a local repository folder.")
    p.add_argument("path", help="Path to the repository folder.")
    p.add_argument("--json", action="store_true", help="Print the full report as JSON.")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("archive", help="Analyze a .zip archive of a repository.")
    p.add_argument("archive", help="Path to the .zip file.")
    p.add_argument("--json", action="store_true", help="Print the full report as JSON.")
    p.set_defaults(func=cmd_archive)

    p = sub.add_parser("history", help="Show saved analysis history.")
    p.set_defaults(func=cmd_history)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point for the command-line app."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
