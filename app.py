import json
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from openai import OpenAI
from pydantic import BaseModel

load_dotenv()

app = FastAPI(title="GitHub Issue Analyzer")

CACHE_DIR = Path("cache")
CACHE_DIR.mkdir(exist_ok=True)

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
openai_client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))


# --------------- Models ---------------

class ScanRequest(BaseModel):
    repo: str


class AnalyzeRequest(BaseModel):
    repo: str
    prompt: str


# --------------- Helpers ---------------

def _cache_path(repo: str) -> Path:
    return CACHE_DIR / f"{repo.replace('/', '_')}.json"


def _github_headers() -> dict:
    headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return headers


async def _fetch_all_open_issues(repo: str) -> list[dict]:
    """Fetch all open issues (not pull requests) with pagination."""
    url = f"https://api.github.com/repos/{repo}/issues"
    params = {"state": "open", "per_page": 100, "page": 1}
    all_issues = []

    async with httpx.AsyncClient(timeout=30) as client:
        while True:
            resp = await client.get(url, headers=_github_headers(), params=params)
            if resp.status_code == 404:
                raise HTTPException(status_code=404, detail=f"Repository '{repo}' not found")
            if resp.status_code == 401:
                raise HTTPException(status_code=401, detail="GitHub token is invalid or expired. Check GITHUB_TOKEN in .env or remove it.")
            if resp.status_code == 403:
                raise HTTPException(status_code=429, detail="GitHub API rate limit exceeded")
            resp.raise_for_status()

            page_data = resp.json()
            if not page_data:
                break

            for issue in page_data:
                # skip pull requests (they also appear in /issues)
                if "pull_request" in issue:
                    continue
                all_issues.append({
                    "id": issue["id"],
                    "title": issue["title"],
                    "body": issue.get("body") or "",
                    "html_url": issue["html_url"],
                    "created_at": issue["created_at"],
                })

            params["page"] += 1

    return all_issues


# --------------- Endpoints ---------------

@app.post("/scan")
async def scan(req: ScanRequest):
    issues = await _fetch_all_open_issues(req.repo)

    path = _cache_path(req.repo)
    path.write_text(json.dumps(issues, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "repo": req.repo,
        "issues_fetched": len(issues),
        "cached_successfully": True,
    }


@app.post("/analyze")
async def analyze(req: AnalyzeRequest):
    path = _cache_path(req.repo)
    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"No cached issues for '{req.repo}'. Call /scan first.",
        )

    issues = json.loads(path.read_text(encoding="utf-8"))
    if not issues:
        raise HTTPException(
            status_code=404,
            detail=f"No open issues found in cache for '{req.repo}'.",
        )

    # Build context, chunking if needed (keep under ~120k chars ≈ ~30k tokens)
    MAX_CONTEXT_CHARS = 120_000
    issues_text = ""
    for i, issue in enumerate(issues, 1):
        body_snippet = (issue["body"][:500] + "...") if len(issue["body"]) > 500 else issue["body"]
        entry = (
            f"### Issue #{i}\n"
            f"**Title:** {issue['title']}\n"
            f"**URL:** {issue['html_url']}\n"
            f"**Created:** {issue['created_at']}\n"
            f"**Body:** {body_snippet}\n\n"
        )
        if len(issues_text) + len(entry) > MAX_CONTEXT_CHARS:
            issues_text += f"\n... (truncated, {len(issues) - i + 1} more issues omitted)\n"
            break
        issues_text += entry

    system_msg = (
        "You are an expert open-source software analyst. "
        "The user will give you a list of GitHub issues and a prompt. "
        "Provide a thorough, well-structured analysis."
    )
    user_msg = (
        f"Repository: {req.repo}\n"
        f"Total open issues: {len(issues)}\n\n"
        f"{issues_text}\n\n"
        f"User prompt: {req.prompt}"
    )

    try:
        completion = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.3,
        )
        analysis = completion.choices[0].message.content
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"LLM error: {e}")

    return {"analysis": analysis}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
