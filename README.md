# GitHub Repository Analyzer

Analyze repository languages, file structures, commits, and project
statistics — for any folder on this computer, or a `.zip` archive of a
repository. No GitHub account or token is needed: commit statistics
come from `git log` when the folder is a git repository.

## Setup

```bash
cd github-repository-analyzer
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Web app

```bash
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000 in your browser. The web app covers
everything the CLI does: analyze a folder path (with a one-click demo
that analyzes the Smart To-Do Manager project in this series), upload
and analyze a `.zip` archive, view languages, commit authors, commits
per month, the file tree and the largest files, and keep an analysis
history. Set the `PORT` environment variable to run on a different port.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests in `tests/` cover the service layer in `repo_analyzer.py`:
language detection, ignored directories, line counting, archive
analysis, real git commit statistics, history recording and corrupt
data files.

## Architecture

- `repo_analyzer.py` — the service layer: folder walking, language
  stats, file-tree building, `git log` commit stats, archive analysis
  and history storage (typed functions, `AnalyzerError` on bad input).
  The `cmd_*` functions at the bottom are thin command-line wrappers.
- `app.py` — the Flask web UI: thin routes that validate HTTP input
  and call the service. No analysis rules live in the routes.
- `templates/` + `static/` — the web pages and the shared design
  system (same layout, colors and components as the other projects).
- `analyses.json` — the analysis history (created on first use).

## Command line

```bash
cd github-repository-analyzer
python3 repo_analyzer.py --help
```

## Commands

### Analyze a local folder

```bash
python3 repo_analyzer.py analyze ../smart-to-do-manager
python3 repo_analyzer.py analyze ~/my-project --json
```

Prints languages (files, lines, share), commit authors and dates when
the folder is a git repo, and the largest files. `--json` prints the
full report as JSON.

### Analyze a .zip archive

```bash
python3 repo_analyzer.py archive ~/my-project.zip
```

### Show analysis history

```bash
python3 repo_analyzer.py history
```

## Data

Analysis history is saved in `analyses.json` in this folder (latest 20
entries). Folders named `.git`, `__pycache__`, `node_modules`, `.venv`
and similar are skipped during analysis.
