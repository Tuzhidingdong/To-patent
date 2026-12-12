"""Provider-independent parsing helpers for HTML and patent identifiers."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from urllib.parse import urljoin

from ..models import PriorArtRecord


_PUBLICATION_RE = re.compile(r"\b([A-Z]{2}\s?[0-9][A-Z0-9./-]{4,}[A-Z0-9])\b", re.I)


class PatentLinkParser(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.links: list[tuple[str, str]] = []
        self._href = ""
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs):
        values = dict(attrs)
        href = values.get("href", "")
        if tag == "a" and href and "/patent/" in href:
            self._href = urljoin(self.base_url, href)
            self._text = []

    def handle_data(self, data: str):
        if self._href:
            self._text.append(data)

    def handle_endtag(self, tag: str):
        if tag == "a" and self._href:
            label = " ".join("".join(self._text).split())
            self.links.append((self._href, html.unescape(label)))
            self._href = ""
            self._text = []


def records_from_patent_html(document: str, *, provider: str, base_url: str,
                             jurisdiction: str = "") -> list[PriorArtRecord]:
    parser = PatentLinkParser(base_url)
    parser.feed(document)
    records: list[PriorArtRecord] = []
    seen: set[str] = set()
    for url, title in parser.links:
        match = _PUBLICATION_RE.search(url) or _PUBLICATION_RE.search(title)
        number = match.group(1) if match else url.rstrip("/").split("/")[-1]
        key = re.sub(r"[^A-Z0-9]", "", number.upper())
        if not key or key in seen:
            continue
        seen.add(key)
        records.append(PriorArtRecord(
            publication_number=number,
            title=title,
            jurisdiction=jurisdiction,
            source=provider,
            source_url=url,
            raw_metadata={"extraction": "public_html_link"},
        ))
    return records
