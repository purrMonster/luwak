"""Looking things up on the web, through Venice's search.

What leaves the house is a search's words, or an address the owner typed. The words come from a model that was shown the
question and nothing else (`Venice.searches`), so nothing here can hold a line from a note. Venice's own web search inside
a chat is not used: it makes up its searches from the whole message, and that message holds the notes.
"""
from __future__ import annotations

import re

import httpx

from .config import PUBLIC
from .notes import Passage

PROVIDER = "exa"          # Venice lists it as keeping nothing
SEARCHES, PER_SEARCH, PAGES, OPEN = 3, 5, 8, 2
SNIPPET, PAGE = 3000, 12000
URL = re.compile(r"https?://[^\s<>\"'`|\\^{}\[\]]+", re.I)
ASKED = re.compile(r"\b(?:search|browse|check|look(?: it| this| that)? up|google|use)\b.{0,60}\b(?:web|internet|online)\b|"
                   r"\b(?:on|from|with) the (?:web|internet)\b|\blook\b.{0,60}\bonline\b|^google\b", re.I | re.S)
NEVER = re.compile(r"\b(?:only|just)\b.{0,20}\bnotes\b|\bnotes only\b|\boffline\b|\bno (?:web|browsing)\b|"
                   r"\b(?:don'?t|do not|never) (?:search|look|use|browse|go|check|google)\b.{0,30}(?:\b(?:web|internet|online)\b|$)|"
                   r"\bwithout (?:using |searching |checking )?(?:the )?(?:web|internet)\b", re.I)
NOTES = re.compile(r"\b(?:in|from) (?:my|the) (?:own )?(?:notes|vault)\b", re.I)


class WebError(Exception):
    """Shown to the user, so it holds no key and no search words."""


def addresses(text: str) -> list[str]:
    """The addresses the owner typed, without the full stop that ends the sentence."""
    return list(dict.fromkeys(u.rstrip(".,;:!?)*_") for u in URL.findall(text)))[:OPEN]


def wanted(question: str) -> bool | None:
    """True if the owner asks for the web, False if they rule it out, None if they say nothing about it."""
    if NEVER.search(question):
        return False
    if URL.search(question) or ASKED.search(question):
        return True
    return False if NOTES.search(question) else None


def _plain(text: str, limit: int) -> str:
    """Words only: a page's tags could pretend to end the passages."""
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"</?[A-Za-z!][^>]{0,500}>", "", text)).replace("<", "< ").strip()[:limit]


def _title(text: str, url: str) -> str:
    return re.sub(r"[\[\]()`*_<>|\\\s]+", " ", text).strip()[:100] or httpx.URL(url).host


class Web:
    def __init__(self, url: str, key: str, client: httpx.Client | None = None):
        self.url, self.key = url, key
        self.client = client or httpx.Client()

    def _post(self, what: str, body: dict, timeout: int) -> dict:
        try:
            r = self.client.post(f"{self.url}/augment/{what}", headers={"Authorization": f"Bearer {self.key}"}, json=body,
                                 timeout=timeout)
            if r.status_code in (401, 402, 403):
                raise WebError("Venice refused the key or the account is out of credit")
            if r.status_code == 429:
                raise WebError("Venice is getting too many searches, try again in a minute")
            r.raise_for_status()
            out = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise WebError(f"Venice's web {what} didn't work ({type(exc).__name__})") from exc
        if not isinstance(out, dict):
            raise WebError(f"Venice's web {what} sent something unreadable")
        return out

    def find(self, searches: list[str], urls: list[str] = ()) -> tuple[list[Passage], list[str]]:
        """Pages as passages, the addresses the owner typed first, and what went wrong on the way."""
        pages: dict[str, Passage] = {}
        problems: list[str] = []

        def keep(url, title, text, limit, date=""):
            url, text = str(url or ""), _plain(str(text or ""), limit)
            if text and url not in pages and URL.fullmatch(url):
                day = f"dated {str(date)[:10]}\n" if date else ""
                pages[url] = Passage("web", PUBLIC, url, _title(str(title or ""), url), day + text)

        for url in urls[:OPEN]:
            try:
                keep(url, "", self._post("scrape", {"url": url}, 15).get("content"), PAGE)
                if url not in pages:
                    problems.append("a page had nothing to read")
            except WebError as exc:
                problems.append(str(exc))
        lists = []
        for words in searches[:SEARCHES]:
            try:
                got = self._post("search", {"query": words[:400], "limit": PER_SEARCH, "search_provider": PROVIDER}, 10).get("results")
                lists.append([x for x in got if isinstance(x, dict)] if isinstance(got, list) else [])
            except WebError as exc:
                problems.append(str(exc))
        # The best of every search first, so that one search can't fill all the places.
        for i in range(PER_SEARCH):
            for found in lists:
                if i < len(found) and len(pages) < PAGES:
                    x = found[i]
                    keep(x.get("url"), x.get("title"), x.get("content"), SNIPPET, x.get("date"))
        return list(pages.values()), list(dict.fromkeys(problems))
