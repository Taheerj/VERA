from __future__ import annotations

import json
import urllib.parse
import urllib.request
import re

from vera.memory.retrieve import search
from vera.tools.registry import Registry, Tool


def search_web(query: str, limit: int = 5) -> list[dict]:
    url = "https://api.duckduckgo.com/?" + urllib.parse.urlencode(
        {"q": query, "format": "json", "no_html": "1", "skip_disambig": "1"}
    )
    request = urllib.request.Request(url, headers={"User-Agent": "VERA/0.1"})
    with urllib.request.urlopen(request, timeout=15) as response:
        payload = json.loads(response.read().decode("utf-8", "replace"))
    hits = []
    abstract = (payload.get("AbstractText") or "").strip()
    if abstract:
        hits.append({"title": payload.get("Heading") or query, "text": abstract})
    for topic in payload.get("RelatedTopics") or []:
        if isinstance(topic, dict) and topic.get("Text"):
            hits.append({"title": topic.get("Text", "")[:80], "text": topic["Text"]})
        if len(hits) >= limit:
            break
    if hits:
        return hits[:limit]
    return _html_search(query, limit)


def _html_search(query: str, limit: int) -> list[dict]:
    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 VERA/0.1"})
    with urllib.request.urlopen(request, timeout=15) as response:
        html = response.read().decode("utf-8", "replace")
    titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', html, flags=re.S)
    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</', html, flags=re.S)
    hits = []
    for title, snippet in zip(titles, snippets):
        clean_title = re.sub(r"<[^>]+>", "", title)
        clean_snippet = re.sub(r"<[^>]+>", "", snippet)
        hits.append({"title": _unescape(clean_title).strip(), "text": _unescape(clean_snippet).strip()})
        if len(hits) >= limit:
            break
    return hits


def _unescape(text: str) -> str:
    return (
        text.replace("&amp;", "&")
        .replace("&quot;", '"')
        .replace("&#x27;", "'")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
    )


def register(registry: Registry) -> None:
    ctx = registry.ctx

    def recall(args: dict) -> dict:
        query = str(args.get("query", "")).strip()
        if not query:
            return {"text": "What should I look up?"}
        hits = search(ctx.db, ctx.embedder, query, k=5)
        if not hits:
            return {"text": "I don't have anything saved that matches that."}
        lines = [hit["text"] for hit in hits]
        return {"text": "I found this:\n" + "\n".join(lines), "hits": hits}

    def search_tool(args: dict) -> dict:
        query = str(args.get("query", "")).strip()
        if not query:
            return {"text": "What should I search for?"}
        try:
            hits = search_web(query)
        except Exception as exc:
            return {"text": f"The web search failed: {exc}"}
        if not hits:
            return {"text": "I didn't find anything on the web for that."}
        lines = [f"{hit['title']}: {hit['text']}" for hit in hits]
        return {"text": "\n".join(lines), "hits": hits}

    def start_job(args: dict) -> dict:
        query = str(args.get("query", "")).strip()
        if not query:
            return {"text": "What should I look up?"}
        job_id = ctx.db.add_job("research", {"query": query})
        return {"text": f"I'll look up {query} and tell you when it's done.", "job_id": job_id}

    registry.add(
        Tool(
            name="recall",
            description="Search saved conversation and facts.",
            parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            fn=recall,
        )
    )
    registry.add(
        Tool(
            name="search_web",
            description="Search the web when a message needs outside context you do not already have.",
            parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            fn=search_tool,
        )
    )
    registry.add(
        Tool(
            name="start_job",
            description="Look something up in the background and report back.",
            parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            fn=start_job,
        )
    )
