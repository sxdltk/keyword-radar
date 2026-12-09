"""Package / model registries: npm, PyPI, Hugging Face."""
from __future__ import annotations

import math
import re

from app.providers.base import Hit, Provider, clean, http_get


def _npm_downloads(name: str) -> int:
    if not name:
        return 0
    try:
        resp = http_get("https://api.npmjs.org/downloads/point/last-month/" + name, timeout=8, retries=0)
        return int(resp.json().get("downloads") or 0)
    except Exception:
        return 0


class NpmProvider(Provider):
    id = "npm"
    label = "npm 软件包"
    category = "package"
    supports = ("keyword",)
    weight = 1.0

    def search(self, query: str, limit: int = 8) -> list:
        resp = http_get(
            "https://registry.npmjs.org/-/v1/search",
            params={"text": query, "size": max(1, min(limit, 20))},
            timeout=14,
        )
        payload = resp.json()
        hits = []
        for obj in payload.get("objects", [])[:limit]:
            pkg = obj.get("package") or {}
            score = obj.get("score") or {}
            final = float(score.get("final") or 0)
            name = pkg.get("name", "")
            hits.append(
                Hit(
                    source="npm",
                    type="package",
                    title=name,
                    url=(pkg.get("links") or {}).get("npm") or "https://www.npmjs.com/package/" + name,
                    snippet=clean(pkg.get("description") or ""),
                    author=(pkg.get("publisher") or {}).get("username", ""),
                    date=(pkg.get("date") or "")[:10],
                    heat=final,
                    meta={
                        "version": pkg.get("version"),
                        "downloads": _npm_downloads(name),
                        "keywords": (pkg.get("keywords") or [])[:6],
                        "license": pkg.get("license"),
                        "install": "npm install " + name,
                    },
                )
            )
        return hits


class PyPiProvider(Provider):
    """PyPI 没有公开搜索接口：先用精确包名 + 搜索引擎发现候选，再用官方 JSON API 补全信息。"""

    id = "pypi"
    label = "PyPI 库"
    category = "package"
    supports = ("keyword",)
    weight = 1.0

    def _candidates(self, query: str, limit: int) -> list:
        out = []
        base = (query or "").strip().split(" ")[0]
        name = re.sub(r"[^A-Za-z0-9._-]", "", base)
        if name:
            out.append(name)
        try:
            from app.providers.websearch import BingProvider

            for h in BingProvider().search("site:pypi.org/project " + base, limit=limit):
                m = re.search(r"pypi\.org/project/([A-Za-z0-9._-]+)", h.url)
                if m:
                    out.append(m.group(1))
        except Exception:
            pass
        uniq = []
        for c in out:
            if c and c not in uniq:
                uniq.append(c)
        return uniq

    def search(self, query: str, limit: int = 8) -> list:
        hits = []
        for name in self._candidates(query, limit)[: max(limit, 4)]:
            try:
                resp = http_get("https://pypi.org/pypi/" + name + "/json", timeout=12, retries=0)
                info = (resp.json() or {}).get("info") or {}
            except Exception:
                continue
            if not info:
                continue
            pkg_name = info.get("name") or name
            summary = clean(info.get("summary") or "")
            if not summary:
                summary = clean((info.get("description") or "")[:220])
            if not summary:
                continue
            urls = info.get("project_urls") or {}
            home = info.get("home_page") or info.get("project_url") or ""
            if not home:
                for v in urls.values():
                    if str(v).startswith("http"):
                        home = v
                        break
            hits.append(
                Hit(
                    source="pypi",
                    type="package",
                    title=pkg_name,
                    url="https://pypi.org/project/" + pkg_name + "/",
                    snippet=summary[:240],
                    author=info.get("author") or info.get("maintainer") or "",
                    date="",
                    heat=0.65,
                    meta={
                        "version": info.get("version") or "",
                        "license": (info.get("license") or "")[:40],
                        "requires_python": info.get("requires_python") or "",
                        "requires": info.get("requires_dist") or "",
                        "home": home,
                        "install": "pip install " + pkg_name,
                    },
                )
            )
            if len(hits) >= limit:
                break

        # 顺藤摸瓜：把主包的直接依赖也收进来，等于"相关库"发现
        related = []
        for hit in hits[:2]:
            reqs = hit.meta.get("requires") or []
            if isinstance(reqs, str):
                reqs = [reqs]
            names = []
            for chunk in reqs:
                chunk = str(chunk).split(";")[0].strip()
                name = re.split(r"[<>=!~\[\s]", chunk)[0].strip()
                if name and re.match(r"^[A-Za-z][A-Za-z0-9._-]*$", name):
                    names.append(name)
            for name in names[:3]:
                if any(h.title.lower() == name.lower() for h in hits):
                    continue
                if any(h.title.lower() == name.lower() for h in related):
                    continue
                try:
                    info = (http_get("https://pypi.org/pypi/" + name + "/json", timeout=10, retries=0).json() or {}).get("info") or {}
                except Exception:
                    continue
                if not info.get("name"):
                    continue
                related.append(
                    Hit(
                        source="pypi",
                        type="package",
                        title=info.get("name") or name,
                        url="https://pypi.org/project/" + name + "/",
                        snippet=clean(info.get("summary") or "")[:200],
                        heat=0.45,
                        meta={
                            "version": info.get("version") or "",
                            "relation": "依赖",
                            "install": "pip install " + name,
                        },
                    )
                )
                if len(related) >= 5:
                    break
        return hits + related


