"""Pydantic artifacts for UESP parsing and chunking."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, StringConstraints

type NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]


class UespNamespace(BaseModel):
    """Namespace metadata declared by the MediaWiki dump."""

    model_config = ConfigDict(frozen=True)

    namespace_id: int
    name: str
    case: str
    is_content: bool


class UespRawPage(BaseModel):
    """Raw page data streamed from the dump."""

    model_config = ConfigDict(frozen=True)

    title: NonEmptyStr
    namespace_id: int
    revision_id: str = ""
    timestamp: str = ""
    wikitext: str = ""
    redirect_target: str = ""


class UespRedirect(BaseModel):
    """A redirect page captured outside the embedding corpus."""

    model_config = ConfigDict(frozen=True)

    document_id: NonEmptyStr
    title: NonEmptyStr
    namespace_id: int
    namespace: str
    source_uri: NonEmptyStr
    target: NonEmptyStr


class UespSection(BaseModel):
    """A cleaned page section."""

    model_config = ConfigDict(frozen=True)

    path: list[str] = Field(default_factory=list)
    text: NonEmptyStr
    links: list[str] = Field(default_factory=list[str])


class UespParsedPage(BaseModel):
    """A cleaned UESP page ready for source-agnostic chunking."""

    model_config = ConfigDict(frozen=True)

    document_id: NonEmptyStr
    title: NonEmptyStr
    namespace_id: int
    namespace: str
    source_uri: NonEmptyStr
    revision_id: str = ""
    timestamp: str = ""
    links: list[str] = Field(default_factory=list[str])
    categories: list[str] = Field(default_factory=list[str])
    sections: list[UespSection] = Field(default_factory=list[UespSection])


class UespParseReport(BaseModel):
    """Summary of a parse run."""

    model_config = ConfigDict(frozen=True)

    dump_path: Path
    namespace_count: NonNegativeInt
    pages_seen: NonNegativeInt
    pages_parsed: NonNegativeInt
    pages_skipped_existing: NonNegativeInt = 0
    redirects_seen: NonNegativeInt
    skipped_namespace_pages: NonNegativeInt
    small_pages_skipped: NonNegativeInt = 0
    empty_pages: NonNegativeInt


class ChunkingConfig(BaseModel):
    """Character-based chunk sizing."""

    model_config = ConfigDict(frozen=True)

    target_chars: PositiveInt = 1800
    max_chars: PositiveInt = 2400
    overlap_chars: NonNegativeInt = 250
    min_chars: NonNegativeInt = 200
    max_backlinks: NonNegativeInt = 10
    max_categories: NonNegativeInt = 16


class UespChunkReport(BaseModel):
    """Summary of a chunking run."""

    model_config = ConfigDict(frozen=True)

    pages_seen: NonNegativeInt
    pages_chunked: NonNegativeInt
    chunks_written: NonNegativeInt
    chunks_skipped_existing: NonNegativeInt = 0
    empty_pages: NonNegativeInt
