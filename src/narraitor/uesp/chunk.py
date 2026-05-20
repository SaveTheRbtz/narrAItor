"""Chunk UESP parsed pages into source-agnostic retrieval drafts."""

import re
from collections.abc import Iterable
from itertools import pairwise
from typing import Final

from narraitor.retrieval import ChunkDraft
from narraitor.uesp.models import ChunkingConfig, UespParsedPage, UespSection

_PARAGRAPH_SEPARATOR: Final = "\n\n"
_SENTENCE_SPLIT_PATTERN: Final = re.compile(r"(?<=[.!?])\s+")
_WHITESPACE_PATTERN: Final = re.compile(r"\s+")
_LAST_TWO_CHUNKS: Final = 2


def chunk_page(
    page: UespParsedPage,
    config: ChunkingConfig,
    *,
    backlinks: list[str] | None = None,
) -> list[ChunkDraft]:
    """Chunk one parsed page and render retrieval-only augmentation."""
    backlinks = backlinks or []
    texts: list[tuple[list[str], list[str], str]] = []
    for section in page.sections:
        texts.extend(
            (section.path, section.links, text) for text in _split_section(section, config)
        )

    if not texts:
        return []

    return [
        ChunkDraft(
            document_id=page.document_id,
            chunk_index=index,
            source="uesp",
            source_uri=page.source_uri,
            title=page.title,
            section_path=path,
            text=text,
            augmented_text=render_augmented_text(page, path, text, config, backlinks=backlinks),
            links=links,
        )
        for index, (path, links, text) in enumerate(texts)
    ]


def render_augmented_text(
    page: UespParsedPage,
    section_path: list[str],
    text: str,
    config: ChunkingConfig,
    *,
    backlinks: list[str] | None = None,
) -> str:
    """Render retrieval/reranking text while keeping original chunk text separate."""
    lines = [
        f"Title: {page.title}",
        f"Section: {' > '.join(section_path) if section_path else 'Lead'}",
    ]
    if page.categories:
        lines.append(f"Categories: {', '.join(page.categories[: config.max_categories])}")
    if backlinks:
        lines.append(f"Backlinks: {', '.join(backlinks[: config.max_backlinks])}")
    return "\n".join(lines) + "\n\n" + text


def _split_section(section: UespSection, config: ChunkingConfig) -> Iterable[str]:
    body_chunks = _repair_short_final_chunk(_body_chunks(section.text, config), config)
    return _add_overlap(body_chunks, config)


def _body_chunks(text: str, config: ChunkingConfig) -> list[str]:
    chunks: list[str] = []
    current = ""

    for unit in _text_units(text, config.max_chars):
        candidate = _join_text(current, unit)
        if current and len(candidate) > config.target_chars:
            chunks.append(current)
            current = unit.strip()
        else:
            current = candidate

        while len(current) > config.max_chars:
            chunks.append(current[: config.max_chars].strip())
            current = current[config.max_chars :].strip()

    if current.strip():
        chunks.append(current.strip())
    return chunks


def _text_units(text: str, max_chars: int) -> Iterable[str]:
    for raw_paragraph in text.split(_PARAGRAPH_SEPARATOR):
        paragraph = raw_paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= max_chars:
            yield paragraph
            continue
        yield from _split_long_text(paragraph, max_chars)


def _split_long_text(text: str, max_chars: int) -> Iterable[str]:
    current = ""
    for sentence in _SENTENCE_SPLIT_PATTERN.split(text):
        if not sentence:
            continue
        candidate = _join_text(current, sentence)
        if current and len(candidate) > max_chars:
            yield current
            current = sentence
        else:
            current = candidate

    if current:
        if len(current) <= max_chars:
            yield current
            return
        yield from _split_on_words(current, max_chars)


def _split_on_words(text: str, max_chars: int) -> Iterable[str]:
    current = ""
    for word in _WHITESPACE_PATTERN.split(text):
        candidate = f"{current} {word}".strip()
        if current and len(candidate) > max_chars:
            yield current
            current = word
        else:
            current = candidate
    if current:
        yield current


def _join_text(left: str, right: str) -> str:
    if not left:
        return right.strip()
    if not right.strip():
        return left.strip()
    return f"{left.strip()}{_PARAGRAPH_SEPARATOR}{right.strip()}"


def _repair_short_final_chunk(chunks: list[str], config: ChunkingConfig) -> list[str]:
    if len(chunks) < _LAST_TWO_CHUNKS or config.min_chars == 0:
        return chunks

    desired_length = min(config.min_chars, config.max_chars)
    previous = chunks[-2]
    final = chunks[-1]
    if len(final) >= desired_length:
        return chunks

    merged = _join_text(previous, final)
    if len(merged) <= config.max_chars:
        return [*chunks[:-2], merged]

    prefix, suffix = _split_tail(
        previous,
        min_tail_chars=desired_length - len(final) - len(_PARAGRAPH_SEPARATOR),
        max_tail_chars=config.max_chars - len(final) - len(_PARAGRAPH_SEPARATOR),
    )
    if not suffix:
        return chunks

    repaired = [*chunks[:-2]]
    if prefix:
        repaired.append(prefix)
    repaired.append(_join_text(suffix, final))
    return repaired


def _add_overlap(chunks: list[str], config: ChunkingConfig) -> list[str]:
    if not chunks or config.overlap_chars == 0:
        return chunks

    overlapped = [chunks[0]]
    for previous, chunk in pairwise(chunks):
        available_chars = config.max_chars - len(chunk) - len(_PARAGRAPH_SEPARATOR)
        overlap = _overlap(previous, min(config.overlap_chars, max(0, available_chars)))
        overlapped.append(_join_text(overlap, chunk) if overlap else chunk)
    return overlapped


def _split_tail(
    text: str,
    *,
    min_tail_chars: int,
    max_tail_chars: int,
) -> tuple[str, str]:
    max_tail_chars = min(max_tail_chars, len(text))
    if max_tail_chars <= 0:
        return text, ""

    min_tail_chars = min(max(1, min_tail_chars), max_tail_chars)
    earliest_split = len(text) - max_tail_chars
    latest_split = len(text) - min_tail_chars
    split_at = _tail_boundary(text, earliest_split, latest_split)

    return text[:split_at].strip(), text[split_at:].strip()


def _tail_boundary(text: str, earliest_split: int, latest_split: int) -> int:
    paragraph_boundary = text.rfind(
        _PARAGRAPH_SEPARATOR,
        earliest_split,
        latest_split + len(_PARAGRAPH_SEPARATOR),
    )
    if paragraph_boundary >= earliest_split:
        return paragraph_boundary + len(_PARAGRAPH_SEPARATOR)

    whitespace_boundary = text.rfind(" ", earliest_split, latest_split + 1)
    if whitespace_boundary >= earliest_split:
        return whitespace_boundary + 1

    return latest_split


def _overlap(text: str, overlap_chars: int) -> str:
    if overlap_chars == 0 or len(text) <= overlap_chars:
        return ""
    return text[-overlap_chars:].strip()
