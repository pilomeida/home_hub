"""The shared fake of the Hub's web search client (PLAN step 15): scripted search results by words in the query,
pages by URL; records what was searched and fetched."""

from __future__ import annotations

from app.services.web_search import Found, Page, WebError


class FakeWeb:
    def __init__(self, results: dict[str, list[Found]] | None = None, pages: dict[str, Page] | None = None,
                 texts: dict[str, str] | None = None):
        self.results, self.pages, self.texts = results or {}, pages or {}, texts or {}
        self.searches: list[str] = []
        self.downloads: list[str] = []

    async def search(self, query: str, max_results: int = 5) -> list[Found]:
        self.searches.append(query)
        for words, found in self.results.items():
            if words.lower() in query.lower():
                return found[:max_results]
        return []

    async def page_text(self, url: str) -> str:
        return self.texts.get(url, "")

    async def download(self, url: str) -> Page:
        self.downloads.append(url)
        if url not in self.pages:
            raise WebError("the page answered 404")
        return self.pages[url]
