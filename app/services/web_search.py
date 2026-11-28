"""PLAN step 15: the Hub going online. A web search service (Tavily: search, and a page's text) and plain downloads
of what it finds. The search sees only what is searched for (an item's and a shop's names), never a family paper.
`set_search_client` is the test seam (tests/fakes/fake_web.py)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import httpx

from app.config import settings

MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024
_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) HomeHub/1.0 (family papers; one page per purchase)"


class SearchNotConfigured(Exception):
    """No key for the search service on the server."""


class WebError(Exception):
    """The search service or a page could not be reached, or refused."""


@dataclass(frozen=True)
class Found:
    url: str
    title: str
    snippet: str


@dataclass(frozen=True)
class Page:
    url: str
    content_type: str
    content: bytes


class TavilyClient:
    BASE = "https://api.tavily.com"

    def __init__(self, key: str, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._key, self._transport = key, transport

    async def _post(self, path: str, payload: dict) -> dict:
        try:
            async with httpx.AsyncClient(base_url=self.BASE, transport=self._transport, timeout=40) as http:
                reply = await http.post(path, json=payload, headers={"Authorization": f"Bearer {self._key}"})
        except httpx.HTTPError as exc:
            raise WebError(f"the search service could not be reached ({type(exc).__name__})") from exc
        if reply.status_code != 200:
            raise WebError(f"the search service answered {reply.status_code}: {reply.text[:200]}")
        return reply.json()

    async def search(self, query: str, max_results: int = 5) -> list[Found]:
        data = await self._post("/search", {"query": query, "max_results": max_results, "search_depth": "basic"})
        return [Found(r.get("url", ""), r.get("title", ""), (r.get("content") or "")[:600])
                for r in data.get("results") or [] if str(r.get("url", "")).startswith(("http://", "https://"))]

    async def page_text(self, url: str) -> str:
        """The readable text of a page, as the search service reads it (pages that build themselves in the browser)."""
        data = await self._post("/extract", {"urls": [url]})
        results = data.get("results") or []
        return (results[0].get("raw_content") or "") if results else ""

    async def download(self, url: str) -> Page:
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=40, follow_redirects=True,
                                         headers={"User-Agent": _USER_AGENT}) as http:
                async with http.stream("GET", url) as reply:
                    if reply.status_code != 200:
                        raise WebError(f"the page answered {reply.status_code}")
                    body = bytearray()
                    async for chunk in reply.aiter_bytes():
                        body += chunk
                        if len(body) > MAX_DOWNLOAD_BYTES:
                            raise WebError("the file is larger than 25 MB")
                    return Page(str(reply.url), reply.headers.get("content-type", ""), bytes(body))
        except httpx.HTTPError as exc:
            raise WebError(f"the page could not be reached ({type(exc).__name__})") from exc


_client = None


def get_search_client():
    if _client is not None:
        return _client
    if not settings.HUB_TAVILY_API_KEY:
        raise SearchNotConfigured()
    return TavilyClient(settings.HUB_TAVILY_API_KEY)


def set_search_client(client) -> None:
    global _client
    _client = client