class HuggingFaceProvider(Provider):
    id = "huggingface"
    label = "HuggingFace"
    category = "model"
    supports = ("keyword",)
    weight = 0.9

    def search(self, query: str, limit: int = 6) -> list:
        hits = []
        for kind, url in (
            ("model", "https://huggingface.co/api/models"),
            ("dataset", "https://huggingface.co/api/datasets"),
        ):
            try:
                term = (query or "").strip().split(" ")[0]
                resp = http_get(url, params={"search": term, "limit": max(1, min(limit, 10))}, timeout=14)
                items = resp.json()
            except Exception:
                continue
            for it in items[:limit]:
                rid = it.get("id") or it.get("modelId") or ""
                if not rid:
                    continue
                likes = it.get("likes") or 0
                downloads = it.get("downloads") or 0
                hits.append(
                    Hit(
                        source="huggingface",
                        type="model",
                        title=rid,
                        url="https://huggingface.co/" + rid,
                        snippet=clean(it.get("pipeline_tag") or kind),
                        heat=math.log10(likes + downloads + 2),
                        meta={
                            "kind": kind,
                            "likes": likes,
                            "downloads": downloads,
                            "pipeline": it.get("pipeline_tag") or "",
                            "tags": (it.get("tags") or [])[:6],
                            "install": "pip install huggingface_hub && huggingface-cli download " + rid,
                        },
                    )
                )
        return hits


class DockerHubProvider(Provider):
    """Docker Hub 官方 API：直接对应“获取软件/镜像”。"""

    id = "dockerhub"
    label = "Docker 镜像"
    category = "package"
    supports = ("keyword",)
    weight = 1.05

    def search(self, query: str, limit: int = 8) -> list:
        resp = http_get(
            "https://hub.docker.com/v2/search/repositories/",
            params={"query": query, "page_size": max(1, min(limit, 20)), "page": 1},
            timeout=15,
            retries=0,
        )
        payload = resp.json()
        hits = []
        for it in (payload.get("results") or [])[:limit]:
            name = it.get("repo_name") or ""
            if not name:
                continue
            stars = it.get("star_count") or 0
            pulls = it.get("pull_count") or 0
            hits.append(
                Hit(
                    source="dockerhub",
                    type="package",
                    title=name,
                    url="https://hub.docker.com/r/" + name,
                    snippet=clean(it.get("short_description") or "")[:220],
                    heat=math.log10(pulls + stars + 2),
                    meta={
                        "pulls": pulls,
                        "stars": stars,
                        "install": "docker pull " + name,
                        "run": "docker run -d -p 8000:8000 " + name,
                        "updated": it.get("last_updated") or "",
                    },
                )
            )
        return hits
