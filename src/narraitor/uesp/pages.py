"""UESP wiki page identifiers."""

import re
from typing import Final
from urllib.parse import quote, unquote, urlparse

UESP_WIKI_BASE_URL: Final = "https://en.uesp.net/wiki/"
UESP_WIKI_HOST: Final = "en.uesp.net"

_WIKI_LINK_PATTERN: Final = re.compile(r"^\[\[(?P<target>[^|\]]+)(?:\|[^\]]*)?\]\]$")
_WHITESPACE_PATTERN: Final = re.compile(r"\s+")


class UespPageIdError(ValueError):
    """Raised when a UESP page id cannot be built."""


def uesp_document_id(value: str) -> str:
    """Return the canonical storage document id for a UESP page reference."""
    page_id = _strip_section(_page_reference_target(value.strip()))
    page_id = _WHITESPACE_PATTERN.sub("_", page_id)
    if page_id == "":
        raise UespPageIdError("UESP page id must not be empty.")
    return page_id


def uesp_page_url(document_id: str) -> str:
    """Return the canonical UESP page URL for a storage document id."""
    return UESP_WIKI_BASE_URL + quote(uesp_document_id(document_id), safe=":_/")


def _page_reference_target(value: str) -> str:
    wiki_link = _WIKI_LINK_PATTERN.fullmatch(value)
    if wiki_link is not None:
        return wiki_link.group("target").strip()

    parsed = urlparse(value)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        if parsed.netloc.casefold() != UESP_WIKI_HOST:
            raise UespPageIdError(f"Expected a UESP wiki URL, got {value!r}.")
        wiki_prefix = "/wiki/"
        if not parsed.path.startswith(wiki_prefix):
            raise UespPageIdError(f"Expected a UESP wiki page URL, got {value!r}.")
        return unquote(parsed.path.removeprefix(wiki_prefix)).strip()

    return value


def _strip_section(value: str) -> str:
    page_id, _, _section = value.partition("#")
    return page_id.strip()
