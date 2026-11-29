"""Bounded source ingestion for user-selected grounding material."""

import hashlib
import ipaddress
import re
import socket
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import httpx
from pydantic import BaseModel

MAX_BYTES = 4_000_000
MAX_RANGED_PDF_BYTES = 100_000_000
MAX_PDF_PAGES = 60
TEXT_LIMIT = 18_000
TEXT_SUFFIXES = {".md", ".txt", ".rst", ".py", ".js", ".ts", ".sql", ".go", ".rs", ".java", ".c"}


class Source(BaseModel):
    location: str
    title: str
    kind: str
    text: str

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()


class PageText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.ignored = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self.ignored = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self.ignored = False

    def handle_data(self, data: str) -> None:
        if not self.ignored and data.strip():
            self.parts.append(data.strip())


def pdf_pages(fragment: str) -> tuple[int, int] | None:
    if not fragment.startswith("pages="):
        return None
    match = re.fullmatch(r"pages=([1-9][0-9]{0,5})-([1-9][0-9]{0,5})", fragment)
    if match is not None:
        first, last = map(int, match.groups())
        if first <= last and last - first < MAX_PDF_PAGES:
            return first, last
    raise ValueError(f"Use #pages=FIRST-LAST with up to {MAX_PDF_PAGES} pages.")


def extract_pdf(raw: bytes, pages: tuple[int, int] | None = None) -> str:
    first, last = pages or (1, 20)
    try:
        result = subprocess.run(
            ["pdftotext", "-f", str(first), "-l", str(last), "-", "-"],
            input=raw, capture_output=True, timeout=20, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("PDF extraction failed. Check the file and pdftotext installation.") from exc
    return result.stdout.decode(errors="replace")


def fetch_public_source(location: str) -> Source:
    url = httpx.URL(location)
    pages = pdf_pages(url.fragment)
    if url.scheme != "https" or not url.host or url.userinfo or url.port not in (None, 443):
        raise ValueError("Remote sources require a public HTTPS URL.")
    try:
        addresses = socket.getaddrinfo(url.host, 443, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
            raise ValueError("Remote sources require a public HTTPS host.")
        with httpx.stream("GET", url.copy_with(fragment=None), timeout=15, follow_redirects=False) as response:
            response.raise_for_status()
            media = response.headers.get("content-type", "").split(";", 1)[0]
            if media not in {"text/html", "text/plain", "text/markdown", "application/pdf"}:
                raise ValueError("Unsupported remote source format.")
            if pages and media != "application/pdf":
                raise ValueError("Page ranges apply to PDF sources.")
            maximum = MAX_RANGED_PDF_BYTES if pages else MAX_BYTES
            raw = bytearray()
            for chunk in response.iter_bytes(chunk_size=8192):
                raw.extend(chunk)
                if len(raw) > maximum:
                    raise ValueError("Remote source exceeds the download limit.")
    except (OSError, httpx.HTTPError) as exc:
        raise ValueError(f"Could not read source from {url.host}.") from exc
    if media == "application/pdf":
        text = extract_pdf(bytes(raw), pages)
    else:
        text = raw.decode(errors="replace")
        if media == "text/html":
            parser = PageText()
            parser.feed(text)
            text = "\n".join(parser.parts)
    return Source(location=location, title=url.host + url.path, kind="url", text=text[:TEXT_LIMIT])


def ingest_sources(locations: list[str], root: Path | None) -> list[Source]:
    if len(locations) > 8:
        raise ValueError("Provide at most eight grounding sources.")
    results: list[Source] = []
    for location in dict.fromkeys(locations):
        if location.startswith("https://"):
            results.append(fetch_public_source(location))
            continue
        if root is None:
            raise ValueError("Local sources require a configured source directory.")
        filename, marker, fragment = location.rpartition("#")
        pages = pdf_pages(fragment) if marker else None
        path = (root / (filename if pages else location)).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            raise ValueError("Select a file within the configured source directory.")
        if pages and path.suffix.lower() != ".pdf":
            raise ValueError("Page ranges apply to PDF sources.")
        maximum = MAX_RANGED_PDF_BYTES if pages else MAX_BYTES
        if path.stat().st_size > maximum:
            raise ValueError("Local source exceeds the file size limit.")
        if path.suffix.lower() == ".pdf":
            text, kind = extract_pdf(path.read_bytes(), pages), "pdf"
        elif path.suffix.lower() in TEXT_SUFFIXES:
            text, kind = path.read_text(encoding="utf-8")[:TEXT_LIMIT], "local_file"
        else:
            raise ValueError("Unsupported local source format.")
        results.append(Source(location=location, title=path.name, kind=kind, text=text[:TEXT_LIMIT]))
    if any(not source.text.strip() for source in results):
        raise ValueError("Every grounding source must contain extractable text.")
    return results
