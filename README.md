# GitHub Issue Analyzer

A FastAPI service that fetches and caches GitHub issues, then analyzes them using an LLM.

## Storage Choice: JSON File

I chose JSON file storage because:
- **Inspectable** — you can open the cache file and see exactly what was stored.
- **No extra dependencies** — no database drivers needed.
- **Persistent across restarts** — unlike in-memory storage.
- **Sufficient for this use case** — issue counts per repo are typically in the hundreds, well within JSON file performance.

Cache files are stored in the `cache/` directory as `owner_repo.json`.

## Setup

```bash
pip install -r requirements.txt
```

Create a `.env` file (see `.env.example`):

```
OPENAI_API_KEY=sk-...
GITHUB_TOKEN=ghp_...          # optional, raises rate limit from 60→5000 req/hr
```

## Run

```bash
python app.py
```

Server starts at `http://localhost:8000`.

## Usage

### Scan issues

```bash
curl -X POST http://localhost:8000/scan \
  -H "Content-Type: application/json" \
  -d '{"repo": "owner/repo"}'
```

### Analyze issues

```bash
curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -d '{"repo": "owner/repo", "prompt": "Find themes across recent issues and recommend what to fix first"}'
```

## Edge Cases Handled

- **Repo not scanned** — `/analyze` returns 404 with a message to call `/scan` first.
- **No issues cached** — returns 404 explaining no open issues exist.
- **GitHub 404** — returns 404 if the repository doesn't exist.
- **Rate limiting** — returns 429 when GitHub API limit is hit.
- **LLM errors** — returns 502 with the error detail.
- **Large repos** — issue bodies are truncated to 500 chars; total context is capped at ~120k chars.
- **Pull requests** — filtered out (GitHub's `/issues` endpoint includes PRs).
