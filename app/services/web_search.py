"""PLAN step 15: the Hub going online. Searches go through the llmsel gateway's own search door (POST /search),
which takes only a search phrase: an item's and a shop's names, never a family paper (the gateway refuses anything
else). The pages found are downloaded here, plainly. `set_search_client` is the test seam (tests/fakes/fake_web.py)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import httpx

MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024
_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) HomeHub/1.0 (family papers; one page per purchase)"


class SearchNotConfigured(Exception):
    """The gateway cannot search the web (it answered that search is unavailable)."""


class WebError(Exception):
    """The search or a page could not be reached, or refused."""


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


class GatewaySearch:
    def __init__(self, gateway=None, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._gateway, self._transport = gateway, transport

    async def search(self, query: str, max_results: int = 5) -> list[Found]:
        from app.llm_gateway import GatewayError, get_gateway
        try:
            rows = await (self._gateway or get_gateway()).search(query[:200], max_results)
        except GatewayError as exc:
            if exc.status == 503:
                raise SearchNotConfigured() from exc
            if exc.status == 429:
                raise WebError("the AI gateway's spending cap for today or this month is reached") from exc
            raise WebError(f"the gateway's web search answered {exc.status}") from exc
        return [Found(str(r.get("url", "")), str(r.get("title", "")), str(r.get("snippet", ""))[:600])
                for r in rows if str(r.get("url", "")).startswith(("http://", "https://"))]

    async def page_text(self, url: str) -> str:
        return ""                    # no reading service: a page that builds itself in the browser is skipped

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
    return _client if _client is not None else GatewaySearch()


def set_search_client(client) -> None:
    global _client
    _client = client
