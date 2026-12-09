"""GitHub repository search + release assets (software download links)."""
from __future__ import annotations

import math

from app.providers.base import Hit, Provider, clean, http_get


class GithubProvider(Provider):
    id = "github"
    label = "GitHub 仓库"
    category = "code"
    supports = ("keyword",)
    weight = 1.25
    max_queries = 8

    def _headers(self) -> dict:
        from app.config import get_settings

        token = get_settings().get("github_token") or ""
        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if token:
            h["Authorization"] = f"Bearer {token}"
        return h

    def search(self, query: str, limit: int = 8) -> list:
        resp = http_get(
            "https://api.github.com/search/repositories",
            params={"q": query, "sort": "stars", "order": "desc", "per_page": max(1, min(limit, 20))},
            headers=self._headers(),
            timeout=15,
        )
        payload = resp.json()
        hits = []
        for item in payload.get("items", [])[:limit]:
            stars = item.get("stargazers_count") or 0
            hits.append(
                Hit(
                    source="github",
                    type="source_code",
                    title=clean(item.get("full_name") or ""),
                    url=item.get("html_url") or "",
                    snippet=clean(item.get("description") or ""),
                    author=(item.get("owner") or {}).get("login", ""),
                    date=(item.get("pushed_at") or "")[:10],
                    heat=math.log10(stars + 1),
                    meta={
                        "stars": stars,
                        "forks": item.get("forks_count") or 0,
                        "language": item.get("language") or "",
                        "license": ((item.get("license") or {}) or {}).get("spdx_id") or "",
                        "topics": item.get("topics") or [],
                        "open_issues": item.get("open_issues_count") or 0,
                    },
                )
            )
        return hits


def latest_release(full_name: str) -> dict:
    """Return the newest release with downloadable assets."""
    try:
        resp = http_get(
            f"https://api.github.com/repos/{full_name}/releases/latest",
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=12,
        )
        data = resp.json()
    except Exception:
        return {}
    if not isinstance(data, dict) or "tag_name" not in data:
        return {}
    assets = []
    for a in (data.get("assets") or [])[:8]:
        assets.append(
            {
                "name": a.get("name"),
                "url": a.get("browser_download_url"),
                "size": a.get("size"),
                "downloads": a.get("download_count"),
            }
        )
    return {
        "tag": data.get("tag_name"),
        "name": data.get("name"),
        "url": data.get("html_url"),
        "published": (data.get("published_at") or "")[:10],
        "assets": assets,
    }