"""UESP wikitext parsing."""

import re
from collections.abc import Iterable
from typing import Final, Protocol, cast

import mwparserfromhell
from mwparserfromhell.nodes import Wikilink

from narraitor.uesp.models import (
    UespNamespace,
    UespParsedPage,
    UespRawPage,
    UespRedirect,
    UespSection,
)
from narraitor.uesp.pages import UespPageIdError, uesp_document_id, uesp_page_url

_HEADING_PATTERN: Final = re.compile(r"^(?P<marks>={2,6})\s*(?P<title>.*?)\s*(?P=marks)\s*$")
_CATEGORY_PREFIX: Final = "Category:"
_SKIPPED_LINK_PREFIXES: Final = ("File:", "Image:", "Category:")
_WHITESPACE_PATTERN: Final = re.compile(r"[ \t]+")
_PARAGRAPH_BREAK_PATTERN: Final = re.compile(r"\n{3,}")


class _WikiCode(Protocol):
    def filter_wikilinks(self, *, recursive: bool) -> list[Wikilink]: ...

    def remove(self, obj: object) -> None: ...

    def strip_code(self, *, normalize: bool, collapse: bool) -> str: ...


def parse_page(raw_page: UespRawPage, namespace: UespNamespace) -> UespParsedPage:
    """Parse one raw UESP page while preserving section wikitext."""
    document_id = uesp_document_id(raw_page.title)
    sections = list(_iter_sections(raw_page.wikitext))
    links = _dedupe(link for section in sections for link in section.links)
    categories = _categories(raw_page.wikitext)
    return UespParsedPage(
        document_id=document_id,
        title=raw_page.title,
        namespace_id=raw_page.namespace_id,
        namespace=namespace.name,
        source_uri=uesp_page_url(document_id),
        revision_id=raw_page.revision_id,
        timestamp=raw_page.timestamp,
        links=links,
        categories=categories,
        sections=sections,
    )


def redirect_from_raw_page(raw_page: UespRawPage, namespace: UespNamespace) -> UespRedirect:
    """Build a redirect artifact model from a raw redirect page."""
    document_id = uesp_document_id(raw_page.title)
    return UespRedirect(
        document_id=document_id,
        title=raw_page.title,
        namespace_id=raw_page.namespace_id,
        namespace=namespace.name,
        source_uri=uesp_page_url(document_id),
        target=raw_page.redirect_target,
    )


def _iter_sections(wikitext: str) -> Iterable[UespSection]:
    stack: list[str] = []
    buffer: list[str] = []

    def flush() -> UespSection | None:
        raw_text = "\n".join(buffer)
        text = _normalize_raw_wikitext(raw_text)
        buffer.clear()
        if not text:
            return None
        return UespSection(path=list(stack), text=text, links=_links(raw_text))

    for line in wikitext.splitlines():
        heading = _HEADING_PATTERN.fullmatch(line)
        if heading is None:
            buffer.append(line)
            continue

        section = flush()
        if section is not None:
            yield section

        level = len(heading.group("marks"))
        title = _normalize_raw_wikitext(heading.group("title"))
        stack = stack[: max(0, level - 2)]
        if title:
            stack.append(title)

    section = flush()
    if section is not None:
        yield section


def _links(wikitext: str) -> list[str]:
    links: list[str] = []
    seen_links: set[str] = set()

    for link in _wiki_code(wikitext).filter_wikilinks(recursive=True):
        target = _clean_inline(str(link.title))
        if _is_category_link(target) or _has_skipped_link_prefix(target):
            continue

        try:
            normalized = uesp_document_id(target)
        except UespPageIdError:
            continue

        if normalized and normalized not in seen_links:
            links.append(normalized)
            seen_links.add(normalized)

    return links


def _categories(wikitext: str) -> list[str]:
    categories: list[str] = []
    seen_categories: set[str] = set()
    for link in _wiki_code(wikitext).filter_wikilinks(recursive=True):
        target = _clean_inline(str(link.title))
        if not _is_category_link(target):
            continue

        category = target[len(_CATEGORY_PREFIX) :].strip()
        if category and category not in seen_categories:
            categories.append(category)
            seen_categories.add(category)
    return categories


def _clean_inline(wikitext: str) -> str:
    return _WHITESPACE_PATTERN.sub(" ", _normalize_raw_wikitext(wikitext)).strip()


def _normalize_raw_wikitext(text: str) -> str:
    lines = [_WHITESPACE_PATTERN.sub(" ", line).strip() for line in text.splitlines()]
    collapsed = "\n".join(line for line in lines if line)
    return _PARAGRAPH_BREAK_PATTERN.sub("\n\n", collapsed).strip()


def article_symbol_count(page: UespParsedPage) -> int:
    """Return the character count used for build-time article size filtering."""
    return len(_plain_text_for_count("\n\n".join(section.text for section in page.sections)))


def _plain_text_for_count(wikitext: str) -> str:
    wikicode = _wiki_code(wikitext)
    for link in wikicode.filter_wikilinks(recursive=True):
        target = _clean_inline(str(link.title))
        if _is_category_link(target) or _has_skipped_link_prefix(target):
            wikicode.remove(link)
    return _normalize_plain_text(wikicode.strip_code(normalize=True, collapse=True))


def _normalize_plain_text(text: str) -> str:
    return " ".join(text.split())


def _wiki_code(wikitext: str) -> _WikiCode:
    return cast(_WikiCode, mwparserfromhell.parse(wikitext))


def _is_category_link(target: str) -> bool:
    return target.casefold().startswith(_CATEGORY_PREFIX.casefold())


def _has_skipped_link_prefix(target: str) -> bool:
    folded = target.casefold()
    return any(folded.startswith(prefix.casefold()) for prefix in _SKIPPED_LINK_PREFIXES)


def _dedupe(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        deduped.append(value)
    return deduped
